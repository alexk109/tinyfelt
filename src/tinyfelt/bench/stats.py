"""CI math for duplicate-poker results."""
from __future__ import annotations

import math


def mean_ci(samples: list[float], per_unit_hands: float = 1.0, z: float = 1.96) -> tuple[float, float]:
    """Mean and 95% half-width (both bb/100) of per-group results.

    samples: net bb for the tested bot per independent group (one duplicated deal).
    per_unit_hands: hands the tested bot plays per group (2 for HU pairs, 6 for ring rotations).
    """
    n = len(samples)
    if n == 0:
        return 0.0, 0.0
    m = sum(samples) / n
    if n < 2:
        return m * 100 / per_unit_hands, float("inf")
    var = sum((x - m) ** 2 for x in samples) / (n - 1)
    return m * 100 / per_unit_hands, z * math.sqrt(var / n) * 100 / per_unit_hands
