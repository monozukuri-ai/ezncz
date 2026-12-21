"""Check local reference drawings, source-internal invariants and optional DXF readback."""

from __future__ import annotations

import argparse
import gc
import json
import math
from collections import Counter, defaultdict
from itertools import pairwise
from pathlib import Path
from struct import pack, unpack_from
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from fetch_corpus import DEFAULT_DIR, MANIFEST, check

import ezncz
from ezncz.styles import palette


def bounds(points):
    x, y, _ = zip(*points)
    return min(x), min(y), max(x), max(y)


def error(a, b):
    return max(abs(x - y) for x, y in zip(a, b, strict=True))


def check_containment(e, box, round_xy):
    # Some Çaykara extents have the precision of single-precision coordinates.
    # Round only for this comparison. Very thin boxes can also have extra padding.
    if round_xy:
        box = unpack_from("<4f", pack("<4f", *box))
    left, bottom, right, top = e.bounds
    x0, y0, x1, y1 = box
    assert max(left - x0, bottom - y0, x1 - right, y1 - top) <= 0.000101, (
        e.offset,
        box,
        e.bounds,
    )


def sampled_arc(e, n):
    return bounds(e.at_angle(e.start_angle + i * e.sweep / n) for i in range(n + 1))


def check_path(doc, e, tally):
    raw = doc.raw(e)
    start = 114 if raw[0] == 22 else 86
    assert e.path_value == unpack_from("<d", raw, start + 19)[0]
    pts = e.points + (e.points[:1] if e.closed else ())
    length = math.fsum(math.dist(a[:2], b[:2]) for a, b in pairwise(pts))
    assert math.isclose(e.length_xy, length, rel_tol=1e-12)
    if e.closed:
        # Integrate height over each directed edge, translated in Y for stability.
        y = pts[0].y
        area = abs(
            math.fsum(
                (b.x - a.x) * ((a.y - y) + (b.y - y)) / 2 for a, b in pairwise(pts)
            )
        )
        assert math.isclose(e.area_xy, area, rel_tol=1e-10, abs_tol=1e-7), (
            e.offset,
            e.area_xy,
            area,
        )
        if e.path_value:
            tally["polygons_with_value"] += 1
            tally["value_near_area"] += abs(e.path_value - area) < 0.01
    elif e.path_value:
        tally["open_paths_with_value"] += 1


def check_space(doc, tally, *, round_xy):
    for e in doc.query("LINE CIRCLE ARC POLYLINE POLYGON CURVE TRIANGLE RECTANGLE"):
        if e.type in {"LINE", "RECTANGLE"}:
            if e.type == "RECTANGLE":
                assert e.rotation == 0
            delta = error(e.bounds, bounds(e.points))
            assert delta < 1e-6, (e.offset, e.type, delta)
            if e.type == "LINE":
                tally["lines"] += 1
                tally["lines_exact"] += delta == 0
        elif e.type == "CIRCLE":
            x, y, r = e.center.x, e.center.y, e.radius
            assert e.bounds == (x - r, y - r, x + r, y + r), e.offset
            tally["circles"] += 1
        elif e.type == "ARC":
            check_containment(e, bounds((e.start, e.end)), round_xy)
            tally["arcs"] += 1
        elif e.type in {"POLYLINE", "POLYGON"}:
            check_containment(e, bounds(e.points), round_xy)
            check_path(doc, e, tally)
            tally["paths"] += 1
        else:
            assert e.bounds == bounds(e.points), (e.offset, e.type)
        if e.type == "CURVE":
            assert len(e.points) == len(e.vertex_flags)
            assert set(e.vertex_flags) <= {0, 1}
            tally["curve_vertices"] += len(e.points)
        elif e.type == "TRIANGLE":
            z = [p.z for p in e.points]
            assert unpack_from("<ff", doc.raw(e), 126) == (min(z), max(z))
            tally["triangles"] += 1
    for e in doc.query("SMART_OBJECT"):
        raw = doc.raw(e)
        assert unpack_from("<I", raw, 1)[0] + 86 == len(raw)
        assert unpack_from("<iI", raw, 110) == (-2, len(raw) - 110)
        assert raw[94:110] == raw[119:135]
        if e.owner is None:
            assert all(f.type_code is not None for f in e.fields)
            tally["typed_fields"] += len(e.fields)
        else:
            assert e.owner in {"CO_ScaleBar", "Lejant"} and "XML" in e.properties
            tally["property_bags"] += 1
    tally["spaces_with_extreme_z"] += sum(
        1 for d in doc.diagnostics if d.code == "extreme_z"
    )


