"""Cosine similarity with the standard library only (design D8).

`math.fsum` keeps the dot product and the norms exact enough for a 1e-9 tolerance;
`math.sumprod` would be shorter but only exists from Python 3.12 (the minimum is 3.11).
In S08 Postgres computes the distance (`<=>`, i.e. `1 - cosine`), so these values are
directly comparable with it.
"""

import math
from collections.abc import Sequence


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    """`(a . b) / (|a| * |b|)`, clamped to [-1, 1] to absorb rounding.

    Raises `ValueError` if the vectors are empty, have different lengths or a zero norm.
    """
    if len(a) != len(b):
        raise ValueError(f"vectors have different lengths: {len(a)} and {len(b)}")
    if not a:
        raise ValueError("vectors are empty")
    norm_a = math.sqrt(math.fsum(x * x for x in a))
    norm_b = math.sqrt(math.fsum(x * x for x in b))
    if norm_a == 0 or norm_b == 0:
        raise ValueError("a vector has zero norm")
    dot = math.fsum(x * y for x, y in zip(a, b, strict=True))
    return max(-1.0, min(1.0, dot / (norm_a * norm_b)))
