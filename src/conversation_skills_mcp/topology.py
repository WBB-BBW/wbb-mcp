"""Adaptive cubic flattening and tolerance-qualified planar topology diagnostics."""

import math
from shapely.geometry import LineString, Polygon
from shapely.validation import explain_validity


def flatten(contour, tolerance=0.05):
    output = [contour.points[0].anchor]

    def mid(a, b):
        return ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)

    def distance(p, a, b):
        dx, dy = b[0] - a[0], b[1] - a[1]
        if dx == dy == 0:
            return math.dist(p, a)
        t = max(
            0, min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy))
        )
        return math.dist(p, (a[0] + t * dx, a[1] + t * dy))

    def curve(a, b, c, d, depth=0):
        error = max(distance(b, a, d), distance(c, a, d))
        if error <= tolerance:
            output.append(d)
            return
        if depth >= 18:
            raise ValueError("Curve exceeds topology subdivision limit")
        ab, bc, cd = mid(a, b), mid(b, c), mid(c, d)
        abc, bcd = mid(ab, bc), mid(bc, cd)
        center = mid(abc, bcd)
        curve(a, ab, abc, center, depth + 1)
        curve(center, bcd, cd, d, depth + 1)
        if len(output) > 100000:
            raise ValueError("Topology contour exceeds 100000 segments")

    pairs = list(zip(contour.points, contour.points[1:]))
    if contour.closed:
        pairs.append((contour.points[-1], contour.points[0]))
    for p, q in pairs:
        curve(p.anchor, p.right or p.anchor, q.left or q.anchor, q.anchor)
    return output


def inspect(scene):
    findings = []
    contours = []
    for obj in scene.objects:
        if len(obj.shapes) > 80:
            findings.append(
                dict(
                    code="many_shape_fragments",
                    object_id=obj.id,
                    observation="Inspect semantic shape fragmentation; automatic merging is not inferred",
                )
            )
        for shape in obj.shapes:
            polygons = []
            for i, path in enumerate(shape.paths):
                coordinates = flatten(path)
                line = LineString(coordinates)
                polygon = Polygon(coordinates) if path.closed else None
                entry = dict(
                    object_id=obj.id,
                    shape_id=shape.id,
                    contour=i,
                    segments=len(coordinates) - 1,
                    simple=line.is_simple,
                )
                if not line.is_simple:
                    findings.append(
                        dict(
                            code="self_intersection",
                            **entry,
                            location=explain_validity(polygon)
                            if polygon
                            else "open contour intersects itself",
                        )
                    )
                if polygon is not None:
                    entry.update(valid=polygon.is_valid, area=polygon.area)
                    if polygon.is_valid:
                        polygons.append((i, polygon))
                contours.append(entry)
            for i, a in polygons:
                parents = [j for j, b in polygons if j != i and b.contains(a)]
                for record in contours:
                    if (
                        record["object_id"] == obj.id
                        and record["shape_id"] == shape.id
                        and record["contour"] == i
                    ):
                        record["nesting_depth"] = len(parents)
                for j, b in polygons:
                    if i < j and a.boundary.intersects(b.boundary):
                        findings.append(
                            dict(
                                code="compound_boundaries_intersect",
                                object_id=obj.id,
                                shape_id=shape.id,
                                contours=[i, j],
                                location=list(
                                    a.boundary.intersection(b.boundary).bounds
                                ),
                            )
                        )
    return dict(
        tolerance_points=0.05,
        contours=contours,
        findings=findings,
        scope="Cubic curves flattened within 0.05 pt control-hull error. Planar topology is numerical at this tolerance, not symbolic exactness. Nested contours use even-odd filling; intentional crossings require explicit visual resolution.",
    )
