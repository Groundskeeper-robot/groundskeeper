// Robot → Settings → Security and Sound (web/robotsettings.js securitySpec, soundSpec, drawFind in the shared
// settingsEditor, web/app.js): Security is read-only, shows unknown as unknown, gives the child lock its reason off a
// Yarbo Mini and says what Sentry Mode on holds; Sound saves through the editor with what the page saw (expect); Find
// my Yarbo plays and stops and says only that it was sent. Run by tests/test_device_settings_js.py. Synthetic values.
"use strict";
const { sandbox, find, text } = require("./editor_sandbox.cjs");

const box = sandbox();
const byKey = (root, k) => find(root, (n) => n.attrs && n.attrs["data-key"] === k)[0];
const row = (ed, k) => find(ed.box, (n) => n.attrs && n.attrs["data-row"] === k)[0];
const shown = (ed, k) => text(find(row(ed, k), (n) => n.tag === "mono")[0]);

(async () => {
  const out = {};

  // Security rows as the server lists them (app/devicesettings.py switch_fields)
  const sec = (sentry, lock, person, more = {}) => ({
    sentry, child_lock: lock, person_detect: person === null ? null : person ? 1 : 0, mini: more.mini ?? false,
    find_blocked: more.find_blocked ?? null, blocked: more.blocked ?? null, answered: more.answered, age_s: more.age_s,
    fields: [
      { key: "sentry", label: "Sentry Mode", help: "Keeps the robot locked.", value: sentry, type: "bool",
        untested: true, why: sentry === null ? "the robot has not reported it" : null },
      { key: "child_lock", label: "Child lock", help: "The robot's own lock of its controls.", value: lock,
        type: "bool", untested: true, why: lock === null ? "the robot has not reported it" : more.mini ? null
          : "on this model the Yarbo app's child lock is a lock in the phone; the robot takes it only on a Yarbo Mini" },
      { key: "person_detect", label: "Person detection", help: "The robot's own person detection.", value: person,
        type: "bool", why: person === null ? "the robot has not reported it"
          : person ? "the panel only switches it on; switch it off in the Yarbo app" : null },
    ] });

  // Security, Sentry on, the child lock not reported, not a Mini
  box.answer = () => Promise.resolve(sec(true, null, true));
  let ed = box.settingsEditor(box.securitySpec());
  await ed.open();
  out.securityOn = { sentry: shown(ed, "sentry"), lock: shown(ed, "child_lock"), person: shown(ed, "person_detect"),
                     lockWhy: text(row(ed, "child_lock")), all: text(ed.box),
                     tip: find(row(ed, "sentry"), (n) => n.tag === "tip").length };

  // Security, nothing reported, a Mini
  box.answer = () => Promise.resolve(sec(null, false, null, { mini: true,
                                         find_blocked: "map writing is switched off (Settings → Safety)" }));
  ed = box.settingsEditor(box.securitySpec());
  await ed.open();
  out.securityUnknown = { sentry: shown(ed, "sentry"), lock: shown(ed, "child_lock"), person: shown(ed, "person_detect"),
                          lockWhy: text(row(ed, "child_lock")), all: text(ed.box) };

  // The robot did not answer (asleep): what it last reported, and how long ago, not an error
  box.answer = () => Promise.resolve(sec(false, false, true, { mini: true, answered: false, age_s: 300,
                                         find_blocked: "map writing is switched off (Settings → Safety)" }));
  ed = box.settingsEditor(box.securitySpec());
  await ed.open();
  out.quiet = { all: text(ed.box), src: find(ed.box, (n) => n.tag === "state")[0].attrs.kind };
  box.answer = () => Promise.resolve({ answered: false, age_s: null, fields: [], blocked: null });
  ed = box.settingsEditor(box.soundSpec());
  await ed.open();
  out.quietNone = text(ed.box);

  // Switching: Sentry Mode on asks with the danger confirm and says what is not known; person detection on with the
  // plain one; both at once with the danger one. What goes out carries confirm: true either way (the server asks).
  const saves = [];
  for (const [label, edits] of [["sentryOn", { sentry: true }], ["sentryOff", { sentry: false }],
                                ["person", { person_detect: true }], ["both", { sentry: true, person_detect: true }]]) {
    const was = edits.sentry === false;
    box.calls.length = 0;
    box.answer = (method) => Promise.resolve(method === "GET" ? sec(was, false, false, { mini: true }) : { ok: true });
    ed = box.settingsEditor(box.securitySpec());
    await ed.open();
    for (const [k, v] of Object.entries(edits)) byKey(ed.box, `security:${k}`).attrs.onchange(v);
    await byKey(ed.box, "security:save").attrs.onclick();
    const asked = box.asked.at(-1);
    saves.push([label, { title: asked.title, danger: asked.danger, text: asked.text,
                         put: box.calls.find((c) => c[0] === "PUT") }]);
  }
  out.saves = Object.fromEntries(saves);

  // The geo-fence alert: off, so it may be switched on with the plain confirm; on, read-only with where to switch it off
  box.calls.length = 0;
  const fenceRow = (v) => ({ key: "enable_elec_fence", label: "Geo-fence alert", help: "h", value: v, type: "bool",
                             why: v ? "the panel only switches it on; switch it off in the Yarbo app" : null });
  box.answer = (method) => Promise.resolve(method === "GET" ? { fields: [fenceRow(false)], blocked: null }
    : { ok: true, fields: [fenceRow(true)] });
  ed = box.settingsEditor(box.fenceSpec());
  await ed.open();
  byKey(ed.box, "fence:enable_elec_fence").attrs.onchange(true);
  await byKey(ed.box, "fence:save").attrs.onclick();
  out.fence = { asked: box.asked.at(-1), put: box.calls.find((c) => c[0] === "PUT"), after: text(ed.box) };
  box.answer = () => Promise.resolve({ fields: [fenceRow(false)], blocked: "the robot must be on its charger" });
  ed = box.settingsEditor(box.fenceSpec());
  await ed.open();
  out.fenceDocked = text(ed.box);

  // No-charging periods: read only, one row per period, empty and not-read states
  box.answer = () => Promise.resolve({ answered: true, periods: [
    { id: 1, start: "22:00", end: "06:00", next_day: true, enabled: true, utc_offset_min: 600 },
    { id: 2, start: "12:00", end: "14:00", next_day: false, enabled: null, utc_offset_min: 600 }] });
  ed = box.settingsEditor(box.chargingSpec());
  await ed.open();
  out.charging = { all: text(ed.box), save: byKey(ed.box, "charging:save").disabled, n: ed.d.rows.length };
  box.answer = () => Promise.resolve({ answered: true, periods: [] });
  ed = box.settingsEditor(box.chargingSpec());
  await ed.open();
  out.chargingNone = text(ed.box);
  box.answer = () => Promise.resolve({ answered: false, periods: null });
  ed = box.settingsEditor(box.chargingSpec());
  await ed.open();
  out.chargingUnread = text(ed.box);
  box.answer = () => Promise.resolve({ answered: false, periods: [] });       // asleep; at the last read, none
  ed = box.settingsEditor(box.chargingSpec());
  await ed.open();
  out.chargingQuietNone = text(ed.box);
  box.answer = () => Promise.resolve({ answered: true, periods: [
    { id: 3, start: "01:00", end: "02:00", next_day: false, enabled: true, utc_offset_min: null }] });
  ed = box.settingsEditor(box.chargingSpec());
  await ed.open();
  out.chargingNoOffset = text(ed.box);

  // A save that failed with person detection in it: the rest put back, person detection named as left on
  box.answer = (method) => Promise.resolve(method === "GET" ? sec(false, false, false, { mini: true })
    : { ok: false, error: "the robot kept sentry mode off", rollback_ok: true, kept_on: ["person_detect"] });
  ed = box.settingsEditor(box.securitySpec());
  await ed.open();
  byKey(ed.box, "security:sentry").attrs.onchange(true);
  byKey(ed.box, "security:person_detect").attrs.onchange(true);
  await byKey(ed.box, "security:save").attrs.onclick();
  out.keptOn = text(ed.box);

  // Find my Yarbo waits on the Security read: off while it loads, and off with the reason when it fails
  box.rset.find = { box: null, read: null, error: null, blocked: null, sent: null, busy: false };
  let card = box.drawFind();
  out.findLoading = { text: text(card), play: byKey(card, "find:play").disabled,
                      stop: byKey(card, "find:stop").disabled };
  box.answer = () => Promise.reject(new Error("no answer from the panel"));
  ed = box.settingsEditor(box.securitySpec());
  await ed.open();
  card = box.drawFind();
  out.findFailed = { text: text(card), play: byKey(card, "find:play").disabled, stop: byKey(card, "find:stop").disabled,
                     retry: typeof (find(card, (n) => n.tag === "state")[0] || { attrs: {} }).attrs.retry };
  box.answer = () => Promise.resolve(sec(false, false, false, { mini: true }));
  ed = box.settingsEditor(box.securitySpec());
  await ed.open();
  card = box.drawFind();
  out.findRead = { play: byKey(card, "find:play").disabled, text: text(card) };

  // Find my Yarbo: blocked says why and offers nothing; then it plays and stops
  box.rset.find.blocked = "map writing is switched off (Settings → Safety)";
  card = box.drawFind();
  out.findBlocked = { text: text(card), play: byKey(card, "find:play").disabled, stop: byKey(card, "find:stop").disabled };
  box.rset.find.blocked = null;
  box.answer = (method, body) => Promise.resolve({ sent: true, play: body.play, at: 1700000000 });
  card = box.drawFind();
  // While the send is on its way the pressed button stays focusable (aria-disabled), and a second press sends nothing
  let answer;
  box.answer = (method, body) => new Promise((res) => {
    answer = () => res({ sent: true, play: body.play, at: 1700000000 });
  });
  const going = byKey(card, "find:play").attrs.onclick();
  const during = byKey(box.rset.find.box, "find:play");
  out.findBusy = { disabled: during.disabled, aria: during.attrs["aria-disabled"] };
  await byKey(box.rset.find.box, "find:stop").attrs.onclick();
  out.findBusy.posts = box.calls.filter((c) => c[0] === "POST").length;
  answer();
  await going;
  box.calls.length = 0;
  box.answer = (method, body) => Promise.resolve({ sent: true, play: body.play, at: 1700000000 });
  await byKey(card, "find:play").attrs.onclick();
  await byKey(box.rset.find.box, "find:stop").attrs.onclick();
  out.find = { calls: box.calls.filter((c) => c[0] === "POST"), text: text(box.rset.find.box),
               same: box.rset.find.box === card };

  // Sound: volume and voice changed, saved with what the page saw
  const FIELDS = [
    { key: "enable_sound", label: "Sound", help: "h", value: true, why: null, type: "bool" },
    { key: "volume", label: "Volume", help: null, value: 40, why: null, type: "number", min: 0, max: 100, step: 1,
      unit: "%", untested: true },
    { key: "voice_locale", label: "Voice", help: "h", value: "en_amanda", why: null, type: "choice",
      options: [["en", "English"], ["en_amanda", "English (Amanda)"], ["japanese", "Japanese"]] },
  ];
  box.calls.length = 0;
  box.answer = (method, body) => Promise.resolve(method === "GET" ? { fields: FIELDS, blocked: null }
    : { ok: true, fields: FIELDS.map((f) => ({ ...f, value: body.changes[f.key] ?? f.value })) });
  ed = box.settingsEditor(box.soundSpec());
  await ed.open();
  const vol = byKey(ed.box, "sound:volume");
  out.volume = { tag: vol.tag, min: vol.attrs.min, max: vol.attrs.max, step: vol.attrs.step, value: vol.attrs.value,
                 label: vol.attrs["aria-label"], shown: vol.attrs.shown,
                 help: text(row(ed, "volume")).replace(/^Volume/, "").split("Untested")[0] };
  vol.attrs.oninput({ target: { value: "55" } });             // dragging: staged in place, the card not redrawn
  out.volume.dragged = { edits: { ...ed.edits }, same: byKey(ed.box, "sound:volume") === vol };
  vol.attrs.onchange({ target: { value: "60" } });
  byKey(ed.box, "sound:voice_locale:japanese").attrs.onclick();
  await byKey(ed.box, "sound:save").attrs.onclick();
  out.sound = { asked: box.asked.at(-1), put: box.calls.find((c) => c[0] === "PUT"), edits: ed.edits,
                text: text(ed.box) };
  // Changing periods (ADR 0029): off with the reason while blocked; each change asks in words, then posts with expect
  const two = [{ id: 1, start: "22:00", end: "06:00", next_day: true, enabled: true, utc_offset_min: -300 },
               { id: 2, start: "12:00", end: "14:00", next_day: false, enabled: false, utc_offset_min: -300 }];
  box.answer = () => Promise.resolve({ answered: true, periods: two, blocked: "the robot is not on its charger",
                                       offset: "-5:00", untested: true });
  box.rset.eds = {};
  ed = box.settingsEditor(box.chargingSpec());
  await ed.open();
  let pc = box.drawPeriods();
  out.periodsBlocked = { text: text(pc), add: byKey(pc, "period:new").disabled,
                         del: byKey(pc, "period:delete:1").disabled };
  box.answer = (method, body) => Promise.resolve(method === "GET"
    ? { answered: true, periods: two, blocked: null, offset: "-5:00", untested: true }
    : { ok: true, periods: two });
  ed = box.settingsEditor(box.chargingSpec());
  await ed.open();
  box.rset.eds = { charging: ed };
  pc = box.drawPeriods();
  box.calls.length = 0;
  await byKey(pc, "period:switch:1").attrs.onclick();
  out.periodSwitch = { asked: box.asked.at(-1), post: box.calls.find((c) => c[0] === "POST") };
  pc = box.drawPeriods();
  byKey(pc, "period:new").attrs.onclick();
  pc = box.drawPeriods();
  byKey(pc, "period:start").attrs.oninput({ target: { value: "13:00" } });
  byKey(pc, "period:end").attrs.oninput({ target: { value: "15:00" } });
  box.calls.length = 0;
  await byKey(pc, "period:add:new").attrs.onclick();
  out.periodAdd = { asked: box.asked.at(-1), post: box.calls.find((c) => c[0] === "POST"), text: text(box.drawPeriods()) };
  box.answer = (method) => Promise.resolve(method === "GET"
    ? { answered: true, periods: two, blocked: null, offset: "-5:00", untested: true }
    : { ok: false, error: "the robot lists 22:00 to 07:00, on, instead", rollback_ok: true, periods: two });
  pc = box.drawPeriods();
  await byKey(pc, "period:delete:2").attrs.onclick();
  out.periodFailed = text(box.drawPeriods());
  // The result is said by the card's own live region, the same node across redraws (fillAround)
  const live = box.rset.periods.live;
  box.drawPeriods();
  out.periodLive = { role: live.attrs.role, kept: box.kept.at(-1) === live && box.kept.at(-2) === live,
                     text: text(live) };
  // A switched-off period changed stays off, and the confirm says so
  box.answer = (method) => Promise.resolve(method === "GET"
    ? { answered: true, periods: two, blocked: null, offset: "-5:00", untested: true } : { ok: true, periods: two });
  pc = box.drawPeriods();
  byKey(pc, "period:edit:2").attrs.onclick();
  pc = box.drawPeriods();
  byKey(pc, "period:start").attrs.oninput({ target: { value: "11:00" } });
  await byKey(pc, "period:change:2").attrs.onclick();
  out.periodChangeOff = box.asked.at(-1).text;
  // A lost answer (no status) or a server error may come after the send: not "Not saved"
  for (const [label, err] of [["lost", Object.assign(new Error("Failed to fetch"), {})],
                              ["server", Object.assign(new Error("Internal Server Error"), { status: 500 })],
                              ["refused", Object.assign(new Error("Not on its charger"), { status: 409 })]]) {
    box.answer = (method) => (method === "GET"
      ? Promise.resolve({ answered: true, periods: two, blocked: null, offset: "-5:00", untested: true })
      : Promise.reject(err));
    pc = box.drawPeriods();
    await byKey(pc, "period:delete:2").attrs.onclick();
    out[`periodError_${label}`] = text(box.drawPeriods());
  }

  // The section list's line for Charging: a count only from an answered read, never "0" from an unanswered one
  const fs = require("fs"), path = require("path"), vm = require("vm");
  const src = fs.readFileSync(path.join(__dirname, "..", "web", "robotsettings.js"), "utf8");
  const from = src.indexOf("function rsStatus"), to = src.indexOf("function drawRobotSettingsNav");
  Object.assign(box, { AMBER: "amber", GREEN: "green", MUTED: "muted", headNow: () => null });
  vm.runInContext(`${src.slice(from, to)}\nthis.rsStatus = rsStatus;`, box);
  const nav = {};
  for (const [label, answer] of [["unanswered", { answered: false, periods: null }],
                                 ["quietNone", { answered: false, periods: [] }],
                                 ["none", { answered: true, periods: [] }],
                                 ["two", { answered: true, periods: [
                                   { id: 1, start: "22:00", end: "06:00", next_day: true, enabled: true },
                                   { id: 2, start: "12:00", end: "14:00", next_day: false, enabled: false }] }]]) {
    box.answer = () => Promise.resolve(answer);
    ed = box.settingsEditor(box.chargingSpec());
    await ed.open();
    box.rset.eds = { charging: ed };
    nav[label] = box.rsStatus("charging")[1];
  }
  out.chargingNav = nav;
  process.stdout.write(JSON.stringify(out));
})();
