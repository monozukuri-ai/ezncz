//! A read-only, two-stage reader for Netcad NCZ files.
//!
//! [`Catalog`] indexes a snapshot of the input without decoding vertices.
//! [`Catalog::decode`] and [`Catalog::decode_record`] read selected geometry.
//! All coordinates use east, north, elevation order. Angles are radians.

#![forbid(unsafe_code)]

mod binary;
mod block;
mod catalog;
mod error;
mod geometry;
mod layer;
mod metadata;
mod model;

pub use block::{scan_blocks, Block};
pub use catalog::{Catalog, Document, Index, Selection};
pub use error::{Diagnostic, Error, ErrorKind, Result};
pub use metadata::{Column, LineStyle, Metadata, Projection, Reference, Schema, Variable};
pub use model::*;

use std::path::Path;

/// Decode the model space of an in-memory drawing using the default limits.
pub fn read(data: &[u8]) -> Result<Document> {
    Catalog::from_bytes(data, Limits::default())?.decode(Selection::default())
}

/// Read and decode a file, excluding geometry that belongs to block definitions.
pub fn readfile(path: impl AsRef<Path>) -> Result<Document> {
    Catalog::open(path, Limits::default())?.decode(Selection::default())
}
