// A very small DOM for running app.js's own DOM helpers (h, fill, fillAround, keepFocus, liveRegion, announce) in Node:
// elements and text nodes with parents and siblings, attributes, dataset, focus, and the two selectors keepFocus asks
// for ("[data-key]" and its list of focusable tags). Each node counts how often it was put into a parent (`moves`), so
// a test can tell a node left in place from one taken out and put back. Used by fill_around_flow.cjs and
// live_regions_flow.cjs. Nothing here is a real page.
"use strict";
const fs = require("fs");
const path = require("path");

class Node {
  constructor() { this.parentNode = null; this.childNodes = []; this.moves = 0; }
  get firstChild() { return this.childNodes[0] || null; }
  get lastChild() { return this.childNodes[this.childNodes.length - 1] || null; }
  get nextSibling() {
    const p = this.parentNode;
    return p ? p.childNodes[p.childNodes.indexOf(this) + 1] || null : null;
  }
  get isConnected() {
    let n = this;
    while (n.parentNode) n = n.parentNode;
    return n === Node.root;
  }
  _adopt(kids) {
    return kids.map((k) => (typeof k === "string" ? new Text(k) : k)).map((k) => {
      if (k.parentNode) k.remove();
      k.parentNode = this;
      k.moves += 1;
      return k;
    });
  }
  append(...kids) { this.childNodes.push(...this._adopt(kids)); }
  replaceChildren(...kids) {
    for (const k of [...this.childNodes]) k.remove();
    this.append(...kids);
  }
  remove() {
    const p = this.parentNode;
    if (!p) return;
    p.childNodes.splice(p.childNodes.indexOf(this), 1);
    this.parentNode = null;
  }
  before(...kids) {
    const p = this.parentNode, added = p._adopt(kids);
    p.childNodes.splice(p.childNodes.indexOf(this), 0, ...added);
  }
  after(...kids) {
    const p = this.parentNode, added = p._adopt(kids);
    p.childNodes.splice(p.childNodes.indexOf(this) + 1, 0, ...added);
  }
  contains(n) {
    for (let x = n; x; x = x.parentNode) if (x === this) return true;
    return false;
  }
  get textContent() { return this.childNodes.map((k) => k.textContent).join(""); }
  set textContent(t) { this.replaceChildren(...(t === "" || t == null ? [] : [String(t)])); }
}

class Text extends Node {
  constructor(t) { super(); this.data = t; }
  get textContent() { return this.data; }
  set textContent(t) { this.data = String(t); }
}

const FOCUSABLE_TAGS = new Set(["A", "BUTTON", "SUMMARY", "INPUT", "SELECT", "TEXTAREA"]);

class Element extends Node {
  constructor(tag) { super(); this.tagName = tag.toUpperCase(); this.attributes = {}; this.dataset = {}; this.listeners = {}; }
  setAttribute(k, v) {
    this.attributes[k] = String(v);
    if (k.startsWith("data-")) this.dataset[k.slice(5).replace(/-(\w)/g, (_, c) => c.toUpperCase())] = String(v);
  }
  getAttribute(k) { return k in this.attributes ? this.attributes[k] : null; }
  hasAttribute(k) { return k in this.attributes; }
  removeAttribute(k) { delete this.attributes[k]; }
  addEventListener(ev, fn) { (this.listeners[ev] = this.listeners[ev] || []).push(fn); }
  get style() { return { cssText: "" }; }
  focus() { Node.doc.activeElement = this; }
  all() { return this.childNodes.filter((k) => k instanceof Element).flatMap((k) => [k, ...k.all()]); }
  querySelectorAll(sel) {
    if (sel === "[data-key]") return this.all().filter((e) => "key" in e.dataset);
    if (sel.startsWith("a[href]")) return this.all().filter((e) => FOCUSABLE_TAGS.has(e.tagName) || e.attributes.tabindex === "0");
    throw new Error(`mini_dom: no selector ${sel}`);
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
}

function makeDocument() {
  const html = new Element("html"), body = new Element("body");
  html.append(body);
  Node.root = html;
  const doc = { body, documentElement: html, activeElement: body,
                createElement: (t) => new Element(t), createTextNode: (t) => new Text(t),
                createElementNS: (_, t) => new Element(t), querySelectorAll: (s) => html.querySelectorAll(s) };
  Node.doc = doc;
  return doc;
}

// The source of web/<file> from the line starting `from` up to (not including) the one starting `to`.
function cut(file, from, to) {
  const src = fs.readFileSync(path.join(__dirname, "..", "web", file), "utf8");
  const a = src.indexOf(from), b = src.indexOf(to, a + 1);
  if (a < 0 || b < 0) throw new Error(`${from} … ${to} not found in web/${file}`);
  return src.slice(a, b);
}

module.exports = { Node, Text, Element, makeDocument, cut };
