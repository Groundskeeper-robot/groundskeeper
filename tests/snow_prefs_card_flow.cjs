// Robot → Settings → Snow preferences (web/robotsettings.js snowSpec in the shared settingsEditor, web/app.js): the
// switch the robot stores the other way round, read-only rows, what Save asks and sends (expect, confirm), Cancel,
// what the card says after each kind of save, and its states (blocked, failed load, offline).
// Run by tests/test_snow_prefs_card_js.py. Synthetic values only.
"use strict";
const { sandbox, find, text, tick } = require("./editor_sandbox.cjs");

const box = sandbox();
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
let ed = null;
const key = (k) => find(ed.box, (n) => n.attrs && n.attrs["data-key"] === k)[0];
const save = () => key("prefs:save");
const live = () => text(find(ed.box, (n) => n.attrs && n.attrs.role === "status")[0]);
const puts = () => box.calls.filter((c) => c[0] === "PUT");
const now = (over, why = {}) => FIELDS.map((f) => ({ ...f, ...(f.key in over ? { value: over[f.key] } : {}),
                                                     ...(f.key in why ? { why: why[f.key] } : {}) }));
const fresh = async (blocked = null) => {
  box.answer = () => Promise.resolve({ fields: FIELDS.map((f) => ({ ...f })), blocked });
  ed = box.settingsEditor(box.snowSpec());
  await ed.open();
};

