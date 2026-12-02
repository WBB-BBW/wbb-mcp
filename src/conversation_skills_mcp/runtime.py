"""Local asset/job storage with immutable input hashes and additive outputs."""

import hashlib
import json
import os
import re
import shutil
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image

from .models import Poster


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def write_json(path: Path, value):
    tmp = path.with_name(path.name + ".tmp-" + uuid.uuid4().hex)
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


class Store:
    def __init__(self, root: Path | None = None):
        self.root = (
            (
                root
                or Path(
                    os.environ.get(
                        "CREATIVE_WORKSPACE",
                        str(Path.home() / ".local/share/wbb-mcp"),
                    )
                )
            )
            .expanduser()
            .resolve()
        )
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "assets").mkdir(exist_ok=True)
        (self.root / "jobs").mkdir(exist_ok=True)

    def asset(self, asset_id):
        if not re.fullmatch(r"[a-f0-9]{24}\.(png|jpg)", asset_id):
            raise ValueError("Invalid asset ID")
        p = self.root / "assets" / asset_id
        if p.is_symlink() or not p.is_file():
            raise ValueError("Imported asset is missing or is a symbolic link")
        return p

    def job(self, job_id):
        if not re.fullmatch(r"[a-f0-9]{32}", job_id):
            raise ValueError("Invalid job ID")
        p = self.root / "jobs" / job_id
        if p.is_symlink() or not (p / "job.json").is_file():
            raise ValueError("Job not found")
        return p

    def import_asset(self, source_path: str):
        p = Path(source_path).expanduser().resolve(strict=True)
        if not p.is_file() or p.stat().st_size > 50 * 1024 * 1024:
            raise ValueError("Select a PNG/JPEG file of at most 50 MiB")
        with Image.open(p) as im:
            if im.format not in ("PNG", "JPEG") or im.width * im.height > 40_000_000:
                raise ValueError(
                    "Only PNG/JPEG images up to 40 megapixels are supported"
                )
            fmt, size, mode = im.format, im.size, im.mode
            if getattr(im, "n_frames", 1) != 1:
                raise ValueError("Animated inputs are not supported")
            im.verify()
        digest = sha(p)
        asset_id = digest[:24] + (".png" if fmt == "PNG" else ".jpg")
        target = self.root / "assets" / asset_id
        if target.exists():
            if target.is_symlink() or sha(target) != digest:
                raise ValueError("Stored asset hash mismatch")
        else:
            tmp = target.with_suffix(".import-" + uuid.uuid4().hex)
            try:
                shutil.copyfile(p, tmp)
                if sha(tmp) != digest:
                    raise ValueError("Source changed while importing")
                tmp.replace(target)
            finally:
                tmp.unlink(missing_ok=True)
        return {
            "asset_id": asset_id,
            "sha256": digest,
            "width": size[0],
            "height": size[1],
            "mode": mode,
        }

    def prepare(self, poster: Poster):
        from .asset_quality import inspect

        hashes = {}
        quality = {}
        for a in [*poster.assets, *(c for a in poster.assets for c in a.clip_layers)]:
            p = self.asset(a.asset_id)
            hashes[a.asset_id] = sha(p)
            quality[a.id] = inspect(p, getattr(a, "crop", None))
            with Image.open(p) as im:
                if getattr(a, "crop", None):
                    l, t, r, b = a.crop
                    if not (0 <= l < r <= im.width and 0 <= t < b <= im.height):
                        raise ValueError("Crop exceeds source image: " + a.id)
                    region = im.crop(a.crop)
                else:
                    region = im
                if region.convert("RGBA").getchannel("A").getbbox() is None:
                    raise ValueError("Asset region is entirely transparent: " + a.id)
        job_id = uuid.uuid4().hex
        p = self.root / "jobs" / job_id
        p.mkdir()
        data = {
            "job_id": job_id,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "status": "prepared",
            "review_required": True,
            "job_schema_version": 2,
            "export_contract_version": 3,
            "spec": poster.model_dump(mode="json"),
            "input_hashes": hashes,
            "asset_quality": quality,
        }
        write_json(p / "job.json", data)
        return {
            "job_id": job_id,
            "status": "prepared",
            "layer_count": len(poster.assets) + len(poster.texts),
            "clipped_layer_count": sum(len(a.clip_layers) for a in poster.assets),
            "asset_quality": quality,
            "canvas": [poster.width, poster.height],
            "artwork_type": "raster subjects and lettering; live supporting text; native layer styles",
            "next_tool": "render_poster",
            "job_path": str(p),
        }

    def render(self, job_id):
        from .photoshop import render_poster
        import fcntl

        p = self.job(job_id)
        with (p / "job.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError("This job is already running") from None
            data = json.loads((p / "job.json").read_text())
            if data["status"] == "completed":
                return self.verify(job_id)
            if data["status"] != "prepared":
                raise ValueError(
                    "Job was already attempted; inspect its report before preparing a new job"
                )
            spec = Poster.model_validate(data["spec"]).model_dump(mode="json")
            for asset_id, digest in data["input_hashes"].items():
                if sha(self.asset(asset_id)) != digest:
                    raise ValueError(
                        "Input changed after preparation (including reference)"
                    )
            for a in spec["assets"]:
                file = self.asset(a.pop("asset_id"))
                if sha(file) != data["input_hashes"][file.name]:
                    raise ValueError("Input changed after preparation")
                a["path"] = str(file)
                for clip in a.get("clip_layers", []):
                    clip_file = self.asset(clip["asset_id"])
                    if sha(clip_file) != data["input_hashes"][clip_file.name]:
                        raise ValueError("Clip input changed after preparation")
                    clip["path"] = str(clip_file)
            from .execution import begin, finish, postprocess_complete

            run = begin(p, data)
            data["status"] = "running"
            write_json(p / "job.json", data)
            try:
                result = render_poster(spec, p / "output")
                write_json(p / "native-result.json", result)
                if (
                    result.get("status") in ("busy", "unavailable")
                    and not (p / "output").exists()
                ):
                    finish(p, run, "not_started")
                    data.update(status="prepared", last_preflight=result)
                    write_json(p / "job.json", data)
                    return {
                        "job_id": job_id,
                        "status": "prepared",
                        "retryable": True,
                        "reason": result,
                        "job_path": str(p),
                    }
                if result.get("status") not in ("success", "completed"):
                    raise RuntimeError(json.dumps(result, ensure_ascii=False))
                finalized = self.finalize(job_id)
                finish(p, run, "completed_pending_review")
                return finalized
            except Exception as exc:
                from .photoshop import _LOCK_DIR

                pending = _LOCK_DIR / "photoshop-uncertain.json"
                owned_pending = False
                if pending.is_file():
                    try:
                        owned_pending = json.loads(pending.read_text()).get(
                            "output_dir"
                        ) == str(p / "output")
                    except (OSError, ValueError):
                        owned_pending = True
                data.update(
                    status="uncertain"
                    if owned_pending
                    or locals().get("result", {}).get("status") == "uncertain"
                    else "failed",
                    error=str(exc),
                )
                finish(
                    p,
                    run,
                    "postprocessing_failed"
                    if postprocess_complete(p) and data["status"] != "uncertain"
                    else data["status"],
                    str(exc),
                )
                write_json(p / "job.json", data)
                raise RuntimeError(
                    f"Job failed; evidence retained at {p}: {exc}"
                ) from exc

    def finalize(self, job_id):
        p = self.job(job_id)
        data = json.loads((p / "job.json").read_text())
        spec = data["spec"]
        required = ["poster.psd", "poster.png", "native-report.json"] + [
            f"layers/{s}.png" for s in ("background", "subjects", "title", "typography")
        ]
        if any(a.get("material") for a in spec["assets"]):
            required += ["transparent.png", "silhouette-check.png"] + [
                "glyphs/" + a["id"] + ".png"
                for a in spec["assets"]
                if a.get("material")
            ]
        required += [
            "objects/" + item["id"] + ".png"
            for item in spec["assets"] + spec["texts"]
            if data.get("export_contract_version", 1) >= 2
            or (p / "output/objects" / (item["id"] + ".png")).exists()
        ]
        if data.get("lettering"):
            write_json(p / "output/glyph-map.json", data["lettering"])
            required.append("glyph-map.json")
        if spec.get("checks"):
            from .poster_checks import verify as verify_poster_checks

            verify_poster_checks(p / "output", spec, write=True)
            required += [
                "poster-checks/verification.json",
                "poster-checks/full.png",
                "poster-checks/background-before.png",
                "poster-checks/background-after.png",
            ]
            required += [
                "poster-checks/" + key + "-" + mode + ".png"
                for key in spec["checks"]["object_ids"]
                for mode in (
                    "hidden",
                    "moved",
                    "move-restored",
                    "restored",
                    "no-effects",
                )
            ]
        if any(a.get("mask") for a in spec["assets"]):
            from .mask_checks import verify as verify_masks

            verify_masks(p / "output", spec, write=True)
            required.append("mask-checks/verification.json")
            required += [
                "mask-checks/" + a["id"] + "-" + mode + ".png"
                for a in spec["assets"]
                if a.get("mask")
                for mode in ("enabled", "disabled", "restored")
            ]
        if any(a.get("clip_layers") for a in spec["assets"]):
            from .clip_checks import verify as verify_clips, paths as clip_paths

            verify_clips(p / "output", spec, write=True)
            required += clip_paths(spec)
        if data.get("export_contract_version", 1) >= 3:
            from .recomposition import verify as verify_recomposition, PATHS

            verify_recomposition(p / "output", spec, write=True)
            required += PATHS
        outputs = {}
        for rel in required:
            file = p / "output" / rel
            if not file.is_file():
                raise RuntimeError("Native output missing: " + rel)
            outputs[rel] = {"sha256": sha(file), "bytes": file.stat().st_size}
        with (p / "output/poster.psd").open("rb") as psd:
            if psd.read(4) != b"8BPS":
                raise RuntimeError("Output is not a real PSD")
        data.update(status="completed", outputs=outputs)
        write_json(p / "job.json", data)
        return self.verify(job_id)

    def verify(self, job_id, include_review=True):
        p = self.job(job_id)
        data = json.loads((p / "job.json").read_text())
        if data["status"] != "completed":
            return {
                "job_id": job_id,
                "status": data["status"],
                "error": data.get("error"),
                "job_path": str(p),
            }
        for rel, record in data["outputs"].items():
            file = p / "output" / rel
            if not file.is_file() or sha(file) != record["sha256"]:
                raise ValueError("Output changed or missing: " + rel)
        with Image.open(p / "output/poster.png") as im:
            if im.size != (data["spec"]["width"], data["spec"]["height"]):
                raise ValueError("Preview dimensions disagree with prepared spec")
        from .recomposition import check_bound

        recomposition = check_bound(p / "output", data)
        if any(a.get("mask") for a in data["spec"]["assets"]):
            names = {"mask-checks/verification.json"} | {
                "mask-checks/" + a["id"] + "-" + mode + ".png"
                for a in data["spec"]["assets"]
                if a.get("mask")
                for mode in ("enabled", "disabled", "restored")
            }
            if names - set(data["outputs"]):
                raise ValueError("Mask evidence is not bound to output manifest")
            from .mask_checks import verify as verify_masks

            verify_masks(p / "output", data["spec"])
        if any(a.get("clip_layers") for a in data["spec"]["assets"]):
            from .clip_checks import verify as verify_clips, paths as clip_paths

            if set(clip_paths(data["spec"])) - set(data["outputs"]):
                raise ValueError("Clip evidence is not bound to output manifest")
            verify_clips(p / "output", data["spec"])
        review_status = "not_reviewed"
        if include_review and data.get("review_required"):
            from .review import status

            review_status = status(self, job_id)
        return {
            "job_id": job_id,
            "status": "completed",
            "file_integrity": "passed",
            "visual_review": review_status,
            "delivery_ready": review_status == "passed"
            or not data.get("review_required"),
            "psd": str(p / "output/poster.psd"),
            "preview": str(p / "output/poster.png"),
            "native_report": json.loads((p / "output/native-report.json").read_text()),
            "recomposition": recomposition,
            "job_path": str(p),
        }

    def package(self, job_id):
        checked = self.verify(job_id)
        if checked["status"] != "completed":
            raise ValueError("Only completed and verified jobs can be packaged")
        from .review import require_pass

        require_pass(self, job_id)
        p = self.job(job_id)
        data = json.loads((p / "job.json").read_text())
        from .delivery import archive_path, export_outputs

        out = archive_path(p, "delivery-")
        video_files = []
        skipped = []
        for run in sorted((p / "video").glob("*")):
            report_path = run / "report.json"
            if not report_path.is_file():
                skipped.append(run.name)
                continue
            report = json.loads(report_path.read_text())
            if report.get("status") != "passed":
                skipped.append(run.name)
                continue
            video = run / "build.mp4"
            if not video.is_file() or sha(video) != report.get("video_sha256"):
                raise ValueError("Verified video changed before packaging: " + run.name)
            for group, digest in report["source_sha256"].items():
                if (
                    data["outputs"][
                        report.get("source_outputs", {}).get(
                            group, f"layers/{group}.png"
                        )
                    ]["sha256"]
                    != digest
                ):
                    raise ValueError(
                        "Video does not belong to the verified poster layers"
                    )
            if report.get("source_job_id", job_id) != job_id:
                raise ValueError("Video belongs to another source version")
            for name, digest in report.get("verification_files", {}).items():
                if (
                    name
                    not in {"timeline.json", "expected-final.png", "final-frame.png"}
                    or not (run / name).is_file()
                    or sha(run / name) != digest
                ):
                    raise ValueError("Video verification evidence changed")
            video_files.extend(run.rglob("*"))
        for asset_id, digest in data["input_hashes"].items():
            if sha(self.asset(asset_id)) != digest:
                raise ValueError("Source asset changed before packaging")
        records = {}
        with zipfile.ZipFile(out, "x", zipfile.ZIP_DEFLATED) as z:
            files = (
                [p / "job.json", p / "native-result.json"]
                + list(p.glob("visual-review*.json"))
                + [p / name for name in data.get("review_evidence", {})]
                + list((p / "output").rglob("*"))
                + video_files
            )
            for f in files:
                if f.is_file() and not f.is_symlink():
                    rel = str(f.relative_to(p))
                    z.write(f, rel)
                    records[rel] = sha(f)
            for asset_id in data["input_hashes"]:
                f = self.asset(asset_id)
                if sha(f) != data["input_hashes"][asset_id]:
                    raise ValueError("Source asset changed before packaging")
                z.write(f, "assets/" + asset_id)
                records["assets/" + asset_id] = sha(f)
            z.writestr("manifest.json", json.dumps(records, indent=2))
            z.writestr(
                "README.txt",
                "Layered PSD and raster previews. Styled lettering: each glyph has a complete raster silhouette, bitmap smart object and native Hue/Saturation adjustment. Imported reference highlights/spray may be baked. Optional native_finish uses separate native glow highlights/shadows and clipped raster grain/spray with hidden original material; inspect native-report for actual recipe. Not pure vector or a font. Other poster assets are raster; supporting text and supported layer styles are native. Per-glyph PNGs share the canvas. Visual review records client/user observations bound to these outputs, not an automatic similarity score. Videos, if present, are silent layer-build animations. See reports and glyph-map.json.\n",
            )
        with zipfile.ZipFile(out) as z:
            if z.testzip() is not None:
                raise RuntimeError("ZIP integrity check failed")
            for rel, digest in records.items():
                if hashlib.sha256(z.read(rel)).hexdigest() != digest:
                    raise RuntimeError("Archive hash mismatch: " + rel)
        return {
            "status": "packaged",
            "exported_outputs": export_outputs(p, data["outputs"], out),
            "path": str(out),
            "sha256": sha(out),
            "files": len(records),
            "skipped_unverified_video_runs": skipped,
        }
