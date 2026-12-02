"""Explicit same-object cubic fill union; no polygonization of delivered geometry."""

import copy
from pydantic import Field
from .models import Model
from .vector_models import Shape, Contour


class CurveUnion(Model):
    shape_ids: list[str] = Field(min_length=2, max_length=40)
    result_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    stroke: str | None = Field(pattern=r"^#[0-9a-fA-F]{6}$")
    stroke_width: float = Field(default=1.4, gt=0, le=20)


def polygon(shape):
    """Independent tolerance-qualified numeric check, never delivery geometry."""
    from shapely.geometry import Polygon
    from .topology import flatten

    result = None
    for contour in shape["paths"]:
        ring = Polygon(flatten(Contour.model_validate(contour), tolerance=0.0025))
        if not ring.is_valid or ring.area <= 1e-8:
            raise ValueError("Curve union requires simple nondegenerate contours")
        result = ring if result is None else result.symmetric_difference(ring)
    if not result.is_valid:
        raise ValueError("Invalid compound union source")
    return result


def _path(shape):
    import pathops

    path = pathops.Path()
    path.fillType = pathops.FillType.EVEN_ODD
    for contour in shape["paths"]:
        points = contour["points"]
        path.moveTo(*points[0]["anchor"])
        for a, b in zip(points, points[1:] + points[:1]):
            path.cubicTo(
                *(a.get("right") or a["anchor"]),
                *(b.get("left") or b["anchor"]),
                *b["anchor"],
            )
        path.close()
    return path


def _contours(path):
    import pathops

    contours, points = [], []
    for verb, coords in path:
        if verb == pathops.PathVerb.MOVE:
            if points:
                raise ValueError("Unclosed union output")
            points = [dict(anchor=list(coords[0]))]
        elif verb in (
            pathops.PathVerb.LINE,
            pathops.PathVerb.CUBIC,
            pathops.PathVerb.QUAD,
        ):
            target = dict(anchor=list(coords[-1]))
            if verb == pathops.PathVerb.CUBIC:
                points[-1]["right"] = list(coords[0])
                target["left"] = list(coords[1])
            elif verb == pathops.PathVerb.QUAD:
                a, q, b = points[-1]["anchor"], coords[0], coords[-1]
                points[-1]["right"] = [a[i] + 2 * (q[i] - a[i]) / 3 for i in range(2)]
                target["left"] = [b[i] + 2 * (q[i] - b[i]) / 3 for i in range(2)]
            points.append(target)
        elif verb == pathops.PathVerb.CLOSE:
            if points[-1]["anchor"] == points[0]["anchor"]:
                last = points.pop()
                if last.get("left"):
                    points[0]["left"] = last["left"]
            contours.append(dict(closed=True, points=points))
            points = []
        else:
            raise ValueError("Unsupported curve union verb; no flattened fallback")
    if points or not contours:
        raise ValueError("Empty or unclosed union output")
    if len(contours) > 100 or sum(len(c["points"]) for c in contours) > 4000:
        raise ValueError("Curve union output exceeds complexity limit")
    return contours


def merge(obj, recipe, selected=None):
    """Replace one contiguous opaque fill run; return numeric evidence for previews."""
    import pathops
    from shapely.ops import unary_union

    ids = recipe.shape_ids
    shapes = obj["shapes"]
    indexed = {s["id"]: i for i, s in enumerate(shapes)}
    if len(set(ids)) != len(ids) or set(ids) - set(indexed):
        raise ValueError("Duplicate or unknown curve union shape ID")
    if selected is not None and set(ids) - selected:
        raise ValueError("Curve union targets unselected shapes")
    if recipe.result_id in indexed and recipe.result_id not in ids:
        raise ValueError("Curve union result ID collides with an unrelated shape")
    indices = sorted(indexed[key] for key in ids)
    if indices != list(range(indices[0], indices[-1] + 1)):
        raise ValueError("Curve union inputs must be contiguous in stacking order")
    inputs = [shapes[i] for i in indices]
    first = inputs[0]
    if any(
        not s.get("fill")
        or s.get("gradient")
        or s.get("radial_repeat")
        or s.get("opacity", 100) != 100
        or s["fill"] != first["fill"]
        or s.get("role", "base") != first.get("role", "base")
        or any(not c["closed"] for c in s["paths"])
        for s in inputs
    ):
        raise ValueError(
            "Curve union requires same-fill opaque closed shapes with the same role; no gradients/repeats"
        )
    if sum(len(c["points"]) for s in inputs for c in s["paths"]) > 2000:
        raise ValueError("Curve union input exceeds 2000 anchors")
    for s in inputs:
        if s.get("stroke") and (
            s["stroke"] != recipe.stroke
            or abs(s.get("stroke_width", 1) - recipe.stroke_width) > 1e-8
        ):
            raise ValueError("Curve union stroke must match existing stroked inputs")
    expected = unary_union([polygon(s) for s in inputs])
    if expected.geom_type != "Polygon" or not expected.is_valid:
        raise ValueError(
            "Curve union must form one connected region; preserve separate objects"
        )
    combined = _path(first)
    for shape in inputs[1:]:
        combined = pathops.op(combined, _path(shape), pathops.PathOp.UNION)
    result = copy.deepcopy(first)
    result.update(
        id=recipe.result_id,
        paths=_contours(combined),
        stroke=recipe.stroke,
        stroke_width=recipe.stroke_width,
    )
    result = Shape.model_validate(result).model_dump(mode="json")
    actual = polygon(result)
    if actual.geom_type != "Polygon" or len(actual.interiors) != len(
        expected.interiors
    ):
        raise ValueError("Curve union component/hole topology changed")
    gap = expected.boundary.hausdorff_distance(actual.boundary)
    area_delta = expected.symmetric_difference(actual).area / expected.area
    if gap > 0.02 or area_delta > 0.001:
        raise ValueError("Curve union numeric validation exceeded tolerance")
    obj["shapes"] = shapes[: indices[0]] + [result] + shapes[indices[-1] + 1 :]
    return dict(
        input_shape_ids=ids,
        result_id=recipe.result_id,
        holes=len(actual.interiors),
        input_anchors=sum(len(c["points"]) for s in inputs for c in s["paths"]),
        output_anchors=sum(len(c["points"]) for c in result["paths"]),
        numeric_boundary_delta_pt=gap,
        numeric_relative_area_delta=area_delta,
        check_flatten_tolerance_pt=0.0025,
        boundary_limit_pt=0.02,
        scope="Skia curve boolean result with numeric topology/area checks; not exact arithmetic, reference approval or automatic semantic selection. Output retains lines/cubics, including exact quadratic-to-cubic conversion. Interior strokes are intentionally removed; one outer stroke applied.",
    )
