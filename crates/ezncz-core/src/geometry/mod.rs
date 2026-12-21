mod paths;
mod smart;

use crate::{binary::Bytes, Attributes, Entity, Error, Geometry, Record, Result, Style};

pub(crate) fn unknown(index: usize, r: Record, b: Bytes<'_>, reason: String) -> Entity {
    entity(
        index,
        r,
        b,
        attributes(b, false).ok().flatten(),
        Geometry::Unknown { reason },
    )
}

fn entity(
    index: usize,
    r: Record,
    b: Bytes<'_>,
    attributes: Option<Attributes>,
    geometry: Geometry,
) -> Entity {
    Entity {
        record_index: index,
        offset: b.offset,
        layer_id: r.layer_id,
        type_code: r.type_code,
        bounds: b.bounds(50),
        attributes,
        geometry,
        style: Style {
            color_index: b.u8(37).unwrap_or_default(),
            line_style: b.u16(33).unwrap_or_default(),
            width_factor: b.f32(46).ok().filter(|&n| n > 0. && n <= 100.),
        },
    }
}

fn attributes(b: Bytes<'_>, sample: bool) -> Result<Option<Attributes>> {
    if b.data[0] != 22 {
        return Ok(None);
    }
    b.slice(86, 28)?;
    let (key_at, key_size) = if sample { (98, 15) } else { (97, 16) };
    Ok(Some(Attributes {
        class_name: b.string(86, 10)?,
        key: b.string(key_at, key_size)?,
    }))
}

fn continuation(ext: Option<Bytes<'_>>, typ: u8) -> Result<Option<String>> {
    let Some(e) = ext else {
        return Ok(None);
    };
    // Other kind-33 forms contain binary style data (notably types 3 and 9).
    if e.u32(5)? as usize != e.len() - 5 || e.u8(9)? != typ || e.u8(10)? != 0 {
        return Ok(None);
    }
    Ok(Some(e.string(11, 255)?))
}

fn magnitude(b: Bytes<'_>, at: usize, value: f64, allow_zero: bool) -> Result<f64> {
    if (0.0..=1e9).contains(&value) && (allow_zero || value > 0.0) {
        Ok(value)
    } else {
        Err(b.invalid(at, "invalid radius or size"))
    }
}

pub(crate) fn parse(
    index: usize,
    r: Record,
    b: Bytes<'_>,
    ext: Option<Bytes<'_>>,
    sample: bool,
    max_vertices: usize,
    remaining_xml: &mut usize,
) -> Result<Entity> {
    b.slice(0, 86)?;
    let gis = b.data[0] == 22;
    let p = if gis { 114 } else { 86 };
    let attributes = attributes(b, sample)?;
    let typ = r.type_code;
    let unplaced = matches!(typ, 2 | 5)
        && attributes
            .as_ref()
            .is_some_and(|a| a.key.starts_with("@TAB"))
        && b.f64(8)? == 1e30
        && b.f64(16)? == -1e30;
    let geom = match typ {
        2 if unplaced && b.f64(p)? == 1e30 && b.f64(p + 8)? == -1e30 => {
            Geometry::TableEntry { text: None }
        }
        1 => {
            let label = continuation(ext, 1)?.unwrap_or(b.string(p, 22)?);
            Geometry::Point {
                position: b.point(8)?,
                label,
            }
        }
        2 => Geometry::Line {
            points: [b.point(8)?, b.point(p)?],
        },
        3 => {
            let center = b.point(8)?;
            let radius = b.f64(p)?;
            // Some block definitions contain a literal zero with a point
            // extent. Retain the source value only if the extent agrees.
            let degenerate = b.bounds(50).is_some_and(|a| {
                a.min_x == center.x
                    && a.max_x == center.x
                    && a.min_y == center.y
                    && a.max_y == center.y
            });
            Geometry::Circle {
                center,
                radius: magnitude(b, p, radius, degenerate)?,
            }
        }
        4 => {
            // The compact layout uses three f32s, not a partial f64 record.
            let (radius, start_angle, end_angle) = if b.len() == p + 12 {
                (b.f32(p)?, b.f32(p + 4)?, b.f32(p + 8)?)
            } else {
                (b.f64(p)?, b.f64(p + 18)?, b.f64(p + 26)?)
            };
            if start_angle.abs() > 1e9 || end_angle.abs() > 1e9 {
                return Err(b.invalid(p, "arc angle outside supported range"));
            }
            Geometry::Arc {
                center: b.point(8)?,
                radius: magnitude(b, p, radius, false)?,
                start_angle,
                end_angle,
            }
        }
        5 => {
            let mut text = b.string(p + 11, 255)?;
            if let Some(suffix) = continuation(ext, 5)? {
                text.push_str(&suffix);
            }
            if unplaced {
                Geometry::TableEntry { text: Some(text) }
            } else {
                Geometry::Text {
                    position: b.point(8)?,
                    text,
                    height: magnitude(b, p, b.f32(p)?, false)?,
                    rotation: b.f32(p + 4)?,
                    alignment: b.u8(p + 8)?,
                    text_flags: b.u8(p + 9)?,
                    font_id: b.u8(p + 10)?,
                }
            }
        }
        6 => Geometry::Symbol {
            position: b.point(8)?,
            size: magnitude(b, p, b.f32(p)?, true)?,
            rotation: b.f32(p + 4)?,
            code: if b.len() == p + 9 {
                b.u8(p + 8)? as u16
            } else {
                b.u16(p + 8)?
            },
            library: b.u8(p + 10).unwrap_or_default(),
        },
        7 => {
            let label_at = p + usize::from(gis && sample);
            let label = continuation(ext, 7)?
                .unwrap_or(b.string(label_at, if label_at == p { 10 } else { 13 })?);
            paths::polyline(b, p, label, max_vertices)?
        }
        8 => paths::clothoid(b, p, max_vertices)?,
        9 => paths::curve(b, p, max_vertices)?,
        10 => paths::rectangle(b, p)?,
        11 => {
            let bounds = b
                .bounds(50)
                .ok_or_else(|| b.invalid(50, "invalid map sheet extent"))?;
            Geometry::MapSheet {
                points: bounds.corners(b.f32(24)?),
                label: b.string(p, 17)?,
            }
        }
        12 => Geometry::Triangle {
            points: [b.point(8)?, b.point(p)?, b.point(p + 20)?],
        },
        13 => {
            let (rotation, scale_x, scale_y) = if b.len() >= p + 67 {
                (b.f64(p + 43)?, b.f64(p + 51)?, b.f64(p + 59)?)
            } else {
                (b.f32(p + 32)?, 1., 1.)
            };
            Geometry::Insert {
                position: b.point(8)?,
                name: b.string(p, 34)?,
                rotation,
                scale_x,
                scale_y,
            }
        }
        15 => smart::object(b, p, remaining_xml)?,
        _ => Geometry::Unknown {
            reason: format!("unsupported geometry type {typ}"),
        },
    };
    Ok(entity(index, r, b, attributes, geom))
}

fn vertex_limit(b: Bytes<'_>, count: usize, max: usize) -> Result<()> {
    if count > max {
        Err(Error::limit(b.offset, "vertex count"))
    } else {
        Ok(())
    }
}
