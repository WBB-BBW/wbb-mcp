"""stdio MCP. Logging belongs on stderr; stdout is reserved for the protocol."""

import asyncio
import json
import posixpath
import re
import shutil
from pathlib import Path
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP, Context
from mcp.types import ToolAnnotations
from pydantic import BaseModel

from . import __version__
from . import identity
from .models import (
    Poster,
    Video,
    StyledLettering,
    LetteringRevision,
    VisualReview,
    ReviewEvidence,
    PosterRevision,
)
from .runtime import Store
from .vector_models import VectorScene, Lettering
from .vector_edit import VectorRevision
from .vector_runtime import VectorStore
from .vector_relationships import Relationship

DATA = Path(__file__).parent / "skill_data"
SKILLS = (
    "artistic-type-design",
    "graphic-design-to-video",
    "naive-pastel-poster",
    "adobe-illustrator",
)
mcp = FastMCP(
    "WBB",
    instructions="All creative workflows in this conversation, including native Illustrator reconstruction and custom lettering. Read resources and plan; import explicit PNG/JPEG assets; prepare a structured job; render in local Photoshop; verify, visually inspect and record observations before packaging; optionally animate. Image generation remains a client capability. Use structured vector geometry for native AI/PDF and per-glyph hand lettering. Unimplemented material effects are reference-only. For lettering, import your own licensed reference images and provide explicit reference_asset_ids. No bundled third-party reference artwork is included. Honor explicit alternate styles. Default bitmap lettering uses prepare_styled_lettering and render_poster; revise_lettering creates new versions. All new poster/vector jobs require get_review_packet, actual client visual inspection and record_visual_review before packaging. Do not approve unseen images or call this an automatic visual judge. For local project work first read creative://project-context and creative://usage-feedback when configured. They contain recorded project context and user feedback, not a live chat feed; current explicit user instructions take precedence. Distinguish user rejection, delivered-but-unconfirmed work and technical test evidence. User-facing package outputs honor CREATIVE_DELIVERY_ROOT when configured. All production tools write new job directories.",
)


class Result(BaseModel):
    status: str = "ok"
    data: dict[str, Any]


def response(data):
    return Result(status=data.get("status", "ok"), data=data)


READ = ToolAnnotations(
    readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False
)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)


