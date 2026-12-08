// A run command the panel never answers (#339 review): sendWithin in web/ops.js, with the real emergencyTap,
// pendingStartTap and sendConfirmed around it, on a synthetic clock and a server that answers only when told. After
// SEND_WAIT_MS the page stops holding (the button, Start, the pending card) and says the command may have been sent,
// never that it was not; an answer that comes later is still shown. Run by tests/test_send_timeout_js.py. Synthetic
// values only.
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
vm.runInContext([cut("const SAFE_WHILE_SENDING", "\n"), cut("const SEND_WAIT_MS", "\n"),
  cut("const mayHaveBeenSent", ";\n"), cut("function sendWithin("), cut("const ARM_MIN_GAP_MS", "\n"),
  cut("const armedText", "\n"), cut("async function emergencyTap("), cut("function reportSend("),
  cut("const PENDING = ", "\n"), cut("async function pendingStartTap("), cut("async function sendConfirmed(")].join("")
  + "\nObject.assign(this, { emergencyTap, pendingStartTap, sendConfirmed, SEND_WAIT_MS });", sandbox);

const flush = () => new Promise((r) => setImmediate(r));
const pass = async (ms) => {               // the clock moves on; timers that are due run
  now += ms;
  for (const t of timers.filter((x) => x.at <= now)) { sandbox.clearTimeout(t.id); t.f(); }
  await flush();
};
const track = (p) => { const s = { done: false }; p.then(() => { s.done = true; }); return s; };

(async () => {
  const out = { wait: sandbox.SEND_WAIT_MS };

  // The emergency card: armed, then the second tap sends; the server never answers in time
  await sandbox.emergencyTap("resume", "Resume");
  now += 700;
  let t = track(sandbox.emergencyTap("resume", "Resume"));
  await flush();
  out.emergHeld = { sending: sandbox.ops.sending, done: t.done, toasts: toasts.splice(0) };
  await pass(sandbox.SEND_WAIT_MS - 1000);
  out.emergBefore = { sending: sandbox.ops.sending, done: t.done };
  await pass(1000);
  out.emergAfter = { sending: sandbox.ops.sending, done: t.done, toasts: toasts.splice(0) };
  posts.at(-1).resolve({ sent: true, confirmed: true, confirm: "the robot is mowing" });     // late
  await flush();
  out.emergLate = { toasts: toasts.splice(0), sending: sandbox.ops.sending };

  // Answered in time: no "may have been sent", and its wait is cleared
  await pass(5000);
  await sandbox.emergencyTap("stop", "Stop");
  now += 700;
  t = track(sandbox.emergencyTap("stop", "Stop"));
  await flush();
  posts.at(-1).resolve({ sent: false, refused: "control is off" });
  await flush();
  // waits: send waits still set (the arming's own 4 s timer is not one)
  out.inTime = { done: t.done, toasts: toasts.splice(0), waits: timers.filter((x) => x.at - now > 5000).length };

  // A scheduled run's Start it, never answered
  await pass(5000);
  const plan = { plan: "Front lawn" };
  await sandbox.pendingStartTap(plan);
  now += 700;
  t = track(sandbox.pendingStartTap(plan));
  await flush();
  out.pendingHeld = sandbox.ops.sending;
  await pass(sandbox.SEND_WAIT_MS);
  out.pendingAfter = { sending: sandbox.ops.sending, done: t.done, toasts: toasts.splice(0) };

  // A confirmed Start from the dialog, never answered: the hold on Start is lifted
  const c = { cmd: "start_plan", label: "Start Front lawn", args: { plan_id: 1 }, override: false };
  t = track(sandbox.sendConfirmed(c, true));
  await flush();
  out.confirmHeld = sandbox.ops.runSend === c;
  await pass(sandbox.SEND_WAIT_MS);
  out.confirmAfter = { held: sandbox.ops.runSend !== null, done: t.done, toasts: toasts.splice(0) };
  posts.at(-1).reject(new Error("Network error"));                                           // late, and failed
  await flush();
  out.confirmLate = toasts.splice(0);
  process.stdout.write(JSON.stringify(out));
})();
