"""GIS export from the CAD plane. CRS declarations in an NCZ can be ambiguous."""

from __future__ import annotations

import json
from collections.abc import Sequence
from itertools import pairwise
from math import ceil, fsum, tau
from pathlib import Path
from typing import TYPE_CHECKING

from .model import (
    Arc,
    Circle,
    Entity,
    Insert,
    Point3,
    Polygon,
    Polyline,
    SmartObject,
    Symbol,
    TableEntry,
    Text,
)

if TYPE_CHECKING:
    from .document import Document, Pathish


def _properties(e: Entity) -> dict:
    p = {"type": e.type, "layer": e.layer, "layer_id": e.layer_id, "offset": e.offset}
    if e.label:
        p["label"] = e.label
    p.update(e.attributes)
    if isinstance(e, (Text, TableEntry)):
        p["text"] = e.text
    if isinstance(e, Symbol):
        p.update(symbol_code=e.code, library=e.library, size=e.size)
    if isinstance(e, Insert):
        p.update(block=e.name, scale_x=e.scale_x, scale_y=e.scale_y)
    if isinstance(e, (Text, Symbol, Insert, SmartObject)):
        p["rotation"] = e.rotation
    if isinstance(e, SmartObject):
        p.update(
            owner=e.owner,
            properties={
                k: v for k, v in e.properties.items() if k not in {"rtfData", "XML"}
            },
        )
    if isinstance(e, Circle):
        p["radius"] = e.radius
    if isinstance(e, Arc):
        p.update(start_angle=e.start_angle, end_angle=e.end_angle)
    if isinstance(e, Polyline):
        # Measurements always refer to the NCZ plane, including in GeoJSON.
        p.update(path_value=e.path_value, length_xy=e.length_xy)
    if isinstance(e, Polygon):
        p["area_xy"] = e.area_xy
    return p


def _geometry(e: Entity, segments: int, project):
    pts: Sequence[Point3]
    if not e.points:
        return None
    if isinstance(e, Circle) and not e.radius:
        return None
    if isinstance(e, Arc):
        n = max(1, ceil(segments * e.sweep / tau))
        pts = [e.at_angle(e.start_angle + e.sweep * i / n) for i in range(n + 1)]
    elif isinstance(e, Circle):
        pts = [e.at_angle(tau * i / segments) for i in range(segments)]
    else:
        pts = e.points
    xy = [project(p.x, p.y) for p in pts]
    if len(xy) == 1:
        return {"type": "Point", "coordinates": xy[0]}
    if e.closed and e.type != "CURVE":
        if xy[-1] != xy[0]:
            xy.append(xy[0])
        # RFC 7946 exterior rings run counterclockwise. Translate before
        # summing to preserve accuracy for small parcels on large grids.
        x, y = xy[0]
        area = fsum(
            (a[0] - x) * (b[1] - y) - (a[1] - y) * (b[0] - x) for a, b in pairwise(xy)
        )
        if len(xy) >= 4 and area:
            if area < 0:
                xy.reverse()
            return {"type": "Polygon", "coordinates": [xy]}
    return {"type": "LineString", "coordinates": xy}


def _source(source_crs, segments: int):
    if source_crs is None:
        raise ValueError("source_crs is required for GIS output")
    if not isinstance(segments, int) or not 8 <= segments <= 4096:
        raise ValueError("segments must be an integer from 8 to 4096")
    try:
        from pyproj import CRS
    except ImportError as exc:
        raise ImportError("GIS export requires ezncz[gis]") from exc
    source = CRS.from_user_input(source_crs)
    if not (source.is_geographic or source.is_projected):
        raise ValueError("source_crs must be a geographic or projected CRS")
    return source


def geojson(
    doc: Document, path: Pathish | None, *, source_crs, segments: int = 96
) -> dict:
    """Convert XY to WGS 84. No assumption about the vertical datum is made."""
    source = _source(source_crs, segments)
    from pyproj import Transformer

    transformer = Transformer.from_crs(source, "EPSG:4326", always_xy=True)

    def project(x: float, y: float) -> list[float]:
        lon, lat = transformer.transform(x, y, errcheck=True)
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            raise ValueError("coordinates outside the WGS 84 range, check source_crs")
        return [lon, lat]

    features = [
        {
            "type": "Feature",
            "id": e.record_index,
            "geometry": _geometry(e, segments, project),
            "properties": _properties(e),
        }
        for e in doc
    ]
    result = {"type": "FeatureCollection", "features": features}
    if path is not None:
        with Path(path).open("w", encoding="utf-8") as stream:
            json.dump(
                result,
                stream,
                ensure_ascii=False,
                allow_nan=False,
                separators=(",", ":"),
            )
    return result
