"""Cross-call output deduplication and disk-spill cache for snaptab.

Inspired by `sqz` and Playwright CLI:
- Repeated reads of unchanged content return a ~13-token hash reference instead
  of re-injecting thousands of identical characters into the LLM context.
- Large outputs are spilled to `~/.snaptab/cache/<hash>.txt` so full text stays
  locally greppable without bloating the context window.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any

from snaptab.config import STATE_DIR

CACHE_DIR = STATE_DIR / "cache"
INDEX_PATH = CACHE_DIR / "index.json"
MAX_CACHE_ENTRIES = 30


def _load_index() -> dict[str, Any]:
    if not INDEX_PATH.is_file():
        return {}
    try:
        data = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_index(index: dict[str, Any]) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    # Prune oldest entries beyond MAX_CACHE_ENTRIES
    if len(index) > MAX_CACHE_ENTRIES:
        ordered = sorted(index.items(), key=lambda kv: kv[1].get("ts", 0), reverse=True)
        keep = dict(ordered[:MAX_CACHE_ENTRIES])
        keep_hashes = {v.get("hash") for v in keep.values()}
        for f in CACHE_DIR.glob("*.txt"):
            if f.stem not in keep_hashes:
                try:
                    f.unlink()
                except Exception:
                    pass
        index = keep
    INDEX_PATH.write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()[:10]


def get_http_validators(key: str) -> dict[str, Any] | None:
    """Return cached ETag / Last-Modified validators and cached text for HTTP 304 revalidation."""
    index = _load_index()
    prev = index.get(key)
    if not prev:
        return None
    etag = str(prev.get("etag") or "")
    last_modified = str(prev.get("last_modified") or "")
    h = str(prev.get("hash") or "")
    if not (etag or last_modified) or not h:
        return None
    cache_file = CACHE_DIR / f"{h}.txt"
    if not cache_file.is_file():
        return None
    return {
        "etag": etag,
        "last_modified": last_modified,
        "hash": h,
        "cache_path": str(cache_file),
        "title": prev.get("title", ""),
        "url": prev.get("url", ""),
        "source": prev.get("source", "http-native"),
        "text": cache_file.read_text(encoding="utf-8", errors="replace"),
    }


def store_http_validators(
    key: str,
    text: str,
    *,
    etag: str = "",
    last_modified: str = "",
    meta: dict[str, Any] | None = None,
) -> None:
    """Persist HTTP validators and full body text so subsequent reads can return HTTP 304."""
    if not (etag or last_modified) or not text:
        return
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    h = content_hash(text)
    cache_file = CACHE_DIR / f"{h}.txt"
    cache_file.write_text(text, encoding="utf-8")
    index = _load_index()
    extra = {k: v for k, v in (meta or {}).items() if v}
    if etag:
        extra["etag"] = etag
    if last_modified:
        extra["last_modified"] = last_modified
    index[key] = {"hash": h, "chars": len(text), "ts": time.time(), **extra}
    _save_index(index)


def get_fresh_cached(key: str, ttl_seconds: float = 60.0) -> dict[str, Any] | None:
    """Return a ~13-token UNCHANGED hit without hitting the network if cached within ttl_seconds."""
    index = _load_index()
    prev = index.get(key)
    if not prev:
        return None
    ts = float(prev.get("ts") or 0)
    if (time.time() - ts) > ttl_seconds:
        return None
    h = str(prev.get("hash") or "")
    chars = int(prev.get("chars") or 0)
    cache_file = CACHE_DIR / f"{h}.txt"
    if not h or not cache_file.is_file():
        return None
    return {
        "deduped": True,
        "fresh_ttl": True,
        "hash": h,
        "cache_path": str(cache_file),
        "title": prev.get("title", ""),
        "url": prev.get("url", ""),
        "source": prev.get("source", "cache"),
        "text": f"UNCHANGED #{h} ({chars} chars cached at {cache_file}; pass --full or --grep)",
    }


def check_or_store(
    key: str,
    text: str,
    *,
    max_chars: int = 3500,
    allow_dedup: bool = True,
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Deduplicate repeat outputs and spill large payloads to disk.

    Returns dict with:
      - deduped (bool): True if identical content was already returned for `key`.
      - hash (str): 10-char SHA-256 prefix.
      - cache_path (str | None): Path if spilled to disk.
      - text (str): Compact text to display to the agent.
    """
    h = content_hash(text)
    index = _load_index()
    prev = index.get(key)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_file = CACHE_DIR / f"{h}.txt"
    extra_meta = {k: v for k, v in (meta or {}).items() if v}

    if allow_dedup and prev and prev.get("hash") == h and len(text) >= 240:
        if not cache_file.is_file():
            cache_file.write_text(text, encoding="utf-8")
        index[key] = {"hash": h, "chars": len(text), "ts": time.time(), **extra_meta}
        _save_index(index)
        return {
            "deduped": True,
            "hash": h,
            "cache_path": str(cache_file),
            "text": f"UNCHANGED #{h} ({len(text)} chars cached at {cache_file}; pass --full or --grep)",
        }

    spilled: str | None = None
    out_text = text
    if len(text) > max_chars:
        cache_file.write_text(text, encoding="utf-8")
        spilled = str(cache_file)
        out_text = (
            text[:max_chars]
            + f"\n... [truncated {max_chars}/{len(text)} chars; full output saved to {cache_file}]"
        )
    elif len(text) >= 240:
        cache_file.write_text(text, encoding="utf-8")
        spilled = str(cache_file)

    index[key] = {"hash": h, "chars": len(text), "ts": time.time(), **extra_meta}
    _save_index(index)
    return {
        "deduped": False,
        "hash": h,
        "cache_path": spilled,
        "text": out_text,
    }
