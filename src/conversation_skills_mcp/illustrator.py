"""Typed Bezier geometry to native Illustrator; never runs client-supplied JSX."""

import contextlib
import json
import os
import platform
from pathlib import Path
import shutil
import subprocess
import tempfile

from .photoshop import _JSON_ENCODER, _apple_quote
from .vector_models import VectorScene

STATE = (
    Path(tempfile.gettempdir())
    / f"conversation-skills-mcp-{os.getuid() if hasattr(os, 'getuid') else 'user'}"
)


def probe():
    apps = list(Path("/Applications").glob("Adobe Illustrator*/Adobe Illustrator.app"))
    marker = STATE / "illustrator-uncertain.json"
    return {
        "status": "recovery_required"
        if marker.exists()
        else (
            "available"
            if platform.system() == "Darwin" and apps and shutil.which("osascript")
            else "unavailable"
        ),
        "applications": [str(p) for p in apps],
        "live_verified": False,
        "pending_marker": str(marker) if marker.exists() else None,
    }


def _run(path, timeout=180):
    script = f'set jsSource to read (POSIX file {_apple_quote(str(path))}) as «class utf8»\nwith timeout of {timeout} seconds\ntell application id "com.adobe.illustrator"\ndo javascript jsSource\nend tell\nend timeout\n'
    return subprocess.run(
        ["osascript", "-"],
        input=script,
        text=True,
        capture_output=True,
        timeout=timeout + 10,
        check=False,
    )


def live_probe():
    available = probe()
    if available["status"] != "available":
        return available
    running = subprocess.run(
        ["osascript", "-e", 'application id "com.adobe.illustrator" is running'],
        capture_output=True,
        text=True,
        timeout=15,
    )
    if running.stdout.strip() != "true":
        return {**available, "running": False}
    code = (
        _JSON_ENCODER
        + "\nvar a=[];for(var i=0;i<app.documents.length;i++){a.push({name:app.documents[i].name,saved:app.documents[i].saved});}encodeJSON({version:app.version,documents:a});"
    )
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "probe.jsx"
        path.write_text(code, encoding="ascii")
        r = _run(path, 30)
    if r.returncode:
        raise RuntimeError(r.stderr)
    return {**available, "running": True, "live_verified": True, **json.loads(r.stdout)}


@contextlib.contextmanager
def _lock():
    import fcntl

    STATE.mkdir(exist_ok=True, parents=True, mode=0o700)
    with (STATE / "illustrator.lock").open("a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Another Illustrator job is running") from None
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def build_script(scene: VectorScene, output: Path):
    return (
        "#target illustrator\n(function(){\n"
        + _JSON_ENCODER
        + "\nvar cfg="
        + json.dumps(scene.model_dump(mode="json"), ensure_ascii=True, allow_nan=False)
        + ";\nvar root="
        + json.dumps(str(output), ensure_ascii=True)
        + ";\n"
        + TEMPLATE
        + "\n})();"
    )


def render(scene: VectorScene, output: Path):
    scene = VectorScene.model_validate(scene.model_dump())
    env = probe()
    if env["status"] != "available":
        raise RuntimeError(json.dumps(env))
    with _lock():
        marker = STATE / "illustrator-uncertain.json"
        if marker.exists():
            raise RuntimeError(
                "Illustrator recovery required; inspect prior run before clearing marker"
            )
        output.mkdir(parents=True, exist_ok=False)
        script = output / "render.jsx"
        script.write_text(build_script(scene, output), encoding="ascii")
        from .execution import dispatch, acknowledge

        receipt = dispatch(marker, output, "output")
        try:
            r = _run(script)
        except subprocess.TimeoutExpired:
            marker.write_text(
                json.dumps(
                    {
                        **receipt,
                        "output": str(output),
                        "reason": "native timeout; Illustrator may still run",
                    }
                )
            )
            raise RuntimeError("Illustrator timeout; no automatic retry") from None
        (output / "native-stdout.txt").write_text(r.stdout)
        (output / "native-stderr.txt").write_text(r.stderr)
        if r.returncode:
            if "-1712" in r.stderr or "timed out" in r.stderr.lower():
                marker.write_text(
                    json.dumps({**receipt, "output": str(output), "reason": r.stderr})
                )
            raise RuntimeError(r.stderr)
        if not acknowledge(marker, output, receipt):
            raise RuntimeError("Native report missing; dispatch guard retained")
        report = json.loads(
            (output / "native-report.json").read_text(encoding="utf-8-sig")
        )
        if report["status"] != "success":
            raise RuntimeError(json.dumps(report, ensure_ascii=False))
        import pymupdf

        with pymupdf.open(output / "artwork.pdf") as pdf:
            if len(pdf) != 1:
                raise RuntimeError("Expected a single clean PDF page")
            page = pdf[0]
            if (
                abs(page.rect.width - scene.width) > 0.1
                or abs(page.rect.height - scene.height) > 0.1
            ):
                raise RuntimeError("PDF dimensions differ")
            images = page.get_images(full=True)
            if images:
                raise RuntimeError("Raster images found in strict-vector PDF")
            page.get_pixmap(matrix=pymupdf.Matrix(1, 1), alpha=True).save(
                output / "pdf-preview.png"
            )
            report["pdf"] = {
                "width": page.rect.width,
                "height": page.rect.height,
                "raster_images": len(images),
                "drawing_count": len(page.get_drawings()),
                "text": page.get_text(),
            }
        report["visual_review"] = "required; no automatic similarity score"
        (output / "native-report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2)
        )
        return report


