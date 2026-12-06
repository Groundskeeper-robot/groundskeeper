// Map Studio's read-only Snow settings view (snowSettings in web/studio.js): Loading…, the rows by section, the error
// with Try again, Refresh and Fine control, drawn with app.js's own btn, cardHead and stateLine. Run by
// tests/test_snow_settings_js.py. Synthetic answers only.
"use strict";
const fs = require("fs");
const vm = require("vm");

const src = fs.readFileSync(require("path").join(__dirname, "..", "web", "studio.js"), "utf8");
const at = src.indexOf("/* Snow settings:"), end = src.indexOf("\nfunction tidySection(", at);
if (at < 0 || end < 0) throw new Error("snowSettings not found in web/studio.js");
const app = fs.readFileSync(require("path").join(__dirname, "..", "web", "app.js"), "utf8");
const helpersAt = app.indexOf("\nfunction btn("), helpersEnd = app.indexOf("\n/* ---", helpersAt);
if (helpersAt < 0 || helpersEnd < 0) throw new Error("btn, cardHead and stateLine not found in web/app.js");
const calls = [];
let answer = null;
const box = {
  h: (tag, attrs, ...kids) => ({ tag, attrs: attrs || {}, kids: kids.flat(Infinity).filter((k) => k !== null && k !== undefined && k !== false) }),
  focused: [], $: (sel) => ({ focus() { box.focused.push(sel); } }),
  tip: (text) => ({ tag: "tip", attrs: { title: text }, kids: [] }),
  savePref() {}, renders: 0, renderStudioPanel() { box.renders += 1; },
  sendJSON: (method, url) => { calls.push(`${method} ${url}`); return answer(); },
  studio: { snow: null, advanced: false },
};
vm.createContext(box);
vm.runInContext(`${app.slice(helpersAt, helpersEnd)}\n${src.slice(at, end)}
this.snowSettings = snowSettings; this.forgetSnow = forgetSnow;`, box);
const text = (n) => (typeof n === "string" ? n : (n.kids || []).map(text).join(""));
const find = (n, test) => (n && typeof n === "object" && test(n) ? [n] : []).concat(...((n && n.kids) || []).map((k) => find(k, test)));
const tick = () => new Promise((r) => setTimeout(r, 0));
const row = { kind: "sidewalks", id: 30 };
const FIELDS = [
  { key: "first_clean_params.roller_speed", section: "First pass", label: "Auger speed mode", shown: "1700 · Balanced", help: "h" },
  { key: "first_clean_params.pitch_0_angle", section: "First pass", label: "Deflector angle: upper",
    shown: "42 · 29° (8° on some robots)", help: "h" },
  { key: "first_clean_params.plan_speed", section: "First pass", label: "Moving speed", shown: null, help: "h" },
  { key: "gap", section: "Area", label: "Overlap", shown: "30 cm", help: "h" },
  { key: "edge_circles", section: "Not in the app", label: "edge_circles", shown: "2", help: "h" },
];
(async () => {
  const out = {};
  answer = () => Promise.resolve({ fields: FIELDS, defaults: true });
  const v1 = box.snowSettings(row);
  out.loading = { text: text(v1), key: v1.attrs["data-key"], url: calls[0] };
  const cls = (n) => n.attrs.class;
  out.head = { head: cls(v1.kids[0]), title: cls(v1.kids[0].kids[0]), titleText: text(v1.kids[0].kids[0]) };
  out.loadingLine = find(v1, (n) => n.attrs && /^stateline/.test(n.attrs.class || "")).map((n) => [cls(n), text(n)]);
  const busy = find(v1, (n) => n.tag === "button")[0];
  out.busyButton = { key: busy.attrs["data-key"], ariaDisabled: busy.attrs["aria-disabled"], disabled: busy.attrs.disabled };
  busy.attrs.onclick();                                                     // inert while loading: no second read
  out.callsWhileBusy = calls.length;
  await tick();
  const v2 = box.snowSettings(row);
  out.sections = find(v2, (n) => n.attrs && n.attrs.class === "muted tiny pwgroup").map(text);
  out.rows = find(v2, (n) => n.attrs && n.attrs.class === "pwrow ro").map((r) => [text(r.kids[0]), text(r.kids[1])]);
  out.defaults = text(v2).includes("nothing is saved for this sidewalk");
  const headTip = (v) => find(v.kids[0], (n) => n.tag === "tip")[0].attrs.title;
  out.unknownBodyTip = headTip(v2);
  out.calls = calls.length;                                                 // drawn again: not read again
  box.studio.advanced = true;
  out.fine = find(box.snowSettings(row), (n) => n.attrs && n.attrs.class === "muted tiny pwgroup").map(text);
  const refresh = find(box.snowSettings(row), (n) => n.tag === "button" && text(n) === "Refresh")[0];
  answer = () => Promise.reject(Object.assign(new Error("the robot did not answer (TimeoutError)"), { status: 503 }));
  refresh.attrs.onclick();
  out.refreshing = text(box.snowSettings(row)).includes("Loading…");
  await tick();
  const v3 = box.snowSettings(row);
  out.error = find(v3, (n) => n.attrs && /^stateline/.test(n.attrs.class || ""))
    .map((n) => [cls(n), n.attrs.role, text(n)]);
  out.errorHead = cls(v3.kids[0]);
  out.errorButtons = find(v3, (n) => n.tag === "button").map((n) => [text(n), cls(n), n.attrs["data-key"] || null]);
  answer = () => Promise.resolve({ fields: FIELDS, defaults: false });
  find(v3, (n) => n.tag === "button" && text(n) === "Try again")[0].attrs.onclick();
  // Try again is gone once the read starts: focus goes to Refresh, which is drawn again (inert while loading)
  out.retry = { focused: box.focused.slice(), calls: calls.length,
                refresh: find(box.snowSettings(row), (n) => n.tag === "button").map((n) => n.attrs["data-key"]) };
  await tick();
  // and when that read fails too, Refresh is still there for focus to stay on
  answer = () => Promise.reject(new Error("the robot did not answer (TimeoutError)"));
  find(box.snowSettings(row), (n) => n.tag === "button" && text(n) === "Refresh")[0].attrs.onclick();
  await tick();
  out.failedTwice = find(box.snowSettings(row), (n) => n.tag === "button").map((n) => n.attrs["data-key"] || text(n));
  answer = () => Promise.resolve({ fields: FIELDS, defaults: false });
  find(box.snowSettings(row), (n) => n.tag === "button" && text(n) === "Try again")[0].attrs.onclick();
  await tick();
  out.recovered = find(box.snowSettings(row), (n) => n.attrs && n.attrs.class === "pwrow ro").length;
  out.other = (box.snowSettings({ kind: "areas", id: 7 }), calls[calls.length - 1]);  // another feature: its own read
  answer = () => Promise.resolve({ fields: [{ ...FIELDS[1], shown: "42 · 8°" }], defaults: false,
                                   body: "EssentialCore" });
  await tick();
  // a robot whose body the server worked out: the header names it, the rows are drawn as sent
  box.forgetSnow(null);
  box.snowSettings({ kind: "areas", id: 8 });
  await tick();
  const known = box.snowSettings({ kind: "areas", id: 8 });
  out.knownBody = { tip: headTip(known),
                    rows: find(known, (n) => n.attrs && n.attrs.class === "pwrow ro").map((r) => text(r.kids[1])) };
  box.forgetSnow(null);
  answer = () => Promise.resolve({ fields: FIELDS, defaults: false });
  box.snowSettings({ kind: "areas", id: 7 });
  await tick();
  // kept while the same feature stays selected; forgotten when the selection moves on, so coming back reads again
  const before = calls.length;
  box.forgetSnow({ kind: "areas", id: 7 });
  box.snowSettings({ kind: "areas", id: 7 });
  out.keptForSame = calls.length - before;
  box.forgetSnow({ kind: "pathways", id: 20 });
  out.forgotten = box.studio.snow === null;
  box.snowSettings({ kind: "areas", id: 7 });
  out.readAgain = calls.length - before;
  box.forgetSnow(null);
  out.forgottenOnDeselect = box.studio.snow === null;
  process.stdout.write(JSON.stringify(out));
})();
