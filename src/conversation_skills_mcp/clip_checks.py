"""Bound native clipped-layer toggle evidence and exact restoration."""

from PIL import Image, ImageChops
from .runtime import sha, write_json


def paths(spec):
    return ["clip-checks/verification.json"] + [
        "clip-checks/" + clip["id"] + "-" + mode + ".png"
        for a in spec["assets"]
        for clip in a.get("clip_layers", [])
        for mode in ("enabled", "hidden", "restored")
    ]


def verify(output, spec, write=False):
    folder = output / "clip-checks"
    hashes = {}
    items = []
    for asset in spec["assets"]:
        for clip in asset.get("clip_layers", []):
            imgs = []
            for mode in ("enabled", "hidden", "restored"):
                p = folder / (clip["id"] + "-" + mode + ".png")
                if p.is_symlink() or folder.is_symlink():
                    raise ValueError("Invalid clip evidence path")
                with Image.open(p) as im:
                    if im.size != (spec["width"], spec["height"]):
                        raise ValueError("Clip evidence dimensions differ")
                    imgs.append(im.convert("RGB"))
                hashes[p.name] = sha(p)
            enabled, hidden, restored = imgs
            if ImageChops.difference(enabled, restored).getbbox():
                raise ValueError("Clip restoration changed pixels")
            items.append(
                dict(
                    owner_id=asset["id"],
                    clip_id=clip["id"],
                    visible_impact=bool(
                        ImageChops.difference(enabled, hidden).getbbox()
                    ),
                    restoration_exact=True,
                )
            )
    result = dict(
        status="passed",
        layers=items,
        sources_sha256=hashes,
        scope="Composite layer toggles; hidden/occluded/redundant layers can have no visible impact. Native report checks clipping and visible base; not arbitrary PSD dependency verification.",
    )
    if write:
        write_json(folder / "verification.json", result)
    return result
