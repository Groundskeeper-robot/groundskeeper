// Map Studio's Route pattern and Boundary obstacle avoidance rows (#14, web/studio.js settingRow, settingDiagram): an
// option the app refuses with another setting is crossed out with the reason, checked against the edits about to be
// saved; the chosen pattern and the boundary switch show their drawing. Run by tests/test_route_pattern_js.py.
// Synthetic values only.
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const src = fs.readFileSync(path.join(__dirname, "..", "web", "studio.js"), "utf8");
const cut = (from, to) => {
  const a = src.indexOf(from), b = src.indexOf(to, a);
  if (a < 0 || b < 0) throw new Error(`${from} not found in web/studio.js`);
  return src.slice(a, b);
};
const node = (tag, attrs, ...kids) => ({
  tag, attrs: attrs || {}, kids: kids.flat(Infinity).filter((k) => k !== null && k !== undefined && k !== false),
});
const box = { h: node, svg: node, renderStudioPanel() {}, toast() {}, studio: { pw: null, pwUndo: {} } };
vm.createContext(box);
vm.runInContext(`${cut("const getPath", "\n")}\n${cut("// One setting row,", "\n// An area's head labels")}
this.settingRow = settingRow; this.settingDiagram = settingDiagram;`, box);
const find = (n, test) => (n && typeof n === "object" && test(n) ? [n] : [])
  .concat(...((n && n.kids) || []).map((k) => find(k, test)));
const key = (v, k) => find(v, (n) => n.attrs && n.attrs["data-key"] === k)[0];
const text = (n) => (typeof n === "string" ? n : ((n && n.kids) || []).map(text).join(""));

const PATTERN = { key: "route_pattern", label: "Route pattern", control: "choice", type: "number", editable: true,
  strict: true, diagram: true, help: "p",
  options: [[0, "Parallel"], [1, "Spiral"], [2, "Checkerboard"], [3, "Diamond"], [4, "Adaptive"]],
  conflicts: [{ value: 1, key: "first_clean_params.turn_type", other: 2, why: "Spiral: not with U-Turn." }] };
const TURN = { key: "first_clean_params.turn_type", label: "Turning mode", control: "choice", type: "number",
  editable: true, strict: true, help: "t", options: [[1, "Smart Turn"], [2, "U-Turn"], [0, "Zero Turn"], [3, "Curve Turn"]],
  conflicts: [{ value: 2, key: "route_pattern", other: 1, why: "U-Turn: not with Spiral." }] };
const EDGE = { key: "boundary_avoidance", label: "Boundary obstacle avoidance", control: "bool", type: "bool",
  editable: true, diagram: true, help: "b" };

function draw(f, cur, edits = {}, extra = {}) {
  const set = {};
  const ctx = { cur, pw: { edits }, fine: false, locked: false, locks: {}, same: (a, b) => a === b,
    setEdit: (k, x) => { set[k] = x; }, ...extra };
  const row = box.settingRow(f, ctx);
  const btn = (x) => key(row, `pw:${f.key}:${x}`);
  const dia = key(row, `pw:${f.key}:diagram`);
  return { row, set, btn, dia: dia ? dia.attrs["aria-label"] : null,
           clash: find(row, (n) => n.attrs && n.attrs["data-key"] === `pw:${f.key}:clash`).map(text) };
}

const out = {};
const uturn = { route_pattern: 0, first_clean_params: { turn_type: 2 } };
let d = draw(PATTERN, uturn);
out.withUTurn = { spiralOff: !!d.btn(1).attrs.disabled, title: d.btn(1).attrs.title, clash: d.clash,
                  others: [0, 2, 3, 4].map((x) => !!d.btn(x).attrs.disabled), dia: d.dia };
d.btn(2).attrs.onclick();
out.picked = d.set;
d = draw(PATTERN, uturn, { "first_clean_params.turn_type": 1 });           // Turning mode changed, not saved yet
out.afterTurnEdit = { spiralOff: !!d.btn(1).attrs.disabled, clash: d.clash };
d = draw(TURN, { route_pattern: 1, first_clean_params: { turn_type: 1 } });
out.turnWithSpiral = { uturnOff: !!d.btn(2).attrs.disabled, clash: d.clash };
d = draw(PATTERN, { route_pattern: 2, first_clean_params: { turn_type: 1 } }, { route_pattern: 3 });
out.editShown = d.dia;
d = draw(PATTERN, { route_pattern: null, first_clean_params: { turn_type: 1 } }, {}, { locks: { route_pattern: "the area’s route pattern (9) is not one the app lists" } });
out.unread = { dia: d.dia, text: text(d.row), off: [0, 1, 2, 3, 4].every((x) => !!d.btn(x).attrs.disabled),
               lock: text(key(d.row, "pw:route_pattern:lock")), stacked: d.row.attrs.class.includes("stack") };
const AVOID = { key: "avoidance_level", label: "Obstacle avoidance mode", control: "choice", type: "number",
  editable: true, strict: true, help: "a", options: [[1, "Moderate bypass"], [0, "Sensitive bypass"], [2, "Gentle contact"]] };
d = draw(AVOID, { avoidance_level: 1 }, {}, { locks: { avoidance_level: "the bits don't match" } });
out.avoidLock = text(key(d.row, "pw:avoidance_level:lock"));
out.noLock = !key(draw(AVOID, { avoidance_level: 1 }).row, "pw:avoidance_level:lock");
out.edge = [true, false, null].map((v) => draw(EDGE, { boundary_avoidance: v }).dia);
out.all = [0, 1, 2, 3, 4].map((x) => {
  const pic = box.settingDiagram("route_pattern", x);
  return { role: pic.attrs.role, paths: find(pic, (n) => n.tag === "path").length,
           clips: find(pic, (n) => n.tag === "clipPath").map((c) => c.attrs.id) };
});
process.stdout.write(JSON.stringify(out));
