import math
from struct import pack, pack_into

import pytest
from samples import (
    block,
    definition,
    drawing,
    example,
    extra,
    insert,
    layers,
    meta,
    name,
    path,
    record,
    smart,
    smart_fields,
    text,
    xyz,
)

import ezncz as n


def test_snapshot_and_public_api(tmp_path):
    file = tmp_path / "çizim.NCZ"
    file.write_bytes(example())
    other = n.readfile(file)
    c = n.scan(file)
    file.unlink()
    doc = c.decode(strict=True)
    assert not doc.diagnostics
    assert c.file_size == c.header.declared_size == len(example())
    assert c.header.declared_count == len(doc) == 7
    assert c.header.bounds == (10, 30, 70, 60)
    assert c.version == "8.5.0"
    assert [layer.name for layer in doc.layers] == ["0", "PARSEL", "YAZI"]
    assert [e.type for e in doc.query("line TEXT")] == ["LINE", "TEXT"]
    assert list(doc.query("*")[::-1]) == list(other.entities[::-1])
    assert len(c.records) == 7 and c.counts["gis"] == 2
    assert len(c.blocks) == 11
    assert c.blocks[3].offset == doc.entities[0].offset
    assert c.block_bytes(3) == c.record_bytes(0)
    assert c.decode_record(0) == doc.entities[0] == other.entities[0]
    assert doc.entities[0].label == "P.1"
    seg = doc.query("LINE")[0]
    assert (
        isinstance(seg, n.Line) and seg.start == (10, 30, 1) and seg.end == (60, 50, 2)
    )
    assert doc.raw(seg) == example()[seg.offset : seg.offset + 134]
    parcel = doc.query("POLYGON")[0]
    assert parcel.closed and parcel.filled and parcel.label == "100/1"
    assert parcel.attributes == {"class_name": "ADA", "key": "0001"}
    assert parcel.points[0] != parcel.points[-1]
    assert doc.bounds == (10, 30, 60, 50)
    t = doc.query("TEXT")[0]
    assert (t.text, t.font_id, t.rotation, t.height) == ("İğde Sokak", 3, 0.25, 2)
    symbol = doc.query("symbol")[0]
    assert (symbol.library, symbol.code, symbol.size) == (2, 300, 3)
    assert c.decode(layers=[]).bounds is None
    assert c.decode(layers=["PARSEL", 1]).counts == {
        "POLYGON": 1,
        "CIRCLE": 1,
        "LINE": 1,
        "ARC": 1,
    }
    assert list(doc.query("line", layers="PARSEL")) == [seg]
    assert len(n.read(example(), layers=2)) == 1
    assert list(doc.query("")) == []
    with pytest.raises(KeyError):
        c.decode(layers="parsel")
    with pytest.raises(IndexError):
        c.decode_record(1000)
    with pytest.raises(OSError):
        n.readfile(file)


def test_layer_display_state_for_8_x_producers():
    # samples.layers() numbers the flags 252, 253, 254: bit 0 alternates.
    shown = [layer.visible for layer in n.scan(example()).layers]
    assert shown == [False, True, False]
    for version in ("8.0.1.1687", "8.5.6.1095", "9.1.0.5"):
        c = n.scan(drawing(layers("A", "B"), version=version))
        assert [(x.flags, x.visible) for x in c.layers] == [(252, False), (253, True)]
    # Older producers store the same word, but what bit 0 means is not known.
    for version in ("7.6.0.511", "5.2.0.1035", "5.1.0.938N", "çizim"):
        c = n.scan(drawing(layers("A", "B"), version=version))
        assert [(x.flags, x.visible) for x in c.layers] == [(252, None), (253, None)]


def test_long_names_text_and_repeated_endpoint():
    points = [(5, 3, 0), (0, 0, 1), (3, 7, 2)]
    doc = n.read(
        drawing(
            layers("İÇ"),
            extra(1, "ÇçĞğİıÖöŞşÜü"),
            record(1, name("A")),
            extra(5, "çıkış"),
            text("giriş / "),
            extra(7, "100/1"),
            path(points + [points[0]], "1"),
            path(points, "road"),
        ),
        strict=True,
    )
    a, t, p, line = doc
    assert a.label == "ÇçĞğİıÖöŞşÜü"
    assert t.text == "giriş / çıkış"
    assert p.label == "100/1" and p.flags == 0 and p.closed and len(p.points) == 4
    assert line.type == "POLYLINE" and not line.closed and line.points[0] == (5, 3, 0)
    assert doc.catalog.records[0].extension == 3
    assert doc.catalog.block_bytes(3) == extra(1, a.label)


