use crate::{
    binary::Bytes, geometry, layer, scan_blocks, Block, Counts, Definition, Diagnostic, Entity,
    Error, ErrorKind, Geometry, Header, Layer, Limits, Metadata, Record, Result,
};
use std::{collections::BTreeSet, fs::File, io::Read, ops::Deref, path::Path, sync::Arc};

/// An immutable index shared by selections from the same snapshot.
#[derive(Clone, Debug)]
pub struct Catalog(Arc<Index>);

#[derive(Debug)]
pub struct Index {
    data: Vec<u8>,
    limits: Limits,
    remaining_xml: usize,
    pub blocks: Vec<Block>,
    pub header: Header,
    pub layers: Vec<Layer>,
    pub records: Vec<Record>,
    pub definitions: Vec<Definition>,
    pub metadata: Metadata,
    pub counts: Counts,
    pub diagnostics: Vec<Diagnostic>,
}

impl Deref for Catalog {
    type Target = Index;
    fn deref(&self) -> &Index {
        &self.0
    }
}

#[derive(Debug, Default, Clone, Copy)]
pub struct Selection<'a> {
    /// None selects all layers, an empty slice selects none.
    pub layer_ids: Option<&'a [u16]>,
    /// None selects model space. Definition IDs are zero-based.
    pub definition: Option<usize>,
    /// Reject malformed or unsupported geometry instead of retaining an Unknown.
    pub strict: bool,
}

#[derive(Debug)]
pub struct Document {
    pub catalog: Catalog,
    pub entities: Vec<Entity>,
    pub diagnostics: Vec<Diagnostic>,
}

impl Document {
    /// Extents of this selection, independent of the file header's viewport.
    pub fn bounds(&self) -> Option<crate::Bounds> {
        self.entities
            .iter()
            .filter_map(Entity::drawing_bounds)
            .reduce(crate::Bounds::union)
    }

    pub fn query<'a>(&'a self, types: &'a str) -> impl Iterator<Item = &'a Entity> {
        self.entities.iter().filter(move |e| {
            types
                .split_whitespace()
                .any(|t| t == "*" || e.geometry.type_name().eq_ignore_ascii_case(t))
        })
    }
}

fn read_header(b: Bytes<'_>) -> Result<Header> {
    let mut offsets = [0; 10];
    for (i, value) in offsets.iter_mut().enumerate() {
        *value = b.u32(9 + i * 4)?;
    }
    Ok(Header {
        version: None,
        declared_size: b.u32(5)?,
        section_offsets: offsets,
        bounds: b.bounds(49),
        declared_count: b.u32(81)?,
        viewport: None,
    })
}

impl Catalog {
    pub fn open(path: impl AsRef<Path>, limits: Limits) -> Result<Self> {
        let file = File::open(path)?;
        if file.metadata()?.len() > limits.max_bytes as u64 {
            return Err(Error::limit(0, "file size"));
        }
        let mut data = Vec::new();
        file.take((limits.max_bytes as u64).saturating_add(1))
            .read_to_end(&mut data)?;
        Self::from_vec(data, limits)
    }

    pub fn from_bytes(data: &[u8], limits: Limits) -> Result<Self> {
        if data.len() > limits.max_bytes {
            return Err(Error::limit(0, "file size"));
        }
        Self::from_vec(data.to_vec(), limits)
    }