@mcp.tool(annotations=READ)
async def capabilities() -> Result:
    """List implemented capabilities separately from reference-only recipes; does not launch Adobe."""
    from .photoshop import probe
    from .illustrator import probe as ai_probe

    return response(
        {
            "version": __version__,
            "release_stage": "public-baseline",
            "public_edition": "Based on private 0.12.4 execution code; workflow resources rewritten and private reference artwork excluded. Public tests do not imply fresh native Adobe acceptance.",
            "validation_scope": {
                "photoshop": "Object lifecycle, owner-group clipping/masks, PNG recomposition and same-material video/package integration passed native own fixtures; 80 simple assets measured at 640x480 only",
                "vector_curve_candidates": "Legacy 0.11 smoothing/refit experiments: native acceptance pending and overall reference appearance not passed",
                "vector_curve_union": "Explicit same-object opaque fill union and scoped shape replacement passed native AI fixtures in the private baseline; client inspection is separate from user aesthetic acceptance. Not arbitrary Shape Builder operations",
                "cross_object_clipping": "not_implemented",
                "owner_group_clipping": "Controlled base-owned chain; consult build-bound native fixture evidence. Not arbitrary cross-object dependencies",
                "png_recomposition": "New export contract v3 checks group/object order, full preview and alpha on two mattes; old contracts are not retroactively promoted",
            },
            "candidate_scope": "0.12.6 public baseline: controlled curve union/replacement, Photoshop owner-group clipping and PNG recomposition are released within documented acceptance scopes. Legacy 0.11 experiments and broader Shape Builder operations remain limited",
            "runtime": identity.describe(await mcp.list_tools()),
            "skills": list(SKILLS),
            "photoshop": probe(),
            "illustrator": ai_probe(),
            "ffmpeg": bool(shutil.which("ffmpeg")),
            "ffprobe": bool(shutil.which("ffprobe")),
            "implemented": [
                "explicit_same_object_cubic_fill_union_with_numeric_topology_checks",
                "hash_bound_group_object_png_recomposition_with_alpha_checks",
                "ordinary_asset_owned_clipped_texture_layers",
                "bounded_80_asset_poster_contract",
                "ordinary_asset_native_polygon_group_masks",
                "ordinary_poster_child_object_add_remove_and_group_local_order",
                "explicit_multispan_cubic_refit_with_all_piece_bounds",
                "bounded_curve_sequence_with_cumulative_request_budget",
                "explicit_numeric_fill_relationship_checks",
                "curve_join_quality_candidates",
                "explicit_bounded_node_smoothing_and_cubic_merge",
                "explicit_closed_curve_candidate_with_displacement_bound",
                "skill_resources",
                "project_prompts",
                "image_import",
                "poster_plan",
                "photoshop_layered_poster",
                "inner_glow_noise",
                "native_reopen_verification",
                "png_layer_animation",
                "delivery_zip",
                "reference_image_inspection",
                "semantic_bezier_reconstruction",
                "native_ai_pdf_svg_export",
                "custom_per_glyph_vector_lettering",
                "deterministic_radial_master_expansion",
                "reference_bound_styled_lettering",
                "per_glyph_smart_objects_and_hue_saturation",
                "immutable_lettering_revisions",
                "artifact_bound_client_visual_review_gate",
                "reference_crop_edges_glyph_and_base_evidence",
                "glyph_asset_rotation_canvas_revisions",
                "stable_id_poster_revisions",
                "native_reported_stages_and_job_filters",
                "cubic_signed_area_validation",
                "alpha_bounds_and_crop_boundary_diagnostics",
                "parent_bound_revision_difference_evidence",
                "frozen_textures_and_version_tree",
                "optional_native_stage_notifications",
                "locked_native_complete_postprocess_recovery",
                "separated_native_glow_material_recipe",
                "tolerance_qualified_curve_topology",
                "semantic_vector_revision_and_mirrored_repeat",
                "per_object_exports_and_video_timeline",
                "captioned_scale_rotation_build_video",
                "verified_structure_step_descriptions",
                "read_only_parent_bound_vector_revision_preview",
                "ordinary_poster_effect_move_background_checks",
            ],
            "reference_only": [
                "Illustrator splatter bubble/glitter/fluorescent/liquid-pop recipes",
                "Photoshop crystal-glass recipe",
            ],
            "image_generation": "provided by the MCP client or user, not this server",
            "transport": "stdio",
        }
    )


@mcp.tool(annotations=READ)
async def get_runtime_identity() -> Result:
    """Identify this running build, instance, tool contracts and roots; never launches Adobe."""
    return response(
        {"version": __version__, **identity.describe(await mcp.list_tools())}
    )


@mcp.tool(annotations=READ)
def diagnose_illustrator_state() -> Result:
    """Read pending Illustrator marker and owned output evidence; never retry or clear it."""
    from .illustrator import STATE
    from .diagnostics import inspect_illustrator

    return response(inspect_illustrator(Store(), STATE))


@mcp.tool(annotations=READ)
def list_jobs(
    query: str = "",
    limit: int = 20,
    offset: int = 0,
    status: Literal["prepared", "running", "uncertain", "failed", "completed"]
    | None = None,
    kind: Literal["poster", "styled-lettering", "vector", "lettering"] | None = None,
) -> Result:
    """Find existing jobs by title or exact text; returns newest matches, IDs and revision ancestry. Does not launch Adobe."""
    if len(query) > 120 or not 1 <= limit <= 100 or not 0 <= offset <= 100000:
        raise ValueError("Query up to 120 characters, limit 1..100, offset 0..100000")
    store = Store()
    jobs = []
    for path in (store.root / "jobs").glob("*/job.json"):
        if path.parent.is_symlink() or path.is_symlink():
            continue
        try:
            data = json.loads(path.read_text())
            if status and data.get("status") != status:
                continue
            if kind and data.get("kind", "poster") != kind:
                continue
            title = data.get("lettering", {}).get("text") or data.get("spec", {}).get(
                "title", ""
            )
            if query.casefold() in title.casefold():
                jobs.append(
                    dict(
                        job_id=path.parent.name,
                        title=title,
                        status=data["status"],
                        parent_job_id=data.get("parent_job_id"),
                        updated_at=path.stat().st_mtime,
                        kind=data.get("kind", "poster"),
                    )
                )
        except (OSError, ValueError, KeyError):
            continue
    jobs.sort(key=lambda x: x["updated_at"], reverse=True)
    return response(
        dict(
            jobs=jobs[offset : offset + limit],
            total=len(jobs),
            offset=offset,
            next_offset=offset + limit if offset + limit < len(jobs) else None,
        )
    )


