// The slider in web/app.js, the real one, on a small DOM (tests/mini_dom.cjs): a native range input (so the arrow
// keys, Page Up/Down, Home and End move it) with its value shown beside it and given to a screen reader as
// aria-valuetext, both kept up to date as it moves, and the caller's own oninput still run. Run by
// tests/test_slider_js.py. Synthetic values only.
"use strict";
const vm = require("vm");
const { Node, makeDocument, cut } = require("./mini_dom.cjs");

const document = makeDocument();
const box = { document, Node, SVG_NS: "" };
vm.createContext(box);
vm.runInContext(cut("app.js", "function h(tag, attrs", "const num = ")
  + cut("app.js", "function slider(attrs", "/* − value +") + "\nthis.slider = slider;", box);

const seen = [];
const ctl = box.slider({ min: 0, max: 100, step: 1, value: 40, "data-key": "sound:volume", "aria-label": "Volume",
                         oninput: (e) => seen.push(e.target.value) }, (x) => `${x}%`);
const [input, output] = ctl.childNodes;
const out = { input: { tag: input.tagName, ...input.attributes }, output: { tag: output.tagName, text: output.textContent,
              hidden: output.getAttribute("aria-hidden") } };
// What the browser does when a key moves it: the value changes and input fires
input.listeners.input.forEach((fn) => fn({ target: { value: "41", setAttribute: (k, v) => input.setAttribute(k, v) } }));
out.moved = { text: output.textContent, valuetext: input.getAttribute("aria-valuetext"), seen };
process.stdout.write(JSON.stringify(out));
