"""Agent Reach bridge for unified, token-efficient structured reading and search."""

from __future__ import annotations

import json
import shutil
import subprocess
from typing import Any

REACH_CHANNELS = {
    "github",
    "youtube",
    "bilibili",
    "v2ex",
    "web",
    "reddit",
    "twitter",
    "facebook",
    "instagram",
    "xiaohongshu",
    "linkedin",
    "boss",
    "xueqiu",
    "xiaoyuzhou",
}

_NO_FALLBACK_CODES = {"PLATFORM_BLOCKED", "NEED_LOGIN", "RATE_LIMITED"}


def is_reach_installed() -> bool:
    return shutil.which("agent-reach") is not None


def _run_once(args: list[str], timeout: int) -> dict[str, Any]:
    try:
        proc = subprocess.run(
            ["agent-reach", *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return {
            "ok": False,
            "error": {
                "code": "TIMEOUT",
                "message": f"agent-reach timed out after {timeout}s",
                "hint": "Try --backend public-web or check snaptab doctor.",
            },
        }
    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    if out:
        try:
            return json.loads(out)
        except json.JSONDecodeError:
            return {"ok": proc.returncode == 0, "text": out, "stderr": err}
    return {
        "ok": proc.returncode == 0,
        "error": {"code": "CLI_ERROR", "message": err or f"Exit code {proc.returncode}"},
    }


def run_reach(args: list[str], timeout: int = 45) -> dict[str, Any]:
    if not is_reach_installed():
        return {
            "ok": False,
            "error": {
                "code": "NOT_INSTALLED",
                "message": "agent-reach is not installed or not on PATH.",
                "hint": "Install via uv tool install https://github.com/Panniantong/Agent-Reach/releases/latest/download/agent-reach.zip",
            },
        }
    res = _run_once(args, timeout=timeout)
    if res.get("ok") is False:
        code = (res.get("error") or {}).get("code")
        if (
            code == "TIMEOUT"
            and code not in _NO_FALLBACK_CODES
            and "--backend" not in args
            and (
                (len(args) >= 2 and args[1] in ("search", "read"))
                or (len(args) >= 1 and args[0] == "read")
            )
        ):
            fallback = _run_once([*args, "--backend", "public-web"], timeout=25)
            if fallback.get("ok"):
                return fallback
    return res


def format_reach_compact(data: dict[str, Any], max_chars: int = 6000) -> str:
    if "text" in data and "items" not in data and "error" not in data:
        text = str(data["text"])
        if len(text) > max_chars:
            return text[:max_chars] + f"\n... [truncated, {len(text)} total chars]"
        return text

    if not data.get("ok"):
        err = data.get("error") or {}
        if isinstance(err, dict):
            code = err.get("code", "ERROR")
            msg = err.get("message", "Unknown error")
            hint = err.get("hint", "")
            lines = [f"ERROR [{code}]: {msg}"]
            if hint:
                lines.append(f"Hint: {hint}")
            return "\n".join(lines)
        return f"ERROR: {err}"

    items = data.get("items")
    if isinstance(items, list):
        lines: list[str] = []
        meta = []
        if data.get("channel"):
            meta.append(f"channel={data['channel']}")
        if data.get("backend"):
            meta.append(f"backend={data['backend']}")
        if meta:
            lines.append(f"[{' '.join(meta)}] {len(items)} item(s)")
        for idx, item in enumerate(items, 1):
            if not isinstance(item, dict):
                lines.append(f"{idx}. {item}")
                continue
            header_parts = [f"## {idx}."]
            if item.get("title"):
                header_parts.append(str(item["title"]).strip())
            lines.append(" ".join(header_parts))
            sub = []
            if item.get("author"):
                sub.append(f"by {item['author']}")
            if item.get("published_at"):
                sub.append(str(item["published_at"]))
            if item.get("url"):
                sub.append(str(item["url"]))
            if sub:
                lines.append(" | ".join(sub))
            body = (item.get("text") or "").strip()
            if body:
                lines.append(body)
            lines.append("")
        joined = "\n".join(lines).strip()
        if len(joined) > max_chars:
            joined = joined[:max_chars] + f"\n... [truncated, {len(joined)} total chars]"
        return joined

    result = data.get("result")
    if result is not None:
        raw = json.dumps(result, ensure_ascii=False)
        if len(raw) > max_chars:
            raw = raw[:max_chars] + f"... [truncated, {len(raw)} total chars]"
        return raw

    raw = json.dumps(data, ensure_ascii=False)
    if len(raw) > max_chars:
        raw = raw[:max_chars] + f"... [truncated, {len(raw)} total chars]"
    return raw