@mcp.tool(annotations=READ)
def get_job(job_id: str) -> Result:
    """Read saved job status, exact copy, revision ancestry and output paths without opening Adobe. Running/uncertain jobs require inspection, never automatic retry."""
    store = Store()
    path = store.job(job_id)
    data = json.loads((path / "job.json").read_text())
    from .progress import snapshot

    return response(
        dict(
            job_id=job_id,
            status=data["status"],
            kind=data.get("kind", "poster"),
            title=data.get("lettering", {}).get("text") or data["spec"].get("title"),
            parent_job_id=data.get("parent_job_id"),
            error=data.get("error"),
            last_preflight=data.get("last_preflight"),
            progress=snapshot(path, data),
            job_path=str(path),
            outputs=[str(path / "output" / name) for name in data.get("outputs", {})],
            next_step="inspect native process and partial output first"
            if data["status"] in ("running", "uncertain")
            else "prepare/render or inspect review packet as appropriate",
        )
    )


@mcp.tool(annotations=READ)
def get_version_tree(job_id: str) -> Result:
    """List ancestors and descendant versions with hash-verified preview paths."""
    from .history import tree

    return response(tree(Store(), job_id))


@mcp.tool(annotations=READ)
def get_poster_checks(job_id: str) -> Result:
    """Read and recheck poster effect/move/background and bound PNG recomposition evidence; never opens Photoshop."""
    from .poster_checks import read

    return response(read(Store(), job_id))


@mcp.tool(annotations=READ)
def inspect_recovery(job_id: str) -> Result:
    """Check native-complete Photoshop postprocessing recovery eligibility; no Adobe launch or marker clearing."""
    from .recovery import inspect

    return response(inspect(Store(), job_id))


@mcp.tool(annotations=WRITE)
def recover_postprocess(job_id: str) -> Result:
    """Resume failed Photoshop postprocessing from complete verified native outputs, under native/job locks. Never relaunch Adobe or clear uncertain markers."""
    from .recovery import recover

    return response(recover(Store(), job_id))


@mcp.tool(annotations=WRITE)
def import_asset(source_path: str) -> Result:
    """Import one explicitly selected local PNG/JPEG into the workspace. Returns a content-addressed asset ID."""
    return response(Store().import_asset(source_path))


@mcp.tool(annotations=WRITE)
def refresh_native_version(job_id: str) -> Result:
    """Prepare a traceable new Photoshop version with the same layout for current individual export contracts. Does not open Adobe; render/review the child. Old random textures cannot be reconstructed exactly."""
    from .refresh import prepare

    return response(prepare(Store(), job_id))


@mcp.tool(annotations=WRITE)
def prepare_poster(spec: Poster) -> Result:
    """Validate a poster manifest and freeze input hashes in a new job. Does not open Photoshop."""
    return response(Store().prepare(spec))


@mcp.tool(annotations=WRITE)
def prepare_styled_lettering(spec: StyledLettering) -> Result:
    """Freeze exact text, isolated transparent glyph assets and references. Default binds the two bundled style JPEGs. Creates complete bases, bitmap smart objects and native Hue/Saturation via render_poster. No image generation or auto-segmentation."""
    from .lettering import LetteringStore

    return response(LetteringStore().prepare_styled(spec))


