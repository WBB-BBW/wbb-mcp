"""Reference inspection and frozen jobs for semantic vector/lettering production."""

import json
import uuid
import zipfile
import hashlib

from PIL import Image

from .runtime import Store, sha, write_json
from .vector_models import VectorScene, Lettering


class VectorStore(Store):
    def inspect_reference(self, asset_id):
        path = self.asset(asset_id)
        with Image.open(path) as source:
            source.load()
            rgba = source.convert("RGBA")
            alpha = rgba.getchannel("A")
            small = rgba.copy()
            small.thumbnail((256, 256))
            pixels = [
                p[:3]
                for p in (
                    small.get_flattened_data()
                    if hasattr(small, "get_flattened_data")
                    else small.getdata()
                )
                if p[3] >= 128
            ]
            palette = []
            if pixels:
                line = Image.new("RGB", (len(pixels), 1))
                line.putdata(pixels)
                reduced = line.quantize(colors=8)
                colors = reduced.getpalette()
                for count, index in sorted(reduced.getcolors(), reverse=True):
                    rgb = colors[index * 3 : index * 3 + 3]
                    palette.append(
                        {
                            "color": "#" + "".join(f"{v:02x}" for v in rgb),
                            "fraction": round(count / len(pixels), 4),
                        }
                    )
            return {
                "asset_id": asset_id,
                "sha256": sha(path),
                "width": source.width,
                "height": source.height,
                "alpha_bounds": alpha.getbbox(),
                "palette": palette,
                "reference_path": str(path),
                "analysis_type": "image dimensions, alpha extent and sampled palette",
                "next": "Client must visually identify semantic objects, text and curves; provide VectorScene geometry to prepare_vector. This tool does not automatically infer silhouettes or recover hidden details.",
            }

    def prepare_vector(self, scene: VectorScene, lettering: Lettering | None = None):
        from .patterns import expand_repeats
        from .geometry import inspect

        _, repeat_map = expand_repeats(scene)
        hashes = {}
        if scene.reference_asset_id:
            hashes[scene.reference_asset_id] = sha(self.asset(scene.reference_asset_id))
        job_id = uuid.uuid4().hex
        p = self.root / "jobs" / job_id
        p.mkdir()
        value = {
            "job_id": job_id,
            "kind": "lettering" if lettering else "vector",
            "status": "prepared",
            "review_required": True,
            "job_schema_version": 2,
            "repeat_map": repeat_map,
            "geometry_report": inspect(scene),
            "review_geometry_required": True,
            "spec": scene.model_dump(mode="json"),
            "input_hashes": hashes,
        }
        if lettering:
            value["lettering"] = {
                "text": lettering.text,
                "glyphs": [
                    {"id": g.id, "character": g.character} for g in lettering.glyphs
                ],
            }
        write_json(p / "job.json", value)
        return {
            "status": "prepared",
            "job_id": job_id,
            "kind": value["kind"],
            "object_count": len(scene.objects),
            "geometry_report": value["geometry_report"],
            "next_tool": "render_vector",
            "job_path": str(p),
            "editability": "native vector geometry; custom glyphs are paths, not an installable TTF/OTF font",
        }

    def render_vector(self, job_id):
        import fcntl
        from .illustrator import render

        p = self.job(job_id)
        with (p / "job.lock").open("a") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError("Vector job already running") from None
            data = json.loads((p / "job.json").read_text())
            if data.get("kind") not in ("vector", "lettering"):
                raise ValueError("Not a vector/lettering job")
            if data["status"] == "completed":
                return self.verify_vector(job_id)
            if data["status"] != "prepared":
                raise ValueError(
                    "Job already attempted; inspect evidence before creating another job"
                )
            for asset, digest in data["input_hashes"].items():
                if sha(self.asset(asset)) != digest:
                    raise ValueError("Reference changed after preparation")
            scene = VectorScene.model_validate(data["spec"])
            from .patterns import expand_repeats

            scene, repeat_map = expand_repeats(scene)
            from .execution import begin, finish, postprocess_complete

            run = begin(p, data)
            data["status"] = "running"
            write_json(p / "job.json", data)
            try:
                render(scene, p / "output")
                if data.get("lettering"):
                    (p / "output/copy.txt").write_text(
                        data["lettering"]["text"], encoding="utf-8"
                    )
                    write_json(p / "output/glyph-map.json", data["lettering"]["glyphs"])
                names = [
                    "artwork.ai",
                    "artwork.pdf",
                    "preview.png",
                    "pdf-preview.png",
                    "native-report.json",
                ]
                if repeat_map:
                    write_json(p / "output/pattern-map.json", repeat_map)
                    names.append("pattern-map.json")
                if scene.export_svg:
                    names.append("artwork.svg")
                if data.get("lettering"):
                    names.extend(["copy.txt", "glyph-map.json"])
                data.update(
                    status="completed",
                    outputs={name: sha(p / "output" / name) for name in names},
                )
                write_json(p / "job.json", data)
                verified = self.verify_vector(job_id)
                finish(p, run, "completed_pending_review")
                return verified
            except Exception as error:
                if not (p / "output").exists():
                    finish(p, run, "not_started", str(error))
                    data.update(status="prepared", last_preflight={"error": str(error)})
                    write_json(p / "job.json", data)
                    return {
                        "job_id": job_id,
                        "status": "prepared",
                        "retryable": True,
                        "reason": str(error),
                        "job_path": str(p),
                    }
                from .illustrator import STATE

                uncertain = False
                marker = STATE / "illustrator-uncertain.json"
                if marker.is_file():
                    try:
                        uncertain = json.loads(marker.read_text()).get("output") == str(
                            p / "output"
                        )
                    except (OSError, ValueError):
                        pass
                data.update(
                    status="uncertain" if uncertain else "failed", error=str(error)
                )
                finish(
                    p,
                    run,
                    "postprocessing_failed"
                    if postprocess_complete(p) and not uncertain
                    else data["status"],
                    str(error),
                )
                write_json(p / "job.json", data)
                raise

    def verify_vector(self, job_id, include_review=True):
        p = self.job(job_id)
        data = json.loads((p / "job.json").read_text())
        if data.get("kind") not in ("vector", "lettering"):
            raise ValueError("Not a vector/lettering job")
        if data["status"] != "completed":
            return {
                "status": data["status"],
                "error": data.get("error"),
                "job_id": job_id,
            }
        for name, digest in data["outputs"].items():
            if (
                not (p / "output" / name).is_file()
                or sha(p / "output" / name) != digest
            ):
                raise ValueError("Vector output changed or missing: " + name)
        report = json.loads((p / "output/native-report.json").read_text())
        if (
            report["raster_items"]
            or report["placed_items"]
            or report["pdf"]["raster_images"]
            or not report["reopened"]
        ):
            raise ValueError("Strict native vector verification failed")
        review_status = "not_reviewed"
        if include_review and data.get("review_required"):
            from .review import status

            review_status = status(self, job_id)
        return {
            "status": "completed",
            "job_id": job_id,
            "kind": data["kind"],
            "ai": str(p / "output/artwork.ai"),
            "pdf": str(p / "output/artwork.pdf"),
            "preview": str(p / "output/preview.png"),
            "native_report": report,
            "job_path": str(p),
            "visual_review": review_status,
            "delivery_ready": review_status == "passed"
            or not data.get("review_required"),
        }

    def package_vector(self, job_id):
        verified = self.verify_vector(job_id)
        if verified["status"] != "completed":
            raise ValueError("Only verified vector jobs can be packaged")
        from .review import require_pass

        require_pass(self, job_id)
        p = self.job(job_id)
        data = json.loads((p / "job.json").read_text())
        from .delivery import archive_path, export_outputs

        out = archive_path(p, "vector-delivery-")
        files = (
            [p / "output" / n for n in data["outputs"]]
            + [p / "job.json"]
            + list(p.glob("visual-review*.json"))
            + [p / name for name in data.get("review_evidence", {})]
        )
        manifest = {}
        with zipfile.ZipFile(out, "x", zipfile.ZIP_DEFLATED) as z:
            for file in files:
                name = str(file.relative_to(p))
                manifest[name] = sha(file)
                z.write(file, name)
            z.writestr("manifest.json", json.dumps(manifest, indent=2))
            z.writestr(
                "README.txt",
                "Native Illustrator vector paths, gradients and optional live text. AI/PDF are deliverables; previews and reports are QA evidence. Custom lettering is independent glyph artwork, not a TTF/OTF font. Visual fidelity requires inspection.\n",
            )
        with zipfile.ZipFile(out) as z:
            assert z.testzip() is None
            for name, digest in manifest.items():
                if hashlib.sha256(z.read(name)).hexdigest() != digest:
                    raise RuntimeError("Archive verification failed")
        return {
            "status": "packaged",
            "exported_outputs": export_outputs(p, data["outputs"], out),
            "path": str(out),
            "sha256": sha(out),
            "files": len(manifest),
        }
