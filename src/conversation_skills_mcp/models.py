"""Strict, bounded public contracts; no arbitrary scripts or application commands."""

from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Glow(Model):
    mode: Literal["softLight", "screen"] = "softLight"
    source: Literal["edge", "center"] = "edge"
    color: str = Field(default="#ffffff", pattern=r"^#[a-fA-F0-9]{6}$")
    size: float = Field(default=57, ge=0, le=250)
    noise: float = Field(default=50, ge=0, le=100)
    opacity: float = Field(default=100, ge=0, le=100)


class Halo(Model):
    size: float = Field(default=12, ge=0, le=250)
    noise: float = Field(default=15, ge=0, le=100)
    opacity: float = Field(default=60, ge=0, le=100)
    color: str = Field(default="#27ceff", pattern=r"^#[a-fA-F0-9]{6}$")


class Grain(Model):
    amount: float = Field(default=30, ge=0, le=100)
    opacity: float = Field(default=30, ge=0, le=100)


class NativeFinish(Model):
    """First separated native glow recipe; not the complete reference filter stack."""

    highlight: Glow = Field(
        default_factory=lambda: Glow(
            mode="screen",
            source="center",
            size=22,
            noise=0,
            opacity=45,
            color="#bdf9ff",
        )
    )
    shadow: Glow = Field(
        default_factory=lambda: Glow(
            mode="softLight",
            source="edge",
            size=14,
            noise=0,
            opacity=75,
            color="#020b48",
        )
    )
    grain: Grain = Field(default_factory=lambda: Grain(amount=15, opacity=15))
    spray_opacity: float = Field(default=70, ge=0, le=100)
    seed: int = Field(default=123, ge=0, le=2147483647)


class Material(Model):
    """Bitmap surface preserved in a smart object, with native per-glyph recoloring."""

    native_finish: NativeFinish | None = None
    base_color: str = Field(default="#051668", pattern=r"^#[a-fA-F0-9]{6}$")
    hue: int = Field(default=0, ge=-180, le=180)
    saturation: int = Field(default=0, ge=-100, le=100)
    lightness: int = Field(default=0, ge=-100, le=100)


class PolygonMask(Model):
    points: list[tuple[float, float]] = Field(min_length=3, max_length=32)

    @model_validator(mode="after")
    def valid_polygon(self):
        from shapely.geometry import Polygon

        p = Polygon(self.points)
        if (
            not p.is_valid
            or p.area < 1
            or any(v < 0 or v > 4096 for xy in self.points for v in xy)
        ):
            raise ValueError("Mask requires a simple nondegenerate canvas polygon")
        return self


class ClippedLayer(Model):
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    asset_id: str = Field(pattern=r"^[a-f0-9]{24}\.(png|jpg)$")
    x: float = Field(ge=-4096, le=4096)
    y: float = Field(ge=-4096, le=4096)
    width: float = Field(ge=1, le=4096)
    rotation: float = Field(default=0, ge=-180, le=180)
    opacity: float = Field(default=100, ge=0, le=100)
    blend: Literal["normal", "multiply", "screen", "softLight"] = "normal"


class Asset(Model):
    clip_layers: list[ClippedLayer] = Field(default_factory=list, max_length=3)
    mask: PolygonMask | None = None
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    name: str = Field(min_length=1, max_length=120)
    asset_id: str = Field(pattern=r"^[a-f0-9]{24}\.(png|jpg)$")
    crop: tuple[int, int, int, int] | None = None
    x: float = Field(ge=-4096, le=4096)
    y: float = Field(ge=-4096, le=4096)
    width: float = Field(ge=1, le=4096)
    rotation: float = Field(default=0, ge=-180, le=180)
    group: Literal["subjects", "title"] = "subjects"
    inner_glow: Glow | None = None
    outer_glow: Halo | None = None
    grain: Grain | None = None
    color_overlay: str | None = Field(default=None, pattern=r"^#[a-fA-F0-9]{6}$")
    material: Material | None = None

    @model_validator(mode="after")
    def material_stack(self):
        if self.material and (
            self.mask
            or self.clip_layers
            or any((self.color_overlay, self.inner_glow, self.outer_glow, self.grain))
        ):
            raise ValueError(
                "Material smart objects cannot be combined with legacy layer effects"
            )
        if self.clip_layers and (
            self.name.startswith("_wbb_clip_") or self.name == "_independent_grain"
        ):
            raise ValueError("Base layer name conflicts with reserved clip layer names")
        return self


