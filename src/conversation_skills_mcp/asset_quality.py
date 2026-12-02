"""Read-only alpha diagnostics. Bounds describe pixels, not semantic glyph identity."""

from PIL import Image


def inspect(path, crop=None):
    with Image.open(path) as source:
        if crop:
            left, top, right, bottom = crop
            if not (
                0 <= left < right <= source.width and 0 <= top < bottom <= source.height
            ):
                raise ValueError("Crop exceeds source image")
            alpha = source.convert("RGBA").getchannel("A").crop(crop)
        else:
            left, top = 0, 0
            alpha = source.convert("RGBA").getchannel("A")
    strong = alpha.point(lambda a: 255 if a >= 128 else 0)
    bounds, substantial = alpha.getbbox(), strong.getbbox()

    def positioned(box):
        return (
            [box[0] + left, box[1] + top, box[2] + left, box[3] + top] if box else None
        )

    edges = dict(
        left=strong.crop((0, 0, 1, strong.height)),
        right=strong.crop((strong.width - 1, 0, strong.width, strong.height)),
        top=strong.crop((0, 0, strong.width, 1)),
        bottom=strong.crop((0, strong.height - 1, strong.width, strong.height)),
    )
    counts = {side: image.histogram()[255] for side, image in edges.items()}
    warnings = []
    if any(counts.values()):
        warnings.append(
            dict(
                code="substantial_alpha_at_boundary",
                sides=[side for side, count in counts.items() if count],
                observation="Content touches the selected source/crop boundary; inspect for a cut stroke or adjacent glyph. This alone does not prove clipping.",
            )
        )
    ratio = None
    if bounds and substantial:
        ratio = (substantial[2] - substantial[0]) / (bounds[2] - bounds[0])
        if ratio < 0.85:
            warnings.append(
                dict(
                    code="weak_alpha_expands_width",
                    observation="Low-alpha pixels expand layout width beyond the substantial-alpha body; preserve legitimate spray and inspect sizing.",
                )
            )
    return dict(
        nonzero_alpha_bounds=positioned(bounds),
        substantial_alpha_bounds=positioned(substantial),
        substantial_alpha_threshold=128,
        substantial_to_nonzero_width_ratio=ratio,
        substantial_boundary_pixels=counts,
        warnings=warnings,
        scope="Source-image pixel coordinates; analysis only, no pixels removed. Threshold bounds are not semantic body detection or automatic quality approval.",
    )