def check_references(catalog, tally, *, round_xy):
    targets = {d.name: d for d in catalog.definitions}
    for i, d in enumerate(catalog.definitions):
        body = catalog.decode(definition=i, strict=True)
        assert len(body) == d.record_count
        if body:
            assert body.entities[0].record_index == d.first_record
            assert body.entities[-1].record_index == d.first_record + len(body) - 1
        for e in body.query("INSERT"):
            ref = targets[e.name]
            assert unpack_from("<I", body.raw(e), 125)[0] == ref.record_count
            assert len(catalog.decode(definition=e.name)) == ref.record_count
            tally["inserts"] += 1
            tally["mirrors"] += e.scale_x * e.scale_y < 0
        tally["zero_radius"] += sum(e.radius == 0 for e in body.query("CIRCLE"))
        check_space(body, tally, round_xy=round_xy)


def check_drawing(doc, name):
    if name in {"highway", "plan1", "plan2"}:
        # A sampled extent can end inside the true arc. Check that the observed
        # box is consistent with equal-angle sampling, without assuming a step.
        for e in doc.query("ARC"):
            assert any(
                error(e.bounds, sampled_arc(e, n)) < 1e-7 for n in range(1, 65)
            ), e.offset
    if name == "turkiye":
        assert doc.header.declared_count == 2669 and len(doc) == 2667
        assert doc.query("LINE")[0].start == (493782.926, 4383073.775, 0)
        for e in doc.query("LINE"):
            assert bounds(e.points) == e.bounds
        p = doc.projection
        assert (p.projection_code, p.datum_code, p.zone) == (3, 1, 33)
        assert len(doc.metadata.references) == 7
        for source, n, fields in [("CONMAN", 8, 101), ("NCDD", 7, 53)]:
            schemas = [s for s in doc.metadata.schemas if s.source == source]
            assert len(schemas) == n and sum(len(s.columns) for s in schemas) == fields
    elif name == "ornek_100":
        assert [e.label for e in doc.query("POLYGON")] == ["100/1", "100/2", "100/3"]
        assert all(e.position[:2] != (0, 0) for e in doc)
        assert all(
            e.flags == 0 and e.points[0] == e.points[-1] for e in doc.query("POLYGON")
        )
    elif name == "ornek_imar_projesi":
        assert doc.layers[-1].name == "SEMBOL"
        assert [e.radius for e in doc.query("ARC")] == [5, 5]
        assert all(
            e.flags & 1 and e.points[0] != e.points[-1] for e in doc.query("POLYGON")
        )
        assert doc.query("POLYGON")[0].attributes == {
            "class_name": "VT_ADA",
            "key": "101",
        }
        assert doc.projection.ref_epsg == 5254
    elif name == "highway":
        arc = next(e for e in doc.query("ARC") if e.offset == 32110604)
        for e, end in zip(doc.query("CLOTHOID"), [arc.end, arc.start], strict=True):
            assert math.dist(e.points[-1][:2], end[:2]) < 1e-7
    elif name == "parcel2":
        # The drawing prints (name, Y, X) in two columns of 19 actual survey points.
        text = [e.text for e in doc.tables["@TAB282567"] if e.type == "TEXT"]
        assert len(text) == 178 and text[:6] == ["NoktaNo", "Y", "X"] * 2
        points = {e.label: e.position for e in doc.query("POINT")}
        assert len(points) == 38
        for i in range(6, 120, 3):
            label, east, north = text[i : i + 3]
            p = points.pop(label)
            assert abs(p.x - float(east)) <= 0.005 and abs(p.y - float(north)) <= 0.005
        assert not points
    elif name == "paired1":
        assert len(doc.tables) == 34 and sum(map(len, doc.tables.values())) == 147
        assert sum(e.text is None for e in doc.query("TABLE_ENTRY")) == 7
    elif name in {"plan1", "plan2"}:
        assert (
            doc.query("MAP_SHEET")[0].label
            == {"plan1": "H43-C-08-C-3-A", "plan2": "H43-C-09-A-3-C"}[name]
        )


