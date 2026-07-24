"""Deterministic embedding substitute for tests/local, plus cosine similarity.

Production semantic memory uses pgvector; locally we compute similarity in Python
over these deterministic vectors so no external embedding API is required.
"""

from __future__ import annotations

import math

from agent_os.models.mock import _hash_floats


def embed(text: str, dim: int = 64) -> list[float]:
    return _hash_floats(text, dim)


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)
