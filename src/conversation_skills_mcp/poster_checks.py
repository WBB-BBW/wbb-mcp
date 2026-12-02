"""Artifact-bound pixel checks for ordinary poster assets and live text."""

import json
from PIL import Image, ImageChops, ImageStat
from .runtime import sha, write_json


def expected_effect(asset):
    return bool(
        asset
        and (
            asset.get("color_overlay")
            or any(
                (asset.get(k) or {}).get("size", 0) > 0
                and (asset.get(k) or {}).get("opacity", 0) > 0
                for k in ("inner_glow", "outer_glow")
            )
            or (
                (asset.get("grain") or {}).get("amount", 0) > 0
                and (asset.get("grain") or {}).get("opacity", 0) > 0
            )
        )
    )


def verify(output, spec, write=False):
    config = spec.get("checks")
    if not config:
        return {"status": "not_requested"}
    folder = output / "poster-checks"
    size = (spec["width"], spec["height"])
    sources = {}

    def load(name):
        p = folder / name
        if p.is_symlink() or folder.is_symlink():
            raise ValueError("Invalid poster check path")
        with Image.open(p) as im:
            if im.size != size:
                raise ValueError("Poster check dimensions differ")
            image = im.convert("RGBA")
        sources[name] = sha(p)
        return image

    full = load("full.png").convert("RGB")
    bg = load("background-before.png")
    after = load("background-after.png")
    if (
        bg.getchannel("A").getextrema() != (255, 255)
        or after.getchannel("A").getextrema() != (255, 255)
        or ImageChops.difference(bg.convert("RGB"), after.convert("RGB")).getbbox()
    ):
        raise ValueError("Background incomplete or changed during object checks")
    objects = {a["id"]: a for a in spec["assets"]}
    texts = {t["id"]: t for t in spec["texts"]}
    results = []
    for key in config["object_ids"]:
        changed = {}
        for mode in ("hidden", "moved", "move-restored", "restored", "no-effects"):
            im = load(key + "-" + mode + ".png").convert("RGB")
            diff = ImageChops.difference(full, im)
            changed[mode] = dict(
                bounds=diff.getbbox(), mean_channel_delta=ImageStat.Stat(diff).mean
            )
        if (
            changed["move-restored"]["bounds"]
            or changed["restored"]["bounds"]
            or not changed["hidden"]["bounds"]
            or not changed["moved"]["bounds"]
        ):
            raise ValueError("Object hidden/movement/restoration check failed: " + key)
        need = config["effects"] and expected_effect(objects.get(key))
        if need and not changed["no-effects"]["bounds"]:
            raise ValueError("Configured effect has no visible pixel change: " + key)
        results.append(
            dict(
                object_id=key,
                kind="asset" if key in objects else "live_text",
                effect_check="passed" if need else "not_applicable_or_disabled",
                changes=changed,
            )
        )
    if set(config["object_ids"]) - set(objects) - set(texts):
        raise ValueError("Unknown object check")
    result = dict(
        status="passed",
        objects=results,
        background_opaque=True,
        background_unchanged=True,
        sources_sha256=sources,
        scope="Pixel/structure evidence, not semantic segmentation or reference-style approval. Hidden PNGs still need client inspection.",
    )
    if write:
        write_json(folder / "verification.json", result)
    return result


def read(store, job_id):
    job = store.job(job_id)
    data = json.loads((job / "job.json").read_text())
    if data.get("kind", "poster") not in ("poster", "styled-lettering"):
        raise ValueError("Not a Photoshop job")
    store.verify(job_id, include_review=False)
    if data["status"] != "completed":
        raise ValueError("Poster checks require a completed verified job")
    result = verify(job / "output", data["spec"])
    from .recomposition import check_bound

    result["recomposition"] = check_bound(job / "output", data)
    return result
