// The toolkit's helpers (web/app.js, ADR 0020) against a small fake DOM: tabs and their keys, the secret field's
// states, a field's label and help wiring, the stepper's limits, the bar, the fold, and the day and date words.
// Prints the results as JSON. Run by tests/test_toolkit_js.py (only when node is installed). Synthetic values only.
"use strict";
const fs = require("fs");
const vm = require("vm");

class El {
  constructor(tag) {
    this.tagName = tag.toUpperCase(); this.attrs = {}; this.children = []; this.parent = null; this.on = {};
    this.style = {}; this.text = null; this.value = "";
  }
  get dataset() { return { key: this.attrs["data-key"] }; }
  get id() { return this.attrs.id || ""; }
  set id(v) { this.attrs.id = v; }
  get disabled() { return "disabled" in this.attrs; }
  set disabled(v) { if (v) this.attrs.disabled = ""; else delete this.attrs.disabled; }
  get isConnected() { for (let n = this; n; n = n.parent) if (n === doc.body) return true; return false; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return this.attrs[k] ?? null; }
  removeAttribute(k) { delete this.attrs[k]; }
  hasAttribute(k) { return k in this.attrs; }
  get textContent() { return this.text ?? this.children.map((c) => c.textContent).join(""); }
  set textContent(v) { this.children = []; this.text = String(v); }
  addEventListener(e, f) { this.on[e] = f; }
  append(...kids) {
    for (const n of kids) {
      if (n.parent) n.parent.children.splice(n.parent.children.indexOf(n), 1);
      n.parent = this; this.children.push(n);
    }
  }
  replaceChildren(...kids) {
    for (const c of this.children) {
      c.parent = null;
      if (doc.activeElement && c.contains(doc.activeElement)) doc.activeElement = doc.body;
    }
    this.children = []; this.append(...kids);
  }
  contains(n) { for (; n; n = n.parent) if (n === this) return true; return false; }
  focus() { doc.activeElement = this; }
  all() { return this.children.flatMap((c) => [c, ...c.all()]); }
  matches(sel) {
    return sel.split(",").some((part) => {
      const m = part.trim().match(/^([a-z]*)(?:\[([\w-]+)(?:=(?:'([^']*)'|"([^"]*)"))?\])?$/);
      if (!m || (m[1] && m[1].toUpperCase() !== this.tagName)) return false;
      if (!m[2]) return true;
      return m[2] in this.attrs && (m[3] ?? m[4] ?? this.attrs[m[2]]) === this.attrs[m[2]];
    });
  }
  querySelectorAll(sel) { return this.all().filter((e) => e.matches(sel)); }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
}
const doc = {
  body: new El("body"), activeElement: null,
  createElement: (t) => new El(t), createElementNS: (_, t) => new El(t),
  createTextNode: (t) => Object.assign(new El("#text"), { text: String(t) }),
  querySelectorAll: (sel) => doc.body.querySelectorAll(sel),
};
doc.activeElement = doc.body;

let confirmAnswer = true;
const sandbox = {
  document: doc, Node: El, SVG_NS: "svg", Promise, Date, Object, Array, JSON, Math, String, Number, Error,
  confirmDialog: async () => confirmAnswer,
  headName: (t) => ({ 1: "Snow Blower", 3: "Mower" }[t] || "unknown head"),
};
vm.createContext(sandbox);
const app = fs.readFileSync(process.argv[2], "utf8");
const cut = (from, to) => {
  const a = app.indexOf(from), b = app.indexOf(to, a);
  if (a < 0 || b < 0) throw new Error(`app.js no longer has ${from} … ${to}`);
  return app.slice(a, b);
};
vm.runInContext([
  cut("function h(tag", "/** replaceChildren"),
  cut("/** replaceChildren", "const num ="),
  cut("const num =", "const dur ="),
  cut("function btn(", "/* ------------------------------------------------------------------ map */"),
  "this.api = { fill, tabs, secretField, field, stepper, unitField, slider, fold, note, tag, headTag, bar, day, date, stateLine };",
].join("\n"), sandbox);
const T = sandbox.api;

const out = {};
const settle = async () => { for (let i = 0; i < 20; i++) await new Promise((r) => setImmediate(r)); };
const byKey = (root, key) => root.querySelectorAll("[data-key]").find((e) => e.attrs["data-key"] === key);
const here = () => doc.activeElement.attrs["data-key"] ?? doc.activeElement.tagName;
const keydown = (el, key) => el.on.keydown({ key, currentTarget: el, preventDefault() {} });
const classOf = (root, cls) => root.all().filter((e) => (e.attrs.class || "").split(" ").includes(cls));

(async () => {
  // Tabs: the arrow keys wrap, Home and End jump, and focus follows to the new tab after the page redraws.
  const host = new El("div"); doc.body.append(host);
  const items = [{ id: "a", label: "Alpha" }, { id: "b", label: "Beta", count: 2 }, { id: "c", label: "Gamma" }];
  let current = "a"; const picks = [];
  const draw = () => T.fill(host, T.tabs(items, current, (id) => { picks.push(id); current = id; draw(); }, "Pages"));
  draw();
  const list = host.children[0];
  out.tablist = [list.attrs.role, list.attrs["aria-label"],
                 list.children.map((t) => [t.attrs.role, t.attrs["aria-selected"], t.attrs.tabindex])];
  out.count = classOf(host, "count").map((e) => e.textContent);
  byKey(host, "tab-a").focus(); keydown(byKey(host, "tab-a"), "ArrowLeft");
  out.left = [current, here()];
  keydown(byKey(host, "tab-c"), "ArrowRight");
  out.wrap = [current, here()];
  keydown(byKey(host, "tab-a"), "End");
  out.end = [current, here(), byKey(host, "tab-c").attrs["aria-selected"], byKey(host, "tab-a").attrs.tabindex];
  keydown(byKey(host, "tab-c"), "Home");
  keydown(byKey(host, "tab-a"), "Tab");                        // not ours: nothing moves
  out.picks = picks;

  // Secret field: Not set → Add… → an empty save is refused → saved → masked → a failed replace keeps the box →
  // Delete asks first → Not set again.
  const saved = [], deleted = [];
  let fail = null;
  const box = T.secretField("Home Assistant token", {
    onsave: async (v) => { if (fail) throw new Error(fail); saved.push(v); }, ondelete: async () => { deleted.push(1); },
    key: "ha", add: "Add token…" });
  doc.body.append(box);
  const view = () => [classOf(box, "mask").map((e) => e.textContent)[0] ?? null,
                      box.querySelectorAll("[data-key]").map((e) => e.attrs["data-key"]),
                      classOf(box, "fld-err").map((e) => e.textContent)[0] ?? null];
  out.secretUnset = [...view(), byKey(box, "ha-edit").textContent];
  byKey(box, "ha-edit").on.click();
  const input = byKey(box, "ha-input");
  out.secretEditing = [...view(), input.attrs.type, input.attrs.autocomplete, here()];
  byKey(box, "ha-save").on.click(); await settle();
  out.secretEmpty = view();
  input.value = "  abc123  ";
  byKey(box, "ha-save").on.click(); await settle();
  out.secretSaved = [...view(), saved, here()];
  byKey(box, "ha-edit").on.click();
  byKey(box, "ha-input").value = "zzz"; fail = "The server refused it.";
  byKey(box, "ha-save").on.click(); await settle();
  out.secretFailed = [...view(), classOf(box, "src").map((e) => e.textContent)[0], here(), byKey(box, "ha-input").value];
  byKey(box, "ha-cancel").focus(); byKey(box, "ha-cancel").on.click();
  out.secretCancel = [...view(), here()];
  confirmAnswer = false; await byKey(box, "ha-delete").on.click(); await settle();
  out.secretKept = [view()[0], deleted.length];
  const okDelete = deleted.length; let delFail = true;
  const failing = T.secretField("Key B", { set: true, key: "kb", onsave: async () => {},
    ondelete: async () => { if (delFail) throw new Error("Not deleted."); } });
  doc.body.append(failing);
  confirmAnswer = true; await byKey(failing, "kb-delete").on.click(); await settle();
  out.secretDeleteFailed = [classOf(failing, "fld-err").map((e) => e.textContent)[0], here()];
  confirmAnswer = true; await byKey(box, "ha-delete").on.click(); await settle();
  out.secretDeleted = [view()[0], deleted.length, here()];
  const envOnly = T.secretField("Key", { set: true, source: "From KEY in the container.", onsave: async () => {} });
  out.secretNoDelete = [envOnly.querySelectorAll("[data-key]").map((e) => e.attrs["data-key"]),
                        classOf(envOnly, "src").map((e) => e.textContent)];
  // An unset one says where one would come from; open starts with the box open and ontoggle reports each change.
  const secretOpened = [];
  const hinted = T.secretField("Key C", { key: "kc", hint: "From KC in the environment, when set.", open: true,
    onsave: async () => {}, ontoggle: (o) => secretOpened.push(o) });
  doc.body.append(hinted);
  out.secretOpen = [hinted.querySelectorAll("[data-key]").map((e) => e.attrs["data-key"]),
                    classOf(hinted, "src").map((e) => e.textContent)];
  byKey(hinted, "kc-cancel").on.click();
  out.secretHint = [classOf(hinted, "src").map((e) => e.textContent), secretOpened.slice()];
  byKey(hinted, "kc-edit").on.click(); byKey(hinted, "kc-input").value = "v";
  byKey(hinted, "kc-save").on.click(); await settle();
  out.secretToggles = secretOpened;
  // onsave usually redraws the page: by then the field must already say it is closed; a refusal opens it again.
  let openNow = null, seenInSave = null, refuse = true;
  const redrawn = T.secretField("Key D", { key: "kd", ontoggle: (o) => { openNow = o; },
    onsave: async () => { seenInSave = openNow; if (refuse) throw new Error("No."); } });
  doc.body.append(redrawn);
  byKey(redrawn, "kd-edit").on.click(); byKey(redrawn, "kd-input").value = "v";
  byKey(redrawn, "kd-save").on.click(); await settle();
  out.secretRefusedOpen = [seenInSave, openNow];
  refuse = false; byKey(redrawn, "kd-save").on.click(); await settle();
  out.secretSavedClosed = [seenInSave, openNow];

  // Field: the label names one input with for=, help and error are tied to it; a stepper is a labelled group.
  const one = T.field("Height", T.unitField({ value: 30, "data-key": "h" }, "cm"), { help: "From the ground." });
  const inp = one.querySelector("input"), lab = one.querySelector("label"), help = classOf(one, "shelp")[0];
  out.fieldOne = [lab.attrs.for === inp.id, inp.attrs["aria-describedby"] === help.attrs.id, help.textContent,
                  "aria-invalid" in inp.attrs];
  const bad = T.field("Name", sandbox.document.createElement("input"), { error: "Give it a name.", help: "unused" });
  const binp = bad.querySelector("input"), err = classOf(bad, "fld-err")[0];
  out.fieldError = [binp.attrs["aria-invalid"], binp.attrs["aria-describedby"] === err.attrs.id, err.attrs.role,
                    classOf(bad, "shelp").length];
  const grp = T.field("Passes", T.stepper(2, { min: 1, max: 3, label: "passes" }), { tip: "How many times." });
  const step = classOf(grp, "stepper")[0], glab = grp.querySelector("span");
  out.fieldGroup = [step.attrs.role, step.attrs["aria-labelledby"] === glab.attrs.id, classOf(grp, "tip").length,
                    grp.querySelectorAll("label").length];

  // Stepper: clamps to its limits and disables the button at a limit.
  const changes = [];
  const st = T.stepper(2, { min: 1, max: 3, show: (v) => `${v}×`, onchange: (v) => changes.push(v), label: "passes" });
  const [dn, val, up] = st.children;
  up.on.click(); up.on.click();
  out.stepper = [val.textContent, up.disabled, dn.disabled, changes, dn.attrs["aria-label"]];

  // Bar, fold, note, tag.
  const b = T.bar(3, 4, { label: "Blade wear", kind: "warn" });
  const meter = b.querySelector("div[role='meter']") || b.all().find((e) => e.attrs.role === "meter");
  out.bar = [b.attrs.class, meter.attrs["aria-valuenow"], meter.attrs["aria-valuetext"], meter.children[0].style.cssText];
  const toggles = [];
  const f = T.fold({ summary: "Older", count: 4, ontoggle: (o) => toggles.push(o) }, "body");
  f.open = false; f.on.toggle({ target: f });                   // the event a browser sends for the initial state
  f.open = true; f.on.toggle({ target: f });
  out.fold = [f.attrs.class, "open" in f.attrs, classOf(f, "n")[0].textContent, toggles];
  const keyed = T.fold({ summary: "Checks", key: "ready-checks" }, "body");
  out.foldKey = keyed.all().filter((e) => e.attrs["data-key"]).map((e) => [e.tagName, e.attrs["data-key"]]);
  out.note = [T.note("bad", "Lost").attrs.role, T.note("info", "Hi").attrs.role ?? null];
  out.tags = [T.tag("New", "info").attrs.class, T.headTag(1).attrs.class, T.headTag(1).textContent];
  out.stale = T.stateLine("stale", "12 min ago").children.map((c) => c.tagName);

  // Day and date words.
  const now = new Date(); now.setHours(12, 0, 0, 0);
  const ts = (d) => Math.floor(d.getTime() / 1000);
  const yesterday = new Date(now); yesterday.setDate(now.getDate() - 1);
  const old = new Date(now); old.setFullYear(now.getFullYear() - 2);
  // The year as this locale writes it (a Buddhist year, Arabic digits), not getFullYear()'s.
  const year = (d) => new Intl.DateTimeFormat([], { year: "numeric" }).format(d);
  out.day = [T.day(ts(now)), T.day(ts(yesterday)), T.day(ts(old)).includes(year(old)), T.day(0)];
  out.date = [T.date(ts(now)).includes(year(now)), T.date(null)];
  process.stdout.write(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
