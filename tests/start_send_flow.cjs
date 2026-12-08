// The run confirm (openConfirm, sendConfirmed, closeConfirm, drawConfirm, startAtRow and pickStartPoint in web/ops.js)
// in the panel's one dialog (confirmDialog, here a stand-in that records what it was given): what the dialog says, the
// action off until the checks allow a send, one yes sending once, and nothing taken up after it was pressed.
// Run by tests/test_start_point.py (only when node is installed). Synthetic values only.
"use strict";
const fs = require("fs");
const vm = require("vm");

const src = fs.readFileSync(require("path").join(__dirname, "..", "web", "ops.js"), "utf8");
const cut = (head) => {
  const at = src.indexOf(head), end = src.indexOf("\n}\n", at) + 3;
  if (at < 0 || end < 3) throw new Error(`${head} not found in web/ops.js`);
  return src.slice(at, end);
};

const posts = [];          // every request: {url, body, answer(reply)}
let dialog = null;         // the open dialog: {opts, ctl, answer(yes)}
let closed = 0;            // dialogs the page closed itself (closeConfirm)
const sandbox = {
  ops: { confirm: null },
  GREEN: "g", AMBER: "a", CORAL: "c", dot: () => ({ tag: "i", attrs: {}, kids: [] }),
  document: { activeElement: {} },
  // A plain tree of tags, attributes and children, as tests/emerg_flow.cjs draws the emergency card.
  h: (tag, attrs, ...kids) => ({ tag, attrs: attrs || {}, kids: kids.flat(Infinity).filter((k) => k) }),
  fill: (el, ...kids) => { el.kids = kids.flat(Infinity).filter((k) => k); },
  checkList: () => ({ tag: "ul", attrs: {}, kids: [] }),
  postJSON: (url, body) => new Promise((resolve) => posts.push({ url, body, answer: resolve })),
  lastRunLeftOff: () => Promise.resolve(null),
  confirmDialog: (opts) => new Promise((resolve) => {
    const ctl = { box: { contains: () => true }, action: opts.action === null ? null : { textContent: opts.action, disabled: false },
                  cancel: { focus() {} }, close: (a) => { closed++; resolve(a); } };
    dialog = { opts, ctl, answer: resolve };
    opts.onopen(ctl);
  }),
  // the real one (web/ops.js) is run by tests/send_timeout_flow.cjs; here an answer always comes
  sendWithin: (req, label, report) => req.then(report).catch((e) => sandbox.toast(e.message)),
  reportSend() {}, toasts: [], toast(t) { sandbox.toasts.push(t); }, refreshLive() {},
};
const line = (head) => src.slice(src.indexOf(head), src.indexOf("\n", src.indexOf(head)) + 1);
vm.createContext(sandbox);
vm.runInContext([line("const SAFE_WHILE_SENDING"), line("const sendingBlocks"), cut("function startPct("), cut("function startChoice("), cut("function pickStartPoint("),
  cut("async function previewConfirm("), cut("async function openConfirm("), cut("async function sendConfirmed("),
  cut("function closeConfirm("), cut("function drawConfirm("), cut("function checksBlock("),
  cut("function startAtRow(")].join("\n")
  + "\nObject.assign(this, { openConfirm, closeConfirm, drawConfirm, pickStartPoint, sendingBlocks });", sandbox);

const tick = () => new Promise((r) => setImmediate(r));
const find = (n, test) => (n && test(n) ? [n] : []).concat(...((n && n.kids) || []).map((k) => find(k, test)));
const byKey = (c, k) => find(c.box, (n) => n.attrs && n.attrs["data-key"] === k)[0];
const sends = () => posts.filter((p) => p.url === "/api/control/send");
const previews = () => posts.filter((p) => p.url === "/api/control/preview");
const action = () => ({ label: dialog.ctl.action.textContent, off: !!dialog.ctl.action.disabled });
const OK = { enabled: true, would_send: true, reason: "ok", checks: [] };

