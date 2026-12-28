"""Automatic self-healing action cache for 0-token warm replay on recurring workflows.

Stores validated action targets keyed by (normalized URL pattern, intent) in
~/.snaptab/action_cache.json using durable selectors (#id, [data-testid], [name],
[aria-label], text=...) rather than fragile positional @refs. Strictly refuses to
cache failed actions or password values.
"""

from __future__ import annotations

import json
import re
import time
import urllib.parse
from pathlib import Path
from typing import Any

from snaptab.bloom import BloomFilter
from snaptab.config import STATE_DIR

ACTION_CACHE_PATH = STATE_DIR / "action_cache.json"
MAX_ACTION_ENTRIES = 100
MAX_PIC_SHAPES = 4

_BLOOM: BloomFilter | None = None
_BLOOM_MTIME: float = -1.0
_BLOOM_PATH: Path | None = None


def _rebuild_bloom_if_needed(store: dict[str, dict[str, Any]] | None = None) -> BloomFilter:
    global _BLOOM, _BLOOM_MTIME, _BLOOM_PATH
    p = ACTION_CACHE_PATH
    mtime = p.stat().st_mtime if p.is_file() else -1.0
    if _BLOOM is not None and _BLOOM_PATH == p and _BLOOM_MTIME == mtime and store is None:
        return _BLOOM
    data = store if store is not None else _load_store()
    bf = BloomFilter(expected_items=10_000, fp_rate=0.001)
    for k, entry in data.items():
        bf.add(k)
        netloc = str(entry.get("url_pattern", "")).split("/", 1)[0]
        intent = str(entry.get("intent", ""))
        if netloc and intent:
            bf.add(f"host:{netloc}::{intent}")
    _BLOOM = bf
    _BLOOM_MTIME = mtime
    _BLOOM_PATH = p
    return bf


