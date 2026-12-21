import json
import math
from contextlib import closing
from struct import pack, pack_into
from xml.etree import ElementTree

import pytest
from samples import (
    block,
    definition,
    drawing,
    example,
    insert,
    layers,
    meta,
    name,
    path,
    record,
    smart_fields,
    text,
    xyz,
)

import ezncz as n
from ezncz.cli import main


def test_preview_escape_and_offline_html(tmp_path):
    unsafe = '</text><script>throw 1</script> & "Ş" @@LAYERS@@'
    doc = n.read(drawing(layers("Ç<0>"), text(unsafe), record(2, xyz(13, 35))))
    svg = doc.to_svg(tmp_path / "p.svg")
    assert svg == (tmp_path / "p.svg").read_text(encoding="utf-8")
    root = ElementTree.fromstring(svg)
    assert root.find(".//{*}text").text == unsafe
    assert not root.findall(".//{*}script")
    assert root.find(".//{*}path") is not None
    doc.to_html(tmp_path / "p.html", title="</title><script>oops</script>")
    html = (tmp_path / "p.html").read_text(encoding="utf-8")
    assert html.count("<script>") == 1 and "</text><script>" not in html
    assert 'src="http' not in html and "Ç&lt;0&gt;" in html
    assert "@@LAYERS@@" in html and "@@DRAWING@@" not in html
    with pytest.raises(ValueError):
        doc.to_svg(width=10)


def test_svg_axes_arc_and_empty_selection():
    doc = n.read(example())
    svg = doc.to_svg(width=500, height=300, labels=True)
    root = ElementTree.fromstring(svg)
    assert root.attrib["viewBox"] == "0 0 500 300"
    assert "100/1" in svg and "P.1" in svg
    assert any("A" in p.attrib["d"] for p in root.findall(".//{*}path"))
    assert len(root.findall(".//{*}g[@id]")) == 3
    assert float(root.attrib["data-scale"]) == pytest.approx(9.2)
    line = root.find(".//{*}g[@id='layer-1']/{*}path")
    assert line.attrib["d"] == "M20 242L480 58"
    ElementTree.fromstring(n.read(example(), layers=[])._repr_svg_())


def test_pdf(tmp_path):
    pytest.importorskip("cairosvg")
    out = tmp_path / "drawing.pdf"
    n.read(example()).to_pdf(out)
    assert out.read_bytes().startswith(b"%PDF-")


def test_dxf_round_trip(tmp_path):
    ezdxf = pytest.importorskip("ezdxf")
    out = tmp_path / "drawing.dxf"
    original = n.read(example())
    report = original.to_dxf(out)
    assert (
        report.written == 7
        and not report.skipped
        and report.approximations == {"SYMBOL": 1}
    )
    dxf = ezdxf.readfile(out)
    audit = dxf.audit()
    assert not audit.errors and not audit.fixes and dxf.units == 0
    p, seg, parcel, t, c, a, s = dxf.modelspace()
    assert tuple(p.dxf.location) == (10, 30, 1) and p.dxf.layer == "0"
    assert tuple(seg.dxf.end) == (60, 50, 2) and seg.dxf.layer == "PARSEL"
    assert seg.get_xdata("EZNCZ")[1].value == original.query("line")[0].offset
    assert parcel.dxftype() == "LWPOLYLINE" and parcel.closed
    assert list(parcel.vertices()) == [(10, 30), (60, 30), (60, 50), (10, 50)]
    assert [v.value for v in parcel.get_xdata("EZNCZ")][3:] == [
        "label=100/1",
        "class=ADA",
        "key=0001",
    ]
    assert t.dxf.text == "İğde Sokak" and t.dxf.rotation == pytest.approx(
        math.degrees(0.25)
    )
    assert c.dxf.radius == 2
    assert a.dxf.end_angle == pytest.approx(math.degrees(1.5))
    assert s.dxf.name == "NCZ_SYMBOL_2_300" and s.dxf.xscale == 3


