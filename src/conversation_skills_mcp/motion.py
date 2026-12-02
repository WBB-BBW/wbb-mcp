"""Deterministic layer-build animation from the actual Photoshop layer exports."""

from __future__ import annotations

import hashlib
import json
import math
import shutil
import subprocess
import tempfile
from fractions import Fraction
from pathlib import Path
from uuid import uuid4

from PIL import Image, ImageChops, ImageStat, ImageDraw, ImageFont

from .models import Video


STACK = ("background", "subjects", "title", "typography")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_layers(job_dir: Path, max_width: int, config=None):
    data = (
        json.loads((job_dir / "job.json").read_text())
        if (job_dir / "job.json").exists()
        else {}
    )
    names = list(STACK)
    source_outputs = {name: f"layers/{name}.png" for name in names}
    if config and any(":" in m.layer for m in config.layers):
        expected = [
            "asset:" + a["id"]
            for group in ("subjects", "title")
            for a in data["spec"]["assets"]
            if a["group"] == group
        ] + ["text:" + t["id"] for t in data["spec"]["texts"]]
        requested = {m.layer.replace("glyph:", "asset:") for m in config.layers}
        if len(requested) != len(config.layers) or requested != set(expected):
            raise ValueError(
                "Object timeline must target every asset/text exactly once"
            )
        aliases = {m.layer.replace("glyph:", "asset:"): m.layer for m in config.layers}
        names = ["background"] + [aliases[n] for n in expected]
        source_outputs = {
            n: (
                "layers/background.png"
                if n == "background"
                else "objects/" + n.split(":", 1)[1] + ".png"
            )
            for n in names
        }
        for relative in source_outputs.values():
            if relative not in data.get("outputs", {}):
                raise ValueError(
                    "This job lacks verified individual exports; create a new native version"
                )
    originals: dict[str, Image.Image] = {}
    hashes = {}
    original_size = None
    for name in names:
        path = job_dir / "output" / source_outputs[name]
        if not path.is_file():
            raise FileNotFoundError(f"Missing exported layer: {path}")
        with Image.open(path) as source:
            if source.format != "PNG":
                raise ValueError(f"Layer is not a PNG: {name}")
            if source.width * source.height > 12_000_000 or max(source.size) > 4096:
                raise ValueError(
                    "Layer canvas exceeds the supported Photoshop canvas limits"
                )
            if original_size is None:
                original_size = source.size
            elif source.size != original_size:
                raise ValueError("All exported layers must share the same canvas")
            originals[name] = source.convert("RGBA")
        hashes[name] = _sha256(path)
    if originals["background"].getchannel("A").getextrema() != (255, 255):
        raise ValueError("Background export must be fully opaque")

    width, height = original_size
    scale = min(1.0, (max_width // 2 * 2) / width)
    resized_size = (max(1, round(width * scale)), max(1, round(height * scale)))
    output_size = tuple(value + value % 2 for value in resized_size)
    prepared = {}
    for name, source in originals.items():
        resized = source.resize(resized_size, Image.Resampling.LANCZOS)
        image = Image.new("RGBA", output_size)
        image.paste(resized, (0, 0))
        if name == "background":
            # Add at most one edge pixel, rather than stretching either axis.
            rw, rh = resized_size
            if output_size[0] > rw:
                image.paste(resized.crop((rw - 1, 0, rw, rh)), (rw, 0))
            if output_size[1] > rh:
                image.paste(image.crop((0, rh - 1, output_size[0], rh)), (0, rh))
        prepared[name] = image
    return prepared, scale, original_size, resized_size, hashes, source_outputs


def _compose_frame(layers, config: Video, time: float, scale: float) -> Image.Image:
    canvas = layers["background"].copy()
    motions = {motion.layer: motion for motion in config.layers}
    for name in [n for n in layers if n != "background"]:
        motion = motions[name]
        if time < motion.start:
            continue
        progress = (
            1.0 if motion.fade == 0 else min(1.0, (time - motion.start) / motion.fade)
        )
        ease = progress * progress * (3 - 2 * progress)
        layer = layers[name].copy()
        if ease < 1:
            layer.putalpha(
                layer.getchannel("A").point(lambda alpha: round(alpha * ease))
            )
        offset = (
            round(motion.from_x * scale * (1 - ease)),
            round(motion.from_y * scale * (1 - ease)),
        )
        if ease < 1 and (motion.from_scale != 1 or motion.from_rotation):
            bounds = layer.getchannel("A").getbbox()
            if bounds:
                piece = layer.crop(bounds)
                factor = 1 + (motion.from_scale - 1) * (1 - ease)
                piece = piece.resize(
                    (
                        max(1, round(piece.width * factor)),
                        max(1, round(piece.height * factor)),
                    ),
                    Image.Resampling.BICUBIC,
                )
                piece = piece.rotate(
                    motion.from_rotation * (1 - ease),
                    expand=True,
                    resample=Image.Resampling.BICUBIC,
                )
                center = ((bounds[0] + bounds[2]) / 2, (bounds[1] + bounds[3]) / 2)
                canvas.alpha_composite(
                    piece,
                    (
                        round(center[0] - piece.width / 2) + offset[0],
                        round(center[1] - piece.height / 2) + offset[1],
                    ),
                )
                continue
        canvas.alpha_composite(layer, offset)
    return _captions(canvas.convert("RGB"), config, time)


def _expected_final(layers) -> Image.Image:
    image = layers["background"].copy()
    for name in [n for n in layers if n != "background"]:
        image.alpha_composite(layers[name])
    return image.convert("RGB")


def _run(command: list[str], *, timeout: int = 180) -> subprocess.CompletedProcess:
    result = subprocess.run(command, capture_output=True, timeout=timeout, check=False)
    if result.returncode:
        raise RuntimeError(
            f"{Path(command[0]).name} failed: {result.stderr.decode(errors='replace')[-4000:]}"
        )
    return result


def render_video(job_dir: Path, config: Video) -> dict:
    """Create and verify a silent layer-build MP4; never overwrite an earlier run."""
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        raise RuntimeError(
            "FFmpeg and FFprobe are required for rendering and verification"
        )
    # Validate again in case a mutable model was changed after construction.
    config = Video.model_validate(config.model_dump())
    job_dir = Path(job_dir)
    layers, scale, source_size, resized_size, hashes, source_outputs = _load_layers(
        job_dir, config.max_width, config
    )
    size = layers["background"].size
    count = math.ceil(config.duration * config.fps)
    last_time = (count - 1) / config.fps
    expected = _captions(_expected_final(layers), config, last_time)
    raw_final = _compose_frame(layers, config, last_time, scale)
    if ImageChops.difference(raw_final, expected).getbbox() is not None:
        raise ValueError(
            "The final animation frame does not match the complete static composition"
        )

    run_dir = job_dir / "video" / uuid4().hex
    run_dir.mkdir(parents=True, exist_ok=False)
    video_path = run_dir / "build.mp4"
    expected_path = run_dir / "expected-final.png"
    frame_path = run_dir / "final-frame.png"
    report_path = run_dir / "report.json"
    expected.save(expected_path)

    command = [
        ffmpeg,
        "-v",
        "error",
        "-nostdin",
        "-f",
        "rawvideo",
        "-pixel_format",
        "rgb24",
        "-video_size",
        f"{size[0]}x{size[1]}",
        "-framerate",
        str(config.fps),
        "-i",
        "pipe:0",
        "-frames:v",
        str(count),
        "-an",
        "-c:v",
        "libx264",
        "-crf",
        "18",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        "-n",
        str(video_path),
    ]
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=errors
        )
        try:
            for frame in range(count):
                process.stdin.write(
                    _compose_frame(layers, config, frame / config.fps, scale).tobytes()
                )
            process.stdin.close()
            code = process.wait(timeout=180)
            if code:
                errors.seek(0)
                raise RuntimeError(
                    f"FFmpeg encoding failed: {errors.read().decode(errors='replace')[-4000:]}"
                )
        except BaseException:
            if process.poll() is None:
                process.kill()
            process.wait()
            raise
        finally:
            if process.stdin and not process.stdin.closed:
                process.stdin.close()

    probe = json.loads(
        _run(
            [
                ffprobe,
                "-v",
                "error",
                "-count_frames",
                "-show_streams",
                "-show_format",
                "-of",
                "json",
                str(video_path),
            ]
        ).stdout
    )
    streams = probe.get("streams", [])
    video_streams = [
        stream for stream in streams if stream.get("codec_type") == "video"
    ]
    audio_streams = [
        stream for stream in streams if stream.get("codec_type") == "audio"
    ]
    if len(video_streams) != 1 or audio_streams:
        raise RuntimeError("Expected exactly one video stream and no audio")
    stream = video_streams[0]
    if (stream.get("width"), stream.get("height")) != size or int(
        stream.get("nb_read_frames", -1)
    ) != count:
        raise RuntimeError(
            "Decoded video dimensions or frame count differ from the requested output"
        )
    if stream.get("codec_name") != "h264" or stream.get("pix_fmt") != "yuv420p":
        raise RuntimeError("Unexpected video encoding")
    decoded_fps = Fraction(stream.get("avg_frame_rate", "0/1"))
    decoded_duration = float(stream.get("duration", probe["format"]["duration"]))
    if (
        decoded_fps != config.fps
        or abs(decoded_duration - count / config.fps) > 0.5 / config.fps
    ):
        raise RuntimeError(
            "Decoded video frame rate or duration differs from the requested output"
        )
    _run(
        [
            ffmpeg,
            "-v",
            "error",
            "-i",
            str(video_path),
            "-vf",
            f"select=eq(n\\,{count - 1})",
            "-vsync",
            "0",
            "-frames:v",
            "1",
            "-n",
            str(frame_path),
        ]
    )
    with Image.open(frame_path) as image:
        decoded = image.convert("RGB")
    difference = ImageChops.difference(decoded, expected)
    mean_error = sum(ImageStat.Stat(difference).mean) / 3
    histogram = difference.histogram()
    large_error_fraction = sum(
        sum(histogram[channel * 256 + 49 : (channel + 1) * 256]) for channel in range(3)
    ) / (size[0] * size[1] * 3)
    passed = mean_error <= 6.0 and large_error_fraction <= 0.02
    report = {
        "status": "passed" if passed else "failed",
        "kind": "silent-layer-build-demonstration",
        "description": "基于相同导出图层的顺序入场演示，不是设计软件操作录屏",
        "audio": False,
        "video": str(video_path),
        "final_frame": str(frame_path),
        "expected_final": str(expected_path),
        "report": str(report_path),
        "source_size": list(source_size),
        "resized_size": list(resized_size),
        "size": list(size),
        "scale": scale,
        "padding": "right/bottom edge, at most one pixel",
        "frames": count,
        "fps": config.fps,
        "duration": count / config.fps,
        "stack_order": list(layers),
        "source_outputs": source_outputs,
        "source_job_id": json.loads((job_dir / "job.json").read_text()).get("job_id")
        if (job_dir / "job.json").exists()
        else None,
        "config": config.model_dump(),
        "source_sha256": hashes,
        "video_sha256": _sha256(video_path),
        "verification": {
            "decoded_frames": int(stream["nb_read_frames"]),
            "decoded_fps": float(decoded_fps),
            "decoded_duration": decoded_duration,
            "raw_final_exact": True,
            "final_mean_absolute_error": mean_error,
            "final_channel_error_over_48_fraction": large_error_fraction,
            "limits": {
                "mean_absolute_error": 6.0,
                "channel_error_over_48_fraction": 0.02,
            },
        },
    }
    (run_dir / "timeline.json").write_text(
        json.dumps(
            dict(
                config=config.model_dump(),
                source_sha256=hashes,
                source_outputs=source_outputs,
            ),
            ensure_ascii=False,
            indent=2,
        )
    )
    report["verification_files"] = {
        name: _sha256(run_dir / name)
        for name in ["timeline.json", "expected-final.png", "final-frame.png"]
    }
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    if not passed:
        raise RuntimeError(
            f"Final decoded frame exceeds image error tolerance; see {report_path}"
        )
    return report


def _captions(image, config, time):
    active = [c.text for c in config.captions if c.start <= time < c.end]
    if not active:
        return image
    text = " / ".join(active)
    font_path = next(
        (
            p
            for p in [
                "/System/Library/Fonts/STHeiti Medium.ttc",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            ]
            if Path(p).exists()
        ),
        None,
    )
    size = max(14, round(image.width * 0.025))
    font = (
        ImageFont.truetype(font_path, size)
        if font_path
        else ImageFont.load_default(size=size)
    )
    draw = ImageDraw.Draw(image)
    while draw.textbbox((0, 0), text, font=font)[2] > image.width - 24 and size > 8:
        size -= 1
        font = (
            ImageFont.truetype(font_path, size)
            if font_path
            else ImageFont.load_default(size=size)
        )
    box = draw.textbbox((0, 0), text, font=font)
    if box[2] - box[0] > image.width - 24:
        raise ValueError("Caption too long for output width")
    w, h = box[2] - box[0], box[3] - box[1]
    x = (image.width - w) // 2
    y = image.height - h - 16
    draw.rounded_rectangle((x - 8, y - 8, x + w + 8, y + h + 8), 6, fill="#16213d")
    draw.text((x, y - box[1]), text, font=font, fill="white")
    return image
