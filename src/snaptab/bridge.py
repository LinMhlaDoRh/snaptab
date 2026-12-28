"""Local WebSocket + HTTP bridge daemon for the SnapTab MV3 Chrome/Edge/Brave extension.

Zero CDP prompts, zero automation banners: the browser extension connects outbound to
ws://127.0.0.1:19226, and the snaptab CLI sends commands to http://127.0.0.1:19225.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import secrets
import uuid
from pathlib import Path
from typing import Any

from websockets.asyncio.server import ServerConnection, serve

from snaptab.config import (
    DEFAULT_BRIDGE_HTTP_PORT,
    DEFAULT_BRIDGE_WS_PORT,
    PINNED_EXTENSION_ID,
    STATE_DIR,
    get_auth_token,
    validate_local_request,
)
from snaptab.dom import SnapRingBuffer, collapse_repeated_items, fold_repeating_cards_toon


class ExtensionBridge:
    def __init__(self) -> None:
        self.clients: dict[str, ServerConnection] = {}  # browser_name -> ws
        self.pending: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self.ring = SnapRingBuffer(maxlen=32, db_path=STATE_DIR / "ring-bridge.sqlite")
        self.stop_event = asyncio.Event()

    async def ws_handler(self, ws: ServerConnection) -> None:
        req = getattr(ws, "request", None)
        origin = (req.headers.get("Origin", "") if req and getattr(req, "headers", None) else "").strip().lower()
        allow_unpinned = os.environ.get("SNAPTAB_ALLOW_UNPINNED_EXT") == "1"
        if origin:
            if not origin.startswith(("chrome-extension://", "extension://", "moz-extension://")):
                await ws.close(1008, "Forbidden origin")
                return
            if origin.startswith("chrome-extension://") and not allow_unpinned:
                ext_id = origin[len("chrome-extension://") :].split("/", 1)[0]
                if ext_id != PINNED_EXTENSION_ID.lower():
                    await ws.close(1008, "Unpinned extension origin")
                    return
        # Non-browser clients (empty Origin) MUST always authenticate with the local auth token
        require_ws_token = (os.environ.get("SNAPTAB_REQUIRE_WS_TOKEN") == "1") or (not origin)
        browser_name = "chrome"
        authed = False
        try:
            async for raw in ws:
                try:
                    msg = json.loads(raw)
                except Exception:
                    continue
                mtype = msg.get("type")
                if mtype == "hello":
                    provided_tok = str(msg.get("token") or "")
                    if provided_tok:
                        if not secrets.compare_digest(provided_tok, get_auth_token()):
                            await ws.close(1008, "Invalid bridge auth token")
                            return
                    elif require_ws_token:
                        await ws.close(1008, "Missing bridge auth token")
                        return
                    authed = True
                    browser_name = str(msg.get("browser") or "chrome").lower()
                    self.clients[browser_name] = ws
                    continue
                if not authed:
                    await ws.close(1008, "Handshake required")
                    return
                if mtype in ("heartbeat", "pong"):
                    continue
                req_id = msg.get("id")
                if req_id and req_id in self.pending:
                    fut = self.pending.pop(req_id)
                    if not fut.done():
                        fut.set_result(msg)
        except Exception:
            pass
        finally:
            if self.clients.get(browser_name) is ws:
                self.clients.pop(browser_name, None)

    def _pick_client(self, browser: str | None) -> tuple[str | None, ServerConnection | None]:
        if browser:
            b = browser.lower()
            if b == "msedge":
                b = "edge"
            ws = self.clients.get(b)
            return (b, ws) if ws is not None else (None, None)
        for name in ("chrome", "edge", "brave"):
            if name in self.clients:
                return name, self.clients[name]
        if self.clients:
            name = next(iter(self.clients))
            return name, self.clients[name]
        return None, None

    async def dispatch(self, op: str, params: dict[str, Any], browser: str | None = None) -> dict[str, Any]:
        if op == "bridge_status":
            return {
                "ok": True,
                "bridge": True,
                "browsers": sorted(self.clients.keys()),
                "connected": len(self.clients) > 0,
            }
        if op == "stop":
            self.stop_event.set()
            return {"ok": True, "message": "bridge stopping"}

        if op == "run":
            steps = params.get("steps") or []
            if not isinstance(steps, list):
                return {"ok": False, "error": "steps must be a list"}
            last: dict[str, Any] = {"ok": True}
            completed = 0
            for idx, step in enumerate(steps):
                if not isinstance(step, dict):
                    return {"ok": False, "failed_step": idx, "error": "each step must be a JSON object"}
                step_op = str(step.get("op") or "")
                if not step_op or step_op == "run":
                    return {"ok": False, "failed_step": idx, "error": f"Invalid op at step {idx}: {step_op}"}
                step_params = {k: v for k, v in step.items() if k != "op"}
                last = await self.dispatch(step_op, step_params, browser=browser)
                completed += 1
                if not last or not last.get("ok", True):
                    return {"ok": False, "failed_step": idx, "step": step, **(last or {})}
            return {"ok": True, "steps_completed": completed, "last": last}

        name, ws = self._pick_client(browser)
        if ws is None:
            want = f" ({browser})" if browser else ""
            return {
                "ok": False,
                "code": "NO_EXTENSION",
                "error": f"No SnapTab Bridge extension connected{want}. Connected browsers: {sorted(self.clients.keys())}",
            }

        from snaptab.policy import (
            get_policy_engine,
            parse_observation_ref,
            resolve_secret_placeholders,
            validate_snap_id,
        )

        # Look up latest snap_id / URL for this browser (best-effort across active tab)
        tab_hint = f"{name}:{params.get('tab_id', 'default')}"
        latest_snap_id = self.ring.get_latest_snap_id(tab_hint)
        latest_url = self.ring.get_latest_url(tab_hint)
        if not latest_snap_id:
            for k in list(self.ring._ring.keys()):
                if k.startswith(f"{name}:"):
                    latest_snap_id = self.ring.get_latest_snap_id(k)
                    latest_url = self.ring.get_latest_url(k)

        eff_params = dict(params)
        for key in ("ref", "target"):
            if eff_params.get(key) is not None:
                req_sid, normalized_ref = parse_observation_ref(eff_params[key])
                if req_sid:
                    ok_sid, err_sid = validate_snap_id(req_sid, latest_snap_id)
                    if not ok_sid:
                        return {"ok": False, "code": "STALE_REF", "error": err_sid}
                    eff_params[key] = normalized_ref

        pe = get_policy_engine()
        if op != "ping":
            is_tainted = bool(eff_params.get("_tainted")) or any(
                isinstance(v, str) and ("UNTRUSTED_WEB_DATA" in v or "UNTRUSTED_WEB_CONTENT" in v)
                for v in eff_params.values()
            )
            verdict = pe.evaluate(op, eff_params, current_url=latest_url, snap_id=latest_snap_id, tainted=is_tainted)
            if not verdict.get("allowed", True):
                return {
                    "ok": False,
                    "code": verdict.get("code", "POLICY_FORBID"),
                    "error": verdict.get("error", "Operation denied by policy"),
                    **({"approval_token": verdict["approval_token"]} if verdict.get("approval_token") else {}),
                }
        try:
            resolved_params, _ = resolve_secret_placeholders(eff_params)
        except KeyError as exc:
            return {"ok": False, "code": "MISSING_SECRET", "error": str(exc)}

        pe.log_wal("intent", op, eff_params, snap_id=latest_snap_id)
        req_id = uuid.uuid4().hex
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self.pending[req_id] = fut
        want_diff = bool(resolved_params.get("diff"))
        want_snap = bool(resolved_params.get("snap")) and op in ("click", "fill", "type", "select", "press", "tab")
        try:
            await ws.send(json.dumps({"id": req_id, "op": op, "params": resolved_params}, ensure_ascii=False))
            res = await asyncio.wait_for(fut, timeout=35.0)
            pe.log_wal("done" if res.get("ok") else "error", op, eff_params, ok=bool(res.get("ok")), snap_id=latest_snap_id)
            res.pop("id", None)
            if op == "ping":
                res["browser"] = name
                res["browsers"] = sorted(self.clients.keys())
            elif op == "screenshot" and res.get("ok") and res.get("data_url"):
                data_url = str(res.pop("data_url"))
                b64 = data_url.split(",", 1)[1] if "," in data_url else data_url
                out_path = Path(params["path"]).expanduser().resolve()
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_bytes(base64.b64decode(b64))
                res["path"] = str(out_path)
            elif op == "snap" and res.get("ok"):
                if not params.get("all") and isinstance(res.get("items"), list):
                    rem, toon_blocks = fold_repeating_cards_toon(res["items"])
                    if toon_blocks:
                        res["toon_blocks"] = toon_blocks
                    res["items"] = collapse_repeated_items(rem)
                    res["shown"] = len(res["items"])
                tab_key = f"{name}:{res.get('tab_id', 'default')}"
                self.ring.record(tab_key, res, is_action=bool(params.get("_from_action")))
                since_seq = params.get("since")
                if want_diff or since_seq is not None:
                    res = self.ring.diff_from(
                        tab_key,
                        res,
                        since_seq=int(since_seq) if since_seq is not None else None,
                    )
            elif op in ("open", "go") and params.get("snap") and isinstance(res.get("snap"), dict) and res["snap"].get("ok"):
                if not params.get("all") and isinstance(res["snap"].get("items"), list):
                    rem, toon_blocks = fold_repeating_cards_toon(res["snap"]["items"])
                    if toon_blocks:
                        res["snap"]["toon_blocks"] = toon_blocks
                    res["snap"]["items"] = collapse_repeated_items(rem)
                    res["snap"]["shown"] = len(res["snap"]["items"])
                tab_key = f"{name}:{res['snap'].get('tab_id', 'default')}"
                self.ring.record(tab_key, res["snap"])
            elif (want_diff or want_snap) and res.get("ok"):
                snap_res = await self.dispatch(
                    "snap",
                    {
                        "detail": params.get("detail", "summary"),
                        "limit": int(params.get("limit", 50)),
                        "viewport_only": bool(params.get("viewport_only", False)),
                        "diff": want_diff,
                        "hrefs": bool(params.get("hrefs", False)),
                        "all": bool(params.get("all", False)),
                        "match": params.get("match"),
                        "only": params.get("only"),
                        "_from_action": op not in ("scroll", "tab"),
                    },
                    browser=name,
                )
                if snap_res.get("ok"):
                    res["snap"] = snap_res
            return res
        except asyncio.TimeoutError:
            self.pending.pop(req_id, None)
            return {"ok": False, "error": f"Timed out waiting for {name} extension response"}
        except Exception as exc:
            self.pending.pop(req_id, None)
            if self.clients.get(name or "") is ws:
                self.clients.pop(name or "", None)
            return {"ok": False, "error": f"Extension bridge error: {exc}"}

    async def http_handler(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=5.0)
            headers_text = head.decode("utf-8", errors="replace")
            req_headers: dict[str, str] = {}
            content_length = 0
            for line in headers_text.splitlines()[1:]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    req_headers[k.strip()] = v.strip()
                    if k.strip().lower() == "content-length":
                        content_length = int(v.strip())
            ok_auth, status_code, err_msg = validate_local_request(req_headers)
            if not ok_auth:
                if 0 < content_length <= 65536:
                    try:
                        await asyncio.wait_for(reader.readexactly(content_length), timeout=2.0)
                    except Exception:
                        pass
                out = json.dumps({"ok": False, "error": err_msg}).encode("utf-8")
                reason = "Forbidden" if status_code == 403 else "Unsupported Media Type"
                writer.write(
                    f"HTTP/1.1 {status_code} {reason}\r\n".encode("ascii")
                    + b"Content-Type: application/json; charset=utf-8\r\n"
                    + f"Content-Length: {len(out)}\r\nConnection: close\r\n\r\n".encode("ascii")
                    + out
                )
                await writer.drain()
                return
            body = await asyncio.wait_for(reader.readexactly(content_length), timeout=10.0) if content_length else b"{}"
            payload = json.loads(body.decode("utf-8") or "{}")
            op = payload.get("op", "")
            params = payload.get("params", {})
            browser = payload.get("browser")
            res = await self.dispatch(op, params, browser=browser)
            accept = (req_headers.get("Accept") or req_headers.get("accept") or "").lower()
            is_ok = b"1" if res.get("ok") else b"0"
            if "text/plain" in accept:
                from snaptab.daemon import _format_daemon_compact

                out = _format_daemon_compact(op, res).encode("utf-8")
                ctype = b"text/plain; charset=utf-8"
            else:
                out = json.dumps(res, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
                ctype = b"application/json; charset=utf-8"
            resp = (
                b"HTTP/1.1 200 OK\r\n"
                b"Content-Type: " + ctype + b"\r\n"
                b"X-SnapTab-Ok: " + is_ok + b"\r\n"
                + f"Content-Length: {len(out)}\r\nConnection: close\r\n\r\n".encode("ascii")
                + out
            )
            writer.write(resp)
            await writer.drain()
        except Exception as exc:
            out = json.dumps({"ok": False, "error": str(exc)}).encode("utf-8")
            writer.write(
                b"HTTP/1.1 500 Internal Server Error\r\n"
                b"Content-Type: application/json\r\n"
                + f"Content-Length: {len(out)}\r\nConnection: close\r\n\r\n".encode("ascii")
                + out
            )
            try:
                await writer.drain()
            except Exception:
                pass
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass


async def _serve(http_port: int, ws_port: int) -> None:
    bridge = ExtensionBridge()
    http_server = await asyncio.start_server(bridge.http_handler, "127.0.0.1", http_port)
    async with serve(bridge.ws_handler, "127.0.0.1", ws_port, ping_interval=20, ping_timeout=20):
        async with http_server:
            await bridge.stop_event.wait()


def main() -> None:
    parser = argparse.ArgumentParser(description="snaptab extension bridge daemon")
    parser.add_argument("--http-port", type=int, default=DEFAULT_BRIDGE_HTTP_PORT)
    parser.add_argument("--ws-port", type=int, default=DEFAULT_BRIDGE_WS_PORT)
    args = parser.parse_args()
    asyncio.run(_serve(args.http_port, args.ws_port))


if __name__ == "__main__":
    main()