def test_style_palette_and_dash_pattern_in_dxf_and_svg(tmp_path):
    ezdxf = pytest.importorskip("ezdxf")
    lex = bytearray(264)
    pack_into("<I", lex, 4, 1)
    lex[63:66] = bytes([65, 47, 81])
    dash = bytearray(219)
    dash[82:93] = name("KESİK", 11)
    dash[93] = 2
    pack_into("<ff", dash, 104, 3, -1)
    src = n.read(
        drawing(
            layers("Sınır"),
            meta("LEX.ST2", lex),
            block(8, bytes(219) + dash),
            record(2, xyz(60, 50, 1), style=1, color=4),
            record(2, xyz(50, 40, 1), style=97, color=248),
        )
    )
    root = ElementTree.fromstring(src.to_svg(width=500, height=300))
    seg, plain = root.findall(".//{*}path")
    assert seg.attrib["stroke-dasharray"] == "27.6 9.2"
    assert seg.attrib["color"] == "#412f51"
    assert "stroke-dasharray" not in plain.attrib
    out = tmp_path / "style.dxf"
    result = src.to_dxf(out)
    assert result.approximations == {"complex_line_style": 1, "unmapped_color": 1}
    dxf = ezdxf.readfile(out)
    first, second = dxf.modelspace()
    assert dxf.layers.get("Sınır").rgb == first.rgb == (65, 47, 81)
    assert first.dxf.linetype == "NCZ_LINE_1"
    assert dxf.linetypes.get("NCZ_LINE_1").simplified_line_pattern() == (3, 1)
    assert second.dxf.linetype == "BYLAYER"
    assert not dxf.audit().errors


def test_fallback_palette_rows_and_unknown_indices():
    from ezncz.styles import drawing_palette, palette

    first = {i: palette(i) for i in range(1, 16)}
    assert first[1] == (0, 0, 255) and first[5] == (255, 128, 0)
    # Rows 1-5 of these columns are the first-row colour, darker by 36 a row.
    for column in (1, 2, 3, 4, 5, 9, 10):
        for row in range(1, 6):
            factor = (255 - 36 * row) / 255
            expected = tuple(round(v * factor) for v in first[column])
            assert palette(16 * row + column) == expected
    assert palette(17) == (0, 0, 219) and palette(66) == (0, 111, 0)
    assert [palette(i) for i in (16, 32, 48, 64, 80)] == [
        (v, v, v) for v in (0, 102, 153, 204, 255)
    ]
    # Shared by layers of several publishers.
    assert palette(122) == (215, 28, 120) and palette(251) == (117, 192, 239)
    # No entry: by layer (0), columns without evidence, pairs seen with one
    # publisher only, and unseen indices.
    assert [palette(i) for i in (0, 22, 23, 29, 43, 96, 153, 248)] == [None] * 8
    assert palette(None) is None
    # A drawing's own unambiguous layer colour takes precedence.
    lex = bytearray(264)
    pack_into("<I", lex, 4, 1)
    lex[63:66] = bytes([1, 2, 3])
    own = n.scan(drawing(layers("A"), meta("LEX.ST2", lex)))
    assert own.layers[0].color_index == 4
    assert drawing_palette(own.layers)[4] == (1, 2, 3)
    assert drawing_palette(own.layers)[17] == (0, 0, 219)


def test_dxf_dimensions_omissions_and_flattening(tmp_path):
    ezdxf = pytest.importorskip("ezdxf")
    out = tmp_path / "three.dxf"
    data = drawing(
        layers("a/b", "a:b"),
        path([(1, 2, 4), (4, 7, 3), (2, 8, -1), (1, 2, 4)], layer=1, path_value=6.4),
        record(12, xyz(2, 3, 4) + xyz(1, 4, 5)),
        record(6, pack("<ffB", 0, 1, 2)),
        record(99),
        record(3, pack("<d", 0)),
        smart_fields(),
    )
    doc = n.read(data)
    report = doc.to_dxf(out)
    assert report.layer_names == {0: "a_b", 1: "a_b_1"}
    assert report.skipped == {"SYMBOL": 1, "CIRCLE": 1, "UNKNOWN": 1}
    assert report.approximations == {"SMART_OBJECT": 1}
    poly, tri, smart = ezdxf.readfile(out).modelspace()
    assert poly.is_3d_polyline and poly.is_closed
    assert poly.get_xdata("EZNCZ")[-1].value == "path_value=6.4"
    assert [tuple(v) for v in poly.points()] == [(1, 2, 4), (4, 7, 3), (2, 8, -1)]
    assert tri.dxftype() == "3DFACE" and smart.dxftype() == "POINT"
    doc.to_dxf(out, flat=True, xdata=False)
    poly, tri, smart = ezdxf.readfile(out).modelspace()
    assert poly.dxftype() == "LWPOLYLINE" and poly.closed and poly.dxf.elevation == 0
    assert all(p.z == 0 for p in tri.wcs_vertices())
    assert not smart.has_xdata("EZNCZ")