class Text(Model):
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    text: str = Field(min_length=1, max_length=500)
    x: float = Field(ge=-4096, le=4096)
    y: float = Field(ge=-4096, le=4096)
    size: float = Field(ge=1, le=500)
    color: str = Field(default="#445531", pattern=r"^#[a-fA-F0-9]{6}$")
    font: str = Field(default="PingFangSC-Regular", min_length=1, max_length=100)
    align: Literal["left", "center", "right"] = "left"


class PosterChecks(Model):
    object_ids: list[str] = Field(min_length=1, max_length=12)
    effects: bool = True
    move_dx: int = Field(default=17, ge=-64, le=64)
    move_dy: int = Field(default=-9, ge=-64, le=64)

    @model_validator(mode="after")
    def meaningful(self):
        if len(set(self.object_ids)) != len(self.object_ids) or not (
            self.move_dx or self.move_dy
        ):
            raise ValueError("Checks require unique object IDs and a nonzero move")
        return self


class Poster(Model):
    checks: PosterChecks | None = None
    title: str = Field(min_length=1, max_length=120)
    skill: Literal[
        "artistic-type-design", "graphic-design-to-video", "naive-pastel-poster"
    ] = "naive-pastel-poster"
    width: int = Field(default=1200, ge=64, le=4096)
    height: int = Field(default=1600, ge=64, le=4096)
    background: str = Field(default="#F6ECD5", pattern=r"^#[a-fA-F0-9]{6}$")
    paper_noise: bool = True
    texture_seed: int = Field(default=1729, ge=0, le=2147483647)
    assets: list[Asset] = Field(min_length=1, max_length=80)
    texts: list[Text] = Field(default_factory=list, max_length=30)

    @model_validator(mode="after")
    def canvas_and_ids(self):
        for asset in self.assets:
            if asset.mask and any(
                x > self.width or y > self.height for x, y in asset.mask.points
            ):
                raise ValueError("Mask polygon exceeds canvas")
        if self.width * self.height > 12_000_000:
            raise ValueError("Canvas exceeds 12 megapixels")
        ids = (
            [a.id for a in self.assets]
            + [t.id for t in self.texts]
            + [c.id for a in self.assets for c in a.clip_layers]
        )
        if len(self.assets) + sum(len(a.clip_layers) for a in self.assets) > 80:
            raise ValueError("Base assets and clipped inputs together exceed 80")
        if len(ids) != len(set(ids)):
            raise ValueError("Layer IDs must be unique")
        if self.checks:
            if (
                set(self.checks.object_ids)
                - {a.id for a in self.assets}
                - {t.id for t in self.texts}
            ):
                raise ValueError("Unknown poster check object ID")
            if any(a.material for a in self.assets if a.id in self.checks.object_ids):
                raise ValueError(
                    "Generic poster checks currently cover ordinary assets/text, not material stacks"
                )
        return self


class MaterialGlyph(Model):
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    character: str = Field(min_length=1, max_length=1)
    asset_id: str = Field(pattern=r"^[a-f0-9]{24}\.(png|jpg)$")
    crop: tuple[int, int, int, int] | None = None
    x: float = Field(ge=0, le=4096)
    y: float = Field(ge=0, le=4096)
    width: float = Field(ge=1, le=4096)
    rotation: float = Field(default=0, ge=-180, le=180)
    material: Material = Field(default_factory=Material)


