// Map Studio's Snow tab saving (snowSettings and saveSnow in web/studio.js): an editable row is drawn by settingRow,
// an edit enables Save, Save asks first (confirmDialog) and sends only on yes, the result is a toast with the robot
// backup's note, and a blocked save stays off with the reason shown. Run by tests/test_snow_saves_js.py. Synthetic.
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
const snow = cut("/* Snow settings:", "\nfunction tidySection(");
const row = cut("// One setting row,", "\n// An area's head labels");
const getPath = cut("const getPath =", "\n\nasync function loadSettings(");
const backup = cut("/* The robot backup a write made first", "\nfunction restoreSummary(");
const app = fs.readFileSync(path.join(__dirname, "..", "web", "app.js"), "utf8");
const helpersAt = app.indexOf("\nfunction btn("), helpersEnd = app.indexOf("\n/* ---", helpersAt);
const calls = [], toasts = [], asked = [];
let answer = null, yes = true;
const box = {
  h: (tag, attrs, ...kids) => ({
    tag, attrs: attrs || {}, kids: kids.flat(Infinity).filter((k) => k !== null && k !== undefined && k !== false),
  }),
  $: () => null, tip: (text) => ({ tag: "tip", attrs: { title: text }, kids: [] }),
  savePref() {}, renderStudioPanel() {}, toast: (t) => toasts.push(t),
  confirmDialog: (o) => { asked.push(o.action); box.listed = o.items; return Promise.resolve(yes); },
  sendJSON: (method, url, body) => { calls.push([method, url, body || null]); return answer(method); },
  studio: { snow: null, advanced: false },
};
vm.createContext(box);
vm.runInContext(`${app.slice(helpersAt, helpersEnd)}\n${getPath}\n${backup}\n${row}\n${snow}
this.snowSettings = snowSettings;`, box);
const text = (n) => (typeof n === "string" ? n : (n.kids || []).map(text).join(""));
const find = (n, test) => (n && typeof n === "object" && test(n) ? [n] : [])
  .concat(...((n && n.kids) || []).map((k) => find(k, test)));
const key = (v, k) => find(v, (n) => n.attrs && n.attrs["data-key"] === k)[0];
const tick = () => new Promise((r) => setTimeout(r, 0));
const area = { kind: "areas", id: 7 };
const record = { id: 7, gap: 0.45, first_clean_params: { roller_speed: 1600, land_push_pod_place: 30 } };
const FIELDS = [
  { key: "first_clean_params.roller_speed", section: "First pass", label: "Auger speed mode", shown: "1600",
    help: "h", editable: true, control: "choice", type: "number", strict: true, note: "1600 · Quiet or Power",
    options: [[1250, "1250"], [1600, "1600"], [1800, "1800"]] },
  { key: "first_clean_params.land_push_pod_place", section: "First pass", label: "Auger minimum height", shown: "30",
    help: "h", editable: true, control: "stepper", type: "number", min: 10, max: 64, step: 1, integer: true,
    note: "30 (about 3.2 cm)" },
  { key: "gap", section: "Area", label: "Overlap", shown: "15 cm", help: "h", editable: true, control: "choice",
    type: "number", strict: true, options: [[0.6, "0 cm"], [0.45, "15 cm"], [0.3, "30 cm"]] },
  { key: "first_clean_params.chute_0_angle", section: "Not in the app", label: "Chute angle 0", shown: "0", help: "h" },
];
(async () => {
  const out = {};
  answer = () => Promise.resolve({ fields: FIELDS, record, defaults: false, blocked: null });
  box.snowSettings(area);
  await tick();
  let v = box.snowSettings(area);
  out.rows = find(v, (n) => n.attrs && /^pwrow/.test(n.attrs.class || "")).map((n) => [n.attrs.class, text(n.kids[0])]);
  out.notes = find(v, (n) => n.attrs && n.attrs.class === "muted tiny m-0 snownote").map(text);
  out.saveOff = key(v, "snow:save").attrs.disabled;
  key(v, "pw:first_clean_params.roller_speed:1800").attrs.onclick();
  key(v, "pw:first_clean_params.land_push_pod_place:+").attrs.onclick();
  v = box.snowSettings(area);
  out.edits = { ...box.studio.snow.edits };
  out.saveLabel = text(key(v, "snow:save"));
  out.notesAfterEdit = find(v, (n) => n.attrs && n.attrs.class === "muted tiny m-0 snownote").map(text);
  yes = false;
  await key(v, "snow:save").attrs.onclick();
  out.declined = { asked: asked.slice(), puts: calls.filter((c) => c[0] === "PUT").length };
  out.listed = box.listed;
  yes = true;
  answer = (m) => Promise.resolve(m === "PUT" ? { ok: true, before: record, after: record,
                                                   robot_backup: { note: "backup made: Groundskeeper before area 7" } }
                                              : { fields: FIELDS, record, defaults: false, blocked: null });
  await key(box.snowSettings(area), "snow:save").attrs.onclick();
  await tick();
  out.put = calls.filter((c) => c[0] === "PUT");
  out.toast = toasts[toasts.length - 1];
  out.editsAfter = { ...box.studio.snow.edits };
  // a failure keeps the edits and says the backup's note too
  key(box.snowSettings(area), "pw:gap:0.3").attrs.onclick();
  answer = (m) => (m === "PUT" ? Promise.reject(Object.assign(new Error("a plan is running"), { status: 409 }))
                               : Promise.resolve({ fields: FIELDS, record, defaults: false, blocked: null }));
  await key(box.snowSettings(area), "snow:save").attrs.onclick();
  await tick();
  out.failed = { toast: toasts[toasts.length - 1], edits: box.studio.snow.edits };
  // blocked: every control off, Save off, and the reason on screen
  answer = () => Promise.resolve({ fields: FIELDS, record, defaults: false, blocked: "map writing is switched off" });
  box.studio.snow = null;
  box.snowSettings(area);
  await tick();
  v = box.snowSettings(area);
  out.blocked = { save: key(v, "snow:save").attrs.disabled,
                  line: find(v, (n) => n.attrs && /snowwarn/.test(n.attrs.class || "")).map(text),
                  option: key(v, "pw:gap:0.3").attrs.disabled };
  process.stdout.write(JSON.stringify(out));
})();