def check_dxf(doc, tally):
    import ezdxf

    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "check.dxf"
        result = doc.to_dxf(path)
        gc.collect()
        drawing = ezdxf.readfile(path)
    space = drawing.modelspace()
    assert len(space) == result.written
    assert result.written + sum(result.skipped.values()) == len(doc)
    assert set(result.skipped).issubset({"TABLE_ENTRY", "SYMBOL"})
    entities = (
        e
        for e in doc
        if e.type != "TABLE_ENTRY" and not (e.type == "SYMBOL" and e.size == 0)
    )
    for e, item in zip(entities, space, strict=True):
        tags = item.get_xdata("EZNCZ")
        assert (tags[0].value, tags[1].value, tags[2].value) == (
            e.type,
            e.offset,
            e.layer_id,
        )
        assert item.dxf.layer == result.layer_names[e.layer_id]
        if e.type in {"POINT", "SMART_OBJECT"}:
            assert tuple(item.dxf.location) == e.position
        elif e.type == "LINE":
            assert (tuple(item.dxf.start), tuple(item.dxf.end)) == e.points
        elif e.type in {"ARC", "CIRCLE"}:
            assert item.dxf.radius == e.radius and tuple(item.dxf.center) == e.center
            if e.type == "ARC" and e.sweep < math.tau:
                assert item.dxftype() == "ARC"
                assert math.dist(item.start_point, e.start) < 1e-7
                assert math.dist(item.end_point, e.end) < 1e-7
        elif e.type == "TRIANGLE":
            assert tuple(map(tuple, item.wcs_vertices()[:3])) == e.points
        elif item.dxftype() in {"POLYLINE", "LWPOLYLINE"}:
            source = (
                e.points[:-1] if e.closed and e.points[0] == e.points[-1] else e.points
            )
            pts = (
                item.vertices_in_wcs()
                if item.dxftype() == "LWPOLYLINE"
                else item.points()
            )
            assert e.closed == item.is_closed
            assert all(tuple(a) == b for a, b in zip(pts, source, strict=True))
            if isinstance(e, ezncz.Polyline) and e.path_value:
                assert tags[-1].value == f"path_value={e.path_value}"
        else:
            assert tuple(item.dxf.insert) == e.position
            if e.type == "TEXT":
                assert item.dxf.height == e.height
                assert item.dxf.rotation == math.degrees(e.rotation)
            elif e.type == "SYMBOL":
                assert item.dxf.xscale == item.dxf.yscale == e.size
                assert item.dxf.rotation == math.degrees(e.rotation)
    audit = drawing.audit()
    assert not audit.errors and not audit.fixes
    tally["dxf_written"] += result.written
    tally["dxf_extreme_z_retained"] += result.approximations["extreme_z_retained"]
    tally.update({f"omitted_{k}": v for k, v in result.skipped.items()})


def check_layers(c, row, tally, colors):
    # Producers from 8.0 on store the display state in bit 0 of the flags.
    major = c.version.split(".")[0]
    known = major.isdecimal() and int(major) >= 8
    for layer in c.layers:
        assert layer.visible == (bool(layer.flags & 1) if known else None)
        assert not layer.flags & 2
    tally["layers_hidden"] += sum(layer.visible is False for layer in c.layers)
    tally["layers_undecided"] += sum(layer.visible is None for layer in c.layers)
    # Drawings of one repository or site can share a layer template.
    url = urlsplit(row["page"])
    site = url.netloc.removeprefix("www.")
    if site == "github.com":
        site = "/".join([site, *url.path.split("/")[1:3]])
    if not c.version.endswith("-SAMPLE"):
        for layer in c.layers:
            if layer.color_index and layer.rgb is not None:
                colors[layer.color_index][layer.rgb].add(site)


