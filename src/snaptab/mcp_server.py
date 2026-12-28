"""Minimal 5-tool MCP server facade for SnapTab (<2,000 schema tokens total).

Exposes exactly five orthogonal tools over JSON-RPC 2.0 stdio:
  1. see    - Observe browser/web/desktop state (snap, text, grep, forms, tables, read, search)
  2. act    - Interact with browser or desktop (click, fill, type, press, select, scroll, open, go)
  3. state  - Inspect/switch tabs, windows, shadow APIs, or daemon status
  4. run    - Execute guarded multi-step batch or Trace-JIT macro workflows
  5. vision - Cropped (<=1280px) canvas/element capture with zero-vision text pre-recovery
"""

from __future__ import annotations

import json
import sys
from typing import Any, Callable, TextIO

from snaptab import __version__

MCP_PROTOCOL_VERSION = "2024-11-05"

MCP_TOOLS: list[dict[str, Any]] = [
    {
        "name": "see",
        "description": "Observe web pages, browser tabs, or desktop apps in ultra-compact token format.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "op": {
                    "type": "string",
                    "enum": ["snap", "text", "grep", "forms", "tables", "read", "search"],
                    "default": "snap",
                },
                "url": {"type": "string"},
                "query": {"type": "string"},
                "channel": {"type": "string", "default": "web"},
                "detail": {"type": "string", "enum": ["minimal", "summary", "full"], "default": "summary"},
                "diff": {"type": "boolean", "default": False},
                "viewport_only": {"type": "boolean", "default": False},
                "limit": {"type": "integer", "default": 50},
                "window": {"type": "string"},
            },
            "required": ["op"],
        },
    },
    {
        "name": "act",
        "description": "Perform an action on a browser tab or desktop window (@ref, @snap_id:ref, or CSS/text).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "op": {
                    "type": "string",
                    "enum": ["open", "go", "click", "fill", "type", "press", "select", "scroll", "dismiss_cookies"],
                },
                "target": {"type": "string"},
                "url": {"type": "string"},
                "text": {"type": "string"},
                "key": {"type": "string"},
                "value": {"type": "string"},
                "diff": {"type": "boolean", "default": False},
                "snap": {"type": "boolean", "default": False},
                "window": {"type": "string"},
            },
            "required": ["op"],
        },
    },
    {
        "name": "state",
        "description": "Inspect or switch open browser tabs, desktop windows, or captured Shadow APIs.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "op": {
                    "type": "string",
                    "enum": ["tabs", "tab", "newtab", "closetab", "windows", "shadow_apis", "shadow_replay", "status"],
                },
                "index": {"type": "string"},
                "url": {"type": "string"},
                "key": {"type": "string"},
            },
            "required": ["op"],
        },
    },
    {
        "name": "run",
        "description": "Execute a guarded multi-step batch of browser actions in a single call.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "steps": {"type": "array", "items": {"type": "object"}},
            },
            "required": ["steps"],
        },
    },
    {
        "name": "vision",
        "description": "Capture a <=1280px cropped screenshot of a canvas/element with zero-vision text recovery.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "selector": {"type": "string", "default": "canvas"},
                "path": {"type": "string"},
                "max_edge": {"type": "integer", "default": 1280},
            },
        },
    },
]


def _default_dispatch(tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
    """Dispatch a 5-tool MCP call to SnapTab's native web, desktop, or browser backend."""
    op = str(args.get("op") or ("snap" if tool_name == "see" else "vision_crop" if tool_name == "vision" else "run"))

    if tool_name == "see" and op == "read":
        from snaptab.web import read_url_native

        return read_url_native(str(args.get("url") or ""))

    if tool_name == "see" and op == "search":
        from snaptab.web import search_native

        return search_native(str(args.get("channel") or "web"), str(args.get("query") or ""), limit=int(args.get("limit", 5)))

    if tool_name in ("see", "act", "state") and (args.get("window") or op == "windows"):
        from snaptab.desktop import DesktopController

        dc = DesktopController()
        try:
            return dc.execute(op, {k: v for k, v in args.items() if k != "op"})
        finally:
            dc.close()

    if tool_name == "state" and op == "status":
        from snaptab.cli import _bridge_status, _desktop_status

        return {"ok": True, "version": __version__, "bridge": _bridge_status(), "desktop": _desktop_status()}

    # Route browser operations to active extension bridge or local Playwright daemon.
    # Daemon-only ops (shadow_apis, shadow_replay, vision_crop) always route to the Playwright daemon.
    from snaptab.cli import _bridge_status, _ensure_daemon, _post
    from snaptab.config import DEFAULT_BRIDGE_HTTP_PORT, DEFAULT_PORT, DEFAULT_PROFILE

    params = {k: v for k, v in args.items() if k != "op"}
    daemon_only_ops = {"shadow_apis", "shadow_replay", "vision_crop"}
    if op not in daemon_only_ops:
        bst = _bridge_status()
        if bst and bst.get("connected"):
            return _post(DEFAULT_BRIDGE_HTTP_PORT, op, params)
    _ensure_daemon(DEFAULT_PORT, DEFAULT_PROFILE, headed=False, channel=None)
    return _post(DEFAULT_PORT, op, params)


def handle_jsonrpc(
    req: dict[str, Any],
    dispatch_fn: Callable[[str, dict[str, Any]], dict[str, Any]] = _default_dispatch,
) -> dict[str, Any] | None:
    """Handle one JSON-RPC 2.0 MCP message; returns None for notifications."""
    req_id = req.get("id")
    method = str(req.get("method") or "")
    params = req.get("params") or {}

    if method == "notifications/initialized":
        return None

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "snaptab", "version": __version__},
            },
        }

    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"tools": MCP_TOOLS},
        }

    if method == "tools/call":
        name = str(params.get("name") or "")
        arguments = params.get("arguments") or {}
        if name not in {t["name"] for t in MCP_TOOLS}:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": f"Unknown tool: {name}"},
            }
        try:
            res = dispatch_fn(name, dict(arguments))
            text = json.dumps(res, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": text}],
                    "isError": not bool(res.get("ok", True)),
                },
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps({"ok": False, "error": str(exc)})}],
                    "isError": True,
                },
            }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def serve_stdio(in_stream: TextIO | None = None, out_stream: TextIO | None = None) -> int:
    reader = in_stream or sys.stdin
    writer = out_stream or sys.stdout
    for raw in reader:
        line = raw.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception as exc:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}}
            writer.write(json.dumps(resp, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n")
            writer.flush()
            continue
        resp = handle_jsonrpc(req)
        if resp is not None:
            writer.write(json.dumps(resp, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n")
            writer.flush()
    return 0


def main() -> None:
    raise SystemExit(serve_stdio())


if __name__ == "__main__":
    main()
