// Robot → Settings → Driving without RTK (web/robotsettings.js cfdSpec in the shared settingsEditor, web/app.js): an
// out-of-range value is refused, an edit keeps the same Save button (a redraw on blur would lose the click) and marks
// its row with what the robot has, a longer limit asks with a warning, the save sends what the warning compared with
// (expect), Cancel sends nothing, and after a rolled-back save the card shows the robot's limits and says so.
// Run by tests/test_cfd_card_js.py. Synthetic values only.
"use strict";
const { sandbox, find, text, tick } = require("./editor_sandbox.cjs");

const box = sandbox();
const FIELDS = [
  { key: "area_max_low_cfd_dis", label: "In-area travel distance", unit: "m", min: 0, max: 100, step: 1, editable: true },
  { key: "path_max_low_cfd_dis", label: "Boundary travel distance", unit: "m", min: 0, max: 100, step: 1, editable: true },
  { key: "enable_advanced_fusion", label: "PPVS (Beta)", type: "bool", editable: false },
];
const SETTINGS = { area_max_low_cfd_dis: 50, path_max_low_cfd_dis: 10, enable_advanced_fusion: true };
let ed = null;
const key = (k) => find(ed.box, (n) => n.attrs && n.attrs["data-key"] === k)[0];
const edit = (k, v) => { const i = key(`cfd:${k}`); i.attrs.onchange({ target: { value: String(v) } }); return i; };
const sav = () => key("cfd:save");
const row = (k) => find(ed.box, (n) => n.attrs && n.attrs["data-row"] === k)[0];
const live = () => find(ed.box, (n) => n.attrs && n.attrs.role === "status")[0];

