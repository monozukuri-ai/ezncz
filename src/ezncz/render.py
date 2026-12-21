"""Dependency-free planar preview. Never load referenced files or run embedded content."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from html import escape
from math import degrees, isfinite, pi, tau
from pathlib import Path
from typing import TYPE_CHECKING

from .model import (
    Arc,
    Bounds,
    Circle,
    Curve,
    Entity,
    Insert,
    Point,
    Polygon,
    Polyline,
    SmartObject,
    Symbol,
    Text,
    Triangle,
)
from .styles import dashes, drawing_palette, layer_rgb

if TYPE_CHECKING:
    from .document import Document


def _escape(s: str) -> str:
    return escape(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", s))


def _color(rgb) -> str:
    """Keep drawing colors legible on white paper."""
    if rgb is None or min(rgb) > 225:
        return "#263848"
    r, g, b = rgb
    luminance = 0.2126 * r + 0.7152 * g + 0.0722 * b
    factor = min(1.0, 132 / max(luminance, 1))
    return "#{:02x}{:02x}{:02x}".format(*(int(v * factor) for v in rgb))


def _f(v: float) -> str:
    return f"{v:.5f}".rstrip("0").rstrip(".")


def _inspection_attrs(e: Entity) -> str:
    """Expose only selected display fields. Never embed smart XML or RTF."""
    ident = e.label or getattr(e, "text", "") or e.key or ""
    if isinstance(e, SmartObject):
        ident = e.properties.get("adi") or e.owner or "extent"
    if isinstance(e, Symbol):
        ident = f"{e.library}/{e.code}"
    if isinstance(e, Insert):
        ident = e.name
    attrs = [
        f'data-record="{e.record_index}"',
        f'data-info="{_escape((e.type + " " + ident).strip())}"',
        f'data-offset="{e.offset}"',
        f'data-xy="{_f(e.position.x)}  {_f(e.position.y)}"',
    ]
    if e.class_name:
        attrs.append(f'data-class="{_escape(e.class_name)}"')
    if e.key:
        attrs.append(f'data-key="{_escape(e.key)}"')
    if len(e.points) > 1:
        attrs.append(f'data-vertices="{len(e.points)}"')
    if isinstance(e, Circle):
        attrs.append(f'data-radius="{_f(e.radius)}"')
    if isinstance(e, Polyline):
        attrs.append(f'data-length="{_f(e.length_xy)}"')
        if e.path_value:
            attrs.append(f'data-value="{e.path_value}"')
    if isinstance(e, Polygon):
        attrs.append(f'data-area="{_f(e.area_xy)}"')
    return " ".join(attrs)


class _Canvas:
    def __init__(self, doc: Document, width: int, height: int, labels: bool | None):
        if not (32 <= width <= 32768 and 32 <= height <= 32768):
            raise ValueError("width and height must be between 32 and 32768")
        self.doc = doc
        self.width = int(width)
        self.height = int(height)
        x, y, r, t = doc.bounds or Bounds(0.0, 0.0, 1.0, 1.0)
        self.scale = 0.92 * min(width / max(r - x, 1e-12), height / max(t - y, 1e-12))
        if x == r and y == t:
            self.scale = 1.0
        self.origin = (
            (x + r) / 2 - width / (2 * self.scale),
            (y + t) / 2 + height / (2 * self.scale),
        )
        counts = doc.counts
        self.labels = (
            labels
            if labels is not None
            else (
                counts.get("TEXT", 0) == 0
                and counts.get("POINT", 0) + counts.get("POLYGON", 0) <= 300
            )
        )
        self.palette = drawing_palette(doc.layers)
        self.colors = {layer.id: _color(layer_rgb(layer)) for layer in doc.layers}
        self.layers: defaultdict[int, list[str]] = defaultdict(list)
        self.counts: Counter[int] = Counter()
        self._active: set[str] = set()
        self._members_left = 250_000

    def xy(self, x: float, y: float) -> tuple[float, float]:
        a, b = self.origin
        return (x - a) * self.scale, (b - y) * self.scale

    def _path(self, e: Entity) -> str:
        flags = e.vertex_flags if isinstance(e, Curve) else ()
        parts = []
        for i, p in enumerate(e.points):
            move = i == 0 or (flags and flags[i - 1] == flags[i] == 1)
            x, y = self.xy(p.x, p.y)
            parts.append(f"{'M' if move else 'L'}{_f(x)} {_f(y)}")
        if e.closed and not flags:
            parts.append("Z")
        return "".join(parts)

    def _insert(self, e: Insert, x: float, y: float) -> str:
        if e.name in self._active or len(self._active) >= 16:
            return ""
        try:
            block = self.doc.catalog.decode(definition=e.name)
        except KeyError:
            return ""
        self._members_left -= len(block)
        if self._members_left < 0:
            raise ValueError("preview exceeds block expansion limit")
        self._active.add(e.name)
        previous = self.origin
        self.origin = (0.0, 0.0)
        try:
            content = "".join(self._element(child) for child in block)
        finally:
            self.origin = previous
            self._active.remove(e.name)
        return (
            f'<g transform="translate({x} {y}) rotate({-degrees(e.rotation)}) '
            f'scale({e.scale_x} {e.scale_y})">{content}</g>'
        )

    def _element(self, e: Entity) -> str:
        if not e.points:
            return ""
        x, y = self.xy(e.position.x, e.position.y)
        attrs = ""
        rgb = self.palette.get(e.style.color_index)
        if rgb:
            attrs += f' color="{_color(rgb)}" stroke="currentColor"'
        if pattern := dashes(self.doc.metadata.line_styles, e.style.line_style):
            lengths = " ".join(_f(abs(v) * self.scale) for v in pattern)
            attrs += f' stroke-dasharray="{lengths}"'
        if isinstance(e, Text):
            if not e.text.strip():
                return ""
            font_size = _f(e.height * self.scale * 1.26)
            # The stored insertion is the baseline origin in the observed
            # layouts, including those with alignment byte M and R.
            angle = _f(-degrees(e.rotation))
            color = _color(rgb) if rgb else "currentColor"
            width = _f(e.style.width_factor or 1.0)
            return (
                f'<text transform="translate({_f(x)} {_f(y)}) rotate({angle}) scale({width} 1)" '
                f'font-size="{font_size}" fill="{color}" stroke="none" '
                f'xml:space="preserve">{_escape(e.text)}</text>'
            )
        if isinstance(e, Point):
            result = f'<circle cx="{_f(x)}" cy="{_f(y)}" r="1.65" fill="currentColor"{attrs}/>'
            if e.label and self.labels:
                result += self._label(x + 5, y - 6, e.label, 12)
            return result
        if isinstance(e, Arc) and e.sweep < tau:
            a, b = self.xy(*e.start[:2])
            c, d = self.xy(*e.end[:2])
            r = _f(e.radius * self.scale)
            return (
                f'<path d="M{_f(a)} {_f(b)}A{r} {r} 0 {int(e.sweep > pi)} 0 '
                f'{_f(c)} {_f(d)}"{attrs}/>'
            )
        if isinstance(e, Circle):
            if not e.radius:
                return ""
            return f'<circle cx="{_f(x)}" cy="{_f(y)}" r="{_f(e.radius * self.scale)}"{attrs}/>'
        if isinstance(e, Symbol):
            if not e.size:
                return ""
            size = max(1.2, self.scale * e.size / 2)
            r = _f(size * 0.76)
            return (
                f'<g transform="translate({_f(x)} {_f(y)}) rotate({_f(-degrees(e.rotation))})"{attrs}>'
                f'<circle r="{r}"/><path d="M-{_f(size)} 0H{_f(size)}M0 -{_f(size)}V{_f(size)}"/></g>'
            )
        if isinstance(e, Insert):
            return self._insert(e, x, y)
        if isinstance(e, SmartObject):
            if not e.bounds:
                return ""
            a, b = self.xy(e.bounds.min_x, e.bounds.max_y)
            c, d = self.xy(e.bounds.max_x, e.bounds.min_y)
            return (
                f'<rect x="{_f(a)}" y="{_f(b)}" width="{_f(c - a)}" height="{_f(d - b)}" '
                'stroke-dasharray="4 3" opacity=".65"/>'
            )
        if isinstance(e, Triangle):
            attrs += ' stroke-width=".42"'
        if isinstance(e, Polygon) and e.filled:
            attrs += ' fill="currentColor" fill-opacity=".13"'
        result = f'<path d="{self._path(e)}"{attrs}/>'
        if isinstance(e, Polygon) and e.label and self.labels and e.bounds:
            extent = e.bounds
            x, y = self.xy(
                (extent.min_x + extent.max_x) / 2, (extent.min_y + extent.max_y) / 2
            )
            size = min(
                17, (extent.max_x - extent.min_x) * self.scale / max(len(e.label), 1)
            )
            result += self._label(x, y, e.label, size, center=True)
        return result

    @staticmethod
    def _label(x: float, y: float, text: str, size: float, center: bool = False) -> str:
        return (
            f'<text x="{_f(x)}" y="{_f(y)}" text-anchor="{"middle" if center else "start"}" '
            f'font-size="{_f(size)}" fill="currentColor" stroke="none">{_escape(text)}</text>'
        )

    def draw(self, interactive: bool = False) -> str:
        for e in self.doc:
            s = self._element(e)
            if not s:
                continue
            self.counts[e.layer_id] += 1
            if interactive:
                s = f"<g {_inspection_attrs(e)}>{s}</g>"
            self.layers[e.layer_id].append(s)
        groups = []
        for i, shapes in self.layers.items():
            color = self.colors.get(i, "#263848")
            groups.append(
                f'<g id="layer-{i}" color="{color}" stroke="{color}">{"".join(shapes)}</g>'
            )
        x, y = self.origin
        if not all(map(isfinite, (x, y, self.scale))):
            raise ValueError("invalid drawing extent")
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.width}" height="{self.height}" '
            f'viewBox="0 0 {self.width} {self.height}" data-x="{x}" data-y="{y}" data-scale="{self.scale}" '
            'fill="none" stroke-linejoin="round" stroke-linecap="round" stroke-width="1.3" '
            'font-family="Arial, DejaVu Sans, sans-serif">'
            '<rect width="100%" height="100%" fill="white"/>'
            + "".join(groups)
            + "</svg>"
        )


def svg(
    doc: Document, *, width: int = 1440, height: int = 1000, labels: bool | None = None
) -> str:
    """Fit model space to a white SVG. Smart objects use dashed extents."""
    return _Canvas(doc, width, height, labels).draw()


def html(
    doc: Document,
    *,
    title: str = "Netcad drawing",
    width: int = 1440,
    height: int = 1000,
    labels: bool | None = None,
) -> str:
    canvas = _Canvas(doc, width, height, labels)
    drawing = canvas.draw(interactive=True)
    names = {layer.id: layer.name for layer in doc.layers}
    controls = []
    for i, count in sorted(canvas.counts.items()):
        name = _escape(names.get(i, f"Layer_{i}"))
        color = canvas.colors.get(i, "#263848")
        controls.append(
            f'<label><input type="checkbox" checked value="{i}">'
            f'<i style="background:{color}"></i><span title="{name}">{name}</span>'
            f"<small>{count:,}</small></label>"
        )
    template = Path(__file__).with_name("viewer.html").read_text(encoding="utf-8")
    total_layers = len(names.keys() | canvas.counts.keys())
    values = {
        "TITLE": _escape(title),
        "VERSION": _escape(doc.version or "NCZ"),
        "DRAWING": drawing,
        "LAYERS": "".join(controls),
        "COUNT": f"{len(doc):,}",
        "NUM_LAYERS": (
            str(total_layers)
            if len(controls) == total_layers
            else f"{len(controls)} / {total_layers}"
        ),
    }
    return re.sub(r"@@([A-Z_]+)@@", lambda m: values[m[1]], template)
