// The winter theme's Auto rule and the snow map's choices, from web/app.js (#135, #155): winterOn, applyWinter (what
// it keeps for the next page load), snowOnMap and snowArea. Run by tests/test_winter_theme.py; prints JSON.
// No browser: localStorage and <html> are stand-ins. Synthetic values only.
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

const store = new Map();
let writes = 0;
const html = {
  attrs: new Set(),
  toggleAttribute(name, on) { if (on) this.attrs.add(name); else this.attrs.delete(name); },
};
const box = {
  localStorage: { getItem: (k) => (store.has(k) ? store.get(k) : null),
                  setItem: (k, v) => { writes++; store.set(k, String(v)); },
                  removeItem: (k) => store.delete(k) },
  document: { documentElement: html },
};
vm.createContext(box);
vm.runInContext([
  cut("const HEAD_KIND", ";\n"), cut("const headKind", ";\n"), cut("const WINTER_MODES", ";\n"),
  fn("winterOn"), fn("winterMode"), fn("applyWinter"), cut("const SNOW_DECK_M", ";"), fn("snowOnMap"), fn("snowArea"),
  cut("const snow = ", ";\n"), fn("syncSnow"), fn("flipLayer"),
  "this.api = { winterOn, winterMode, applyWinter, snowOnMap, snowArea, SNOW_DECK_M, syncSnow, flipLayer, snow };",
].join("\n"), box);
const api = box.api;
const out = {};

// winterOn for every mode and head: 1 snow blower, 5 mower pro, 0 no head, 4 Smart Cover, null not heard.
const HEADS = [1, 5, 0, 4, null];
out.winterOn = {};
for (const mode of ["off", "auto", "always"]) {
  out.winterOn[mode] = HEADS.map((h) => api.winterOn(mode, h, false));
  out.winterOn[`${mode}Last`] = HEADS.map((h) => api.winterOn(mode, h, true));
}

// applyWinter: the mode from storage (unknown values are Auto), and what it remembers for the next page.
const on = () => html.attrs.has("data-winter");
out.mode = { none: api.winterMode() };
store.set("winter", "spring");
out.mode.unknown = api.winterMode();
store.delete("winter");
api.applyWinter(1);
out.autoSnow = on();
out.remembered = store.get("winter.snow");
api.applyWinter(null);                 // the robot went quiet: Auto keeps what it last saw
out.autoNotHeardAfterSnow = on();
writes = 0;
api.applyWinter(1);                    // the same head again: nothing written
api.applyWinter(1);
out.writesForSameHead = writes;
api.applyWinter(5);
out.autoMower = on();
out.rememberedMower = store.get("winter.snow");
api.applyWinter(undefined);
out.autoNotHeardAfterMower = on();
store.set("winter", "always");
api.applyWinter(5);
out.alwaysMower = on();
store.set("winter", "off");
api.applyWinter(1);
out.offSnow = on();

// snowOnMap: Live follows the attached head, a run's page the run's head, Map Studio never.
const st = (h) => ({ robot: { head_type: h } });
const run = (h) => ({ info: { head_type: h } });
out.snowOnMap = {
  liveSnow: api.snowOnMap("live", null, st(1)), liveMower: api.snowOnMap("live", null, st(5)),
  liveNoStatus: api.snowOnMap("live", null, null), studioSnow: api.snowOnMap("studio", null, st(1)),
  snowRunMowerNow: api.snowOnMap("runs", run(1), st(5)), mowRunSnowNow: api.snowOnMap("runs", run(5), st(1)),
  runNoHead: api.snowOnMap("runs", run(null), st(1)), runsNoRun: api.snowOnMap("runs", null, st(1)),
  runLoading: api.snowOnMap("runs", null, st(1), 42), runLoaded: api.snowOnMap("runs", run(1), st(5), 42),
};

// snowArea: areas for the snow blower or with no head set; not a mow-only area, not another kind of shape.
const poly = { type: "Polygon", coordinates: [[[0, 0], [1, 0], [1, 1], [0, 0]]] };
const f = (kind, heads, geometry = poly) => ({ properties: { kind, heads }, geometry });
out.snowArea = {
  snow: api.snowArea(f("areas", [1])), snowAndMower: api.snowArea(f("areas", [3, 1])),
  none: api.snowArea(f("areas", [])), noLabels: api.snowArea(f("areas", undefined)),
  mower: api.snowArea(f("areas", [3])), blower: api.snowArea(f("areas", [2])),
  nogo: api.snowArea(f("nogozones", [])), line: api.snowArea(f("areas", [1], { type: "LineString", coordinates: [] })),
  nothing: api.snowArea(null),
};
out.deck = api.SNOW_DECK_M;

// syncSnow and the Track tool: mower -> snow -> mower puts Track back as it was; pressing Track while snow shows
// writes only the snow's own remembered state.
const prefs = [];
let depthAsks = 0;
Object.assign(box, {
  state: { view: "live", run: null, selectedRun: "recent", status: st(5), map: null,
           layers: { track: true, zones: true } },
  readPref: (key, fallback) => (store.has(`pref.${key}`) ? JSON.parse(store.get(`pref.${key}`)) : fallback),
  writePref: (key, v) => { prefs.push([key, v]); store.set(`pref.${key}`, JSON.stringify(v)); },
  syncToolButtons() {}, applyLayerVisibility() {}, showRecentTrack() {}, queueSnow() {}, setSource() {}, EMPTY: null,
  loadSnowDepth: () => { depthAsks++; },
});
const S = box.state, flow = {};
api.syncSnow();
flow.mower = [api.snow.on, S.layers.track];
S.status = st(1); api.syncSnow();
flow.snow = [api.snow.on, S.layers.track];
api.flipLayer("track");
flow.pressedInSnow = [S.layers.track, prefs.slice()];
S.status = st(5); api.syncSnow();
flow.backToMower = [api.snow.on, S.layers.track];
api.flipLayer("track");
flow.pressedWithMower = [S.layers.track, prefs.length];
api.flipLayer("track");
S.status = st(1); api.syncSnow();
flow.snowAgain = [api.snow.on, S.layers.track];
flow.depthAsks = depthAsks;             // Live asks for the snow depth each time snow comes on (#155)
out.flow = flow;
process.stdout.write(JSON.stringify(out));
