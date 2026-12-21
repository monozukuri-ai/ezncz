//! A snapshot index for browser workers and Node. Queries cover bounded
//! windows of the record index and never require a full JSON drawing.
use ezncz_core::{Catalog, Limits};
use serde_json::json;
use wasm_bindgen::prelude::*;

#[wasm_bindgen]
pub struct NczCatalog {
    inner: Catalog,
}

fn js_error(error: impl std::fmt::Display) -> JsError {
    JsError::new(&error.to_string())
}

#[wasm_bindgen]
impl NczCatalog {
    #[wasm_bindgen(constructor)]
    pub fn new(bytes: &[u8]) -> Result<NczCatalog, JsError> {
        let limits = Limits {
            max_bytes: 128 * 1024 * 1024,
            max_blocks: 1_000_000,
            max_vertices: 1_000_000,
            ..Limits::default()
        };
        Ok(Self {
            inner: Catalog::from_bytes(bytes, limits).map_err(js_error)?,
        })
    }

    #[wasm_bindgen(js_name=infoJson)]
    pub fn info_json(&self) -> String {
        let c = &self.inner;
        json!({
            "header":c.header,"layers":c.layers,"counts":c.counts,"definitions":c.definitions,
            "metadata":c.metadata,"diagnostics":c.diagnostics,"block_count":c.blocks.len(),
            "record_count":c.records.len(),"file_size":c.file_size(),
            "preview_index":c.blocks.iter().position(|b| b.kind == 14)
        })
        .to_string()
    }

    #[wasm_bindgen(js_name=recordJson)]
    pub fn record_json(&self, index: usize) -> Result<String, JsError> {
        let entity = self.inner.decode_record(index).map_err(js_error)?;
        serde_json::to_string(&entity).map_err(js_error)
    }

    /// Process at most `count` source records, omitting definition members
    /// and other layers. Advance `start` by `count`, even for an empty result.
    #[wasm_bindgen(js_name=entitiesJson)]
    pub fn entities_json(
        &self,
        start: usize,
        count: usize,
        layer: Option<u16>,
    ) -> Result<String, JsError> {
        let c = &self.inner;
        if count > 4096 || start > c.records.len() {
            return Err(js_error("record window out of range (maximum 4096)"));
        }
        let end = c.records.len().min(start.saturating_add(count));
        let mut remaining = 1_000_000_usize;
        let mut entities = Vec::new();
        for i in start..end {
            let r = c.records[i];
            if r.definition.is_none() && layer.is_none_or(|id| id == r.layer_id) {
                let e = c.decode_record(i).map_err(js_error)?;
                remaining = remaining
                    .checked_sub(e.geometry.points().len())
                    .ok_or_else(|| js_error("too many vertices, reduce window size"))?;
                entities.push(e);
            }
        }
        serde_json::to_string(&entities).map_err(js_error)
    }

    /// Metadata of a single block, including both declared and measured sizes.
    #[wasm_bindgen(js_name=blockInfoJson)]
    pub fn block_info_json(&self, index: usize) -> Result<String, JsError> {
        let block = self
            .inner
            .blocks
            .get(index)
            .ok_or_else(|| js_error("block index out of range"))?;
        serde_json::to_string(block).map_err(js_error)
    }

    /// Index entry without expanding vertex arrays or text. Use block_index
    /// and extension with blockBytes to inspect the original bytes.
    #[wasm_bindgen(js_name=recordInfoJson)]
    pub fn record_info_json(&self, index: usize) -> Result<String, JsError> {
        let record = self
            .inner
            .records
            .get(index)
            .ok_or_else(|| js_error("record index out of range"))?;
        serde_json::to_string(record).map_err(js_error)
    }

    #[wasm_bindgen(js_name=blockBytes)]
    pub fn block_bytes(&self, index: usize) -> Result<Vec<u8>, JsError> {
        self.inner
            .block_bytes(index)
            .map(|s| s.to_vec())
            .ok_or_else(|| js_error("block index out of range"))
    }
}