    pub fn from_vec(data: Vec<u8>, limits: Limits) -> Result<Self> {
        if data.first() != Some(&1) {
            return Err(Error::invalid(0, "expected NCZ file header (kind 1)"));
        }
        let blocks = scan_blocks(&data, limits)?;
        let mut header = read_header(blocks[0].view(&data))?;
        let mut counts = Counts::default();
        let mut diagnostics = Vec::new();
        let mut records = Vec::new();
        let mut layers = Vec::new();
        let mut metadata = Metadata::default();
        let mut definitions: Vec<Definition> = Vec::new();
        let mut current = None;
        let mut xml_budget = limits.max_xml_bytes;
        let mut libraries = Vec::new();
        if header.declared_size != 0 && header.declared_size as usize != data.len() {
            diagnostics.push(Diagnostic::new(
                5,
                "size_mismatch",
                format!(
                    "header reports {} bytes, observed {}",
                    header.declared_size,
                    data.len()
                ),
            ));
        }
        // Actual block boundaries are authoritative. These pointers are
        // advisory, with both null and UINT32_MAX used for absent sections.
        for (slot, &pos) in header.section_offsets.iter().enumerate() {
            if pos != 0
                && pos != u32::MAX
                && blocks
                    .binary_search_by_key(&(pos as usize), |b| b.offset)
                    .is_err()
            {
                diagnostics.push(Diagnostic::new(
                    9 + slot * 4,
                    "invalid_section_offset",
                    format!("no block begins at byte {pos}"),
                ));
            }
        }
        for (i, block) in blocks.iter().enumerate().skip(1) {
            let b = block.view(&data);
            match block.kind {
                1 => return Err(b.invalid(0, "multiple file headers")),
                4 => header.viewport = b.bounds(5),
                6 => layers = layer::parse_layers(b, &mut diagnostics)?,
                8 | 11 | 12 => {
                    let result = match block.kind {
                        8 => crate::metadata::line_styles(b)
                            .map(|styles| metadata.line_styles = styles),
                        11 => crate::metadata::libraries(b).map(|fonts| metadata.fonts = fonts),
                        _ => crate::metadata::libraries(b).map(|names| libraries = names),
                    };
                    if let Err(e) = result {
                        diagnostics.push(Diagnostic::new(e.offset, "style_table", e.message));
                    }
                }
                15 => {
                    if current.is_some() {
                        return Err(b.invalid(0, "nested block definition"));
                    }
                    current = Some(definitions.len());
                    definitions.push(Definition {
                        name: b.string(5, 255)?,
                        block_index: i,
                        first_record: records.len(),
                        record_count: 0,
                    });
                }
                16 | 23 => current = None,
                21 | 22 => {
                    let type_code = b.u8(6)?;
                    // End marker. Its zeros are not a surveyed point.
                    if type_code == 14
                        && block.kind == 21
                        && b.data[5] == 14
                        && b.len() == 86
                        && b.data[7..].iter().all(|&v| v == 0)
                    {
                        continue;
                    }
                    let layer_id = b.u8(7)? as u16;
                    let extension = (blocks[i - 1].kind == 33).then_some(i - 1);
                    records.push(Record {
                        block_index: i,
                        type_code,
                        layer_id,
                        definition: current,
                        extension,
                    });
                    if let Some(id) = current {
                        definitions[id].record_count += 1;
                        counts.definitions += 1;
                    } else {
                        counts.model_space += 1;
                        counts.gis += usize::from(block.kind == 22);
                        *counts.by_type.entry(type_code).or_default() += 1;
                        *counts.by_layer.entry(layer_id).or_default() += 1;
                    }
                }
                25 => header.version = Some(b.string(5, 255)?),
                28 => {
                    let name = b.string(5, 255)?;
                    metadata
                        .named_blocks
                        .entry(name.clone())
                        .or_default()
                        .push(i);
                    match metadata.parse(&name, b, &mut xml_budget) {
                        Err(e) if e.kind == ErrorKind::Limit => return Err(e),
                        Err(e) => diagnostics.push(Diagnostic::new(
                            e.offset,
                            "metadata",
                            format!("{name}: {}", e.message),
                        )),
                        Ok(()) => (),
                    }
                }
                _ => (),
            }
        }
        if current.is_some() {
            return Err(Error::invalid(data.len(), "unterminated block definition"));
        }
        if metadata.symbol_libraries.is_empty() {
            metadata.symbol_libraries = libraries;
        }
        layer::apply_visibility(&mut layers, header.version.as_deref());
        if let Some(ids) = metadata.named_blocks.get("LEX.ST2") {
            for &i in ids {
                if let Err(e) = layer::apply_colors(blocks[i].view(&data), &mut layers) {
                    diagnostics.push(Diagnostic::new(e.offset, "layer_colors", e.message));
                }
            }
        }
        if header.declared_count > 0 && header.declared_count as usize != counts.model_space {
            diagnostics.push(Diagnostic::new(
                81,
                "count_mismatch",
                format!(
                    "header reports {} objects, indexed {} in model space",
                    header.declared_count, counts.model_space
                ),
            ));
        }
        for &id in counts.by_layer.keys() {
            if id as usize >= layers.len() {
                diagnostics.push(Diagnostic::new(
                    0,
                    "unknown_layer",
                    format!("no table entry for layer {id}"),
                ));
            }
        }
        Ok(Self(Arc::new(Index {
            data,
            limits,
            remaining_xml: xml_budget,
            header,
            blocks,
            records,
            layers,
            metadata,
            definitions,
            diagnostics,
            counts,
        })))
    }

