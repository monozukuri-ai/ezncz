# Validation

The observations here cover the exact files in [the manifest](../tests/corpus.json). They measure decoding, file-internal consistency and exchange with other readers. A matching count or successful DXF audit does not establish native visual fidelity.

## Implementation scope

| Phase | Implemented | Evidence and limits |
| --- | --- | --- |
| 1 | Framing, header, layers, preview, raw access | Sequential indexing with block-local bounds. Section pointers and declared counts are advisory. |
| 2 | Points, lines, text, polylines and polygons | Checked XY order, labels, Turkish text, closure flags, repeated endpoints and continuation records. |
| 3 | Circles, arcs, symbols and styles | Compact and regular arcs, source colors and simple dash patterns. External libraries, specialized line styles and native font metrics remain approximate. |
| 4 | Rust, Python, WebAssembly, DXF, SVG, HTML and PDF | Local builds, CLI, round trips and browser checks. Export reports disclose omissions and selected approximations. |
| 5 | Multiple versions and public drawing checks | 18 pinned files with 11 version strings, including two synthetic fixtures. No blanket compatibility claim for a version family. |
| 6 | GIS identifiers, schemas, projection fields, smart attributes and special geometry | Source XY GeoPackage and WGS 84 GeoJSON with an explicit CRS. No external database queries or native smart-object rendering. |

## Reproduce locally

```sh
uv sync --locked --all-extras
uv run --locked --all-extras pytest -q
uv run --locked --all-extras ruff check src tests scripts
uv run --locked --all-extras ruff format --check src tests scripts
cargo fmt --all --check
cargo clippy --workspace --all-targets --locked -- -D warnings
cargo test --workspace --locked
```

Core tests include deterministic truncation and byte mutations. Python tests assemble independent byte strings for the field layouts, including failure cases. The unit suite does not require a network connection after dependencies are installed.

### Optional external drawings

Read the manifest before downloading. Its source and page URLs identify the publishers. The files stay in ignored `.internal/corpus/`. Downloading is explicit. The downloader checks size and SHA-256 and never extracts arbitrary paths. For the two Çaykara RAR5 archives install the system libarchive library and the `corpus` dependency group. To test a subset, append filenames from the manifest to both scripts.

```sh
uv run --locked --all-extras --group corpus python scripts/fetch_corpus.py --reference-dxf
uv run --locked --all-extras python scripts/verify_corpus.py --dxf
uv run --locked --all-extras python scripts/compare_dxf.py .internal/corpus/paired1.ncz .internal/corpus/paired1.dxf
```

Omit `--dxf` for a faster read-only pass. The full DXF check uses temporary disk space and can use more than 700 MiB of memory. It decodes every definition separately. The DXF comparison reads model geometry and checks source offsets, layers and coordinates. Verifier assertions must be enabled.

### Corpus observations

