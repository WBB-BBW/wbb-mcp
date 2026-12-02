"""Conservative semantic edits: exact redundant straight anchors and explicit palettes."""

import json
from pydantic import Field
from .models import Model
from .vector_models import VectorScene, Shape, VectorObject
from .runtime import write_json, sha
from .vector_runtime import VectorStore
from .curve_revision import CurveChange, apply_to_object
from .curve_union import CurveUnion, merge as merge_curves


class ObjectEdit(Model):
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    shape_ids: list[str] | None = Field(default=None, min_length=1, max_length=100)
    simplify_straight: bool = False
    merge_adjacent: bool = False
    mirror_x: float | None = Field(default=None, ge=-32768, le=32768)
    colors: dict[str, str] = Field(default_factory=dict, max_length=20)
    curve_changes: list[CurveChange] = Field(default_factory=list, max_length=100)
    curve_unions: list[CurveUnion] = Field(default_factory=list, max_length=20)
    replacement_shapes: list[Shape] | None = Field(
        default=None, min_length=1, max_length=200
    )


class VectorRevision(Model):
    objects: list[ObjectEdit] = Field(min_length=1, max_length=120)


def revise(store: VectorStore, job_id, revision, expected_plan_token=None):
    parent = store.job(job_id)
    data = json.loads((parent / "job.json").read_text())
    if store.verify_vector(job_id)["status"] != "completed":
        raise ValueError("Only completed vector jobs can be revised")
    for aid, digest in data["input_hashes"].items():
        if sha(store.asset(aid)) != digest:
            raise ValueError("Parent reference changed")
    from .vector_plan import plan

    proposal = plan(store, job_id, revision)
    if (
        expected_plan_token is not None
        and expected_plan_token != proposal["plan_token"]
    ):
        raise ValueError("Revision plan changed; inspect a fresh preview")
    value = proposal["candidate_spec"]
    result = store.prepare_vector(VectorScene.model_validate(value))
    p = store.job(result["job_id"])
    record = json.loads((p / "job.json").read_text())
    if sha(parent / "job.json") != proposal["parent_job_sha256"]:
        record.update(
            status="failed", error="Parent changed during revision preparation"
        )
        write_json(p / "job.json", record)
        raise ValueError("Parent changed during revision preparation")
    record.update(
        parent_job_id=job_id,
        revision=revision.model_dump(mode="json"),
        revision_plan={
            k: proposal[k]
            for k in ("plan_token", "parent_job_sha256", "candidate_sha256")
        },
    )
    write_json(p / "job.json", record)
    return result