def test_polygon_area_and_length_use_original_plane_and_implicit_edges():
    # An unshifted shoelace sum can lose this lot on a large grid.
    x, y = 700_000_000, 400_000_000
    pts = [(x, y, 7), (x + 3, y, -9), (x + 3, y + 4, 10)]
    ring, reversed_ring, line, nonfinite = n.read(
        drawing(
            layers("0"),
            path(pts, flags=1, path_value=6.12, attrs=("YPARSEL", "1")),
            path((pts + [pts[0]])[::-1]),
            path(pts, path_value=19),
            path(pts, flags=1, path_value=math.nan),
        ),
        strict=True,
    )
    assert ring.area_xy == reversed_ring.area_xy == nonfinite.area_xy == 6
    assert ring.length_xy == reversed_ring.length_xy == 12
    assert ring.path_value == 6.12 and reversed_ring.path_value == 0
    assert nonfinite.path_value is None
    assert line.path_value == 19 and line.length_xy == 7 and not line.closed


def test_sample_short_layer_table_compact_arc_and_gis_slots():
    data = drawing(
        layers("0", "SEMBOL", short=True),
        record(4, pack("<fff", 5, 0, 1.5)),
        record(
            7,
            b"\0"
            + name("100/1", 14)
            + pack("<I8x", 1)
            + b"".join(pack("<ddd", y, x, 0) for x, y in [(1, 2), (2, 2), (2, 3)]),
            layer=1,
            attrs=("PARSEL", "0001"),
            sample=True,
        ),
        version="5.2.0.1000-SAMPLE",
    )
    doc = n.read(data, strict=True)
    assert doc.layers[1].color_index is None and doc.layers[1].name == "SEMBOL"
    assert doc.diagnostics[0].code == "short_layer_table"
    a, p = doc
    assert (a.radius, a.start_angle, a.end_angle) == (5, 0, 1.5)
    assert p.label == "100/1" and p.key == "0001" and p.type == "POLYGON"


@pytest.mark.parametrize(
    "start,end,sweep,extent",
    [
        (3 * math.pi / 2, math.pi / 2, math.pi, (10, 25, 15, 35)),
        (0, math.tau, math.tau, (5, 25, 15, 35)),
        (0, math.pi / 2, math.pi / 2, (10, 30, 15, 35)),
    ],
)
def test_arc_extents(start, end, sweep, extent):
    doc = n.read(drawing(record(4, pack("<d10xdd", 5, start, end))), strict=True)
    a = doc.entities[0]
    assert isinstance(a, n.Arc) and a.sweep == pytest.approx(sweep)
    assert doc.bounds == pytest.approx(extent)


def test_special_geometries():
    samples = [(0, 0, 0), (1, 2, 1), (3, 4, 1), (-1, -2, 0)]
    data = drawing(
        record(8, pack("<ddhddh", 30, 13, -1, 12.0, 30.0, -1)),
        record(
            9, bytes(36) + b"".join(pack("<ffB", dy, dx, f) for dx, dy, f in samples)
        ),
        record(10, name("D", 18) + pack("<ddf", 34, 12, math.pi / 2)),
        record(11, name("H43-C-08", 18), pos=(0, 0), box=(20, 21, 22, 23)),
        record(12, xyz(11, 31, 2) + xyz(12, 30, 3) + pack("<ff", 1, 3)),
    )
    spiral, curve, r, sheet, tri = n.read(data, strict=True)
    assert isinstance(spiral, n.Clothoid) and spiral.tangent == (13, 30, 1)
    assert spiral.points[0] == (10, 30, 1) and spiral.points[-1].y > 30
    assert sum(
        math.dist(a, b) for a, b in zip(spiral.points, spiral.points[1:])
    ) == pytest.approx(12, abs=1e-5)
    assert curve.points == ((10, 30, 1), (11, 32, 1), (13, 34, 1), (9, 28, 1))
    assert curve.vertex_flags == (0, 1, 1, 0)
    assert r.label == "D" and r.points[2] == pytest.approx((6, 32, 1))
    assert sheet.position == (20, 21, 0) and sheet.points[2] == (22, 23, 0)
    assert tri.closed and tri.points == ((10, 30, 1), (11, 31, 2), (12, 30, 3))


def test_smart_fields_and_binary_boundary():
    xml = '<NCXML NCOwner="Ölçek"/>'.encode() + b"\0"
    bag = smart(
        name("~~P~~", 11) + pack("<I", 1) + name("XML", 11) + pack("<I", len(xml)) + xml
    )
    d = n.read(drawing(smart_fields(), bag, text("end")), strict=True)
    a, b, t = d
    assert a.properties == {"adi": "İstanbul " * 15}
    assert a.fields[0].flags == (0,) * 7 and a.fields[0].display_name == "Adı"
    assert b.owner == "Ölçek" and b.properties["XML"].endswith("/>")
    assert d.raw(b) == bag and t.text == "end"
    for entry in d.catalog.blocks[2:4]:
        assert entry.size == entry.declared_len + 86
    with pytest.raises(n.NczLimitError):
        n.read(drawing(bag), limits=n.ParseLimits(max_xml_bytes=2))
    with pytest.raises(n.NczError, match="truncated smart"):
        n.scan(drawing(bag[:-1]))


