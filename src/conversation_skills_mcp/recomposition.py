"""Recompose native group/object PNGs, including foreground alpha, without Adobe."""

import json

from PIL import Image, ImageChops, ImageStat

from .runtime import sha, write_json

STACK = ("background", "subjects", "title", "typography")
LIMITS = dict(mean_channel_delta=0.5, max_channel_delta=8, fraction_above_2=0.01)
PATHS = [
    "recomposition/verification.json",
    "recomposition/groups.png",
    "recomposition/objects.png",
    "recomposition/foreground.png",
]


def verify(output, spec, write=False):
    size = (spec["width"], spec["height"])
    sources, comparisons = {}, {}

    def regular(relative):
        path = output / relative
        if any(
            p.is_symlink()
            for p in [output, path, *path.parents]
            if p == output or output in p.parents
        ):
            raise ValueError("Invalid recomposition path")
        return path

    def load(relative):
        path = regular(relative)
        if not path.is_file():
            raise ValueError("Missing recomposition source: " + relative)
        with Image.open(path) as im:
            if im.format != "PNG" or im.size != size:
                raise ValueError(
                    "Recomposition source format/dimensions differ: " + relative
                )
            result = im.convert("RGBA")
        sources[relative] = sha(path)
        return result

    def compare(name, left, right):
        diff = ImageChops.difference(left, right)
        stats = ImageStat.Stat(diff)
        histogram = diff.histogram()
        channels = len(diff.getbands())
        metrics = dict(
            mean_channel_delta=sum(stats.mean) / channels,
            max_channel_delta=max(high for low, high in diff.getextrema()),
            fraction_above_2=sum(
                sum(histogram[c * 256 + 3 : (c + 1) * 256]) for c in range(channels)
            )
            / (size[0] * size[1] * channels),
        )
        comparisons[name] = metrics
        if any(metrics[key] > limit for key, limit in LIMITS.items()):
            raise ValueError("Recomposition differs: " + name + " " + str(metrics))

    def visible_compare(name, left, right):
        # RGB under zero alpha is irrelevant; two opaque mattes also expose alpha loss.
        for color in ("black", "white"):
            a = Image.new("RGBA", size, color)
            b = a.copy()
            a.alpha_composite(left)
            b.alpha_composite(right)
            compare(name + ":" + color, a.convert("RGB"), b.convert("RGB"))

    poster = load("poster.png")
    background = load("layers/background.png")
    if any(
        im.getchannel("A").getextrema() != (255, 255) for im in (poster, background)
    ):
        raise ValueError("Recomposition requires opaque complete preview/background")
    groups, objects = background.copy(), background.copy()
    group_foreground, object_foreground = (
        Image.new("RGBA", size),
        Image.new("RGBA", size),
    )
    order = []
    for group in STACK[1:]:
        exported_group = load("layers/" + group + ".png")
        assembled = Image.new("RGBA", size)
        items = (
            spec["texts"]
            if group == "typography"
            else [a for a in spec["assets"] if a["group"] == group]
        )
        for item in items:
            relative = "objects/" + item["id"] + ".png"
            assembled.alpha_composite(load(relative))
            order.append(relative)
        visible_compare(group, assembled, exported_group)
        groups.alpha_composite(exported_group)
        objects.alpha_composite(assembled)
        group_foreground.alpha_composite(exported_group)
        object_foreground.alpha_composite(assembled)
    visible_compare("foreground", object_foreground, group_foreground)
    compare("groups_to_preview", groups.convert("RGB"), poster.convert("RGB"))
    compare("objects_to_preview", objects.convert("RGB"), poster.convert("RGB"))
    result = dict(
        status="passed",
        canvas=list(size),
        object_order=order,
        group_order=list(STACK),
        limits=LIMITS.copy(),
        comparisons=comparisons,
        background_opaque=True,
        sources_sha256=sources,
        scope="PNG compositing and alpha consistency in fixed native order; not reference appearance, arbitrary PSD dependency validation or per-texture exports. Foreground is recomposed from exported objects.",
    )
    if write:
        folder = regular("recomposition")
        folder.mkdir(exist_ok=True)
        for name, im in [
            ("groups", groups),
            ("objects", objects),
            ("foreground", object_foreground),
        ]:
            im.save(regular("recomposition/" + name + ".png"))
        write_json(regular(PATHS[0]), result)
    return result


def check_bound(output, data):
    """Do not accept a new export contract with omitted or stale recomposition evidence."""
    if data.get("export_contract_version", 1) < 3:
        return {"status": "legacy_not_required"}
    if set(PATHS) - set(data.get("outputs", {})):
        raise ValueError("Recomposition evidence is not bound to output manifest")
    result = verify(output, data["spec"])
    if set(result["sources_sha256"]) - set(data["outputs"]):
        raise ValueError("Recomposition sources are not bound to output manifest")
    if json.loads((output / PATHS[0]).read_text()) != result:
        raise ValueError("Recomposition report is stale")
    return result
