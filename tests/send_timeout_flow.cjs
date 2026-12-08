// A run command the panel never answers (#339 review): sendWithin in web/ops.js, with the real emergencyTap,
// pendingStartTap and sendConfirmed around it, on a synthetic clock and a server that answers only when told. After
// SEND_WAIT_MS the page says the command may have been sent, never that it was not, and keeps holding it (the button,
// Start it, the confirm's hold on Start) until the answer comes, so it can't be sent twice; Stop still goes while it
// is held. Run by tests/test_send_timeout_js.py. Synthetic values only.
"use strict";
const fs = require("fs");
const vm = require("vm");

const src = fs.readFileSync(require("path").join(__dirname, "..", "web", "ops.js"), "utf8");
const cut = (head, stop = "\n}\n") => {
  const at = src.indexOf(head), end = src.indexOf(stop, at) + stop.length;
  if (at < 0 || end < stop.length) throw new Error(`${head} not found in web/ops.js`);
  return src.slice(at, end);
};

let now = 1000000, nextId = 1;
const timers = [], toasts = [], posts = [];
const sandbox = {
  ops: { arm: null, sending: null, runSend: null, confirm: null, watch: null },
  Date: { now: () => now },
  document: { activeElement: null },
  setTimeout(f, ms) { const id = nextId++; timers.push({ id, f, at: now + ms }); return id; },
  clearTimeout(id) { const i = timers.findIndex((t) => t.id === id); if (i >= 0) timers.splice(i, 1); },
  toast: (t) => toasts.push(t), announce() {}, refreshLive() {}, redrawPending() {},
  // Each request waits until the test answers it (or never does).
  postJSON: (url, body) => new Promise((resolve, reject) => posts.push({ url, body, resolve, reject })),
};
vm.createContext(sandbox);
vm.runInContext([cut("const SAFE_WHILE_SENDING", "\n"), cut("const sendingBlocks", "\n"), cut("const SEND_WAIT_MS", "\n"),
  cut("const mayHaveBeenSent", ";\n"), cut("function sendWithin("), cut("const ARM_MIN_GAP_MS", "\n"),
  cut("const armedText", "\n"), cut("async function emergencyTap("), cut("function reportSend("),
  cut("const PENDING = ", "\n"), cut("const pendingHeld", "\n"), cut("async function pendingStartTap("),
  cut("async function sendConfirmed(")].join("")
  + "\nObject.assign(this, { emergencyTap, pendingStartTap, sendConfirmed, pendingHeld, sendingBlocks, SEND_WAIT_MS });",
  sandbox);

const flush = () => new Promise((r) => setImmediate(r));
const pass = async (ms) => {               // the clock moves on; timers that are due run
  now += ms;
  for (const t of timers.filter((x) => x.at <= now)) { sandbox.clearTimeout(t.id); t.f(); }
  await flush();
};
const track = (p) => { const s = { done: false }; p.then(() => { s.done = true; }); return s; };
const twoTaps = async (cmd, label) => {    // arm, then the second tap sends
  await sandbox.emergencyTap(cmd, label);
  now += 700;
  const t = track(sandbox.emergencyTap(cmd, label));
  await flush();
  return t;
};

