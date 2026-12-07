// Robot → Health → Snow blower preferences (web/app.js snowPrefsCard): the switch the robot stores the other way
// round, read-only rows, what Send asks and sends (expect, confirm), Cancel, and the card after a save.
// Run by tests/test_snow_prefs_card_js.py. Synthetic values only.
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const src = fs.readFileSync(path.join(__dirname, "..", "web", "app.js"), "utf8");
const a = src.indexOf("const prefs = {"), b = src.indexOf("\n/* -----", a);
if (a < 0 || b < 0) throw new Error("the preferences card was not found in web/app.js");
const calls = [], toasts = [], asked = [];
let answer = null, yes = true;
const flat = (kids) => kids.flat(Infinity).filter((k) => k !== null && k !== undefined && k !== false);
const box = {
  h: (tag, attrs, ...kids) => ({ tag, attrs: attrs || {}, kids: flat(kids) }),
  fill: (el, ...kids) => { el.kids = flat(kids); },
  btn: (label, onclick, cls, extra = {}) => ({ tag: "button", attrs: { class: cls, onclick, ...extra }, kids: [label] }),
  cardHead: (t) => ({ tag: "head", attrs: {}, kids: [t] }),
  stateLine: (kind, text, retry) => ({ tag: "state", attrs: { kind, retry }, kids: [text] }),
  tip: (text) => ({ tag: "tip", attrs: { text }, kids: [] }),
  num: (v) => String(v), toast: (t) => toasts.push(t),
  switchCtl: (name, on, onchange, key) => ({ tag: "switch", attrs: { "data-key": key, on, onchange }, kids: [] }),
  stepper: (value, o) => ({ tag: "stepper", attrs: { "data-key": o.key, value, ...o }, kids: [] }),
  confirmDialog: (o) => { asked.push(o); return Promise.resolve(yes); },
  document: { activeElement: null },                               // no focus in the card: drawPrefs leaves focus alone
  getJSON: (url) => { calls.push(["GET", url]); return answer("GET"); },
  putJSON: (url, body) => { calls.push(["PUT", url, body]); return Promise.resolve(answer("PUT", body)); },
};
vm.createContext(box);
vm.runInContext(`${src.slice(a, b)}\nthis.prefs = prefs; this.snowPrefsCard = snowPrefsCard;`, box);
const find = (n, test) => (n && typeof n === "object" && test(n) ? [n] : [])
  .concat(...((n && n.kids) || []).map((k) => find(k, test)));
const key = (k) => find(box.prefs.box, (n) => n.attrs && n.attrs["data-key"] === k)[0];
const text = (n) => (typeof n === "string" ? n : ((n && n.kids) || []).map(text).join(""));
const tick = () => new Promise((r) => setTimeout(r, 0));
const FIELDS = [
  { key: "plan_roller_stop", label: "Auger in work plan", help: "h", type: "bool", invert: true, value: false, why: null },
  { key: "close_roller_battery", label: "Turn off auger at battery", help: "h", type: "int", min: 10, max: 15, unit: "%", value: 12, why: null },
  { key: "stable_roller_current", label: "Snow intake effect", help: "h", type: "choice",
    options: [[30, "30"], [35, "35"], [40, "40"], [45, "45"], [50, "50"], [55, "55"]], value: 40.0, why: null },
  { key: "anti_freeze_ctl", label: "Auger anti-freeze", help: "h", type: "bool", confirm: true, value: false, why: null },
  { key: "docking_station_clean_times", label: "Dock clearing passes", help: "h", type: "choice",
    options: [[0, "0"], [1, "1"], [2, "2"]], value: 0, why: null },
  { key: "docking_station_snow_throw_dir", label: "Dock snow throw direction", help: "h", type: "choice",
    options: [[10, "Left"], [105, "Front"], [200, "Right"]], value: 105, why: "used only when dock clearing passes is above 0" },
];
const send = () => key("prefs:send");

