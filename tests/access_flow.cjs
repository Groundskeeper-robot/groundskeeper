// Settings → Access (web/settings.js secAccess) against stub helpers: prints, as JSON, the row names it draws with
// sign-in on and with PANEL_AUTH=off, and what the Metrics button saves. Run by tests/test_access_js.py.
"use strict";
const fs = require("fs");
const vm = require("vm");

const el = (tag, attrs, kids) => ({ tag, attrs: attrs || {}, kids: kids.flat(9).filter((k) => k != null),
                                    classList: { add(c) { this.added = c; } } });
const text = (n) => (typeof n === "string" ? n : (n.kids || []).map(text).join(""));
const saved = [];
const ctx = vm.createContext({
  h: (tag, attrs, ...kids) => el(tag, attrs, kids), dot: () => null, mono: (t) => t, slink: (a, t) => t,
  when: String, toast() {}, copyToast() {}, confirm: () => true, fetch: async () => ({ ok: true, json: async () => ({}) }),
  putJSON: async (...a) => { saved.push(a); }, $: () => null,
  // app.js's secret field: what it was given, so its Save and Delete can be pressed
  secretField: (name, o) => ({ tag: "secret", attrs: { name, ...o }, kids: [] }), location: {}, console, setInterval() {}, setTimeout() {},
  AMBER: "amber", MUTED: "muted", CORAL: "coral", GREEN: "green", document: { addEventListener() {}, getElementById: () => null }, window: { matchMedia: () => ({ addEventListener() {} }), addEventListener() {} },
});
vm.runInContext(fs.readFileSync(process.argv[2], "utf8") + "\n;globalThis.secAccess = secAccess;", ctx);

const names = (cards) => cards.flatMap((c) => c.kids.flat(9)).filter((n) => n && n.attrs && n.attrs.class === "srow")
  .map((r) => text(r.kids[0].kids[0]));
const out = {};
for (const [label, access] of [["off", { disabled: true }], ["on", { tokens: [] }]]) {
  const cards = ctx.secAccess({ access, st: { metrics_enabled: false } });
  out[label] = names(cards);
}
out.failed = names(ctx.secAccess({ access: null, st: {} }));                      // the fetch failed
out.empty = names(ctx.secAccess({ access: { tokens: [], people: [] }, st: {} }));   // it worked, nobody signed in
const cards = ctx.secAccess({ access: { disabled: true }, st: { metrics_enabled: true } });
const btn = cards.flatMap((c) => c.kids.flat(9)).flatMap((r) => (r && r.kids ? r.kids.flat(9) : []))
  .flatMap((n) => (n && n.kids ? n.kids.flat(9) : [])).find((n) => n && n.tag === "button");
out.button = btn ? text(btn) : null;
// OIDC on: the client secret's row (#313), as the server describes it (set from the environment)
const secretOf = (f) => ctx.secAccess({ access: { tokens: [], people: [], oidc: { name: "Authentik" } },
                                        st: { integrations: f ? { oidc: { client_secret: f } } : {} } })
  .flatMap((c) => c.kids.flat(9)).filter((n) => n && n.attrs && n.attrs.class === "srow")
  .map((r) => ({ name: text(r.kids[0].kids[0]), field: r.kids[1].kids.find((k) => k.tag === "secret") }))
  .find((r) => r.name === "Client secret");
const fromEnv = secretOf({ source: "env", env_name: "OIDC_CLIENT_SECRET", set: true, env_set: true });
const fromHere = secretOf({ source: "setting", env_name: "OIDC_CLIENT_SECRET", set: true, env_set: true });
out.oidc = { set: fromEnv.field.attrs.set, key: fromEnv.field.attrs.key, name: fromEnv.field.attrs.name,
             older: secretOf(null) || null };
(async () => {
  if (btn) await btn.attrs.onclick().catch(() => {});
  for (const act of [() => fromEnv.field.attrs.onsave("s3cret"), () => fromEnv.field.attrs.ondelete(),
                     () => fromHere.field.attrs.ondelete()]) await act().catch(() => {});
  out.saved = saved;
  console.log(JSON.stringify(out));
})();