def test_graphical_table_entries_keep_text_without_fictitious_coords():
    absent = (-1e30, 1e30, 0)
    attr = ("", "@TAB12")
    doc = n.read(
        drawing(
            record(2, xyz(*absent), pos=absent, attrs=attr),
            text("cell", pos=absent, attrs=attr),
            text("other", attrs=("", "@TAB12x")),
        ),
        strict=True,
    )
    assert list(doc.tables) == ["@TAB12"]
    assert [e.text for e in doc.tables["@TAB12"]] == [None, "cell"]
    assert doc.counts == {"TABLE_ENTRY": 2, "TEXT": 1}
    with pytest.raises(ValueError):
        _ = doc.entities[0].position
    assert abs(doc.bounds.min_x) < 1e6


def test_definitions_and_zero_radius():
    c = n.scan(
        drawing(
            definition("İşaret", record(3, pack("<d", 0))),
            block(23),
            insert("İşaret", sy=-2),
        )
    )
    assert c.definitions[0].record_count == 1 and c.definitions[0].first_record == 0
    assert c.records[0].definition == 0 and c.records[1].definition is None
    e = c.decode(strict=True).entities[0]
    assert (e.name, e.scale_x, e.scale_y, e.rotation) == ("İşaret", 1, -2, 0.5)
    sub = c.decode(definition="İşaret", strict=True)
    assert sub.entities[0].radius == 0 and sub.diagnostics[-1].code == "zero_radius"
    with pytest.raises(n.NczError):
        c.decode(definition=1)
    with pytest.raises(KeyError):
        n.scan(drawing(definition("A"), definition("A"))).decode(definition="A")


def test_lex_styles_fonts_and_preview():
    lex = bytearray(264)
    pack_into("<I", lex, 4, 1)
    lex[63:66] = bytes([33, 44, 55])
    style = bytearray(219)
    style[:6] = name("D001", 6)
    style[82:93] = name("KESİK", 11)
    style[93] = 2
    pack_into("<ff", style, 104, 3, -1)
    lib = pack("<I", 1) + name("çizim", 80)
    docs = drawing(
        meta("LEX.ST2", lex),
        layers("X"),
        block(8, bytes(219) + style),
        block(11, lib),
        block(12, lib),
        block(14, b"BMdata"),
        text("ABC", style=1, color=5, width=0.8),
    )
    d = n.read(docs)
    assert d.layers[0].rgb == (33, 44, 55)
    assert d.metadata.fonts == d.metadata.symbol_libraries == ("çizim",)
    assert d.metadata.line_styles[1].dashes == (3, -1)
    assert d.catalog.preview == b"BMdata"
    assert d.entities[0].style.width_factor == pytest.approx(0.8)
    assert d.entities[0].style.line_style == 1


def test_schemas_variables_and_independent_crs_declarations():
    m = bytearray(137)
    pack_into("<Bii", m, 0, 3, 1, 33)
    pack_into("<ddd", m, 9, 6378137, 6356752, 1)
    pack_into("<d", m, 41, 33e6)
    pack_into("<dd", m, 57, 500000, 0)
    pack_into("<II", m, 129, 7932, 1)
    c = n.scan(
        drawing(
            meta("MPROJ", m),
            meta(
                "REF",
                b"<R><EPSG>5254</EPSG><Reference><RefName>p</RefName><Active>1</Active><RefParams><TableName>P</TableName></RefParams></Reference></R>",
            ),
            meta(
                "TILED_XML",
                b'<World><PROJECTWORLD SRS="EPSG:5255"/><WKT>test</WKT></World>',
            ),
            meta(
                "CONMAN",
                b"<TCMTable><TableName>P</TableName><TCMColumns><TCMColumn><ColumnName>ID</ColumnName><IsPrimaryKey>true</IsPrimaryKey><TCMFeatureClass><GeometryType>Polygon</GeometryType></TCMFeatureClass></TCMColumn></TCMColumns></TCMTable>",
            ),
            meta(
                "NCDD",
                b"<Table><TableName>B</TableName><Fields><Field><FieldName>n</FieldName><FieldType>T</FieldType></Field></Fields></Table>",
            ),
            meta(
                "VARIABLES",
                "<Empty/><NCXML><Variable><Name>Şehir</Name><Value>İzmir</Value></Variable></NCXML>".encode(
                    "utf-16-le"
                ),
            ),
            meta("opaque", b"\x00\xffdata"),
        )
    )
    p = c.projection
    assert (p.projection_code, p.datum_code, p.zone) == (3, 1, 33)
    assert p.mproj_epsg == 7932 and p.ref_epsg == 5254 and p.tiled_epsg == 5255
    assert p.central_meridian == 33 and p.false_easting == 500000
    assert p.wkt == "test" and p.projection == "TM 3°"
    assert c.metadata.references[0].table == "P" and c.metadata.references[0].active
    first, second = c.metadata.schemas
    assert first.name == "P" and first.columns[0].primary_key
    assert (
        first.columns[0].geometry_type == "Polygon"
        and second.columns[0].data_type == "T"
    )
    assert c.metadata.variables[0].value == "İzmir"
    assert c.block_bytes(c.metadata.named_blocks["opaque"][0]).endswith(b"\xffdata")
    assert not c.diagnostics