(async () => {
  const out = { wait: sandbox.SEND_WAIT_MS };

  // The emergency card's Resume; the server does not answer for a long time
  let t = await twoTaps("resume", "Resume");
  const resume = posts.at(-1);
  out.emergHeld = { sending: sandbox.ops.sending, done: t.done, toasts: toasts.splice(0) };
  await pass(sandbox.SEND_WAIT_MS - 1000);
  out.emergBefore = { sending: sandbox.ops.sending, done: t.done };
  await pass(1000);
  out.emergAfter = { sending: sandbox.ops.sending, done: t.done, toasts: toasts.splice(0) };
  // Resume tapped again while it is held: nothing goes
  const before = posts.length;
  await sandbox.emergencyTap("resume", "Resume"); now += 700; await sandbox.emergencyTap("resume", "Resume");
  out.emergAgain = posts.length - before;
  // Stop still goes while Resume is held, and its answer does not lift Resume's hold
  const st = await twoTaps("stop", "Stop");
  out.stopWhileHeld = { sent: posts.length - before, cmd: posts.at(-1).body.cmd };
  posts.at(-1).resolve({ sent: true, confirmed: true, confirm: "the robot stopped" });
  await flush();
  out.stopAnswered = { done: st.done, sending: sandbox.ops.sending, toasts: toasts.splice(0) };
  await pass(60000);
  out.emergStill = { sending: sandbox.ops.sending, done: t.done };
  resume.resolve({ sent: true, confirmed: true, confirm: "the robot is mowing" });     // late
  await flush();
  out.emergLate = { toasts: toasts.splice(0), sending: sandbox.ops.sending, done: t.done };

  // Answered in time: no "may have been sent", and its wait is cleared
  await pass(5000);
  t = await twoTaps("stop", "Stop");
  posts.at(-1).resolve({ sent: false, refused: "control is off" });
  await flush();
  // waits: send waits still set (the arming's own 4 s timer is not one)
  out.inTime = { done: t.done, toasts: toasts.splice(0), waits: timers.filter((x) => x.at - now > 5000).length };

  // A scheduled run's Start it, not answered for a long time
  await pass(5000);
  const plan = { plan: "Front lawn" };
  await sandbox.pendingStartTap(plan);
  now += 700;
  t = track(sandbox.pendingStartTap(plan));
  await flush();
  const pending = posts.at(-1);
  out.pendingHeld = sandbox.ops.sending;
  await pass(sandbox.SEND_WAIT_MS);
  out.pendingAfter = { sending: sandbox.ops.sending, held: sandbox.pendingHeld(), done: t.done,
                       toasts: toasts.splice(0) };
  const stopP = await twoTaps("stop", "Stop");
  out.stopWhilePending = posts.at(-1).body.cmd;
  posts.at(-1).resolve({ sent: true, confirmed: true, confirm: "the robot stopped" });
  await flush();
  out.stopPendingAnswered = { done: stopP.done, sending: sandbox.ops.sending };
  toasts.splice(0);
  pending.resolve({ sent: false, refused: "the robot is not docked" });
  await flush();
  out.pendingLate = { sending: sandbox.ops.sending, held: sandbox.pendingHeld(), done: t.done,
                      toasts: toasts.splice(0) };

  // A confirmed Start from the dialog, not answered for a long time: Start stays off until it is
  const c = { cmd: "start_plan", label: "Start Front lawn", args: { plan_id: 1 }, override: false };
  t = track(sandbox.sendConfirmed(c, true));
  await flush();
  const start = posts.at(-1);
  out.confirmHeld = sandbox.ops.runSend === c;
  await pass(sandbox.SEND_WAIT_MS);
  out.confirmAfter = { held: sandbox.ops.runSend === c, done: t.done, toasts: toasts.splice(0),
                       blocks: ["start_plan", "resume", "stop"].map((x) => sandbox.sendingBlocks(x)),
                       startIt: sandbox.pendingHeld() };
  const s = { cmd: "stop", label: "Stop", args: {}, override: false };
  const ts = track(sandbox.sendConfirmed(s, true));
  await flush();
  out.confirmStop = posts.at(-1).body.cmd;
  posts.at(-1).resolve({ sent: true, confirmed: true, confirm: "the robot stopped" });
  await flush();
  out.confirmStopAnswered = { done: ts.done, held: sandbox.ops.runSend === c };
  toasts.splice(0);
  start.reject(new Error("Network error"));                                             // late, and failed
  await flush();
  out.confirmLate = { toasts: toasts.splice(0), held: sandbox.ops.runSend !== null, done: t.done,
                      blocks: sandbox.sendingBlocks("start_plan") };
  process.stdout.write(JSON.stringify(out));
})();
