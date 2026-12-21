# ezncz

Read Netcad **NCZ** drawings from Rust, Python or WebAssembly. Inspect layers and metadata, select geometry, export DXF or GIS data, and create an offline HTML preview.

[日本語ガイド](docs/USAGE.ja.md) · [Binary layout](docs/NCZ_FORMAT.md) · [Validation and limitations](docs/VALIDATION.md)

This is an independent, read-only implementation. The test drawings cover selected 5.1, 5.2, 7.6, 8.0 and 8.5 layouts. Keep the source file. An export cannot preserve every NCZ feature.

## Open a local file in a browser

Open a built `dist/ezncz-viewer.html` in Chrome and drop an NCZ onto it. Search for a parcel, GIS key, text or a model record such as `#61`. Click the drawing to inspect coordinates and record JSON. The file includes the Rust reader and works offline. See [build steps](#webassembly) to generate it from source.

## Install from this checkout

Use Python 3.10+ and Rust 1.88+ for a source build.

```sh
python -m pip install .
# Or include all conversion backends
python -m pip install ".[all]"
```

Reading, SVG and HTML need no additional Python packages. Choose `.[dxf]` for ezdxf, `.[pdf]` for CairoSVG with a system Cairo library, `.[gis]` for pyproj, or `.[gpkg]` for GeoPackage via pyogrio and Shapely.

## Read a drawing

```python
import ezncz

doc = ezncz.readfile("drawing.ncz")
print(doc.version, doc.counts, doc.bounds)
for layer in doc.layers:
    print(layer.id, layer.name, layer.rgb)

for entity in doc.query("LINE TEXT"):
    print(entity.type, entity.layer, entity.position)

for parcel in doc.query("POLYGON"):
    print(parcel.label, parcel.points, parcel.attributes)
    print(parcel.area_xy, parcel.length_xy, parcel.path_value)

doc.to_html("drawing.html")
report = doc.to_dxf("drawing.dxf")
print(report.written, report.skipped, report.approximations)
```

`layer.visible` is the display state stored by 8.x producers and `None` where the file does not tell. Readers and exporters here keep every layer. See [the layer notes](docs/NCZ_FORMAT.md#header-and-layers) before hiding anything on it.

Coordinates use **(easting, northing, elevation)** in the original drawing units. Angles are radians. The first two components are in CAD XY order. A polygon may close implicitly. Check `entity.closed` before joining its last vertex to its first.

For type 7 paths, `length_xy` includes the closing edge of a polygon. Polygon `area_xy` is the absolute shoelace area in squared source units. Both measurements stay in the source plane even when exported to GIS. The separate `path_value` comes from the file. Its meaning is unconfirmed, including on cadastral layers.

## Inspect before decoding

```python
from pathlib import Path
import ezncz

catalog = ezncz.scan(Path("drawing.ncz"))
print(catalog.header, catalog.counts, catalog.diagnostics)
print(catalog.metadata.schemas, catalog.projection)
if catalog.layers:
    selection = catalog.decode(layers=[catalog.layers[0].id])
    for item in selection.query("POINT LINE"):
        print(item.offset, item.points)
if catalog.definitions:
    block = catalog.decode(definition=0)
    print(block.counts)
```

- `scan(path_or_bytes)` owns one snapshot. It indexes blocks, definitions and records without building vertex arrays. `catalog.decode_record(i)` reads one indexed record. `catalog.preview` returns embedded BMP or PNG bytes when available.
- `read(bytes_or_path)` and `readfile(path)` decode model space. Pass `layers=` with IDs or exact names to limit the work. Entity objects and their Python vertex tuples are materialized on access. Queries and slices retain source order.
- `doc.tables` groups graphical table records by `@TAB` key. `doc.metadata` exposes named blocks, project variables, references, schemas, fonts, symbol libraries and line patterns. The reader never follows external references.
- `doc.raw(entity)` returns the original kind-21/22 block. Use `catalog.records[entity.record_index].extension` and `catalog.block_bytes(i)` for separate continuation blocks. Unknown metadata is accessible through `catalog.metadata.named_blocks`.
- Invalid framing raises `NczError`. A bounded record with unsupported geometry becomes `Unknown` with a diagnostic. Use `strict=True` to reject it. Optional metadata and header disagreements can still produce diagnostics. Resource limits raise `NczLimitError` in either mode.

## Command line

```sh
ezncz info drawing.ncz --decode
ezncz convert drawing.ncz review.html
ezncz convert drawing.ncz outline.svg --layer PARSEL
ezncz convert drawing.ncz preview.pdf
ezncz convert drawing.ncz drawing.dxf --strict
```

The HTML file opens locally and has layer filters, pan, zoom and an object inspector. Search by parcel label, text, GIS class or reference key. `--layer` can be repeated. The CLI requires `--force` to replace an output. DXF retains Z unless you request `--flat`. Zero-size symbols and entries without a position are omitted from DXF. External symbols use proxy blocks. Smart objects use insertion points. Check the conversion report.

### GIS

Specify the actual source CRS. Embedded projection fields can disagree. These examples assume you have verified that the input is in **TUREF / TM30**.

```sh
ezncz convert drawing.ncz parcels.geojson --source-crs EPSG:5254
ezncz convert drawing.ncz parcels.gpkg --source-crs EPSG:5254
```

`doc.to_geojson(source_crs="EPSG:5254")` returns a FeatureCollection in WGS 84 longitude/latitude. `doc.to_geopackage("parcels.gpkg", source_crs="EPSG:5254")` writes source XY to separate point, line, polygon and unplaced tables and returns row counts. Both are 2D. Circles and arcs are sampled with `segments=96` per revolution by default. GIS class names and reference keys are identifiers. Their presence does not imply that a referenced database is available.

## Rust

```rust
use ezncz_core::{Catalog, Limits, Selection};

fn main() -> ezncz_core::Result<()> {
    let catalog = Catalog::open("drawing.ncz", Limits::default())?;
    let doc = catalog.decode(Selection::default())?;
    for line in doc.query("LINE") {
        println!("{} {:?}", line.layer_id, line.geometry.points());
    }
    Ok(())
}
```

Run `cargo run --release -p ezncz-core --example inspect -- drawing.ncz` from this checkout. An application in another workspace can use a path dependency on `crates/ezncz-core`.

## WebAssembly

To build the single-file inspector, use Python 3.10+ and wasm-pack.

```sh
rustup target add wasm32-unknown-unknown
wasm-pack build crates/ezncz-wasm --target no-modules --release --no-opt --out-dir ../../dist/wasm-inline --locked
python scripts/build_viewer.py
```

The inspector uses a Web Worker and OffscreenCanvas. It reads model space, has a 128 MiB file limit and previews symbols, inserts and smart objects with generic shapes. Long JSON previews are truncated. For sharing a rendered selection without a file chooser, use Python's `doc.to_html()`.

For an application importing the ES module, use the web target.

```sh
rustup target add wasm32-unknown-unknown
wasm-pack build crates/ezncz-wasm --target web --release --no-opt --out-dir ../../dist/wasm-web --locked
```

Serve the generated files over HTTP. For a browser file input named `input`, use an ES module.

```js
import init, { NczCatalog } from "./dist/wasm-web/ezncz_wasm.js";
await init();
const catalog = new NczCatalog(new Uint8Array(await input.files[0].arrayBuffer()));
try {
  const info = JSON.parse(catalog.infoJson());
  for (let i = 0; i < info.record_count; i += 512) {
    const items = JSON.parse(catalog.entitiesJson(i, 512));
    console.log(items.length);
  }
} finally {
  catalog.free();
}
```

The window covers indexed records, including definition members skipped in the output. Advance by the requested window size. The optional third argument selects a layer ID. `recordJson(index)` includes definition members. For raw access use `recordInfoJson(i)` to obtain a block index, `blockInfoJson(j)` for its offset and size, and `blockBytes(j)` for the complete source block.

## Development

```sh
uv sync --locked --all-extras
uv run --all-extras pytest -q
cargo test --workspace --locked
```

Tests build small, hand-specified byte sequences in memory. Third-party drawings are excluded from the repository and distributions. See [validation](docs/VALIDATION.md) for the optional checks against public samples, DXF comparison and build instructions.

## License

MIT. See [LICENSE](LICENSE). The license covers this implementation. Obtain sample data from its respective source.
