"""Single-threaded nearest-point and segment scan for flight-to-flight distance."""

import numpy as np
from numba import njit
from numpy.typing import NDArray

type FloatArray = NDArray[np.float64]


@njit(cache=True, fastmath=False, boundscheck=True)
def scan(
    source: FloatArray,
    target: FloatArray,
    vx: FloatArray,
    vy: FloatArray,
    dd: FloatArray,
    inv_dd: FloatArray,
    seg_ok: NDArray[np.bool_],
) -> tuple[FloatArray, int, float, FloatArray, float]:
    """Return capped errors, hit count, span, backtracking terms and uncapped peak."""
    n, m = len(source), len(target)
    errors = np.empty(n, dtype=np.float64)
    back = np.empty(n, dtype=np.float64)
    hits = 0
    first = np.inf
    last = -np.inf
    previous = 0.0
    peak = 0.0
    for i in range(n):
        best = np.inf
        position = 0.0
        for j in range(m):
            # Strict comparisons retain the first match in point/segment order.
            dx = source[i, 0] - target[j, 0]
            dy = source[i, 1] - target[j, 1]
            point_d2 = dx * dx + dy * dy
            if point_d2 < best:
                best = point_d2
                position = float(j)
            if j + 1 == m or not seg_ok[j]:
                continue
            proj = dx * vx[j] + dy * vy[j]
            if 0.0 < proj < dd[j]:
                h = proj * inv_dd[j]
                ux = dx - h * vx[j]
                uy = dy - h * vy[j]
                seg_d2 = ux * ux + uy * uy + 0.008 * dd[j] * h * (1.0 - h)
                if seg_d2 < best:
                    best = seg_d2
                    position = j + h

        error = np.sqrt(best)
        peak = max(peak, error)
        errors[i] = min(error, 320.0)
        if error <= 100.0:
            if hits:
                back[hits - 1] = max(0.0, previous - position - 1.0)
            previous = position
            first = min(first, position)
            last = max(last, position)
            hits += 1

    span = last - first if hits >= 2 else 0.0
    return errors, hits, span, back[: max(0, hits - 1)], peak