(async () => {
  const out = {};
  await fresh();
  out.start = { save: save().textContent, disabled: save().disabled, resetHidden: key("prefs:reset").hidden,
                augerSwitchOn: key("prefs:plan_roller_stop").attrs.on,           // stored false = the switch on
                stepper: [key("prefs:stable_roller_current").attrs.min, key("prefs:stable_roller_current").attrs.max,
                          key("prefs:stable_roller_current").attrs.step],
                readOnlyRow: !key("prefs:docking_station_snow_throw_dir:105"),
                throwText: text(ed.box).includes("Front") };

  // switching the "Auger in work plan" switch off stores true, and the row says what the robot has
  key("prefs:plan_roller_stop").attrs.onchange(false);
  out.inverted = { edits: { ...ed.edits }, save: save().textContent, disabled: save().disabled,
                   has: text(ed.box).includes("The robot has on.") };
  key("prefs:plan_roller_stop").attrs.onchange(true);                           // back to the robot's: nothing pending
  out.back = { edits: { ...ed.edits }, disabled: save().disabled };

  // Cancel sends nothing and keeps the edit
  key("prefs:close_roller_battery").attrs.onchange(14);
  box.yes = false;
  await save().attrs.onclick();
  const q = box.asked.at(-1);
  out.cancel = { puts: puts().length, edits: { ...ed.edits }, danger: !!q.danger, items: q.items, action: q.action,
                 title: q.title };

  // anti-freeze on: the danger dialog, and the request carries confirm and what the page showed
  key("prefs:anti_freeze_ctl").attrs.onchange(true);
  box.yes = true;
  box.answer = () => Promise.resolve({ ok: true, before: {}, after: {}, fields: now({ close_roller_battery: 14, anti_freeze_ctl: true }) });
  await save().attrs.onclick();
  out.save = { danger: !!box.asked.at(-1).danger, warned: /turn by itself/.test(box.asked.at(-1).text),
               body: puts().at(-1)[2], result: live(), edits: { ...ed.edits },
               shown: key("prefs:close_roller_battery").attrs.value, antiOn: key("prefs:anti_freeze_ctl").attrs.on };

  // a refused save keeps the edit and says why, in the card
  key("prefs:close_roller_battery").attrs.onchange(11);
  box.answer = () => Promise.resolve({ ok: false, error: "the robot kept different values for close_roller_battery",
                                       rollback_ok: true, after: {}, fields: now({ close_roller_battery: 14 }) });
  await save().attrs.onclick();
  out.refused = { result: live(), edits: { ...ed.edits } };

  // the old values could not be put back: says so, with Refresh
  box.answer = () => Promise.resolve({ ok: false, error: "the robot kept different values for close_roller_battery",
                                       rollback_ok: false, after: {}, fields: now({ close_roller_battery: 14 }) });
  await save().attrs.onclick();
  out.notRestored = { result: live(), refresh: !!key("prefs:again") };

  // a save changes which rows can be edited: the throw direction opens once dock clearing has passes
  key("prefs:close_roller_battery").attrs.onchange(14);
  key("prefs:docking_station_clean_times:1").attrs.onclick();
  box.answer = () => Promise.resolve({ ok: true, before: {}, after: {},
    fields: now({ close_roller_battery: 14, docking_station_clean_times: 1 }, { docking_station_snow_throw_dir: null }) });
  await save().attrs.onclick();
  out.opened = { throwEditable: !!key("prefs:docking_station_snow_throw_dir:105"), edits: { ...ed.edits } };

  // sent, but no read-back: says so (not "Not saved"), reads the robot's settings again, and drops the edit the robot
  // turns out to hold
  key("prefs:close_roller_battery").attrs.onchange(13);
  let mark = box.calls.length;
  box.answer = (m) => (m === "PUT" ? Promise.resolve({ ok: false, unverified: true, error: "sent, but could not read it back (TimeoutError)" })
    : Promise.resolve({ fields: now({ close_roller_battery: 13 }), blocked: null }));
  await save().attrs.onclick();
  out.unverified = { result: live(), edits: { ...ed.edits }, calls: box.calls.slice(mark).map((c) => c[0]),
                     shown: key("prefs:close_roller_battery").attrs.value };
  await fresh();
  key("prefs:close_roller_battery").attrs.onchange(11);

  // a refusal by the server (409) is "Nothing was sent" and the card reads again; a lost answer says the result is
  // unknown, reads the robot's settings again and never repeats the PUT
  mark = box.calls.length;
  box.answer = (m) => (m === "PUT" ? Promise.reject(Object.assign(new Error("the robot must be on its charger"), { status: 409 }))
                                   : Promise.resolve({ fields: FIELDS.map((f) => ({ ...f })), blocked: null }));
  await save().attrs.onclick();
  out.refused409 = { result: live(), edits: { ...ed.edits }, calls: box.calls.slice(mark).map((c) => c[0]) };
  mark = box.calls.length;
  box.answer = (m) => (m === "PUT" ? Promise.reject(new Error("Failed to fetch"))
    : Promise.resolve({ fields: FIELDS.map((f) => ({ ...f, value: f.key === "close_roller_battery" ? 11 : f.value })), blocked: null }));
  await save().attrs.onclick();
  out.lost = { result: live(), edits: { ...ed.edits }, calls: box.calls.slice(mark).map((c) => c[0]),
               shown: key("prefs:close_roller_battery").attrs.value };

  // Refresh clears what the last save said and keeps an edit the robot does not hold
  key("prefs:close_roller_battery").attrs.onchange(13);
  box.answer = () => Promise.resolve({ fields: now({ close_roller_battery: 11 }), blocked: null });
  await key("prefs:refresh").attrs.onclick();
  out.refreshed = { result: live(), edits: { ...ed.edits } };

  // blocked: every row read-only, Save off, the reason shown
  await fresh("the robot must be on its charger");
  out.blocked = { controls: find(ed.box, (n) => ["switch", "stepper"].includes(n.tag)).length,
                  disabled: save().disabled, why: text(ed.box).includes("Read-only now: the robot must be on its charger.") };

  // a failed load says so and offers Try again
  box.answer = () => Promise.reject(new Error("the robot did not answer"));
  ed = box.settingsEditor(box.snowSpec());
  await ed.open();
  const st = find(ed.box, (n) => n.tag === "state")[0];
  out.error = { kind: st.attrs.kind, text: text(st), retry: typeof st.attrs.retry };

  // offline after a read: the last values stay, read-only, and nothing can be saved
  await fresh();
  key("prefs:close_roller_battery").attrs.onchange(14);
  box.offline = true;
  box.answer = () => Promise.reject(Object.assign(new Error("no route to the robot"), { status: 409 }));
  await key("prefs:refresh").attrs.onclick();
  out.offline = { note: text(ed.box).includes("The robot is offline."), controls: find(ed.box, (n) => ["switch", "stepper"].includes(n.tag)).length,
                  disabled: save().disabled, why: text(ed.box).includes("Read-only now: the robot is offline."),
                  kept: text(ed.box).includes("14%"), stale: find(ed.box, (n) => n.attrs && n.attrs.cls === "edsrc")[0].attrs.kind };
  process.stdout.write(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