def test_definition_expansion_mirroring_and_cycles(tmp_path):
    ezdxf = pytest.importorskip("ezdxf")
    data = drawing(
        layers("0"),
        definition("B", record(2, xyz(20, 40)), insert("B")),
        definition("b", insert("B")),
        block(23),
        insert("b", sy=-1),
        insert("absent"),
    )
    doc = n.read(data, strict=True)
    out = tmp_path / "defs.dxf"
    report = doc.to_dxf(out)
    assert report.written == 1 and report.skipped == {"INSERT": 1}
    assert report.approximations == {"omitted_definition_member": 1}
    dxf = ezdxf.readfile(out)
    assert not dxf.audit().errors
    ref = dxf.modelspace()[0]
    assert ref.dxf.yscale == -1
    child = dxf.blocks.get(ref.dxf.name)[0]
    assert child.dxf.name.casefold() != ref.dxf.name.casefold()
    assert dxf.blocks.get(child.dxf.name)[0].dxftype() == "LINE"
    assert doc.to_svg().count("<path") == 1


def test_geojson_explicit_projection_winding_and_geometry(tmp_path):
    pytest.importorskip("pyproj")
    doc = n.read(
        drawing(
            layers("0"),
            path(
                [(10, 30, 0), (10, 31, 0), (11, 31, 0), (11, 30, 0)],
                "100/1",
                1,
                attrs=("PARSEL", "1"),
            ),
            record(4, pack("<fff", 5, 0, 1.5)),
            record(3, pack("<d", 2)),
            record(66),
            smart_fields(),
        )
    )
    out = tmp_path / "map.geojson"
    fc = doc.to_geojson(out, source_crs="EPSG:4326", segments=16)
    assert "crs" not in fc and fc["type"] == "FeatureCollection"
    assert json.loads(out.read_text("utf-8")) == fc
    poly, arc, circle, unknown, smart = fc["features"]
    assert poly["properties"]["label"] == "100/1" and poly["properties"]["key"] == "1"
    assert poly["properties"]["area_xy"] == 1
    assert poly["properties"]["length_xy"] == 4
    assert poly["geometry"]["coordinates"] == [
        [[10, 30], [11, 30], [11, 31], [10, 31], [10, 30]]
    ]
    assert (
        arc["geometry"]["type"] == "LineString"
        and len(arc["geometry"]["coordinates"]) == 5
    )
    assert (
        circle["geometry"]["type"] == "Polygon"
        and len(circle["geometry"]["coordinates"][0]) == 17
    )
    assert unknown["geometry"] is None and smart["properties"]["properties"][
        "adi"
    ].startswith("İst")
    merc = n.read(drawing(record(1, b"\0", pos=(1113194.9079327357, 0, 4))))
    assert merc.to_geojson(source_crs=3857)["features"][0]["geometry"][
        "coordinates"
    ] == pytest.approx([10, 0])
    with pytest.raises(ValueError, match="range"):
        merc.to_geojson(source_crs=4326)
    with pytest.raises(ValueError, match="projected"):
        merc.to_geojson(source_crs=4978)
    with pytest.raises(ValueError, match="segments"):
        doc.to_geojson(source_crs=4326, segments=0)


def test_geojson_requires_source_crs():
    doc = n.read(example())
    with pytest.raises(TypeError):
        doc.to_geojson()
    with pytest.raises(ValueError, match="source_crs"):
        doc.to_geojson(source_crs=None)


def test_cli_inspection_conversion_and_errors(tmp_path, capsys):
    src = tmp_path / "test.ncz"
    src.write_bytes(example())
    assert main(["info", str(src), "--decode"]) == 0
    info = json.loads(capsys.readouterr().out)
    assert info["layers"][1]["name"] == "PARSEL" and info["geometry"]["SYMBOL"] == 1
    svg = tmp_path / "test.svg"
    argv = ["convert", str(src), str(svg), "--strict", "--layer", "YAZI"]
    assert main(argv) == 0
    content = svg.read_text(encoding="utf-8")
    assert "İğde" in content and "layer-1" not in content
    with pytest.raises(SystemExit):
        main(argv)
    assert main([*argv, "--force"]) == 0
    for dest in [src, tmp_path / "test.xyz", tmp_path / "test.geojson"]:
        with pytest.raises(SystemExit):
            main(["convert", str(src), str(dest), "--force"])
    assert src.read_bytes() == example()
    assert main(["convert", str(src), str(svg), "--force", "--layer", "ZZZ"]) == 1
    assert "unknown NCZ layer" in capsys.readouterr().err
    assert main(["info", str(svg)]) == 1