def check_palette(colors):
    """Compare the fallback palette with the index/RGB pairs of all layer tables."""
    first = {i: palette(i) for i in range(1, 17)}
    exact = {i for i, found in colors.items() if palette(i) in found}
    shades = {
        16 * row + column: tuple(
            round(v * (255 - 36 * row) / 255) for v in first[column]
        )
        for row in range(1, 6)
        for column in (1, 2, 3, 4, 5, 9, 10)
    }
    grays = {32: 102, 48: 153, 64: 204, 80: 255}
    assert all(palette(i) == rgb for i, rgb in shades.items())
    assert all(palette(i) == (v, v, v) for i, v in grays.items())
    assert exact >= first.keys() | grays.keys()
    seen = exact & shades.keys()
    assert len(seen) == 13
    assert {i // 16 for i in seen} == {1, 2, 3, 4, 5}
    assert {i % 16 for i in seen} == {1, 2, 3, 4, 5, 9, 10}
    # Outside those rules, an entry is a color that two publishers share.
    rule = first.keys() | shades.keys() | grays.keys() | {255}
    shared = {
        i
        for i, found in colors.items()
        if i not in rule and max(map(len, found.values())) >= 2
    }
    assert shared == {i for i in range(256) if palette(i)} - rule
    assert all(len(colors[i][palette(i)]) >= 2 for i in shared)
    return len(shared)


def verify(row, directory, dxf, colors):
    path = directory / row["name"]
    check(path.read_bytes(), row)
    c = ezncz.scan(path)
    assert c.version == row["version"] and len(c.layers) == row["layers"]
    assert len(c.blocks) == row["blocks"]
    assert c.counts["gis"] == row["gis"]
    assert len(c.definitions) == row["definitions"]
    assert (
        c.counts["definitions"]
        == row["members"]
        == sum(d.record_count for d in c.definitions)
    )
    offset = 0
    special = 0
    raw = 0
    for b in c.blocks:
        assert b.offset == offset
        offset += b.size
        raw += b.kind in (21, 22)
        if b.size != 5 + b.declared_len:
            assert b.size == 86 + b.declared_len
            special += 1
    assert offset == c.file_size and raw == row["raw_geometry"]
    assert special == row["smart_extensions"]
    doc = c.decode(strict=True)
    assert doc.counts == row["model"]
    assert [d.code for d in doc.diagnostics] == row["diagnostics"]
    assert len(doc) + row["members"] == len(c.records)
    tally = Counter(
        files=1, model=len(doc), members=row["members"], gis=row["gis"], smart=special
    )
    check_layers(c, row, tally, colors)
    round_xy = path.stem in {"caykara1", "caykara2"}
    check_space(doc, tally, round_xy=round_xy)
    check_references(c, tally, round_xy=round_xy)
    check_drawing(doc, path.stem)
    if dxf:
        check_dxf(doc, tally)
    return tally


def main():
    if not __debug__:
        raise RuntimeError("run verification without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", type=Path, default=DEFAULT_DIR)
    parser.add_argument(
        "--dxf", action="store_true", help="also export, re-read and audit each DXF"
    )
    parser.add_argument(
        "names", nargs="*", help="filenames from tests/corpus.json, default all"
    )
    args = parser.parse_args()
    rows = json.loads(MANIFEST.read_text(encoding="utf-8"))
    if set(args.names) - {r["name"] for r in rows}:
        parser.error("unknown fixture name, see tests/corpus.json")
    totals = Counter()
    colors = defaultdict(lambda: defaultdict(set))
    for row in rows:
        if args.names and row["name"] not in args.names:
            continue
        print(row["name"], flush=True)
        totals.update(verify(row, args.dir, args.dxf, colors))
        gc.collect()
    if not args.names:
        totals["palette_shared_colors"] = check_palette(colors)
    print(json.dumps(totals, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
