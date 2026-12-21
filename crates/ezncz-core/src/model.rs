use serde::Serialize;
use std::collections::BTreeMap;

/// Budgets are enforced before expanding input records or geometry.
#[derive(Debug, Clone, Copy)]
pub struct Limits {
    pub max_bytes: usize,
    pub max_blocks: usize,
    pub max_vertices: usize,
    pub max_xml_bytes: usize,
}

impl Default for Limits {
    fn default() -> Self {
        Self {
            max_bytes: 512 * 1024 * 1024,
            max_blocks: 4_000_000,
            max_vertices: 20_000_000,
            max_xml_bytes: 16 * 1024 * 1024,
        }
    }
}

/// X = easting, Y = northing. Z is kept in source units.
#[derive(Debug, Clone, Copy, PartialEq, Serialize)]
#[serde(into = "[f64; 3]")]
pub struct Point3 {
    pub x: f64,
    pub y: f64,
    pub z: f64,
}

impl From<Point3> for [f64; 3] {
    fn from(p: Point3) -> Self {
        [p.x, p.y, p.z]
    }
}

impl Point3 {
    pub(crate) fn checked(x: f64, y: f64, z: f64) -> Option<Self> {
        // Excludes e.g. the +/-1e30 sentinels used for absent extents.
        (x.abs() <= 1e9 && y.abs() <= 1e9 && z.is_finite()).then_some(Self { x, y, z })
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Serialize)]
pub struct Bounds {
    pub min_x: f64,
    pub min_y: f64,
    pub max_x: f64,
    pub max_y: f64,
}

impl Bounds {
    pub fn from_points(points: &[Point3]) -> Option<Self> {
        let p = points.first()?;
        let mut result = Self {
            min_x: p.x,
            min_y: p.y,
            max_x: p.x,
            max_y: p.y,
        };
        for q in &points[1..] {
            result.min_x = result.min_x.min(q.x);
            result.min_y = result.min_y.min(q.y);
            result.max_x = result.max_x.max(q.x);
            result.max_y = result.max_y.max(q.y);
        }
        Some(result)
    }

    pub(crate) fn corners(self, z: f64) -> [Point3; 4] {
        let Self {
            min_x: x,
            min_y: y,
            max_x,
            max_y,
        } = self;
        [
            Point3 { x, y, z },
            Point3 { x: max_x, y, z },
            Point3 {
                x: max_x,
                y: max_y,
                z,
            },
            Point3 { x, y: max_y, z },
        ]
    }
}

#[derive(Debug, Clone, Serialize)]
pub struct Header {
    pub version: Option<String>,
    pub declared_size: u32,
    pub declared_count: u32,
    pub section_offsets: [u32; 10],
    pub bounds: Option<Bounds>,
    pub viewport: Option<Bounds>,
}

#[derive(Debug, Clone, Serialize)]
pub struct Layer {
    pub id: u16,
    pub name: String,
    pub flags: u32,
    /// Whether the layer was displayed when the drawing was saved: bit 0 of
    /// `flags`, for 8.x producers. None for older and unnamed producers,
    /// where the meaning of the bit is not established (see "Header and
    /// layers" in docs/NCZ_FORMAT.md).
    pub visible: Option<bool>,
    pub color_index: Option<u16>,
    pub line_style: Option<u16>,
    pub rgb: Option<[u8; 3]>,
}

#[derive(Debug, Clone, Serialize)]
pub struct Definition {
    pub name: String,
    pub block_index: usize,
    /// Index of the first member in the catalog, even for an empty definition.
    pub first_record: usize,
    pub record_count: usize,
}

#[derive(Debug, Clone, Copy, Serialize)]
pub struct Record {
    pub block_index: usize,
    pub type_code: u8,
    pub layer_id: u16,
    pub definition: Option<usize>,
    pub extension: Option<usize>,
}

#[derive(Debug, Clone, Serialize)]
pub struct Style {
    /// Zero generally means by layer.
    pub color_index: u8,
    pub line_style: u16,
    pub width_factor: Option<f64>,
}

