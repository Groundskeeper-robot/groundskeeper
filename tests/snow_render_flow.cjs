// The snow drawing itself, from web/app.js (#155): drawSnow with snowAreas, snowPaths and piecesUpTo, against a fake
// canvas and map that record what is drawn. Run by tests/test_winter_theme.py; prints JSON. Synthetic values only:
// a 20 m square near 0,0, a mower-only area, a stray snow area about 10 km away, and a run of two pieces.
"use strict";
const fs = require("fs");
const vm = require("vm");

const src = fs.readFileSync(require("path").join(__dirname, "..", "web", "app.js"), "utf8");
const cut = (from, to) => {
  const at = src.indexOf(from), end = src.indexOf(to, at);
  if (at < 0 || end < 0) throw new Error(`${from} not found in web/app.js`);
  return src.slice(at, end + to.length);
};
const fn = (name) => cut(`function ${name}(`, "\n}\n");

let ops = [];
const ctx = new Proxy({ globalCompositeOperation: "source-over", lineWidth: 1 }, {
  get(t, k) {
    if (k in t) return t[k];
    return (...args) => ops.push({ fn: k, args, op: t.globalCompositeOperation, lw: t.lineWidth });
  },
});
const canvas = { width: 0, height: 0, getContext: () => ctx };
const source = { plays: 0, coords: 0, play() { this.plays++; }, pause() {}, setCoordinates() { this.coords++; } };
let hasSource = false;
const s3d = [];                                        // what 3D is handed after each drawing (#155)
const map = {
  getLayer: (id) => id === "swath-line" || (id === "snow-cover" && hasSource),
  getSource: (id) => (id === "snow" && hasSource ? source : null),
  addSource: () => { hasSource = true; },
  addLayer: () => {},
};

const M = 1 / 111320;                                   // about a metre in degrees near the equator
const square = (id, heads, x0) => ({ type: "Feature", properties: { kind: "areas", id, heads },
  geometry: { type: "Polygon", coordinates: [[[x0, 0], [x0 + 20 * M, 0], [x0 + 20 * M, 20 * M], [x0, 20 * M], [x0, 0]]] } });
const box = {
  document: { createElement: () => canvas },
  MAP: { snow: "#fff", snowWall: "#ccc", ink: "#000" },
  applyLayerVisibility: () => {},
  snow3dUpdate: (c, b) => { s3d.push(c ? Object.keys(b).sort().join("") : null); },
  state: {
    map, replayOn: false, replayIndex: 0,
    mapData: { geojson: { features: [square(1, [1], 0), square(2, [5], 0), square(3, [1], 10000 * M)] },
               far: [{ kind: "areas", id: 3, name: "Stray", km: 10 }] },
    run: { coverage: { deck_m: 0.6 }, pieces: [
      { v: 0, idx: [0, 1, 2], coords: [[2 * M, 10 * M], [10 * M, 10 * M], [18 * M, 10 * M]] },
      { v: 0, idx: [5, 6], coords: [[10 * M, 2 * M], [10 * M, 18 * M]] },
    ] },
  },
};
vm.createContext(box);
vm.runInContext([
  cut("const SNOW_DECK_M", ";"), cut("const SNOW_MAX_PX", ";\n"), cut("const snow = ", ";\n"),
  fn("snowArea"), fn("snowAreas"), fn("piecesUpTo"), fn("snowPaths"), fn("drawSnow"),
  "this.api = { drawSnow, snow };",
].join("\n"), box);
const { drawSnow, snow } = box.api;
snow.on = true;
snow.visible = true;

// What one drawing did: the canvas size, the fills, and each stroke with its mode, width and points traced.
const summary = () => {
  const strokes = [];
  let pts = 0;
  for (const o of ops) {
    if (o.fn === "beginPath") pts = 0;
    if (o.fn === "moveTo" || o.fn === "lineTo") pts++;
    if (o.fn === "stroke") strokes.push({ op: o.op, widthPx: Math.round(o.lw * 100) / 100, points: pts });
  }
  return { width: canvas.width, height: canvas.height, fills: ops.filter((o) => o.fn === "fill").length,
           clears: ops.filter((o) => o.fn === "clearRect").length, strokes };
};

const out = {};
drawSnow();
out.full = summary();
// replay to row 1: only the first piece, up to its second point
ops = [];
box.state.replayOn = true;
box.state.replayIndex = 1;
drawSnow();
out.replay = summary();
// the last snow area loses its label: the canvas is cleared and pushed to the map, nothing filled
ops = [];
const playsBefore = source.plays;
box.state.mapData.geojson.features[0].properties.heads = [5];
drawSnow();
out.noSnowLeft = { ...summary(), pushed: source.plays - playsBefore };
out.to3d = s3d;
process.stdout.write(JSON.stringify(out));
