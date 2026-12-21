"""Python value types. Coordinates are (easting, northing, elevation)."""

from __future__ import annotations

from dataclasses import dataclass, field
from math import cos, sin, tau
from typing import Any, NamedTuple


class Point3(NamedTuple):
    x: float
    y: float
    z: float = 0.0


class Bounds(NamedTuple):
    min_x: float
    min_y: float
    max_x: float
    max_y: float


@dataclass(frozen=True, slots=True)
class ParseLimits:
    max_bytes: int = 512 * 1024 * 1024
    max_blocks: int = 4_000_000
    max_vertices: int = 20_000_000
    max_xml_bytes: int = 16 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class Header:
    version: str | None
    declared_size: int
    declared_count: int
    section_offsets: tuple[int, ...]
    bounds: Bounds | None
    viewport: Bounds | None


@dataclass(frozen=True, slots=True)
class Layer:
    """visible is the display state when the drawing was saved: bit 0 of the
    flags for 8.x producers, None where its meaning is not established."""

    id: int
    name: str
    flags: int
    visible: bool | None
    color_index: int | None
    line_style: int | None
    rgb: tuple[int, int, int] | None


@dataclass(frozen=True, slots=True)
class Block:
    kind: int
    offset: int
    declared_len: int
    size: int


@dataclass(frozen=True, slots=True)
class Record:
    block_index: int
    type_code: int
    layer_id: int
    definition: int | None
    extension: int | None


@dataclass(frozen=True, slots=True)
class Definition:
    name: str
    block_index: int
    first_record: int
    record_count: int


@dataclass(frozen=True, slots=True)
class Diagnostic:
    offset: int
    code: str
    message: str


@dataclass(frozen=True, slots=True)
class Projection:
    """Independent on-disk declarations. The numeric codes can disagree with the WKT."""

    projection_code: int | None
    datum_code: int | None
    zone: int | None
    semi_major: float | None
    semi_minor: float | None
    scale: float | None
    central_meridian: float | None
    false_easting: float | None
    false_northing: float | None
    datum_name: str | None
    projection_name: str | None
    mproj_epsg: int | None
    datum_epsg: int | None
    ref_epsg: int | None
    tiled_epsg: int | None
    wkt: str | None

    @property
    def projection(self) -> str | None:
        if self.projection_code is None:
            return self.projection_name
        return self.projection_name or {1: "Geographic", 2: "UTM 6°", 3: "TM 3°"}.get(
            self.projection_code
        )

    @property
    def datum(self) -> str | None:
        if self.datum_code is None or self.projection_code == 0:
            return self.datum_name
        return self.datum_name or {
            0: "WGS 84",
            1: "ITRF",
            4: "ED50",
            254: "ED50-HGK",
        }.get(self.datum_code)


@dataclass(frozen=True, slots=True)
class Column:
    name: str
    data_type: str | None
    primary_key: bool
    feature_class: str | None
    geometry_type: str | None


@dataclass(frozen=True, slots=True)
class Schema:
    source: str
    name: str
    columns: tuple[Column, ...]


@dataclass(frozen=True, slots=True)
class Reference:
    keyword: str
    name: str
    alias: str | None
    table: str | None
    active: bool


@dataclass(frozen=True, slots=True)
class Variable:
    name: str
    value: str
    display_name: str | None
    value_type: str | None
    category: str | None


@dataclass(frozen=True, slots=True)
class LineStyle:
    name: str
    description: str
    count: int
    pattern: tuple[float, ...]

    @property
    def dashes(self) -> tuple[float, ...]:
        """Only simple, alternating dash/gap patterns can be rendered directly."""
        if len(self.pattern) < 2 or len(self.pattern) % 2 or self.count < 0:
            return ()
        if all(0 < (-1) ** i * n < 1000 for i, n in enumerate(self.pattern)):
            return self.pattern
        return ()


@dataclass(frozen=True, slots=True)
class Metadata:
    named_blocks: dict[str, tuple[int, ...]]
    projection: Projection
    schemas: tuple[Schema, ...]
    references: tuple[Reference, ...]
    variables: tuple[Variable, ...]
    symbol_libraries: tuple[str, ...]
    fonts: tuple[str, ...]
    line_styles: tuple[LineStyle, ...]

    @classmethod
    def _from_native(cls, obj: dict) -> Metadata:
        return cls(
            {k: tuple(v) for k, v in obj["named_blocks"].items()},
            Projection(**obj["projection"]),
            tuple(
                Schema(t["source"], t["name"], tuple(Column(**c) for c in t["columns"]))
                for t in obj["schemas"]
            ),
            tuple(Reference(**r) for r in obj["references"]),
            tuple(Variable(**v) for v in obj["variables"]),
            tuple(obj["symbol_libraries"]),
            tuple(obj["fonts"]),
            tuple(
                LineStyle(v["name"], v["description"], v["count"], tuple(v["pattern"]))
                for v in obj["line_styles"]
            ),
        )


@dataclass(frozen=True, slots=True)
class Style:
    color_index: int
    line_style: int
    width_factor: float | None


@dataclass(frozen=True, slots=True)
class SmartField:
    name: str
    value: str = field(repr=False)
    type_code: int | None
    display_name: str | None
    flags: tuple[int, ...] | None


