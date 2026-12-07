// Settings' old section addresses (web/settings.js renderSettings and SECTION_MOVED) against stub helpers: prints, as
// JSON, the address each hash ends on and the section drawn. #settings/robot (the Yarbo sign-in, now Yarbo account)
// is rewritten to #settings/account; #settings/account opens directly. Run by tests/test_settings_moved_js.py.
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const node = () => ({ open: true, textContent: "", kids: [] });
const panel = node(), fold = node();
const replaced = [];
const ctx = vm.createContext({
  h: () => node(), fill() {}, fold: () => node(), stateLine: () => node(), toast() {}, dot: () => null,
  $: (sel) => (sel === "#p-settings" ? panel : sel === ".settings" ? node() : sel === ".sfold" ? fold : null),
  history: { replaceState: (s, t, url) => replaced.push(url) },
  state: { view: "settings" }, console, setInterval() {}, setTimeout() {},
  MUTED: "muted", AMBER: "amber", CORAL: "coral", GREEN: "green",
  document: { addEventListener() {}, getElementById: () => null },
  window: { matchMedia: () => ({ matches: false, addEventListener() {} }), addEventListener() {} },
});
vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "web", "settings.js"), "utf8"), ctx);
// The data and the drawing are stubbed: what is checked is which section renderSettings settles on.
const drawn = [];
vm.runInContext(`
  settingsData = async () => ({});
  drawSettingsNav = () => {};
  drawSettings = () => { drawn.push([setUI.section, SECTION_BODY[setUI.section] === secAccount]); };
  this.renderSettings = renderSettings;`, Object.assign(ctx, { drawn }));

(async () => {
  const out = {};
  for (const hash of ["robot", "account"]) {
    replaced.length = 0;
    drawn.length = 0;
    vm.runInContext('setUI.section = "panel";', ctx);           // another section was open before
    await ctx.renderSettings(hash);
    out[hash] = { replaced: [...replaced], drawn: drawn.map((d) => [...d]) };
  }
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
