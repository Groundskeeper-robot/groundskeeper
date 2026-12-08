// Map Studio's mow settings from a static read (#14, #235): the mowing-height stepper walks the head's table and warns
// below the app's limit, and Restore defaults asks first, posts, and leaves an Undo that puts the whole earlier record
// back. Run by tests/test_mow_heights_js.py. Synthetic values only.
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
const row = cut("// One setting row,", "\n// An area's head labels");
const saves = cut("const SETTINGS_URL", "\n/* The route preview");
const backup = cut("/* The robot backup a write made first", "\nfunction restoreSummary(");
const calls = [], toasts = [], asked = [];
let answer = null;
const box = {
  h: (tag, attrs, ...kids) => ({
    tag, attrs: attrs || {}, kids: kids.flat(Infinity).filter((k) => k !== null && k !== undefined && k !== false),
  }),
  AMBER: "#F0B955", renderStudioPanel() {}, toast: (t) => toasts.push(t),
  confirmDialog: (o) => { asked.push([o.action, !!o.danger]); return Promise.resolve(true); },
  sendJSON: (method, url, body) => { calls.push([method, url, body || null]); return Promise.resolve(answer(method, url)); },
  studio: { pw: null, pwUndo: {}, current: null },
};
vm.createContext(box);
vm.runInContext(`${backup}\n${row}\n${saves}\nthis.settingRow = settingRow; this.restoreDefaults = restoreDefaults;
this.saveSettings = saveSettings;`, box);
const text = (n) => (typeof n === "string" ? n : (n.kids || []).map(text).join(""));
const find = (n, test) => (n && typeof n === "object" && test(n) ? [n] : [])
  .concat(...((n && n.kids) || []).map((k) => find(k, test)));
const key = (v, k) => find(v, (n) => n.attrs && n.attrs["data-key"] === k)[0];

// The Mower Pro's table, lowest cut first, as the server sends it (app/areasettings.py fields_for)
const pos = [100, 97, 94, 91, 88, 85, 82, 79, 76, 73, 70, 67, 64, 61, 58, 55, 52, 49, 46, 43, 40, 37, 34, 31, 28, 25,
             22, 19, 14, 10, 6, 3, 0];
const HEIGHT = { key: "first_clean_params.blade_height", label: "Mowing height", control: "table", type: "number",
  editable: true, strict: true, low_below: 2.7, known: { 0: "all the way up, 4.0 in" }, help: "h",
  options: pos.map((p, i) => [p, `${(0.8 + i / 10).toFixed(1)} in`]) };

// The same table as a panel set to metric gets it (app/areasettings.py in_units): option words and the limit in cm
const HEIGHT_CM = { ...HEIGHT, low_below: 6.9, low_unit: "cm",
  options: HEIGHT.options.map(([p, w]) => [p, `${(parseFloat(w) * 2.54).toFixed(1)} cm`]) };

function heightRow(v, field = HEIGHT) {
  const edits = {};
  const ctx = { cur: { first_clean_params: { blade_height: v } }, pw: { edits: {} }, fine: false, locked: false,
    locks: {}, same: (a, b) => a === b, setEdit: (k, x) => { edits[k] = x; } };
  const r = box.settingRow(field, ctx);
  const minus = key(r, "pw:first_clean_params.blade_height:-"), plus = key(r, "pw:first_clean_params.blade_height:+");
  return { shown: text(r).replace(/^Mowing height/, ""), minusOff: !!minus.attrs.disabled, plusOff: !!plus.attrs.disabled,
           lower: () => { minus.attrs.onclick(); return edits[HEIGHT.key]; },
           higher: () => { plus.attrs.onclick(); return edits[HEIGHT.key]; } };
}

(async () => {
  const out = {};
  const at = heightRow(25);
  out.at = { shown: at.shown, lower: at.lower(), higher: at.higher() };
  const low = heightRow(46);                                   // 2.6 in
  out.low = low.shown;
  const bottom = heightRow(100), top = heightRow(0);
  out.ends = [bottom.minusOff, bottom.plusOff, top.minusOff, top.plusOff];
  const off = heightRow(24);                                   // the other mowers' 3.3 in: not on the Pro's table
  out.off = { shown: off.shown, lower: off.lower(), higher: off.higher() };
  out.metric = { at: heightRow(25, HEIGHT_CM).shown, low: heightRow(46, HEIGHT_CM).shown };

  // Restore defaults, then Undo restore
  const before = { id: 7, edge_circles: 4 };
  answer = (method, url) => (method === "POST" ? { ok: true, before, after: { id: 0, edge_circles: 2 }, robot_backup: null, put_back: 41 }
    : method === "PUT" ? { ok: true, before: { id: 0 }, after: before } : { settings: before, fields: [] });
  box.studio.pw = { kind: "areas", id: 7, edits: {}, data: { settings: before } };
  await box.restoreDefaults(7);
  out.restore = { asked: asked.slice(), post: calls.find((c) => c[0] === "POST"), toast: toasts.at(-1),
                  undo: box.studio.pwUndo["areas:7"] };
  calls.length = 0;
  await box.saveSettings("areas", 7, box.studio.pwUndo["areas:7"], "Undone");
  out.undo = { put: calls.find((c) => c[0] === "PUT"), cleared: box.studio.pwUndo["areas:7"] };

  // A height save, then its Undo: the Undo names the server's copy from before the save (its value is off the Pro's
  // table) and never sends that id as a setting
  calls.length = 0;
  answer = (method) => (method === "PUT" ? { ok: true, before: { id: 7, first_clean_params: { blade_height: 24 } },
    after: { id: 7, first_clean_params: { blade_height: 25 } }, changed: ["first_clean_params.blade_height"], undo: 55 }
    : { settings: before, fields: [{ key: "first_clean_params.blade_height", editable: true }], mower_head: 5 });
  box.studio.pw = { kind: "areas", id: 7, edits: {}, data: { settings: before, mower_head: 5,
    fields: [{ key: "first_clean_params.blade_height", editable: true }] } };
  await box.saveSettings("areas", 7, { "first_clean_params.blade_height": 25 });
  const kept = { ...box.studio.pwUndo["areas:7"] };
  calls.length = 0;
  await box.saveSettings("areas", 7, box.studio.pwUndo["areas:7"], "Undone");
  out.heightUndo = { kept, put: calls.find((c) => c[0] === "PUT") };
  process.stdout.write(JSON.stringify(out));
})();