def _merge_pic_shapes(
    existing_shapes: list[dict[str, Any]],
    new_selectors: list[str],
    new_meta: dict[str, Any],
    now: float,
    *,
    bump: int = 1,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Maintain up to MAX_PIC_SHAPES=4 verified selector shapes (Self-VM PIC) to absorb A/B variants."""
    shapes = [dict(s) for s in existing_shapes if isinstance(s, dict) and s.get("selectors")]
    sig = tuple(new_selectors[:3])
    matched = False
    for sh in shapes:
        if tuple((sh.get("selectors") or [])[:3]) == sig:
            sh["hits"] = int(sh.get("hits", 0)) + bump
            sh["last_used_ts"] = now
            if new_meta:
                sh["meta"] = {k: v for k, v in new_meta.items() if v and k != "is_password"}
            matched = True
            break
    if not matched:
        shapes.append({
            "selectors": list(new_selectors),
            "meta": {k: v for k, v in new_meta.items() if v and k != "is_password"},
            "hits": bump,
            "last_used_ts": now,
        })
    # Rank by hits desc, then recency desc; evict least-used shape beyond 4
    shapes.sort(key=lambda s: (int(s.get("hits", 0)), float(s.get("last_used_ts", 0.0))), reverse=True)
    shapes = shapes[:MAX_PIC_SHAPES]

    # Flatten union of selectors in PIC priority order so replay tries Shape 1 -> 2 -> 3 -> 4
    merged_sels: list[str] = []
    for sh in shapes:
        for sel in sh.get("selectors") or []:
            if sel and sel not in merged_sels:
                merged_sels.append(sel)
    return shapes, merged_sels

_NUM_SEG_RE = re.compile(r"^\d+$")
_HEX_SEG_RE = re.compile(r"^[0-9a-fA-F]{16,}$")
_WORD_RE = re.compile(r"[a-z0-9]+")


def _normalized_netloc(url: str) -> str:
    p = urllib.parse.urlparse(url)
    host = (p.hostname or "").lower()
    if not host:
        return ""
    port = p.port
    if port and not ((p.scheme == "http" and port == 80) or (p.scheme == "https" and port == 443)):
        return f"{host}:{port}"
    return host


def normalize_url_pattern(url: str) -> str:
    """Normalize URL to netloc (host[:port]) + path with numeric/hex ID segments generalized to {id}."""
    if not url:
        return ""
    try:
        p = urllib.parse.urlparse(url)
        netloc = _normalized_netloc(url)
        if not netloc:
            return url.split("?", 1)[0].strip().lower()
        segs: list[str] = []
        for seg in (p.path or "").split("/"):
            if not seg:
                continue
            if _NUM_SEG_RE.match(seg) or _HEX_SEG_RE.match(seg):
                segs.append("{id}")
            else:
                segs.append(seg.lower())
        return f"{netloc}/{'/'.join(segs)}" if segs else netloc
    except Exception:
        return url.split("?", 1)[0].strip().lower()


def normalize_intent(intent: str) -> str:
    return re.sub(r"\s+", " ", (intent or "").strip().lower())


def _cache_key(url: str, intent: str) -> str:
    return f"{normalize_url_pattern(url)}::{normalize_intent(intent)}"


def _load_store() -> dict[str, dict[str, Any]]:
    if not ACTION_CACHE_PATH.is_file():
        return {}
    try:
        data = json.loads(ACTION_CACHE_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_store(store: dict[str, dict[str, Any]]) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    if len(store) > MAX_ACTION_ENTRIES:
        ordered = sorted(store.items(), key=lambda kv: kv[1].get("last_used_ts", 0), reverse=True)
        store = dict(ordered[:MAX_ACTION_ENTRIES])
    ACTION_CACHE_PATH.write_text(json.dumps(store, indent=2, ensure_ascii=False), encoding="utf-8")
    _rebuild_bloom_if_needed(store)


def extract_durable_selectors(meta: dict[str, Any] | None, fallback_target: str = "") -> list[str]:
    """Build a prioritized list of resilient selectors from DOM element metadata."""
    sels: list[str] = []
    m = meta or {}

    def _add(sel: str) -> None:
        s = (sel or "").strip()
        if s and s not in sels:
            sels.append(s)

    def _esc(val: str) -> str:
        return val.replace("\\", "\\\\").replace('"', '\\"')

    tid = str(m.get("testid") or "").strip()
    if tid:
        _add(f'[data-testid="{_esc(tid)}"]')

    el_id = str(m.get("id") or "").strip()
    if el_id and not _NUM_SEG_RE.match(el_id):
        if re.match(r"^[a-zA-Z_][\w-]*$", el_id):
            _add(f"#{el_id}")
        else:
            _add(f'[id="{_esc(el_id)}"]')

    name = str(m.get("name") or "").strip()
    tag = str(m.get("tag") or "").strip().lower()
    if name:
        prefix = tag if tag in ("input", "textarea", "select", "button", "a") else ""
        _add(f'{prefix}[name="{_esc(name)}"]')

    aria = str(m.get("aria_label") or "").strip()
    if aria:
        prefix = tag if tag in ("input", "textarea", "select", "button", "a") else ""
        _add(f'{prefix}[aria-label="{_esc(aria)}"]')

    ph = str(m.get("placeholder") or "").strip()
    if ph and tag in ("input", "textarea"):
        _add(f'{tag}[placeholder="{_esc(ph)}"]')

    label = str(m.get("label") or "").strip()
    if label and tag in ("button", "a") and len(label) <= 60:
        _add(f"text={label}")

    # Keep non-numeric explicit CSS/text selector if user passed one
    ft = str(fallback_target or "").strip().lstrip("@")
    if ft and not ft.isdigit():
        _add(ft)

    return sels


def record_action(
    url: str,
    intent: str,
    op: str,
    selectors: list[str],
    *,
    meta: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
    healed: bool = False,
) -> dict[str, Any]:
    """Persist a validated action into ~/.snaptab/action_cache.json."""
    clean_sels = [s for s in selectors if s and not s.lstrip("@").isdigit()]
    if not clean_sels:
        raise ValueError("Cannot cache action without at least one durable selector.")
    store = _load_store()
    key = _cache_key(url, intent)
    prev = store.get(key) or {}
    now = time.time()

    safe_params = dict(params or {})
    # Never persist password input values
    if (meta or {}).get("is_password"):
        safe_params.pop("text", None)

    prev_shapes = list(prev.get("shapes") or [])
    if not prev_shapes and prev.get("selectors"):
        prev_shapes = [{"selectors": list(prev["selectors"]), "meta": dict(prev.get("meta") or {}), "hits": int(prev.get("hits", 1)), "last_used_ts": float(prev.get("last_used_ts", now))}]
    shapes, merged_sels = _merge_pic_shapes(prev_shapes, clean_sels, meta or {}, now, bump=1)

    entry: dict[str, Any] = {
        "url_pattern": normalize_url_pattern(url),
        "intent": normalize_intent(intent),
        "op": op,
        "selectors": merged_sels,
        "shapes": shapes,
        "meta": {k: v for k, v in (meta or {}).items() if v and k != "is_password"},
        "params": safe_params,
        "hits": int(prev.get("hits", 0)),
        "heals": int(prev.get("heals", 0)) + (1 if healed else 0),
        "created_ts": prev.get("created_ts", now),
        "last_used_ts": now,
    }
    store[key] = entry
    _save_store(store)
    return entry


def lookup_action(url: str, intent: str) -> dict[str, Any] | None:
    if not ACTION_CACHE_PATH.is_file():
        return None
    exact_key = _cache_key(url, intent)
    norm_intent = normalize_intent(intent)
    netloc = _normalized_netloc(url)
    host_key = f"host:{netloc}::{norm_intent}" if netloc else ""
    bf = _rebuild_bloom_if_needed()
    if exact_key not in bf and (not host_key or host_key not in bf):
        return None  # O(1) Bloom miss: skip JSON parse / disk I/O

    store = _load_store()
    exact = store.get(exact_key)
    if exact:
        return exact
    # Fallback: same netloc (host[:port]) + same intent (never collides across ports)
    if netloc:
        for entry in store.values():
            if entry.get("intent") == norm_intent and str(entry.get("url_pattern", "")).split("/", 1)[0] == netloc:
                return entry
    return None


def bump_hit(url: str, intent: str, *, healed: bool = False, new_selectors: list[str] | None = None, new_meta: dict[str, Any] | None = None) -> None:
    store = _load_store()
    key = _cache_key(url, intent)
    entry = store.get(key)
    if not entry:
        # Try same netloc (host[:port]) fallback key
        norm_intent = normalize_intent(intent)
        netloc = _normalized_netloc(url)
        for k, v in store.items():
            if v.get("intent") == norm_intent and str(v.get("url_pattern", "")).split("/", 1)[0] == netloc:
                key, entry = k, v
                break
    if not entry:
        return
    now = time.time()
    entry["hits"] = int(entry.get("hits", 0)) + 1
    entry["last_used_ts"] = now
    if healed:
        entry["heals"] = int(entry.get("heals", 0)) + 1
    if new_selectors:
        prev_shapes = list(entry.get("shapes") or [])
        if not prev_shapes and entry.get("selectors"):
            prev_shapes = [{"selectors": list(entry["selectors"]), "meta": dict(entry.get("meta") or {}), "hits": max(1, int(entry.get("hits", 1)) - 1), "last_used_ts": now}]
        shapes, merged_sels = _merge_pic_shapes(prev_shapes, new_selectors, new_meta or entry.get("meta") or {}, now, bump=1)
        entry["shapes"] = shapes
        entry["selectors"] = merged_sels
    if new_meta:
        entry["meta"] = {k: v for k, v in new_meta.items() if v and k != "is_password"}
    store[key] = entry
    _save_store(store)


def find_self_heal_candidate(entry: dict[str, Any], snap_items: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Deterministically score live snap items against cached (tag, label, role, intent) to self-heal drifted selectors."""
    meta = entry.get("meta") or {}
    want_tag = str(meta.get("tag") or "").lower()
    want_role = str(meta.get("role") or "").lower()
    want_label = str(meta.get("label") or "").lower()
    want_aria = str(meta.get("aria_label") or "").lower()
    want_ph = str(meta.get("placeholder") or "").lower()
    want_intent = str(entry.get("intent") or "").lower()

    want_tokens = set(_WORD_RE.findall(f"{want_label} {want_aria} {want_ph} {want_intent}"))
    if not want_tokens:
        return None

    best_score = 0.0
    best_item: dict[str, Any] | None = None
    second_score = 0.0

    for it in snap_items:
        it_tag = str(it.get("tag") or "").lower()
        it_role = str(it.get("role") or "").lower()
        it_label = str(it.get("label") or "").lower()
        it_ph = str(it.get("placeholder") or "").lower()

        # Respect broad tag compatibility (inputs vs buttons/links)
        if want_tag in ("input", "textarea", "select") and it_tag not in ("input", "textarea", "select"):
            continue
        if want_tag in ("button", "a") and it_tag in ("input", "textarea", "select"):
            continue

        score = 0.0
        if want_tag and it_tag == want_tag:
            score += 1.5
        if want_role and it_role == want_role:
            score += 1.0
        if want_label and it_label == want_label:
            score += 5.0
        elif want_aria and it_label == want_aria:
            score += 4.5
        elif want_ph and it_ph == want_ph:
            score += 4.0
        else:
            it_tokens = set(_WORD_RE.findall(f"{it_label} {it_ph}"))
            if it_tokens:
                overlap = len(want_tokens & it_tokens)
                if overlap > 0:
                    score += 3.0 * (overlap / max(len(want_tokens), len(it_tokens)))

        if score > best_score:
            second_score = best_score
            best_score = score
            best_item = it
        elif score > second_score:
            second_score = score

    # Require confident match (avoid clicking a random wrong button)
    if best_item is not None and best_score >= 2.5 and (best_score - second_score) >= 0.5:
        return best_item
    return None


def list_cached_actions(match: str | None = None) -> list[dict[str, Any]]:
    store = _load_store()
    needle = (match or "").strip().lower()
    items = sorted(store.values(), key=lambda x: x.get("last_used_ts", 0), reverse=True)
    if needle:
        items = [
            it for it in items
            if needle in str(it.get("intent", "")).lower() or needle in str(it.get("url_pattern", "")).lower()
        ]
    return items


def clear_cached_actions(intent: str | None = None) -> int:
    store = _load_store()
    if not intent:
        count = len(store)
        if ACTION_CACHE_PATH.is_file():
            ACTION_CACHE_PATH.unlink()
        _rebuild_bloom_if_needed({})
        return count
    norm = normalize_intent(intent)
    keep = {k: v for k, v in store.items() if v.get("intent") != norm}
    removed = len(store) - len(keep)
    if removed:
        _save_store(keep)
    return removed