| Local name | Producer string | Layers | Model records | Definition members | Kind 22 in model |
| --- | --- | ---: | ---: | ---: | ---: |
| [turkiye.NCZ](https://github.com/turkerakbulut/Tutorial.NCZ.Reader/blob/9603f2a42a903cc3aa44b7658e09a38ee2fb04fb/Tutorial.NCZ.Reader/Data/turkiye.NCZ) | 5.1.0.938N | 51 | 2,667 | 0 | 1,196 |
| [ornek_100.ncz](https://github.com/samethcan/netcad-araclari/blob/93295f31004bf45e327634bbea34029508b5a52f/tests/fixtures/ornek_100.ncz) (synthetic) | 8.5.6.1095 | 3 | 11 | 0 | 0 |
| [ornek_imar_projesi.ncz](https://github.com/MustafaBugraBEKDEMiR/cad-ncz-viewer/blob/730c772da4ca137d620b42f67d10fc16fb40fed3/samples/ornek_imar_projesi.ncz) (synthetic) | 5.2.0.1000-SAMPLE | 10 | 128 | 0 | 19 |
| [caykara1.ncz](https://www.caykara.bel.tr/Duyuru/98/uzungolyenimahalle-mahallesi-golbasi-mevkii-i-etap-parselasyon-plani-ilani) | 8.5.0.1654 | 26 | 3,933 | 160,439 | 347 |
| [caykara2.ncz](https://www.caykara.bel.tr/Duyuru/98/uzungolyenimahalle-mahallesi-golbasi-mevkii-i-etap-parselasyon-plani-ilani) | 8.5.0.1654 | 19 | 2,574 | 160,439 | 407 |
| [highway.ncz](https://github.com/emineeminesahin/HighwayProjectandExpropriationPlanonNetCAD/blob/7eb8b89ae64e4c2cfcf8eca4e49ee12982de13d9/TASARIM%2814046068%29.NCZ) | 7.6.0.511 | 156 | 197,100 | 27 | 25,343 |
| [ktun208.ncz](https://galileo.ktun.edu.tr/1205311/files/) | 7.6.0.295 | 7 | 58 | 0 | 0 |
| [ktun211.ncz](https://galileo.ktun.edu.tr/1205311/files/) | 7.6.0.295 | 9 | 3,564 | 0 | 1,735 |
| [ktun214.ncz](https://galileo.ktun.edu.tr/1205311/files/) | 7.6.0.295 | 5 | 111 | 0 | 3 |
| [paired1.ncz](https://github.com/evrek4/ncz-forge/blob/49a3bf7fc36bfb53ee901b7ecd8ad94a88e86daa/examples/103_11.NCZ) | 8.5.2.1027 | 47 | 918 | 0 | 147 |
| [parcel1.ncz](https://github.com/tanersb/netcadScripts/blob/4fae8dd9e493ca4066e1745767e66c4981c43209/netcad_nokta_to_txt_in_app/106-20%20DURUMHAR%C4%B0TASI.NCZ) | 5.2.0.1035 | 20 | 188 | 0 | 0 |
| [parcel2.ncz](https://github.com/tanersb/netcadScripts/blob/4fae8dd9e493ca4066e1745767e66c4981c43209/netcad_nokta_to_txt_in_app/106-20%20%C4%B0FRAZ%20ED%C4%B0T.NCZ) | 5.2.0.1035 | 37 | 502 | 0 | 226 |
| [plan1.ncz](https://www.demirozu.bel.tr/duyurular/bayburt-ili-demirozu-ilcesi-sirin-plan-tadilati-duyurusu) | 8.5.3.1063 | 110 | 5,522 | 0 | 393 |
| [plan2.ncz](https://demirozu.bel.tr/duyurular/bayburt-ili-demirozu-ilcesi-gunesli-mahallesi-plan-tadilati-duyurusu) | 8.5.3.1063 | 50 | 2,410 | 0 | 195 |
| [transform1.ncz](https://github.com/ezgiyamann/Geospatial-Data-Transformation-Netcad/blob/b4e1c478e7feb99561a7aa02a6405a0a7c1a6b43/PROJE2.NCZ) | 8.5.2.1027 | 4 | 96 | 0 | 0 |
| [village1.ncz](https://github.com/figennnnnnn/Netcad/blob/46e37b68d6fb25222b14ef61a4ace5c98deea927/GONU%20KOYU/GONE_KOYU_PROJESI.NCZ) | 8.0.1.1687 | 4 | 134 | 0 | 0 |
| [village2.ncz](https://github.com/figennnnnnn/Netcad/blob/46e37b68d6fb25222b14ef61a4ace5c98deea927/GONU%20KOYU/GONU%20%28Katman%20Kaydet%29.NCZ) | 8.5.1.1828 | 1 | 126 | 11 | 0 |
| [village3.ncz](https://github.com/figennnnnnn/Netcad/blob/46e37b68d6fb25222b14ef61a4ace5c98deea927/GONU%20KOYU/GONU.NCZ) | 8.5.1.1828 | 53 | 762 | 11 | 440 |
| **Total** | | | **220,804** | **320,927** | **30,451** |

All 547,624 blocks across 75,931,058 bytes were accounted for. The 541,739 geometry blocks include eight empty markers. Strict decoding completed in model space and across 2,247 definitions. Counts are regression baselines. The following checks also use information independent of the decoded object count.

- All 582 line extents in `turkiye.NCZ` match the bounds computed from their endpoints exactly. The first CAD XY is (493782.926, 4383073.775). The file contains eight CONMAN schemas with 101 columns, seven NCDD schemas with 53 fields and seven references.
- Across model space and definitions, 324,365 of 325,467 lines have exact XY extents. The rest differ by less than 0.000001 drawing units. All 3,257 circle extents match center ± radius exactly.
- The vertices of 17,932 paths and the endpoints of 7,520 arcs fit their stored extents to within 0.000101 drawing units. For this comparison only, the two Çaykara drawings use single-precision rounding. Some boxes include extra padding. For all 316 arcs in `highway`, `plan1` and `plan2`, at least one equal-angle division into 1–64 segments reproduces the stored box to within 0.0000001 drawing units. This check does not establish which algorithm generated the box.
- An independent trapezoidal sum checks polygon areas. The field at P+19 is nonzero for 437 polygons and 100 open paths. Of those polygons, 412 have computed areas within 0.01 of the stored field. For example, parcel 103/1 in `caykara2` has 8455.78 stored and an XY area of approximately 8455.77550. This is evidence for keeping the quantities separate.
- The synthetic `ornek_100` contains labels 100/1, 100/2 and 100/3. It has eight points and three rings with repeated endpoints. `ornek_imar_projesi` has 19 flagged polygons without a repeated endpoint, seven open paths and two compact arcs of radius five.
- In `parcel2`, all 38 named point coordinates match printed Y and X cells in `@TAB282567` to within 0.005 source units on each axis. `paired1` contains 34 graphical tables with 147 members, including 61 cells and seven lines without usable coordinates.
- Recomputed extents match all 1,350 sampled curves (925,960 vertices). All 60,135 triangles, including four in definitions, match their XY and Z ranges. Both highway clothoids meet the adjacent arc within 0.0000001 drawing units. All measured rectangles had zero rotation.
- The 86 inserts are in definitions, including four mirrors. Their referenced member counts match their targets. Six zero-radius circles in definitions have matching point extents.
- All 230 smart objects match the nested length and repeated identifier. 226 use 2,070 typed fields in aggregate. Four use XML property bags. Original XML and RTF content is excluded from GIS feature properties.
- Layer display state. Each preview was compared with the decoded geometry after fitting the stored viewing rectangle onto the picture, with separate horizontal and vertical scales and the top-left corners together. In `village3`, 5 of 53 layers have bit 0 of the flags set. The preview shows those layers. It has no pixel in the colors of three layers with the bit clear that cover the same area with 131 polygons, 175 lines, circles and polygons, and 309 points. In `village1`, the outline of the one layer with the bit clear is missing. Of its 144 preview pixels away from other layers, 23 are inked, against 98% and 92% for the two layers with the bit set. `village2`, a one-layer export, has the bit clear, and its preview shows more than the file contains. Every layer of the 5.2 and 7.6 files has the bit set. `turkiye` has it clear in all 43 layers that carry geometry, and its nearly blank preview does not match the geometry. The pictures are 120×85 and 125×90 pixels, so this comparison cannot replace a native check.
- Of 2,977 model records with a color index of their own, 733 in four files have no color after the fallback palette and the drawing's own layer colors (indices 22, 23, 108, 152, 153, 154 and 223). The first release left 1,960 without one.
- Bit 1 of the path flags is set in 1,735 of 2,511 closed paths and in four open ones. In `caykara1` all 349 closed paths carry it and at most 2% of their interior preview pixels are opaque. In `plan1` and `plan2` the share is about 40% for marked paths on some layers and 3% to 19% on others.
- For the model-space DXF pass, **220,719** objects were written, re-read and audited with ezdxf. The 18 audits reported no errors or fixes. There were 17 zero-size symbols and 68 unplaced table members omitted. Ordinary symbols use generic blocks and smart objects use points. Large finite Z values in 727 model records across three files were retained. Use `--flat` only if planar output is appropriate.
- The separate [paired DXF](https://github.com/evrek4/ncz-forge/blob/49a3bf7fc36bfb53ee901b7ecd8ad94a88e86daa/examples/103_11.dxf) identifies ezdxf as its producer. Layer names and XY rounded to six decimals match for 501 lines, 86 paths including closure, 19 points, one circle and 240 text anchors. Text strings match for 232 of 240 records. Seven differences are trailing spaces. One NCZ string includes eight additional characters from a preceding kind-33 block. Three symbols and 68 table entries had no comparable DXF object.
- For the synthetic project with explicit EPSG:5254, the first XY (485197, 4418500) projects to approximately (29.82690122, 39.90054032). The GeoPackage retains source XY, with 55 points, 49 lines and 24 polygons. See [RFC 7946](https://datatracker.ietf.org/doc/html/rfc7946) for GeoJSON coordinates and the [GDAL GeoPackage driver](https://gdal.org/en/stable/drivers/vector/gpkg.html) for the container.

### Browser and package checks

```sh
rustup target add wasm32-unknown-unknown
wasm-pack build crates/ezncz-wasm --target nodejs --release --no-opt --out-dir ../../dist/wasm-node --locked
node tests/wasm.cjs dist/wasm-node
# With the external corpus present
node tests/wasm.cjs dist/wasm-node --corpus
wasm-pack build crates/ezncz-wasm --target no-modules --release --no-opt --out-dir ../../dist/wasm-inline --locked
python scripts/build_viewer.py
uv run --with playwright python -m playwright install chromium
uv run --with playwright python tests/browser.py --corpus
uv run --all-extras maturin build --release --locked --out dist
uv run --all-extras maturin sdist --out dist
```

Node checks all model type counts against the same manifest. The ES module was exercised in Chrome with the 5.1 drawing. The single-file inspector opens via `file:` and reads a user-selected file in a worker. The browser test checks file recovery, layer filtering, selection, Turkish search, high-DPI rendering and narrow screens. Its optional corpus pass checks all 18 files and rejects external network requests. Use `--channel chrome` to run with an installed Chrome instead of downloading Chromium. The separate Python-generated HTML preview was also checked for visibility, zoom, pan and inspection. Local Linux x86-64 checks do not establish the result of builds on other platforms.

## Native comparison still needed

For a native cross-check, keep the original NCZ, an unmodified DXF and PDF exported by the same Netcad build, and an object listing with type, layer, coordinates, units and CRS. Record which external fonts, symbols and database resources were present. Run `scripts/compare_dxf.py` on the NCZ/DXF pair, and review text, symbols, draw order, line patterns and smart-object rendering against the PDF. An export made by another parser is useful independent evidence but cannot replace this comparison. No such licensed Netcad session was used for the results above.