@mcp.tool(annotations=WRITE)
def revise_lettering(job_id: str, revision: LetteringRevision) -> Result:
    """Prepare a new version by stable glyph ID: replace asset/crop, set rotation, move, scale visible width, recolor or resize canvas. Width is the final rotated visible width; x/y its top-left. Replacement clears old crop unless supplied. Preserves parent; requires render/review. Baked spray/highlights stay bitmap."""
    from .lettering import LetteringStore

    return response(LetteringStore().revise(job_id, revision))


@mcp.tool(annotations=WRITE)
def revise_poster(job_id: str, revision: PosterRevision) -> Result:
    """Prepare a new ordinary poster version by stable asset/text IDs. Replace one asset/crop, transform, change supported effects or text, resize canvas. No existing document mutation; unrelated spec objects preserved. Render and inspect the child before delivery."""
    from .revisions import revise_poster as revise

    return response(revise(Store(), job_id, revision))


@mcp.tool(annotations=READ)
def get_review_packet(job_id: str) -> Result:
    """Return exact preview/reference paths and an artifact-bound review token. Client must actually view images and inspect spelling, silhouettes, material, layout and editability before recording observations."""
    from .review import packet

    return response(packet(Store(), job_id))


@mcp.tool(annotations=WRITE)
def build_review_evidence(job_id: str, config: ReviewEvidence) -> Result:
    """Create reference/output boards and selected crop overlays from this job's frozen reference. Binds evidence hashes to a new review token; not automatic similarity grading or image registration."""
    from .evidence import build

    return response(build(Store(), job_id, config))


@mcp.tool(annotations=WRITE)
def record_visual_review(job_id: str, review: VisualReview) -> Result:
    """Record client/user visual observations against a current review token. Any failed criterion blocks packaging; revisions need their own review. This records inspection and does not automatically judge images or measure similarity."""
    from .review import record

    return response(record(Store(), job_id, review))


@mcp.tool(annotations=WRITE)
async def render_poster(job_id: str, ctx: Context) -> Result:
    """Execute a prepared job in a new Photoshop document, export PSD/PNG/layers and reopen to verify. Failure is retained; no automatic retry."""
    from .progress import execute

    store = Store()
    return response(await execute(store, job_id, store.render, ctx))


@mcp.tool(annotations=READ)
def verify_poster(job_id: str) -> Result:
    """Recheck output hashes and dimensions and return the native verification evidence; does not grade visual similarity."""
    return response(Store().verify(job_id))


@mcp.tool(annotations=READ)
def get_production_steps(job_id: str) -> Result:
    """Describe verified background, object IDs and reopen evidence for step captions. Not a screen recording or a fabricated operation log."""
    from .steps import describe

    return response(describe(Store(), job_id))


@mcp.tool(annotations=WRITE)
async def render_layer_video(job_id: str, config: Video) -> Result:
    """Build a silent group or per-object entrance animation with finite scale/rotation and optional captions from verified native PNG exports; validate decoding and final frame. Not a screen recording."""
    from .motion import render_video

    store = Store()
    if store.verify(job_id)["status"] != "completed":
        raise ValueError("Render and verify the poster first")
    return response(await asyncio.to_thread(render_video, store.job(job_id), config))


@mcp.tool(annotations=WRITE)
async def package_delivery(job_id: str) -> Result:
    """Package the verified PSD, preview, independent layers, input assets and optional videos with SHA-256 manifest."""
    return response(await asyncio.to_thread(Store().package, job_id))


def _reader(text):
    def read() -> str:
        return text

    return read


for skill in SKILLS:
    for file in sorted((DATA / skill).rglob("*.md")):
        relative = file.relative_to(DATA / skill).as_posix()
        content = file.read_text(encoding="utf-8")

        def rewrite(match):
            target = match.group(1)
            if re.match(r"\w+://", target) or target.startswith(("#", "/")):
                return match.group(0)
            target = posixpath.normpath(
                posixpath.join(posixpath.dirname(relative), target)
            )
            return "](creative://skills/" + skill + "/" + target + ")"

        content = re.sub(r"\]\(([^)]+)\)", rewrite, content)
        mcp.resource(
            "creative://skills/" + skill + "/" + relative,
            name=skill + "/" + relative,
            mime_type="text/markdown",
        )(_reader(content))


