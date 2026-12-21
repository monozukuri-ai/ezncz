"use strict";
const $ = (id) => document.getElementById(id);
const canvas = $("canvas");
const ctx = canvas.getContext("2d");
const narrow = matchMedia("(max-width:740px)");
const workerURL = URL.createObjectURL(
  new Blob([$("parser").textContent], { type: "text/javascript" }),
);
const number = (n) => n.toLocaleString("en-US");
const fold = (s) =>
  s
    .normalize("NFKD")
    .toLowerCase()
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/ı/g, "i");
let worker, extent, homeScale, zoom, drag, ready, inFlight, pending;
const camera = { w: 0, h: 0, x: 0, y: 0, s: 1, dpr: 1 };

function dimensions() {
  camera.w = Math.max(1, canvas.clientWidth);
  camera.h = Math.max(1, canvas.clientHeight);
  camera.dpr = Math.min(window.devicePixelRatio || 1, 2);
}

function repaint() {
  if (!ready) return;
  canvas.setAttribute("aria-busy", "true");
  // Coalesce drag gestures while a large plan is being drawn.
  if (inFlight) {
    pending = true;
    return;
  }
  pending = false;
  inFlight = true;
  worker.postMessage({ action: "view", camera });
  $("zoom").textContent = Math.round(zoom * 100) + "%";
}

function fitScale(b) {
  const d = Math.max((b[2] - b[0]) / camera.w, (b[3] - b[1]) / camera.h);
  return d > 0 ? 0.91 / d : 1;
}

function center(box = extent, focus = false) {
  dimensions();
  homeScale = fitScale(extent);
  camera.x = (box[0] + box[2]) / 2;
  camera.y = (box[1] + box[3]) / 2;
  zoom = focus
    ? Math.min(
        32,
        Math.max(
          1,
          box[0] === box[2] && box[1] === box[3] ? 12 : (0.7 * fitScale(box)) / homeScale,
        ),
      )
    : 1;
  camera.s = homeScale * zoom;
  repaint();
}

function changeZoom(factor, px = camera.w / 2, py = camera.h / 2) {
  if (!ready) return;
  const prev = camera.s;
  zoom = Math.min(4096, Math.max(0.25, zoom * factor));
  camera.s = homeScale * zoom;
  camera.x += (px - camera.w / 2) * (1 / prev - 1 / camera.s);
  camera.y -= (py - camera.h / 2) * (1 / prev - 1 / camera.s);
  repaint();
}

new ResizeObserver(() => {
  if (!ready) return;
  dimensions();
  homeScale = fitScale(extent);
  camera.s = homeScale * zoom;
  repaint();
}).observe(canvas);
$("fit").onclick = () => center();
$("out").onclick = () => changeZoom(1 / 1.5);
$("in").onclick = () => changeZoom(1.5);
canvas.addEventListener(
  "wheel",
  (e) => {
    e.preventDefault();
    changeZoom(Math.exp(-Math.sign(e.deltaY) * 0.2), e.offsetX, e.offsetY);
  },
  { passive: false },
);
canvas.onpointerdown = (e) => {
  if (!ready || !e.isPrimary || e.button !== 0) return;
  drag = { px: e.offsetX, py: e.offsetY, x: camera.x, y: camera.y };
  canvas.setPointerCapture(e.pointerId);
};
canvas.onpointermove = (e) => {
  if (!ready || !e.isPrimary) return;
  if (drag) {
    camera.x = drag.x - (e.offsetX - drag.px) / camera.s;
    camera.y = drag.y + (e.offsetY - drag.py) / camera.s;
    repaint();
  }
  const x = camera.x + (e.offsetX - camera.w / 2) / camera.s;
  const y = camera.y - (e.offsetY - camera.h / 2) / camera.s;
  $("coords").textContent = "E " + x.toFixed(3) + "   N " + y.toFixed(3);
};
canvas.onpointerup = (e) => {
  if (!e.isPrimary) return;
  if (drag && Math.hypot(e.offsetX - drag.px, e.offsetY - drag.py) < 4) {
    worker.postMessage({ action: "pick", x: e.offsetX, y: e.offsetY });
  }
  drag = null;
};
canvas.onlostpointercapture = canvas.onpointercancel = () => (drag = null);

function setLayers(layers) {
  const root = $("layers");
  root.replaceChildren();
  $("numLayers").textContent = number(layers.length);
  for (const layer of layers) {
    const label = document.createElement("label");
    const input = document.createElement("input");
    input.type = "checkbox";
    input.checked = true;
    input.value = layer.id;
    input.disabled = layer.count === 0;
    const swatch = document.createElement("i");
    swatch.style.backgroundColor = layer.color;
    const name = document.createElement("span");
    name.title = name.textContent = layer.name;
    const count = document.createElement("small");
    count.textContent = number(layer.count);
    label.append(input, swatch, name, count);
    root.append(label);
  }
}

function updateLayers() {
  const ids = [...$("layers").querySelectorAll("input:checked")].map((b) => +b.value);
  worker.postMessage({ action: "layers", ids });
  $("hits").textContent = "";
  repaint();
}
$("layers").onchange = updateLayers;
for (const id of ["all", "none"]) {
  $(id).onclick = () => {
    for (const box of $("layers").querySelectorAll("input")) {
      if (!box.parentElement.hidden && !box.disabled) box.checked = id === "all";
    }
    updateLayers();
  };
}
$("filter").oninput = () => {
  const query = fold($("filter").value);
  for (const label of $("layers").children)
    label.hidden = !fold(label.querySelector("span").textContent).includes(query);
};
$("find").onsubmit = (e) => {
  e.preventDefault();
  if (ready) worker.postMessage({ action: "find", query: $("query").value });
};
$("query").oninput = () => ($("hits").textContent = "");
$("panel").onclick = () => $("side").classList.toggle("open");
$("clear").onclick = () => worker.postMessage({ action: "clear" });
document.onkeydown = (e) => {
  if (ready && e.key === "Escape") {
    $("side").classList.remove("open");
    $("clear").click();
  }
};