    pub fn file_size(&self) -> usize {
        self.data.len()
    }
    pub fn block_bytes(&self, index: usize) -> Option<&[u8]> {
        self.blocks.get(index)?.bytes(&self.data)
    }

    pub fn record_bytes(&self, index: usize) -> Option<&[u8]> {
        self.block_bytes(self.records.get(index)?.block_index)
    }

    pub fn decode_record(&self, index: usize) -> Result<Entity> {
        let mut xml = self.remaining_xml;
        self.decode_one(index, self.limits.max_vertices, &mut xml)
    }

    fn decode_one(
        &self,
        index: usize,
        vertices: usize,
        remaining_xml: &mut usize,
    ) -> Result<Entity> {
        let record = self
            .records
            .get(index)
            .ok_or_else(|| Error::invalid(0, "record index out of range"))?;
        let b = self.blocks[record.block_index].view(&self.data);
        let extension = record.extension.map(|i| self.blocks[i].view(&self.data));
        let sample = self
            .header
            .version
            .as_deref()
            .is_some_and(|v| v.ends_with("-SAMPLE"));
        let entity = geometry::parse(
            index,
            *record,
            b,
            extension,
            sample,
            vertices,
            remaining_xml,
        )?;
        if entity.geometry.points().len() > vertices {
            return Err(Error::limit(b.offset, "vertex count"));
        }
        Ok(entity)
    }

    pub fn decode(&self, selection: Selection<'_>) -> Result<Document> {
        if selection
            .definition
            .is_some_and(|id| id >= self.definitions.len())
        {
            return Err(Error::invalid(0, "definition index out of range"));
        }
        let mut diagnostics = self.diagnostics.clone();
        let mut entities = Vec::new();
        let mut remaining = self.limits.max_vertices;
        let mut remaining_xml = self.remaining_xml;
        let mut large_z = 0;
        let mut unplaced = 0;
        let mut zero_circles = 0;
        let layers = selection
            .layer_ids
            .map(|ids| ids.iter().copied().collect::<BTreeSet<_>>());
        let range = match selection.definition {
            Some(id) => {
                let d = &self.definitions[id];
                d.first_record..d.first_record + d.record_count
            }
            None => 0..self.records.len(),
        };
        for i in range {
            let record = &self.records[i];
            if record.definition != selection.definition
                || layers
                    .as_ref()
                    .is_some_and(|ids| !ids.contains(&record.layer_id))
            {
                continue;
            }
            let e = match self.decode_one(i, remaining, &mut remaining_xml) {
                Ok(entity) => {
                    if let Geometry::Unknown { reason } = &entity.geometry {
                        if selection.strict {
                            return Err(Error::invalid(entity.offset, reason));
                        }
                        diagnostics.push(Diagnostic::new(
                            entity.offset,
                            "unsupported_geometry",
                            reason,
                        ));
                    }
                    entity
                }
                Err(e) if e.kind == ErrorKind::Limit || selection.strict => return Err(e),
                Err(e) => {
                    let b = self.blocks[record.block_index].view(&self.data);
                    diagnostics.push(Diagnostic::new(e.offset, "invalid_geometry", &e.message));
                    geometry::unknown(i, *record, b, e.message)
                }
            };
            if e.geometry.points().iter().any(|p| p.z.abs() > 1e6) {
                large_z += 1;
            }
            if matches!(e.geometry, Geometry::Circle { radius: 0.0, .. }) {
                zero_circles += 1;
            }
            if matches!(e.geometry, Geometry::TableEntry { .. }) {
                unplaced += 1;
            }
            remaining = remaining
                .checked_sub(e.geometry.points().len())
                .ok_or_else(|| Error::limit(e.offset, "vertex count"))?;
            entities.push(e);
        }
        if large_z > 0 {
            diagnostics.push(Diagnostic::new(
                0,
                "extreme_z",
                format!("{large_z} records with |Z| above 1,000,000 retained verbatim"),
            ));
        }
        if zero_circles > 0 {
            diagnostics.push(Diagnostic::new(
                0,
                "zero_radius",
                format!("{zero_circles} circles with zero radius retained"),
            ));
        }
        if unplaced > 0 {
            diagnostics.push(Diagnostic::new(
                0,
                "unplaced_table",
                format!("{unplaced} @TAB members without usable coordinates"),
            ));
        }
        Ok(Document {
            catalog: self.clone(),
            entities,
            diagnostics,
        })
    }
}
