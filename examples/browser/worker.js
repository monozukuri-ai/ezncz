// The builder prepends wasm-bindgen's classic worker bindings.
const { initSync, NczCatalog } = wasm_bindgen;

const tau = Math.PI * 2;
const surface = new OffscreenCanvas(1, 1);
const ctx = surface.getContext("2d");
const rows = [];
const groups = new Map();
const colors = new Map();
const patterns = new Map();
let catalog, info, selected, visible, camera, hits, lastQuery;
let extent = null;
let nextHit = 0;

const send = (action, data = {}) => postMessage({ action, ...data });
const fold = (s) =>
  s
    .normalize("NFKD")
    .toLowerCase()
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/ı/g, "i");

function color(rgb) {
  if (!rgb || Math.min(...rgb) > 225) return "#213d49";
  const [r, g, b] = rgb;
  const k = Math.min(1, 135 / Math.max(1, 0.213 * r + 0.715 * g + 0.072 * b));
  return "rgb(" + rgb.map((n) => Math.round(n * k)).join(",") + ")";
}

function group(id) {
  if (!groups.has(id)) {
    const l = info.layers[id];
    groups.set(id, {
      id,
      name: l?.name || "Layer " + id,
      color: color(l?.rgb || palette[l?.color_index]),
      count: 0,
    });
  }
  return groups.get(id);
}

function include(b, x, y) {
  if (!b) return [x, y, x, y];
  b[0] = Math.min(x, b[0]);
  b[1] = Math.min(y, b[1]);
  b[2] = Math.max(x, b[2]);
  b[3] = Math.max(y, b[3]);
  return b;
}

// Compact XY for drawing. Detailed inspection always re-reads the original record.
function indexEntity(entity) {
  const g = entity.geometry,
    t = g.type,
    layer = group(entity.layer_id);
  const p = g.position || g.center;
  let box = null,
    coords = null;
  if (g.points) {
    coords = new Float64Array(g.points.length * 2);
    for (let i = 0; i < g.points.length; i++) {
      const [x, y] = g.points[i];
      coords[2 * i] = x;
      coords[2 * i + 1] = y;
      box = include(box, x, y);
    }
  } else if (g.center && g.radius > 0) {
    const [x, y] = g.center,
      r = g.radius;
    if (t === "ARC") {
      const a = g.start_angle,
        z = g.end_angle,
        d = z - a;
      const sweep = Math.abs(d) >= tau && Math.abs(d % tau) < 1e-12 ? tau : ((d % tau) + tau) % tau;
      for (const q of [a, z, 0, Math.PI / 2, Math.PI, (3 * Math.PI) / 2]) {
        if (q === a || q === z || (((q - a) % tau) + tau) % tau <= sweep)
          box = include(box, x + r * Math.cos(q), y + r * Math.sin(q));
      }
    } else box = [x - r, y - r, x + r, y + r];
  } else if (p && !g.center && !(t === "SYMBOL" && !g.size)) {
    const b = entity.bounds;
    if (b && t !== "POINT") box = [b.min_x, b.min_y, b.max_x, b.max_y];
    box = include(box, p[0], p[1]);
  }
  if (box) {
    extent = include(extent, box[0], box[1]);
    extent = include(extent, box[2], box[3]);
  }
  const tag =
    g.label || g.text || g.name || g.owner || g.fields?.find((f) => f.name === "adi")?.value || "";
  const attr = entity.attributes;
  const search = fold([t, tag, attr?.class_name, attr?.key].join(" "));
  const row = {
    index: entity.record_index,
    layer: layer.id,
    t,
    tag,
    search,
    p,
    box,
    coords,
    angle: g.rotation || 0,
    height: g.height,
    size: g.size,
    radius: g.radius,
    start: g.start_angle,
    end: g.end_angle,
    flags: g.flags,
    gaps: g.vertex_flags,
    width: entity.style.width_factor || 1,
    color: colors.get(entity.style.color_index),
    pattern: patterns.get(entity.style.line_style),
    closed: ["POLYGON", "TRIANGLE", "RECTANGLE", "MAP_SHEET"].includes(t),
  };
  layer.count++;
  rows.push(row);
}

