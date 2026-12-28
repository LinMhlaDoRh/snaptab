"""Optimal Burton Bloom Filter for O(1) tracker domain filtering and action-cache miss gating.

Uses optimal sizing: m = ceil(-n * ln(p) / (ln(2)^2)), k = round((m / n) * ln(2))
with Kirsch-Mitzenmacher double-hashing over BLAKE2b (stdlib only, zero dependencies).
"""

from __future__ import annotations

import hashlib
import math
from typing import Iterable


class BloomFilter:
    """Compact, L1/L2-cache-friendly Bloom filter with zero false negatives."""

    def __init__(self, expected_items: int = 10_000, fp_rate: float = 0.001) -> None:
        n = max(1, int(expected_items))
        p = min(max(float(fp_rate), 1e-9), 0.5)
        ln2 = math.log(2.0)
        m = max(64, int(math.ceil(-n * math.log(p) / (ln2 * ln2))))
        self.num_bits = m
        self.num_hashes = max(1, int(round((m / n) * ln2)))
        self._bits = bytearray((m + 7) >> 3)
        self._count = 0

    @property
    def size_bytes(self) -> int:
        return len(self._bits)

    def _hashes(self, item: str) -> tuple[int, int]:
        digest = hashlib.blake2b(item.encode("utf-8"), digest_size=16).digest()
        h1 = int.from_bytes(digest[:8], "little")
        h2 = int.from_bytes(digest[8:], "little") | 1  # ensure odd step
        return h1, h2

    def add(self, item: str) -> None:
        h1, h2 = self._hashes(item)
        m = self.num_bits
        bits = self._bits
        for i in range(self.num_hashes):
            idx = (h1 + i * h2) % m
            bits[idx >> 3] |= 1 << (idx & 7)
        self._count += 1

    def update(self, items: Iterable[str]) -> None:
        for it in items:
            self.add(it)

    def __contains__(self, item: str) -> bool:
        h1, h2 = self._hashes(item)
        m = self.num_bits
        bits = self._bits
        for i in range(self.num_hashes):
            idx = (h1 + i * h2) % m
            if not (bits[idx >> 3] & (1 << (idx & 7))):
                return False
        return True

    def __len__(self) -> int:
        return self._count


# Built-in common third-party analytics/ad/beacon domains (non-destructive, never blocks hero assets)
_COMMON_TRACKER_DOMAINS: tuple[str, ...] = (
    "google-analytics.com",
    "googletagmanager.com",
    "doubleclick.net",
    "googlesyndication.com",
    "googleadservices.com",
    "connect.facebook.net",
    "analytics.tiktok.com",
    "bat.bing.com",
    "hotjar.com",
    "static.hotjar.com",
    "mixpanel.com",
    "api.mixpanel.com",
    "segment.io",
    "cdn.segment.com",
    "api.segment.io",
    "amplitude.com",
    "api2.amplitude.com",
    "fullstory.com",
    "rs.fullstory.com",
    "clarity.ms",
    "snap.licdn.com",
    "px.ads.linkedin.com",
    "adservice.google.com",
    "pagead2.googlesyndication.com",
    "sentry.io",
    "browser.sentry-cdn.com",
    "intercom.io",
    "widget.intercom.io",
    "newrelic.com",
    "js-agent.newrelic.com",
    "bam.nr-data.net",
    "scorecardresearch.com",
    "quantserve.com",
    "criteo.com",
    "taboola.com",
    "outbrain.com",
    "adsrvr.org",
    "pubmatic.com",
    "rubiconproject.com",
    "openx.net",
    "amazon-adsystem.com",
)

_TRACKER_BLOOM = BloomFilter(expected_items=256, fp_rate=0.001)
_TRACKER_BLOOM.update(_COMMON_TRACKER_DOMAINS)


def is_tracker_domain(host: str) -> bool:
    """O(1) Bloom-gated check for known third-party tracking/ad beacon domains."""
    h = (host or "").strip().lower().rstrip(".")
    if not h:
        return False
    parts = h.split(".")
    for i in range(max(0, len(parts) - 3), len(parts) - 1):
        cand = ".".join(parts[i:])
        if cand in _TRACKER_BLOOM and cand in _COMMON_TRACKER_DOMAINS:
            return True
    return False
