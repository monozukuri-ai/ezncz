//! Non-executing readers for individual named metadata blocks.
//! Do not expand external references, connection strings or queries.
use crate::{
    binary::{decode, Bytes},
    Result,
};
use roxmltree::{Document, Node, ParsingOptions};
use serde::Serialize;
use std::collections::BTreeMap;

#[derive(Debug, Default, Clone, Serialize)]
pub struct Projection {
    pub projection_code: Option<u8>,
    pub datum_code: Option<i32>,
    pub zone: Option<i32>,
    pub semi_major: Option<f64>,
    pub semi_minor: Option<f64>,
    pub scale: Option<f64>,
    pub central_meridian: Option<f64>,
    pub false_easting: Option<f64>,
    pub false_northing: Option<f64>,
    pub datum_name: Option<String>,
    pub projection_name: Option<String>,
    /// Keep independent declarations. Some producers store codes that do
    /// not identify coordinate reference systems in the EPSG registry.
    pub mproj_epsg: Option<u32>,
    pub datum_epsg: Option<u32>,
    pub ref_epsg: Option<u32>,
    pub tiled_epsg: Option<u32>,
    pub wkt: Option<String>,
}

impl Projection {
    fn parse_mproj(&mut self, b: Bytes<'_>) -> Result<()> {
        let projection = b.u8(16)?;
        let datum = b.i32(17)?;
        let zone = b.i32(21)?;
        self.projection_code = Some(projection);
        self.datum_code = Some(datum);
        self.zone = Some(zone);
        self.semi_major = b.f64(25).ok().filter(|&x| x > 0.);
        self.semi_minor = b.f64(33).ok().filter(|&x| x > 0.);
        self.scale = b.f64(41).ok().filter(|&x| x > 0.);
        if self.scale.is_some() {
            self.central_meridian = b.f64(57).ok().map(|v| v / 1e6);
            self.false_easting = b.f64(73).ok();
            self.false_northing = b.f64(81).ok();
        }
        self.mproj_epsg = b.u32(145).ok().filter(|&n| n > 0 && n < 1_000_000);
        self.datum_epsg = b.u32(149).ok().filter(|&n| n > 0 && n < 1_000_000);
        Ok(())
    }
}

#[derive(Debug, Clone, Serialize)]
pub struct Column {
    pub name: String,
    pub data_type: Option<String>,
    pub primary_key: bool,
    pub feature_class: Option<String>,
    pub geometry_type: Option<String>,
}

#[derive(Debug, Clone, Serialize)]
pub struct Schema {
    pub source: String,
    pub name: String,
    pub columns: Vec<Column>,
}

#[derive(Debug, Clone, Serialize)]
pub struct Reference {
    pub keyword: String,
    pub name: String,
    pub alias: Option<String>,
    pub table: Option<String>,
    pub active: bool,
}

#[derive(Debug, Clone, Serialize)]
pub struct Variable {
    pub name: String,
    pub value: String,
    pub display_name: Option<String>,
    pub value_type: Option<String>,
    pub category: Option<String>,
}

#[derive(Debug, Default, Clone, Serialize)]
pub struct Metadata {
    /// Indexes into the catalog's block list, including unrecognized names.
    pub named_blocks: BTreeMap<String, Vec<usize>>,
    pub projection: Projection,
    pub schemas: Vec<Schema>,
    pub references: Vec<Reference>,
    pub variables: Vec<Variable>,
    pub symbol_libraries: Vec<String>,
    pub fonts: Vec<String>,
    pub line_styles: Vec<LineStyle>,
}

fn child<'a, 'i>(node: Node<'a, 'i>, tag: &str) -> Option<Node<'a, 'i>> {
    node.children().find(|n| n.has_tag_name(tag))
}

fn value(node: Node<'_, '_>, tag: &str) -> Option<String> {
    child(node, tag)?
        .text()
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(str::to_owned)
}

fn flag(node: Node<'_, '_>, tag: &str) -> bool {
    value(node, tag).is_some_and(|x| x == "1" || x.eq_ignore_ascii_case("true"))
}

fn epsg(text: &str) -> Option<u32> {
    let v = text.trim();
    v.strip_prefix("EPSG:")
        .unwrap_or(v)
        .trim()
        .parse()
        .ok()
        .filter(|&n| n > 0)
}

pub(crate) fn xml(text: &str) -> std::result::Result<Document<'_>, roxmltree::Error> {
    Document::parse_with_options(
        text,
        ParsingOptions {
            nodes_limit: 250_000,
            ..Default::default()
        },
    )
}

pub(crate) fn xml_text(name: &str, raw: &[u8]) -> String {
    if name == "VARIABLES" && (raw.starts_with(&[b'<', 0]) || raw.starts_with(&[0xff, 0xfe])) {
        let s = encoding_rs::UTF_16LE.decode(raw).0;
        // Some writers emit two sibling roots. Only NCXML has project data.
        return s[s.find("<NCXML").unwrap_or(0)..]
            .trim_end_matches('\0')
            .to_owned();
    }
    let bytes = raw.split(|&x| x == 0).next().unwrap_or_default();
    match std::str::from_utf8(bytes) {
        Ok(x) => x.to_owned(),
        Err(_) => decode(bytes),
    }
}

