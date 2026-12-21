//! Run with `cargo run -p ezncz-core --example inspect -- drawing.ncz`.
use ezncz_core::{Catalog, Limits, Selection};
use std::collections::BTreeMap;

fn main() -> Result<(), Box<dyn std::error::Error>> {
    for path in std::env::args_os().skip(1) {
        let c = Catalog::open(&path, Limits::default())?;
        let doc = c.decode(Selection::default())?;
        let mut kinds = BTreeMap::new();
        for e in &doc.entities {
            *kinds.entry(e.geometry.type_name()).or_insert(0usize) += 1;
        }
        println!(
            "{path:?} {:?} layers={} model={} GIS={} definition members={} schemas={} {kinds:?}",
            c.header.version,
            c.layers.len(),
            c.counts.model_space,
            c.counts.gis,
            c.counts.definitions,
            c.metadata.schemas.len()
        );
        for d in doc.diagnostics.iter().take(10) {
            eprintln!("{} at {}: {}", d.code, d.offset, d.message);
        }
    }
    Ok(())
}
