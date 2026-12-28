"""Zero-token reusable workflow macros stored in ~/.snaptab/macros."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from snaptab.config import STATE_DIR

MACROS_DIR = STATE_DIR / "macros"
_NAME_RE = re.compile(r"^[a-zA-Z0-9_-]+$")
_VAR_RE = re.compile(r"\{\{([a-zA-Z0-9_.-]+)\}\}")


def _validate_name(name: str) -> str:
    if not _NAME_RE.match(name):
        raise ValueError(f"Invalid macro name '{name}'. Use only letters, digits, '-' and '_'.")
    return name


def _macro_path(name: str) -> Path:
    return MACROS_DIR / f"{_validate_name(name)}.json"


def save_macro(name: str, steps: list[dict[str, Any]], description: str = "") -> Path:
    if not isinstance(steps, list) or not steps:
        raise ValueError("Macro steps must be a non-empty JSON list.")
    MACROS_DIR.mkdir(parents=True, exist_ok=True)
    path = _macro_path(name)
    payload = {"name": name, "description": description, "steps": steps}
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def list_macros() -> list[dict[str, Any]]:
    if not MACROS_DIR.is_dir():
        return []
    out: list[dict[str, Any]] = []
    for p in sorted(MACROS_DIR.glob("*.json")):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            out.append({
                "name": data.get("name", p.stem),
                "steps": len(data.get("steps", [])),
                "description": data.get("description", ""),
            })
        except Exception:
            out.append({"name": p.stem, "steps": 0, "description": "(invalid JSON)"})
    return out


def load_macro(name: str) -> dict[str, Any]:
    path = _macro_path(name)
    if not path.is_file():
        raise FileNotFoundError(f"Macro '{name}' not found.")
    return json.loads(path.read_text(encoding="utf-8"))


def delete_macro(name: str) -> bool:
    path = _macro_path(name)
    if not path.is_file():
        return False
    path.unlink()
    return True


def _sub_obj(obj: Any, variables: dict[str, str]) -> Any:
    if isinstance(obj, str):
        def _rep(m: re.Match[str]) -> str:
            key = m.group(1)
            if key not in variables:
                raise ValueError(f"Missing macro variable '{{{{{key}}}}}' (pass --var {key}=VALUE)")
            return variables[key]
        return _VAR_RE.sub(_rep, obj)
    if isinstance(obj, list):
        return [_sub_obj(item, variables) for item in obj]
    if isinstance(obj, dict):
        return {k: _sub_obj(v, variables) for k, v in obj.items()}
    return obj


def render_macro_steps(steps: list[dict[str, Any]], variables: dict[str, str]) -> list[dict[str, Any]]:
    return _sub_obj(steps, variables)


def run_macro_trace_jit(
    steps: list[dict[str, Any]],
    dispatch_fn: Any,
    *,
    current_url_fn: Any = None,
) -> dict[str, Any]:
    """Trace-JIT multi-step macro runner with 4-shape PIC replay, deterministic self-healing, and post-condition guards."""
    from snaptab.action_cache import bump_hit, extract_durable_selectors, find_self_heal_candidate, lookup_action

    completed = 0
    heals = 0
    pic_hits = 0
    last_res: dict[str, Any] = {"ok": True}

    for idx, raw_step in enumerate(steps):
        step = dict(raw_step)
        op = str(step.get("op") or "")
        intent = str(step.get("intent") or "").strip()
        guard = step.get("assert")
        step_params = {k: v for k, v in step.items() if k not in ("op", "intent", "assert")}

        if intent and op in ("click", "fill", "type", "select"):
            cur_url = str(current_url_fn() if current_url_fn else step_params.get("url") or "")
            cached = lookup_action(cur_url, intent)
            acted = False
            if cached:
                for sel in cached.get("selectors") or []:
                    try_p = {**step_params, "target": sel, "timeout": int(step_params.get("timeout", 2500))}
                    res = dispatch_fn(op, try_p)
                    if res.get("ok"):
                        bump_hit(cur_url, intent)
                        pic_hits += 1
                        last_res = res
                        acted = True
                        break
                if not acted:
                    # Deterministic Trace-JIT side-exit self-heal via live snap
                    snap_res = dispatch_fn("snap", {"limit": 80, "all": True})
                    cand = find_self_heal_candidate(cached, snap_res.get("items") or []) if snap_res.get("ok") else None
                    if cand:
                        heal_p = {**step_params, "ref": cand["ref"]}
                        res = dispatch_fn(op, heal_p)
                        if res.get("ok"):
                            new_sels = extract_durable_selectors(cand, fallback_target=f"text={cand.get('label', '')}")
                            if new_sels:
                                bump_hit(cur_url, intent, healed=True, new_selectors=new_sels, new_meta=cand)
                            heals += 1
                            last_res = res
                            acted = True
            if not acted:
                if "target" in step_params or "ref" in step_params:
                    last_res = dispatch_fn(op, step_params)
                else:
                    return {
                        "ok": False,
                        "failed_step": idx,
                        "step": step,
                        "error": f"Trace-JIT step {idx} ('{intent}') missed PIC cache and self-heal",
                    }
        else:
            last_res = dispatch_fn(op, step_params)

        if not last_res.get("ok"):
            return {"ok": False, "failed_step": idx, "step": step, **last_res}

        # Guarded post-condition assertion (eventually() polling)
        if isinstance(guard, dict) and guard:
            g_res = dispatch_fn("assert", guard)
            if not g_res.get("ok"):
                return {
                    "ok": False,
                    "failed_step": idx,
                    "guard_failed": True,
                    "step": step,
                    **g_res,
                }
        completed += 1

    return {
        "ok": True,
        "steps_completed": completed,
        "pic_hits": pic_hits,
        "heals": heals,
        "last": last_res,
    }
