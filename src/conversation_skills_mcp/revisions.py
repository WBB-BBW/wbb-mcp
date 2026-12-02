"""Stable-ID poster edits in new jobs; existing documents and parent files stay intact."""

import copy
import json

from .models import Poster, PosterRevision
from .runtime import Store, sha, write_json


def revise_poster(store: Store, job_id: str, revision: PosterRevision):
    parent = store.job(job_id)
    parent_sha = sha(parent / "job.json")
    data = json.loads((parent / "job.json").read_text())
    if data.get("kind", "poster") != "poster" or data["status"] != "completed":
        raise ValueError("Revise only completed ordinary poster jobs")
    store.verify(job_id)
    for asset, digest in data["input_hashes"].items():
        if sha(store.asset(asset)) != digest:
            raise ValueError("Parent input changed; cannot reproduce revision")
    value = copy.deepcopy(data["spec"])
    original_ids = {x["id"] for group in ("assets", "texts") for x in value[group]}
    original_ids.update(
        c["id"] for a in value["assets"] for c in a.get("clip_layers", [])
    )
    added = [a.id for a in revision.add_assets] + [t.id for t in revision.add_texts]
    added += [c.id for a in revision.add_assets for c in a.clip_layers]
    if len(set(added)) != len(added) or set(added) & original_ids:
        raise ValueError("Added IDs must be new across all parent objects")
    for key, removed, additions, order in (
        (
            "assets",
            revision.remove_asset_ids,
            revision.add_assets,
            revision.asset_order,
        ),
        ("texts", revision.remove_text_ids, revision.add_texts, revision.text_order),
    ):
        existing = {x["id"] for x in value[key]}
        if set(removed) - existing:
            raise ValueError("Unknown object removal ID")
        value[key] = [x for x in value[key] if x["id"] not in removed]
        value[key].extend(x.model_dump(mode="json") for x in additions)
        if order is not None:
            mapping = {x["id"]: x for x in value[key]}
            if set(order) != set(mapping):
                raise ValueError(
                    "Order must contain every resulting object ID exactly once"
                )
            value[key] = [mapping[key] for key in order]
    if {c.id for c in revision.asset_changes} & {a.id for a in revision.add_assets} or {
        c.id for c in revision.text_changes
    } & {t.id for t in revision.add_texts}:
        raise ValueError("Provide new object properties in additions, not changes")
    assets = {a["id"]: a for a in value["assets"]}
    texts = {t["id"]: t for t in value["texts"]}
    for change in revision.asset_changes:
        if change.id not in assets:
            raise ValueError("Unknown asset ID: " + change.id)
        asset = assets[change.id]
        if "clip_layers" in change.model_fields_set:
            own_clip_ids = {c["id"] for c in asset.get("clip_layers", [])}
            for clip in change.clip_layers or []:
                if clip.id in original_ids - own_clip_ids:
                    raise ValueError("Clip IDs cannot reuse another parent object's ID")
        if asset.get("clip_layers") and "clip_layers" not in change.model_fields_set:
            if change.scale != 1 or change.rotation is not None:
                raise ValueError(
                    "Clipped scaling/rotation requires explicit replacement clip layers"
                )
            for clip in asset["clip_layers"]:
                clip["x"] += change.dx
                clip["y"] += change.dy
        if asset.get("mask") and "mask" not in change.model_fields_set:
            if change.scale != 1 or change.rotation is not None:
                raise ValueError(
                    "Masked scaling/rotation requires an explicit replacement mask"
                )
            asset["mask"]["points"] = [
                [x + change.dx, y + change.dy] for x, y in asset["mask"]["points"]
            ]
        asset["x"] += change.dx
        asset["y"] += change.dy
        asset["width"] *= change.scale
        if "native_finish" in change.model_fields_set:
            if not asset.get("material"):
                raise ValueError("Native finish needs a material stack")
            asset["material"]["native_finish"] = (
                change.native_finish.model_dump(mode="json")
                if change.native_finish
                else None
            )
        if change.rotation is not None:
            asset["rotation"] = change.rotation
        if change.asset_id is not None:
            asset["asset_id"], asset["crop"] = change.asset_id, change.crop
        elif "crop" in change.model_fields_set:
            asset["crop"] = change.crop
        for key in ("inner_glow", "outer_glow", "grain", "color_overlay", "mask"):
            if key in change.model_fields_set:
                item = getattr(change, key)
                asset[key] = (
                    item.model_dump(mode="json")
                    if hasattr(item, "model_dump")
                    else item
                )
        if "clip_layers" in change.model_fields_set:
            asset["clip_layers"] = [
                c.model_dump(mode="json") for c in (change.clip_layers or [])
            ]
        for key in ("hue", "saturation", "lightness"):
            if getattr(change, key) is not None:
                if not asset.get("material"):
                    raise ValueError(
                        "Hue/Saturation edits need a material smart object"
                    )
                asset["material"][key] = getattr(change, key)
    for change in revision.text_changes:
        if change.id not in texts:
            raise ValueError("Unknown text ID: " + change.id)
        text = texts[change.id]
        text["x"] += change.dx
        text["y"] += change.dy
        for key in ("text", "size", "color", "font", "align"):
            if getattr(change, key) is not None:
                text[key] = getattr(change, key)
    if "checks" in revision.model_fields_set:
        value["checks"] = (
            revision.checks.model_dump(mode="json") if revision.checks else None
        )
    for key in ("width", "height", "background"):
        if getattr(revision, key) is not None:
            value[key] = getattr(revision, key)
    if value == data["spec"]:
        raise ValueError("Revision has no changes")
    prepared = store.prepare(Poster.model_validate(value))
    child = store.job(prepared["job_id"])
    record = json.loads((child / "job.json").read_text())
    if sha(parent / "job.json") != parent_sha:
        record.update(
            status="failed", error="Parent changed during poster revision preparation"
        )
        write_json(child / "job.json", record)
        raise ValueError("Parent changed during poster revision preparation")
    record.update(parent_job_id=job_id, revision=revision.model_dump(mode="json"))
    record["requested_revision"] = revision.model_dump(mode="json", exclude_unset=True)
    record["object_delta"] = dict(
        parent_job_sha256=parent_sha,
        added_assets=[a.id for a in revision.add_assets],
        removed_assets=revision.remove_asset_ids,
        added_texts=[t.id for t in revision.add_texts],
        removed_texts=revision.remove_text_ids,
        asset_order=[a["id"] for a in value["assets"]],
        text_order=[t["id"] for t in value["texts"]],
    )
    write_json(child / "job.json", record)
    return {**prepared, "parent_job_id": job_id, "visual_review": "new review required"}
