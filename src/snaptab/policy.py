"""Declarative Cedar-style Policy Enforcement Point (PEP) and NOCA runtime controls.

Controls implemented:
1. Separation of Authority: {{secret:NAME}} placeholder resolution at dispatch time (never logged).
2. Observation-Bound Actions: @<snap_id>:<ref> verification rejecting stale refs with STALE_REF.
3. Reconciliation WAL: Pre-/post-dispatch JSONL audit log for mutating operations.
4. Exact-Call Single-Use Approvals: Deterministic approval tokens bound to (op, params, snap_id).
5. Declarative Permit/Forbid/Approve Policy: Loaded from ~/.snaptab/policy.json (forbid > approve > permit).
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import time
import urllib.parse
from pathlib import Path
from typing import Any

from snaptab.config import STATE_DIR
from snaptab.security import HIGH_RISK_SINKS

MUTATING_OPS = frozenset(
    {
        "click",
        "fill",
        "form_fill",
        "type",
        "select",
        "press",
        "eval",
        "eval_proc",
        "fetch",
        "upload",
        "open",
        "go",
        "newtab",
        "closetab",
        "dismiss_cookies",
    }
)


def verify_evidence_gate(result: dict[str, Any], expect: dict[str, Any] | None) -> tuple[bool, str]:
    """NOCA Control 5: Evidence-Gated Completion verifying post-condition artifacts before success."""
    if not expect:
        return True, ""
    if not result.get("ok"):
        return False, f"EVIDENCE_GATE_FAILED: action itself failed ({result.get('error', 'unknown')})"
    url_sub = str(expect.get("url_contains") or "").strip()
    if url_sub:
        got_url = str(result.get("url") or (result.get("snap") or {}).get("url") or "")
        if url_sub.lower() not in got_url.lower():
            return False, f"EVIDENCE_GATE_FAILED: URL '{got_url}' missing '{url_sub}'"
    if "submitted" in expect and bool(result.get("submitted")) != bool(expect["submitted"]):
        return False, f"EVIDENCE_GATE_FAILED: expected submitted={expect['submitted']}, got {result.get('submitted')}"
    if "min_filled" in expect and int(result.get("filled_count", 0)) < int(expect["min_filled"]):
        return False, f"EVIDENCE_GATE_FAILED: expected >= {expect['min_filled']} filled fields, got {result.get('filled_count', 0)}"
    return True, ""

_SECRET_RE = re.compile(r"\{\{secret:([A-Za-z0-9_.-]+)\}\}")
_OBS_REF_RE = re.compile(r"^@?(s[0-9a-f]{8}):(\d+)$", re.IGNORECASE)


def policy_file_path() -> Path:
    env_path = os.environ.get("SNAPTAB_POLICY_FILE")
    if env_path:
        return Path(env_path).expanduser()
    return STATE_DIR / "policy.json"


def secrets_file_path() -> Path:
    return STATE_DIR / "secrets.json"


def wal_file_path() -> Path:
    return STATE_DIR / "action_wal.jsonl"


def parse_observation_ref(target: Any) -> tuple[str | None, str]:
    """Parse '@s1a2b3c4d:5' into ('s1a2b3c4d', '@5'), or return (None, original_target)."""
    s = str(target or "").strip()
    m = _OBS_REF_RE.match(s)
    if m:
        return m.group(1).lower(), f"@{m.group(2)}"
    return None, s


def validate_snap_id(expected_snap_id: str | None, current_snap_id: str | None) -> tuple[bool, str]:
    """NOCA Control 2: Reject stale observation-bound actions loudly with STALE_REF."""
    if not expected_snap_id:
        return True, ""
    if not current_snap_id:
        return False, f"STALE_REF: no active snapshot on tab to verify {expected_snap_id}"
    if expected_snap_id.lower() != current_snap_id.lower():
        return (
            False,
            f"STALE_REF: action targeted snapshot {expected_snap_id}, but current tab snapshot is {current_snap_id}",
        )
    return True, ""


def _load_secret_value(name: str) -> str | None:
    env_key = f"SNAPTAB_SECRET_{re.sub(r'[^A-Za-z0-9_]', '_', name).upper()}"
    if env_key in os.environ:
        return os.environ[env_key]
    sf = secrets_file_path()
    if sf.is_file():
        try:
            data = json.loads(sf.read_text(encoding="utf-8"))
            if isinstance(data, dict) and name in data:
                return str(data[name])
        except Exception:
            pass
    return None


def resolve_secret_placeholders(params: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """NOCA Control 1: Substitute {{secret:NAME}} placeholders in-memory at dispatch time."""
    used: list[str] = []

    def _sub(val: Any) -> Any:
        if isinstance(val, str):
            if "{{secret:" not in val:
                return val

            def repl(m: re.Match[str]) -> str:
                key = m.group(1)
                sec = _load_secret_value(key)
                if sec is None:
                    raise KeyError(f"Secret not found: {key}")
                used.append(key)
                return sec

            return _SECRET_RE.sub(repl, val)
        if isinstance(val, dict):
            return {k: _sub(v) for k, v in val.items()}
        if isinstance(val, list):
            return [_sub(v) for v in val]
        return val

    return _sub(params), used


def redact_secrets(params: dict[str, Any]) -> dict[str, Any]:
    """Ensure secret values or placeholders never leak raw values into WAL logs."""
    out: dict[str, Any] = {}
    for k, v in params.items():
        if k in ("_approval_token", "token", "password", "secret"):
            out[k] = "[REDACTED]"
        elif isinstance(v, str) and "{{secret:" in v:
            out[k] = v  # placeholder only, never resolved value
        else:
            out[k] = v
    return out


def compute_approval_token(op: str, params: dict[str, Any], snap_id: str | None = None) -> str:
    """NOCA Control 4: Deterministic exact-call approval token bound to op, params, and snap_id."""
    clean = {k: v for k, v in params.items() if k != "_approval_token"}
    canon = json.dumps(
        {"op": op, "params": clean, "snap_id": snap_id or ""},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return "apr_" + hashlib.sha256(canon.encode("utf-8")).hexdigest()[:16]


def _host_from_url(url: str) -> str:
    if not url:
        return ""
    try:
        p = urllib.parse.urlparse(url)
        return (p.hostname or "").lower()
    except Exception:
        return ""


def _matches_domain(host: str, patterns: list[str]) -> bool:
    if not patterns:
        return False
    h = host.lower()
    for pat in patterns:
        p = str(pat).strip().lower()
        if not p:
            continue
        if p == "*" or h == p or fnmatch.fnmatch(h, p) or (p.startswith("*.") and h == p[2:]):
            return True
    return False


class PolicyEngine:
    """Sub-millisecond declarative PEP with mtime cache, single-use approvals, and WAL."""

    def __init__(self) -> None:
        self._cached_path: Path | None = None
        self._cached_mtime: float = -1.0
        self._cached_policy: dict[str, Any] = {}
        self._consumed_approvals: set[str] = set()

    def load_policy(self) -> dict[str, Any]:
        p = policy_file_path()
        if not p.is_file():
            return {}
        try:
            mtime = p.stat().st_mtime
            if self._cached_path == p and self._cached_mtime == mtime:
                return self._cached_policy
            data = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return {}
            self._cached_path = p
            self._cached_mtime = mtime
            self._cached_policy = data
            return data
        except Exception:
            # Fail-closed if policy file exists but is malformed JSON
            return {"default_effect": "forbid", "_malformed": True}

    def evaluate(
        self,
        op: str,
        params: dict[str, Any],
        *,
        current_url: str = "",
        snap_id: str | None = None,
        tainted: bool = False,
    ) -> dict[str, Any]:
        """Evaluate policy (forbid > approve > permit). Returns {'allowed': bool, ...}."""
        pol = self.load_policy()
        if not pol:
            return {"allowed": True, "effect": "permit"}
        if pol.get("_malformed"):
            return {
                "allowed": False,
                "code": "POLICY_ERROR",
                "error": f"Malformed policy file at {policy_file_path()} (fail-closed).",
            }

        target_url = str(params.get("url") or current_url or "")
        host = _host_from_url(target_url)

        # Top-level domain denylist / allowlist
        denylist = [str(x) for x in (pol.get("domain_denylist") or [])]
        if host and _matches_domain(host, denylist):
            return {
                "allowed": False,
                "code": "POLICY_FORBID",
                "error": f"Policy forbids '{op}' on denied domain '{host}'.",
            }
        allowlist = [str(x) for x in (pol.get("domain_allowlist") or [])]
        if allowlist and host and not _matches_domain(host, allowlist):
            return {
                "allowed": False,
                "code": "POLICY_FORBID",
                "error": f"Policy forbids '{op}' on domain '{host}' (not in domain_allowlist).",
            }

        # CaMeL Layer 4: optional taint-flow sink blocking
        if tainted and pol.get("block_tainted_sinks") and op in HIGH_RISK_SINKS:
            return {
                "allowed": False,
                "code": "TAINT_FORBID",
                "error": f"Policy blocks untrusted-tainted input from reaching high-risk sink '{op}'.",
            }

        # Cedar precedence: forbid > approve > permit
        matched_approve = False
        matched_permit = False
        for rule in pol.get("rules") or []:
            if not isinstance(rule, dict):
                continue
            ops = [str(x) for x in (rule.get("ops") or ["*"])]
            if "*" not in ops and op not in ops:
                continue
            domains = [str(x) for x in (rule.get("domains") or ["*"])]
            if domains != ["*"] and (not host or not _matches_domain(host, domains)):
                continue
            eff = str(rule.get("effect") or "permit").lower()
            if eff == "forbid":
                reason = str(rule.get("reason") or f"Policy forbids '{op}' on '{host or 'current page'}'.")
                return {"allowed": False, "code": "POLICY_FORBID", "error": reason}
            if eff == "approve":
                matched_approve = True
            elif eff == "permit":
                matched_permit = True

        if matched_approve:
            expected = compute_approval_token(op, params, snap_id=snap_id)
            provided = str(params.get("_approval_token") or os.environ.get("SNAPTAB_APPROVAL_TOKEN") or "")
            if provided and provided == expected and provided not in self._consumed_approvals:
                self._consumed_approvals.add(provided)
                return {"allowed": True, "effect": "approved"}
            return {
                "allowed": False,
                "code": "APPROVAL_REQUIRED",
                "approval_token": expected,
                "error": (
                    f"Single-use approval required for '{op}'. "
                    f"Re-run with SNAPTAB_APPROVAL_TOKEN={expected} (bound to exact call + snap_id)."
                ),
            }

        if matched_permit:
            return {"allowed": True, "effect": "permit"}

        default_eff = str(pol.get("default_effect") or "permit").lower()
        if default_eff == "forbid":
            return {
                "allowed": False,
                "code": "POLICY_FORBID",
                "error": f"Policy default_effect=forbid rejected '{op}'.",
            }
        return {"allowed": True, "effect": "permit"}

    def log_wal(self, phase: str, op: str, params: dict[str, Any], *, ok: bool | None = None, snap_id: str | None = None) -> None:
        """NOCA Control 3: Append mutating action intent/result to reconciliation WAL."""
        if op not in MUTATING_OPS:
            return
        try:
            STATE_DIR.mkdir(parents=True, exist_ok=True)
            rec: dict[str, Any] = {
                "ts": round(time.time(), 3),
                "phase": phase,
                "op": op,
                "params": redact_secrets(params),
            }
            if snap_id:
                rec["snap_id"] = snap_id
            if ok is not None:
                rec["ok"] = ok
            with open(wal_file_path(), "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n")
        except OSError:
            pass


_DEFAULT_POLICY_ENGINE = PolicyEngine()


def get_policy_engine() -> PolicyEngine:
    return _DEFAULT_POLICY_ENGINE
