"""Reference-bound bitmap lettering, immutable revisions and exact glyph mapping."""

import json

from PIL import Image

from .models import Asset, Poster, StyledLettering, LetteringRevision
from .runtime import Store, sha, write_json


class LetteringStore(Store):
    def prepare_styled(self, spec: StyledLettering):
        references = list(spec.reference_asset_ids)
        if not references:
            raise ValueError("Public edition requires reference_asset_ids. Import your own licensed PNG/JPEG references first.")
        assets = []
        for index, glyph in enumerate(spec.glyphs):
            with Image.open(self.asset(glyph.asset_id)) as image:
                if glyph.crop:
                    l, t, r, b = glyph.crop
                    if not (0 <= l < r <= image.width and 0 <= t < b <= image.height):
                        raise ValueError("Crop exceeds source image: " + glyph.id)
                    image = image.crop(glyph.crop)
                alpha = image.convert("RGBA").getchannel("A")
                bbox = alpha.getbbox()
                if not bbox or alpha.getextrema()[0] == 255:
                    raise ValueError(
                        "Each glyph needs a nonempty transparent isolated asset: "
                        + glyph.id
                    )
                if glyph.rotation:
                    bbox = alpha.rotate(
                        -glyph.rotation, expand=True, resample=Image.Resampling.BICUBIC
                    ).getbbox()
                height = (bbox[3] - bbox[1]) * glyph.width / (bbox[2] - bbox[0])
                if (
                    glyph.x + glyph.width > spec.width + 0.01
                    or glyph.y + height > spec.height + 0.01
                ):
                    raise ValueError("Glyph would be clipped by canvas: " + glyph.id)
            assets.append(
                Asset(
                    **glyph.model_dump(exclude={"character"}),
                    name=f"{index + 1:02} {glyph.character}",
                    group="title",
                )
            )
        # Validate every reference before creating the job.
        ref_hashes = {ref: sha(self.asset(ref)) for ref in references}
        job = self.prepare(
            Poster(
                title=spec.text,
                skill="artistic-type-design",
                width=spec.width,
                height=spec.height,
                background=spec.background,
                paper_noise=False,
                assets=assets,
            )
        )
        path = self.job(job["job_id"])
        data = json.loads((path / "job.json").read_text())
        data.update(
            kind="styled-lettering",
            lettering=spec.model_dump(mode="json"),
            reference_asset_ids=references,
        )
        data["input_hashes"].update(ref_hashes)
        write_json(path / "job.json", data)
        return {
            **job,
            "kind": "styled-lettering",
            "glyph_map": [{"id": g.id, "character": g.character} for g in spec.glyphs],
            "references": [
                {
                    "asset_id": ref,
                    "path": str(self.asset(ref)),
                    "sha256": ref_hashes[ref],
                }
                for ref in references
            ],
            "editability": "Complete raster bases and native Hue/Saturation. Default reference materials use bitmap smart objects with baked lighting/spray. Optional native_finish hides the original material and separately builds native glow highlight/shadow, clipped raster grain/spray and decorations.",
        }

    def revise(self, job_id: str, revision: LetteringRevision):
        parent = self.job(job_id)
        data = json.loads((parent / "job.json").read_text())
        if data.get("kind") != "styled-lettering" or data["status"] != "completed":
            raise ValueError(
                "Revise only completed styled-lettering jobs; inspect uncertain/failed jobs first"
            )
        self.verify(job_id)
        for asset, digest in data["input_hashes"].items():
            if sha(self.asset(asset)) != digest:
                raise ValueError("Parent input changed; cannot reproduce revision")
        value = json.loads(json.dumps(data["lettering"]))
        glyphs = {g["id"]: g for g in value["glyphs"]}
        for change in revision.changes:
            if change.id not in glyphs:
                raise ValueError("Unknown glyph ID: " + change.id)
            g = glyphs[change.id]
            g["x"] += change.dx
            g["y"] += change.dy
            g["width"] *= change.scale
            if "native_finish" in change.model_fields_set:
                g["material"]["native_finish"] = (
                    change.native_finish.model_dump(mode="json")
                    if change.native_finish
                    else None
                )
            if change.rotation is not None:
                g["rotation"] = change.rotation
            if change.asset_id is not None:
                g["asset_id"] = change.asset_id
                g["crop"] = change.crop
            elif "crop" in change.model_fields_set:
                g["crop"] = change.crop
            for key in ("hue", "saturation", "lightness"):
                if getattr(change, key) is not None:
                    g["material"][key] = getattr(change, key)
        for key in ("width", "height", "background"):
            if getattr(revision, key) is not None:
                value[key] = getattr(revision, key)
        if value == data["lettering"]:
            raise ValueError("Revision has no changes")
        # Bind the exact parent references even if bundled defaults later change.
        value["style"] = "custom"
        value["reference_asset_ids"] = data["reference_asset_ids"]
        prepared = self.prepare_styled(StyledLettering.model_validate(value))
        child = self.job(prepared["job_id"])
        record = json.loads((child / "job.json").read_text())
        record.update(parent_job_id=job_id, revision=revision.model_dump(mode="json"))
        write_json(child / "job.json", record)
        return {
            **prepared,
            "parent_job_id": job_id,
            "visual_review": "new review required; parent review is not inherited",
        }