class StyledLettering(Model):
    text: str = Field(min_length=1, max_length=40)
    width: int = Field(ge=64, le=4096)
    height: int = Field(ge=64, le=4096)
    background: str = Field(default="#ffffff", pattern=r"^#[a-fA-F0-9]{6}$")
    style: Literal["default-reference", "custom"] = "custom"
    reference_asset_ids: list[str] = Field(default_factory=list, max_length=5)
    glyphs: list[MaterialGlyph] = Field(min_length=1, max_length=40)

    @model_validator(mode="after")
    def exact_copy(self):
        if self.width * self.height > 12_000_000:
            raise ValueError("Canvas exceeds 12 megapixels")
        if "".join(g.character for g in self.glyphs) != self.text:
            raise ValueError(
                "Glyphs must match exact text in reading order, including repeats"
            )
        if any(c.isspace() for c in self.text):
            raise ValueError(
                "Whitespace is layout, not a glyph; provide lettering without whitespace"
            )
        if len({g.id for g in self.glyphs}) != len(self.glyphs):
            raise ValueError(
                "Every glyph, including repeated letters, requires a unique ID"
            )
        if not self.reference_asset_ids:
            raise ValueError("Provide explicit imported reference images")
        return self


class GlyphChange(Model):
    native_finish: NativeFinish | None = None
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    dx: float = Field(default=0, ge=-4096, le=4096)
    dy: float = Field(default=0, ge=-4096, le=4096)
    scale: float = Field(default=1, ge=0.1, le=4)
    rotation: float | None = Field(default=None, ge=-180, le=180)
    asset_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{24}\.(png|jpg)$")
    crop: tuple[int, int, int, int] | None = None
    hue: int | None = Field(default=None, ge=-180, le=180)
    saturation: int | None = Field(default=None, ge=-100, le=100)
    lightness: int | None = Field(default=None, ge=-100, le=100)


class LetteringRevision(Model):
    changes: list[GlyphChange] = Field(default_factory=list, max_length=40)
    width: int | None = Field(default=None, ge=64, le=4096)
    height: int | None = Field(default=None, ge=64, le=4096)
    background: str | None = Field(default=None, pattern=r"^#[a-fA-F0-9]{6}$")

    @model_validator(mode="after")
    def unique_changes(self):
        if len({c.id for c in self.changes}) != len(self.changes):
            raise ValueError("Each glyph may occur only once in a revision")
        if not self.changes and not any((self.width, self.height, self.background)):
            raise ValueError("Revision needs glyph or canvas changes")
        return self


class AssetChange(GlyphChange):
    clip_layers: list[ClippedLayer] | None = Field(default=None, max_length=3)
    mask: PolygonMask | None = None
    inner_glow: Glow | None = None
    outer_glow: Halo | None = None
    grain: Grain | None = None
    color_overlay: str | None = Field(default=None, pattern=r"^#[a-fA-F0-9]{6}$")


class TextChange(Model):
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    text: str | None = Field(default=None, min_length=1, max_length=500)
    dx: float = Field(default=0, ge=-4096, le=4096)
    dy: float = Field(default=0, ge=-4096, le=4096)
    size: float | None = Field(default=None, ge=1, le=500)
    color: str | None = Field(default=None, pattern=r"^#[a-fA-F0-9]{6}$")
    font: str | None = Field(default=None, min_length=1, max_length=100)
    align: Literal["left", "center", "right"] | None = None


class PosterRevision(Model):
    add_assets: list[Asset] = Field(default_factory=list, max_length=80)
    remove_asset_ids: list[str] = Field(default_factory=list, max_length=80)
    asset_order: list[str] | None = Field(default=None, min_length=1, max_length=80)
    add_texts: list[Text] = Field(default_factory=list, max_length=30)
    remove_text_ids: list[str] = Field(default_factory=list, max_length=30)
    text_order: list[str] | None = Field(default=None, max_length=30)
    checks: PosterChecks | None = None
    asset_changes: list[AssetChange] = Field(default_factory=list, max_length=80)
    text_changes: list[TextChange] = Field(default_factory=list, max_length=30)
    width: int | None = Field(default=None, ge=64, le=4096)
    height: int | None = Field(default=None, ge=64, le=4096)
    background: str | None = Field(default=None, pattern=r"^#[a-fA-F0-9]{6}$")

    @model_validator(mode="after")
    def unique_changes(self):
        for values in (
            self.remove_asset_ids,
            self.remove_text_ids,
            self.asset_order,
            self.text_order,
        ):
            if values is not None and len(set(values)) != len(values):
                raise ValueError("Duplicate object removal or order ID")
        for additions in (self.add_assets, self.add_texts):
            if len({item.id for item in additions}) != len(additions):
                raise ValueError("Duplicate added object ID")
        if set(self.remove_asset_ids) & {c.id for c in self.asset_changes} or set(
            self.remove_text_ids
        ) & {c.id for c in self.text_changes}:
            raise ValueError("Cannot modify and remove the same object")
        for changes in (self.asset_changes, self.text_changes):
            if len({c.id for c in changes}) != len(changes):
                raise ValueError("Each object may occur only once in a revision")
        if not (
            "checks" in self.model_fields_set
            or self.asset_changes
            or self.text_changes
            or self.width
            or self.height
            or self.background
            or self.add_assets
            or self.add_texts
            or self.remove_asset_ids
            or self.remove_text_ids
            or self.asset_order is not None
            or self.text_order is not None
        ):
            raise ValueError("Revision needs object or canvas changes")
        return self


