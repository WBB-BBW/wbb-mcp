"""Merge two explicit cubic segments using a conservative split-control bound."""

import math
from .curve_quality import segment


def split(controls, t):
    def mix(a, b):
        return tuple((1 - t) * a[k] + t * b[k] for k in (0, 1))

    a, b, c, d = controls
    ab, bc, cd = mix(a, b), mix(b, c), mix(c, d)
    abc, bcd = mix(ab, bc), mix(bc, cd)
    center = mix(abc, bcd)
    return (a, ab, abc, center), (center, bcd, cd, d)


def remove(contour, index, t):
    if not math.isfinite(t) or not 0.05 <= t <= 0.95:
        raise ValueError("Split fraction must be between 0.05 and 0.95")
    if not contour.closed or len(contour.points) < 4:
        raise ValueError(
            "Cubic merging needs a closed contour with at least four anchors"
        )
    if index <= 0 or index >= len(contour.points):
        raise ValueError("Choose an existing non-start node to merge")
    a, b, c = (
        contour.points[index - 1],
        contour.points[index],
        contour.points[(index + 1) % len(contour.points)],
    )
    left, right = segment(a, b), segment(b, c)
    merged = (
        a.anchor,
        tuple(a.anchor[k] + (left[1][k] - a.anchor[k]) / t for k in (0, 1)),
        tuple(c.anchor[k] + (right[2][k] - c.anchor[k]) / (1 - t) for k in (0, 1)),
        c.anchor,
    )
    halves = split(merged, t)
    bound = max(
        math.dist(x, y)
        for old, new in zip((left, right), halves)
        for x, y in zip(old, new)
    )
    candidate = contour.model_copy(deep=True)
    candidate.points[index - 1].right = merged[1]
    candidate.points[(index + 1) % len(candidate.points)].left = merged[2]
    candidate.points.pop(index)
    return (
        candidate,
        bound,
        dict(
            removed_node_index=index,
            split_fraction=t,
            anchors_before=len(contour.points),
            anchors_after=len(candidate.points),
            scope="Candidate is split at the requested fraction and each half compared by cubic control points. Bound covers a continuous piecewise parameter correspondence, not the same global parameter or reference fidelity.",
        ),
    )
