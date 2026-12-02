"""Exact cubic signed areas and bounded diagnostics, not a general topology solver."""


def signed_area(points):
    origin = points[0].anchor

    def coefficients(values):
        p, a, b, q = values
        return [p, 3 * (a - p), 3 * (p - 2 * a + b), q - p + 3 * (a - b)]

    total = 0.0
    for i, p in enumerate(points):
        q = points[(i + 1) % len(points)]
        controls = [p.anchor, p.right or p.anchor, q.left or q.anchor, q.anchor]
        x, y = [
            coefficients([v[axis] - origin[axis] for v in controls]) for axis in (0, 1)
        ]
        total += sum(
            (x[a] * b * y[b] - y[a] * b * x[b]) / (a + b)
            for a in range(4)
            for b in range(1, 4)
        )
    return total / 2


def inspect(scene):
    objects, warnings = [], []
    for obj in scene.objects:
        contours = []
        for shape in obj.shapes:
            for index, path in enumerate(shape.paths):
                anchors = [p.anchor for p in path.points]
                item = dict(
                    shape_id=shape.id,
                    contour=index,
                    anchors=len(anchors),
                    closed=path.closed,
                )
                if path.closed:
                    item["signed_area"] = signed_area(path.points)
                contours.append(item)
                if len(set(anchors)) < len(anchors):
                    warnings.append(
                        dict(
                            object_id=obj.id,
                            shape_id=shape.id,
                            contour=index,
                            code="repeated_anchor",
                            observation="Repeated anchors may be intentional; inspect handles and joins",
                        )
                    )
                if len(anchors) > 200:
                    warnings.append(
                        dict(
                            object_id=obj.id,
                            shape_id=shape.id,
                            contour=index,
                            code="dense_contour",
                            observation="More than 200 anchors; inspect semantic simplification",
                        )
                    )
        objects.append(
            dict(
                id=obj.id,
                anchors=sum(c["anchors"] for c in contours),
                contours=contours,
            )
        )
    from .topology import inspect as inspect_topology
    from .curve_quality import inspect as inspect_quality

    return dict(
        topology=inspect_topology(scene),
        curve_quality=inspect_quality(scene),
        objects=objects,
        warnings=warnings,
        scope="Exact cubic signed area and repeated/dense anchor diagnostics. Topology diagnostics use bounded numeric flattening; no general curve or semantic-fragmentation repair.",
    )
