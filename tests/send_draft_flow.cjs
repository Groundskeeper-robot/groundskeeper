// Map Studio's Save to the robot (sendDraft in web/studio.js): the apply request carries the draft stamp the person
// confirmed, even when an edit queued behind the dialog replaces the draft meanwhile. Run by tests/test_send_draft_js.py.
// Synthetic rows only.
"use strict";
const fs = require("fs");
const vm = require("vm");

const src = fs.readFileSync(require("path").join(__dirname, "..", "web", "studio.js"), "utf8");
const at = src.indexOf("async function sendDraft("), end = src.indexOf("\nfunction lastWriteCard(", at);
if (at < 0 || end < 0) throw new Error("sendDraft not found in web/studio.js");

const draft = (updated, steps) => ({ meta: { updated }, send: { steps } });
const small = { cmd: "save_nogozone", label: "Add a no-go zone" };
const bigStep = { cmd: "save_clean_area", label: "Grow an area by half", big: true };

async function run(steps, midDialog) {
  const sent = [], dialogs = [];
  const box = {
    studio: { draft: draft("stamp-1", steps), busy: false },
    // the second dialog (the big changes) is the one asked after the first closes; either may be where the edit lands
    confirmDialog: async (o) => { dialogs.push(o.title); midDialog(box, dialogs.length); return true; },
    sendJSON: async (method, url, body) => { sent.push({ method, url, body }); return { steps: [] }; },
    draftBase: () => (box.studio.draft ? box.studio.draft.meta.updated : null),
    setMode() {}, selectFeature() {}, toast() {}, onConflict: async () => {}, refreshStudio: async () => {},
  };
  vm.createContext(box);
  vm.runInContext(`${src.slice(at, end)}\nthis.sendDraft = sendDraft;`, box);
  await box.sendDraft();
  return { dialogs: dialogs.length, sent };
}

(async () => {
  const out = {};
  // an edit lands while the first dialog is open: the draft now has a newer stamp and a step nobody confirmed
  const edited = (box, n) => { if (n === 1) box.studio.draft = draft("stamp-2", [small, bigStep]); };
  const a = await run([small], edited);
  out.edited = { dialogs: a.dialogs, bases: a.sent.map((s) => s.body.base), allowBig: a.sent.map((s) => s.body.allow_big) };
  // the big-changes dialog is the second one: an edit landing during it is just as unconfirmed
  const editedSecond = (box, n) => { if (n === 2) box.studio.draft = draft("stamp-2", [small, bigStep]); };
  const b = await run([small, bigStep], editedSecond);
  out.editedSecond = { dialogs: b.dialogs, bases: b.sent.map((s) => s.body.base), allowBig: b.sent.map((s) => s.body.allow_big) };
  // nothing changes: the request carries the stamp as it was
  const c = await run([small, bigStep], () => {});
  out.steady = { bases: c.sent.map((s) => s.body.base), allowBig: c.sent.map((s) => s.body.allow_big), url: c.sent[0].url };
  // the labels sent as confirmed are those of the steps the dialog showed, not of a draft that replaced it
  out.confirmed = { steady: c.sent[0].body.confirmed, edited: a.sent[0].body.confirmed };
  process.stdout.write(JSON.stringify(out));
})();
