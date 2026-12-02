"""Fixed-template macOS Photoshop adapter; no arbitrary script execution API.

The Photoshop DOM operations originate from the locally verified guava exercise.
Real Adobe execution is deliberately separate from the pure JSX compiler tests.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import platform
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path
from typing import Any
from PIL import Image


_BUNDLE_ID = "com.adobe.Photoshop"
_GROUPS = ("background", "subjects", "title", "typography")
_LOCK_DIR = (
    Path(tempfile.gettempdir())
    / f"conversation-skills-mcp-{os.getuid() if hasattr(os, 'getuid') else 'user'}"
)


def probe() -> dict[str, Any]:
    """Check installation without launching Photoshop or opening documents."""
    applications = sorted(
        Path("/Applications").glob("Adobe Photoshop*/Adobe Photoshop*.app")
    )
    supported = platform.system() == "Darwin"
    osascript = shutil.which("osascript")
    pending = _LOCK_DIR / "photoshop-uncertain.json"
    return {
        "status": "recovery_required"
        if pending.exists()
        else (
            "available" if supported and osascript and applications else "unavailable"
        ),
        "platform": platform.system(),
        "applications": [str(p) for p in applications],
        "osascript": osascript,
        "live_verified": False,
        "pending_native_run": pending.exists(),
        "pending_marker": str(pending) if pending.exists() else None,
    }


def _apple_quote(value: str) -> str:
    # AppleScript literals, not shell quoting. subprocess always receives argv.
    return (
        '"'
        + value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        + '"'
    )


def _run_script_file(path: Path, timeout: int) -> subprocess.CompletedProcess[str]:
    source = (
        f"set jsSource to read (POSIX file {_apple_quote(str(path))}) as «class utf8»\n"
        f"with timeout of {timeout} seconds\n"
        f"tell application id {_apple_quote(_BUNDLE_ID)}\n"
        "do javascript jsSource\nend tell\nend timeout\n"
    )
    return subprocess.run(
        ["osascript", "-"],
        input=source,
        text=True,
        capture_output=True,
        timeout=timeout + 10,
        check=False,
    )


def live_probe() -> dict[str, Any]:
    """Read version and document names only if Photoshop is already running."""
    availability = probe()
    if availability["status"] != "available":
        return availability
    check = subprocess.run(
        ["osascript", "-e", f"application id {_apple_quote(_BUNDLE_ID)} is running"],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    if check.returncode or check.stdout.strip() != "true":
        return {**availability, "running": False}
    code = (
        _JSON_ENCODER
        + "\nvar ds=[];for(var i=0;i<app.documents.length;i++){ds.push({name:app.documents[i].name,saved:app.documents[i].saved});}encodeJSON({version:app.version,documents:ds});"
    )
    with tempfile.TemporaryDirectory(prefix="creative-ps-probe-") as folder:
        path = Path(folder) / "probe.jsx"
        path.write_text(code, encoding="ascii")
        result = _run_script_file(path, 20)
    if result.returncode:
        return {**availability, "status": "error", "error": result.stderr.strip()}
    try:
        return {
            **availability,
            "running": True,
            "live_verified": True,
            **json.loads(result.stdout),
        }
    except json.JSONDecodeError:
        return {
            **availability,
            "status": "error",
            "error": "Photoshop returned invalid probe data.",
        }


def inspect_environment(live: bool = False) -> dict[str, Any]:
    return live_probe() if live else probe()


def _number(value: Any, name: str, low: float, high: float) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or not low <= value <= high
    ):
        raise ValueError(f"{name} must be a finite number in [{low}, {high}].")
    return value


def _color(value: Any) -> str:
    if not isinstance(value, str) or len(value) != 7 or value[0] != "#":
        raise ValueError("Colors must be #RRGGBB.")
    try:
        int(value[1:], 16)
    except ValueError as exc:
        raise ValueError("Colors must be #RRGGBB.") from exc
    return value


def _png_size(path: Path) -> tuple[int, int]:
    with path.open("rb") as file:
        head = file.read(24)
    if len(head) != 24 or head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
        raise ValueError(f"Expected a genuine PNG: {path.name}")
    return struct.unpack(">II", head[16:24])


def _validated_spec(spec: dict[str, Any]) -> dict[str, Any]:
    # Round trip also rejects non-JSON objects, NaN and Infinity.
    data = json.loads(json.dumps(spec, ensure_ascii=True, allow_nan=False))
    for dimension in ("width", "height"):
        value = _number(data.get(dimension), dimension, 1, 16384)
        if not isinstance(value, int):
            raise ValueError("Canvas dimensions must be integers.")
    _color(data.get("background"))
    if not isinstance(data.get("paper_noise", False), bool):
        raise ValueError("paper_noise must be a boolean.")
    assets, texts = data.get("assets", []), data.get("texts", [])
    if (
        not isinstance(assets, list)
        or not isinstance(texts, list)
        or len(assets) > 100
        or len(texts) > 100
    ):
        raise ValueError("assets and texts must be lists of at most 100 items each.")
    seen: set[str] = set()
    for item in assets + texts:
        item_id = item.get("id")
        if (
            not isinstance(item_id, str)
            or not item_id
            or item_id in seen
            or len(item_id) > 120
        ):
            raise ValueError(
                "Every asset/text needs a unique nonempty ID (max 120 characters)."
            )
        seen.add(item_id)
        for key in ("x", "y"):
            _number(item.get(key), key, -32768, 32768)
    for item in assets:
        clips = item.get("clip_layers", [])
        if (
            not isinstance(clips, list)
            or len(clips) > 3
            or (clips and item.get("material"))
        ):
            raise ValueError("Invalid ordinary clip layer list")
        for clip in clips:
            from .models import ClippedLayer

            ClippedLayer.model_validate({k: v for k, v in clip.items() if k != "path"})
            if clip["id"] in seen:
                raise ValueError("Duplicate clip layer ID")
            seen.add(clip["id"])
            clip_path = Path(clip["path"])
            if not clip_path.is_absolute() or not clip_path.is_file():
                raise ValueError("Clip path must be an existing absolute image")
            with Image.open(clip_path) as image:
                if image.format not in ("PNG", "JPEG"):
                    raise ValueError("Invalid clip image format")
                image.verify()
        if item.get("mask") is not None:
            from .models import PolygonMask

            mask = PolygonMask.model_validate(item["mask"])
            if item.get("material") or any(
                x > data["width"] or y > data["height"] for x, y in mask.points
            ):
                raise ValueError("Unsupported mask/material or mask canvas bounds")
            item["mask"] = mask.model_dump(mode="json")
        path = Path(item["path"])
        if not path.is_absolute() or not path.is_file():
            raise ValueError("Asset paths must be absolute existing PNG/JPEG files.")
        with Image.open(path) as image:
            if image.format not in ("PNG", "JPEG"):
                raise ValueError("Assets must be genuine PNG/JPEG images")
            width, height = image.size
            image.verify()
        crop = item.get("crop")
        if crop is not None:
            if not isinstance(crop, list) or len(crop) != 4:
                raise ValueError("crop must be [left, top, right, bottom].")
            for coord in crop:
                _number(coord, "crop coordinate", 0, 16384)
            if not (
                0 <= crop[0] < crop[2] <= width and 0 <= crop[1] < crop[3] <= height
            ):
                raise ValueError("Crop is empty or outside the source PNG.")
        _number(item.get("width"), "asset width", 1, 32768)
        _number(item.setdefault("rotation", 0), "rotation", -360, 360)
        if item.get("group") not in ("subjects", "title"):
            raise ValueError("Asset group must be subjects or title.")
        item.setdefault("name", item["id"])
        if not isinstance(item["name"], str):
            raise ValueError("Asset name must be a string.")
        glow = item.get("inner_glow")
        if glow is not None:
            if not isinstance(glow, dict):
                raise ValueError("inner_glow must be an object.")
            _number(glow.get("size", 57), "glow size", 0, 250)
            _number(glow.get("noise", 50), "glow noise", 0, 100)
            _number(glow.get("opacity", 100), "glow opacity", 0, 100)
            item["inner_glow"] = {
                "size": glow.get("size", 57),
                "noise": glow.get("noise", 50),
                "opacity": glow.get("opacity", 100),
                "mode": glow.get("mode", "softLight"),
                "source": glow.get("source", "edge"),
                "color": glow.get("color", "#ffffff"),
            }
        for field in ["inner_glow", "outer_glow"]:
            value = item.get(field)
            if value:
                _color(value.get("color", "#ffffff"))
                for key in ["size", "noise", "opacity"]:
                    _number(
                        value[key], field + " " + key, 0, 250 if key == "size" else 100
                    )
                if value.get("mode", "softLight") not in (
                    "softLight",
                    "screen",
                ) or value.get("source", "edge") not in ("edge", "center"):
                    raise ValueError("Unsupported glow mode or source")
        if item.get("grain") is not None:
            _number(item["grain"].get("amount", 30), "grain amount", 0, 100)
            _number(item["grain"].get("opacity", 30), "grain opacity", 0, 100)
        if item.get("color_overlay") is not None:
            _color(item["color_overlay"])
        if item.get("material") is not None:
            from .models import Material

            item["material"] = Material.model_validate(item["material"]).model_dump(
                mode="json"
            )
            if any(
                item.get(k)
                for k in ("inner_glow", "outer_glow", "color_overlay", "grain")
            ):
                raise ValueError("Material stack cannot combine legacy effects")
    for item in texts:
        if (
            not isinstance(item.get("text"), str)
            or not isinstance(item.get("font"), str)
            or not item["font"]
        ):
            raise ValueError(
                "Text and font must be strings; use a real PostScript font name."
            )
        _number(item.get("size"), "text size", 1, 1296)
        _color(item.get("color"))
        if item.get("align", "left") not in ("left", "center", "right"):
            raise ValueError("Text alignment must be left, center or right.")
    data["assets"], data["texts"] = assets, texts
    return data


@contextlib.contextmanager
def _photoshop_lock():
    import fcntl  # Imported only on the supported macOS execution path.

    _LOCK_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (_LOCK_DIR / "photoshop.lock").open("a+") as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("Another native Photoshop job is running.") from exc
        try:
            yield
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def render_poster(
    spec: dict[str, Any], output_dir: Path, timeout: int = 180
) -> dict[str, Any]:
    """Create a new layered PSD; existing documents and output files are never replaced."""
    availability = probe()
    if availability["status"] != "available":
        return {"status": "unavailable", "environment": availability}
    output_dir = Path(output_dir).resolve()
    try:
        data = _validated_spec(spec)
    except (ValueError, TypeError, KeyError, OSError) as exc:
        return {"status": "error", "stage": "validation", "error": str(exc)}
    try:
        with _photoshop_lock():
            pending = _LOCK_DIR / "photoshop-uncertain.json"
            if pending.exists():
                return {
                    "status": "uncertain",
                    "error": "A previous native operation timed out. Inspect Photoshop and the pending report before clearing the marker; do not retry automatically.",
                    "pending_marker": str(pending),
                }
            if output_dir.exists() and any(output_dir.iterdir()):
                return {
                    "status": "error",
                    "stage": "validation",
                    "error": "Output directory must be new or empty.",
                }
            output_dir.mkdir(parents=True, exist_ok=True)
            (output_dir / "layers").mkdir()
            inputs = output_dir / ".native-inputs"
            inputs.mkdir()
            # Private copies ensure app.open cannot reuse a user's existing source document.
            for index, asset in enumerate(data["assets"]):
                source = Path(asset["path"])
                target = inputs / (f"asset-{index:03d}" + source.suffix)
                shutil.copyfile(source, target)
                asset["path"] = str(target)
                for ci, clip in enumerate(asset.get("clip_layers", [])):
                    source = Path(clip["path"])
                    target = inputs / (f"clip-{index:03d}-{ci:02d}" + source.suffix)
                    shutil.copyfile(source, target)
                    clip["path"] = str(target)
            from .textures import create

            seed = spec.get("texture_seed", 1729)
            if data.get("paper_noise"):
                data["paper_texture_path"] = create(
                    inputs / "paper.png",
                    data["width"],
                    data["height"],
                    seed,
                    "paper",
                    8,
                )
            for asset in data["assets"]:
                if asset.get("grain"):
                    asset["grain_texture_path"] = create(
                        inputs / (asset["id"] + "-grain.png"),
                        data["width"],
                        data["height"],
                        seed,
                        asset["id"],
                        asset["grain"]["amount"],
                    )
            from .textures import spray

            for asset in data["assets"]:
                finish = (
                    asset.get("material", {}).get("native_finish")
                    if asset.get("material")
                    else None
                )
                if finish:
                    finish["grain_path"] = create(
                        inputs / (asset["id"] + "-finish-grain.png"),
                        data["width"],
                        data["height"],
                        finish["seed"],
                        asset["id"],
                        finish["grain"]["amount"],
                    )
                    finish["spray_path"] = spray(
                        inputs / (asset["id"] + "-finish-spray.png"),
                        data["width"],
                        data["height"],
                        finish["seed"],
                    )
            script = output_dir / "render.jsx"
            script.write_text(_build_jsx(data, output_dir), encoding="ascii")
            from .execution import dispatch, acknowledge

            receipt = dispatch(pending, output_dir, "output_dir")
            try:
                result = _run_script_file(script, timeout)
            except subprocess.TimeoutExpired:
                pending.write_text(
                    json.dumps(
                        {
                            **receipt,
                            "output_dir": str(output_dir),
                            "reason": "osascript timeout; Photoshop may still be running",
                        }
                    ),
                    encoding="utf-8",
                )
                return {
                    "status": "uncertain",
                    "error": "Native execution timed out; no automatic retry was attempted.",
                    "output_dir": str(output_dir),
                    "pending_marker": str(pending),
                }
            (output_dir / "native-stdout.txt").write_text(
                result.stdout, encoding="utf-8"
            )
            (output_dir / "native-stderr.txt").write_text(
                result.stderr, encoding="utf-8"
            )
            if result.returncode and (
                "-1712" in result.stderr or "timed out" in result.stderr.lower()
            ):
                pending.write_text(
                    json.dumps(
                        {
                            **receipt,
                            "output_dir": str(output_dir),
                            "reason": result.stderr.strip(),
                        }
                    ),
                    encoding="utf-8",
                )
                return {
                    "status": "uncertain",
                    "error": "Adobe event timed out; inspect partial output before another native operation.",
                    "output_dir": str(output_dir),
                    "pending_marker": str(pending),
                }
            acknowledged = acknowledge(pending, output_dir, receipt)
            if not acknowledged:
                return {
                    "status": "uncertain",
                    "error": "Native report missing; dispatch guard retained",
                    "output_dir": str(output_dir),
                }
            report_path = output_dir / "native-report.json"
            if result.returncode or not report_path.is_file():
                return {
                    "status": "error",
                    "error": result.stderr.strip()
                    or "Photoshop did not write a native verification report.",
                    "output_dir": str(output_dir),
                }
            report = json.loads(report_path.read_text(encoding="utf-8-sig"))
            if report.get("status") != "success" or report.get("reopened") is not True:
                return {
                    "status": "error",
                    "report": report,
                    "output_dir": str(output_dir),
                }
            expected = [output_dir / "poster.psd", output_dir / "poster.png"] + [
                output_dir / "layers" / f"{group}.png" for group in _GROUPS
            ]
            for path in expected:
                if not path.is_file():
                    raise ValueError(f"Missing native output: {path.name}")
                if path.suffix == ".png" and _png_size(path) != (
                    data["width"],
                    data["height"],
                ):
                    raise ValueError(f"Wrong exported canvas: {path.name}")
            if any(a.get("material") for a in data["assets"]):
                for name in ["transparent.png", "silhouette-check.png"] + [
                    "glyphs/" + a["id"] + ".png"
                    for a in data["assets"]
                    if a.get("material")
                ]:
                    if _png_size(output_dir / name) != (data["width"], data["height"]):
                        raise ValueError("Wrong material export: " + name)
            with expected[0].open("rb") as file:
                if file.read(4) != b"8BPS":
                    raise ValueError("Photoshop did not produce a genuine PSD.")
            if spec.get("checks"):
                from .poster_checks import verify as verify_poster_checks

                verify_poster_checks(output_dir, spec, write=True)
            shutil.rmtree(inputs)
            return {
                "status": "success",
                "output_dir": str(output_dir),
                "psd": str(expected[0]),
                "preview": str(expected[1]),
                "layers": {g: str(output_dir / "layers" / f"{g}.png") for g in _GROUPS},
                "native_report": str(report_path),
                "report": report,
            }
    except RuntimeError as exc:
        return {"status": "busy", "error": str(exc)}
    except (OSError, ValueError, KeyError) as exc:
        return {"status": "error", "error": str(exc), "output_dir": str(output_dir)}


_JSON_ENCODER = r"""
function encodeJSON(value){
 if(value===null)return 'null';
 if(typeof value==='string')return '"'+value.replace(/[\\"\u0000-\u001f]/g,function(ch){var n=ch.charCodeAt(0).toString(16);return '\\u'+('0000'+n).slice(-4);})+'"';
 if(typeof value==='number'||typeof value==='boolean')return String(value);
 var parts=[],i;
 if(value instanceof Array){for(i=0;i<value.length;i++)parts.push(encodeJSON(value[i]));return '['+parts.join(',')+']';}
 for(i in value)if(value.hasOwnProperty(i))parts.push(encodeJSON(i)+':'+encodeJSON(value[i]));
 return '{'+parts.join(',')+'}';
}
"""


def _build_jsx(spec: dict[str, Any], output_dir: Path) -> str:
    """Compile data into a fixed script; all external values are JSON string literals."""
    return (
        "#target photoshop\n(function(){\n"
        + _JSON_ENCODER
        + "\nvar cfg="
        + json.dumps(spec, ensure_ascii=True, allow_nan=False)
        + ";\n"
        + "var root="
        + json.dumps(str(output_dir), ensure_ascii=True)
        + ";\n"
        + _RENDER_TEMPLATE
        + "\n})();\n"
    )


_RENDER_TEMPLATE = r"""
var oldDialogs=app.displayDialogs,oldUnits=app.preferences.rulerUnits,original=null,owned=[],poster=null;
if(app.documents.length)original=app.activeDocument;
var result={status:'error',stage:'initializing'},groups={},assetLayers=[];
function c(x){return charIDToTypeID(x);}function s(x){return stringIDToTypeID(x);}
function own(d){owned.push(d);return d;}
function color(hex){var v=new SolidColor();v.rgb.hexValue=hex.replace('#','');return v;}
function progress(stage,completed,total){var f=new File(root+'/native-progress.json');f.encoding='UTF-8';if(!f.open('w'))throw Error('Cannot write native progress');f.write(encodeJSON({stage:stage,at_ms:new Date().getTime(),completed:completed||0,total:total||null}));f.close();}
function writeReport(){var f=new File(root+'/native-report.json');f.encoding='UTF8';if(!f.open('w'))throw new Error('Cannot write native report');f.write(encodeJSON(result));f.close();}
function rect(d,b){d.selection.select([[b[0],b[1]],[b[2],b[1]],[b[2],b[3]],[b[0],b[3]]]);}
function bounds(l){return [l.bounds[0].as('px'),l.bounds[1].as('px'),l.bounds[2].as('px'),l.bounds[3].as('px')];}
function group(parent,name){app.activeDocument=poster;var g=parent.layerSets.add();g.name=name;return g;}
function png(d,path){app.activeDocument=d;var o=new PNGSaveOptions();o.interlaced=false;d.saveAs(new File(root+path),o,true,Extension.LOWERCASE);}
function textureLayer(path,parent,name){var src=own(app.open(new File(path)));src.selection.selectAll();src.selection.copy();src.close(SaveOptions.DONOTSAVECHANGES);app.activeDocument=poster;var l=poster.paste();l.move(parent,ElementPlacement.PLACEATBEGINNING);l.name=name;return l;}
function hueLayer(q){
 var desc=new ActionDescriptor(),ref=new ActionReference();ref.putClass(c('AdjL'));desc.putReference(c('null'),ref);
 var using=new ActionDescriptor(),type=new ActionDescriptor(),adjustments=new ActionList(),values=new ActionDescriptor();
 type.putEnumerated(s('presetKind'),s('presetKindType'),s('presetKindCustom'));type.putBoolean(c('Clrz'),false);
 values.putInteger(c('H   '),q.hue);values.putInteger(c('Strt'),q.saturation);values.putInteger(c('Lght'),q.lightness);
 adjustments.putObject(c('Hst2'),values);type.putList(c('Adjs'),adjustments);using.putObject(c('Type'),c('HStr'),type);desc.putObject(c('Usng'),c('AdjL'),using);
 executeAction(c('Mk  '),desc,DialogModes.NO);var layer=poster.activeLayer;layer.name='Editable Hue Saturation';if(!layer.grouped)layer.grouped=true;return layer;
}
function material(g,base,q){
 base.name='Complete silhouette - recolorable';poster.activeLayer=base;
 var surface=base.duplicate(g,ElementPlacement.PLACEATBEGINNING);poster.activeLayer=surface;
 surface=poster.activeLayer;surface.name='Reference-matched material - smart object';surface.grouped=true;
 poster.activeLayer=base;base.rasterize(RasterizeType.ENTIRELAYER);poster.selection.selectAll();poster.selection.fill(color(q.base_color),ColorBlendMode.NORMAL,100,true);poster.selection.deselect();
 if(q.native_finish){
  var f=q.native_finish;surface.visible=false;surface.move(base,ElementPlacement.PLACEAFTER);if(surface.grouped)surface.grouped=false;if(base.grouped)base.grouped=false;
  var shadow=base.duplicate(g,ElementPlacement.PLACEATBEGINNING);shadow.name='Independent shadow - native style';shadow.fillOpacity=0;poster.activeLayer=shadow;effects(shadow,{inner_glow:f.shadow});shadow.grouped=true;
  var highlight=base.duplicate(g,ElementPlacement.PLACEATBEGINNING);highlight.name='Independent highlight - native style';highlight.fillOpacity=0;poster.activeLayer=highlight;effects(highlight,{inner_glow:f.highlight});highlight.blendMode=BlendMode.SCREEN;highlight.grouped=true;
  var grains=textureLayer(f.grain_path,g,'Independent material grain - clipped');grains.blendMode=BlendMode.SOFTLIGHT;grains.opacity=f.grain.opacity;grains.grouped=true;
  var spray=textureLayer(f.spray_path,g,'Independent spray - clipped');spray.opacity=f.spray_opacity;spray.grouped=true;
  var decor=g.artLayers.add();decor.name='Independent decorations';var bb=bounds(base),cx=bb[2]-4,cy=bb[1]+4;rect(poster,[cx-2,cy-2,cx+2,cy+2]);poster.selection.fill(color('#d2fa42'));poster.selection.deselect();decor.opacity=60;
  poster.activeLayer=spray;
 }else poster.activeLayer=surface;
 hueLayer(q);
 if(q.native_finish){var clipNames=['Independent shadow - native style','Independent highlight - native style','Independent material grain - clipped','Independent spray - clipped','Editable Hue Saturation'];for(var ci=0;ci<clipNames.length;ci++){var cl=g.artLayers.getByName(clipNames[ci]);if(!cl.grouped)cl.grouped=true;}}
}
function effects(layer,asset){
 if(!asset.inner_glow&&!asset.outer_glow&&!asset.color_overlay)return;
 poster.activeLayer=layer;var fx=new ActionDescriptor();fx.putUnitDouble(c('Scl '),c('#Prc'),100);
 if(asset.inner_glow){var q=asset.inner_glow,ig=new ActionDescriptor();ig.putBoolean(c('enab'),true);ig.putBoolean(s('present'),true);ig.putBoolean(s('showInDialog'),true);ig.putEnumerated(c('Md  '),c('BlnM'),c(q.mode==='screen'?'Scrn':'SftL'));ig.putUnitDouble(c('Opct'),c('#Prc'),q.opacity);
 var rgb=new ActionDescriptor();var glowRGB=color(q.color||'#ffffff').rgb;rgb.putDouble(c('Rd  '),glowRGB.red);rgb.putDouble(c('Grn '),glowRGB.green);rgb.putDouble(c('Bl  '),glowRGB.blue);ig.putObject(c('Clr '),c('RGBC'),rgb);ig.putEnumerated(c('GlwT'),c('BETE'),c('SfBL'));ig.putUnitDouble(c('Ckmt'),c('#Prc'),0);ig.putUnitDouble(c('blur'),c('#Pxl'),q.size);ig.putUnitDouble(c('Nose'),c('#Prc'),q.noise);ig.putUnitDouble(c('ShdN'),c('#Prc'),0);ig.putBoolean(c('AntA'),false);ig.putUnitDouble(c('Inpr'),c('#Prc'),50);ig.putEnumerated(c('glwS'),c('IGSr'),c(q.source==='center'?'SrcC':'SrcE'));fx.putObject(c('IrGl'),c('IrGl'),ig);}
 if(asset.outer_glow){var h=asset.outer_glow,og=new ActionDescriptor();og.putBoolean(c('enab'),true);og.putBoolean(s('present'),true);og.putBoolean(s('showInDialog'),true);og.putEnumerated(c('Md  '),c('BlnM'),c('Scrn'));og.putUnitDouble(c('Opct'),c('#Prc'),h.opacity);var oc=new ActionDescriptor(),hc=color(h.color).rgb;oc.putDouble(c('Rd  '),hc.red);oc.putDouble(c('Grn '),hc.green);oc.putDouble(c('Bl  '),hc.blue);og.putObject(c('Clr '),c('RGBC'),oc);og.putEnumerated(c('GlwT'),c('BETE'),c('SfBL'));og.putUnitDouble(c('Ckmt'),c('#Prc'),0);og.putUnitDouble(c('blur'),c('#Pxl'),h.size);og.putUnitDouble(c('Nose'),c('#Prc'),h.noise);og.putUnitDouble(c('ShdN'),c('#Prc'),0);og.putUnitDouble(c('Inpr'),c('#Prc'),50);fx.putObject(c('OrGl'),c('OrGl'),og);}
 if(asset.color_overlay){var ov=new ActionDescriptor();ov.putBoolean(c('enab'),true);ov.putBoolean(s('present'),true);ov.putBoolean(s('showInDialog'),true);ov.putEnumerated(c('Md  '),c('BlnM'),c('Nrml'));ov.putUnitDouble(c('Opct'),c('#Prc'),100);var cl=new ActionDescriptor(),rgbc=color(asset.color_overlay).rgb;cl.putDouble(c('Rd  '),rgbc.red);cl.putDouble(c('Grn '),rgbc.green);cl.putDouble(c('Bl  '),rgbc.blue);ov.putObject(c('Clr '),c('RGBC'),cl);fx.putObject(c('SoFi'),c('SoFi'),ov);}
 var ref=new ActionReference();ref.putProperty(c('Prpr'),c('Lefx'));ref.putEnumerated(c('Lyr '),c('Ordn'),c('Trgt'));var ds=new ActionDescriptor();ds.putReference(c('null'),ref);ds.putObject(c('T   '),c('Lefx'),fx);executeAction(c('setd'),ds,DialogModes.NO);
}
function setMaskEnabled(target,enabled){poster.activeLayer=target;var r=new ActionReference();r.putEnumerated(c('Lyr '),c('Ordn'),c('Trgt'));var d=new ActionDescriptor(),v=new ActionDescriptor();d.putReference(c('null'),r);v.putBoolean(s('userMaskEnabled'),enabled);d.putObject(c('T   '),c('Lyr '),v);executeAction(c('setd'),d,DialogModes.NO);}
function polygonMask(target,points){poster.activeLayer=target;poster.selection.select(points);var d=new ActionDescriptor(),r=new ActionReference();d.putClass(s('new'),s('channel'));r.putEnumerated(s('channel'),s('channel'),s('mask'));d.putReference(s('at'),r);d.putEnumerated(s('using'),s('userMaskEnabled'),s('revealSelection'));executeAction(s('make'),d,DialogModes.NO);poster.selection.deselect();poster.activeChannels=poster.componentChannels;}
try{
 app.displayDialogs=DialogModes.NO;app.preferences.rulerUnits=Units.PIXELS;
 result.stage='fonts';var fonts={};for(var f=0;f<app.fonts.length;f++)fonts[app.fonts[f].postScriptName]=true;
 for(var t=0;t<cfg.texts.length;t++)if(!fonts[cfg.texts[t].font])throw new Error('Font unavailable: '+cfg.texts[t].font);
 progress('fonts_checked');result.stage='create';poster=own(app.documents.add(cfg.width,cfg.height,72,'Creative skills MCP',NewDocumentMode.RGB,DocumentFill.TRANSPARENT,1,BitsPerChannelType.EIGHT,'sRGB IEC61966-2.1'));var blank=poster.activeLayer;
 groups.background=group(poster,'background');var base=groups.background.artLayers.add();base.name='Complete background';rect(poster,[0,0,cfg.width,cfg.height]);poster.selection.fill(color(cfg.background));poster.selection.deselect();blank.remove();
 if(cfg.paper_noise){var grain=textureLayer(cfg.paper_texture_path,groups.background,'Independent paper grain - frozen');grain.blendMode=BlendMode.SOFTLIGHT;grain.opacity=34;}
 groups.subjects=group(poster,'subjects');groups.title=group(poster,'title');groups.typography=group(poster,'typography');
 // Isolate live-text compositing from the external backdrop so transparent
 // typography exports use the same pixels when recomposed over the background.
 groups.typography.blendMode=BlendMode.NORMAL;
 result.stage='assets';progress('document_created');
 for(var i=0;i<cfg.assets.length;i++){
  var a=cfg.assets[i],src=own(app.open(new File(a.path)));app.activeDocument=src;
  if(a.crop)rect(src,a.crop);else src.selection.selectAll();src.selection.copy();src.selection.deselect();
  app.activeDocument=poster;var g=group(groups[a.group],a.id);var l=poster.paste();l.name=a.name;l.move(g,ElementPlacement.PLACEATBEGINNING);poster.activeLayer=l;
  var b=bounds(l),w=b[2]-b[0];if(w<=0)throw new Error('Empty asset: '+a.id);
  if(a.material){executeAction(s('newPlacedLayer'),new ActionDescriptor(),DialogModes.NO);l=poster.activeLayer;}l.resize(a.width/w*100,a.width/w*100,AnchorPosition.MIDDLECENTER);if(a.rotation)l.rotate(a.rotation,AnchorPosition.MIDDLECENTER);b=bounds(l);l.translate(a.x-b[0],a.y-b[1]);if(a.material){material(g,l,a.material);var solid=g.artLayers.getByName('Complete silhouette - recolorable');for(var fit=0;fit<3;fit++){var sb=bounds(solid),sw=sb[2]-sb[0];if(sw<=0)throw Error('Empty material base');if(Math.abs(sw-a.width)<=1)break;g.resize(a.width/sw*100,a.width/sw*100,AnchorPosition.TOPLEFT);}var aligned=bounds(solid);g.translate(a.x-aligned[0],a.y-aligned[1]);aligned=bounds(solid);if(Math.abs(aligned[2]-aligned[0]-a.width)>1)throw Error('Material visible width mismatch');if(aligned[0]<-1||aligned[1]<-1||aligned[2]>cfg.width+1||aligned[3]>cfg.height+1)throw Error('Material would be clipped after sizing');}else effects(l,a);assetLayers.push(l);
  if(a.grain){var gl=textureLayer(a.grain_texture_path,g,'_independent_grain');gl.blendMode=BlendMode.SOFTLIGHT;gl.opacity=a.grain.opacity;gl.grouped=true;}
  for(var cl=0;cl<(a.clip_layers||[]).length;cl++){var cq=a.clip_layers[cl],cd=own(app.open(new File(cq.path)));app.activeDocument=cd;cd.selection.selectAll();cd.selection.copy();app.activeDocument=poster;var ca=poster.paste();ca.name='_wbb_clip_'+cq.id;ca.move(g,ElementPlacement.PLACEATBEGINNING);var cb=bounds(ca),cw=cb[2]-cb[0];if(cw<=0)throw Error('Empty clip layer');ca.resize(cq.width/cw*100,cq.width/cw*100,AnchorPosition.MIDDLECENTER);if(cq.rotation)ca.rotate(cq.rotation,AnchorPosition.MIDDLECENTER);cb=bounds(ca);ca.translate(cq.x-cb[0],cq.y-cb[1]);ca.opacity=cq.opacity;ca.blendMode=cq.blend==='multiply'?BlendMode.MULTIPLY:(cq.blend==='screen'?BlendMode.SCREEN:(cq.blend==='softLight'?BlendMode.SOFTLIGHT:BlendMode.NORMAL));ca.grouped=true;cd.close(SaveOptions.DONOTSAVECHANGES);}
  if(a.mask)polygonMask(g,a.mask.points);
  src.close(SaveOptions.DONOTSAVECHANGES);progress('asset_placed',i+1,cfg.assets.length);
 }
 result.stage='typography';app.activeDocument=poster;
 for(var j=0;j<cfg.texts.length;j++){var tx=cfg.texts[j],tl=groups.typography.artLayers.add();tl.kind=LayerKind.TEXT;tl.name=tx.id;var ti=tl.textItem;ti.contents=tx.text;ti.font=tx.font;ti.size=tx.size;ti.color=color(tx.color);ti.position=[tx.x,tx.y];ti.justification=tx.align==='center'?Justification.CENTER:(tx.align==='right'?Justification.RIGHT:Justification.LEFT);}
 result.stage='save';var psd=new File(root+'/poster.psd');var save=new PhotoshopSaveOptions();save.layers=true;save.embedColorProfile=true;save.alphaChannels=true;save.maximizeCompatibility=true;poster.saveAs(psd,save,false,Extension.LOWERCASE);progress('source_saved');png(poster,'/poster.png');
 function exportComposites(){var names=['background','subjects','title','typography'];
 for(var k=0;k<names.length;k++){for(var n=0;n<names.length;n++)groups[names[n]].visible=n===k;png(poster,'/layers/'+names[k]+'.png');}
 for(var z=0;z<names.length;z++)groups[names[z]].visible=true;
 var objDir=new Folder(root+'/objects');if(!objDir.exists)objDir.create();groups.background.visible=false;groups.typography.visible=false;
 for(var oi=0;oi<cfg.assets.length;oi++){
  for(var oj=0;oj<cfg.assets.length;oj++)groups[cfg.assets[oj].group].layerSets.getByName(cfg.assets[oj].id).visible=oi===oj;
  png(poster,'/objects/'+cfg.assets[oi].id+'.png');
 }
 for(var oj=0;oj<cfg.assets.length;oj++)groups[cfg.assets[oj].group].layerSets.getByName(cfg.assets[oj].id).visible=true;
 groups.subjects.visible=false;groups.title.visible=false;groups.typography.visible=true;
 for(var tii=0;tii<cfg.texts.length;tii++){
  for(var tjj=0;tjj<cfg.texts.length;tjj++)groups.typography.artLayers.getByName(cfg.texts[tjj].id).visible=tii===tjj;
  png(poster,'/objects/'+cfg.texts[tii].id+'.png');
 }
 for(var tjj=0;tjj<cfg.texts.length;tjj++)groups.typography.artLayers.getByName(cfg.texts[tjj].id).visible=true;
 groups.subjects.visible=true;groups.title.visible=true;groups.background.visible=true;}
 exportComposites();
 var materials=[];for(var mi=0;mi<cfg.assets.length;mi++)if(cfg.assets[mi].material)materials.push(cfg.assets[mi]);
 if(materials.length){
  groups.background.visible=false;png(poster,'/transparent.png');groups.typography.visible=false;var glyphDir=new Folder(root+'/glyphs');if(!glyphDir.exists)glyphDir.create();
  for(var gi=0;gi<materials.length;gi++){for(var hide=0;hide<cfg.assets.length;hide++)groups[cfg.assets[hide].group].layerSets.getByName(cfg.assets[hide].id).visible=cfg.assets[hide].id===materials[gi].id;png(poster,'/glyphs/'+materials[gi].id+'.png');}
  for(var show=0;show<cfg.assets.length;show++)groups[cfg.assets[show].group].layerSets.getByName(cfg.assets[show].id).visible=true;
  groups.background.visible=true;groups.typography.visible=true;
  for(var si=0;si<materials.length;si++){var layers=groups[materials[si].group].layerSets.getByName(materials[si].id).artLayers;for(var sl=0;sl<layers.length;sl++)layers[sl].visible=layers[sl].name==='Complete silhouette - recolorable';}
  png(poster,'/silhouette-check.png');
 }
 progress('previews_exported');
 // The saved PSD predates visibility-only export changes; reopen that exact file.
 poster.close(SaveOptions.DONOTSAVECHANGES);poster=own(app.open(psd));app.activeDocument=poster;
 result.stage='verify-reopened';progress('source_reopened');
 // Reopening can defer live-text raster cache updates until the first visibility
 // operation. Stabilize every text before mask/clip baselines, then export all
 // composites from that same reopened state (not the pre-reopen text caches).
 var reopenedNames=['background','subjects','title','typography'];for(var rg=0;rg<reopenedNames.length;rg++)groups[reopenedNames[rg]]=poster.layerSets.getByName(reopenedNames[rg]);
 for(var rw=0;rw<cfg.texts.length;rw++){var rt=groups.typography.artLayers.getByName(cfg.texts[rw].id),rp=rt.textItem.position,rx=rp[0].as('px'),ry=rp[1].as('px');rt.translate(17,-9);rt.textItem.position=[rx,ry];app.refresh();}
 png(poster,'/poster.png');exportComposites();
 if(materials.length){groups.background.visible=false;png(poster,'/transparent.png');groups.background.visible=true;}
 if(poster.width.as('px')!==cfg.width||poster.height.as('px')!==cfg.height)throw new Error('Reopened canvas mismatch');
 if(poster.layerSets.length!==4)throw new Error('Reopened group count mismatch');
 var assetCount=poster.layerSets.getByName('subjects').layerSets.length+poster.layerSets.getByName('title').layerSets.length;
 if(assetCount!==cfg.assets.length)throw new Error('Reopened asset count mismatch');
 var textCount=poster.layerSets.getByName('typography').artLayers.length;if(textCount!==cfg.texts.length)throw new Error('Reopened text count mismatch');
 if(groups.typography.blendMode!==BlendMode.NORMAL)throw Error('Typography group isolation lost');
 var bb=bounds(poster.layerSets.getByName('background').artLayers.getByName('Complete background'));
 if(bb[0]!==0||bb[1]!==0||bb[2]!==cfg.width||bb[3]!==cfg.height)throw new Error('Incomplete background');
 var checked=[];
 for(var v=0;v<cfg.assets.length;v++){var asset=cfg.assets[v],glyphGroup=poster.layerSets.getByName(asset.group).layerSets.getByName(asset.id),layer=glyphGroup.artLayers.getByName(asset.material?'Complete silhouette - recolorable':asset.name);poster.activeLayer=layer;
  var item={id:asset.id,group:asset.group,bounds:bounds(layer),kind:'raster'};
  if(asset.material){
   var surf=glyphGroup.artLayers.getByName('Reference-matched material - smart object'),hue=glyphGroup.artLayers.getByName('Editable Hue Saturation');
   if(glyphGroup.artLayers.length!==(asset.material.native_finish?8:3)||surf.kind!==LayerKind.SMARTOBJECT||(!asset.material.native_finish&&!surf.grouped)||hue.kind!==LayerKind.HUESATURATION||!hue.grouped)throw Error('Invalid material stack: '+asset.id+' layers='+glyphGroup.artLayers.length+' surfKind='+surf.kind+' surfClip='+surf.grouped+' hueKind='+hue.kind+' hueClip='+hue.grouped);
   poster.activeLayer=hue;var hr=new ActionReference();hr.putEnumerated(c('Lyr '),c('Ordn'),c('Trgt'));var hd=executeActionGet(hr).getList(s('adjustment')).getObjectValue(0);
   var actualHue={hue:0,saturation:0,lightness:0};if(hd.hasKey(s('adjustment'))){var master=hd.getList(s('adjustment')).getObjectValue(0);actualHue={hue:master.getInteger(s('hue')),saturation:master.getInteger(s('saturation')),lightness:master.getInteger(s('lightness'))};}
   if(actualHue.hue!==asset.material.hue||actualHue.saturation!==asset.material.saturation||actualHue.lightness!==asset.material.lightness)throw Error('Hue adjustment mismatch: '+asset.id);
   if(asset.material.native_finish){
    var names=['Independent shadow - native style','Independent highlight - native style','Independent material grain - clipped','Independent spray - clipped','Independent decorations'];
    for(var ni=0;ni<names.length;ni++){var testLayer=glyphGroup.artLayers.getByName(names[ni]);if(ni<4&&!testLayer.grouped)throw Error('Native effect clip lost: '+names[ni]);testLayer.visible=false;if(layer.visible!==true)throw Error('Base lost when native effect hidden');testLayer.visible=true;}
    var light=glyphGroup.artLayers.getByName('Independent highlight - native style');poster.activeLayer=light;var lr=new ActionReference();lr.putEnumerated(c('Lyr '),c('Ordn'),c('Trgt'));var glow=executeActionGet(lr).getObjectValue(c('Lefx')).getObjectValue(c('IrGl'));if(Math.abs(glow.getUnitDoubleValue(c('blur'))-asset.material.native_finish.highlight.size)>.01)throw Error('Native highlight size mismatch');
    var stack=[];for(var st=0;st<glyphGroup.artLayers.length;st++){var ll=glyphGroup.artLayers[st];stack.push({name:ll.name,visible:ll.visible,clipped:ll.grouped,fill:ll.fillOpacity,opacity:ll.opacity});}item.native_finish={stack:stack,separate_layers:names,native_highlight_size:glow.getUnitDoubleValue(c('blur')),base_preserved:true,texture_masks:'clipping chain',source_material_hidden:!surf.visible};
   }
   var beforeMove=bounds(glyphGroup);glyphGroup.translate(17,-9);glyphGroup.translate(-17,9);var afterMove=bounds(glyphGroup);for(var bp=0;bp<4;bp++)if(Math.abs(beforeMove[bp]-afterMove[bp])>.1)throw Error('Independent movement failed');
   poster.activeLayer=surf;executeAction(s('placedLayerEditContents'),new ActionDescriptor(),DialogModes.NO);var content=own(app.activeDocument),contentSize=[content.width.as('px'),content.height.as('px')];content.close(SaveOptions.DONOTSAVECHANGES);app.activeDocument=poster;item.material={original_content_size:contentSize,smart_object:true,clipped:surf.grouped,hue:actualHue,complete_base:true,movement_verified:true};
  }
  if(asset.inner_glow||asset.outer_glow||asset.color_overlay){var r=new ActionReference();r.putEnumerated(c('Lyr '),c('Ordn'),c('Trgt'));var e=executeActionGet(r).getObjectValue(c('Lefx'));
   if(asset.inner_glow){var ig=e.getObjectValue(c('IrGl'));item.inner_glow={noise:ig.getUnitDoubleValue(c('Nose')),size:ig.getUnitDoubleValue(c('blur')),opacity:ig.getUnitDoubleValue(c('Opct')),mode:typeIDToStringID(ig.getEnumerationValue(c('Md  '))),source:typeIDToStringID(ig.getEnumerationValue(c('glwS')))};var actual=item.inner_glow;if(Math.abs(actual.noise-asset.inner_glow.noise)>0.01||Math.abs(actual.size-asset.inner_glow.size)>0.01||Math.abs(actual.opacity-asset.inner_glow.opacity)>0.01||actual.mode!==(asset.inner_glow.mode||'softLight')||actual.source!==(asset.inner_glow.source==='center'?'centerGlow':'edgeGlow'))throw new Error('Reopened effect mismatch: '+asset.id);}
   if(asset.outer_glow){var go=e.getObjectValue(c('OrGl'));item.outer_glow={size:go.getUnitDoubleValue(c('blur')),noise:go.getUnitDoubleValue(c('Nose')),opacity:go.getUnitDoubleValue(c('Opct'))};if(Math.abs(item.outer_glow.size-asset.outer_glow.size)>.01||Math.abs(item.outer_glow.noise-asset.outer_glow.noise)>.01||Math.abs(item.outer_glow.opacity-asset.outer_glow.opacity)>.01)throw Error('Outer glow mismatch');}
   if(asset.color_overlay){if(!e.hasKey(c('SoFi')))throw new Error('Missing color overlay: '+asset.id);item.color_overlay=asset.color_overlay;}
  }if(asset.grain){var grainCheck=poster.layerSets.getByName(asset.group).layerSets.getByName(asset.id).artLayers.getByName('_independent_grain');if(!grainCheck.grouped||Math.abs(grainCheck.opacity-Math.round(asset.grain.opacity*255/100)*100/255)>.001)throw new Error('Independent grain layer mismatch');item.independent_grain={clipped:grainCheck.grouped,opacity:grainCheck.opacity};}
  if(asset.mask){poster.activeLayer=glyphGroup;var mr=new ActionReference();mr.putEnumerated(c('Lyr '),c('Ordn'),c('Trgt'));var md=executeActionGet(mr);if(!md.hasKey(s('hasUserMask'))||!md.getBoolean(s('hasUserMask'))||!md.getBoolean(s('userMaskEnabled')))throw Error('Native group mask missing after reopen');if(!md.hasKey(s('userMaskLinked'))||!md.getBoolean(s('userMaskLinked')))throw Error('Native group mask not linked');var mf=new Folder(root+'/mask-checks');if(!mf.exists)mf.create();app.refresh();png(poster,'/mask-checks/'+asset.id+'-enabled.png');setMaskEnabled(glyphGroup,false);png(poster,'/mask-checks/'+asset.id+'-disabled.png');setMaskEnabled(glyphGroup,true);png(poster,'/mask-checks/'+asset.id+'-restored.png');item.mask={native_group_mask:true,enabled:true,linked:true,complete_base_retained:true};}
  if((asset.clip_layers||[]).length){
   var expectedLayers=1+asset.clip_layers.length+(asset.grain?1:0);if(glyphGroup.artLayers.length!==expectedLayers||glyphGroup.artLayers[expectedLayers-1].name!==asset.name||layer.grouped)throw Error('Clip base stack mismatch');
   item.clip_layers=[];var cf=new Folder(root+'/clip-checks');if(!cf.exists)cf.create();for(var ck=0;ck<asset.clip_layers.length;ck++){var cp=asset.clip_layers[ck],cl=glyphGroup.artLayers.getByName('_wbb_clip_'+cp.id);if(!cl.grouped||glyphGroup.artLayers[asset.clip_layers.length-1-ck].name!==cl.name)throw Error('Clip relation/order missing after reopen');if(Math.abs(cl.opacity-cp.opacity)>.5)throw Error('Clip opacity mismatch');var expectedBlend=cp.blend==='multiply'?BlendMode.MULTIPLY:(cp.blend==='screen'?BlendMode.SCREEN:(cp.blend==='softLight'?BlendMode.SOFTLIGHT:BlendMode.NORMAL));if(cl.blendMode!==expectedBlend)throw Error('Clip blend mismatch');if(!layer.visible)throw Error('Complete base hidden');app.refresh();png(poster,'/clip-checks/'+cp.id+'-enabled.png');cl.visible=false;png(poster,'/clip-checks/'+cp.id+'-hidden.png');cl.visible=true;png(poster,'/clip-checks/'+cp.id+'-restored.png');item.clip_layers.push({id:cp.id,clipped:true,opacity:cl.opacity,blend:cp.blend,base_visible:layer.visible,order_verified:true});}
  }
  checked.push(item);
 }
 var posterCheckRecords=[];
 if(cfg.checks){
  var qc=cfg.checks,checkDir=new Folder(root+'/poster-checks');if(!checkDir.exists)checkDir.create();
  function backgroundCheck(file){var states=[];for(var xi=0;xi<poster.layerSets.length;xi++){states.push(poster.layerSets[xi].visible);poster.layerSets[xi].visible=poster.layerSets[xi].name==='background';}png(poster,file);for(var xi=0;xi<states.length;xi++)poster.layerSets[xi].visible=states[xi];}
  function setEffects(layer,fx){poster.activeLayer=layer;var ref=new ActionReference();ref.putProperty(c('Prpr'),c('Lefx'));ref.putEnumerated(c('Lyr '),c('Ordn'),c('Trgt'));var desc=new ActionDescriptor();desc.putReference(c('null'),ref);desc.putObject(c('T   '),c('Lefx'),fx);executeAction(c('setd'),desc,DialogModes.NO);}
  // Stabilize live text raster caches before choosing the restoration baseline.
  for(var wi=0;wi<qc.object_ids.length;wi++){for(var wt=0;wt<cfg.texts.length;wt++)if(cfg.texts[wt].id===qc.object_ids[wi]){var warm=poster.layerSets.getByName('typography').artLayers.getByName(qc.object_ids[wi]),wp=warm.textItem.position,wx=wp[0].as('px'),wy=wp[1].as('px');warm.translate(qc.move_dx,qc.move_dy);warm.textItem.position=[wx,wy];app.refresh();}}
  backgroundCheck('/poster-checks/background-before.png');app.refresh();png(poster,'/poster-checks/full.png');png(poster,'/poster.png');
  for(var qi=0;qi<qc.object_ids.length;qi++){var id=qc.object_ids[qi],qa=null,target=null,art=null;for(var ai=0;ai<cfg.assets.length;ai++)if(cfg.assets[ai].id===id)qa=cfg.assets[ai];
   if(qa){target=poster.layerSets.getByName(qa.group).layerSets.getByName(id);art=target.artLayers.getByName(qa.name);}else target=poster.layerSets.getByName('typography').artLayers.getByName(id);
   var vis=target.visible;target.visible=false;png(poster,'/poster-checks/'+id+'-hidden.png');target.visible=vis;
   var savedTextPosition=null;if(!qa){var tp=target.textItem.position;savedTextPosition=[tp[0].as('px'),tp[1].as('px')];}
   target.translate(qc.move_dx,qc.move_dy);png(poster,'/poster-checks/'+id+'-moved.png');target.translate(-qc.move_dx,-qc.move_dy);if(savedTextPosition)target.textItem.position=savedTextPosition;app.refresh();png(poster,'/poster-checks/'+id+'-move-restored.png');
   var originalFx=null,grain=null,grainOpacity=0;
   if(qc.effects&&qa){poster.activeLayer=art;var rr=new ActionReference();rr.putEnumerated(c('Lyr '),c('Ordn'),c('Trgt'));var ld=executeActionGet(rr);if(ld.hasKey(c('Lefx'))){originalFx=ld.getObjectValue(c('Lefx'));var muted=new ActionDescriptor();muted.fromStream(originalFx.toStream());var keys=['IrGl','OrGl','SoFi'];for(var ki=0;ki<keys.length;ki++)if(muted.hasKey(c(keys[ki]))){var fx=muted.getObjectValue(c(keys[ki]));fx.putUnitDouble(c('Opct'),c('#Prc'),0);muted.putObject(c(keys[ki]),c(keys[ki]),fx);}setEffects(art,muted);}if(qa.grain){grain=target.artLayers.getByName('_independent_grain');grainOpacity=grain.opacity;grain.opacity=0;}}
   png(poster,'/poster-checks/'+id+'-no-effects.png');if(originalFx)setEffects(art,originalFx);if(grain)grain.opacity=grainOpacity;
   png(poster,'/poster-checks/'+id+'-restored.png');posterCheckRecords.push({object_id:id,kind:qa?'asset':'live_text'});
  }
  backgroundCheck('/poster-checks/background-after.png');
 }
 result={status:'success',stage:'verified',poster_checks:posterCheckRecords,photoshop_version:app.version,width:cfg.width,height:cfg.height,profile:poster.colorProfileName,group_count:poster.layerSets.length,asset_count:assetCount,text_count:textCount,background_bounds:bb,assets:checked,reopened:true,editability:{assets:'raster per asset',typography:'live text',effects:'native layer styles',background:'full canvas independent layers'}};
 writeReport();progress('native_verified');return 'SUCCESS';
}catch(error){result.status='error';result.error=String(error.message||error);result.line=error.line||0;try{writeReport();progress('native_failed');}catch(ignored){}return 'ERROR:'+result.error;}
finally{
 for(var cleanup=owned.length-1;cleanup>=0;cleanup--){try{owned[cleanup].close(SaveOptions.DONOTSAVECHANGES);}catch(alreadyClosed){}}
 if(original){try{app.activeDocument=original;}catch(noOriginal){}}
 app.displayDialogs=oldDialogs;app.preferences.rulerUnits=oldUnits;
}
"""
