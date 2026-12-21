// node tests/wasm.cjs dist/wasm-node [--corpus]
// Invoke with the generated Node package and a fixture built by tests/python/samples.py.
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { resolve } = require("node:path");
const { execFileSync } = require("node:child_process");
const { NczCatalog } = require(resolve(process.argv[2] || "dist/wasm-node"));
const sample = execFileSync(process.env.PYTHON || "python3", [
  resolve(__dirname, "python/samples.py"),
]);

assert.throws(() => new NczCatalog(new Uint8Array()), /header/);
assert.throws(() => new NczCatalog(sample.subarray(0, 124)), /end of input/);
const c = new NczCatalog(sample);
try {
  const info = JSON.parse(c.infoJson());
  assert.equal(info.file_size, sample.length);
  assert.equal(info.preview_index, null);
  assert.equal(info.record_count, 7);
  const entry = JSON.parse(c.recordInfoJson(1));
  const block = JSON.parse(c.blockInfoJson(entry.block_index));
  assert.equal(entry.type_code, 2);
  assert.equal(block.kind, 22);
  assert.equal(block.size, 134);
  assert.equal(entry.definition, null);
  assert.deepEqual(
    Buffer.from(c.blockBytes(entry.block_index)),
    sample.subarray(block.offset, block.offset + block.size),
  );
  assert.equal(info.block_count, 11);
  assert.equal(info.layers[1].name, "PARSEL");
  assert.deepEqual(
    info.layers.map((l) => l.visible),
    [false, true, false],
  );
  assert.deepEqual(JSON.parse(c.recordJson(1)).geometry.points, [
    [10, 30, 1],
    [60, 50, 2],
  ]);
  assert.equal(JSON.parse(c.recordJson(3)).geometry.text, "İğde Sokak");
  const layer = JSON.parse(c.entitiesJson(0, 100, 1));
  assert.deepEqual(
    layer.map((e) => e.geometry.type),
    ["LINE", "POLYGON", "CIRCLE", "ARC"],
  );
  assert.equal(layer[1].attributes.key, "0001");
  assert.equal(layer[1].geometry.path_value, 0);
  assert.equal(layer[1].geometry.area_xy, 1000);
  assert.equal(layer[1].geometry.length_xy, 140);
  assert.deepEqual(JSON.parse(c.entitiesJson(7, 100)), []);
  assert.deepEqual(Buffer.from(c.blockBytes(0)), sample.subarray(0, 125));
  assert.throws(() => c.recordJson(7), /out of range/);
  assert.throws(() => c.blockBytes(11), /out of range/);
  assert.throws(() => c.entitiesJson(1, 4097), /4096/);
} finally {
  c.free();
}
console.log("WASM synthetic checks passed");

if (process.argv.includes("--corpus")) {
  for (const row of require("./corpus.json")) {
    const input = readFileSync(resolve(__dirname, "../.internal/corpus", row.name));
    const drawing = new NczCatalog(input);
    try {
      const info = JSON.parse(drawing.infoJson());
      assert.equal(info.header.version, row.version);
      assert.equal(info.layers.length, row.layers);
      assert.equal(info.counts.gis, row.gis);
      assert.equal(info.counts.definitions, row.members);
      const counts = {};
      for (let i = 0; i < info.record_count; i += 1024) {
        for (const { geometry } of JSON.parse(drawing.entitiesJson(i, 1024))) {
          counts[geometry.type] = (counts[geometry.type] || 0) + 1;
        }
      }
      assert.deepEqual(counts, row.model);
      console.log(row.name, info.counts.model_space);
    } finally {
      drawing.free();
    }
  }
}