function load(bytes) {
  const binary = Uint8Array.from(atob("@@WASM@@"), (c) => c.charCodeAt(0));
  initSync({ module: binary });
  catalog = new NczCatalog(bytes);
  info = JSON.parse(catalog.infoJson());
  const overrides = new Map();
  for (const layer of info.layers) {
    group(layer.id);
    if (!layer.rgb || !layer.color_index) continue;
    const key = layer.color_index;
    if (!overrides.has(key)) overrides.set(key, layer.rgb);
    else if (String(overrides.get(key)) !== String(layer.rgb)) overrides.set(key, null);
  }
  for (const [key, rgb] of Object.entries(palette)) colors.set(+key, color(rgb));
  for (const [key, rgb] of overrides) if (rgb) colors.set(key, color(rgb));
  info.metadata.line_styles.forEach(({ pattern: p, count }, i) => {
    if (
      i &&
      count >= 0 &&
      p.length >= 2 &&
      p.length % 2 === 0 &&
      p.every((v, k) => v * (-1) ** k > 0 && Math.abs(v) < 1000)
    )
      patterns.set(i, p.map(Math.abs));
  });
  const n = info.record_count;
  let last = -1;
  for (let i = 0; i < n; i += 512) {
    const progress = Math.floor((100 * i) / n);
    if (progress !== last) send("progress", { progress });
    last = progress;
    for (const entity of JSON.parse(catalog.entitiesJson(i, 512))) indexEntity(entity);
  }
  const { header, counts, block_count, metadata, definitions, diagnostics } = info;
  const details = {
    header,
    counts,
    block_count,
    definitions: definitions.length,
    projection: metadata.projection,
    references: metadata.references.length,
    schemas: metadata.schemas.map((s) => ({
      name: s.name,
      source: s.source,
      fields: s.columns.length,
    })),
    named_blocks: Object.keys(metadata.named_blocks),
  };
  visible = new Set(groups.keys());
  const unplaced = rows.filter((r) => !r.box).length;
  send("ready", { details, diagnostics, extent, unplaced, layers: [...groups.values()] });
}

function projection({ w, h, x, y, s }) {
  return { X: (v) => (v - x) * s + w / 2, Y: (v) => (y - v) * s + h / 2, s };
}

function within(b, x, y, dx, dy) {
  return b && b[0] <= x + dx && b[2] >= x - dx && b[1] <= y + dy && b[3] >= y - dy;
}

// Build the same path for painting and picking. Project in double precision
// before giving coordinates to Canvas, which can quantize large world values.
function trace(row, view) {
  const { X, Y, s } = view,
    { t, coords, p, box: b } = row;
  ctx.beginPath();
  if (coords) {
    ctx.moveTo(X(coords[0]), Y(coords[1]));
    for (let i = 2; i < coords.length; i += 2) {
      const x = X(coords[i]),
        y = Y(coords[i + 1]);
      if (row.gaps && row.gaps[i / 2 - 1] === 1 && row.gaps[i / 2] === 1) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }
    if (row.closed) ctx.closePath();
  } else if (t === "CIRCLE" || t === "ARC") {
    ctx.arc(
      X(p[0]),
      Y(p[1]),
      s * row.radius,
      -(row.start || 0),
      t === "ARC" ? -row.end : -tau,
      true,
    );
  } else if (t === "TEXT" || t === "SMART_OBJECT" || t === "INSERT") {
    ctx.rect(X(b[0]), Y(b[3]), s * (b[2] - b[0]), s * (b[3] - b[1]));
  } else {
    const x = X(p[0]),
      y = Y(p[1]);
    const r = t === "SYMBOL" ? Math.max(2, (row.size * s) / 2) : 1.6;
    ctx.arc(x, y, r, 0, tau);
    if (t === "SYMBOL") {
      ctx.moveTo(x - r, y);
      ctx.lineTo(x + r, y);
      ctx.moveTo(x, y - r);
      ctx.lineTo(x, y + r);
    }
  }
}

function paint(row, view, highlight) {
  const { X, Y, s } = view;
  const ink = highlight ? "#d90061" : row.color || groups.get(row.layer).color;
  ctx.lineWidth = highlight ? 2.6 : row.t === "TRIANGLE" ? 0.45 : 1.15;
  ctx.strokeStyle = ctx.fillStyle = ink;
  if (row.t === "TEXT") {
    const size = row.height * s * 1.26;
    if (size < 1 && !highlight) return;
    ctx.save();
    ctx.translate(X(row.p[0]), Y(row.p[1]));
    ctx.rotate(-row.angle);
    ctx.scale(row.width, 1);
    ctx.font = Math.min(4096, Math.max(1, size)) + "px sans-serif";
    ctx.fillText(row.tag, 0, 0);
    ctx.restore();
    if (!highlight) return;
  }
  trace(row, view);
  if (row.t === "POINT") ctx.fill();
  if (row.closed && (highlight || row.flags & 2)) {
    ctx.globalAlpha = highlight ? 0.18 : 0.07;
    ctx.fill();
    ctx.globalAlpha = 1;
  }
  const proxy = row.t === "SMART_OBJECT" || row.t === "INSERT";
  const dash = !highlight && row.pattern && row.pattern[0] * s > 0.3;
  if (proxy) ctx.setLineDash([4, 3]);
  else if (dash) ctx.setLineDash(row.pattern.map((n) => n * s));
  ctx.stroke();
  if (proxy || dash) ctx.setLineDash([]);
}