(async () => {
  const out = {};
  box.answer = () => Promise.resolve({ settings: { ...SETTINGS }, fields: FIELDS, areas: 0, blocked: null });
  ed = box.settingsEditor(box.cfdSpec());
  await ed.open();
  out.start = { text: sav().textContent, disabled: sav().disabled, resetHidden: key("cfd:reset").hidden,
                readOnly: text(row("enable_advanced_fusion")).includes("Read-only"),
                src: text(find(ed.box, (n) => n.attrs && n.attrs.cls === "edsrc")[0]) };

  // out of range: refused, the box shows the robot's value again, nothing pending
  const inp = { target: { value: "150" } };
  key("cfd:area_max_low_cfd_dis").attrs.onchange(inp);
  out.range = { toast: box.toasts.at(-1), value: inp.target.value, edits: { ...ed.edits } };

  // off the row's step (whole metres): 2.25 is refused, typed or on blur, so the dialog never lists a value the
  // server would round; 3 is taken
  key("cfd:area_max_low_cfd_dis").attrs.oninput({ target: { value: "2.25" } });
  const offStep = { target: { value: "2.25" } };
  key("cfd:area_max_low_cfd_dis").attrs.onchange(offStep);
  out.step = { toast: box.toasts.at(-1), value: offStep.target.value, edits: { ...ed.edits } };
  key("cfd:area_max_low_cfd_dis").attrs.oninput({ target: { value: "3" } });
  out.step.whole = { ...ed.edits };
  key("cfd:area_max_low_cfd_dis").attrs.oninput({ target: { value: "50" } });   // back: nothing pending

  // typing a valid value turns Save on before the box loses focus (the first tap after typing counts)
  key("cfd:path_max_low_cfd_dis").attrs.oninput({ target: { value: "12" } });
  out.typing = { disabled: sav().disabled, edits: { ...ed.edits } };
  key("cfd:path_max_low_cfd_dis").attrs.oninput({ target: { value: "10" } });   // back to the robot's: nothing pending
  out.typedBack = { disabled: sav().disabled, edits: { ...ed.edits } };

  // an edit keeps the same Save button, now on, and marks its row with what the robot has
  const first = sav();
  edit("area_max_low_cfd_dis", 30);
  out.edit = { same: sav() === first, text: first.textContent, disabled: first.disabled, resetHidden: key("cfd:reset").hidden,
               marked: text(row("area_max_low_cfd_dis")).includes("changed"),
               has: text(row("area_max_low_cfd_dis")).includes("The robot has 50 m.") };

  // shorter only: asked without the danger style; Cancel sends nothing
  box.yes = false;
  await first.attrs.onclick();
  out.cancel = { asked: [box.asked.at(-1).action, !!box.asked.at(-1).danger],
                 puts: box.calls.filter((c) => c[0] === "PUT").length, edits: { ...ed.edits } };

  // a longer limit too: warned; the save says what the page showed
  box.yes = true;
  edit("path_max_low_cfd_dis", 20);
  box.answer = (m, body) => Promise.resolve({ ok: false, error: "the robot kept different values for area_max_low_cfd_dis",
    rollback_ok: true, after: { ...SETTINGS }, rejected: { ...SETTINGS, ...body.changes } });
  await sav().attrs.onclick();
  const put = box.calls.filter((c) => c[0] === "PUT").at(-1);
  out.save = { asked: [box.asked.at(-1).action, !!box.asked.at(-1).danger], warned: /longer limit/i.test(box.asked.at(-1).text),
               title: box.asked.at(-1).title, body: put[2], result: text(live()) };
  // the rolled-back save: the rows hold the restored values (not the rejected read); the edits stay for another try
  out.after = { robot: Object.fromEntries(ed.d.rows.map((r) => [r.key, r.value])), edits: { ...ed.edits },
                disabled: sav().disabled };

  // Reset drops the edits and the boxes show the robot's values
  key("cfd:reset").attrs.onclick();
  out.shown = { area: key("cfd:area_max_low_cfd_dis").attrs.value, path: key("cfd:path_max_low_cfd_dis").attrs.value };
  out.reset = { edits: { ...ed.edits }, disabled: sav().disabled, resetHidden: key("cfd:reset").hidden, result: text(live()) };

  // a saved change: the result stays in the card
  edit("area_max_low_cfd_dis", 40);
  box.answer = (m) => Promise.resolve(m === "PUT" ? { ok: true, after: { ...SETTINGS, area_max_low_cfd_dis: 40 } }
                                                  : { settings: { ...SETTINGS }, fields: FIELDS, areas: 0, blocked: null });
  await sav().attrs.onclick();
  out.saved = { result: text(live()), edits: { ...ed.edits }, shown: key("cfd:area_max_low_cfd_dis").attrs.value };

  // The live region is filled once per result: redraws that keep the result (the section opened again, which reads
  // the robot and draws twice) do not fill it again, so a screen reader does not repeat it
  const region = live(), said = region.kids[0];
  box.answer = () => Promise.resolve({ settings: { ...SETTINGS, area_max_low_cfd_dis: 40 }, fields: FIELDS, areas: 0, blocked: null });
  await ed.open();
  out.announcedOnce = { region: live() === region, same: region.kids[0] === said, text: text(region) };
  // typing a new value (which updates the card in place, no redraw) empties the region: the old "Saved" is gone
  key("cfd:area_max_low_cfd_dis").attrs.oninput({ target: { value: "41" } });
  out.typedAfterSave = { region: live() === region, text: text(region), result: ed.result };
  // every redraw left that one region in place
  out.liveKept = box.kept.length > 0 && box.kept.every((k) => k === region);

  // The card changed while the dialog was open: nothing is sent, and the card says why (each case)
  const putsNow = () => box.calls.filter((c) => c[0] === "PUT").length;
  const underDialog = async (during) => {
    box.answer = () => Promise.resolve({ settings: { ...SETTINGS, area_max_low_cfd_dis: 40 }, fields: FIELDS, areas: 0, blocked: null });
    ed = box.settingsEditor(box.cfdSpec());
    await ed.open();
    edit("path_max_low_cfd_dis", 5);
    const before = putsNow();
    box.during = during;
    await sav().attrs.onclick();
    box.during = null;
    await tick(); await tick();
    return { puts: putsNow() - before, result: text(live()), edits: { ...ed.edits } };
  };
  // a re-read still on its way when the dialog answers (robotSettingsStatus → open)
  let hold;
  out.readUnder = await underDialog(() => {
    box.answer = () => new Promise((r) => { hold = r; });
    ed.open();
  });
  hold({ settings: { ...SETTINGS, area_max_low_cfd_dis: 40 }, fields: FIELDS, areas: 0, blocked: null });
  // the re-read found the robot already holds the change
  out.heldNow = await underDialog(async () => {
    box.answer = () => Promise.resolve({ settings: { ...SETTINGS, area_max_low_cfd_dis: 40, path_max_low_cfd_dis: 5 },
                                         fields: FIELDS, areas: 0, blocked: null });
    await ed.open();
  });
  // saving was blocked meanwhile
  out.blockedUnder = await underDialog(async () => {
    box.answer = () => Promise.resolve({ settings: { ...SETTINGS, area_max_low_cfd_dis: 40 }, fields: FIELDS, areas: 0,
                                         blocked: "the robot must be on its charger" });
    await ed.open();
  });

  // Any 4xx is the panel refusing before a send: the edits stay and it says nothing was sent
  ed = box.settingsEditor(box.cfdSpec());
  box.answer = () => Promise.resolve({ settings: { ...SETTINGS }, fields: FIELDS, areas: 0, blocked: null });
  await ed.open();
  edit("path_max_low_cfd_dis", 5);
  box.answer = (m) => (m === "PUT" ? Promise.reject(Object.assign(new Error("cross-site request refused"), { status: 403 }))
                                   : Promise.resolve({ settings: { ...SETTINGS }, fields: FIELDS, areas: 0, blocked: null }));
  await sav().attrs.onclick();
  out.forbidden = { result: text(live()), edits: { ...ed.edits } };

  // The old values could not be put back: what came back with the answer is the read from before the put-back (here
  // holding the staged 5), so it is not used. The card reads the robot again; the note stays.
  const notRestored = async (reread) => {
    ed = box.settingsEditor(box.cfdSpec());
    box.answer = () => Promise.resolve({ settings: { ...SETTINGS }, fields: FIELDS, areas: 0, blocked: null });
    await ed.open();
    edit("path_max_low_cfd_dis", 5);
    const gets = box.calls.filter((c) => c[0] === "GET").length;
    box.answer = (m) => (m === "PUT"
      ? Promise.resolve({ ok: false, error: "the robot kept different values for path_max_low_cfd_dis",
                          rollback_ok: false, after: { ...SETTINGS, path_max_low_cfd_dis: 5 } })
      : reread());
    await sav().attrs.onclick();
    return { read: box.calls.filter((c) => c[0] === "GET").length - gets, result: text(live()),
             path: ed.d.rows.find((r) => r.key === "path_max_low_cfd_dis").value, edits: { ...ed.edits },
             readFailed: ed.error };
  };
  // the read again works and finds 7: the card shows 7, and the staged 5 still waits
  out.restoreRead = await notRestored(() => Promise.resolve({ settings: { ...SETTINGS, path_max_low_cfd_dis: 7 },
                                                              fields: FIELDS, areas: 0, blocked: null }));
  // the read again fails: the values from before stay, and the staged 5 is not dropped against them
  out.restoreNoRead = await notRestored(() => Promise.reject(new Error("no answer")));
  process.stdout.write(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