/// Attribute references in the 28-byte kind-22 extension. References are
/// intentionally not assumed to be unique or to resolve to local table rows.
#[derive(Debug, Clone, Serialize)]
pub struct Attributes {
    pub class_name: String,
    pub key: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct SmartField {
    pub name: String,
    pub value: String,
    pub type_code: Option<u8>,
    pub display_name: Option<String>,
    pub flags: Option<[u8; 7]>,
}

#[derive(Debug, Clone, Serialize)]
pub struct Entity {
    pub record_index: usize,
    pub offset: usize,
    pub layer_id: u16,
    pub type_code: u8,
    pub bounds: Option<Bounds>,
    pub style: Style,
    pub attributes: Option<Attributes>,
    pub geometry: Geometry,
}

/// The points of polygons preserve the original vertex list, including any
/// repeated end point. A polygon without a repeated point is implicitly closed.
#[derive(Debug, Clone, Serialize)]
#[serde(tag = "type", rename_all = "SCREAMING_SNAKE_CASE")]
pub enum Geometry {
    Point {
        position: Point3,
        label: String,
    },
    Line {
        points: [Point3; 2],
    },
    Circle {
        center: Point3,
        radius: f64,
    },
    Arc {
        center: Point3,
        radius: f64,
        start_angle: f64,
        end_angle: f64,
    },
    Text {
        position: Point3,
        text: String,
        height: f64,
        rotation: f64,
        alignment: u8,
        text_flags: u8,
        font_id: u8,
    },
    Symbol {
        position: Point3,
        code: u16,
        library: u8,
        size: f64,
        rotation: f64,
    },
    Polyline {
        points: Vec<Point3>,
        label: String,
        flags: u32,
        /// Finite f64 at payload +19. Present even on some open paths.
        path_value: Option<f64>,
        length_xy: f64,
    },
    Polygon {
        points: Vec<Point3>,
        label: String,
        flags: u32,
        /// Source value, sometimes close to a rounded parcel area.
        path_value: Option<f64>,
        /// Perimeter, including the last-to-first edge.
        length_xy: f64,
        /// Absolute shoelace area in squared drawing units.
        area_xy: f64,
    },
    Clothoid {
        points: Vec<Point3>,
        tangent: Point3,
        sign: i16,
        length: f64,
        radius: f64,
    },
    Curve {
        points: Vec<Point3>,
        vertex_flags: Vec<u8>,
    },
    Rectangle {
        points: [Point3; 4],
        rotation: f64,
        label: String,
    },
    MapSheet {
        points: [Point3; 4],
        label: String,
    },
    Triangle {
        points: [Point3; 3],
    },
    Insert {
        position: Point3,
        name: String,
        rotation: f64,
        scale_x: f64,
        scale_y: f64,
    },
    SmartObject {
        position: Point3,
        rotation: f64,
        scale: f64,
        owner: Option<String>,
        fields: Vec<SmartField>,
    },
    /// A graphical table cell/line with the sentinel pair (1e30, -1e30).
    /// There is no usable insertion coordinate for these records.
    TableEntry {
        text: Option<String>,
    },
    Unknown {
        reason: String,
    },
}

impl Geometry {
    pub fn points(&self) -> &[Point3] {
        match self {
            Self::Point { position, .. }
            | Self::Text { position, .. }
            | Self::Symbol { position, .. }
            | Self::Insert { position, .. }
            | Self::SmartObject { position, .. }
            | Self::Arc {
                center: position, ..
            }
            | Self::Circle {
                center: position, ..
            } => std::slice::from_ref(position),
            Self::Line { points } => points,
            Self::Polyline { points, .. }
            | Self::Polygon { points, .. }
            | Self::Curve { points, .. }
            | Self::Clothoid { points, .. } => points,
            Self::Rectangle { points, .. } | Self::MapSheet { points, .. } => points,
            Self::Triangle { points } => points,
            Self::Unknown { .. } | Self::TableEntry { .. } => &[],
        }
    }