function draw(c) {
  camera = c;
  const { w, h, x, y, s, dpr } = c;
  const pw = Math.round(w * dpr),
    ph = Math.round(h * dpr);
  if (surface.width !== pw || surface.height !== ph) {
    surface.width = pw;
    surface.height = ph;
  }
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.lineJoin = ctx.lineCap = "round";
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, w, h);
  const view = projection(c);
  for (const r of rows) {
    if (visible.has(r.layer) && within(r.box, x, y, (w / 2 + 4) / s, (h / 2 + 4) / s))
      paint(r, view, false);
  }
  if (selected?.box && visible.has(selected.layer)) paint(selected, view, true);
  const bitmap = surface.transferToImageBitmap();
  postMessage({ action: "frame", bitmap }, [bitmap]);
}

function select(row, note = "", focus = false) {
  selected = row;
  if (!row) {
    send("selection", { note });
    return;
  }
  const raw = catalog.recordJson(row.index);
  const entity = JSON.parse(raw),
    g = entity.geometry;
  const a = entity.attributes;
  const fields = {
    Layer: groups.get(row.layer).name,
    "GIS class": a?.class_name,
    Key: a?.key,
    "First E / N": (row.p || g.points?.[0])?.slice(0, 2).join("  "),
    Vertices: g.points?.length,
    "Length (XY)": g.length_xy,
    "Area (XY)": g.area_xy,
    "Path value": g.path_value || null,
    Radius: g.radius,
    Record: "#" + row.index + " · byte " + entity.offset,
  };
  // Only inert text reaches the UI. Limit large arrays in the inspector pane.
  const json =
    raw.length > 32000 ? raw.slice(0, 32000) + "\n… (truncated)" : JSON.stringify(entity, null, 2);
  send("selection", {
    name: [row.t, row.tag].join(" ").trim(),
    fields,
    json,
    note,
    focus: focus && row.box,
  });
}

function pick(px, py) {
  const { x, y, w, h, s, dpr } = camera;
  const east = x + (px - w / 2) / s,
    north = y - (py - h / 2) / s;
  const view = projection(camera);
  let interior = null;
  ctx.lineWidth = 9;
  for (let i = rows.length - 1; i >= 0; i--) {
    const row = rows[i];
    if (!visible.has(row.layer) || !within(row.box, east, north, 5 / s, 5 / s)) continue;
    trace(row, view);
    if (ctx.isPointInStroke(px * dpr, py * dpr)) return select(row);
    if (ctx.isPointInPath(px * dpr, py * dpr)) {
      if (row.t === "TEXT" || row.t === "SYMBOL") return select(row);
      if (!interior && (row.closed || row.t === "CIRCLE")) interior = row;
    }
  }
  select(interior);
}

function find(term) {
  const q = fold(term.trim());
  if (!q) return;
  if (lastQuery !== q) {
    lastQuery = q;
    nextHit = 0;
    const numbered = /^#\d+$/.test(q);
    hits = rows.filter(
      (r) =>
        visible.has(r.layer) && (numbered ? r.index === Number(q.slice(1)) : r.search.includes(q)),
    );
  }
  if (!hits.length) return select(null, "No matches on visible layers");
  const row = hits[nextHit];
  select(row, nextHit + 1 + " of " + hits.length + " · Find again for next", true);
  nextHit = (nextHit + 1) % hits.length;
}

self.onmessage = ({ data: m }) => {
  try {
    switch (m.action) {
      case "load":
        load(m.bytes);
        break;
      case "view":
        draw(m.camera);
        break;
      case "pick":
        pick(m.x, m.y);
        break;
      case "find":
        find(m.query);
        break;
      case "clear":
        lastQuery = null;
        select(null);
        break;
      case "layers":
        visible = new Set(m.ids);
        lastQuery = null;
        if (selected && !visible.has(selected.layer)) select(null);
        break;
    }
  } catch (e) {
    send("error", { message: e.message || String(e) });
  }
};
