"""Persistent local HTTP daemon managing a single Playwright browser context."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

from playwright.sync_api import Browser, BrowserContext, Page, Playwright, sync_playwright

from snaptab.config import STATE_DIR, validate_local_request
from snaptab.dom import (
    CANVAS_HOOK_JS,
    DISMISS_COOKIES_JS,
    FIND_TARGET_JS,
    FORM_FILL_JS,
    FORMS_JS,
    GREP_JS,
    SETTLE_JS,
    SNAP_JS,
    TABLES_JS,
    TEXT_JS,
    VAC_INSPECT_JS,
    SnapRingBuffer,
    collapse_repeated_items,
    fold_repeating_cards_toon,
)
from snaptab.shadow_api import ShadowApiRecorder
from snaptab.web import is_antibot_text


def state_file(port: int) -> Path:
    return STATE_DIR / f"daemon-{port}.json"


_TRACKING_PARAMS_EXACT = frozenset({"fbclid", "gclid", "dclid", "msclkid", "mc_cid", "mc_eid", "ref", "si"})

_CLOSED_SHADOW_INIT_JS = r"""
(() => {
  if (window.__stClosedShadowHooked) return;
  window.__stClosedShadowHooked = true;
  const orig = Element.prototype && Element.prototype.attachShadow;
  if (typeof orig === 'function') {
    Element.prototype.attachShadow = function(init) {
      if (init && init.mode === 'closed') {
        try { window.__stHasClosedShadow = true; } catch (_) {}
      }
      return orig.call(this, init);
    };
  }
})();
"""


def _canon_url(url: str) -> str:
    """Canonical URL for tab identity: lower host, strip www/default port/trailing slash/tracking params; keep SPA hash routes."""
    raw = str(url or "").strip()
    if not raw:
        return ""
    try:
        p = urllib.parse.urlparse(raw)
        if p.scheme not in ("http", "https"):
            return raw.rstrip("/").lower()
        host = (p.hostname or "").lower()
        if host.startswith("www."):
            host = host[4:]
        netloc = host
        if p.port and not ((p.scheme == "http" and p.port == 80) or (p.scheme == "https" and p.port == 443)):
            netloc = f"{host}:{p.port}"
        path = (p.path or "").rstrip("/")
        qs = [
            (k, v)
            for k, v in urllib.parse.parse_qsl(p.query, keep_blank_values=True)
            if not (k.lower().startswith("utm_") or k.lower() in _TRACKING_PARAMS_EXACT)
        ]
        qs.sort()
        frag = p.fragment if p.fragment.startswith(("/", "!/")) else ""
        return urllib.parse.urlunparse((p.scheme, netloc, path, "", urllib.parse.urlencode(qs), frag))
    except Exception:
        return raw.rstrip("/").lower()


def _site_key(url: str) -> str:
    """Return canonical host[:port] for same-site tab reuse matching."""
    raw = str(url or "").strip()
    if not raw:
        return ""
    try:
        p = urllib.parse.urlparse(raw)
        if p.scheme not in ("http", "https"):
            return ""
        host = (p.hostname or "").lower()
        if host.startswith("www."):
            host = host[4:]
        if p.port and not ((p.scheme == "http" and p.port == 80) or (p.scheme == "https" and p.port == 443)):
            return f"{host}:{p.port}"
        return host
    except Exception:
        return ""


class BrowserController:
    """Owns a Playwright persistent context or attaches to a live Chromium browser via CDP."""

    def __init__(
        self,
        profile: str = "default",
        headed: bool = False,
        channel: str | None = None,
        cdp_url: str | None = None,
    ):
        self.profile = profile
        self.headed = headed
        self.channel = channel
        self.cdp_url = cdp_url
        self._pw: Playwright | None = None
        self._browser: Browser | None = None
        self._ctx: BrowserContext | None = None
        self._active_index: int = 0
        self._ring = SnapRingBuffer(maxlen=32, db_path=STATE_DIR / f"ring-{profile}.sqlite")
        self._shadow_apis = ShadowApiRecorder()
        self._attached_pages: set[int] = set()
        self._kept_pages: set[int] = set()
        self._op_count: int = 0
        self._proc_cache: dict[str, str] = {}
        self._start_browser()

    def _attach_page_listeners(self, page: Page) -> None:
        pid = id(page)
        if pid in self._attached_pages:
            return
        self._attached_pages.add(pid)
        if self._browser is None:
            try:
                page.add_init_script(_CLOSED_SHADOW_INIT_JS)
            except Exception:
                pass
        if os.environ.get("SNAPTAB_CANVAS_HOOK") == "1":
            try:
                page.add_init_script(CANVAS_HOOK_JS)
            except Exception:
                pass

        def _on_response(resp: Any) -> None:
            try:
                ct = (resp.headers or {}).get("content-type", "")
                if "json" not in ct.lower() and "graphql" not in ct.lower():
                    return
                req = resp.request
                body_sample = ""
                try:
                    body_sample = resp.text()[:4000]
                except Exception:
                    pass
                self._shadow_apis.record_exchange(
                    url=resp.url,
                    method=req.method,
                    status=resp.status,
                    content_type=ct,
                    req_headers=dict(req.headers or {}),
                    post_data=req.post_data,
                    sample_body=body_sample,
                )
            except Exception:
                pass

        try:
            page.on("response", _on_response)
        except Exception:
            pass

    def _start_browser(self) -> None:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        # Optional Patchright stealth drop-in if installed and requested
        pw_factory = sync_playwright
        if os.environ.get("SNAPTAB_STEALTH_ENGINE", "").lower() == "patchright":
            try:
                from patchright.sync_api import sync_playwright as _pr_sync  # type: ignore[import-not-found]

                pw_factory = _pr_sync
            except Exception:
                pass
        self._pw = pw_factory().start()

        # Optional AGPL-isolated external Lightpanda 1.0 CDP worker
        eff_cdp = self.cdp_url or os.environ.get("SNAPTAB_LIGHTPANDA_CDP")
        if eff_cdp:
            try:
                self._browser = self._pw.chromium.connect_over_cdp(eff_cdp, timeout=60000)
            except Exception as exc:
                self._pw.stop()
                self._pw = None
                raise RuntimeError(
                    f"Could not attach to live browser at {eff_cdp}: {exc}\n"
                    "Enable remote debugging in Chrome (chrome://inspect/#remote-debugging) "
                    "or start Chrome/Edge/Brave with --remote-debugging-port=9222."
                ) from exc
            if self._browser.contexts:
                self._ctx = self._browser.contexts[0]
            else:
                self._ctx = self._browser.new_context()
            self.channel = "lightpanda" if (not self.cdp_url and os.environ.get("SNAPTAB_LIGHTPANDA_CDP")) else "cdp"
            self.headed = True
            self._active_index = 0
            for pg in self._all_pages():
                self._attach_page_listeners(pg)
            return

        profile_dir = STATE_DIR / "profiles" / self.profile
        profile_dir.mkdir(parents=True, exist_ok=True)

        channels_to_try: list[str | None] = (
            [self.channel] if self.channel else ["chrome", "msedge", None]
        )
        errors: list[str] = []
        for ch in channels_to_try:
            try:
                kwargs: dict[str, Any] = {
                    "user_data_dir": str(profile_dir),
                    "headless": not self.headed,
                    "viewport": {"width": 1280, "height": 800},
                    "args": ["--disable-blink-features=AutomationControlled"],
                }
                if os.environ.get("SNAPTAB_BLOCK_SW") == "1":
                    kwargs["service_workers"] = "block"
                if ch:
                    kwargs["channel"] = ch
                self._ctx = self._pw.chromium.launch_persistent_context(**kwargs)
                self.channel = ch or "chromium"
                break
            except Exception as exc:
                errors.append(f"{ch or 'chromium'}: {exc}")
        if self._ctx is None:
            raise RuntimeError(f"Failed to launch browser ({'; '.join(errors)})")

        if not self._ctx.pages:
            self._ctx.new_page()
        try:
            self._ctx.add_init_script(_CLOSED_SHADOW_INIT_JS)
        except Exception:
            pass
        self._active_index = 0
        for pg in self._all_pages():
            self._attach_page_listeners(pg)

    def _all_pages(self) -> list[Page]:
        if self._browser is not None:
            pages: list[Page] = []
            for ctx in self._browser.contexts:
                for p in ctx.pages:
                    if not p.is_closed():
                        pages.append(p)
            return pages
        assert self._ctx is not None
        return [p for p in self._ctx.pages if not p.is_closed()]

    @property
    def page(self) -> Page:
        pages = self._all_pages()
        if not pages:
            assert self._ctx is not None
            p = self._ctx.new_page()
            self._active_index = 0
            return p
        if self._active_index >= len(pages):
            self._active_index = len(pages) - 1
        return pages[self._active_index]

    def _check_os_dialog_handoff(self) -> dict[str, Any] | None:
        """Query the warm Windows UIA desktop daemon (<2 ms) to detect if an OS dialog stole focus."""
        if os.name != "nt":
            return None
        try:
            import urllib.request
            from snaptab.config import DEFAULT_DESKTOP_PORT, get_auth_token

            req = urllib.request.Request(
                f"http://127.0.0.1:{DEFAULT_DESKTOP_PORT}/",
                data=b'{"op":"foreground_check","params":{"snap_if_dialog":true,"limit":25}}',
                headers={"Content-Type": "application/json", "X-SnapTab-Token": get_auth_token()},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=0.4) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                if data.get("ok") and data.get("is_dialog"):
                    return data
        except Exception:
            return None
        return None

    def close(self) -> None:
        try:
            if self._browser is not None:
                # Disconnect from external browser without closing the user's windows/tabs
                self._browser.close()
            elif self._ctx is not None:
                self._ctx.close()
        except Exception:
            pass
        try:
            if self._pw is not None:
                self._pw.stop()
        except Exception:
            pass

    def _cdp_rescue_closed_shadow(self, max_nodes: int = 20000, max_rescued: int = 20) -> list[dict[str, Any]]:
        """Bounded CDP DOM.getDocument(pierce=True) rescue for closed Shadow DOM interactive controls."""
        if self._ctx is None:
            return []
        cdp = None
        try:
            cdp = self._ctx.new_cdp_session(self.page)
            doc = cdp.send("DOM.getDocument", {"depth": -1, "pierce": True})
            root = doc.get("root") if isinstance(doc, dict) else None
            if not root:
                return []
            rescued: list[dict[str, Any]] = []
            visited = 0
            interactive_tags = {"BUTTON", "A", "INPUT", "SELECT", "TEXTAREA"}

            def _text_of(node: dict[str, Any]) -> str:
                if node.get("nodeType") == 3:
                    return str(node.get("nodeValue") or "").strip()
                parts = [_text_of(ch) for ch in (node.get("children") or [])]
                return " ".join(p for p in parts if p).strip()

            def _attrs_dict(node: dict[str, Any]) -> dict[str, str]:
                arr = node.get("attributes") or []
                return {arr[i].lower(): arr[i + 1] for i in range(0, len(arr) - 1, 2)}

            def _walk(node: dict[str, Any], in_closed: bool) -> None:
                nonlocal visited
                if visited >= max_nodes or len(rescued) >= max_rescued:
                    return
                visited += 1
                if in_closed and node.get("nodeType") == 1:
                    tag = str(node.get("nodeName") or "").upper()
                    attrs = _attrs_dict(node)
                    role = attrs.get("role", "").lower()
                    if tag in interactive_tags or role in ("button", "link", "textbox", "tab", "checkbox"):
                        label = (
                            attrs.get("aria-label")
                            or attrs.get("title")
                            or attrs.get("placeholder")
                            or _text_of(node)
                        ).strip()
                        bid = node.get("backendNodeId")
                        if bid and (label or tag in ("INPUT", "TEXTAREA", "SELECT")):
                            rescued.append({
                                "ref": f"n{bid}",
                                "tag": tag.lower(),
                                "label": label[:60],
                                "shadow": "closed",
                            })
                for sr in node.get("shadowRoots") or []:
                    is_closed = str(sr.get("shadowRootType") or "").lower() == "closed"
                    _walk(sr, in_closed or is_closed)
                for ch in node.get("children") or []:
                    _walk(ch, in_closed)

            _walk(root, False)
            return rescued
        except Exception:
            return []
        finally:
            if cdp is not None:
                try:
                    cdp.detach()
                except Exception:
                    pass

    def _cdp_interact_backend_node(self, action: str, backend_id: int, text: str = "") -> dict[str, Any]:
        """Dispatch click/fill directly to a closed-shadow backendNodeId via CDP box model + Input."""
        if self._ctx is None:
            return {"ok": False, "error": "No active browser context for CDP closed-shadow dispatch"}
        cdp = self._ctx.new_cdp_session(self.page)
        try:
            try:
                cdp.send("DOM.scrollIntoViewIfNeeded", {"backendNodeId": backend_id})
            except Exception:
                pass
            bm = cdp.send("DOM.getBoxModel", {"backendNodeId": backend_id})
            quad = (bm.get("model") or {}).get("content") or []
            if len(quad) < 8:
                return {"ok": False, "error": f"Closed-shadow node n{backend_id} has no visible bounding box"}
            xs = quad[0::2]
            ys = quad[1::2]
            cx = sum(xs) / len(xs)
            cy = sum(ys) / len(ys)
            cdp.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": cx, "y": cy})
            cdp.send("Input.dispatchMouseEvent", {"type": "mousePressed", "x": cx, "y": cy, "button": "left", "clickCount": 1})
            cdp.send("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": cx, "y": cy, "button": "left", "clickCount": 1})
            if action == "fill":
                cdp.send("Input.insertText", {"text": text})
            return {"ok": True, "method": "cdp-closed-shadow", "backend_node_id": backend_id, "url": self.page.url, "title": self.page.title()}
        finally:
            try:
                cdp.detach()
            except Exception:
                pass

    def _resolve_locator(self, target: str | int):
        p = self.page
        s = str(target).strip()
        if s.startswith("@"):
            s = s[1:]
        if s.isdigit():
            sel = f'[data-st-ref="{s}"]'
            loc = p.locator(sel).first
            try:
                if loc.count() > 0:
                    return loc
            except Exception:
                pass
            for fr in p.frames:
                if fr == p.main_frame:
                    continue
                try:
                    floc = fr.locator(sel).first
                    if floc.count() > 0:
                        return floc
                except Exception:
                    continue
            return loc
        if s.startswith("text="):
            needle = s[5:]
            loc = p.get_by_text(needle, exact=False).first
            try:
                if loc.count() > 0:
                    return loc
            except Exception:
                pass
            for fr in p.frames:
                if fr == p.main_frame:
                    continue
                try:
                    floc = fr.get_by_text(needle, exact=False).first
                    if floc.count() > 0:
                        return floc
                except Exception:
                    continue
            return loc
        loc = p.locator(s).first
        try:
            if loc.count() > 0:
                return loc
        except Exception:
            pass
        for fr in p.frames:
            if fr == p.main_frame:
                continue
            try:
                floc = fr.locator(s).first
                if floc.count() > 0:
                    return floc
            except Exception:
                continue
        return loc

    def _pick_candidate_selector(self, candidates: list[Any], *, require_enabled: bool = True) -> tuple[str, Any] | None:
        """Return (selector, locator) for the first cached selector matching a visible, interactable element (no waiting)."""
        p = self.page
        frames = [p.main_frame] + [fr for fr in p.frames if fr != p.main_frame]
        for raw in candidates:
            s = str(raw or "").strip()
            if not s:
                continue
            clean_s = s[1:] if s.startswith("@") else s
            for fr in frames:
                try:
                    if clean_s.isdigit():
                        base_loc = fr.locator(f'[data-st-ref="{clean_s}"]')
                    elif clean_s.startswith("text="):
                        base_loc = fr.get_by_text(clean_s[5:], exact=False)
                    else:
                        base_loc = fr.locator(clean_s)
                    cnt = base_loc.count()
                    if cnt <= 0:
                        continue
                    for idx in range(min(cnt, 10)):
                        item = base_loc.nth(idx)
                        try:
                            if not item.is_visible():
                                continue
                            if require_enabled and not item.is_enabled():
                                continue
                            return s, item
                        except Exception:
                            continue
                except Exception:
                    continue
        return None

    def _maybe_settle(self, params: dict[str, Any]) -> None:
        if params.get("settle"):
            try:
                self.page.evaluate(
                    SETTLE_JS,
                    {"idleMs": int(params.get("idle_ms", 150)), "maxMs": int(params.get("max_ms", 3000))},
                )
            except Exception:
                pass
        elif params.get("wait_ms"):
            self.page.wait_for_timeout(int(params["wait_ms"]))

    def _attach_post_snap(self, res: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
        self._maybe_settle(params)
        if (params.get("diff") or params.get("snap")) and res.get("ok"):
            snap_res = self.execute(
                "snap",
                {
                    "detail": params.get("detail", "summary"),
                    "limit": int(params.get("limit", 50)),
                    "viewport_only": bool(params.get("viewport_only", False)),
                    "diff": bool(params.get("diff")),
                    "hrefs": bool(params.get("hrefs", False)),
                    "all": bool(params.get("all", False)),
                    "match": params.get("match"),
                    "only": params.get("only"),
                    "_from_action": True,
                },
            )
            if snap_res.get("ok"):
                res["snap"] = snap_res
        return res

    def execute(self, op: str, params: dict[str, Any]) -> dict[str, Any]:
        if op == "ping":
            if self._browser is not None and not self._browser.is_connected():
                return {"ok": False, "error": "detached"}
            pages = self._all_pages()
            return {
                "ok": True,
                "profile": self.profile,
                "headed": self.headed,
                "channel": self.channel,
                "cdp_url": self.cdp_url,
                "tabs": len(pages),
                "url": self.page.url if pages else "",
            }

        from snaptab.policy import (
            get_policy_engine,
            parse_observation_ref,
            resolve_secret_placeholders,
            validate_snap_id,
        )

        tab_key = f"tab:{self._active_index}"
        latest_snap_id = self._ring.get_latest_snap_id(tab_key)
        current_url = ""
        try:
            current_url = self.page.url or ""
        except Exception:
            pass

        # NOCA Control 2: Observation-bound @<snap_id>:<ref> check
        eff_params = dict(params)
        for key in ("ref", "target"):
            if eff_params.get(key) is not None:
                req_sid, normalized_ref = parse_observation_ref(eff_params[key])
                if req_sid:
                    ok_sid, err_sid = validate_snap_id(req_sid, latest_snap_id)
                    if not ok_sid:
                        return {"ok": False, "code": "STALE_REF", "error": err_sid}
                    eff_params[key] = normalized_ref

        # Declarative Policy Engine (Cedar-style forbid > approve > permit) + CaMeL taint propagation
        pe = get_policy_engine()
        is_tainted = bool(eff_params.get("_tainted")) or any(
            isinstance(v, str) and ("UNTRUSTED_WEB_DATA" in v or "UNTRUSTED_WEB_CONTENT" in v)
            for v in eff_params.values()
        )
        verdict = pe.evaluate(op, eff_params, current_url=current_url, snap_id=latest_snap_id, tainted=is_tainted)
        if not verdict.get("allowed", True):
            return {
                "ok": False,
                "code": verdict.get("code", "POLICY_FORBID"),
                "error": verdict.get("error", "Operation denied by policy"),
                **({"approval_token": verdict["approval_token"]} if verdict.get("approval_token") else {}),
            }

        # NOCA Control 1: Separation of Authority ({{secret:NAME}} resolution at dispatch time)
        try:
            resolved_params, _ = resolve_secret_placeholders(eff_params)
        except KeyError as exc:
            return {"ok": False, "code": "MISSING_SECRET", "error": str(exc)}

        # NOCA Control 3: Pre-dispatch WAL for mutating actions
        pe.log_wal("intent", op, eff_params, snap_id=latest_snap_id)
        res = self._execute_inner(op, resolved_params)
        pe.log_wal("done" if res.get("ok") else "error", op, eff_params, ok=bool(res.get("ok")), snap_id=latest_snap_id)
        return res

    def _execute_inner(self, op: str, params: dict[str, Any]) -> dict[str, Any]:
        if op == "open" or op == "goto":
            url = params["url"]
            if not url.startswith(("http://", "https://", "file://", "about:")):
                url = "https://" + url
            wait_until = params.get("wait_until", "domcontentloaded")
            timeout = int(params.get("timeout", 30000))
            self._attach_page_listeners(self.page)
            self.page.goto(url, wait_until=wait_until, timeout=timeout)
            title = self.page.title()
            try:
                body_head = self.page.evaluate("() => ((document.body && document.body.innerText) || '').slice(0, 1500)")
            except Exception:
                body_head = ""
            if is_antibot_text(f"{title}\n{body_head}"):
                return {
                    "ok": False,
                    "code": "BLOCKED_ANTIBOT",
                    "blocked": True,
                    "url": self.page.url,
                    "title": title,
                    "error": "Anti-bot / CAPTCHA wall detected (BLOCKED_ANTIBOT). Escalate to logged-in --attach tab or stealth backend.",
                }
            result: dict[str, Any] = {
                "ok": True,
                "url": self.page.url,
                "title": title,
            }
            if params.get("snap"):
                snap_res = self.execute(
                    "snap",
                    {
                        "limit": int(params.get("limit", 50)),
                        "viewport_only": bool(params.get("viewport_only", False)),
                        "all": bool(params.get("all", False)),
                        "hrefs": bool(params.get("hrefs", False)),
                        "match": params.get("match"),
                        "only": params.get("only"),
                    },
                )
                result["snap"] = snap_res
            return result

        if op == "snap":
            data = self.page.evaluate(
                SNAP_JS,
                {
                    "detail": params.get("detail", "summary"),
                    "limit": int(params.get("limit", 50)),
                    "selector": params.get("selector"),
                    "viewportOnly": bool(params.get("viewport_only", False)),
                    "all": bool(params.get("all", False)),
                    "hrefs": bool(params.get("hrefs", False)),
                    "match": params.get("match"),
                    "only": params.get("only"),
                },
            )
            res = {"ok": "error" not in data, **data}
            has_closed_shadow = bool(res.pop("_has_closed_shadow", False))
            tab_key = f"tab:{self._active_index}"
            if res.get("ok"):
                # Cross-origin OOPIF child frame collection (same-origin iframes already pierced in SNAP_JS)
                if params.get("detail", "summary") != "minimal" and isinstance(res.get("items"), list):
                    main_url = self.page.url or ""
                    try:
                        import urllib.parse as _up

                        main_origin = f"{_up.urlparse(main_url).scheme}://{_up.urlparse(main_url).netloc}"
                    except Exception:
                        main_origin = ""
                    next_ref = max((int(it["ref"]) for it in res["items"] if str(it.get("ref", "")).isdigit()), default=0)
                    for fr in self.page.frames[1:]:
                        f_url = fr.url or ""
                        if not f_url or f_url.startswith("about:"):
                            continue
                        try:
                            f_origin = f"{_up.urlparse(f_url).scheme}://{_up.urlparse(f_url).netloc}"
                            if f_origin == main_origin:
                                continue
                            f_data = fr.evaluate(
                                SNAP_JS,
                                {
                                    "detail": "summary",
                                    "limit": 15,
                                    "viewportOnly": False,
                                    "all": bool(params.get("all", False)),
                                    "hrefs": bool(params.get("hrefs", False)),
                                    "match": params.get("match"),
                                    "only": params.get("only"),
                                },
                            )
                            for fit in (f_data.get("items") or []):
                                next_ref += 1
                                # Re-tag element in child frame with globally unique ref
                                old_r = fit["ref"]
                                try:
                                    fr.evaluate(
                                        "([o, n]) => { const e = document.querySelector(`[data-st-ref=\"${o}\"]`); if (e) e.setAttribute('data-st-ref', String(n)); }",
                                        [old_r, next_ref],
                                    )
                                except Exception:
                                    pass
                                fit["ref"] = next_ref
                                fit["oopif"] = True
                                res["items"].append(fit)
                                res["total_found"] = int(res.get("total_found", 0)) + 1
                        except Exception:
                            continue

                    # Closed Shadow DOM rescue via bounded CDP DOM.getDocument(pierce=True)
                    # Only invoke when closed shadow roots were detected (or attached to pre-loaded CDP page)
                    if has_closed_shadow or self._browser is not None:
                        closed_items = self._cdp_rescue_closed_shadow()
                        if closed_items:
                            res["items"].extend(closed_items)
                            res["total_found"] = int(res.get("total_found", 0)) + len(closed_items)

                if not params.get("all") and isinstance(res.get("items"), list):
                    rem, toon_blocks = fold_repeating_cards_toon(res["items"])
                    if toon_blocks:
                        res["toon_blocks"] = toon_blocks
                    res["items"] = collapse_repeated_items(rem)
                    res["shown"] = len(res["items"])
                self._ring.record(tab_key, res, is_action=bool(params.get("_from_action")))
            since_seq = params.get("since")
            if (params.get("diff") or since_seq is not None) and res.get("ok"):
                return self._ring.diff_from(
                    tab_key,
                    res,
                    since_seq=int(since_seq) if since_seq is not None else None,
                )
            return res

        if op == "text":
            data = self.page.evaluate(
                TEXT_JS,
                {
                    "maxChars": int(params.get("max_chars", 3500)),
                    "selector": params.get("selector"),
                },
            )
            return {"ok": "error" not in data, **data}

        if op == "grep":
            data = self.page.evaluate(
                GREP_JS,
                {
                    "pattern": params.get("pattern", ""),
                    "context": int(params.get("context", 0)),
                    "maxMatches": int(params.get("max_matches", 20)),
                    "selector": params.get("selector"),
                },
            )
            return {"ok": "error" not in data, **data}

        if op == "forms":
            data = self.page.evaluate(FORMS_JS, {"all": bool(params.get("all", False))})
            return {"ok": "error" not in data, **data}

        if op == "form_fill":
            vals = params.get("values") or {}
            if isinstance(vals, str):
                try:
                    vals = json.loads(vals)
                except json.JSONDecodeError as exc:
                    return {"ok": False, "code": "INVALID_JSON", "error": f"Invalid JSON for form-fill values: {exc}"}
            if not isinstance(vals, dict):
                return {"ok": False, "code": "INVALID_JSON", "error": "form_fill requires a JSON object of field values"}
            data = self.page.evaluate(
                FORM_FILL_JS,
                {
                    "values": vals,
                    "submit": bool(params.get("submit", False)),
                    "allowSensitive": bool(params.get("allow_sensitive", False)),
                },
            )
            out_ff = self._attach_post_snap(data, params)
            if params.get("expect"):
                from snaptab.policy import verify_evidence_gate

                ok_ev, ev_err = verify_evidence_gate(out_ff, params.get("expect"))
                if not ok_ev:
                    return {**out_ff, "ok": False, "code": "EVIDENCE_GATE_FAILED", "error": ev_err}
                out_ff["evidence_verified"] = True
            return out_ff

        if op == "find":
            q = str(params.get("query") or params.get("target") or "").strip()
            if q.lower().startswith("find="):
                q = q[5:].strip()
            return self.page.evaluate(
                FIND_TARGET_JS,
                {
                    "query": q,
                    "minScore": float(params.get("min_score", 0.78)),
                    "minMargin": float(params.get("min_margin", 0.15)),
                },
            )

        if op == "vac_inspect":
            target = params.get("ref") if params.get("ref") is not None else params.get("target", "")
            return self.page.evaluate(VAC_INSPECT_JS, str(target))

        if op == "eval_proc":
            import hashlib

            js_src = params.get("js")
            proc_sha = str(params.get("sha") or params.get("name") or "").strip()
            proc_args = params.get("args")
            if js_src:
                h = proc_sha or hashlib.sha256(str(js_src).encode("utf-8")).hexdigest()[:12]
                self._proc_cache[h] = str(js_src)
                proc_sha = h
            if not proc_sha or proc_sha not in self._proc_cache:
                return {"ok": False, "code": "PROC_NOT_FOUND", "error": f"Cached procedure '{proc_sha}' not found; supply 'js' once to register."}
            code = self._proc_cache[proc_sha]
            try:
                res_val = self.page.evaluate(f"(args) => {{ return ({code})(args); }}", proc_args)
                return {"ok": True, "sha": proc_sha, "cached": not bool(js_src), "result": res_val}
            except Exception as exc:
                return {"ok": False, "sha": proc_sha, "error": str(exc)}

        if op == "upload":
            target = params.get("ref") if params.get("ref") is not None else params.get("target", 'input[type="file"]')
            file_path = str(params.get("path") or "").strip()
            if not file_path:
                return {"ok": False, "error": "upload requires 'path'"}
            p_file = Path(file_path).expanduser().resolve()
            if not p_file.is_file():
                return {"ok": False, "error": f"File not found: {p_file}"}
            loc = self._resolve_locator(target)
            loc.set_input_files(str(p_file))
            return {"ok": True, "uploaded": p_file.name, "bytes": p_file.stat().st_size, "method": "zero-dialog-set-input-files"}

        if op == "tables":
            data = self.page.evaluate(
                TABLES_JS,
                {
                    "maxTables": int(params.get("max_tables", 5)),
                    "maxRows": int(params.get("max_rows", 30)),
                },
            )
            return {"ok": "error" not in data, **data}

        if op == "click":
            chosen_sel: str | None = None
            chosen_loc: Any = None
            cands = params.get("selector_candidates")
            if isinstance(cands, list) and cands:
                picked = self._pick_candidate_selector(cands, require_enabled=True)
                if not picked:
                    return {"ok": False, "code": "CACHE_MISS", "error": "No live visible cached selector matched"}
                chosen_sel, chosen_loc = picked
            target = chosen_sel if chosen_sel else (params.get("ref") if params.get("ref") is not None else params["target"])
            t_str = str(target).strip()
            find_meta: dict[str, Any] | None = None
            if t_str.lower().startswith("find="):
                find_res = self.page.evaluate(
                    FIND_TARGET_JS,
                    {
                        "query": t_str[5:].strip(),
                        "minScore": float(params.get("min_score", 0.78)),
                        "minMargin": float(params.get("min_margin", 0.15)),
                    },
                )
                if not find_res.get("ok"):
                    return find_res
                prov = find_res.get("provenance") or {}
                if prov.get("taint") == "untrusted_3p" and os.environ.get("SNAPTAB_BLOCK_3P_FIND", "1") != "0":
                    return {
                        "ok": False,
                        "code": "BLOCKED_TAINT_3P_ORIGIN",
                        "error": f"Zero-snap click blocked: target '{find_res.get('label')}' points to untrusted 3rd-party origin '{prov.get('target_origin')}'.",
                        "provenance": prov,
                    }
                find_meta = find_res
                target = find_res["selector"]
                t_str = target
            elif re.match(r"^@?z\d+$", t_str, re.IGNORECASE):
                z = t_str.lstrip("@").lower()
                target = f'[data-st-zref="{z}"]'
                t_str = target

            # Out-of-Band Verifiable Action Card (VAC) gate on irreversible commits
            if params.get("vac") or os.environ.get("SNAPTAB_VAC_STRICT") == "1":
                vac = self.page.evaluate(VAC_INSPECT_JS, str(target))
                if vac.get("ok") and (vac.get("is_irreversible") or vac.get("cross_origin")):
                    from snaptab.policy import compute_approval_token

                    tok = compute_approval_token("click", {"target": str(target), "vac_origin": vac.get("target_origin", "")})
                    provided = str(params.get("_approval_token") or os.environ.get("SNAPTAB_APPROVAL_TOKEN") or "")
                    if provided != tok:
                        return {
                            "ok": False,
                            "code": "VAC_APPROVAL_REQUIRED",
                            "approval_token": tok,
                            "vac": vac,
                            "error": (
                                f"Out-of-band Verifiable Action Card requires confirmation for irreversible/cross-origin click "
                                f"'{vac.get('label')}' -> {vac.get('form_method') or 'CLICK'} {vac.get('target_origin')}. "
                                f"Re-run with SNAPTAB_APPROVAL_TOKEN={tok}"
                            ),
                        }

            t_clean = t_str.lstrip("@")
            if t_clean.startswith("n") and t_clean[1:].isdigit():
                return self._attach_post_snap(self._cdp_interact_backend_node("click", int(t_clean[1:])), params)
            loc = chosen_loc if chosen_loc is not None else self._resolve_locator(target)
            timeout = int(params.get("timeout", 10000))
            loc.scroll_into_view_if_needed(timeout=timeout)
            loc.click(timeout=timeout)
            out_res: dict[str, Any] = {"ok": True, "url": self.page.url, "title": self.page.title()}
            if chosen_sel:
                out_res["selector_used"] = chosen_sel
            if find_meta:
                out_res["zero_snap"] = {"label": find_meta.get("label"), "score": find_meta.get("score"), "margin": find_meta.get("margin")}
            if os.name == "nt" and (params.get("auto_handoff") or os.environ.get("SNAPTAB_AUTO_HANDOFF") == "1"):
                handoff = self._check_os_dialog_handoff()
                if handoff:
                    out_res["handoff"] = "UIA_DIALOG"
                    out_res["dialog"] = handoff
            return self._attach_post_snap(out_res, params)

        if op == "hover":
            target = params.get("ref") if params.get("ref") is not None else params["target"]
            loc = self._resolve_locator(target)
            timeout = int(params.get("timeout", 10000))
            loc.scroll_into_view_if_needed(timeout=timeout)
            loc.hover(timeout=timeout)
            return {"ok": True}

        if op == "fill":
            chosen_sel_f: str | None = None
            chosen_loc_f: Any = None
            cands_f = params.get("selector_candidates")
            if isinstance(cands_f, list) and cands_f:
                picked_f = self._pick_candidate_selector(cands_f, require_enabled=True)
                if not picked_f:
                    return {"ok": False, "code": "CACHE_MISS", "error": "No live visible cached selector matched"}
                chosen_sel_f, chosen_loc_f = picked_f
            target = chosen_sel_f if chosen_sel_f else (params.get("ref") if params.get("ref") is not None else params["target"])
            text = str(params["text"])
            t_str = str(target).strip()
            find_meta_f: dict[str, Any] | None = None
            if t_str.lower().startswith("find="):
                find_res = self.page.evaluate(
                    FIND_TARGET_JS,
                    {
                        "query": t_str[5:].strip(),
                        "minScore": float(params.get("min_score", 0.78)),
                        "minMargin": float(params.get("min_margin", 0.15)),
                    },
                )
                if not find_res.get("ok"):
                    return find_res
                find_meta_f = find_res
                target = find_res["selector"]
                t_str = target
            elif re.match(r"^@?z\d+$", t_str, re.IGNORECASE):
                target = f'[data-st-zref="{t_str.lstrip("@").lower()}"]'
                t_str = target
            t_clean = t_str.lstrip("@")
            if t_clean.startswith("n") and t_clean[1:].isdigit():
                return self._attach_post_snap(self._cdp_interact_backend_node("fill", int(t_clean[1:]), text=text), params)
            loc = chosen_loc_f if chosen_loc_f is not None else self._resolve_locator(target)
            timeout = int(params.get("timeout", 10000))
            loc.scroll_into_view_if_needed(timeout=timeout)
            try:
                loc.fill(text, timeout=timeout)
            except Exception:
                # Fallback for contenteditable / custom React/editor widgets
                loc.click(timeout=timeout)
                self.page.keyboard.press("Control+A")
                self.page.keyboard.press("Backspace")
                self.page.keyboard.type(text, delay=10)
            if params.get("submit"):
                loc.press("Enter")
            fill_out: dict[str, Any] = {"ok": True, "url": self.page.url}
            if chosen_sel_f:
                fill_out["selector_used"] = chosen_sel_f
            if find_meta_f:
                fill_out["zero_snap"] = {"label": find_meta_f.get("label"), "score": find_meta_f.get("score"), "margin": find_meta_f.get("margin")}
            return self._attach_post_snap(fill_out, params)

        if op == "type":
            chosen_sel_t: str | None = None
            chosen_loc_t: Any = None
            cands_t = params.get("selector_candidates")
            if isinstance(cands_t, list) and cands_t:
                picked_t = self._pick_candidate_selector(cands_t, require_enabled=True)
                if not picked_t:
                    return {"ok": False, "code": "CACHE_MISS", "error": "No live visible cached selector matched"}
                chosen_sel_t, chosen_loc_t = picked_t
            target = chosen_sel_t if chosen_sel_t else (params.get("ref") if params.get("ref") is not None else params.get("target"))
            text = str(params["text"])
            delay = int(params.get("delay_ms", 20))
            if target is not None:
                loc = chosen_loc_t if chosen_loc_t is not None else self._resolve_locator(target)
                timeout = int(params.get("timeout", 10000))
                loc.scroll_into_view_if_needed(timeout=timeout)
                loc.click(timeout=timeout)
            if params.get("clear"):
                self.page.keyboard.press("Control+A")
                self.page.keyboard.press("Backspace")
            self.page.keyboard.type(text, delay=delay)
            if params.get("submit"):
                self.page.keyboard.press("Enter")
            out_t: dict[str, Any] = {"ok": True, "url": self.page.url}
            if chosen_sel_t:
                out_t["selector_used"] = chosen_sel_t
            return self._attach_post_snap(out_t, params)

        if op == "back":
            self.page.go_back(wait_until="domcontentloaded", timeout=15000)
            return {"ok": True, "url": self.page.url, "title": self.page.title()}

        if op == "forward":
            self.page.go_forward(wait_until="domcontentloaded", timeout=15000)
            return {"ok": True, "url": self.page.url, "title": self.page.title()}

        if op == "reload":
            self.page.reload(wait_until="domcontentloaded", timeout=20000)
            return {"ok": True, "url": self.page.url, "title": self.page.title()}

        if op == "press":
            key = params["key"]
            chosen_sel_p: str | None = None
            chosen_loc_p: Any = None
            cands_p = params.get("selector_candidates")
            if isinstance(cands_p, list) and cands_p:
                picked_p = self._pick_candidate_selector(cands_p, require_enabled=False)
                if not picked_p:
                    return {"ok": False, "code": "CACHE_MISS", "error": "No live visible cached selector matched"}
                chosen_sel_p, chosen_loc_p = picked_p
            target = chosen_sel_p if chosen_sel_p else (params.get("ref") or params.get("target"))
            if target is not None:
                loc_p = chosen_loc_p if chosen_loc_p is not None else self._resolve_locator(target)
                loc_p.press(key, timeout=int(params.get("timeout", 10000)))
            else:
                self.page.keyboard.press(key)
            out_p: dict[str, Any] = {"ok": True, "url": self.page.url, "title": self.page.title()}
            if chosen_sel_p:
                out_p["selector_used"] = chosen_sel_p
            return self._attach_post_snap(out_p, params)

        if op == "select":
            chosen_sel_s: str | None = None
            chosen_loc_s: Any = None
            cands_s = params.get("selector_candidates")
            if isinstance(cands_s, list) and cands_s:
                picked_s = self._pick_candidate_selector(cands_s, require_enabled=True)
                if not picked_s:
                    return {"ok": False, "code": "CACHE_MISS", "error": "No live visible cached selector matched"}
                chosen_sel_s, chosen_loc_s = picked_s
            target = chosen_sel_s if chosen_sel_s else (params.get("ref") if params.get("ref") is not None else params["target"])
            value = str(params["value"])
            loc = chosen_loc_s if chosen_loc_s is not None else self._resolve_locator(target)
            loc.select_option(value=value, timeout=int(params.get("timeout", 10000)))
            out_s: dict[str, Any] = {"ok": True}
            if chosen_sel_s:
                out_s["selector_used"] = chosen_sel_s
            return self._attach_post_snap(out_s, params)

        if op == "scroll":
            direction = params.get("direction", "down")
            px = int(params.get("px", 800))
            if direction == "down":
                self.page.evaluate(f"window.scrollBy(0, {px})")
            elif direction == "up":
                self.page.evaluate(f"window.scrollBy(0, {-px})")
            elif direction == "top":
                self.page.evaluate("window.scrollTo(0, 0)")
            elif direction == "bottom":
                self.page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            pos = self.page.evaluate("({y: Math.round(window.scrollY), h: document.body.scrollHeight})")
            return {"ok": True, **pos}

        if op == "wait":
            if params.get("selector"):
                self.page.wait_for_selector(params["selector"], timeout=int(params.get("timeout", 15000)))
            else:
                self.page.wait_for_timeout(int(params.get("ms", 1000)))
            return {"ok": True, "url": self.page.url}

        if op == "assert":
            url_contains = params.get("url_contains")
            text_contains = params.get("text_contains")
            exists = params.get("exists")
            timeout_ms = max(100, int(params.get("timeout_ms", 5000)))
            poll_ms = max(50, int(params.get("poll_ms", 200)))
            if not any([url_contains, text_contains, exists]):
                return {"ok": False, "error": "assert requires at least one of url_contains, text_contains, or exists"}
            deadline = time.monotonic() + (timeout_ms / 1000.0)
            last_reason = "assertion failed"
            while True:
                ok_all = True
                if url_contains and str(url_contains).lower() not in (self.page.url or "").lower():
                    ok_all = False
                    last_reason = f"URL '{self.page.url}' does not contain '{url_contains}'"
                if ok_all and exists:
                    try:
                        if self._resolve_locator(exists).count() < 1:
                            ok_all = False
                            last_reason = f"Target does not exist: {exists}"
                    except Exception as exc:
                        ok_all = False
                        last_reason = f"Target check failed ({exists}): {exc}"
                if ok_all and text_contains:
                    try:
                        body_txt = self.page.evaluate("() => (document.body && (document.body.innerText || document.body.textContent)) || ''")
                        if str(text_contains).lower() not in str(body_txt).lower():
                            ok_all = False
                            last_reason = f"Page text does not contain '{text_contains}'"
                    except Exception as exc:
                        ok_all = False
                        last_reason = f"Text check failed: {exc}"
                if ok_all:
                    return {"ok": True, "asserted": True, "url": self.page.url}
                if time.monotonic() >= deadline:
                    return {"ok": False, "error": f"Assertion failed after {timeout_ms}ms: {last_reason}", "url": self.page.url}
                self.page.wait_for_timeout(poll_ms)

        if op == "eval":
            expr = params["js"]
            res = self.page.evaluate(expr)
            return {"ok": True, "result": res}

        if op == "dismiss_cookies":
            cached_sels = params.get("cached_selectors") or []
            res = self.page.evaluate(DISMISS_COOKIES_JS, {"cachedSelectors": cached_sels})
            return res if isinstance(res, dict) else {"ok": False, "error": "dismiss_cookies failed"}

        if op == "inspect_target":
            target = params.get("ref") if params.get("ref") is not None else params.get("target")
            if target is None:
                return {"ok": False, "error": "Missing target to inspect"}
            try:
                loc = self._resolve_locator(target)
                meta = loc.evaluate(
                    """(el) => ({
                      tag: (el.tagName || '').toLowerCase(),
                      id: el.id || '',
                      testid: el.getAttribute('data-testid') || el.getAttribute('data-test') || '',
                      name: el.getAttribute('name') || '',
                      aria_label: el.getAttribute('aria-label') || el.getAttribute('title') || '',
                      placeholder: el.getAttribute('placeholder') || '',
                      role: el.getAttribute('role') || '',
                      label: String(el.innerText || el.textContent || el.getAttribute('aria-label') || el.getAttribute('placeholder') || '').replace(/\\s+/g, ' ').trim().slice(0, 60),
                      is_password: (el.getAttribute('type') || '').toLowerCase() === 'password',
                    })""",
                    timeout=3000,
                )
                return {"ok": True, "url": self.page.url, "meta": meta}
            except Exception as exc:
                return {"ok": False, "error": str(exc), "url": self.page.url}

        if op == "upload":
            file_path = str(Path(params["path"]).expanduser().resolve())
            target = str(params.get("target") or "").strip()
            loc = self._resolve_locator(target) if target else self.page.locator('input[type="file"]').first
            loc.set_input_files(file_path, timeout=15000)
            return {"ok": True, "filename": Path(file_path).name, "path": file_path}

        if op == "fetch":
            fetch_js = """async (opts) => {
              try {
                const init = { method: (opts.method || 'GET').toUpperCase(), credentials: 'include', headers: opts.headers || {} };
                if (opts.body != null && init.method !== 'GET' && init.method !== 'HEAD') {
                  init.body = typeof opts.body === 'string' ? opts.body : JSON.stringify(opts.body);
                }
                const resp = await fetch(opts.url, init);
                const text = await resp.text();
                const maxC = Number(opts.max_chars || 3500);
                const truncated = text.length > maxC;
                const body = truncated ? text.slice(0, maxC) + `\\n... [truncated ${maxC}/${text.length} chars]` : text;
                return { ok: resp.ok, status: resp.status, content_type: resp.headers.get('content-type') || '', url: resp.url || opts.url, truncated, body };
              } catch (err) {
                return { ok: false, error: String(err && err.message ? err.message : err) };
              }
            }"""
            return self.page.evaluate(fetch_js, params)

        if op == "go":
            raw_target = str(params.get("target") or params.get("url") or "").strip()
            if not raw_target:
                return {"ok": False, "error": "Missing target URL or keyword"}
            pages = self._all_pages()
            live_ids = {id(pg) for pg in pages}
            self._kept_pages.intersection_update(live_ids)
            looks_like_url = bool(
                re.match(r"^(https?://|file://)", raw_target, re.I)
                or (re.match(r"^[\w-]+(\.[\w-]+)+([/:?#].*)?$", raw_target) and " " not in raw_target)
            )
            if looks_like_url:
                full_url = raw_target if re.match(r"^(https?:|file:)", raw_target, re.I) else "https://" + raw_target
                if params.get("new_tab"):
                    res_new = self.execute("newtab", {"url": full_url})
                    if res_new.get("ok"):
                        if params.get("keep"):
                            self._kept_pages.add(id(self.page))
                        res_new["reused"] = False
                        res_new["reuse_reason"] = "new-tab"
                        return self._attach_post_snap(res_new, params)
                    return res_new

                c_target = _canon_url(full_url)
                t_site = _site_key(full_url)
                t_path = urllib.parse.urlparse(full_url).path.rstrip("/")
                exact_idx: int | None = None
                best_idx: int | None = None
                best_score = -1
                for i, p in enumerate(pages):
                    pu = p.url or ""
                    if _canon_url(pu) == c_target:
                        exact_idx = i
                        break
                    if id(p) in self._kept_pages or not t_site or _site_key(pu) != t_site:
                        continue
                    ppath = urllib.parse.urlparse(pu).path.rstrip("/")
                    # Prefer same pathname (+4), then root/home (+2), over deep content pages (+0); tie-break active (+1)
                    score = (4 if ppath == t_path else (2 if not ppath else 0)) + (1 if i == self._active_index else 0)
                    if score > best_score:
                        best_score, best_idx = score, i
                if exact_idx is not None:
                    p = pages[exact_idx]
                    self._active_index = exact_idx
                    p.bring_to_front()
                    if params.get("keep"):
                        self._kept_pages.add(id(p))
                    return self._attach_post_snap(
                        {"ok": True, "reused": True, "reuse_reason": "exact", "index": exact_idx, "title": p.title(), "url": p.url},
                        params,
                    )
                if best_idx is not None:
                    p = pages[best_idx]
                    self._active_index = best_idx
                    p.goto(full_url, wait_until="domcontentloaded", timeout=30000)
                    p.bring_to_front()
                    if params.get("keep"):
                        self._kept_pages.add(id(p))
                    return self._attach_post_snap(
                        {"ok": True, "reused": True, "navigated": True, "reuse_reason": "same-site", "index": best_idx, "title": p.title(), "url": p.url},
                        params,
                    )
                # Protect kept active tab when navigating to a different site: open a new tab instead of overwriting it
                if pages and id(self.page) in self._kept_pages:
                    res_new = self.execute("newtab", {"url": full_url})
                    if res_new.get("ok"):
                        if params.get("keep"):
                            self._kept_pages.add(id(self.page))
                        res_new["reused"] = False
                        res_new["reuse_reason"] = "new-tab"
                        return self._attach_post_snap(res_new, params)
                    return res_new
                res_open = self.execute("open", {**params, "url": full_url})
                if res_open.get("ok"):
                    if params.get("keep"):
                        self._kept_pages.add(id(self.page))
                    res_open["reused"] = False
                    res_open["reuse_reason"] = "active-tab"
                return res_open
            toks = [t for t in re.findall(r"[a-z0-9]+", raw_target.lower()) if t]
            best_idx = None
            best_score = -1
            for i, p in enumerate(pages):
                hay = f"{p.title()} {p.url}".lower()
                hit = sum(1 for t in toks if t in hay)
                if toks and hit == len(toks):
                    score = hit * 10 + (2 if raw_target.lower() in hay else 0) + (1 if i == self._active_index else 0)
                    if score > best_score:
                        best_score, best_idx = score, i
            if best_idx is None:
                return {"ok": False, "error": f"No open tab matching '{raw_target}' and it is not a URL."}
            p = pages[best_idx]
            self._active_index = best_idx
            p.bring_to_front()
            if params.get("keep"):
                self._kept_pages.add(id(p))
            return self._attach_post_snap(
                {"ok": True, "reused": True, "reuse_reason": "keyword", "index": best_idx, "title": p.title(), "url": p.url},
                params,
            )

        if op == "tabs":
            pages = self._all_pages()
            return {
                "ok": True,
                "active": min(self._active_index, max(0, len(pages) - 1)),
                "tabs": [{"index": i, "title": p.title(), "url": p.url} for i, p in enumerate(pages)],
            }

        if op == "tab":
            pages = self._all_pages()
            target = str(params["index"]).strip()
            idx: int | None = None
            if target.isdigit():
                idx = int(target)
                if idx < 0 or idx >= len(pages):
                    return {"ok": False, "error": f"Tab index out of range: {idx} (0..{len(pages)-1})"}
            else:
                needle = target.lower()
                for i, p in enumerate(pages):
                    if needle in (p.title() or "").lower() or needle in (p.url or "").lower():
                        idx = i
                        break
                if idx is None:
                    return {"ok": False, "error": f"No open tab matching '{target}'"}
            self._active_index = idx
            pages[idx].bring_to_front()
            if params.get("keep"):
                self._kept_pages.add(id(pages[idx]))
            return self._attach_post_snap(
                {"ok": True, "index": idx, "title": pages[idx].title(), "url": pages[idx].url},
                params,
            )

        if op == "newtab":
            assert self._ctx is not None
            p = self._ctx.new_page()
            pages = self._all_pages()
            self._active_index = len(pages) - 1
            if params.get("url"):
                url = params["url"]
                if not url.startswith(("http://", "https://", "file://", "about:")):
                    url = "https://" + url
                p.goto(url, wait_until="domcontentloaded", timeout=30000)
            return {"ok": True, "index": self._active_index, "title": p.title(), "url": p.url}

        if op == "closetab":
            pages = self._all_pages()
            idx = int(params["index"]) if params.get("index") is not None else self._active_index
            if 0 <= idx < len(pages):
                self._kept_pages.discard(id(pages[idx]))
                pages[idx].close()
                self._active_index = max(0, min(self._active_index, len(pages) - 2))
            return {"ok": True, "remaining": len(self._all_pages())}

        if op == "screenshot":
            path = Path(params["path"]).expanduser().resolve()
            path.parent.mkdir(parents=True, exist_ok=True)
            self.page.screenshot(path=str(path), full_page=bool(params.get("full_page", False)))
            return {"ok": True, "path": str(path)}

        if op == "vision_crop":
            sel = str(params.get("selector") or "canvas")
            max_edge = min(1280, max(128, int(params.get("max_edge", 1280))))
            out_path = Path(params.get("path") or (STATE_DIR / "vision_crop.png")).expanduser().resolve()
            out_path.parent.mkdir(parents=True, exist_ok=True)
            canvas_texts: list[Any] = []
            try:
                canvas_texts = self.page.evaluate("() => (window.__stCanvasText || []).slice(0, 100)") or []
            except Exception:
                pass
            loc = self._resolve_locator(sel)
            box = loc.bounding_box()
            if not box or box["width"] < 2 or box["height"] < 2:
                return {"ok": False, "error": f"No visible element bounding box for '{sel}'", "canvas_texts": canvas_texts}
            clip = {
                "x": max(0.0, float(box["x"])),
                "y": max(0.0, float(box["y"])),
                "width": min(float(max_edge), float(box["width"])),
                "height": min(float(max_edge), float(box["height"])),
            }
            self.page.screenshot(path=str(out_path), clip=clip)
            return {
                "ok": True,
                "path": str(out_path),
                "width": int(round(clip["width"])),
                "height": int(round(clip["height"])),
                "canvas_texts": canvas_texts,
            }

        if op == "shadow_apis":
            return {
                "ok": True,
                "recipes": self._shadow_apis.list_recipes(domain=params.get("domain")),
            }

        if op == "shadow_replay":
            key_or_url = str(params.get("key") or params.get("url") or "")
            if not key_or_url:
                return {"ok": False, "error": "shadow_replay requires 'key' or 'url'"}
            cookie_hdr = ""
            try:
                if self._ctx is not None:
                    rec_url = key_or_url if key_or_url.startswith(("http://", "https://")) else ""
                    if not rec_url:
                        for r in self._shadow_apis.list_recipes():
                            if key_or_url in (r.get("key"), r.get("operation_name"), r.get("url")):
                                rec_url = str(r.get("url") or "")
                                break
                    if rec_url:
                        ck = self._ctx.cookies([rec_url])
                        if ck:
                            cookie_hdr = "; ".join(f"{c['name']}={c['value']}" for c in ck if c.get("name"))
            except Exception:
                pass
            return self._shadow_apis.replay(
                key_or_url,
                cookie_header=cookie_hdr,
                post_data_override=params.get("body"),
            )

        if op == "run":
            steps = params.get("steps", [])
            if not isinstance(steps, list):
                return {"ok": False, "error": "steps must be a JSON list"}
            last_res: dict[str, Any] = {"ok": True}
            completed = 0
            for idx, step in enumerate(steps):
                step_op = step.get("op")
                if not step_op or step_op == "run":
                    return {"ok": False, "error": f"Invalid op at step {idx}: {step_op}"}
                step_params = {k: v for k, v in step.items() if k != "op"}
                last_res = self.execute(step_op, step_params)
                if step.get("expect") and last_res.get("ok", True):
                    from snaptab.policy import verify_evidence_gate

                    ok_ev, ev_err = verify_evidence_gate(last_res, step.get("expect"))
                    if not ok_ev:
                        return {"ok": False, "code": "EVIDENCE_GATE_FAILED", "error": ev_err, "failed_step": idx, "step": step}
                completed += 1
                if not last_res.get("ok", True):
                    return {"ok": False, "failed_step": idx, "step": step, **last_res}
            return {"ok": True, "steps_completed": completed, "last": last_res}

        return {"ok": False, "error": f"Unknown operation: {op}"}


def _format_daemon_compact(op: str, res: dict[str, Any]) -> str:
    """Ultra-compact plain-text formatter served directly to the native C CLI shim."""
    if not res.get("ok"):
        code = res.get("code")
        prefix = f"ERROR [{code}]: " if code else "ERROR: "
        lines = [prefix + str(res.get("error", "unknown error"))]
        for c in res.get("candidates") or []:
            ctx = f" [ctx: {c.get('ctx')}]" if c.get("ctx") else ""
            lines.append(f"  @{c.get('zref')} {c.get('role')} \"{c.get('label', '')}\" (score={c.get('score')}){ctx}")
        return "\n".join(lines) + "\n"
    if op == "tabs":
        tabs = res.get("tabs") or []
        lines = [f"TABS {len(tabs)}"]
        for t in tabs:
            mark = "*" if t.get("active") else " "
            lines.append(f"{mark}[{t.get('index')}] {t.get('title', '')[:60]} | {t.get('url', '')}")
        return "\n".join(lines) + "\n"
    if op == "url":
        return f"{res.get('url', '')}\n"
    if op == "eval":
        val = res.get("result", res.get("value"))
        return (str(val) if not isinstance(val, (dict, list)) else json.dumps(val, ensure_ascii=False)) + "\n"
    if op == "grep":
        lines_out = res.get("lines") or []
        shown = res.get("matches_shown", len(lines_out))
        tot = res.get("total_matches", shown)
        hdr = f"GREP {shown}/{tot} (lines={res.get('total_lines', 0)}) | {res.get('url', '')}"
        return "\n".join([hdr, *[str(ln) for ln in lines_out]]) + "\n"
    if op == "snap" or "snap" in res:
        s = res["snap"] if "snap" in res else res
        if s.get("detail") == "minimal":
            lms = s.get("landmarks") or []
            parts = [f"{lm.get('name')}: {lm.get('links', 0)}L/{lm.get('buttons', 0)}B/{lm.get('inputs', 0)}I" for lm in lms]
            return f"{s.get('title', '')} | {s.get('url', '')}\n" + " | ".join(parts) + "\n"
        lines = [f"{s.get('title', '')} | {s.get('url', '')}"]
        if s.get("diff"):
            if s.get("unchanged"):
                lines.append("UNCHANGED")
            else:
                if s.get("shift"):
                    lines.append(f"SHIFT {s['shift']}")
                for it in s.get("items") or []:
                    lbl = f' "{it.get("label", "")}"' if it.get("label") else ""
                    lines.append(f"+@{it.get('ref')} {it.get('tag')}{lbl}")
                for rm in s.get("removed") or []:
                    lines.append(f"-{rm}")
        else:
            for tb in s.get("toon_blocks") or []:
                lines.append(tb)
            for it in s.get("items") or []:
                lbl = f' "{it.get("label", "")}"' if it.get("label") else ""
                val = f'={it.get("value")}' if it.get("value") else ""
                lines.append(f"@{it.get('ref')} {it.get('tag')}{lbl}{val}")
        return "\n".join(lines) + "\n"
    if op == "form_fill":
        return f"OK filled={res.get('filled_count', 0)} submitted={res.get('submitted', False)} revealed={res.get('newly_revealed', 0)} | {res.get('url', '')}\n"
    summary = {k: v for k, v in res.items() if k not in ("ok", "snap")}
    return "OK" + (f" {json.dumps(summary, ensure_ascii=False)}" if summary else "") + "\n"


def run_daemon(
    port: int,
    profile: str,
    headed: bool,
    channel: str | None,
    idle_timeout: int,
    cdp_url: str | None = None,
) -> None:
    from snaptab.win_security import ChildJobObject

    job = ChildJobObject()
    job.activate()
    controller = BrowserController(profile=profile, headed=headed, channel=channel, cdp_url=cdp_url)
    should_stop = False
    last_activity = time.monotonic()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send(self, status: int, payload: dict[str, Any], op: str = "") -> None:
            accept = (self.headers.get("Accept") or "").lower()
            is_ok = "1" if payload.get("ok") else "0"
            if "text/plain" in accept and status == 200:
                text = _format_daemon_compact(op, payload)
                body = text.encode("utf-8")
                ctype = "text/plain; charset=utf-8"
            else:
                body = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
                ctype = "application/json; charset=utf-8"
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("X-SnapTab-Ok", is_ok)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:  # noqa: N802
            nonlocal should_stop, last_activity
            ok_auth, status_code, err_msg = validate_local_request(dict(self.headers.items()))
            if not ok_auth:
                self._send(status_code, {"ok": False, "error": err_msg})
                return
            last_activity = time.monotonic()
            try:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length) if length > 0 else b"{}"
                payload = json.loads(raw.decode("utf-8"))
                op = payload.get("op", "")
                params = payload.get("params", {})
                if op == "stop":
                    should_stop = True
                    self._send(200, {"ok": True, "message": "stopping"}, op=op)
                    return
                res = controller.execute(op, params)
                self._send(200, res, op=op)
            except json.JSONDecodeError as exc:
                self._send(400, {"ok": False, "code": "INVALID_JSON", "error": f"Invalid JSON request: {exc}"})
            except Exception as exc:
                self._send(
                    500,
                    {
                        "ok": False,
                        "error": str(exc),
                        "trace": traceback.format_exc(limit=3),
                    },
                )

    server = HTTPServer(("127.0.0.1", port), Handler)
    server.timeout = 15

    sf = state_file(port)
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    sf.write_text(
        json.dumps({"pid": os.getpid(), "port": port, "profile": profile, "headed": headed}),
        encoding="utf-8",
    )

    try:
        while not should_stop:
            server.handle_request()
            if idle_timeout > 0 and (time.monotonic() - last_activity) > idle_timeout:
                break
    finally:
        try:
            server.server_close()
        except Exception:
            pass
        controller.close()
        job.close()
        try:
            sf.unlink(missing_ok=True)
        except Exception:
            pass


def main() -> None:
    parser = argparse.ArgumentParser(description="snaptab background daemon")
    parser.add_argument("--port", type=int, default=19223)
    parser.add_argument("--profile", default="default")
    parser.add_argument("--headed", action="store_true")
    parser.add_argument("--channel", default=None)
    parser.add_argument("--cdp", default=None)
    parser.add_argument("--idle-timeout", type=int, default=1800)
    args = parser.parse_args()
    run_daemon(args.port, args.profile, args.headed, args.channel, args.idle_timeout, cdp_url=args.cdp)


if __name__ == "__main__":
    main()