@dataclass(frozen=True, slots=True, kw_only=True)
class Entity:
    type: str
    type_code: int
    record_index: int
    offset: int
    layer_id: int
    layer: str
    bounds: Bounds | None
    style: Style
    points: tuple[Point3, ...] = field(repr=False)
    attributes: dict[str, str] = field(repr=False)
    label: str = ""

    @property
    def closed(self) -> bool:
        if self.type in {"POLYGON", "RECTANGLE", "MAP_SHEET", "TRIANGLE", "CIRCLE"}:
            return True
        return (
            self.type == "CURVE"
            and len(self.points) > 2
            and self.points[0][:2] == self.points[-1][:2]
        )

    @property
    def class_name(self) -> str | None:
        return self.attributes.get("class_name")

    @property
    def key(self) -> str | None:
        return self.attributes.get("key")

    @property
    def position(self) -> Point3:
        """Insertion, center, or first vertex of a placed entity."""
        if not self.points:
            raise ValueError(f"{self.type} has no position")
        return self.points[0]


@dataclass(frozen=True, slots=True)
class Point(Entity):
    pass


@dataclass(frozen=True, slots=True)
class Line(Entity):
    @property
    def start(self) -> Point3:
        return self.points[0]

    @property
    def end(self) -> Point3:
        return self.points[-1]


@dataclass(frozen=True, slots=True)
class Circle(Entity):
    radius: float

    @property
    def center(self) -> Point3:
        return self.position

    def at_angle(self, angle: float) -> Point3:
        x, y, z = self.center
        return Point3(x + self.radius * cos(angle), y + self.radius * sin(angle), z)


@dataclass(frozen=True, slots=True)
class Arc(Circle):
    start_angle: float
    end_angle: float

    @property
    def sweep(self) -> float:
        angle = self.end_angle - self.start_angle
        if (
            abs(angle) >= tau
            and abs(self.end_angle % tau - self.start_angle % tau) < 1e-12
        ):
            return tau
        return angle % tau

    @property
    def start(self) -> Point3:
        return self.at_angle(self.start_angle)

    @property
    def end(self) -> Point3:
        return self.at_angle(self.end_angle)


@dataclass(frozen=True, slots=True)
class Text(Entity):
    text: str
    height: float
    rotation: float
    alignment: int
    text_flags: int
    font_id: int


@dataclass(frozen=True, slots=True)
class Symbol(Entity):
    code: int
    library: int
    size: float
    rotation: float


@dataclass(frozen=True, slots=True)
class Polyline(Entity):
    """Type 7. path_value is the source field at +19, of uncertain meaning."""

    flags: int
    path_value: float | None
    length_xy: float

    @property
    def filled(self) -> bool:
        return bool(self.flags & 2)


@dataclass(frozen=True, slots=True)
class Polygon(Polyline):
    """A closed path with perimeter and absolute shoelace area in the source plane."""

    area_xy: float


@dataclass(frozen=True, slots=True)
class Clothoid(Entity):
    tangent: Point3
    sign: int
    length: float
    radius: float


@dataclass(frozen=True, slots=True)
class Curve(Entity):
    vertex_flags: tuple[int, ...] = field(repr=False)


@dataclass(frozen=True, slots=True)
class Rectangle(Entity):
    rotation: float


@dataclass(frozen=True, slots=True)
class MapSheet(Entity):
    pass


@dataclass(frozen=True, slots=True)
class Triangle(Entity):
    pass


@dataclass(frozen=True, slots=True)
class Insert(Entity):
    name: str
    rotation: float
    scale_x: float
    scale_y: float


@dataclass(frozen=True, slots=True)
class SmartObject(Entity):
    rotation: float
    scale: float
    owner: str | None
    fields: tuple[SmartField, ...] = field(repr=False)

    @property
    def properties(self) -> dict[str, str]:
        return {f.name: f.value for f in self.fields}


@dataclass(frozen=True, slots=True)
class TableEntry(Entity):
    """An unplaced graphical table member. Type code 2 is a separator."""

    text: str | None


@dataclass(frozen=True, slots=True)
class Unknown(Entity):
    reason: str


_CLASSES = {
    "POINT": Point,
    "LINE": Line,
    "CIRCLE": Circle,
    "ARC": Arc,
    "TEXT": Text,
    "SYMBOL": Symbol,
    "POLYLINE": Polyline,
    "POLYGON": Polygon,
    "CLOTHOID": Clothoid,
    "CURVE": Curve,
    "RECTANGLE": Rectangle,
    "MAP_SHEET": MapSheet,
    "TRIANGLE": Triangle,
    "INSERT": Insert,
    "SMART_OBJECT": SmartObject,
    "TABLE_ENTRY": TableEntry,
    "UNKNOWN": Unknown,
}


def _entity(obj: dict[str, Any], layers: tuple[Layer, ...]) -> Entity:
    g = obj.pop("geometry")
    index = obj["layer_id"]
    obj["layer"] = layers[index].name if index < len(layers) else f"Layer_{index}"
    if obj["bounds"] is not None:
        obj["bounds"] = Bounds(**obj["bounds"])
    obj["style"] = Style(**obj["style"])
    obj["attributes"] = obj["attributes"] or {}
    points: tuple[Point3, ...]
    if "position" in g:
        points = (Point3(*g.pop("position")),)
    elif "center" in g:
        points = (Point3(*g.pop("center")),)
    else:
        points = tuple(Point3(*p) for p in g.pop("points", ()))
    if "fields" in g:
        g["fields"] = tuple(SmartField(**f) for f in g["fields"])
    if "tangent" in g:
        g["tangent"] = Point3(*g["tangent"])
    if "vertex_flags" in g:
        g["vertex_flags"] = tuple(g["vertex_flags"])
    return _CLASSES[g["type"]](**obj, **g, points=points)
