// Robot → Health → Driving without RTK (web/app.js cfdCard): an out-of-range value is refused, an edit keeps the same
// Save button (a redraw on blur would lose the click), a longer limit asks with a warning, the save sends what the
// warning compared with (expect), Cancel sends nothing, and after a rolled-back save the card shows the robot's limits.
// Run by tests/test_cfd_card_js.py. Synthetic values only.
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const src = fs.readFileSync(path.join(__dirname, "..", "web", "app.js"), "utf8");
const a = src.indexOf("const cfd = {"), b = src.indexOf("\n/* -----", a);
if (a < 0 || b < 0) throw new Error("the RTK card was not found in web/app.js");
const calls = [], toasts = [], asked = [];
let answer = null, yes = true;
const box = {
  h: (tag, attrs, ...kids) => ({
    tag, attrs: attrs || {}, kids: kids.flat(Infinity).filter((k) => k !== null && k !== undefined && k !== false),
  }),
  fill: (el, ...kids) => { el.kids = kids.flat(Infinity).filter((k) => k !== null && k !== undefined && k !== false); },
  btn: (label, onclick, cls, extra = {}) => ({ tag: "button", attrs: { class: cls, onclick, ...extra }, kids: [label],
                                               textContent: label, disabled: false, hidden: false }),
  kv: (k, v) => ({ tag: "div", attrs: {}, kids: [k, v] }),
  num: (v) => String(v), stateLine: (k, t) => t, toast: (t) => toasts.push(t),
  confirmDialog: (o) => { asked.push([o.action, !!o.danger, o.text]); return Promise.resolve(yes); },
  getJSON: (url) => { calls.push(["GET", url]); return Promise.resolve(answer("GET")); },
  putJSON: (url, body) => { calls.push(["PUT", url, body]); return Promise.resolve(answer("PUT", body)); },
};
vm.createContext(box);
vm.runInContext(`${src.slice(a, b)}\nthis.cfd = cfd; this.cfdCard = cfdCard;`, box);
const find = (n, test) => (n && typeof n === "object" && test(n) ? [n] : [])
  .concat(...((n && n.kids) || []).map((k) => find(k, test)));
const key = (k) => find(box.cfd.box, (n) => n.attrs && n.attrs["data-key"] === k)[0];
const tick = () => new Promise((r) => setTimeout(r, 0));
const FIELDS = [
  { key: "area_max_low_cfd_dis", label: "In-area travel distance", unit: "m", min: 0, max: 100, step: 1, editable: true },
  { key: "path_max_low_cfd_dis", label: "Boundary travel distance", unit: "m", min: 0, max: 100, step: 1, editable: true },
  { key: "enable_advanced_fusion", label: "PPVS (Beta)", type: "bool", editable: false },
];
const SETTINGS = { area_max_low_cfd_dis: 50, path_max_low_cfd_dis: 10, enable_advanced_fusion: true };
const edit = (k, v) => { const i = key(`cfd:${k}`); i.attrs.value = v; i.attrs.onchange({ target: { value: String(v) } }); return i; };
const sav = () => key("cfd:save");

(async () => {
  const out = {};
  answer = () => ({ settings: { ...SETTINGS }, fields: FIELDS, areas: 0, blocked: null });
  box.cfdCard();
  await tick();
  out.start = { text: sav().textContent, disabled: sav().disabled, resetHidden: key("cfd:reset").hidden };

  // out of range: refused, the box shows the robot's value again, nothing pending
  const inp = { target: { value: "150" } };
  key("cfd:area_max_low_cfd_dis").attrs.onchange(inp);
  out.range = { toast: toasts.at(-1), value: inp.target.value, edits: { ...box.cfd.edits } };

  // typing a valid value turns Save on before the box loses focus (the first tap after typing counts)
  key("cfd:path_max_low_cfd_dis").attrs.oninput({ target: { value: "12" } });
  out.typing = { disabled: sav().disabled, edits: { ...box.cfd.edits } };
  key("cfd:path_max_low_cfd_dis").attrs.oninput({ target: { value: "10" } });   // back to the robot's: nothing pending
  out.typedBack = { disabled: sav().disabled, edits: { ...box.cfd.edits } };

  // an edit keeps the same Save button, now on
  const first = sav();
  edit("area_max_low_cfd_dis", 30);
  out.edit = { same: sav() === first, text: first.textContent, disabled: first.disabled, resetHidden: key("cfd:reset").hidden };

  // shorter only: asked without the danger style; Cancel sends nothing
  yes = false;
  await first.attrs.onclick();
  out.cancel = { asked: asked.at(-1).slice(0, 2), puts: calls.filter((c) => c[0] === "PUT").length,
                 edits: { ...box.cfd.edits } };

  // a longer limit too: warned; the save says what the page showed
  yes = true;
  edit("path_max_low_cfd_dis", 20);
  answer = (m, body) => ({ ok: false, error: "the robot kept different values for area_max_low_cfd_dis", rollback_ok: true,
                           after: { ...SETTINGS }, rejected: { ...SETTINGS, ...body.changes } });
  await sav().attrs.onclick();
  const put = calls.filter((c) => c[0] === "PUT").at(-1);
  out.save = { asked: asked.at(-1).slice(0, 2), warned: /longer limit/i.test(asked.at(-1)[2]), body: put[2],
               toast: toasts.at(-1) };
  // the rolled-back save: the card's robot values are the restored ones (not the rejected read); the edits stay
  // for another try, as Map Studio keeps them after a failed save
  out.after = { robot: { ...box.cfd.d.settings }, edits: { ...box.cfd.edits }, disabled: sav().disabled };

  // Reset drops the edits and the boxes show the robot's values
  key("cfd:reset").attrs.onclick();
  out.shown = { area: key("cfd:area_max_low_cfd_dis").attrs.value, path: key("cfd:path_max_low_cfd_dis").attrs.value };
  out.reset = { edits: { ...box.cfd.edits }, disabled: sav().disabled, resetHidden: key("cfd:reset").hidden };
  process.stdout.write(JSON.stringify(out));
})();
