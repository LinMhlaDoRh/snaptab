"""Tier-1 Zero-DOM Shadow API recorder, secret scrubber, and direct HTTP replay.

Captures internal JSON and GraphQL API calls observed during browsing, scrubs
auth/cookie headers into {{session:domain}} placeholders, and replays routes
directly over HTTP with zero browser rendering overhead.
"""

from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from snaptab.bloom import is_tracker_domain
from snaptab.config import STATE_DIR

SHADOW_API_PATH = STATE_DIR / "shadow_apis.json"
MAX_SHADOW_RECIPES = 100

_SENSITIVE_HEADERS = frozenset(
    {
        "authorization",
        "cookie",
        "set-cookie",
        "x-csrf-token",
        "x-xsrf-token",
        "x-api-key",
        "api-key",
        "x-auth-token",
    }
)
_STATIC_EXT_RE = re.compile(r"\.(?:png|jpe?g|gif|webp|svg|ico|woff2?|ttf|eot|css|js|map|mp4|webm|mp3)(\?|$)", re.I)


def scrub_headers(headers: dict[str, str], domain: str) -> dict[str, str]:
    """Replace sensitive auth/cookie headers with {{session:domain}} placeholders."""
    out: dict[str, str] = {}
    for k, v in (headers or {}).items():
        kl = k.strip().lower()
        if kl in _SENSITIVE_HEADERS or "token" in kl or "secret" in kl:
            out[k] = f"{{{{session:{domain}}}}}"
        elif kl in ("accept", "content-type", "x-requested-with"):
            out[k] = v
    return out


def extract_graphql_op(post_data: str | None) -> str:
    if not post_data:
        return ""
    try:
        parsed = json.loads(post_data)
        if isinstance(parsed, dict) and parsed.get("operationName"):
            return str(parsed["operationName"]).strip()
        if isinstance(parsed, list) and parsed and isinstance(parsed[0], dict) and parsed[0].get("operationName"):
            return str(parsed[0]["operationName"]).strip()
    except Exception:
        pass
    return ""


def make_recipe_key(url: str, method: str = "GET", operation_name: str = "") -> str:
    p = urllib.parse.urlparse(url)
    host = (p.netloc or "").lower()
    path = (p.path or "/").rstrip("/") or "/"
    op_suffix = f"#{operation_name}" if operation_name else ""
    return f"{method.upper()} {host}{path}{op_suffix}"


