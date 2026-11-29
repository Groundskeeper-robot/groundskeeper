// Map Studio's plan editor (web/studio.js planPickRule, planEditor) and the panel's confirm dialog (web/app.js
// confirmDialog), run against stand-ins for the DOM. Run by tests/test_plan_editor_js.py. Synthetic rows only.
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const read = (f) => fs.readFileSync(path.join(__dirname, "..", "web", f), "utf8");
const slice = (src, from, to) => {
  const at = src.indexOf(from), end = src.indexOf(to, at);
  if (at < 0 || end < 0) throw new Error(`${from} not found`);
  return src.slice(at, end);
};

// -- the editor: which rows are switched off, and the one-line reasons shown -----------------------------------------
const tree = (tag, attrs, ...kids) => ({ tag, attrs: attrs || {}, kids: kids.flat(Infinity).filter((k) => k) });
const ed = {
  h: tree, tip: () => null, hoverShape() {}, renderStudioPanel() {},
  btn: (label, onclick, cls, extra = {}) => tree("button", { class: cls, ...extra }, label),
  AREA_HEADS: [[3, "Lawn mower"], [1, "Snow blower"], [2, "Blower"], [4, "Smart Cover"]],
};
vm.createContext(ed);
vm.runInContext(`${slice(read("studio.js"), "const SNOW_HEAD", "\nfunction plansTab(")}
this.planPickRule = planPickRule; this.planEditor = planEditor;`, ed);
const find = (n, test) => (n && typeof n === "object" && test(n) ? [n] : [])
  .concat(...((n && n.kids) || []).map((k) => find(k, test)));
const text = (n) => (typeof n === "string" ? n : (n.kids || []).map(text).join(""));

const PL = {
  areas: [{ id: 11, name: "Back lawn", labels: [3] }, { id: 12, name: "Drive", labels: [1] },
          { id: 13, name: "Side strip", labels: [] }, { id: 14, name: "Patio", labels: null }],
  sidewalks: [{ id: 40, name: "Front walk", labels: [1], head_type: 1 }],
  plans: [], blocked: null,
};
function view(ids, pl = PL) {
  const out = ed.planEditor({ ...pl, edit: { id: null, name: "Test", areaIds: ids } });
  const boxes = find(out, (x) => x.tag === "input" && x.attrs.type === "checkbox");
  const why = find(out, (x) => x.tag === "p" && /\bplan(why|warn)\b/.test(x.attrs.class || "")).map(text);
  const send = find(out, (x) => x.attrs && x.attrs["data-key"] === "plan:send")[0];
  const tags = find(out, (x) => /\bheadtag\b/.test(x.attrs.class || "")).map(text);
  return { off: boxes.filter((b) => b.attrs.disabled).map((b) => b.attrs["data-key"]), why, send: !send.attrs.disabled,
           sendLabel: text(send), sidewalkHead: find(out, (x) => x.tag === "p" && text(x).startsWith("Sidewalks")).length,
           tags };
}
const out = {
  rule: ed.planPickRule(PL, [40]).areaWhy,
  nothing: view([]),
  walk: view([40]),
  mow: view([11]),
  snow: view([12, 40]),
  both: view([11, 40]),                                        // a plan made elsewhere: neither row is locked in
  noWalks: view([11], { ...PL, sidewalks: [] }),
};

// -- the confirm dialog ---------------------------------------------------------------------------------------------
class El {
  constructor(tag) { this.tagName = tag.toUpperCase(); this.attrs = {}; this.kids = []; this.parent = null; this.on = {}; }
  setAttribute(k, v) { this.attrs[k] = v; }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener(e, f) { this.on[e] = f; }
  append(...kids) { for (const k of kids) { k.parent = this; this.kids.push(k); } }
  remove() { if (this.parent) this.parent.kids.splice(this.parent.kids.indexOf(this), 1); this.parent = null; }
  get isConnected() { let n = this; while (n.parent) n = n.parent; return n === doc.body; }
  focus() { doc.activeElement = this; }
  all() { return this.kids.flatMap((c) => (c instanceof El ? [c, ...c.all()] : [])); }
}
const keys = new Set();
const doc = { body: new El("body"), activeElement: null,
              addEventListener: (e, f) => keys.add(f), removeEventListener: (e, f) => keys.delete(f) };
const shell = new El("div"), opener = new El("button");
shell.attrs.class = "shell";
doc.body.append(shell); shell.append(opener);
const byClass = (c) => doc.body.all().find((e) => (e.attrs.class || "").split(" ").includes(c)) || null;
const dlg = {
  document: doc,
  $: (sel) => (sel === ".shell" ? shell : sel === ".imgdialog" ? byClass("imgdialog") : null),
  h: (tag, attrs, ...kids) => {
    const el = new El(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k.startsWith("on")) el.addEventListener(k.slice(2), v); else el.setAttribute(k, String(v));
    }
    for (const k of kids.flat(Infinity)) if (k !== null && k !== undefined && k !== false) el.append(k instanceof El ? k : Object.assign(new El("#text"), { text: String(k) }));
    return el;
  },
};
vm.createContext(dlg);
vm.runInContext(`${slice(read("app.js"), "function confirmDialog(", "\n/* The clipboard API")}
this.confirmDialog = confirmDialog;`, dlg);
const textOf = (el) => (el.text != null ? el.text : el.kids.map(textOf).join(""));
const key = (k) => [...keys].forEach((f) => f({ key: k, preventDefault() {} }));

(async () => {
  opener.focus();
  let p = dlg.confirmDialog({ title: "Send “Snow walk” to the robot?", text: "One sentence.", action: "Send to robot" });
  const box = byClass("confirmbox"), buttons = box.all().filter((e) => e.tagName === "BUTTON");
  out.dialog = {
    role: box.attrs.role, modal: box.attrs["aria-modal"], labelled: box.attrs["aria-labelledby"],
    title: textOf(box.all().find((e) => e.attrs.id === box.attrs["aria-labelledby"])),
    buttons: buttons.map((b) => [textOf(b), b.attrs.class]),
    inert: "inert" in shell.attrs, focus: textOf(doc.activeElement),
  };
  key("Escape");
  out.dialog.esc = await p;
  out.dialog.after = { open: !!byClass("imgdialog"), inert: "inert" in shell.attrs, focusBack: doc.activeElement === opener,
                       keys: keys.size };
  p = dlg.confirmDialog({ title: "Delete “Snow walk”?", text: "Gone.", action: "Delete", danger: true });
  const danger = byClass("confirmbox").all().filter((e) => e.tagName === "BUTTON");
  out.dialog.dangerClass = danger[0].attrs.class;
  danger[0].on.click();
  out.dialog.action = await p;
  p = dlg.confirmDialog({ title: "Again?", action: "Send to robot" });
  const overlay = byClass("imgdialog");
  overlay.on.click({ target: byClass("confirmbox") });          // a click inside the box does nothing
  out.dialog.insideStaysOpen = !!byClass("imgdialog");
  overlay.on.click({ target: overlay });
  out.dialog.outside = await p;
  process.stdout.write(JSON.stringify(out));
})();
