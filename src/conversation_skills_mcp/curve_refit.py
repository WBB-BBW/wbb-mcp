"""Explicit span fitting with a full-piece cubic control bound, not sample acceptance."""

import math
from pydantic import Field, model_validator
from .models import Model
from .curve_quality import segment, unit, sub, join
from .cubic_merge import split


class RefitSpan(Model):
    start_node: int = Field(ge=0, le=1999)
    end_node: int = Field(ge=2, le=1999)
    protected_nodes: list[int] = Field(default_factory=list, max_length=2000)

    @model_validator(mode="after")
    def valid_span(self):
        if not 2 <= self.end_node - self.start_node <= 32:
            raise ValueError("Refit span must cover 2 to 32 segments without wrapping")
        if len(set(self.protected_nodes)) != len(self.protected_nodes) or any(
            i < 0 or i > 1999 for i in self.protected_nodes
        ):
            raise ValueError("Invalid protected node indices")
        return self


def refit_many(contour, requests):
    ordered = sorted(requests, key=lambda r: r.start_node)
    protected = {i for request in requests for i in request.protected_nodes}
    if any(
        request.start_node < i < request.end_node
        for request in ordered
        for i in protected
    ):
        raise ValueError("Refit would remove a globally protected node")
    if not ordered or any(
        a.end_node > b.start_node for a, b in zip(ordered, ordered[1:])
    ):
        raise ValueError("Refit spans must be nonempty and non-overlapping")
    prepared = [(r, *refit(contour, r)) for r in ordered]
    result = contour.model_copy(deep=True)
    for request, candidate, _, _ in reversed(prepared):
        a, b = request.start_node, request.end_node
        result.points[a].right = candidate.points[a].right
        result.points[b].left = candidate.points[a + 1].left
        del result.points[a + 1 : b]
    return (
        result,
        max(item[2] for item in prepared),
        dict(
            anchors_before=len(contour.points),
            anchors_after=len(result.points),
            spans=[item[3] for item in prepared],
            scope="Disjoint spans compare directly to the original; maximum piecewise bound applies to this contour. Shared endpoints retain position and independent handles. Not cumulative across task versions.",
        ),
    )


def at(controls, t):
    weights = ((1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t * t, t**3)
    return tuple(sum(p[k] * w for p, w in zip(controls, weights)) for k in (0, 1))


def restricted(controls, lo, hi):
    left, _ = split(controls, hi)
    if lo == 0:
        return left
    _, result = split(left, lo / hi)
    return result


def refit(contour, request):
    a, b = request.start_node, request.end_node
    if not contour.closed or b >= len(contour.points):
        raise ValueError("Refit requires an existing non-wrapping closed span")
    if len(contour.points) - (b - a - 1) < 3:
        raise ValueError("Refit would leave fewer than three anchors")
    if any(i >= len(contour.points) for i in request.protected_nodes):
        raise ValueError("Unknown protected node index")
    if any(a < i < b for i in request.protected_nodes):
        raise ValueError("Refit would remove a protected node")
    for i in range(a + 1, b):
        quality = join(contour, i)
        if quality["tangent_angle_deg"] is None or quality["tangent_angle_deg"] > 30:
            raise ValueError("Refit span contains a sharp or unresolved interior join")
    original = [segment(contour.points[i], contour.points[i + 1]) for i in range(a, b)]
    lengths = [sum(math.dist(x, y) for x, y in zip(c, c[1:])) for c in original]
    if any(length <= 1e-9 for length in lengths):
        raise ValueError("Refit span contains a degenerate segment")
    total = sum(lengths)
    knots = [0.0]
    acc = 0.0
    for length in lengths:
        acc += length
        knots.append(acc / total)
    knots[-1] = 1.0
    start, end = original[0][0], original[-1][-1]
    u = next((v for p in original[0][1:] if (v := unit(sub(p, start)))), None)
    v = next((d for p in reversed(original[-1][:-1]) if (d := unit(sub(end, p)))), None)
    if u is None or v is None:
        raise ValueError("Refit endpoints have unresolved tangents")
    aa = ab = bb = ar = br = 0.0
    for index, c in enumerate(original):
        lo, hi = knots[index : index + 2]
        weight = hi - lo
        for j in range(5):
            local = j / 4
            t = lo + weight * local
            p = at(c, local)
            w1, w2 = 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t * t
            base = tuple(
                start[k] * ((1 - t) ** 3 + w1) + end[k] * (w2 + t**3) for k in (0, 1)
            )
            x = tuple(w1 * z for z in u)
            y = tuple(-w2 * z for z in v)
            r = sub(p, base)
            aa += weight * sum(z * z for z in x)
            ab += weight * sum(q * z for q, z in zip(x, y))
            bb += weight * sum(z * z for z in y)
            ar += weight * sum(q * z for q, z in zip(x, r))
            br += weight * sum(q * z for q, z in zip(y, r))
    determinant = aa * bb - ab * ab
    if determinant <= 1e-12 * max(aa * bb, 1e-30):
        raise ValueError("Refit endpoint tangent fit is ill-conditioned")
    alpha, beta = (ar * bb - br * ab) / determinant, (br * aa - ar * ab) / determinant
    if min(alpha, beta) <= 0 or not all(math.isfinite(x) for x in (alpha, beta)):
        raise ValueError("Refit requires positive finite tangent lengths")
    fitted = (
        start,
        tuple(start[k] + alpha * u[k] for k in (0, 1)),
        tuple(end[k] - beta * v[k] for k in (0, 1)),
        end,
    )
    # Acceptance compares ALL four controls on EACH original cubic, after exact
    # de Casteljau restriction of the candidate. Samples only choose the fit.
    piece_bounds = [
        max(
            math.dist(x, y)
            for x, y in zip(c, restricted(fitted, knots[i], knots[i + 1]))
        )
        for i, c in enumerate(original)
    ]
    result = contour.model_copy(deep=True)
    result.points[a].right = fitted[1]
    result.points[b].left = fitted[2]
    del result.points[a + 1 : b]
    return (
        result,
        max(piece_bounds),
        dict(
            start_node=a,
            end_node=b,
            anchors_before=len(contour.points),
            anchors_after=len(result.points),
            parameter_knots=knots,
            piece_bounds_pt=piece_bounds,
            endpoint_tangent_directions_preserved=True,
            scope="Least squares chooses tangent lengths; all-piece control bounds decide acceptance. Explicit span only, no automatic artwork corner selection. Floating-point piecewise parameter correspondence, not reference fidelity.",
        ),
    )
