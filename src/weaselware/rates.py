from __future__ import annotations

import math


def delta_rate(current: float, previous: float, seconds: float) -> float | None:
    """Counter resets are missing data, not a negative rate or a synthetic spike."""
    if not all(math.isfinite(v) for v in (current, previous, seconds)):
        return None
    if seconds <= 0 or current < previous or current < 0 or previous < 0:
        return None
    return (current - previous) / seconds
