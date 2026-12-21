//! Keep the binary and bulk geometry in Rust. Python receives one requested
//! record at a time, rather than a second copy of every vertex in the file.
use ezncz_core::{Catalog, Document, Error, ErrorKind, Limits, Selection};
use pyo3::{
    create_exception,
    exceptions::{PyIndexError, PyOSError, PyValueError},
    prelude::*,
    types::{PyBytes, PyDict},
};
use pythonize::pythonize;
use std::{
    collections::{BTreeMap, BTreeSet},
    path::PathBuf,
};

create_exception!(ezncz, NczError, PyValueError);
create_exception!(ezncz, NczLimitError, NczError);

fn error(e: Error) -> PyErr {
    match e.kind {
        ErrorKind::Limit => NczLimitError::new_err(e.to_string()),
        ErrorKind::Invalid => NczError::new_err(e.to_string()),
        ErrorKind::Io => PyOSError::new_err(e.message),
    }
}

fn out_of_bounds() -> PyErr {
    PyIndexError::new_err("NCZ index out of range")
}

type Budgets = (usize, usize, usize, usize);

fn limits((max_bytes, max_blocks, max_vertices, max_xml_bytes): Budgets) -> Limits {
    Limits {
        max_bytes,
        max_blocks,
        max_vertices,
        max_xml_bytes,
    }
}

#[pyfunction]
fn scan_file(py: Python<'_>, path: PathBuf, budgets: Budgets) -> PyResult<NativeCatalog> {
    py.detach(|| Catalog::open(path, limits(budgets)))
        .map(NativeCatalog)
        .map_err(error)
}

#[pyfunction]
fn scan_bytes(py: Python<'_>, data: &[u8], budgets: Budgets) -> PyResult<NativeCatalog> {
    py.detach(|| Catalog::from_bytes(data, limits(budgets)))
        .map(NativeCatalog)
        .map_err(error)
}

#[pyclass(module = "ezncz._core", frozen)]
struct NativeCatalog(Catalog);

#[pymethods]
impl NativeCatalog {
    fn info<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyDict>> {
        let c = &self.0;
        let d = PyDict::new(py);
        d.set_item("header", pythonize(py, &c.header)?)?;
        d.set_item("layers", pythonize(py, &c.layers)?)?;
        d.set_item("metadata", pythonize(py, &c.metadata)?)?;
        d.set_item("definitions", pythonize(py, &c.definitions)?)?;
        d.set_item("diagnostics", pythonize(py, &c.diagnostics)?)?;
        d.set_item("counts", pythonize(py, &c.counts)?)?;
        d.set_item("file_size", c.file_size())?;
        d.set_item("block_count", c.blocks.len())?;
        d.set_item("record_count", c.records.len())?;
        d.set_item("preview_index", c.blocks.iter().position(|b| b.kind == 14))?;
        Ok(d)
    }

    fn block<'py>(&self, py: Python<'py>, i: usize) -> PyResult<Bound<'py, PyAny>> {
        Ok(pythonize(
            py,
            self.0.blocks.get(i).ok_or_else(out_of_bounds)?,
        )?)
    }
    fn record<'py>(&self, py: Python<'py>, i: usize) -> PyResult<Bound<'py, PyAny>> {
        Ok(pythonize(
            py,
            self.0.records.get(i).ok_or_else(out_of_bounds)?,
        )?)
    }
    fn block_bytes<'py>(&self, py: Python<'py>, i: usize) -> PyResult<Bound<'py, PyBytes>> {
        Ok(PyBytes::new(
            py,
            self.0.block_bytes(i).ok_or_else(out_of_bounds)?,
        ))
    }
    fn record_bytes<'py>(&self, py: Python<'py>, i: usize) -> PyResult<Bound<'py, PyBytes>> {
        Ok(PyBytes::new(
            py,
            self.0.record_bytes(i).ok_or_else(out_of_bounds)?,
        ))
    }

    fn decode_record<'py>(&self, py: Python<'py>, i: usize) -> PyResult<Bound<'py, PyAny>> {
        if i >= self.0.records.len() {
            return Err(out_of_bounds());
        }
        let e = self.0.decode_record(i).map_err(error)?;
        Ok(pythonize(py, &e)?)
    }

    fn decode(
        &self,
        py: Python<'_>,
        layers: Option<Vec<u16>>,
        definition: Option<usize>,
        strict: bool,
    ) -> PyResult<NativeDocument> {
        py.detach(|| {
            self.0.decode(Selection {
                layer_ids: layers.as_deref(),
                definition,
                strict,
            })
        })
        .map(NativeDocument)
        .map_err(error)
    }
}

#[pyclass(module = "ezncz._core", frozen)]
struct NativeDocument(Document);

#[pymethods]
impl NativeDocument {
    fn __len__(&self) -> usize {
        self.0.entities.len()
    }

    fn entity<'py>(&self, py: Python<'py>, i: usize) -> PyResult<Bound<'py, PyAny>> {
        Ok(pythonize(
            py,
            self.0.entities.get(i).ok_or_else(out_of_bounds)?,
        )?)
    }

    fn diagnostics<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        Ok(pythonize(py, &self.0.diagnostics)?)
    }

    fn indices(&self, py: Python<'_>, types: Vec<String>, layers: Option<Vec<u16>>) -> Vec<usize> {
        let layers = layers.map(|ids| ids.into_iter().collect::<BTreeSet<_>>());
        py.detach(|| {
            self.0
                .entities
                .iter()
                .enumerate()
                .filter_map(|(i, e)| {
                    if layers
                        .as_ref()
                        .is_some_and(|ids| !ids.contains(&e.layer_id))
                    {
                        return None;
                    }
                    types
                        .iter()
                        .any(|t| t == "*" || t == e.geometry.type_name())
                        .then_some(i)
                })
                .collect()
        })
    }

    fn bounds(&self) -> Option<(f64, f64, f64, f64)> {
        self.0
            .bounds()
            .map(|b| (b.min_x, b.min_y, b.max_x, b.max_y))
    }
    fn counts(&self) -> BTreeMap<&'static str, usize> {
        let mut result = BTreeMap::new();
        for e in &self.0.entities {
            *result.entry(e.geometry.type_name()).or_default() += 1;
        }
        result
    }

    fn table_indices(&self) -> BTreeMap<&str, Vec<usize>> {
        let mut tables = BTreeMap::new();
        for (i, e) in self.0.entities.iter().enumerate() {
            if let Some(a) = &e.attributes {
                if a.key
                    .strip_prefix("@TAB")
                    .is_some_and(|v| !v.is_empty() && v.bytes().all(|c| c.is_ascii_digit()))
                {
                    tables
                        .entry(a.key.as_str())
                        .or_insert_with(Vec::new)
                        .push(i);
                }
            }
        }
        tables
    }
}

#[pymodule]
fn _core(m: &Bound<'_, PyModule>) -> PyResult<()> {
    let py = m.py();
    m.add("NczError", py.get_type::<NczError>())?;
    m.add("NczLimitError", py.get_type::<NczLimitError>())?;
    m.add_class::<NativeCatalog>()?;
    m.add_class::<NativeDocument>()?;
    m.add_function(wrap_pyfunction!(scan_file, m)?)?;
    m.add_function(wrap_pyfunction!(scan_bytes, m)?)?;
    Ok(())
}