class ShadowApiRecorder:
    """In-memory + disk-persisted Shadow API recipe index for a browser controller."""

    def __init__(self, store_path: Path | None = None) -> None:
        self._store_path = Path(store_path) if store_path else SHADOW_API_PATH
        self._recipes: dict[str, dict[str, Any]] = self._load()

    def _load(self) -> dict[str, dict[str, Any]]:
        if not self._store_path.is_file():
            return {}
        try:
            data = json.loads(self._store_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _save(self) -> None:
        try:
            self._store_path.parent.mkdir(parents=True, exist_ok=True)
            if len(self._recipes) > MAX_SHADOW_RECIPES:
                ordered = sorted(self._recipes.items(), key=lambda kv: kv[1].get("ts", 0), reverse=True)
                self._recipes = dict(ordered[:MAX_SHADOW_RECIPES])
            self._store_path.write_text(
                json.dumps(self._recipes, indent=2, ensure_ascii=False, sort_keys=True),
                encoding="utf-8",
            )
        except OSError:
            pass

    def record_exchange(
        self,
        *,
        url: str,
        method: str,
        status: int,
        content_type: str,
        req_headers: dict[str, str] | None = None,
        post_data: str | None = None,
        sample_body: str = "",
    ) -> dict[str, Any] | None:
        """Filter out trackers/static assets and index clean JSON/GraphQL Shadow API routes."""
        if not url or not url.startswith(("http://", "https://")):
            return None
        if status < 200 or status >= 400:
            return None
        if _STATIC_EXT_RE.search(url):
            return None
        ct = (content_type or "").lower()
        if "json" not in ct and "graphql" not in ct:
            return None
        p = urllib.parse.urlparse(url)
        host = (p.hostname or "").lower()
        if not host or is_tracker_domain(host):
            return None

        op_name = extract_graphql_op(post_data)
        key = make_recipe_key(url, method=method, operation_name=op_name)
        recipe: dict[str, Any] = {
            "key": key,
            "url": url,
            "method": method.upper(),
            "domain": host,
            "status": status,
            "content_type": content_type.split(";", 1)[0].strip(),
            "operation_name": op_name,
            "headers": scrub_headers(req_headers or {}, host),
            "post_data": (post_data[:4096] if post_data else ""),
            "sample_keys": [],
            "ts": round(time.time(), 3),
        }
        if sample_body:
            try:
                parsed = json.loads(sample_body)
                if isinstance(parsed, dict):
                    recipe["sample_keys"] = sorted(str(k) for k in list(parsed.keys())[:12])
                elif isinstance(parsed, list) and parsed and isinstance(parsed[0], dict):
                    recipe["sample_keys"] = sorted(str(k) for k in list(parsed[0].keys())[:12])
            except Exception:
                pass
        self._recipes[key] = recipe
        self._save()
        return recipe

    def list_recipes(self, domain: str | None = None) -> list[dict[str, Any]]:
        items = list(self._recipes.values())
        if domain:
            d = domain.lower().strip()
            items = [r for r in items if d in str(r.get("domain", "")).lower() or d in str(r.get("url", "")).lower()]
        items.sort(key=lambda r: float(r.get("ts", 0.0)), reverse=True)
        return items

    def replay(
        self,
        key_or_url: str,
        *,
        extra_headers: dict[str, str] | None = None,
        cookie_header: str = "",
        post_data_override: str | None = None,
        timeout: float = 12.0,
    ) -> dict[str, Any]:
        """Zero-DOM direct HTTP replay of a captured Shadow API recipe (GET/POST/GraphQL + session cookies)."""
        from snaptab.security import sanitize_untrusted_text

        recipe = self._recipes.get(key_or_url)
        if not recipe:
            for r in self._recipes.values():
                if key_or_url in (r.get("url"), r.get("operation_name"), r.get("key")):
                    recipe = r
                    break
        if not recipe:
            return {"ok": False, "error": f"Shadow API recipe not found: {key_or_url}"}

        hdrs: dict[str, str] = {"User-Agent": "snaptab/1.0.0"}
        for k, v in (recipe.get("headers") or {}).items():
            if not str(v).startswith("{{session:"):
                hdrs[k] = str(v)
        if cookie_header:
            hdrs["Cookie"] = cookie_header
        if extra_headers:
            hdrs.update(extra_headers)

        method = str(recipe.get("method", "GET")).upper()
        body_str = post_data_override if post_data_override is not None else str(recipe.get("post_data") or "")
        body_bytes = body_str.encode("utf-8") if (body_str and method in ("POST", "PUT", "PATCH")) else None
        if body_bytes is not None and not any(k.lower() == "content-type" for k in hdrs):
            hdrs["Content-Type"] = "application/json"

        req = urllib.request.Request(recipe["url"], data=body_bytes, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                clean_body, idpi_hits = sanitize_untrusted_text(raw[:16000])
                out: dict[str, Any] = {
                    "ok": True,
                    "source": "shadow-api-replay",
                    "key": recipe["key"],
                    "url": recipe["url"],
                    "method": method,
                    "status": resp.status,
                    "body": clean_body,
                }
                if idpi_hits:
                    out["idpi_redacted"] = idpi_hits
                return out
        except Exception as exc:
            return {"ok": False, "source": "shadow-api-replay", "key": recipe["key"], "error": str(exc)}
