"""Explicit same-segmentation cubic edits with a control-point displacement bound."""

import math
from pydantic import Field, model_validator
from shapely.geometry import Polygon
from .models import Model
from .vector_models import Contour, Shape
from .geometry import signed_area
from .topology import flatten
from .curve_refit import RefitSpan


class CurveStep(Model):
    smooth_nodes: list[int] | None = Field(default=None, min_length=1, max_length=2000)
    remove_node: int | None = Field(default=None, ge=1, le=1999)
    split_fraction: float = Field(default=0.5, ge=0.05, le=0.95)

    @model_validator(mode="after")
    def valid_step(self):
        if (self.smooth_nodes is None) == (self.remove_node is None):
            raise ValueError("Step requires exactly one of smooth_nodes or remove_node")
        if self.smooth_nodes is not None and any(
            i < 0 or i > 1999 for i in self.smooth_nodes
        ):
            raise ValueError("Invalid smooth node index")
        return self


class CurveChange(Model):
    shape_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    contour_index: int = Field(ge=0, le=99)
    contour: Contour | None = None
    smooth_nodes: list[int] | None = Field(default=None, min_length=1, max_length=2000)
    remove_node: int | None = Field(default=None, ge=1, le=1999)
    split_fraction: float = Field(default=0.5, ge=0.05, le=0.95)
    steps: list[CurveStep] | None = Field(default=None, min_length=1, max_length=20)
    refit_span: RefitSpan | None = None
    refit_spans: list[RefitSpan] | None = Field(
        default=None, min_length=1, max_length=20
    )
    max_deviation_pt: float = Field(gt=0, le=20)
    min_gap_pt: float = Field(default=0.1, ge=0.01, le=20)

    @model_validator(mode="after")
    def exact_mode(self):
        if (
            sum(
                v is not None
                for v in (
                    self.contour,
                    self.smooth_nodes,
                    self.remove_node,
                    self.steps,
                    self.refit_span,
                    self.refit_spans,
                )
            )
            != 1
        ):
            raise ValueError("Provide exactly one curve edit mode")
        if self.smooth_nodes is not None and any(
            i < 0 or i > 1999 for i in self.smooth_nodes
        ):
            raise ValueError("Smooth node indices must be between 0 and 1999")
        return self


def displacement(before, after):
    if not before.closed or not after.closed or len(before.points) != len(after.points):
        raise ValueError(
            "Curve edits require closed contours with unchanged anchor count"
        )
    # Cubic Bernstein weights are nonnegative and sum to one. This bounds every
    # corresponding curve point, not just samples or an anchor bounding box.
    return max(
        math.dist(getattr(a, k) or a.anchor, getattr(b, k) or b.anchor)
        for a, b in zip(before.points, after.points)
        for k in ("anchor", "left", "right")
    )


def structure(shape, gap, tolerance):
    polygons = []
    directions = []
    for contour in shape.paths:
        if not contour.closed:
            raise ValueError("Curve protection requires all compound contours closed")
        polygon = Polygon(flatten(contour, tolerance))
        if not polygon.is_valid or not polygon.exterior.is_simple or polygon.area <= 0:
            raise ValueError(
                "Curve candidate has invalid or self-intersecting topology"
            )
        polygons.append(polygon)
        directions.append(1 if signed_area(contour.points) > 0 else -1)
    contains = []
    measured = []
    for i, a in enumerate(polygons):
        for j, b in enumerate(polygons):
            if i == j:
                continue
            contains.append((i, j, a.contains(b)))
            if i < j:
                lower = a.boundary.distance(b.boundary) - 2 * tolerance
                if lower < gap:
                    raise ValueError(
                        "Compound boundary gap is below the required margin"
                    )
                measured.append(lower)
    return directions, contains, min(measured) if measured else None


