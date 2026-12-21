//! Synthetic records assembled at fixed byte offsets. No external drawings required.
use ezncz_core::{read, scan_blocks, Catalog, ErrorKind, Geometry, Limits, Selection};

fn block(kind: u8, size: usize) -> Vec<u8> {
    let mut b = vec![0; size];
    b[0] = kind;
    b[1..5].copy_from_slice(&((size - 5) as u32).to_le_bytes());
    b
}

fn header() -> Vec<u8> {
    block(1, 125)
}

fn object(typ: u8, size: usize) -> Vec<u8> {
    let mut b = block(21, size);
    b[5..7].fill(typ);
    b
}

fn position(b: &mut [u8], at: usize, x: f64, y: f64, z: f32) {
    b[at..at + 8].copy_from_slice(&y.to_le_bytes());
    b[at + 8..at + 16].copy_from_slice(&x.to_le_bytes());
    b[at + 16..at + 20].copy_from_slice(&z.to_le_bytes());
}

fn line() -> Vec<u8> {
    let mut b = object(2, 106);
    position(&mut b, 8, 523000., 4530000., 20.);
    position(&mut b, 86, 523015., 4530001., -0.25);
    b
}

fn layers() -> Vec<u8> {
    let mut b = block(6, 18 + 2 * 29);
    b[16] = 2;
    b[22..24].copy_from_slice(b"\x010");
    b[51..55].copy_from_slice(b"\x03\xdd\xf0\xfe");
    b
}

fn smart() -> Vec<u8> {
    let mut b = object(15, 194);
    b[1..5].copy_from_slice(&108_u32.to_le_bytes());
    b[110..114].copy_from_slice(&(-2_i32).to_le_bytes());
    b[114..118].copy_from_slice(&84_u32.to_le_bytes());
    b[135..139].copy_from_slice(&[255, 255, 15, 16]);
    b[139] = 1;
    b[143] = 40;
    b[144..184].fill(b'a');
    b
}

#[test]
fn read_line_in_cad_order_and_keep_raw_record() {
    let mut seg = line();
    seg[7] = 1;
    let data = [header(), layers(), seg.clone(), block(205, 7)].concat();
    let doc = read(&data).unwrap();
    assert_eq!(doc.catalog.layers[1].name, "İğş");
    assert_eq!(doc.catalog.record_bytes(0), Some(seg.as_slice()));
    assert_eq!(doc.catalog.block_bytes(3).unwrap()[0], 205);
    assert_eq!(doc.catalog.record_bytes(1), None);
    assert_eq!(doc.query("line TEXT").count(), 1);
    let e = doc.query("*").next().unwrap();
    let Geometry::Line { points } = &e.geometry else {
        panic!()
    };
    assert_eq!(<[f64; 3]>::from(points[0]), [523000., 4530000., 20.]);
    assert_eq!(<[f64; 3]>::from(points[1]), [523015., 4530001., -0.25]);
    assert_eq!(doc.bounds().unwrap().max_y, 4530001.);
    assert!(doc.diagnostics.is_empty());
}

fn version(text: &str) -> Vec<u8> {
    let mut b = block(25, 6 + text.len());
    b[5] = text.len() as u8;
    b[6..].copy_from_slice(text.as_bytes());
    b
}

#[test]
fn layer_display_state_is_bit_zero_for_8_x_producers() {
    let mut table = layers();
    table[18] = 0xfd;
    table[47] = 0xfc;
    // The version block follows the layer table in some files.
    let read_layers = |v: &str| {
        let data = [header(), table.clone(), version(v), line()].concat();
        read(&data).unwrap().catalog.layers.clone()
    };
    for newer in ["8.5.1.1828", "8.0.1.1687"] {
        let shown: Vec<_> = read_layers(newer).iter().map(|l| l.visible).collect();
        assert_eq!(shown, [Some(true), Some(false)]);
    }
    for older in ["7.6.0.511", "5.2.0.1035", "5.1.0.938N"] {
        assert!(read_layers(older).iter().all(|l| l.visible.is_none()));
    }
    let data = [header(), table.clone(), line()].concat();
    let unnamed = read(&data).unwrap();
    assert!(unnamed.catalog.layers.iter().all(|l| l.visible.is_none()));
    assert_eq!(unnamed.catalog.layers[1].flags & 0xff, 0xfc);
}

#[test]
fn type_seven_retains_stored_value_separately_from_xy_measurements() {
    let mut path = object(7, 113 + 3 * 24);
    path[101] = 1;
    path[105..113].copy_from_slice(&6.45_f64.to_le_bytes());
    for (i, (x, y)) in [(0., 0.), (3., 0.), (3., 4.)].into_iter().enumerate() {
        position(&mut path, 113 + i * 24, x + 650000., y + 4300000., 0.);
    }
    let doc = read(&[header(), layers(), path].concat()).unwrap();
    let Geometry::Polygon {
        path_value,
        area_xy,
        length_xy,
        ..
    } = &doc.entities[0].geometry
    else {
        panic!("expected an implicitly closed path");
    };
    assert_eq!(*path_value, Some(6.45));
    assert_eq!((*area_xy, *length_xy), (6., 12.));
}

