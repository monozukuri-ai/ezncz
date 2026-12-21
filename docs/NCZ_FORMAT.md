# NCZ reader notes

These notes describe the byte layouts accepted by ezncz. They are based on [public samples](../tests/corpus.json), independent byte measurements and comparisons of stored and computed geometry. They do not define a complete Netcad specification. Read [validation](VALIDATION.md) for the scope of the evidence.

Starting points were the [Netcad Araçları format notes](https://samethcan.github.io/netcad-araclari/ncz-bicimi/) and [02CadGis NCZ format notes](https://github.com/YusufEminoglu/zero2cadgis/blob/main/docs/NCZ_FORMAT.md). The implementations here use a checked sequential scan, indexed selections and measurements on the listed files. Numeric offsets below are decimal, relative to the beginning of the **entire block**, including its five-byte prefix. Multi-byte values are little-endian.

## Framing

The prefix is a one-byte kind followed by a four-byte unsigned payload length. A normal block occupies `5 + length` bytes. Each block must fit entirely in the input. A new block begins at the exact end of the last. Unknown kinds retain their original bytes. The reader never searches arbitrary payloads for embedded object signatures.

One measured exception occurs in 8.5 smart objects. For repeated type bytes 15 at +5 and +6, test for a nested signed tag −2 at `P + 24` and an unsigned size immediately after it. When the nested size equals `5 + length + 81 − (P + 24)`, the total is `5 + length + 81`. The corrected length must fit in the input. This check is independent of any apparent next block header. All 230 observations were kind 21.

Strings generally start with an unsigned byte length, followed by that many Windows-1254 bytes. Fixed slots may have trailing padding. The decoder stops at a NUL inside a string and preserves all bytes through the catalog.

| Outer kind | Use in the reader |
| --- | --- |
| 1 | Initial header. A second file header is an error. |
| 4 | Stored viewing rectangle at +5. |
| 6 | Layer table. |
| 8 | Line pattern descriptions. |
| 11, 12 | Font and symbol library names. |
| 14 | Preview payload: a 24-bit BMP, a 32-bit BMP with premultiplied alpha or a PNG. Distinct from geometry type 14. |
| 15, 16 | Start/end of a named definition. The name starts at +5. |
| 21, 22 | Geometry. Kind 22 adds a 28-byte attribute reference. |
| 23 | Model space boundary. |
| 25 | Producer version string at +5. Its position varies. |
| 28 | Named metadata. The name starts at +5, its body usually at +16. |
| 33 | Extension immediately before a geometry record. Some forms carry text. |

A definition can contain an insert of another definition. The blocks themselves are not nested. Indexed definition members remain separate from model space. Preserve the exact case of names. Repeated names can be selected by numeric definition ID.

## Header and layers

The observed headers are 125 bytes. The reader needs the initial fields through +84.

| Offset | Type | Interpretation |
| ---: | --- | --- |
| 5 | u32 | Declared file size. |
| 9 | 10 × u32 | Section offsets. Populated slots in the corpus point to kinds 2, 6, 8, unknown, unknown, 11, 12, 14, 13, 23 in order. Absent offsets can be 0 or 0xffffffff. |
| 49 | 4 × f64 | min north, min east, max north, max east. Sentinels can make this unusable. |
| 81 | u32 | Declared count. Three 5.x samples report two more than the observed model count. |
| 85 | 40 bytes | Retain verbatim. In three 5.x samples the first u32 points to kind 26. |

Counts and section pointers are advisory. The reader derives the record list from the block chain and reports disagreements. A selection's bounds are computed from decoded geometry. Text and symbol extents can include stored boxes.

Stored XY boxes can include padding, match single-precision rounded coordinates or omit an arc's analytic extrema. Keep the decoded vertex precision and use the geometry for exact spatial tests. See the [extent checks](VALIDATION.md#corpus-observations).

Kind 6 has a u16 count at +16. From +18, entries are 29 bytes each. Relative to the entry, +0 is a u32 flags field, +4 starts the 21-byte name slot, +25 is a u16 color index and +27 is an additional u16 exposed as `line_style`. Its style semantics remain provisional. Layer IDs are zero-based indices. The artificial `5.2.0.1000-SAMPLE` uses a count at +5 with an exact total of `14 + 29 × count` bytes. Its final entry lacks both style words. This exception does not apply to ordinary 5.2 files.

For producers 8.0 and later, bit 0 of the layer flags is read as the display state at the time of saving and exposed as `visible`. It is provisional and rests on the embedded previews of two drawings, which leave out the layers that have the bit clear. A one-layer export has the bit clear in its only layer, and its preview shows more than the file contains, so that file does not settle anything. For older and unnamed producers `visible` is null. Every layer of the 5.2 and 7.6 samples has the bit set. The 5.1 sample has it clear in every layer that carries geometry, and its preview does not match its geometry. Bit 1 is clear in all layers of the corpus. The other bits differ between layers and are not interpreted. See the [layer checks](VALIDATION.md#corpus-observations).

Named block `LEX.ST2` contains a count at +20 and 256-byte entries. RGB triples start at +79 with stride 256. Explicit layer RGB has priority. Entity palette lookup uses consistent color index/RGB pairs and a fallback palette. It is an approximation.

The fallback palette holds only entries with evidence in layer tables, where a layer pairs a color index with an RGB. Indices 1 to 16 are the first row. For rows 1 to 5 and columns 1 to 5, 9 and 10, index `16 × row + column` is the first-row color of the column multiplied by `(255 − 36 × row) / 255`. Thirteen of these 35 entries occur exactly in layer tables, at least one in each of those rows and columns. The others follow the same rule. Indices 32, 48, 64 and 80 are the grays 102, 153, 204 and 255. Indices 24, 102, 110, 121, 122, 164, 250 and 251 carry a color that layers of two or more publishers share. Such a color can also be a common layer color near the entry, because a layer with a color of its own carries the index of a nearby entry, for example index 4 with (255, 4, 0). A pair seen with only one publisher is not taken as an entry. Every other index has no entry. An entity with such an index keeps the color of its layer and exporters count it as `unmapped_color`.

Kind 8 uses 219-byte records starting at +5 with description at entry +0, name at +82, signed pattern count at +93 and f32s at +104. Renderers can draw simple alternating dash/gap patterns. Complex patterns, external fonts and symbol shapes need more evidence. Kinds 11 and 12 store a u32 count at +5 and 80-byte name slots at +9.

## Geometry

The object-specific payload starts at **P = 86 for kind 21, 114 for kind 22**. Do not shift the common coordinate pair. A stored pair always appears in north, east order. Public coordinates reverse those two fields to give CAD X = east and Y = north. XY outside ±1,000,000,000 and non-finite values are invalid. Very large finite elevations are retained with an `extreme_z` diagnostic. No unit conversions occur during reading.

| Offset | Type | Meaning |
| ---: | --- | --- |
| 6 | u8 | Geometry type. +5 commonly repeats the code. |
| 7 | u8 | Layer ID. A copy at +35 is inconsistent in some versions and is not used. |
| 8, 16 | f64, f64 | Northing and easting of the first point, center or insertion. May be unused for paths and map sheets. |
| 24 | f32 | Elevation in the layouts below. |
| 33 | u16 | Line style index. |
| 37 | u8 | Color index, usually zero for by-layer. |
| 46 | f32 | Width factor candidate for text. Only plausible positive values are used. |
| 50 | 4 × f64 | Stored XY extent in header order. |
| 86, 97 | Pascal strings | Kind 22 only. Class in an 11-byte slot and key in a 17-byte slot. The synthetic -SAMPLE key starts at +98. |

The class and key can be empty or repeated. `@TAB` followed by decimal digits groups graphical tables. When a class/key record for such a table uses stored north/east `(1e30, -1e30)` and, for a line, repeats it at P, the reader returns a nonspatial table entry. This keeps the cell text or separator without introducing remote coordinates.

| Type | Object | Payload and behavior |
| ---: | --- | --- |
| 1 | Point | First position and a label at P. |
| 2 | Line | First position and a second (f64 north, f64 east, f32 Z) at P. |
| 3 | Circle | Center and f64 radius at P. A literal zero is retained only when the stored extent collapses to the center. |
| 4 | Arc | Center, f64 radius at P, start and end radians at P+18 and P+26. Exactly 12 payload bytes denote three f32 values in the compact sample. Sweep is counterclockwise in CAD XY. |
| 5 | Text | f32 height, f32 rotation, alignment byte, flags byte and font ID. A string begins at P+11. |
| 6 | Symbol | f32 size, f32 rotation, u16 code and library byte. A nine-byte variant carries a one-byte code. Sizes and rotations refer to placement. |
| 7 | Polyline or polygon | Label at P, flags u32 at P+15, optional numeric value f64 at P+19, vertices at P+27 through the end. Each is three f64 values in north, east, Z order. Preserve repeated endpoints and all elevations. |
| 8 | Clothoid | Tangent reference pair at P, i16 sign at P+16, f64 length L and radius R at P+18 and P+26, repeated sign at P+34. |
| 9 | Compressed curve | Samples from P+36 to the end. Every **9 bytes** contain f32 north delta, f32 east delta and a flag byte. Both deltas are relative to the same first position. |
| 10 | Rectangle | Label at P, unrotated opposite corner pair at P+18 and f32 angle at P+34. Nonzero rotation about the first corner is tested synthetically. |
| 11 | Map sheet | Name at P and corners derived from the stored extent. Axis-aligned in the two observed sheets. |
| 12 | Triangle | First position followed by two 20-byte positions at P and P+20. In measured cases the final two f32s at P+40 equal min and max Z. |
| 13 | Insert | Pascal name at P. Measured 67-byte payloads have f64 radians, X scale and Y scale at P+43, P+51, P+59. A shorter angle-only variant is provisional. |
| 14 | Empty marker | Only the 86-byte kind-21 form with +5 and +6 both 14 and +7 through the end all zero is skipped. Other forms are unknown. |
| 15 | Smart object | Scale and rotation as f32 values at P and P+4. The supported attribute families are described below. |

For type 7, bit 0 closes a ring. Equal first and last XY also close a path of at least three vertices. The reader does not prepend the common position or add an endpoint. Bit 1 is a fill hint. It does not decide alone whether the area is painted. In one drawing every closed path carries it and the preview has almost no opaque pixel inside them, while two other previews have opaque interiors for part of the marked paths. No layer or record field was found that separates the two. For the synthetic GIS variant the label starts one byte later. Kind 33 extensions with a matching nested length, matching type at +9 and zero at +10 can carry a Pascal string at +11. It replaces a short point/path label or appends to text. Binary extensions remain accessible separately.

`path_value` preserves the finite value at P+19, including zero. Non-finite values are exposed as null and remain in the raw record. The [Netcad object property guide](https://wiki.netcad.com.tr/spaces/flyingpdf/pdfpageexport.action?pageId=218041782#page=4) describes a separate *Tapu Alanı* field. A relationship with P+19 is plausible for parcels but remains unconfirmed. The same slot carries nonzero values on some open lines. The reader calculates `length_xy` from successive vertices, including the closing edge of polygons, and `area_xy` from the absolute signed area of the polygon ring. These quantities refer to the source plane and ignore Z. Self-intersections can cancel. No topology repair or registry lookup is performed.

The measured type 8 heading at arclength s is the initial CAD tangent angle minus `sign × s² / (2 L R)`. The reader samples the integral of the unit tangent using Simpson's rule. Only two measured transitions are known. Type 9 flags are preserved. Consecutive ones appear to mark elevation-label gaps. SVG uses that convention, while the DXF polyline keeps all sample coordinates. For inserts, the working transform scales local XY, rotates around the local origin, then translates. Some scales are negative. The observed inserts were inside definitions. No native rendering comparison has validated this transform.

## Smart object attributes

After the common header, 16 bytes at P+8 repeat at P+33 in the measured files. At P+49, two layouts have been observed.

- `ff ff 0f 10` followed by a u32 count. Each entry stores a UTF-8 name, type byte, UTF-8 lexical value, UTF-8 caption and seven opaque bytes. Lengths are 7-bit continuation byte counts. The possible final four bytes are left opaque. Preserve order and type codes. Different entries may have the same caption.
- A Pascal `~~P~~` marker in an 11-byte slot followed by a u32 count. Each entry has an 11-byte name slot, u32 size and that number of bytes. XML owners include `Lejant` and `CO_ScaleBar`. Non-text data remains available in the original record.

The reader never executes macros, renders embedded RTF, resolves references or fetches resources. A smart object's box or placement is a preview aid. It is not evidence of a parcel boundary.

## Coordinates and GIS metadata

- `MPROJ` starts with a projection byte at +16, signed datum code at +17 and signed zone at +21. In populated records, f64 values at +25, +33, +41, +57, +73 and +81 appear to be semi-major axis, semi-minor axis, scale, central meridian in millionths of a degree, false easting and false northing. The identifiers at +145 and +149 can be absent. Code-based datum and projection names are hints.
- `REF` and `TILED_XML` can supply names, EPSG fields, SRS strings or WKT. Preserve each source separately. For example, a tiled value of [7932](https://epsg.io/7932) does not identify the projected CRS [TUREF / TM30](https://epsg.io/5254). Never infer the source CRS solely from the coordinates or a numeric match.
- `CONMAN` contains table and column definitions with feature-class metadata. `NCDD` contains table and field definitions. `REF` can identify referenced tables and aliases. These structures describe schemas and references. External row values are outside the file reader.
- `VARIABLES` can be UTF-16LE and have an additional XML root before NCXML. Parse only the project variables. XML nodes and input sizes are bounded and DTD processing is disabled.
- Other named blocks remain indexed by name. The catalog retains original bytes for later analysis.

The decoder fails on a broken outer chain. For a malformed object with an intact boundary, bulk selection can preserve it as `UNKNOWN` and continue. A direct record decode or strict selection fails for malformed known geometry. An unrecognized type can be inspected as `UNKNOWN` by direct record index.
