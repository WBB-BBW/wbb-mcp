"""Join measurements are review candidates, never inferred artistic corner intent."""

import math


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1])


def unit(v):
    length = math.hypot(*v)
    return (v[0] / length, v[1] / length) if length > 1e-10 else None


def segment(a, b):
    return (a.anchor, a.right or a.anchor, b.left or b.anchor, b.anchor)


def curvature(controls, end):
    a, b, c, d = controls
    tangent = sub(d, c) if end else sub(b, a)
    if math.hypot(*tangent) < 1e-10:
        return None
    first = [3 * x for x in tangent]
    second = [
        6 * (d[k] - 2 * c[k] + b[k] if end else c[k] - 2 * b[k] + a[k]) for k in (0, 1)
    ]
    return (first[0] * second[1] - first[1] * second[0]) / math.hypot(*first) ** 3


def join(contour, index):
    pts = contour.points
    if not contour.closed and index in (0, len(pts) - 1):
        return None
    prev, point, nxt = pts[index - 1], pts[index], pts[(index + 1) % len(pts)]
    incoming, outgoing = segment(prev, point), segment(point, nxt)
    # Endpoint derivatives can vanish on handle-free straight segments. Use the
    # first nonzero control difference for their limiting tangent direction.
    left = next(
        (v for q in reversed(incoming[:-1]) if (v := unit(sub(point.anchor, q)))), None
    )
    right = next((v for q in outgoing[1:] if (v := unit(sub(q, point.anchor)))), None)
    angle = (
        math.degrees(
            math.acos(max(-1, min(1, sum(a * b for a, b in zip(left, right)))))
        )
        if left and right
        else None
    )
    k1, k2 = curvature(incoming, True), curvature(outgoing, False)
    lengths = [
        sum(math.dist(a, b) for a, b in zip(s, s[1:])) for s in (incoming, outgoing)
    ]
    return dict(
        node_index=index,
        anchor=list(point.anchor),
        tangent_angle_deg=angle,
        curvature_in_per_pt=k1,
        curvature_out_per_pt=k2,
        curvature_jump_per_pt=abs(k2 - k1)
        if k1 is not None and k2 is not None
        else None,
        adjacent_control_polygon_lengths_pt=lengths,
        both_handles_nonzero=unit(sub(point.anchor, point.left or point.anchor))
        is not None
        and unit(sub(point.right or point.anchor, point.anchor)) is not None,
    )


def inspect(scene, max_findings=500):
    findings = []
    total = 0
    counts = dict(
        tangent_break_candidate=0,
        short_segment_candidate=0,
        curvature_jump_candidate=0,
        unresolved_tangent=0,
    )
    for obj in scene.objects:
        for shape in obj.shapes:
            for ci, contour in enumerate(shape.paths):
                for i in range(len(contour.points)):
                    item = join(contour, i)
                    if item is None:
                        continue
                    codes = []
                    angle = item["tangent_angle_deg"]
                    if angle is None:
                        codes.append("unresolved_tangent")
                    elif angle > 5:
                        codes.append("tangent_break_candidate")
                    if min(item["adjacent_control_polygon_lengths_pt"]) < 2:
                        codes.append("short_segment_candidate")
                    if (
                        angle is not None
                        and angle <= 5
                        and (item["curvature_jump_per_pt"] or 0) > 0.1
                    ):
                        codes.append("curvature_jump_candidate")
                    if codes:
                        total += 1
                        for code in codes:
                            counts[code] += 1
                        if len(findings) < max_findings:
                            findings.append(
                                dict(
                                    object_id=obj.id,
                                    shape_id=shape.id,
                                    contour_index=ci,
                                    codes=codes,
                                    **item,
                                )
                            )
    return dict(
        findings=findings,
        total_flagged_nodes=total,
        counts=counts,
        truncated=total > len(findings),
        max_findings=max_findings,
        thresholds=dict(
            tangent_angle_deg=5, control_polygon_length_pt=2, curvature_jump_per_pt=0.1
        ),
        scope="Numeric join candidates only. Intentional corners require client review; thresholds are heuristics, not reference or aesthetic scores. Repeated masters are inspected before expansion. No edits performed.",
    )


def smooth(contour, indices):
    if not contour.closed:
        raise ValueError("Node smoothing currently requires closed contours")
    if len(set(indices)) != len(indices):
        raise ValueError("Duplicate smooth node index")
    result = contour.model_copy(deep=True)
    for i in indices:
        if i < 0 or i >= len(contour.points):
            raise ValueError("Unknown smooth node index")
        p = contour.points[i]
        left, right = (
            sub(p.anchor, p.left or p.anchor),
            sub(p.right or p.anchor, p.anchor),
        )
        a, b = unit(left), unit(right)
        if not a or not b:
            raise ValueError(
                "Smooth nodes need two nonzero handles; corner intent is not inferred"
            )
        tangent = unit((a[0] + b[0], a[1] + b[1]))
        if not tangent:
            raise ValueError("Opposite tangent cusp cannot be smoothed conservatively")
        target = result.points[i]
        target.left = tuple(
            p.anchor[k] - math.hypot(*left) * tangent[k] for k in (0, 1)
        )
        target.right = tuple(
            p.anchor[k] + math.hypot(*right) * tangent[k] for k in (0, 1)
        )
    return result
