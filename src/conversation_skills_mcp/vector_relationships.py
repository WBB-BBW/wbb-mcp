"""Explicit numeric fill-boundary relationships; not native stroke/occlusion rendering."""

from typing import Literal
from pydantic import Field, model_validator
from shapely.geometry import Polygon
from .models import Model
from .topology import flatten


class ShapeRef(Model):
    object_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    shape_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")


class Relationship(Model):
    a: ShapeRef
    b: ShapeRef
    kind: Literal["contains", "border", "occludes"]
    minimum_gap_pt: float = Field(default=0, ge=0, le=200)
    maximum_sample_gap_pt: float | None = Field(default=None, gt=0, le=8192)

    @model_validator(mode="after")
    def different(self):
        if self.a == self.b:
            raise ValueError("Relationships require two different shapes")
        if self.kind != "border" and (
            self.minimum_gap_pt or self.maximum_sample_gap_pt is not None
        ):
            raise ValueError("Gap limits apply only to border checks")
        if (
            self.maximum_sample_gap_pt is not None
            and self.maximum_sample_gap_pt < self.minimum_gap_pt
        ):
            raise ValueError("Maximum gap must not be below minimum gap")
        return self


def filled(shape):
    if shape.radial_repeat or not (shape.fill or shape.gradient):
        raise ValueError("Relations require filled, explicitly expanded shapes")
    result = None
    for contour in shape.paths:
        if not contour.closed:
            raise ValueError("Relations require closed contours")
        p = Polygon(flatten(contour, 0.01))
        if not p.is_valid or p.area <= 0:
            raise ValueError("Invalid relationship contour")
        result = p if result is None else result.symmetric_difference(p)
    if result.is_empty or not result.is_valid or result.area <= 0:
        raise ValueError("Invalid even-odd filled relationship shape")
    return result


def inspect(scene, checks):
    index = {
        (o.id, s.id): (order, s)
        for order, (o, s) in enumerate((o, s) for o in scene.objects for s in o.shapes)
    }
    cache = {}
    results = []
    for check in checks:
        keys = [(ref.object_id, ref.shape_id) for ref in (check.a, check.b)]
        if any(key not in index for key in keys):
            raise ValueError("Unknown relationship object/shape ID")
        for key in keys:
            if key not in cache:
                cache[key] = filled(index[key][1])
        a, b = (cache[key] for key in keys)
        shapes = [index[key][1] for key in keys]
        gap = a.boundary.distance(b.boundary)
        coincident = a.boundary.hausdorff_distance(b.boundary) <= 0.02
        samples = [
            b.boundary.interpolate(i / 255, normalized=True).distance(a.boundary)
            for i in range(256)
        ]
        overlap = a.intersection(b).area
        front = index[keys[0]][0] > index[keys[1]][0]
        contains = a.covers(b)
        notes = []
        if any(s.stroke for s in shapes):
            notes.append("stroke_not_measured")
        if any(s.opacity != 100 for s in shapes):
            notes.append("transparency_not_composited")
        if coincident:
            notes.append("coincident_fill_boundaries_check_stroke_stack")
        if check.kind == "border":
            passed = contains and max(0, gap - 0.02) >= check.minimum_gap_pt
            if check.maximum_sample_gap_pt is not None:
                passed = passed and max(samples) + 0.02 <= check.maximum_sample_gap_pt
        elif check.kind == "contains":
            passed = contains
        else:
            passed = front and overlap > 0
        results.append(
            dict(
                kind=check.kind,
                a=check.a.model_dump(),
                b=check.b.model_dump(),
                passed_numeric=passed,
                fill_contains=contains,
                a_later_in_draw_order=front,
                fill_intersection_area_pt2=overlap,
                intersection_fraction_of_b=overlap / b.area,
                minimum_boundary_gap_estimate_pt=gap,
                minimum_boundary_gap_lower_estimate_pt=max(0, gap - 0.02),
                sampled_gap_min_pt=min(samples),
                sampled_gap_max_pt=max(samples),
                boundary_samples=256,
                notes=notes,
            )
        )
    return dict(
        checks=results,
        tolerance_pt=0.01,
        scope="Explicit numeric even-odd fill checks in serialized draw order. Stroke joins/caps, actual visible coverage, intervening layers and transparency are not rendered. Sampled maximum gap does not certify uniform width. Not a reference or artistic judgment.",
    )