#[test]
fn index_owns_source_and_filters_before_decode() {
    let mut bad = object(7, 113);
    bad[7] = 1;
    let mut bytes = [header(), layers(), bad, line()].concat();
    let c = Catalog::from_bytes(&bytes, Limits::default()).unwrap();
    bytes.fill(255);
    let selected = c
        .decode(Selection {
            layer_ids: Some(&[0]),
            strict: true,
            ..Default::default()
        })
        .unwrap();
    assert_eq!(selected.entities[0].record_index, 1);
    assert!(selected.diagnostics.is_empty());
    assert!(c
        .decode(Selection {
            strict: true,
            ..Default::default()
        })
        .is_err());
    assert_eq!(
        c.decode(Selection::default())
            .unwrap()
            .query("unknown")
            .count(),
        1
    );
    assert!(c
        .decode(Selection {
            layer_ids: Some(&[]),
            ..Default::default()
        })
        .unwrap()
        .bounds()
        .is_none());
    assert!(c.decode_record(2).is_err());
}

#[test]
fn a_bad_length_cannot_consume_a_field_in_the_following_object() {
    let mut data = [header(), object(2, 105), line()].concat();
    let c = Catalog::from_bytes(&data, Limits::default()).unwrap();
    assert_eq!(c.decode_record(0).unwrap_err().offset, 125 + 102);
    assert!(c.decode_record(1).is_ok());
    data[126..130].fill(0xff);
    assert_eq!(read(&data).unwrap_err().offset, 126);
    assert!(read(&[]).is_err());
    assert!(read(&block(1, 84)).is_err());
    assert!(read(&[header(), header()].concat()).is_err());
    assert!(read(&[header(), vec![0; 4]].concat()).is_err());
    assert!(read(&[block(2, 125), header()].concat()).is_err());
}

#[test]
fn limits_are_fatal_even_in_permissive_mode() {
    let data = [header(), layers(), line(), line()].concat();
    for limits in [
        Limits {
            max_bytes: data.len() - 1,
            ..Default::default()
        },
        Limits {
            max_blocks: 3,
            ..Default::default()
        },
    ] {
        assert_eq!(
            Catalog::from_bytes(&data, limits).unwrap_err().kind,
            ErrorKind::Limit
        );
    }
    let c = Catalog::from_bytes(
        &data,
        Limits {
            max_vertices: 3,
            ..Default::default()
        },
    )
    .unwrap();
    assert!(c.decode_record(1).is_ok());
    assert_eq!(
        c.decode(Selection::default()).unwrap_err().kind,
        ErrorKind::Limit
    );
}

#[test]
fn zero_marker_does_not_hide_a_real_origin_point() {
    let doc = read(&[header(), object(1, 109), object(14, 86)].concat()).unwrap();
    assert_eq!(doc.entities.len(), 1);
    assert_eq!(doc.bounds().unwrap().min_x, 0.);
    let mut other = object(14, 86);
    other[5] = 0;
    assert_eq!(
        read(&[header(), other].concat())
            .unwrap()
            .query("UNKNOWN")
            .count(),
        1
    );
}

#[test]
fn smart_length_is_confirmed_by_the_nested_size() {
    let data = [header(), smart(), line()].concat();
    let doc = read(&data).unwrap();
    assert_eq!(doc.catalog.blocks[1].declared_len, 108);
    assert_eq!(doc.catalog.blocks[1].size, 194);
    assert_eq!(doc.query("smart_object").count(), 1);
    assert_eq!(doc.entities[1].offset, 125 + 194);
    assert!(read(&data[..125 + 193]).is_err());
    let standard = [header(), object(15, 113), block(90, 81), line()].concat();
    let doc = read(&standard).unwrap();
    assert_eq!(doc.catalog.blocks.len(), 4);
    assert_eq!(doc.catalog.blocks[1].size, 113);
    assert_eq!(doc.query("unknown").count(), 1);
}

#[test]
fn definition_windows_are_separate_from_model_space() {
    let data = [
        header(),
        block(15, 6),
        line(),
        block(16, 5),
        block(15, 6),
        line(),
        line(),
        block(16, 5),
        block(23, 5),
        line(),
    ]
    .concat();
    let doc = read(&data).unwrap();
    assert_eq!(doc.catalog.counts.definitions, 3);
    assert_eq!(doc.entities[0].record_index, 3);
    assert_eq!(doc.catalog.definitions[1].first_record, 1);
    let window = doc
        .catalog
        .decode(Selection {
            definition: Some(1),
            ..Default::default()
        })
        .unwrap();
    assert_eq!(window.entities.len(), 2);
    assert_eq!(window.entities[1].record_index, 2);
    assert!(doc
        .catalog
        .decode(Selection {
            definition: Some(2),
            ..Default::default()
        })
        .is_err());
    assert!(read(&[header(), block(15, 6), line()].concat()).is_err());
    assert!(read(&[header(), block(15, 6), block(15, 6)].concat()).is_err());
}

#[test]
fn mutations_and_truncations_do_not_panic_or_escape_input() {
    fn check(data: &[u8]) {
        if let Ok(blocks) = scan_blocks(data, Limits::default()) {
            let mut current = 0;
            for b in blocks {
                assert_eq!(b.offset, current);
                assert_eq!(b.bytes(data).unwrap().len(), b.size);
                current += b.size;
            }
            assert_eq!(current, data.len());
        }
        if let Ok(doc) = read(data) {
            let _ = doc.bounds();
            for e in &doc.entities {
                assert!(doc.catalog.record_bytes(e.record_index).is_some());
                assert!(e
                    .geometry
                    .points()
                    .iter()
                    .all(|p| p.x.is_finite() && p.y.is_finite() && p.z.is_finite()));
            }
        }
    }
    let mut input = [
        header(),
        layers(),
        line(),
        smart(),
        object(7, 185),
        object(9, 140),
        block(28, 24),
    ]
    .concat();
    for i in 0..input.len() {
        check(&input[..i]);
        let original = input[i];
        for byte in [0, 1, 0x7f, 0xff] {
            input[i] = byte;
            check(&input);
        }
        input[i] = original;
    }
}
