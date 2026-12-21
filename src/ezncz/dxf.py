"""DXF exchange using ezdxf. Geometry stays in the source drawing units."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from math import degrees, tau
from typing import TYPE_CHECKING

from .model import (
    Arc,
    Circle,
    Curve,
    Entity,
    Insert,
    Line,
    Point,
    Point3,
    Polyline,
    SmartObject,
    Symbol,
    TableEntry,
    Text,
    Triangle,
    Unknown,
)
from .styles import dashes, drawing_palette, layer_rgb

if TYPE_CHECKING:
    from .document import Document, Pathish


@dataclass
class DxfReport:
    """Counts refer to source objects in the selected space, excluding block bodies."""

    written: int = 0
    skipped: Counter = field(default_factory=Counter)
    approximations: Counter = field(default_factory=Counter)
    layer_names: dict[int, str] = field(default_factory=dict)


def _unique(raw: str, fallback: str, used: set[str]) -> str:
    name = re.sub(r'[\x00-\x1f<>/\\":;?*|,=\x60]', "_", raw).strip()[:225] or fallback
    candidate = name
    i = 1
    while candidate.casefold() in used:
        candidate = f"{name}_{i}"
        i += 1
    used.add(candidate.casefold())
    return candidate


def _clean(value: str) -> str:
    return re.sub(r"[\x00-\x1f]", " ", value)


def _xdata(e: Entity) -> list[tuple[int, str | int]]:
    # All text is single-line. Keep identifiers short for DXF XDATA group 1000.
    data: list[tuple[int, str | int]] = [
        (1000, e.type),
        (1071, e.offset),
        (1071, e.layer_id),
    ]
    for key, value in (("label", e.label), ("class", e.class_name), ("key", e.key)):
        if value:
            data.append(
                (1000, _clean(f"{key}={value}").encode()[:250].decode(errors="ignore"))
            )
    if isinstance(e, Symbol):
        data.append((1000, f"symbol={e.library}/{e.code}"))
    if isinstance(e, Polyline) and e.path_value:
        data.append((1000, f"path_value={e.path_value}"))
    if isinstance(e, SmartObject) and e.owner:
        data.append((1000, _clean(f"owner={e.owner}")[:60]))
    return data


class _Writer:
    def __init__(self, doc: Document, flat: bool, xdata: bool):
        try:
            import ezdxf
        except ImportError as exc:
            raise ImportError("DXF export requires ezncz[dxf]") from exc

        self.src = doc
        self.flat = flat
        self.xdata = xdata
        self.dxf = ezdxf.new("R2010", units=0)
        if xdata:
            self.dxf.appids.add("EZNCZ")
        self.report = DxfReport()
        self.palette = drawing_palette(doc.layers)
        self.layer_names = {"defpoints", "0"}
        self.block_names = {block.name.casefold() for block in self.dxf.blocks}
        self.line_types: dict[int, str] = {}
        self.blocks: dict[int, str] = {}
        self.building: set[int] = set()
        self.symbols: dict[tuple[int, int], str] = {}
        self.definitions: dict[str, int | None] = {}
        for i, block in enumerate(doc.definitions):
            self.definitions[block.name] = (
                i if block.name not in self.definitions else None
            )
        for layer in doc.layers:
            if layer.name == "0" and "0" not in self.report.layer_names.values():
                name = "0"
                target = self.dxf.layers.get("0")
            else:
                name = _unique(layer.name, f"Layer_{layer.id}", self.layer_names)
                target = self.dxf.layers.add(name, color=7)
            self.report.layer_names[layer.id] = name
            if (rgb := layer_rgb(layer)) is not None:
                target.rgb = rgb

    def _attr(self, e: Entity) -> dict:
        if e.layer_id not in self.report.layer_names:
            name = _unique(e.layer, f"Layer_{e.layer_id}", self.layer_names)
            self.report.layer_names[e.layer_id] = name
            self.dxf.layers.add(name, color=7)
        attrs: dict = {"layer": self.report.layer_names[e.layer_id]}
        if (rgb := self.palette.get(e.style.color_index)) is not None:
            attrs["true_color"] = int.from_bytes(bytes(rgb), "big")
        style = e.style.line_style
        if pattern := dashes(self.src.metadata.line_styles, style):
            if style not in self.line_types:
                name = f"NCZ_LINE_{style}"
                self.dxf.linetypes.add(
                    name,
                    [sum(map(abs, pattern)), *pattern],
                    description=_clean(self.src.metadata.line_styles[style].name),
                )
                self.line_types[style] = name
            attrs["linetype"] = self.line_types[style]
        return attrs

    def _symbol(self, e: Symbol) -> str:
        key = e.library, e.code
        if key not in self.symbols:
            name = _unique(
                f"NCZ_SYMBOL_{e.library}_{e.code}", "SYMBOL", self.block_names
            )
            block = self.dxf.blocks.new(name)
            by_block = {"color": 0}
            block.add_circle((0, 0), 0.38, dxfattribs=by_block)
            block.add_line((-0.5, 0), (0.5, 0), dxfattribs=by_block)
            block.add_line((0, -0.5), (0, 0.5), dxfattribs=by_block)
            self.symbols[key] = name
        return self.symbols[key]

    def _definition(self, name: str) -> str | None:
        idx = self.definitions.get(name)
        if idx is None or idx in self.building or len(self.building) >= 32:
            return None
        if idx not in self.blocks:
            self.building.add(idx)
            block_name = _unique(name, f"NCZ_DEF_{idx}", self.block_names)
            block = self.dxf.blocks.new(block_name)
            for child in self.src.catalog.decode(definition=idx):
                if self._write(block, child) is None:
                    self.report.approximations["omitted_definition_member"] += 1
            self.building.remove(idx)
            self.blocks[idx] = block_name
        return self.blocks[idx]

    def _write(self, space, e: Entity):
        if isinstance(e, (TableEntry, Unknown)):
            return None
        attrs = self._attr(e)
        pts = e.points
        if self.flat:
            pts = tuple(Point3(x, y, 0.0) for x, y, _ in pts)
        p = pts[0]
        if isinstance(e, Point):
            item = space.add_point(p, dxfattribs=attrs)
        elif isinstance(e, Line):
            item = space.add_line(p, pts[1], dxfattribs=attrs)
        elif isinstance(e, Arc) and e.sweep < tau:
            item = space.add_arc(
                p,
                e.radius,
                degrees(e.start_angle),
                degrees(e.end_angle),
                dxfattribs=attrs,
            )
        elif isinstance(e, Circle):
            if e.radius == 0:
                return None
            item = space.add_circle(p, e.radius, dxfattribs=attrs)
        elif isinstance(e, Text):
            attrs["insert"] = p
            if e.style.width_factor:
                attrs["width"] = e.style.width_factor
            item = space.add_text(
                _clean(e.text),
                height=e.height,
                rotation=degrees(e.rotation),
                dxfattribs=attrs,
            )
        elif isinstance(e, Symbol):
            if e.size == 0:
                return None
            attrs.update(xscale=e.size, yscale=e.size, rotation=degrees(e.rotation))
            item = space.add_blockref(self._symbol(e), p, dxfattribs=attrs)
        elif isinstance(e, Triangle):
            item = space.add_3dface(pts, dxfattribs=attrs)
        elif isinstance(e, Insert):
            name = self._definition(e.name)
            if name is None:
                return None
            attrs.update(
                xscale=e.scale_x, yscale=e.scale_y, rotation=degrees(e.rotation)
            )
            item = space.add_blockref(name, p, dxfattribs=attrs)
        elif isinstance(e, SmartObject):
            # Preserve placement without inventing parcel outlines from extents.
            item = space.add_point(p, dxfattribs=attrs)
        else:
            if e.closed and pts[0] == pts[-1]:
                pts = pts[:-1]
            if all(q[2] == p[2] for q in pts):
                attrs["elevation"] = p[2]
                item = space.add_lwpolyline(
                    (q[:2] for q in pts), format="xy", close=e.closed, dxfattribs=attrs
                )
            else:
                item = space.add_polyline3d(pts, close=e.closed, dxfattribs=attrs)
        if self.xdata:
            item.set_xdata("EZNCZ", _xdata(e))
        return item

    def save(self, path: Pathish) -> DxfReport:
        space = self.dxf.modelspace()
        for e in self.src:
            item = self._write(space, e)
            if item is None:
                self.report.skipped[e.type] += 1
                continue
            self.report.written += 1
            if e.type in {"SYMBOL", "CLOTHOID", "SMART_OBJECT"}:
                self.report.approximations[e.type] += 1
            if isinstance(e, Curve) and any(
                a == b == 1 for a, b in zip(e.vertex_flags, e.vertex_flags[1:])
            ):
                self.report.approximations["curve_label_gaps"] += 1
            if e.style.line_style and not dashes(
                self.src.metadata.line_styles, e.style.line_style
            ):
                self.report.approximations["complex_line_style"] += 1
            if e.style.color_index and e.style.color_index not in self.palette:
                self.report.approximations["unmapped_color"] += 1
            if not self.flat and any(abs(p.z) > 1e6 for p in e.points):
                self.report.approximations["extreme_z_retained"] += 1
        bounds = self.src.bounds
        if bounds is not None:
            x, y, r, t = bounds
            space.dxf.extmin = (x, y, 0)
            space.dxf.extmax = (r, t, 0)
            self.dxf.set_modelspace_vport(
                max(t - y, (r - x) * 0.7, 1e-6) * 1.1, ((x + r) / 2, (y + t) / 2)
            )
        self.dxf.saveas(path)
        return self.report


def write_dxf(
    doc: Document, path: Pathish, *, flat: bool = False, xdata: bool = True
) -> DxfReport:
    """Write R2010 DXF. Use flat=True to explicitly discard elevation."""
    return _Writer(doc, flat, xdata).save(path)
