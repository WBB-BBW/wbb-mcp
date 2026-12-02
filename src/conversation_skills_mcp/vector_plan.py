"""Pure revision previews, bound to parent content; no native calls or job writes."""

import json
from html import escape
from .identity import digest
from .runtime import sha
from .vector_models import VectorScene
from .vector_edit import propose
from .patterns import expand_repeats
from .geometry import inspect
from .curve_revision import apply_changes


def path_data(contour):
    points = contour.points
    p = points[0]
    out = [f"M {p.anchor[0]} {p.anchor[1]}"]
    pairs = list(zip(points, points[1:]))
    if contour.closed:
        pairs.append((points[-1], points[0]))
    for a, b in pairs:
        r = a.right or a.anchor
        l = b.left or b.anchor
        out.append(f"C {r[0]} {r[1]} {l[0]} {l[1]} {b.anchor[0]} {b.anchor[1]}")
    if contour.closed:
        out.append("Z")
    return " ".join(out)


def svg(scene, outline=None, ids=None):
    scene, _ = expand_repeats(scene)
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{scene.width}" height="{scene.height}" viewBox="0 0 {scene.width} {scene.height}">'
    ]
    if scene.background and not outline:
        parts.append(f'<rect width="100%" height="100%" fill="{scene.background}"/>')
    for oi, obj in enumerate(scene.objects):
        if ids and obj.id not in ids:
            continue
        for si, shape in enumerate(obj.shapes):
            fill = shape.fill or "none"
            if shape.gradient and not outline:
                import math

                g = shape.gradient
                gid = f"g{oi}_{si}"
                x, y = g.origin
                if g.kind == "linear":
                    angle = math.radians(g.angle)
                    tag = f'linearGradient id="{gid}" gradientUnits="userSpaceOnUse" x1="{x}" y1="{y}" x2="{x + g.length * math.cos(angle)}" y2="{y + g.length * math.sin(angle)}"'
                else:
                    tag = f'radialGradient id="{gid}" gradientUnits="userSpaceOnUse" cx="{x}" cy="{y}" r="{g.length}"'
                name = "linearGradient" if g.kind == "linear" else "radialGradient"
                stops = "".join(
                    f'<stop offset="{stop.offset}%" stop-color="{stop.color}"/>'
                    for stop in g.stops
                )
                parts.append(f"<defs><{tag}>{stops}</{name}></defs>")
                fill = f"url(#{gid})"
            d = " ".join(path_data(path) for path in shape.paths)
            parts.append(
                f'<path d="{d}" fill="{"none" if outline else fill}" fill-rule="evenodd" stroke="{outline or shape.stroke or "none"}" stroke-width="{1 if outline else shape.stroke_width}" opacity="{0.75 if outline else shape.opacity / 100}"/>'
            )
    if not outline:
        for text in scene.texts:
            anchor = {"left": "start", "center": "middle", "right": "end"}[text.align]
            parts.append(
                f'<text x="{text.x}" y="{text.y}" font-size="{text.size}" fill="{text.color}" font-family="{escape(text.font, quote=True)}" text-anchor="{anchor}">{escape(text.text)}</text>'
            )
    return "".join(parts) + "</svg>"


def stats(obj):
    coords = [
        v
        for s in obj.shapes
        for c in s.paths
        for p in c.points
        for v in (p.anchor, p.left, p.right)
        if v
    ]
    return dict(
        shapes=len(obj.shapes),
        contours=sum(len(s.paths) for s in obj.shapes),
        anchors=sum(len(c.points) for s in obj.shapes for c in s.paths),
        shape_ids=[s.id for s in obj.shapes],
        control_hull_bounds=[
            min(v[0] for v in coords),
            min(v[1] for v in coords),
            max(v[0] for v in coords),
            max(v[1] for v in coords),
        ],
    )


def plan(store, job_id, revision):
    parent = store.job(job_id)
    before_sha = sha(parent / "job.json")
    data = json.loads((parent / "job.json").read_text())
    if data.get("kind") not in ("vector", "lettering") or data["status"] not in (
        "prepared",
        "completed",
    ):
        raise ValueError("Only prepared or completed vector jobs may be previewed")
    if data.get("job_schema_version", 1) > 2:
        raise ValueError("Unsupported future job schema")
    if data["status"] == "completed":
        store.verify_vector(job_id)
    for aid, h in data["input_hashes"].items():
        if sha(store.asset(aid)) != h:
            raise ValueError("Parent reference changed")
    scene = VectorScene.model_validate(data["spec"])
    candidate = propose(scene, revision)
    old = {o.id: o for o in scene.objects}
    new = {o.id: o for o in candidate.objects}
    selected = {e.id for e in revision.objects}
    changes = []
    curve_checks = []
    union_checks = []
    for edit in revision.objects:
        if edit.curve_unions:
            from .curve_union import merge

            working = old[edit.id].model_dump(mode="json")
            for recipe in edit.curve_unions:
                union_checks.append(dict(object_id=edit.id, **merge(working, recipe)))
        for shape in old[edit.id].shapes:
            group = [c for c in edit.curve_changes if c.shape_id == shape.id]
            if group:
                _, report = apply_changes(shape.model_dump(mode="json"), group)
                curve_checks.append(dict(object_id=edit.id, **report))
    for key in sorted(selected):
        old_shapes = {s.id: s.model_dump(mode="json") for s in old[key].shapes}
        same = [
            s.id
            for s in new[key].shapes
            if old_shapes.get(s.id) == s.model_dump(mode="json")
        ]
        changes.append(
            dict(
                object_id=key,
                before=stats(old[key]),
                after=stats(new[key]),
                unchanged_shape_ids=same,
            )
        )
    spec = candidate.model_dump(mode="json")
    candidate_hash = digest(spec)
    token = digest(
        dict(
            contract=1,
            parent_sha256=before_sha,
            candidate_sha256=candidate_hash,
            revision=revision.model_dump(mode="json"),
        )
    )
    if sha(parent / "job.json") != before_sha:
        raise ValueError("Parent changed during planning")
    overlay = (
        svg(scene, "#ed4b61", selected).removesuffix("</svg>")
        + svg(candidate, "#00a3c6", selected).split(">", 1)[1]
    )
    return dict(
        job_id=job_id,
        parent_job_sha256=before_sha,
        candidate_sha256=candidate_hash,
        plan_token=token,
        can_apply=data["status"] == "completed",
        changes=changes,
        curve_checks=curve_checks,
        union_checks=union_checks,
        unchanged_object_ids=[
            key for key in old if key not in selected and old[key] == new[key]
        ],
        texts_unchanged=scene.texts == candidate.texts,
        canvas_unchanged=(scene.width, scene.height, scene.background)
        == (candidate.width, candidate.height, candidate.background),
        candidate_spec=spec,
        geometry_before=inspect(scene),
        geometry_after=inspect(candidate),
        previews=dict(
            before_svg=svg(scene), after_svg=svg(candidate), overlay_svg=overlay
        ),
        scope="Local SVG planning approximation, not native Illustrator output or reference approval. Text/font and gradient appearance may differ. No files or jobs changed.",
    )