impl Metadata {
    pub(crate) fn parse(&mut self, name: &str, b: Bytes<'_>, xml_budget: &mut usize) -> Result<()> {
        match name {
            "MPROJ" => return self.projection.parse_mproj(b),
            "SYMBOLS" => {
                let n = b.u32(20)? as usize;
                if n > b.len().saturating_sub(28) / 115 {
                    return Err(b.invalid(20, "truncated symbol library table"));
                }
                for i in 0..n {
                    self.symbol_libraries.push(b.string(28 + i * 115, 100)?);
                }
                return Ok(());
            }
            "CONMAN" | "NCDD" | "REF" | "TILED_XML" | "VARIABLES" => (),
            _ => return Ok(()),
        }
        let raw = b
            .data
            .get(16..)
            .ok_or_else(|| b.invalid(16, "missing metadata body"))?;
        *xml_budget = xml_budget
            .checked_sub(raw.len())
            .ok_or_else(|| crate::Error::limit(b.offset, "metadata XML size"))?;
        let text = xml_text(name, raw);
        if text.trim().is_empty() {
            return Ok(());
        }
        let doc = xml(&text).map_err(|_| b.invalid(16, "invalid or unsupported metadata XML"))?;
        let root = doc.root_element();
        match name {
            "CONMAN" | "NCDD" => self.schemas.extend(schemas(root, name)),
            "REF" => {
                let p = &mut self.projection;
                if let Some(code) = value(root, "EPSG").and_then(|x| epsg(&x)) {
                    p.ref_epsg = Some(code);
                }
                if let Some(v) = value(root, "DatumName") {
                    p.datum_name = Some(v);
                }
                if let Some(v) = value(root, "ProjectionName") {
                    p.projection_name = Some(v);
                }
                for n in root.descendants().filter(|n| n.has_tag_name("Reference")) {
                    let params = child(n, "RefParams");
                    self.references.push(Reference {
                        keyword: value(n, "RefKeyword").unwrap_or_default(),
                        name: value(n, "RefName").unwrap_or_default(),
                        alias: params.and_then(|p| value(p, "AliasName")),
                        table: params.and_then(|p| value(p, "TableName")),
                        active: flag(n, "Active"),
                    });
                }
            }
            "TILED_XML" => {
                self.projection.tiled_epsg = value(root, "SRS")
                    .and_then(|x| epsg(&x))
                    .or_else(|| child(root, "PROJECTWORLD")?.attribute("SRS").and_then(epsg));
                self.projection.wkt = value(root, "WKT");
            }
            "VARIABLES" => {
                for v in root.descendants().filter(|n| n.has_tag_name("Variable")) {
                    if let Some(name) = value(v, "Name") {
                        self.variables.push(Variable {
                            name,
                            value: value(v, "Value").unwrap_or_default(),
                            display_name: value(v, "DisplayName"),
                            value_type: value(v, "ValueType"),
                            category: value(v, "Category"),
                        });
                    }
                }
            }
            _ => (),
        }
        Ok(())
    }
}

fn schemas(root: Node<'_, '_>, source: &str) -> Vec<Schema> {
    let (table, fields, field, col_name, typ, pk) = if source == "CONMAN" {
        (
            "TCMTable",
            "TCMColumns",
            "TCMColumn",
            "ColumnName",
            "ColumnType",
            "IsPrimaryKey",
        )
    } else {
        (
            "Table",
            "Fields",
            "Field",
            "FieldName",
            "FieldType",
            "IsKey",
        )
    };
    root.descendants()
        .filter(|n| n.has_tag_name(table))
        .filter_map(|t| {
            let name = value(t, "TableName")?;
            // Only direct children of the schema. Layouts contain copies.
            let columns = child(t, fields)?
                .children()
                .filter(|n| n.has_tag_name(field))
                .filter_map(|n| {
                    let fc = child(n, "TCMFeatureClass");
                    Some(Column {
                        name: value(n, col_name)?,
                        data_type: value(n, typ),
                        primary_key: flag(n, pk),
                        feature_class: fc.and_then(|f| value(f, "FeatureClassName")),
                        geometry_type: fc.and_then(|f| value(f, "GeometryType")),
                    })
                })
                .collect();
            Some(Schema {
                source: source.to_owned(),
                name,
                columns,
            })
        })
        .collect()
}

#[derive(Debug, Clone, Serialize)]
pub struct LineStyle {
    pub name: String,
    pub description: String,
    pub count: i8,
    /// Negative counts and large entries encode more complex patterns.
    pub pattern: Vec<f64>,
}

pub(crate) fn line_styles(b: Bytes<'_>) -> Result<Vec<LineStyle>> {
    if !(b.len() - 5).is_multiple_of(219) {
        return Err(b.invalid(5, "unknown line style stride"));
    }
    let n = (b.len() - 5) / 219;
    if n > 65536 {
        return Err(b.invalid(5, "too many line styles"));
    }
    (0..n)
        .map(|i| {
            let at = 5 + i * 219;
            let count = b.u8(at + 93)? as i8;
            let m = count.unsigned_abs() as usize;
            if m > 28 {
                return Err(b.invalid(at + 93, "invalid line pattern size"));
            }
            let pattern = (0..m)
                .map(|j| b.f32(at + 104 + 4 * j))
                .collect::<Result<Vec<_>>>()?;
            Ok(LineStyle {
                description: b.string(at, 81)?,
                name: b.string(at + 82, 10)?,
                count,
                pattern,
            })
        })
        .collect()
}

pub(crate) fn libraries(b: Bytes<'_>) -> Result<Vec<String>> {
    let n = b.u32(5)? as usize;
    if n > (b.len() - 9) / 80 || n > 65536 {
        return Err(b.invalid(5, "invalid library table size"));
    }
    (0..n).map(|i| b.string(9 + 80 * i, 79)).collect()
}