def apply_changes(shape, changes):
    if shape.get("radial_repeat"):
        raise ValueError("Curve-edit repeated shapes only after explicit expansion")
    before = Shape.model_validate(shape)
    after = before.model_copy(deep=True)
    if len({c.contour_index for c in changes}) != len(changes):
        raise ValueError("Duplicate curve contour edit")
    bounds = []
    join_checks = []
    merge_checks = []
    sequence_checks = []
    refit_checks = []
    for change in changes:
        if change.contour_index >= len(before.paths):
            raise ValueError("Unknown curve contour index")
        original = before.paths[change.contour_index]
        replacement = change.contour
        if change.smooth_nodes is not None:
            from .curve_quality import smooth, join

            replacement = smooth(original, change.smooth_nodes)
            join_checks.extend(
                dict(
                    contour_index=change.contour_index,
                    node_index=i,
                    before=join(original, i),
                    after=join(replacement, i),
                )
                for i in change.smooth_nodes
            )
        if change.refit_spans is not None:
            from .curve_refit import refit_many

            replacement, bound, refit_report = refit_many(original, change.refit_spans)
            refit_checks.append(
                dict(contour_index=change.contour_index, **refit_report)
            )
        elif change.refit_span is not None:
            from .curve_refit import refit

            replacement, bound, refit_report = refit(original, change.refit_span)
            refit_checks.append(
                dict(contour_index=change.contour_index, **refit_report)
            )
        elif change.steps is not None:
            from .curve_quality import smooth
            from .cubic_merge import remove

            replacement = original.model_copy(deep=True)
            bound = 0.0
            step_reports = []
            gap = max(c.min_gap_pt for c in changes)
            tolerance = min(0.01, gap / 8)
            baseline = structure(before, gap, tolerance)
            for index, step in enumerate(change.steps):
                count = len(replacement.points)
                if step.remove_node is not None:
                    next_path, delta, _ = remove(
                        replacement, step.remove_node, step.split_fraction
                    )
                else:
                    next_path = smooth(replacement, step.smooth_nodes)
                    delta = displacement(replacement, next_path)
                bound += delta
                if bound > change.max_deviation_pt:
                    raise ValueError(
                        "Cumulative curve displacement exceeds the requested bound"
                    )
                intermediate = after.model_copy(deep=True)
                intermediate.paths[change.contour_index] = next_path
                intermediate = Shape.model_validate(intermediate.model_dump())
                measured = structure(intermediate, gap, tolerance)
                if baseline[:2] != measured[:2]:
                    raise ValueError("Sequence step changes winding or containment")
                step_reports.append(
                    dict(
                        step=index,
                        displacement_bound_pt=delta,
                        cumulative_bound_pt=bound,
                        anchors_before=count,
                        anchors_after=len(next_path.points),
                    )
                )
                replacement = next_path
            sequence_checks.append(
                dict(
                    contour_index=change.contour_index,
                    steps=step_reports,
                    cumulative_bound_pt=bound,
                    scope="Within this request only; node indices use each preceding result. Triangle-inequality sum of piecewise correspondence bounds, not a cross-version error ledger.",
                )
            )
        elif change.remove_node is not None:
            from .cubic_merge import remove

            replacement, bound, merge_report = remove(
                original, change.remove_node, change.split_fraction
            )
            merge_checks.append(
                dict(contour_index=change.contour_index, **merge_report)
            )
        else:
            bound = displacement(original, replacement)
        if bound > change.max_deviation_pt:
            raise ValueError(
                "Curve control-point displacement exceeds the requested bound"
            )
        after.paths[change.contour_index] = replacement.model_copy(deep=True)
        bounds.append(bound)
    after = Shape.model_validate(after.model_dump())
    gap = max(c.min_gap_pt for c in changes)
    tolerance = min(0.01, gap / 8)
    old_structure = structure(before, gap, tolerance)
    new_structure = structure(after, gap, tolerance)
    if old_structure[:2] != new_structure[:2]:
        raise ValueError("Curve edit changes contour winding or hole containment")
    return after.model_dump(mode="json"), dict(
        shape_id=shape["id"],
        contour_indices=[c.contour_index for c in changes],
        corresponding_curve_displacement_upper_bound_pt=max(bounds),
        requested_bounds_pt=[c.max_deviation_pt for c in changes],
        topology_flatten_tolerance_pt=tolerance,
        minimum_required_gap_pt=gap,
        before_boundary_gap_lower_estimate_pt=old_structure[2],
        after_boundary_gap_lower_estimate_pt=new_structure[2],
        winding_and_containment_preserved=True,
        join_checks=join_checks,
        merge_checks=merge_checks,
        sequence_checks=sequence_checks,
        refit_checks=refit_checks,
        scope="Displacement bound uses corresponding cubic parameters. Topology and gap use numeric flattening; not symbolic topology, reference fidelity or native verification.",
    )


def apply_to_object(obj, changes, selected):
    reports = []
    ids = {s["id"] for s in obj["shapes"]}
    if any(c.shape_id not in ids or c.shape_id not in selected for c in changes):
        raise ValueError("Curve change must target a known selected shape")
    for i, shape in enumerate(obj["shapes"]):
        group = [c for c in changes if c.shape_id == shape["id"]]
        if group:
            obj["shapes"][i], report = apply_changes(shape, group)
            reports.append(report)
    return reports
