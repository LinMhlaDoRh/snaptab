"""Chrome Native Messaging host (com.snaptab.bridge) for zero-copy-paste bootstrap and IPC.

Implements Chromium's 4-byte little-endian length-prefixed JSON stdio protocol:
- Emits an immediate `bridge.ready` frame carrying the local bridge ports and per-user auth token
  so the pinned MV3 extension authenticates automatically without manual token copy-pasting.
- Handles `ping`, `bootstrap`, and `dispatch` requests over stdio.
"""

from __future__ import annotations

import json
import os
import struct
import sys
import urllib.error
import urllib.request
from typing import Any, BinaryIO

from snaptab.config import (
    DEFAULT_BRIDGE_HTTP_PORT,
    DEFAULT_BRIDGE_WS_PORT,
    PINNED_EXTENSION_ID,
    get_auth_token,
)

MAX_NATIVE_MESSAGE_BYTES = 1024 * 1024  # Chromium's 1 MiB host->extension limit


def encode_native_message(payload: dict[str, Any]) -> bytes:
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if len(raw) > MAX_NATIVE_MESSAGE_BYTES:
        raise ValueError(f"Native message exceeds {MAX_NATIVE_MESSAGE_BYTES} bytes")
    return struct.pack("<I", len(raw)) + raw


def read_native_message(stream: BinaryIO) -> dict[str, Any] | None:
    hdr = stream.read(4)
    if not hdr or len(hdr) < 4:
        return None
    (length,) = struct.unpack("<I", hdr)
    if length == 0 or length > 16 * 1024 * 1024:
        return None
    body = stream.read(length)
    if len(body) < length:
        return None
    return json.loads(body.decode("utf-8"))


def write_native_message(stream: BinaryIO, payload: dict[str, Any]) -> None:
    stream.write(encode_native_message(payload))
    stream.flush()


def _bridge_http_post(op: str, params: dict[str, Any], browser: str | None = None) -> dict[str, Any]:
    url = f"http://127.0.0.1:{DEFAULT_BRIDGE_HTTP_PORT}/"
    body: dict[str, Any] = {"op": op, "params": params}
    if browser:
        body["browser"] = browser
    req = urllib.request.Request(
        url,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "X-SnapTab-Token": get_auth_token(),
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30.0) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return {"ok": False, "error": f"HTTP {exc.code}: {exc.read().decode('utf-8', errors='replace')}"}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _build_ready_frame() -> dict[str, Any]:
    return {
        "type": "bridge.ready",
        "ok": True,
        "http_port": DEFAULT_BRIDGE_HTTP_PORT,
        "ws_port": DEFAULT_BRIDGE_WS_PORT,
        "token": get_auth_token(),
        "extension_id": PINNED_EXTENSION_ID,
    }


def serve_stdio(in_stream: BinaryIO | None = None, out_stream: BinaryIO | None = None) -> int:
    # Ensure binary mode on Windows stdio
    if os.name == "nt" and in_stream is None and out_stream is None:
        import msvcrt

        msvcrt.setmode(sys.stdin.fileno(), os.O_BINARY)
        msvcrt.setmode(sys.stdout.fileno(), os.O_BINARY)

    reader = in_stream or sys.stdin.buffer
    writer = out_stream or sys.stdout.buffer

    # Emit proactive readiness/bootstrap frame immediately on connect
    write_native_message(writer, _build_ready_frame())

    while True:
        try:
            msg = read_native_message(reader)
        except Exception as exc:
            write_native_message(writer, {"ok": False, "error": f"Malformed native message: {exc}"})
            continue
        if msg is None:
            break
        mtype = str(msg.get("type") or "")
        req_id = msg.get("id")
        if mtype in ("ping", "heartbeat"):
            resp: dict[str, Any] = {"type": "pong", "ok": True}
        elif mtype == "bootstrap":
            resp = _build_ready_frame()
        elif mtype == "dispatch" or msg.get("op"):
            res = _bridge_http_post(
                str(msg.get("op") or ""),
                dict(msg.get("params") or {}),
                browser=msg.get("browser"),
            )
            resp = {"type": "dispatch.result", **res}
        else:
            resp = {"ok": False, "error": f"Unknown native message type: {mtype}"}
        if req_id is not None:
            resp["id"] = req_id
        write_native_message(writer, resp)
    return 0


def main() -> None:
    raise SystemExit(serve_stdio())


if __name__ == "__main__":
    main()