def test_geopackage_source_grid_and_null_geometry(tmp_path):
    import sqlite3

    pyogrio = pytest.importorskip("pyogrio")
    shapely = pytest.importorskip("shapely")
    pytest.importorskip("pyproj")
    out = tmp_path / "source.gpkg"
    data = drawing(
        layers("İmar"),
        record(1, b"\0", pos=(485201, 4418500, 85)),
        record(2, xyz(485205, 4418500), pos=(485201, 4418500)),
        path(
            [(485201, 4418500, 85), (485205, 4418500, 80), (485205, 4418510, 84)],
            "100/1",
            1,
            path_value=21.13,
            attrs=("ADA", "0001"),
        ),
        text("Çığ", pos=(-1e30, 1e30), attrs=("", "@TAB1")),
        smart_fields(),
    )
    doc = n.read(data)
    result = doc.to_geopackage(out, source_crs=5254)
    assert result == {
        "ncz_points": 2,
        "ncz_lines": 1,
        "ncz_polygons": 1,
        "ncz_unplaced": 1,
    }
    with closing(sqlite3.connect(out)) as db:
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute(
            "SELECT distinct srs_id FROM gpkg_geometry_columns"
        ).fetchall() == [(5254,)]
        assert db.execute("SELECT ref_key,text FROM ncz_unplaced").fetchone() == (
            "@TAB1",
            "Çığ",
        )
        assert db.execute(
            "SELECT layer,ref_key,label FROM ncz_polygons"
        ).fetchone() == ("İmar", "0001", "100/1")
        details = db.execute(
            "SELECT details_json FROM ncz_points WHERE ncz_type='SMART_OBJECT'"
        ).fetchone()[0]
        assert json.loads(details)["properties"]["adi"].startswith("İstanbul")
        metrics = json.loads(
            db.execute("SELECT details_json FROM ncz_polygons").fetchone()[0]
        )
        assert metrics["area_xy"] == 20 and metrics["path_value"] == 21.13
    m, _, geom, _ = pyogrio.raw.read(out, layer="ncz_points")
    assert m["crs"] == "EPSG:5254"
    assert tuple(shapely.from_wkb(geom[0]).coords[0]) == (485201, 4418500)
    with pytest.raises(FileExistsError):
        doc.to_geopackage(out, source_crs=5254)
    before = out.read_bytes()
    with pytest.raises(ValueError):
        doc.to_geopackage(out, source_crs=4326, overwrite=True)
    assert before == out.read_bytes()
    assert (
        sum(
            n.read(example())
            .to_geopackage(out, source_crs=4326, overwrite=True)
            .values()
        )
        == 7
    )
    assert "ncz_unplaced" not in pyogrio.list_layers(out)[:, 0]


def test_geopackage_chunked_layers(tmp_path):
    pytest.importorskip("pyogrio")
    pytest.importorskip("shapely")
    pytest.importorskip("pyproj")
    out = tmp_path / "large.gpkg"
    a = record(1, b"\0")
    b = record(2, xyz(20, 40))
    doc = n.read(drawing((a + b) * 4097))
    assert doc.to_geopackage(out, source_crs=4326) == {
        "ncz_points": 4097,
        "ncz_lines": 4097,
    }
    import sqlite3

    with closing(sqlite3.connect(out)) as db:
        assert db.execute(
            "SELECT count(DISTINCT record_id) FROM ncz_points"
        ).fetchone() == (4097,)
        assert db.execute("SELECT max(record_id) FROM ncz_lines").fetchone() == (8193,)


def test_html_inspector_includes_gis_identifiers_and_escapes_attrs(tmp_path):
    data = drawing(
        layers("0"),
        path(
            [(1, 2, 3), (2, 2, 3), (2, 3, 3)],
            "1/2",
            1,
            attrs=('A"B', "<KEY>"),
            path_value=0.4,
        ),
    )
    target = tmp_path / "inspector.html"
    n.read(data).to_html(target)
    html = target.read_text(encoding="utf-8")
    assert 'data-class="A&quot;B"' in html and 'data-key="&lt;KEY&gt;"' in html
    assert 'data-vertices="3"' in html and 'data-info="POLYGON 1/2"' in html
    assert 'data-area="0.5"' in html and 'data-value="0.4"' in html
    assert 'data-length="3.41421"' in html
    assert "innerHTML" not in html


def test_cli_replacement_keeps_previous_output_on_failure(tmp_path, monkeypatch):
    src = tmp_path / "a.ncz"
    target = tmp_path / "a.svg"
    src.write_bytes(example())
    target.write_text("previous")

    def fail(_doc, path):
        path.write_text("partial")
        raise OSError("conversion failed")

    monkeypatch.setattr(n.Document, "to_svg", fail)
    assert main(["convert", str(src), str(target), "--force"]) == 1
    assert target.read_text() == "previous"
    assert set(tmp_path.iterdir()) == {src, target}
