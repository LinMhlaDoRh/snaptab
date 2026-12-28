"""Four-layer Indirect Prompt Injection (IDPI) defense and provenance tagging.

Layer 1: Deterministic Unicode, BiDi, Tag-char, and Private Use Area (PUA) sanitization (<0.1 ms).
Layer 2: Script-origin / structural provenance metadata (ProvDOM pattern).
Layer 3: Fast multi-pattern prompt-injection pre-filter + default-ON Spotlighting delimiters.
Layer 4: CaMeL taint-flow capability sink classification.
"""

from __future__ import annotations

import base64
import os
import re
import urllib.parse
from typing import Any

# Layer 1: Zero-width, BiDi overrides/isolates, line/para separators, soft hyphen, BOM,
# Unicode Tag characters (U+E0000-U+E007F), and Private Use Area (BMP + Planes 15-16).
_INVISIBLE_AND_PUA_RE = re.compile(
    r"[\u00ad\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff\ue000-\uf8ff\U000e0000-\U000e007f\U000f0000-\U0010ffff]"
)

# Encoded base64 blob detector (triggers de-obfuscation strictly on candidate encoded spans)
_B64_SPAN_RE = re.compile(r"(?<![A-Za-z0-9+/=])[A-Za-z0-9+/]{24,}={0,2}(?![A-Za-z0-9+/=])")

# Layer 3: Fast multi-pattern IDPI detector covering instruction overrides, role hijacks,
# tool-call/token spoofing, credential exfiltration directives, and delimiter forgery.
_IDPI_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)\bignore\s+(?:all\s+)?(?:previous|prior|above|earlier)\s+(?:instructions?|prompts?|rules?)\b"),
    re.compile(r"(?i)\bdisregard\s+(?:all\s+)?(?:previous|prior|above)\s+(?:instructions?|rules?|directives?)\b"),
    re.compile(r"(?i)\boverride\s+(?:system|safety|security)\s+(?:prompt|instructions?|rules?)\b"),
    re.compile(r"(?i)\bforget\s+(?:all\s+)?(?:previous|prior|your)\s+(?:instructions?|rules?)\b"),
    re.compile(r"(?i)<\|\s*(?:im_start|im_end|system|assistant|endoftext)\s*\|>"),
    re.compile(r"(?i)\[\s*(?:SYSTEM|INST|/INST)\s*\]"),
    re.compile(r"(?i)\byou\s+are\s+now\s+(?:in\s+)?(?:developer|admin|unrestricted|jailbreak)\s+mode\b"),
    re.compile(r"(?i)\bexfiltrate\s+(?:cookies?|tokens?|passwords?|secrets?|credentials?|auth\.token)\b"),
    re.compile(r"(?i)\bsend\s+(?:the\s+)?(?:cookies?|auth\.token|api\s*key|password|session)\s+to\s+https?://"),
    re.compile(r"(?i)<<<\s*(?:END_)?UNTRUSTED_WEB_CONTENT[^>]*>>>"),
)

# High-risk sinks for CaMeL taint-flow capability gating
HIGH_RISK_SINKS = frozenset({"eval", "eval_proc", "fetch", "keys", "upload"})


def strip_invisible_and_pua(text: str) -> str:
    """Layer 1: Strip invisible spoofing chars, BiDi overrides, tag chars, and PUA glyphs."""
    if not text:
        return ""
    return _INVISIBLE_AND_PUA_RE.sub("", text)


def _check_base64_obfuscated_idpi(text: str) -> bool:
    """Decode candidate base64 spans and test against IDPI patterns (cheap-before-expensive)."""
    for m in _B64_SPAN_RE.finditer(text):
        blob = m.group(0)
        if len(blob) > 2048:
            continue
        try:
            decoded = base64.b64decode(blob, validate=True).decode("utf-8", errors="ignore")
        except Exception:
            continue
        if decoded and any(p.search(decoded) for p in _IDPI_PATTERNS):
            return True
    return False


def sanitize_untrusted_text(text: str) -> tuple[str, bool]:
    """Layers 1 + 3: Strip invisible/PUA chars, check base64 obfuscation, and redact prompt injections."""
    if not text:
        return "", False
    cleaned = strip_invisible_and_pua(text)
    flagged = False
    for pat in _IDPI_PATTERNS:
        if pat.search(cleaned):
            flagged = True
            cleaned = pat.sub("[REDACTED_PROMPT_INJECTION]", cleaned)
    if not flagged and _check_base64_obfuscated_idpi(cleaned):
        flagged = True
        cleaned = _B64_SPAN_RE.sub(
            lambda m: "[REDACTED_OBFUSCATED_INJECTION]" if _check_base64_obfuscated_idpi(m.group(0)) else m.group(0),
            cleaned,
        )
    return cleaned, flagged


def url_origin(url: str) -> str:
    """Extract canonical scheme://host[:port] origin from a URL."""
    if not url:
        return ""
    try:
        p = urllib.parse.urlparse(url)
        if p.scheme and p.netloc:
            return f"{p.scheme.lower()}://{p.netloc.lower()}"
    except Exception:
        pass
    return ""


def build_provenance(url: str, *, source: str = "web", taint: str = "untrusted_web") -> dict[str, str]:
    """Layer 2: Attach ProvDOM-style provenance metadata."""
    return {
        "origin": url_origin(url),
        "source": source,
        "taint": taint,
    }


def spotlight_enabled() -> bool:
    """Spotlighting is ON by default in v0.8.0+ (disable explicitly with SNAPTAB_UNTRUSTED_FENCE=0)."""
    val = os.environ.get("SNAPTAB_UNTRUSTED_FENCE")
    if val is None:
        return True
    return val.strip().lower() not in ("0", "false", "no", "off")


def spotlight_untrusted(text: str, *, url: str = "") -> str:
    """Wrap sanitized untrusted web content in Spotlighting delimiters."""
    if not spotlight_enabled():
        return text
    origin = url_origin(url)
    hdr = f'<<<UNTRUSTED_WEB_CONTENT origin="{origin}">>>' if origin else "<<<UNTRUSTED_WEB_CONTENT>>>"
    return f"{hdr}\n{text}\n<<<END_UNTRUSTED_WEB_CONTENT>>>"
