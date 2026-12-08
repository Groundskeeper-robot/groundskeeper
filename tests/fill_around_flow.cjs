// fillAround in web/app.js, the real one (with h, fill and keepFocus around it) on a small DOM (tests/mini_dom.cjs):
// the node it keeps (a live region) goes in once and is never taken out again; only the children before and after it
// are replaced, in order, nulls dropped and arrays flattened; what the kept node holds is left alone; and keyboard
// focus on a redrawn control comes back by its data-key. Run by tests/test_fill_around_js.py. Synthetic nodes only.
"use strict";
const vm = require("vm");
const { Node, makeDocument, cut } = require("./mini_dom.cjs");

const document = makeDocument();
const box = { document, Node, SVG_NS: "http://www.w3.org/2000/svg" };
vm.createContext(box);
vm.runInContext(cut("app.js", "function h(tag, attrs", "const num = ")
  + "\nthis.h = h; this.fill = fill; this.fillAround = fillAround;", box);
const { h, fill, fillAround } = box;

const names = (el) => el.childNodes.map((k) => (k.tagName ? `${k.tagName.toLowerCase()}:${k.textContent}` : `#${k.data}`));
const out = {};

// The first draw: the kept node is not in the box yet, so it goes in between the two groups.
const el = h("div");
document.body.append(el);
const live = h("div", { class: "live" });
fillAround(el, live, [h("p", null, "head"), null, false, [h("p", null, "lead")]], [h("p", null, "row 1")]);
out.first = { kids: names(el), liveIn: live.parentNode === el, liveMoves: live.moves };

// What the region holds is filled through its own fill, and survives the redraws around it.
fill(live, h("p", null, "Saved."));
const said = live.firstChild;

// Redraws: new children before and after, more or fewer than before, nested arrays; the region never moves.
fillAround(el, live, [h("p", null, "head 2")], [[h("p", null, "row A"), [h("p", null, "row B")]], undefined, "text"]);
out.second = { kids: names(el), liveMoves: live.moves, sameSaid: live.firstChild === said };
fillAround(el, live, [], []);
out.empty = { kids: names(el), liveMoves: live.moves };
fillAround(el, live, h("p", null, "only before"), null);
out.single = { kids: names(el), liveMoves: live.moves, liveText: live.textContent };

// Focus on a control that the redraw replaces comes back to the new one with the same data-key.
const old = h("button", { "data-key": "card:save" }, "Save");
fillAround(el, live, [h("p", null, "head")], [old]);
old.focus();
fillAround(el, live, [h("p", null, "head")], [h("button", { "data-key": "card:save" }, "Save 2 changes")]);
const now = document.activeElement;
out.focus = { tag: now.tagName, key: now.dataset.key, text: now.textContent, isNew: now !== old,
              inBox: el.contains(now), liveMoves: live.moves };

// Focus inside the kept region itself stays where it is: the region was never taken out.
const inner = h("button", { "data-key": "card:dismiss" }, "Dismiss");
fill(live, inner);
inner.focus();
fillAround(el, live, [h("p", null, "head 3")], [h("p", null, "row")]);
out.focusInLive = { same: document.activeElement === inner, liveMoves: live.moves };

// A box the region was taken out of (another page drew over it) gets it put back: the plain fill path.
live.remove();
fillAround(el, live, [h("p", null, "back")], []);
out.putBack = { kids: names(el), liveIn: live.parentNode === el };

process.stdout.write(JSON.stringify(out));
