"""Editable vector geometry, distinct from raster poster manifests."""

from typing import Literal
from pydantic import Field, model_validator
from .models import Model, Text


class Point(Model):
    anchor: tuple[float, float]
    left: tuple[float, float] | None = None
    right: tuple[float, float] | None = None

    @model_validator(mode="after")
    def bounded(self):
        for pair in [self.anchor, self.left, self.right]:
            if pair and any(abs(v) > 32768 for v in pair):
                raise ValueError("Bezier coordinates exceed supported bounds")
        return self


class Contour(Model):
    points: list[Point] = Field(min_length=2, max_length=2000)
    closed: bool = True

    @model_validator(mode="after")
    def closed_has_area(self):
        if self.closed and len(self.points) < 3:
            raise ValueError("Closed contours need at least three points")
        if len(set(p.anchor for p in self.points)) < (3 if self.closed else 2):
            raise ValueError("Contour has insufficient distinct anchors")
        return self


class Stop(Model):
    offset: float = Field(ge=0, le=100)
    color: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")


class Gradient(Model):
    kind: Literal["linear", "radial"] = "linear"
    stops: list[Stop] = Field(min_length=2, max_length=8)
    origin: tuple[float, float]
    length: float = Field(gt=0, le=8192)
    angle: float = Field(default=0, ge=-180, le=180)

    @model_validator(mode="after")
    def ordered(self):
        offsets = [s.offset for s in self.stops]
        if offsets != sorted(set(offsets)) or offsets[0] != 0 or offsets[-1] != 100:
            raise ValueError("Gradient offsets must increase strictly from 0 to 100")
        if any(abs(v) > 32768 for v in self.origin):
            raise ValueError("Gradient origin is outside supported bounds")
        return self


class RadialRepeat(Model):
    mirror_alternate: bool = False
    center: tuple[float, float]
    count: int = Field(ge=2, le=64)
    start_angle: float = Field(default=0, ge=-180, le=180)

    @model_validator(mode="after")
    def bounded_center(self):
        if any(abs(v) > 32768 for v in self.center):
            raise ValueError("Repeat center exceeds supported bounds")
        return self


class Shape(Model):
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    paths: list[Contour] = Field(min_length=1, max_length=100)
    fill: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    gradient: Gradient | None = None
    stroke: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    stroke_width: float = Field(default=1, gt=0, le=200)
    opacity: float = Field(default=100, gt=0, le=100)
    role: Literal["base", "detail", "highlight", "shadow", "decoration"] = "base"
    radial_repeat: RadialRepeat | None = None

    @model_validator(mode="after")
    def visible_shape(self):
        if self.fill and self.gradient:
            raise ValueError("Choose either solid fill or gradient")
        if not (self.fill or self.gradient or self.stroke):
            raise ValueError("Shape needs a fill or stroke")
        if (self.fill or self.gradient) and any(not p.closed for p in self.paths):
            raise ValueError("Filled contours must be closed")
        if self.fill or self.gradient:
            from .geometry import signed_area

            for path in self.paths:
                coordinates = [
                    v for p in path.points for v in (p.anchor, p.left, p.right) if v
                ]
                extent = max(
                    max(v[k] for v in coordinates) - min(v[k] for v in coordinates)
                    for k in (0, 1)
                )
                if abs(signed_area(path.points)) <= max(1e-10, extent * extent * 1e-10):
                    raise ValueError(
                        "Filled contour has zero or numerically degenerate signed area"
                    )
        return self


class VectorObject(Model):
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    name: str = Field(min_length=1, max_length=120)
    shapes: list[Shape] = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def complete_base(self):
        if not any(s.role == "base" for s in self.shapes):
            raise ValueError("Each semantic object requires a complete base shape")
        return self


class VectorScene(Model):
    title: str = Field(min_length=1, max_length=120)
    width: int = Field(ge=64, le=4096)
    height: int = Field(ge=64, le=4096)
    reference_asset_id: str | None = Field(
        default=None, pattern=r"^[a-f0-9]{24}\.(png|jpg)$"
    )
    background: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    objects: list[VectorObject] = Field(min_length=1, max_length=120)
    texts: list[Text] = Field(default_factory=list, max_length=100)
    export_svg: bool = False

    @model_validator(mode="after")
    def bounded_geometry(self):
        if self.width * self.height > 12_000_000:
            raise ValueError("Canvas exceeds 12 megapixels")
        ids = [o.id for o in self.objects] + [t.id for t in self.texts]
        if len(set(ids)) != len(ids):
            raise ValueError("Object and text IDs must be unique")
        total = 0
        for obj in self.objects:
            names = [s.id for s in obj.shapes]
            if len(set(names)) != len(names):
                raise ValueError("Shape IDs must be unique within each object")
            total += sum(len(c.points) for s in obj.shapes for c in s.paths)
        if total > 20000:
            raise ValueError("Scene exceeds 20000 anchors; simplify semantic geometry")
        return self


class Glyph(VectorObject):
    character: str = Field(min_length=1, max_length=1)


class Lettering(Model):
    text: str = Field(min_length=1, max_length=80)
    width: int = Field(ge=64, le=4096)
    height: int = Field(ge=64, le=4096)
    background: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    glyphs: list[Glyph] = Field(min_length=1, max_length=80)
    export_svg: bool = False

    @model_validator(mode="after")
    def exact_copy(self):
        wanted = "".join(c for c in self.text if not c.isspace())
        if "".join(g.character for g in self.glyphs) != wanted:
            raise ValueError(
                "Provide one independently drawn glyph for each non-space character, in reading order"
            )
        self.to_scene()
        return self

    def to_scene(self):
        return VectorScene(
            title=self.text,
            width=self.width,
            height=self.height,
            background=self.background,
            export_svg=self.export_svg,
            objects=[
                VectorObject.model_validate(g.model_dump(exclude={"character"}))
                for g in self.glyphs
            ],
        )