def test_untrusted_xml_no_dtd_and_budget():
    xml = b'<!DOCTYPE R [<!ENTITY x "123">]><R><EPSG>&x;</EPSG></R>'
    c = n.scan(drawing(meta("REF", xml)))
    assert c.projection.ref_epsg is None and c.diagnostics[0].code == "metadata"
    with pytest.raises(n.NczLimitError):
        n.scan(
            drawing(meta("REF", b"<r/>"), meta("NCDD", b"<r/>")),
            limits=n.ParseLimits(max_xml_bytes=7),
        )


@pytest.mark.parametrize(
    "obj",
    [
        record(2, xyz(1, 2)[:-1]),
        record(2, xyz(float("inf"), 2)),
        record(3, pack("<d", -1.0)),
        record(4, pack("<fff", 2, float("nan"), 0)),
        record(7, bytes(27 + 47)),
        record(8, bytes(45)),
        record(9, bytes(36 + 19)),
        record(15, b"?"),
        record(99, b"opaque"),
    ],
)
def test_invalid_or_unknown_record_preserves_evidence(obj):
    data = drawing(layers("0"), obj, text("after"))
    doc = n.read(data)
    assert doc.raw(doc.entities[0]) == obj
    assert doc.entities[0].type == "UNKNOWN"
    assert doc.entities[1].text == "after"
    assert doc.diagnostics[-1].code in ("unsupported_geometry", "invalid_geometry")
    with pytest.raises(n.NczError, match="byte"):
        n.read(data, strict=True)


@pytest.mark.parametrize(
    "data",
    [b"", b"abcdef", b"\x01\xff\xff\xff\xff", example()[:-1], drawing(block(6, b"x"))],
)
def test_invalid_structure(data):
    with pytest.raises(n.NczError):
        n.scan(data)


def test_budgets_before_and_after_selection():
    for limits in (
        n.ParseLimits(max_bytes=10),
        n.ParseLimits(max_blocks=4),
        n.ParseLimits(max_vertices=9),
    ):
        with pytest.raises(n.NczLimitError):
            n.read(example(), limits=limits)
    assert (
        len(n.read(example(), layers="YAZI", limits=n.ParseLimits(max_vertices=1))) == 1
    )
    with pytest.raises(ValueError):
        n.scan(example(), limits=n.ParseLimits(max_blocks=-1))


def test_smart_xml_shares_budget_with_selected_metadata():
    xml = b'<NCXML NCOwner="Demo"/>'
    bag = smart(
        name("~~P~~", 11) + pack("<I", 1) + name("XML", 11) + pack("<I", len(xml)) + xml
    )
    cat = n.scan(
        drawing(meta("REF", b"<r/>"), bag, bag),
        limits=n.ParseLimits(max_xml_bytes=4 + len(xml)),
    )
    assert cat.decode_record(0).owner == "Demo"
    assert cat.decode_record(1).owner == "Demo"
    with pytest.raises(n.NczLimitError, match="XML"):
        cat.decode()
    with pytest.raises(n.NczLimitError, match="XML"):
        n.read(
            drawing(meta("REF", b"<r/>"), bag),
            limits=n.ParseLimits(max_xml_bytes=len(xml)),
        )


def test_advisory_header_and_marker_guard():
    data = bytearray(drawing(layers("0"), record(14, pos=(0, 0)), count=3))
    pack_into("<III", data, 5, 1000, 45, 0xFFFFFFFF)
    data[-81] = 0
    doc = n.read(bytes(data))
    assert doc.counts == {"UNKNOWN": 1}
    assert [d.code for d in doc.diagnostics] == [
        "size_mismatch",
        "invalid_section_offset",
        "count_mismatch",
        "unsupported_geometry",
    ]