(async () => {
  const out = {};
  // A start: the dialog's words, the action first and off until the checks are back.
  const opened = sandbox.openConfirm("start_plan", "Start Mow All", { plan_id: 1 });
  const c = sandbox.ops.confirm;
  out.opened = { title: dialog.opts.title, action: dialog.opts.action, cancel: dialog.opts.cancel,
                 key: dialog.opts.actionKey, body: dialog.opts.body === c.box, ...action() };
  // Part-way from 40%: the checks are asked for exactly that, and the action comes on with what it will send.
  byKey(c, "confirm-part").attrs.onclick();
  byKey(c, "confirm-from").attrs.oninput({ target: { value: "40" } });
  previews().forEach((p) => p.answer(OK));
  await tick();
  out.before = { ...action(), listOff: !!byKey(c, "confirm-from").attrs.disabled,
                 asked: previews().at(-1).body.args };
  // "4.5" is no start point: the action goes off and nothing is asked.
  const asked = previews().length;
  byKey(c, "confirm-from").attrs.oninput({ target: { value: "4.5" } });
  out.typedBad = { off: action().off, previews: previews().length - asked };
  byKey(c, "confirm-from").attrs.oninput({ target: { value: "40" } });
  previews().at(-1).answer(OK);
  await tick();
  // Yes: the dialog is gone at once and one send goes, with what the dialog showed.
  dialog.answer(true);
  await tick();
  out.pressed = { sends: sends().length, open: sandbox.ops.confirm !== null, sending: !!c.sending };
  // Another start point now (a late event from the closed dialog): not taken up, nothing asked.
  const before = posts.length;
  await sandbox.pickStartPoint(c, 45);
  out.pickedLate = { args: c.args, asked: posts.length - before };
  // While it is on its way: no second start (Start is off on Live, and a confirm for it is refused), but Stop, Pause
  // and Return to dock are never held up.
  const shown = dialog;
  await sandbox.openConfirm("start_plan", "Start Mow All", { plan_id: 1 });
  out.whileSending = { pending: sandbox.ops.runSend === c, refused: dialog === shown, asked: posts.length - before,
                       toast: sandbox.toasts.at(-1),
                       blocks: ["start_plan", "resume", "stop", "pause", "cmd_recharge"].map((x) => sandbox.sendingBlocks(x)) };
  sends()[0].answer({ sent: true, confirmed: null });
  await opened;
  out.after = { sends: sends().length, sent: sends()[0].body, closed, pending: sandbox.ops.runSend };

  // A start the checks refuse never has the action on; Cancel sends nothing.
  const refused = sandbox.openConfirm("start_plan", "Start Mow All", { plan_id: 1 });
  previews().at(-1).answer({ enabled: true, would_send: false, reason: "Battery",
                             checks: [{ name: "Battery", ok: false, hard: true }] });
  await tick();
  out.refused = { off: action().off };
  // The override box has a data-key, so the redraw its tick causes hands focus back to it (fill), not to Cancel.
  sandbox.ops.confirm.preview = { enabled: true, would_send: false, reason: "soft",
                                  checks: [{ name: "Grass", ok: false, hard: false }] };
  sandbox.drawConfirm();
  out.overrideKeyed = !!byKey(sandbox.ops.confirm, "confirm-override");
  dialog.answer(false);
  await refused;
  out.cancelled = { sends: sends().length, open: sandbox.ops.confirm !== null };

  // Another command says Send; the page closing the dialog itself (another plan picked) sends nothing.
  const other = sandbox.openConfirm("dock", "Return to dock");
  previews().at(-1).answer(OK);
  await tick();
  out.other = { title: dialog.opts.title, ...action() };
  sandbox.closeConfirm();
  await other;
  out.closedByPage = { sends: sends().length, closed, open: sandbox.ops.confirm !== null };

  // Resume on its way, then Stop sent and answered first: Stop never takes the hold over, so Start and Resume stay
  // held until Resume's own answer is in.
  const held = () => ["start_plan", "resume", "stop"].map((x) => sandbox.sendingBlocks(x));
  const resume = sandbox.openConfirm("resume", "Resume");
  const rc = sandbox.ops.confirm;
  previews().at(-1).answer(OK);
  await tick();
  dialog.answer(true);
  await tick();
  const resumeSend = sends().at(-1);
  const stopping = sandbox.openConfirm("stop", "Stop");
  previews().at(-1).answer(OK);
  await tick();
  dialog.answer(true);
  await tick();
  out.stopSent = { cmds: sends().slice(-2).map((p) => p.body.cmd), pending: sandbox.ops.runSend === rc, held: held() };
  sends().at(-1).answer({ sent: true, confirmed: null });
  await stopping;
  out.stopAnswered = { pending: sandbox.ops.runSend === rc, held: held() };
  resumeSend.answer({ sent: true, confirmed: null });
  await resume;
  out.resumeAnswered = { pending: sandbox.ops.runSend, held: held() };

  // Stop sent with nothing else on its way holds Start and Resume (and the reload) until its own answer.
  const alone = sandbox.openConfirm("stop", "Stop");
  const sc = sandbox.ops.confirm;
  previews().at(-1).answer(OK);
  await tick();
  dialog.answer(true);
  await tick();
  out.stopAlone = { pending: sandbox.ops.runSend === sc, held: held() };
  sends().at(-1).answer({ sent: true, confirmed: null });
  await alone;
  out.stopAloneAnswered = { pending: sandbox.ops.runSend, held: held() };
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
