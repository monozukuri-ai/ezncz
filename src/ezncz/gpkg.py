"""Write source XY in typed GeoPackage tables using the GDAL driver."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

from .gis import _geometry, _properties, _source

if TYPE_CHECKING:
    from .document import Document, Pathish

_TABLES = {
    "Point": "ncz_points",
    "LineString": "ncz_lines",
    "Polygon": "ncz_polygons",
    None: "ncz_unplaced",
}
_FIELDS = (
    "record_id",
    "byte_offset",
    "layer_id",
    "layer",
    "ncz_type",
    "label",
    "class_name",
    "ref_key",
    "text",
    "details_json",
)


def write_geopackage(
    doc: Document, path: Pathish, *, source_crs, segments: int, overwrite: bool
) -> dict[str, int]:
    """Write in bounded batches. Save to a fresh local file before replacing a target."""
    target = Path(path)
    if target.exists() and not overwrite:
        raise FileExistsError(f"GeoPackage exists: {target}")
    source = _source(source_crs, segments)
    wkt = source.to_wkt()
    wgs84 = source.to_epsg() == 4326
    try:
        import numpy as np
        from pyogrio.raw import write
        from shapely.geometry import shape
    except ImportError as exc:
        raise ImportError("GeoPackage export requires ezncz[gpkg]") from exc

    def project(x, y):
        if wgs84 and not (-180 <= x <= 180 and -90 <= y <= 90):
            raise ValueError("coordinates outside the WGS 84 range, check source_crs")
        return (x, y)

    buffers: defaultdict[str | None, list[tuple]] = defaultdict(list)
    counts: Counter[str] = Counter()

    def flush(kind):
        rows = buffers[kind]
        name = _TABLES[kind]
        if not rows:
            return
        columns = list(zip(*rows))
        geometry = np.asarray(columns[0], dtype=object) if kind else None
        fields = [
            np.asarray(column, dtype=np.int64 if i < 3 else object)
            for i, column in enumerate(columns[1:])
        ]
        write(
            str(tmp),
            geometry,
            fields,
            _FIELDS,
            layer=name,
            driver="GPKG",
            geometry_type=kind,
            crs=wkt if kind else None,
            append=counts[name] > 0,
        )
        counts[name] += len(rows)
        rows.clear()

    with TemporaryDirectory(dir=target.parent) as folder:
        tmp = Path(folder) / "drawing.gpkg"
        for e in doc:
            geom = _geometry(e, segments, project)
            kind = geom["type"] if geom else None
            wkb = shape(geom).wkb if geom else None
            details = _properties(e)
            for key in (
                "offset",
                "layer_id",
                "layer",
                "type",
                "label",
                "class_name",
                "key",
            ):
                details.pop(key, None)
            text = details.pop("text", None)
            extra = (
                json.dumps(details, ensure_ascii=False, allow_nan=False)
                if details
                else None
            )
            rows = buffers[kind]
            rows.append(
                (
                    wkb,
                    e.record_index,
                    e.offset,
                    e.layer_id,
                    e.layer,
                    e.type,
                    e.label or None,
                    e.class_name,
                    e.key,
                    text,
                    extra,
                )
            )
            if len(rows) == 4096:
                flush(kind)
        for kind in buffers:
            flush(kind)
        if not counts:
            raise ValueError("cannot write a GeoPackage with no records")
        tmp.replace(target)
    return dict(counts)