    pub fn type_name(&self) -> &'static str {
        match self {
            Self::Point { .. } => "POINT",
            Self::Line { .. } => "LINE",
            Self::Circle { .. } => "CIRCLE",
            Self::Arc { .. } => "ARC",
            Self::Text { .. } => "TEXT",
            Self::Symbol { .. } => "SYMBOL",
            Self::Polyline { .. } => "POLYLINE",
            Self::Polygon { .. } => "POLYGON",
            Self::Clothoid { .. } => "CLOTHOID",
            Self::Curve { .. } => "CURVE",
            Self::Rectangle { .. } => "RECTANGLE",
            Self::MapSheet { .. } => "MAP_SHEET",
            Self::Triangle { .. } => "TRIANGLE",
            Self::Insert { .. } => "INSERT",
            Self::SmartObject { .. } => "SMART_OBJECT",
            Self::Unknown { .. } => "UNKNOWN",
            Self::TableEntry { .. } => "TABLE_ENTRY",
        }
    }
}

#[derive(Debug, Default, Clone, Serialize)]
pub struct Counts {
    pub model_space: usize,
    pub definitions: usize,
    pub gis: usize,
    pub by_type: BTreeMap<u8, usize>,
    pub by_layer: BTreeMap<u16, usize>,
}

impl Bounds {
    pub fn union(self, other: Self) -> Self {
        Self {
            min_x: self.min_x.min(other.min_x),
            min_y: self.min_y.min(other.min_y),
            max_x: self.max_x.max(other.max_x),
            max_y: self.max_y.max(other.max_y),
        }
    }
}

impl Entity {
    /// Geometry extents in the CAD plane, with stored text and symbol extents
    /// where available. Excludes table sentinels and unsupported records.
    pub fn drawing_bounds(&self) -> Option<Bounds> {
        use std::f64::consts::{FRAC_PI_2, TAU};
        match &self.geometry {
            Geometry::Circle {
                center: c,
                radius: r,
            } => Some(Bounds {
                min_x: c.x - r,
                min_y: c.y - r,
                max_x: c.x + r,
                max_y: c.y + r,
            }),
            Geometry::Arc {
                center,
                radius,
                start_angle,
                end_angle,
            } => {
                let start = start_angle.rem_euclid(TAU);
                let end = end_angle.rem_euclid(TAU);
                let sweep =
                    if (*end_angle - *start_angle).abs() >= TAU && (end - start).abs() < 1e-12 {
                        TAU
                    } else {
                        (end - start).rem_euclid(TAU)
                    };
                let at = |angle: f64| Point3 {
                    x: center.x + radius * angle.cos(),
                    y: center.y + radius * angle.sin(),
                    z: center.z,
                };
                let mut bounds = Bounds::from_points(&[at(start), at(end)])?;
                for i in 0..4 {
                    let a = i as f64 * FRAC_PI_2;
                    if (a - start).rem_euclid(TAU) <= sweep {
                        bounds = bounds.union(Bounds::from_points(&[at(a)])?);
                    }
                }
                Some(bounds)
            }
            Geometry::Symbol { size: 0.0, .. } => None,
            Geometry::Text {
                position: p,
                text,
                height,
                rotation,
                ..
            } => {
                if let Some(b) = self.bounds {
                    if b.min_x != b.max_x || b.min_y != b.max_y {
                        return Some(b);
                    }
                }
                let (s, c) = rotation.sin_cos();
                let w = height * 0.75 * text.chars().count() as f64;
                Bounds::from_points(&[
                    *p,
                    Point3 {
                        x: p.x + c * w,
                        y: p.y + s * w,
                        z: p.z,
                    },
                    Point3 {
                        x: p.x - s * height,
                        y: p.y + c * height,
                        z: p.z,
                    },
                    Point3 {
                        x: p.x + c * w - s * height,
                        y: p.y + s * w + c * height,
                        z: p.z,
                    },
                ])
            }
            Geometry::Insert { .. } | Geometry::Symbol { .. } | Geometry::SmartObject { .. } => {
                self.bounds
                    .or_else(|| Bounds::from_points(self.geometry.points()))
            }
            _ => Bounds::from_points(self.geometry.points()),
        }
    }
}