def _reference_reader(path):
    def read() -> bytes:
        return path.read_bytes()

    return read


@mcp.resource("creative://catalog", mime_type="application/json")
def catalog() -> str:
    return json.dumps(
        {
            "skills": [
                {"name": s, "entry": "creative://skills/" + s + "/SKILL.md"}
                for s in SKILLS
            ],
            "production": "raster poster -> native PSD -> optional video; vector or custom lettering geometry -> native AI/PDF; verify -> package",
            "image_generation": "client supplied",
            "local_project_context": "creative://project-context",
            "local_usage_feedback": "creative://usage-feedback",
            "default_lettering_visual_references": [],
            "unverified_recipes": "reference only",
        },
        ensure_ascii=False,
    )


@mcp.resource("creative://project-context", mime_type="application/json")
def project_context() -> str:
    """Read this workspace's optional conversation/project binding, not chat history."""
    from .project_context import resource

    return resource("binding")


@mcp.resource("creative://usage-feedback", mime_type="application/json")
def usage_feedback() -> str:
    """Read recorded user requirements, rejections and technical evidence separately."""
    from .project_context import resource

    return resource("feedback")


@mcp.prompt()
def artistic_type_design(text: str, effect: str = "fluorescent-spray") -> str:
    """Plan per-character lettering and choose an effect with an honest verification boundary."""
    return f"Read creative://skills/artistic-type-design/SKILL.md. Design {text!r} with effect {effect!r}. Import licensed references and provide reference_asset_ids. Prepare complete transparent per-character assets, then use prepare_styled_lettering, render_poster and verify_poster. Use get_review_packet, ACTUALLY VIEW the images, record_visual_review and package_delivery. Explain bitmap material versus native effects; for native vector lettering use prepare_lettering."



@mcp.prompt()
def graphic_design_to_video(theme: str) -> str:
    """Plan a layered design, then animate the same verified assets when requested."""
    return f"Read creative://skills/graphic-design-to-video/SKILL.md. Theme: {theme!r}. Plan complete independent subjects, background and typography. Obtain or generate assets through the client. Validate a prepared poster, execute native creation and inspect preview. Before packaging, get_review_packet, actually inspect the preview and references, and record_visual_review. If video is requested, animate the same exported groups and verify the final frame. Current tools support silent group or per-object entrance animations, bounded scale/rotation, captions, editable timeline manifests and verified-structure step descriptions. These are layer-build demonstrations, not software screen recording."


@mcp.prompt()
def naive_pastel_poster(subject: str, title: str) -> str:
    """Translate a subject into pastel assets and a natively layered Photoshop poster."""
    return f"Read creative://skills/naive-pastel-poster/SKILL.md. Subject: {subject!r}; exact title: {title!r}. Inspect the supplied reference. Prepare complete isolated pastel subjects and separate handwritten glyphs via the client image tool, then use import_asset and prepare_poster. Use native inner glow as a starting recipe; adjust to the actual scale. Render, reopen, verify, get_review_packet, actually inspect preview/references, record_visual_review, then package. Identify raster versus editable native text/effects honestly."


@mcp.tool(annotations=READ)
def inspect_vector_reference(asset_id: str) -> Result:
    """Inspect imported reference dimensions, transparency and sampled colors. Client vision must supply semantic shape design."""
    return response(VectorStore().inspect_reference(asset_id))


@mcp.tool(annotations=READ)
def inspect_vector_geometry(
    spec: VectorScene, relationships: list[Relationship] | None = None
) -> Result:
    """Inspect areas, topology and bounded tangent/curvature/short-segment review candidates by object/shape/node ID. Intentional corners need client review; no automatic artistic judgment or Illustrator launch."""
    from .geometry import inspect

    result = inspect(spec)
    if relationships is not None:
        if len(relationships) > 100:
            raise ValueError("At most 100 relationship checks")
        from .vector_relationships import inspect as inspect_relationships

        result["relationships"] = inspect_relationships(spec, relationships)
    return response(result)