function selection(m) {
  $("selection").hidden = !m.name;
  $("hits").textContent = m.note;
  $("object").textContent = m.name || "";
  $("fields").replaceChildren();
  $("data").textContent = m.json || "";
  $("record").open = false;
  for (const [label, value] of Object.entries(m.fields || {})) {
    if (value == null || value === "") continue;
    const key = document.createElement("dt"),
      cell = document.createElement("dd");
    key.textContent = label;
    cell.textContent = typeof value === "number" ? +value.toPrecision(12) : value;
    $("fields").append(key, cell);
  }
  $("selection").scrollTop = 0;
  if (narrow.matches && m.name) $("side").classList.add("open");
  if (m.focus) center(m.focus, true);
  else repaint();
}

function screen(show) {
  ready = show;
  for (const id of ["side", "open", "nav", "panel"]) $(id).hidden = !show;
  $("splash").hidden = show;
}

function reportError(message) {
  screen(false);
  worker?.terminate();
  worker = undefined;
  canvas.setAttribute("aria-busy", "false");
  $("heading").textContent = "Unable to open the drawing";
  $("prompt").textContent = "Choose a different NCZ file to try again.";
  $("message").textContent = message;
  $("status").textContent = "Read failed";
}

function onMessage({ data: m }) {
  if (m.action === "error") return reportError(m.message);
  if (m.action === "progress") $("status").textContent = "Reading objects · " + m.progress + "%";
  if (m.action === "ready") {
    extent = m.extent || [-1, -1, 1, 1];
    const d = m.details,
      c = d.counts;
    $("version").textContent = "Netcad " + (d.header.version || "NCZ");
    $("counts").textContent =
      number(c.model_space) +
      " records · " +
      number(c.gis) +
      " GIS · " +
      number(d.block_count) +
      " blocks";
    $("info").textContent = JSON.stringify(d, null, 2);
    $("diagnostics").textContent = m.diagnostics.map((n) => n.code + " · " + n.message).join("\n");
    $("metadata").querySelector("summary").textContent =
      "File details" +
      (m.diagnostics.length
        ? " · " + m.diagnostics.length + (m.diagnostics.length === 1 ? " notice" : " notices")
        : "");
    setLayers(m.layers);
    screen(true);
    $("status").textContent =
      "Drag to pan · Scroll to zoom · Click to inspect" +
      (m.unplaced ? " · " + number(m.unplaced) + " unplaced" : "") +
      " · Symbols and smart objects are approximate";
    center();
  }
  if (m.action === "frame") {
    if (canvas.width !== m.bitmap.width || canvas.height !== m.bitmap.height) {
      canvas.width = m.bitmap.width;
      canvas.height = m.bitmap.height;
    }
    ctx.drawImage(m.bitmap, 0, 0);
    m.bitmap.close();
    inFlight = false;
    if (pending) repaint();
    else canvas.setAttribute("aria-busy", "false");
  }
  if (m.action === "selection") selection(m);
}

async function load(file) {
  if (!file) return;
  worker?.terminate();
  worker = undefined;
  canvas.setAttribute("aria-busy", "true");
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  for (const id of ["layers", "object", "info", "data", "fields", "diagnostics"])
    $(id).replaceChildren();
  screen(false);
  $("title").textContent = file.name;
  $("heading").textContent = "Reading the drawing";
  $("prompt").textContent = "Choose another file at any time to stop.";
  $("message").textContent = $("coords").textContent = $("hits").textContent = "";
  $("query").value = $("filter").value = "";
  $("selection").hidden = true;
  $("metadata").open = false;
  $("side").classList.remove("open");
  $("status").textContent = "Indexing blocks";
  pending = inFlight = false;
  drag = null;
  if (file.size > 128 * 1024 * 1024)
    return reportError("The browser reader accepts up to 128 MiB.");
  if (typeof OffscreenCanvas === "undefined")
    return reportError("A browser with OffscreenCanvas support is required.");
  let job;
  try {
    job = new Worker(workerURL);
    worker = job;
    job.onmessage = (e) => {
      if (worker === job) onMessage(e);
    };
    job.onerror = (e) => {
      if (worker === job) reportError(e.message || "Could not start the local parser.");
    };
    const bytes = new Uint8Array(await file.arrayBuffer());
    if (worker === job) job.postMessage({ action: "load", bytes }, [bytes.buffer]);
  } catch (e) {
    if (worker === job) reportError(e.message);
  }
}

$("open").onclick = $("choose").onclick = () => $("file").click();
$("file").onchange = (e) => {
  load(e.target.files[0]);
  e.target.value = "";
};
document.ondragover = (e) => {
  e.preventDefault();
  document.body.classList.add("drag");
};
document.ondragleave = (e) => {
  if (!e.relatedTarget) document.body.classList.remove("drag");
};
document.ondrop = (e) => {
  e.preventDefault();
  document.body.classList.remove("drag");
  load(e.dataTransfer.files[0]);
};
