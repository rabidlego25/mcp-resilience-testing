"""Stable, cross-process sub-seeding.

Python's builtin ``hash()`` is salted per process, so it must never be used to derive
reproducible seeds. We hash with SHA-256 instead, which is bit-for-bit stable across runs
and machines — the property that makes a scenario a real benchmark.
"""

from __future__ import annotations

import hashlib


def derive_seed(*parts: object) -> int:
    """Derive a stable 63-bit seed from the given parts (e.g. base seed + mutator name)."""
    payload = "::".join(str(p) for p in parts).encode("utf-8")
    digest = hashlib.sha256(payload).digest()
    return int.from_bytes(digest[:8], "big") & ((1 << 63) - 1)