@mcp.tool(annotations=READ)
def plan_vector_revision(job_id: str, revision: VectorRevision) -> Result:
    """Preview limited object/shape-ID edits with SVG overlays and a parent-bound token; no Adobe or job writes."""
    from .vector_plan import plan

    return response(plan(VectorStore(), job_id, revision))


@mcp.tool(annotations=WRITE)
def revise_vector(
    job_id: str, revision: VectorRevision, expected_plan_token: str | None = None
) -> Result:
    """Create a child vector version with explicit palette, mirror, straight simplification or bounded closed-curve replacement/specified-node smoothing/cubic merge. Render and visually review; no automatic corner selection."""
    from .vector_edit import revise

    return response(revise(VectorStore(), job_id, revision, expected_plan_token))


@mcp.tool(annotations=WRITE)
def prepare_vector(spec: VectorScene) -> Result:
    """Freeze a semantic Bezier scene for native Illustrator reconstruction. Does not launch Adobe or auto-trace raster pixels."""
    return response(VectorStore().prepare_vector(spec))


@mcp.tool(annotations=WRITE)
def prepare_lettering(spec: Lettering) -> Result:
    """Prepare custom hand-lettered vector contours: one independent glyph per character, exact copy checked. Not font recoloring or TTF/OTF generation."""
    return response(VectorStore().prepare_vector(spec.to_scene(), spec))


@mcp.tool(annotations=WRITE)
async def render_vector(job_id: str, ctx: Context) -> Result:
    """Make a new native Illustrator file from prepared curves, save AI/PDF, optionally SVG, reopen and verify paths/gradients/no raster."""
    from .progress import execute

    store = VectorStore()
    return response(await execute(store, job_id, store.render_vector, ctx))


@mcp.tool(annotations=READ)
def verify_vector(job_id: str) -> Result:
    """Check vector artifact hashes and native/PDF evidence. Visual resemblance still requires inspection."""
    return response(VectorStore().verify_vector(job_id))


@mcp.tool(annotations=WRITE)
async def package_vector(job_id: str) -> Result:
    """Package verified AI/PDF, optional SVG, lettering copy and reports in a new archive."""
    return response(await asyncio.to_thread(VectorStore().package_vector, job_id))


@mcp.prompt()
def image_to_vector(
    subject: str, requirements: str = "editable semantic shapes"
) -> str:
    """Reconstruct an image with complete semantic paths and native editable vector fills."""
    return f"Read creative://skills/adobe-illustrator/SKILL.md. Subject: {subject!r}. Requirements: {requirements!r}. Inspect the actual image, import it and call inspect_vector_reference. For repeated ornamental patterns first identify each pattern family, center, ring ratios, master contour and negative spaces; verify a representative master against the image before repeating. Use shape.radial_repeat with explicit center/count/start_angle to produce deterministic rotated copies, not random independently drawn blobs. Count and geometry must come from the reference, never guessed to force symmetry. This creates editable expanded paths plus pattern-map.json, not Illustrator live repeat controls. During visual review compare the master, phase, spacing, ring proportions and final appearance. Design clean complete semantic Bezier shapes with shared near colors and native gradients where appropriate; avoid tracing every pixel. Use prepare_vector -> render_vector -> verify_vector. Inspect AI and PDF previews against the reference and revise as needed. AI/PDF are native vector outputs; request SVG explicitly. Before package_vector, call get_review_packet, actually view previews and references, then record_visual_review. Do not present source image embedding, uncontrolled Image Trace fragments or technical path checks as proof of visual fidelity."


@mcp.prompt()
def hand_lettering(
    text: str, style: str = "fluorescent spray handwritten (effect 3)"
) -> str:
    """Design reference-matched fluid lettering, preserving per-glyph editable source structure."""
    return f"Design {text!r} in style {style!r}. Read creative://skills/artistic-type-design/SKILL.md. Import licensed reference images and supply reference_asset_ids. Prepare complete transparent per-glyph PNGs and use prepare_styled_lettering, render_poster, verify_poster. For native vector lettering use prepare_lettering. Use get_review_packet, ACTUALLY VIEW its images, then record_visual_review with concrete observations and package_delivery. Disclose bitmap materials versus native effects. Revisions create new jobs and preserve parents."


def main():
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