(async () => {
  const out = {};
  answer = () => Promise.resolve({ fields: FIELDS.map((f) => ({ ...f })), blocked: null });
  box.snowPrefsCard();
  await tick();
  out.start = { send: text(send()), disabled: send().attrs.disabled, reset: !!key("prefs:reset"),
                augerSwitchOn: key("prefs:plan_roller_stop").attrs.on,           // stored false = the switch on
                stepper: [key("prefs:stable_roller_current").attrs.min, key("prefs:stable_roller_current").attrs.max,
                          key("prefs:stable_roller_current").attrs.step],
                readOnlyRow: !key("prefs:docking_station_snow_throw_dir:105"),
                throwText: text(box.prefs.box).includes("Front") };

  // switching the "Auger in work plan" switch off stores true
  key("prefs:plan_roller_stop").attrs.onchange(false);
  out.inverted = { edits: { ...box.prefs.edits }, send: text(send()), disabled: send().attrs.disabled };
  key("prefs:plan_roller_stop").attrs.onchange(true);                           // back to the robot's: nothing pending
  out.back = { edits: { ...box.prefs.edits }, disabled: send().attrs.disabled };

  // Cancel sends nothing and keeps the edit
  key("prefs:close_roller_battery").attrs.onchange(14);
  yes = false;
  await send().attrs.onclick();
  out.cancel = { puts: calls.filter((c) => c[0] === "PUT").length, edits: { ...box.prefs.edits },
                 danger: asked.at(-1).danger, items: asked.at(-1).items };

  // anti-freeze on: the danger dialog, and the request carries confirm and what the page showed
  key("prefs:anti_freeze_ctl").attrs.onchange(true);
  yes = true;
  const now = (over, why = {}) => FIELDS.map((f) => ({ ...f, ...(f.key in over ? { value: over[f.key] } : {}),
                                                       ...(f.key in why ? { why: why[f.key] } : {}) }));
  answer = () => ({ ok: true, before: {}, after: {}, fields: now({ close_roller_battery: 14, anti_freeze_ctl: true }) });
  await send().attrs.onclick();
  const put = calls.filter((c) => c[0] === "PUT").at(-1);
  out.save = { danger: asked.at(-1).danger, warned: /turn by itself/.test(asked.at(-1).text), body: put[2],
               toast: toasts.at(-1), edits: { ...box.prefs.edits },
               shown: key("prefs:close_roller_battery").attrs.value, antiOn: key("prefs:anti_freeze_ctl").attrs.on };

  // a refused save keeps the edit and says why
  key("prefs:close_roller_battery").attrs.onchange(11);
  answer = () => ({ ok: false, error: "the robot kept different values for close_roller_battery", rollback_ok: true,
                    after: {}, fields: now({}) });
  await send().attrs.onclick();
  out.refused = { toast: toasts.at(-1), edits: { ...box.prefs.edits } };

  // a save changes which rows can be edited: the throw direction opens once dock clearing has passes
  key("prefs:close_roller_battery").attrs.onchange(12);
  key("prefs:docking_station_clean_times:1").attrs.onclick();
  answer = () => ({ ok: true, before: {}, after: {},
                    fields: now({ docking_station_clean_times: 1 }, { docking_station_snow_throw_dir: null }) });
  await send().attrs.onclick();
  out.opened = { throwEditable: !!key("prefs:docking_station_snow_throw_dir:105"), edits: { ...box.prefs.edits } };

  // sent, but no read-back: says so (not "Not sent"), reads the robot's settings again, and drops the edit the
  // robot turns out to hold
  key("prefs:close_roller_battery").attrs.onchange(13);
  const mark = calls.length;
  answer = (m) => (m === "PUT" ? { ok: false, unverified: true, error: "sent, but could not read it back (TimeoutError)" }
    : Promise.resolve({ fields: now({ close_roller_battery: 13 }), blocked: null }));
  await send().attrs.onclick();
  out.unverified = { toast: toasts.at(-1), edits: { ...box.prefs.edits }, calls: calls.slice(mark).map((c) => c[0]),
                     shown: key("prefs:close_roller_battery").attrs.value };
  answer = () => Promise.resolve({ fields: now({}), blocked: null });
  box.snowPrefsCard();
  await tick();
  key("prefs:close_roller_battery").attrs.onchange(11);

  // a refusal by the server (409) is "Not sent"; a lost answer says the result is unknown, reads the robot's
  // settings again and never repeats the PUT
  answer = (m) => (m === "PUT" ? Promise.reject(Object.assign(new Error("the robot must be on its charger"), { status: 409 }))
                               : Promise.resolve({ fields: FIELDS.map((f) => ({ ...f })), blocked: null }));
  box.putJSON = (url, body) => { calls.push(["PUT", url, body]); return answer("PUT", body); };
  await send().attrs.onclick();
  out.refused409 = { toast: toasts.at(-1), edits: { ...box.prefs.edits } };
  const before = calls.length;
  answer = (m) => (m === "PUT" ? Promise.reject(new Error("Failed to fetch"))
    : Promise.resolve({ fields: FIELDS.map((f) => ({ ...f, value: f.key === "close_roller_battery" ? 11 : f.value })), blocked: null }));
  await send().attrs.onclick();
  out.refused409.calls = calls.slice(before - 2, before).map((c) => c[0]);
  out.lost = { toast: toasts.at(-1), edits: { ...box.prefs.edits }, calls: calls.slice(before).map((c) => c[0]),
               shown: key("prefs:close_roller_battery").attrs.value };

  // blocked: every row read-only, Send off, the reason shown
  answer = () => Promise.resolve({ fields: FIELDS.map((f) => ({ ...f })), blocked: "the robot must be on its charger" });
  box.snowPrefsCard();
  await tick();
  out.blocked = { controls: find(box.prefs.box, (n) => ["switch", "stepper"].includes(n.tag)).length,
                  disabled: send().attrs.disabled, why: text(box.prefs.box).includes("the robot must be on its charger") };

  // a failed load says so and offers Try again
  answer = () => Promise.reject(new Error("the robot did not answer"));
  box.snowPrefsCard();
  await tick();
  const st = find(box.prefs.box, (n) => n.tag === "state")[0];
  out.error = { kind: st.attrs.kind, text: text(st), retry: typeof st.attrs.retry };
  process.stdout.write(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