def propose(scene: VectorScene, revision: VectorRevision):
    value = scene.model_dump(mode="json")
    objects = {o["id"]: o for o in value["objects"]}
    if len({e.id for e in revision.objects}) != len(revision.objects):
        raise ValueError("Duplicate object edit")
    import re

    for edit in revision.objects:
        if edit.id not in objects:
            raise ValueError("Unknown semantic object")
        if any(
            not re.fullmatch(r"#[0-9a-fA-F]{6}", c)
            for pair in edit.colors.items()
            for c in pair
        ):
            raise ValueError("Palette edits need explicit hexadecimal colors")
        obj = objects[edit.id]
        if edit.replacement_shapes is not None:
            if (
                edit.shape_ids
                or edit.curve_unions
                or edit.curve_changes
                or edit.simplify_straight
                or edit.merge_adjacent
                or edit.mirror_x is not None
                or edit.colors
            ):
                raise ValueError(
                    "Object shape replacement requires a separate explicit edit"
                )
            checked = VectorObject(
                id=obj["id"], name=obj["name"], shapes=edit.replacement_shapes
            )
            obj["shapes"] = checked.model_dump(mode="json")["shapes"]
            continue
        if edit.curve_unions and (
            edit.curve_changes
            or edit.simplify_straight
            or edit.merge_adjacent
            or edit.mirror_x is not None
            or edit.colors
        ):
            raise ValueError(
                "Curve unions require a separate edit without other operations"
            )
        selected = (
            set(edit.shape_ids) if edit.shape_ids else {s["id"] for s in obj["shapes"]}
        )
        if edit.shape_ids and len(selected) != len(edit.shape_ids):
            raise ValueError("Duplicate shape ID")
        if selected - {s["id"] for s in obj["shapes"]}:
            raise ValueError("Unknown shape ID")
        if edit.curve_changes:
            if (
                edit.simplify_straight
                or edit.merge_adjacent
                or edit.mirror_x is not None
            ):
                raise ValueError(
                    "Curve changes cannot combine with simplify, merge or mirror"
                )
            apply_to_object(obj, edit.curve_changes, selected)
        if edit.curve_unions:
            used = set()
            for recipe in edit.curve_unions:
                if used.intersection(recipe.shape_ids):
                    raise ValueError("Overlapping curve union recipes")
                merge_curves(obj, recipe, selected)
                used.update(recipe.shape_ids)
        for shape in obj["shapes"]:
            if shape["id"] not in selected:
                continue
            if shape.get("fill") in edit.colors:
                shape["fill"] = edit.colors[shape["fill"]]
            for path in shape["paths"]:
                pts = path["points"]
                if edit.simplify_straight:
                    # Only remove redundant anchors on completely straight, handle-free contours.
                    if all(
                        p.get(k) is None or p[k] == p["anchor"]
                        for p in pts
                        for k in ("left", "right")
                    ):
                        changed = True
                        while changed and len(pts) > 3:
                            changed = False
                            for i in range(len(pts)):
                                if not path["closed"] and i in (0, len(pts) - 1):
                                    continue
                                a, b, c = [
                                    pts[j % len(pts)]["anchor"]
                                    for j in (i - 1, i, i + 1)
                                ]
                                cross = (b[0] - a[0]) * (c[1] - a[1]) - (
                                    b[1] - a[1]
                                ) * (c[0] - a[0])
                                dot = (b[0] - a[0]) * (b[0] - c[0]) + (b[1] - a[1]) * (
                                    b[1] - c[1]
                                )
                                if abs(cross) < 1e-10 and dot <= 0:
                                    pts.pop(i)
                                    changed = True
                                    break
                if edit.mirror_x is not None:
                    for p in pts:
                        for key in ("anchor", "left", "right"):
                            if p.get(key):
                                p[key][0] = 2 * edit.mirror_x - p[key][0]
            if edit.mirror_x is not None:
                if shape.get("radial_repeat"):
                    raise ValueError(
                        "Mirror a repeated master through its repeat recipe; expand/mirror composition explicitly"
                    )
                if shape.get("gradient"):
                    g = shape["gradient"]
                    g["origin"][0] = 2 * edit.mirror_x - g["origin"][0]
                    g["angle"] = (180 - g["angle"] + 180) % 360 - 180
    for edit in revision.objects:
        if edit.merge_adjacent:
            shapes = objects[edit.id]["shapes"]
            selected = (
                set(edit.shape_ids) if edit.shape_ids else {s["id"] for s in shapes}
            )
            merged = []
            run = []
            for shape in shapes:
                if shape["id"] in selected:
                    run.append(shape)
                else:
                    merged.extend(merge_adjacent(run))
                    run = []
                    merged.append(shape)
            merged.extend(merge_adjacent(run))
            objects[edit.id]["shapes"] = merged
    if value == scene.model_dump(mode="json"):
        raise ValueError("Revision has no changes")
    return VectorScene.model_validate(value)


def merge_adjacent(shapes):
    from shapely.geometry import Polygon

    result = []

    def polygon(shape):
        if (
            not shape.get("fill")
            or shape.get("gradient")
            or shape.get("stroke")
            or shape.get("radial_repeat")
        ):
            return None
        poly = None
        for path in shape["paths"]:
            if not path["closed"]:
                return None
            if any(
                p.get(k) is not None and p[k] != p["anchor"]
                for p in path["points"]
                for k in ("left", "right")
            ):
                return None
            item = Polygon([p["anchor"] for p in path["points"]])
            if not item.is_valid:
                return None
            poly = item if poly is None else poly.symmetric_difference(item)
        return poly

    for shape in shapes:
        current = polygon(shape)
        previous = polygon(result[-1]) if result else None
        compatible = result and all(
            shape.get(k) == result[-1].get(k) for k in ("fill", "opacity", "role")
        )
        if (
            compatible
            and previous is not None
            and current is not None
            and previous.intersects(current)
        ):
            union = previous.union(current)
            if union.geom_type == "Polygon":
                rings = [union.exterior, *union.interiors]
                result[-1]["paths"] = [
                    dict(
                        closed=True,
                        points=[
                            dict(anchor=list(xy), left=None, right=None)
                            for xy in list(ring.coords)[:-1]
                        ],
                    )
                    for ring in rings
                ]
                continue
        result.append(shape)
    return result
