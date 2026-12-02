"""Bind native mask toggle evidence; restoration remains an exact pixel check."""

from PIL import Image, ImageChops
from .runtime import sha, write_json


def verify(output, spec, write=False):
    folder = output / "mask-checks"
    results = []
    hashes = {}
    for a in spec["assets"]:
        if not a.get("mask"):
            continue
        images = []
        for mode in ("enabled", "disabled", "restored"):
            p = folder / (a["id"] + "-" + mode + ".png")
            if p.is_symlink() or folder.is_symlink():
                raise ValueError("Invalid mask evidence path")
            with Image.open(p) as im:
                if im.size != (spec["width"], spec["height"]):
                    raise ValueError("Mask evidence dimensions differ")
                images.append(im.convert("RGB"))
            hashes[p.name] = sha(p)
        enabled, disabled, restored = images
        if ImageChops.difference(enabled, restored).getbbox():
            raise ValueError("Mask restoration changed pixels")
        results.append(
            dict(
                object_id=a["id"],
                visible_impact=bool(ImageChops.difference(enabled, disabled).getbbox()),
                restoration_exact=True,
            )
        )
    value = dict(
        status="passed",
        objects=results,
        sources_sha256=hashes,
        scope="Composite toggle evidence; no visible impact may mean an occluded or redundant mask. Native report separately checks enabled group mask; not proof of arbitrary hidden source reconstruction.",
    )
    if write:
        write_json(folder / "verification.json", value)
    return value
