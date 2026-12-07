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

  // Security, Sentry on, the child lock not reported, not a Mini
  box.answer = () => Promise.resolve({ sentry: true, child_lock: null, person_detect: 1, mini: false,
                                       find_blocked: null });
  let ed = box.settingsEditor(box.securitySpec());
  await ed.open();
  out.securityOn = { sentry: shown(ed, "sentry"), lock: shown(ed, "child_lock"), person: shown(ed, "person_detect"),
                     lockWhy: text(row(ed, "child_lock")), all: text(ed.box), save: byKey(ed.box, "security:save").disabled,
                     tip: find(row(ed, "sentry"), (n) => n.tag === "tip").length };

  // Security, nothing reported, a Mini
  box.answer = () => Promise.resolve({ sentry: null, child_lock: false, person_detect: 2, mini: true,
                                       find_blocked: "map writing is switched off (Settings → Safety)" });
  ed = box.settingsEditor(box.securitySpec());
  await ed.open();
  out.securityUnknown = { sentry: shown(ed, "sentry"), lock: shown(ed, "child_lock"), person: shown(ed, "person_detect"),
                          lockWhy: text(row(ed, "child_lock")), all: text(ed.box) };

  // The robot did not answer (asleep): what it last reported, and how long ago, not an error
  box.answer = () => Promise.resolve({ answered: false, age_s: 300, sentry: false, child_lock: false, person_detect: 1,
                                       mini: true, find_blocked: "map writing is switched off (Settings → Safety)" });
  ed = box.settingsEditor(box.securitySpec());
  await ed.open();
  out.quiet = { sentry: shown(ed, "sentry"), all: text(ed.box),
                src: find(ed.box, (n) => n.tag === "state")[0].attrs.kind };
  box.answer = () => Promise.resolve({ answered: false, age_s: null, fields: [], blocked: null });
  ed = box.settingsEditor(box.soundSpec());
  await ed.open();
  out.quietNone = text(ed.box);

  // Find my Yarbo: blocked says why and offers nothing; then it plays and stops
  let card = box.drawFind();
  out.findBlocked = { text: text(card), play: byKey(card, "find:play").disabled, stop: byKey(card, "find:stop").disabled };
  box.rset.find.blocked = null;
  box.answer = (method, body) => Promise.resolve({ sent: true, play: body.play, at: 1700000000 });
  card = box.drawFind();
  await byKey(card, "find:play").attrs.onclick();
  await byKey(box.rset.find.box, "find:stop").attrs.onclick();
  out.find = { calls: box.calls.filter((c) => c[0] === "POST"), text: text(box.rset.find.box),
               same: box.rset.find.box === card };

  // Sound: volume and voice changed, saved with what the page saw
  const FIELDS = [
    { key: "enable_sound", label: "Sound", help: "h", value: true, why: null, type: "bool" },
    { key: "volume", label: "Volume", help: null, value: 40, why: null, type: "number", min: 0, max: 100, step: 1,
      unit: "%" },
    { key: "voice_locale", label: "Voice", help: "h", value: "en_amanda", why: null, type: "choice",
      options: [["en", "English"], ["en_amanda", "English (Amanda)"], ["japanese", "Japanese"]] },
  ];
  box.calls.length = 0;
  box.answer = (method, body) => Promise.resolve(method === "GET" ? { fields: FIELDS, blocked: null }
    : { ok: true, fields: FIELDS.map((f) => ({ ...f, value: body.changes[f.key] ?? f.value })) });
  ed = box.settingsEditor(box.soundSpec());
  await ed.open();
  byKey(ed.box, "sound:volume").attrs.onchange({ target: { value: "60" } });
  byKey(ed.box, "sound:voice_locale:japanese").attrs.onclick();
  await byKey(ed.box, "sound:save").attrs.onclick();
  out.sound = { asked: box.asked.at(-1), put: box.calls.find((c) => c[0] === "PUT"), edits: ed.edits,
                text: text(ed.box) };
  process.stdout.write(JSON.stringify(out));
})();
