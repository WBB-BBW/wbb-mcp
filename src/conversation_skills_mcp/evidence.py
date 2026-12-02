"""Comparison boards bound to a verified output, not an automatic quality score."""

import json
import uuid
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageChops

from .models import ReviewEvidence
from .runtime import Store, sha, write_json


def _font():
    for name in [
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Medium.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]:
        if Path(name).exists():
            return ImageFont.truetype(name, 22)
    return ImageFont.load_default(size=22)


def _panel(image, size=(480, 480), background="white"):
    out = Image.new("RGBA", size, background)
    fitted = ImageOps.contain(image.convert("RGBA"), size, Image.Resampling.LANCZOS)
    out.alpha_composite(
        fitted, ((size[0] - fitted.width) // 2, (size[1] - fitted.height) // 2)
    )
    return out.convert("RGB")


def _board(images, labels):
    board = Image.new("RGB", (480 * len(images), 530), "#eeeeee")
    draw = ImageDraw.Draw(board)
    for i, (image, label) in enumerate(zip(images, labels)):
        draw.text((480 * i + 12, 10), label, font=_font(), fill="#222222")
        board.paste(_panel(image), (480 * i, 50))
    return board


def build(store: Store, job_id: str, config: ReviewEvidence):
    from .vector_runtime import VectorStore

    path = store.job(job_id)
    data = json.loads((path / "job.json").read_text())
    checked = (
        VectorStore(store.root).verify_vector(job_id, include_review=False)
        if data.get("kind") in ("vector", "lettering")
        else store.verify(job_id, include_review=False)
    )
    if checked["status"] != "completed":
        raise ValueError("Render and structurally verify the job first")
    if config.reference_asset_id not in data["input_hashes"]:
        raise ValueError("Review reference must be frozen in this job")
    reference_path = store.asset(config.reference_asset_id)
    if sha(reference_path) != data["input_hashes"][config.reference_asset_id]:
        raise ValueError("Review reference changed")
    with Image.open(reference_path) as im:
        reference = im.convert("RGBA")
    with Image.open(checked["preview"]) as im:
        output = im.convert("RGBA")
    parent_source = None
    parent_image = None
    if data.get("parent_job_id"):
        parent_path = store.job(data["parent_job_id"])
        parent_data = json.loads((parent_path / "job.json").read_text())
        parent_checked = (
            VectorStore(store.root).verify_vector(
                parent_data["job_id"], include_review=False
            )
            if parent_data.get("kind") in ("vector", "lettering")
            else store.verify(parent_data["job_id"], include_review=False)
        )
        if parent_checked["status"] != "completed":
            raise ValueError("Parent must be structurally verified before comparison")
        parent_file = Path(parent_checked["preview"])
        parent_source = dict(
            job_id=parent_data["job_id"],
            output=str(parent_file.relative_to(parent_path / "output")),
            sha256=sha(parent_file),
        )
        with Image.open(parent_file) as im:
            parent_image = im.convert("RGBA")
    for region in config.regions:
        if (
            region.reference_box[2] > reference.width
            or region.reference_box[3] > reference.height
        ):
            raise ValueError("Reference crop outside image")
        if region.output_box[2] > output.width or region.output_box[3] > output.height:
            raise ValueError("Output crop outside image")
    folder = path / "evidence" / uuid.uuid4().hex
    folder.mkdir(parents=True)
    comparison = None
    if parent_image is not None:
        if parent_image.size == output.size:
            a = _opaque(parent_image)
            b = _opaque(output)
            difference = ImageChops.difference(a, b)
            changed = difference.convert("RGB").point(lambda p: 255 if p else 0)
            channels = changed.split()
            union = ImageChops.lighter(
                ImageChops.lighter(channels[0], channels[1]), channels[2]
            )
            comparison = dict(
                status="compared",
                changed_pixels=union.histogram()[255],
                changed_bounds=union.getbbox(),
                scope="Exact RGB pixel difference on the same canvas, composited over white. No registration or style score.",
            )
            amplified = difference.point(lambda p: min(255, p * 4))
            _board(
                [a, b, amplified], ["父版本", "当前版本", "差异 ×4（黑色为相同）"]
            ).save(folder / "revision-difference.png")
        else:
            comparison = dict(
                status="different_canvas",
                parent_size=parent_image.size,
                current_size=output.size,
                scope="No pixel comparison or stretching across different canvases",
            )
    _board([reference, output], ["参考 Reference", "当前输出 Output"]).save(
        folder / "overview.png"
    )
    for index, region in enumerate(config.regions):
        a = reference.crop(region.reference_box)
        b = output.crop(region.output_box)
        normalized_a, normalized_b = _panel(a), _panel(b)
        overlay = Image.blend(normalized_a, normalized_b, 0.5)
        _board(
            [a, b, overlay],
            [region.label + " / 参考", "输出 / 相同显示框", "50% 叠合（按裁区归一）"],
        ).save(folder / f"region-{index + 1:02}.png")
    transparent = path / "output/transparent.png"
    if transparent.exists() and "transparent.png" in data["outputs"]:
        with Image.open(transparent) as im:
            layer = im.convert("RGBA")
        _board(
            [_panel(layer, background="white"), _panel(layer, background="#242424")],
            ["浅底边缘", "深底边缘"],
        ).save(folder / "edges.png")
    glyphs = data.get("lettering", {}).get("glyphs", [])
    if glyphs and data.get("kind") == "styled-lettering":
        columns = min(4, len(glyphs))
        sheet = Image.new(
            "RGB",
            (480 * columns, 530 * ((len(glyphs) + columns - 1) // columns)),
            "#eeeeee",
        )
        for i, glyph in enumerate(glyphs):
            name = "glyphs/" + glyph["id"] + ".png"
            if name not in data["outputs"]:
                raise ValueError("Verified glyph export missing: " + glyph["id"])
            with Image.open(path / "output" / name) as im:
                layer = im.convert("RGBA")
                bounds = layer.getchannel("A").getbbox()
                if not bounds:
                    raise ValueError("Empty exported glyph")
                tile = _board(
                    [layer.crop(bounds)], [glyph["character"] + " / " + glyph["id"]]
                )
            sheet.paste(tile, ((i % columns) * 480, (i // columns) * 530))
        sheet.save(folder / "glyph-contact.png")
    silhouette = path / "output/silhouette-check.png"
    if silhouette.exists() and "silhouette-check.png" in data["outputs"]:
        with Image.open(silhouette) as im:
            _board([im, output], ["完整底形检查", "当前输出"]).save(
                folder / "bases.png"
            )
    write_json(
        folder / "scope.json",
        dict(
            job_id=job_id,
            config=config.model_dump(mode="json"),
            reference_sha256=sha(reference_path),
            preview_sha256=sha(Path(checked["preview"])),
            parent_source=parent_source,
            parent_comparison=comparison,
            interpretation="Crops are independently fitted to equal display boxes; overlay aids inspection, not measured similarity or automatic registration.",
        ),
    )
    hashes = {str(file.relative_to(path)): sha(file) for file in folder.iterdir()}
    data["review_evidence"] = hashes
    if parent_source:
        data["review_evidence_sources"] = [parent_source]
    write_json(path / "job.json", data)
    return dict(
        status="evidence_created",
        job_id=job_id,
        files={name: str(path / name) for name in hashes},
        parent_comparison=comparison,
        next_step="Actually inspect these boards; obtain a fresh review token before recording observations",
    )


def _opaque(image):
    background = Image.new("RGBA", image.size, "white")
    background.alpha_composite(image)
    return background.convert("RGB")