class ReviewFinding(Model):
    passed: bool = Field(strict=True)
    observation: str = Field(min_length=8, max_length=1200)


class VisualReview(Model):
    token: str = Field(pattern=r"^[a-f0-9]{64}$")
    reviewer: Literal["client-visual-inspection", "user-review"]
    spelling: ReviewFinding
    silhouette: ReviewFinding
    reference_style: ReviewFinding
    highlights: ReviewFinding
    texture: ReviewFinding
    layout: ReviewFinding
    editability_disclosure: ReviewFinding


class ReviewRegion(Model):
    label: str = Field(min_length=1, max_length=80)
    reference_box: tuple[int, int, int, int]
    output_box: tuple[int, int, int, int]

    @model_validator(mode="after")
    def nonempty_boxes(self):
        for left, top, right, bottom in [self.reference_box, self.output_box]:
            if not (0 <= left < right <= 16384 and 0 <= top < bottom <= 16384):
                raise ValueError("Review boxes must be nonempty and nonnegative")
        return self


class ReviewEvidence(Model):
    reference_asset_id: str = Field(pattern=r"^[a-f0-9]{24}\.(png|jpg)$")
    regions: list[ReviewRegion] = Field(default_factory=list, max_length=16)


class Motion(Model):
    layer: str = Field(
        pattern=r"^(subjects|title|typography|(asset|glyph|text):[a-zA-Z0-9_-]{1,64})$"
    )
    from_scale: float = Field(default=1, ge=0.1, le=3)
    from_rotation: float = Field(default=0, ge=-180, le=180)
    start: float = Field(default=0, ge=0, le=29)
    fade: float = Field(default=0.4, ge=0, le=10)
    from_x: int = Field(default=0, ge=-4096, le=4096)
    from_y: int = Field(default=40, ge=-4096, le=4096)


class Caption(Model):
    text: str = Field(min_length=1, max_length=150)
    start: float = Field(ge=0, le=29)
    end: float = Field(gt=0, le=30)


class Video(Model):
    duration: float = Field(default=4, ge=1, le=30)
    fps: int = Field(default=24, ge=1, le=30)
    max_width: int = Field(default=720, ge=64, le=1200)
    captions: list[Caption] = Field(default_factory=list, max_length=30)
    layers: list[Motion] = Field(
        default_factory=lambda: [
            Motion(layer="subjects"),
            Motion(layer="title", start=0.5),
            Motion(layer="typography", start=1),
        ],
        min_length=1,
        max_length=100,
    )

    @model_validator(mode="after")
    def final_frame_complete(self):
        import math

        coarse = {"subjects", "title", "typography"}
        names = [m.layer for m in self.layers]
        if len(set(names)) != len(names):
            raise ValueError("Duplicate timeline target")
        if any(n in coarse for n in names) and set(names) != coarse:
            raise ValueError("Exactly one motion for each foreground group is required")
        last = (math.ceil(self.duration * self.fps) - 1) / self.fps
        if any(c.end <= c.start or c.end > self.duration for c in self.captions):
            raise ValueError("Invalid caption interval")
        if any(m.start + m.fade > last for m in self.layers):
            raise ValueError(
                "Every layer must finish its entrance by the actual last frame"
            )
        return self