TEMPLATE = r"""
var old=app.userInteractionLevel,original=null,doc=null,report={status:'error',stage:'start'};
if(app.documents.length)original=app.activeDocument;
app.userInteractionLevel=UserInteractionLevel.DONTDISPLAYALERTS;
function rgb(hex){var c=new RGBColor();c.red=parseInt(hex.substr(1,2),16);c.green=parseInt(hex.substr(3,2),16);c.blue=parseInt(hex.substr(5,2),16);return c;}
function xy(p){return [p[0],cfg.height-p[1]];}
function progress(stage,completed,total){var f=new File(root+'/native-progress.json');f.encoding='UTF-8';if(!f.open('w'))throw Error('Cannot write native progress');f.write(encodeJSON({stage:stage,at_ms:new Date().getTime(),completed:completed||0,total:total||null}));f.close();}
function writeReport(){var f=new File(root+'/native-report.json');f.encoding='UTF-8';if(!f.open('w'))throw Error('Cannot write report');f.write(encodeJSON(report));f.close();}
function makeFill(shape){
 if(!shape.gradient)return shape.fill?rgb(shape.fill):null;
 var spec=shape.gradient,g=doc.gradients.add();g.type=spec.kind==='radial'?GradientType.RADIAL:GradientType.LINEAR;
 while(g.gradientStops.length<spec.stops.length)g.gradientStops.add();
 for(var i=0;i<spec.stops.length;i++){g.gradientStops[i].rampPoint=spec.stops[i].offset;g.gradientStops[i].color=rgb(spec.stops[i].color);g.gradientStops[i].midPoint=50;g.gradientStops[i].opacity=100;}
 var c=new GradientColor();c.gradient=g;c.origin=xy(spec.origin);c.length=spec.length;c.angle=-spec.angle;return c;
}
function addContour(parent,contour,shape,fill){
 var path=parent.pathItems.add(),coords=[];path.name=shape.id;
 for(var i=0;i<contour.points.length;i++)coords.push(xy(contour.points[i].anchor));
 path.setEntirePath(coords);path.closed=contour.closed;path.evenodd=true;
 for(var j=0;j<contour.points.length;j++){var p=contour.points[j],q=path.pathPoints[j];q.anchor=xy(p.anchor);q.leftDirection=xy(p.left||p.anchor);q.rightDirection=xy(p.right||p.anchor);q.pointType=PointType.CORNER;}
 path.filled=!!fill;if(fill)path.fillColor=fill;path.stroked=!!shape.stroke;if(shape.stroke){path.strokeColor=rgb(shape.stroke);path.strokeWidth=shape.stroke_width;}path.opacity=shape.opacity;return path;
}
try{
 report.stage='fonts';for(var tf=0;tf<cfg.texts.length;tf++)app.textFonts.getByName(cfg.texts[tf].font);
 doc=app.documents.add(DocumentColorSpace.RGB,cfg.width,cfg.height);doc.activate();doc.artboards[0].artboardRect=[0,cfg.height,cfg.width,0];doc.rasterEffectSettings.resolution=300;
 progress('document_created');var bg=doc.layers[0];bg.name='background';
 if(cfg.background){var rect=bg.pathItems.rectangle(cfg.height,0,cfg.width,cfg.height);rect.name='complete-background';rect.stroked=false;rect.filled=true;rect.fillColor=rgb(cfg.background);}
 var objects=doc.layers.add();objects.name='objects';report.stage='geometry';
 var expectedPaths=cfg.background?1:0,expectedGradients=0,totalAnchors=0;
 for(var i=0;i<cfg.objects.length;i++){
  var o=cfg.objects[i],group=objects.groupItems.add();group.name=o.id;group.note=o.name;var roles={};
  for(var j=0;j<o.shapes.length;j++){
   var shape=o.shapes[j];if(!roles[shape.role]){roles[shape.role]=group.groupItems.add();roles[shape.role].name=shape.role;}
   var parent=roles[shape.role],fill=makeFill(shape);if(shape.paths.length>1){parent=parent.compoundPathItems.add();parent.name=shape.id;}
   for(var k=0;k<shape.paths.length;k++){addContour(parent,shape.paths[k],shape,fill);expectedPaths++;totalAnchors+=shape.paths[k].points.length;if(shape.gradient)expectedGradients++;}
  }
  progress('object_created',i+1,cfg.objects.length);
 }
 var typography=doc.layers.add();typography.name='typography';
 for(var t=0;t<cfg.texts.length;t++){var x=cfg.texts[t],text=typography.textFrames.add();text.name=x.id;text.contents=x.text;var ca=text.textRange.characterAttributes;ca.textFont=app.textFonts.getByName(x.font);ca.size=x.size;ca.fillColor=rgb(x.color);text.position=xy([x.x,x.y]);if(x.align==='center')text.translate(-text.width/2,0);if(x.align==='right')text.translate(-text.width,0);}
 report.stage='save';app.redraw();var ai=new File(root+'/artwork.ai'),opt=new IllustratorSaveOptions();opt.pdfCompatible=true;opt.compressed=true;opt.embedICCProfile=true;doc.saveAs(ai,opt);progress('source_saved');
 var png=new ExportOptionsPNG24();png.artBoardClipping=true;png.transparency=cfg.background===null;png.horizontalScale=100;png.verticalScale=100;doc.exportFile(new File(root+'/preview.png'),ExportType.PNG24,png);
 if(cfg.export_svg){var so=new ExportOptionsSVG();so.embedRasterImages=false;so.coordinatePrecision=4;doc.exportFile(new File(root+'/artwork.svg'),ExportType.SVG,so);}
 var pdf=new PDFSaveOptions();pdf.preserveEditability=false;pdf.trimMarks=false;pdf.registrationMarks=false;pdf.colorBars=false;pdf.pageInformation=false;pdf.bleedOffsetRect=[0,0,0,0];doc.saveAs(new File(root+'/artwork.pdf'),pdf);doc.close(SaveOptions.DONOTSAVECHANGES);doc=null;
 progress('previews_exported');report.stage='reopen';doc=app.open(ai);doc.activate();progress('source_reopened');
 if(doc.rasterItems.length||doc.placedItems.length)throw Error('Raster or linked artwork found after reopen');
 var art=doc.artboards[0].artboardRect;if(Math.abs(art[2]-art[0]-cfg.width)>.01||Math.abs(art[1]-art[3]-cfg.height)>.01)throw Error('Artboard dimensions mismatch');
 var layer=doc.layers.getByName('objects'),directCount=0;for(var gc=0;gc<layer.groupItems.length;gc++){if(layer.groupItems[gc].parent===layer)directCount++;}if(directCount!==cfg.objects.length)throw Error('Semantic group count mismatch: '+directCount);
 var movement=[],gradientPaths=0,paths=doc.pathItems.length;
 if(paths!==expectedPaths)throw Error('Reopened path count mismatch: '+paths+' != '+expectedPaths);
 for(var p=0;p<paths;p++){var item=doc.pathItems[p];if(item.filled&&item.fillColor.typename==='GradientColor'){if(item.fillColor.gradient.gradientStops.length<2)throw Error('Incomplete gradient');gradientPaths++;}}
 if(gradientPaths!==expectedGradients)throw Error('Reopened native gradients missing');
 for(var n=0;n<cfg.objects.length;n++){var g=layer.groupItems.getByName(cfg.objects[n].id),base=g.groupItems.getByName('base'),b=g.geometricBounds;g.translate(7,-5);var moved=g.geometricBounds;g.translate(-7,5);var restored=g.geometricBounds;if(Math.abs(moved[0]-b[0]-7)>.05||Math.abs(restored[0]-b[0])>.05)throw Error('Independent movement failed');for(var h=0;h<g.groupItems.length;h++){var sub=g.groupItems[h];if(sub.name!=='base'){sub.hidden=true;if(base.hidden)throw Error('Base hidden with effect');sub.hidden=false;}}movement.push(g.name);}
 if(doc.textFrames.length!==cfg.texts.length)throw Error('Live text count mismatch');
 report={status:'success',illustrator_version:app.version,reopened:true,width:cfg.width,height:cfg.height,semantic_groups:cfg.objects.length,path_count:paths,anchor_count:totalAnchors,gradient_paths:gradientPaths,live_text_count:doc.textFrames.length,raster_items:doc.rasterItems.length,placed_items:doc.placedItems.length,independent_movement:movement,complete_background:cfg.background!==null,editability:'native Bezier paths, compound paths, native gradients and live supporting text'};
 writeReport();progress('native_verified');return 'SUCCESS';
}catch(e){report.status='error';report.error=String(e.message||e);report.line=e.line||0;try{writeReport();progress('native_failed');}catch(ignore){}return 'ERROR:'+report.error;}
finally{if(doc){try{doc.close(SaveOptions.DONOTSAVECHANGES);}catch(ignoreClose){}}if(original){try{original.activate();}catch(ignoreOriginal){}}app.userInteractionLevel=old;}
"""
