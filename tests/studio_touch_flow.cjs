// Map Studio by touch (#315): a finger drags a corner, a midpoint (a new corner) or a whole zone as the mouse does; a
// tap on a corner picks it, and the tap's click that follows selects nothing; two fingers leave the map to pinch; the
// nudge panel's Delete removes the picked corners (the right-click's button). And Align's drag-to-slide by a finger
// (web/app.js startAlign). The real handlers from web/studio.js and web/app.js run against a stand-in map whose pixels
// are its degrees. Run by tests/test_studio_touch_js.py. Synthetic shapes only.
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const read = (f) => fs.readFileSync(path.join(__dirname, "..", "web", f), "utf8");
const cut = (src, from, to) => {
  const a = src.indexOf(from), b = src.indexOf(to, a + 1);
  if (a < 0 || b < 0) throw new Error(`${from} not found`);
  return src.slice(a, b);
};

function fakeMap(box) {
  const map = {
    handlers: {}, pans: [], canvas: { style: {} },
    on(ev, fn) { (map.handlers[ev] = map.handlers[ev] || []).push(fn); },
    off(ev, fn) { map.handlers[ev] = (map.handlers[ev] || []).filter((f) => f !== fn); },
    fire(ev, e) { for (const fn of [...(map.handlers[ev] || [])]) fn(e); },
    count: (ev) => (map.handlers[ev] || []).length,
    getLayer: () => true,
    getCanvas: () => map.canvas,
    project: (c) => ({ x: c[0], y: c[1] }),
    dragPan: { disable: () => map.pans.push("off"), enable: () => map.pans.push("on") },
    // The handles as drawStudio draws them: a vertex at each corner, a midpoint on each side.
    handles() {
      const w = box.studio.edit, c = w.coords, n = c.length, out = [];
      c.forEach((p, i) => out.push({ properties: { role: "vertex", idx: i }, geometry: { coordinates: p } }));
      for (let i = 0; i < n - (w.closed ? 0 : 1); i++) {
        const a = c[i], b = c[(i + 1) % n];
        out.push({ properties: { role: "mid", idx: i + 1 }, geometry: { coordinates: [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2] } });
      }
      return out;
    },
    queryRenderedFeatures(at) {
      const [x0, y0, x1, y1] = Array.isArray(at) ? [at[0][0], at[0][1], at[1][0], at[1][1]]
        : [at.x - 3, at.y - 3, at.x + 3, at.y + 3];          // a pointer hits what is drawn under it (a 6 px dot)
      return map.handles().filter((f) => { const [x, y] = f.geometry.coordinates; return x >= x0 && x <= x1 && y >= y0 && y <= y1; });
    },
  };
  return map;
}

// A MapLibre map event at (x, y): a finger count for touch, a button for the mouse.
const ev = (x, y, o = {}) => ({ point: { x, y }, lngLat: { lng: x, lat: y }, prevented: false,
  originalEvent: o.fingers ? { touches: Array.from({ length: o.fingers }, () => ({})) } : { button: o.button || 0, shiftKey: !!o.shift },
  preventDefault() { this.prevented = true; } });

function studioBox(coords, kind = "nogozones", closed = true) {
  const box = {
    state: { view: "studio" },
    studio: { mode: "select", busy: false, pts: new Set(), edit: { kind, id: 7, closed, coords: coords.map((c) => c.slice()) } },
    MOVABLE: new Set(["nogozones", "novisionzones"]),
    edits: [], toasts: [], selected: [], draws: 0,
    draftEdit: (o) => { box.edits.push(JSON.parse(JSON.stringify(o))); return Promise.resolve(true); },
    drawSelection: () => { box.draws++; }, flushNudge: () => {}, toast: (t) => box.toasts.push(t),
    pickFeature: () => null, setStudioTab: () => {}, selectFeature: (s) => box.selected.push(s),
    inRing: (p, ring) => {                     // even-odd, as geo's
      let inside = false;
      for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
        const [xi, yi] = ring[i], [xj, yj] = ring[j];
        if ((yi > p[1]) !== (yj > p[1]) && p[0] < ((xj - xi) * (p[1] - yi)) / (yj - yi) + xi) inside = !inside;
      }
      return inside;
    },
    Date, Math, Set, Number, JSON,
  };
  box.state.map = fakeMap(box);
  vm.createContext(box);
  const src = read("studio.js");
  vm.runInContext(cut(src, "/* The corner and midpoint handles under a point", "/* ------------------------------------------------- picking corners")
    + cut(src, "function clearPicks()", "function pickCornersBox(")
    + "\nObject.assign(this, { onStudioTouchStart, onStudioMouseDown, onStudioClick, onHandleRightClick, deleteCorners });", box);
  return box;
}

const SQUARE = [[0, 0], [100, 0], [100, 100], [0, 100]];
const out = {};

// A finger lands 10 px off a corner (inside TOUCH_PAD), drags it, lifts: one edit with the corner where the finger was.
let b = studioBox(SQUARE);
let down = ev(108, 6, { fingers: 1 });
b.onStudioTouchStart(down);
b.state.map.fire("touchmove", ev(150, 20, { fingers: 1 }));
b.state.map.fire("touchend", ev(150, 20, { fingers: 0 }));
out.dragCorner = { prevented: down.prevented, edits: b.edits, pans: b.state.map.pans,
                   left: ["touchmove", "touchend", "touchcancel"].map((e) => b.state.map.count(e)) };

// A tap on a corner (no movement) picks it, and the click the tap makes next selects nothing.
b = studioBox(SQUARE);
b.onStudioTouchStart(ev(2, 98, { fingers: 1 }));
b.state.map.fire("touchend", ev(2, 98, { fingers: 0 }));
b.onStudioClick(ev(2, 98));
out.tapPicks = { picked: [...b.studio.pts], edits: b.edits.length, selected: b.selected.length };
b.onStudioTouchStart(ev(2, 98, { fingers: 1 }));                  // a second tap drops it again
b.state.map.fire("touchend", ev(2, 98, { fingers: 0 }));
out.tapDrops = [...b.studio.pts];

// A finger on a midpoint adds a corner there and drags it.
b = studioBox(SQUARE);
b.onStudioTouchStart(ev(50, 4, { fingers: 1 }));
b.state.map.fire("touchmove", ev(50, -30, { fingers: 1 }));
b.state.map.fire("touchend", ev(50, -30, { fingers: 0 }));
out.dragMid = b.edits.map((e) => e.coords);

// A short side puts a corner and a midpoint both within a finger's reach: only the nearest one is taken.
const NARROW = [[0, 0], [20, 0], [20, 100], [0, 100]];      // the side 0-1 has its midpoint at (10, 0)
// Nearest is the corner (20, 0): a wobble of a pixel or two moves nothing, and the lift is a tap that picks it.
b = studioBox(NARROW);
b.onStudioTouchStart(ev(17, 2, { fingers: 1 }));
b.state.map.fire("touchmove", ev(18, 3, { fingers: 1 }));
b.state.map.fire("touchend", ev(18, 3, { fingers: 0 }));
out.nearCornerWobble = { edits: b.edits.length, coords: b.studio.edit.coords, picked: [...b.studio.pts] };
// Nearest is the corner, dragged for real: the corner moves, no corner is added.
b = studioBox(NARROW);
b.onStudioTouchStart(ev(17, 2, { fingers: 1 }));
b.state.map.fire("touchmove", ev(40, -20, { fingers: 1 }));
b.state.map.fire("touchend", ev(40, -20, { fingers: 0 }));
out.nearCornerDrag = b.edits.map((e) => e.coords);
// Nearest is the midpoint (10, 0): a wobble adds no corner and moves nothing.
b = studioBox(NARROW);
b.onStudioTouchStart(ev(12, 1, { fingers: 1 }));
const midDown = b.studio.edit.coords.length;
b.state.map.fire("touchmove", ev(13, 2, { fingers: 1 }));
const midWobble = b.studio.edit.coords.length;
b.state.map.fire("touchend", ev(13, 2, { fingers: 0 }));
out.nearMidWobble = { onDown: midDown, onWobble: midWobble, edits: b.edits.length, coords: b.studio.edit.coords,
                      picked: [...b.studio.pts] };
// Nearest is the midpoint, dragged for real: a new corner where the finger is; the corner next to it stays put.
b = studioBox(NARROW);
b.onStudioTouchStart(ev(12, 1, { fingers: 1 }));
b.state.map.fire("touchmove", ev(12, -30, { fingers: 1 }));
b.state.map.fire("touchend", ev(12, -30, { fingers: 0 }));
out.nearMidDrag = b.edits.map((e) => e.coords);

// A finger inside a no-go zone (no handle near) moves the whole zone; a second finger meanwhile is a pinch, ignored.
b = studioBox(SQUARE);
b.onStudioTouchStart(ev(50, 50, { fingers: 1 }));
b.state.map.fire("touchmove", ev(90, 90, { fingers: 2 }));
b.state.map.fire("touchmove", ev(60, 45, { fingers: 1 }));
b.state.map.fire("touchend", ev(60, 45, { fingers: 0 }));
out.dragZone = b.edits.map((e) => e.coords);

// Two fingers to start with: the map pinches; nothing is taken over.
b = studioBox(SQUARE);
down = ev(100, 0, { fingers: 2 });
b.onStudioTouchStart(down);
out.twoFingers = { prevented: down.prevented, pans: b.state.map.pans, moves: b.state.map.count("touchmove") };

// A finger away from the shape (an area: not movable): the map pans as usual.
b = studioBox(SQUARE, "areas");
down = ev(50, 50, { fingers: 1 });
b.onStudioTouchStart(down);
out.areaInside = { prevented: down.prevented, pans: b.state.map.pans };

// The mouse is as before: a left-button drag of a corner; a pointer 10 px off a corner is a miss.
b = studioBox(SQUARE);
b.onStudioMouseDown(ev(100, 100), "mouse");
b.state.map.fire("mousemove", ev(120, 130));
b.state.map.fire("mouseup", ev(120, 130));
out.mouse = b.edits.map((e) => e.coords);
b = studioBox(SQUARE, "areas");
down = ev(108, 6);
b.onStudioMouseDown(down, "mouse");
out.mouseMiss = { prevented: down.prevented, moves: b.state.map.count("mousemove") };

// Delete: the picked corners go in one edit; a shape left with fewer than 3 is refused and nothing is sent.
b = studioBox([[0, 0], [50, -10], [100, 0], [100, 100], [0, 100]]);
b.studio.pts = new Set([1, 3]);
b.deleteCorners([...b.studio.pts]);
out.deleted = { edits: b.edits.map((e) => e.coords), picks: b.studio.pts.size };
b = studioBox(SQUARE);
b.deleteCorners([0, 2]);
out.tooFew = { edits: b.edits.length, toasts: b.toasts };
b = studioBox([[0, 0], [100, 0], [100, 100]], "pathways", false);
b.onHandleRightClick({ features: [{ properties: { role: "vertex", idx: 1 } }], preventDefault() {} });
out.rightClick = b.edits.map((e) => e.coords);

// Align: one finger slides the imagery; a second finger stops it; the handlers come off when aligning ends.
const app = read("app.js");
const panelNode = () => ({ append() {}, remove() {} });
const abox = {
  state: { imagery: { alignment: { east_m: 0, north_m: 0, rotate_deg: 0, scale: 1 } }, view: "live" },
  M_PER_DEG: 111320, applied: [],
  h: () => panelNode(), $: () => panelNode(), toast: () => {}, syncLiveMode: () => {}, refitAlignment: () => {},
  applyAlignment: (a) => abox.applied.push({ e: Math.round(a.east_m), n: Math.round(a.north_m) }),
  drawAlignPairs: () => {}, putJSON: async () => ({}), location: {}, Math, Number, onAlignClick: () => {},
};
abox.state.map = fakeMap(abox);
abox.state.map.getSource = () => ({});
vm.createContext(abox);
vm.runInContext(cut(app, "function startAlign()", "// Aligning happens on Live's map.") + "\nthis.startAlign = startAlign; this.endAlign = endAlign;", abox);
abox.startAlign();
const m = abox.state.map;
const touchHandlers = ["touchstart", "touchmove", "touchend", "touchcancel"].map((e) => m.count(e));
m.fire("touchstart", ev(0, 0, { fingers: 1 }));
m.fire("touchmove", ev(0.0001, 0.0002, { fingers: 1 }));
const slid = abox.state.align && { e: Math.round(abox.state.align.east_m), n: Math.round(abox.state.align.north_m) };
m.fire("touchmove", ev(0.001, 0.001, { fingers: 2 }));              // a pinch: the imagery stays
const pinched = { e: Math.round(abox.state.align.east_m), n: Math.round(abox.state.align.north_m) };
m.fire("touchend", ev(0, 0, { fingers: 0 }));
m.fire("touchmove", ev(0.001, 0.001, { fingers: 1 }));              // lifted: moving does nothing
const lifted = { e: Math.round(abox.state.align.east_m), n: Math.round(abox.state.align.north_m) };
(async () => {
  await abox.endAlign(false);
  out.align = { touchHandlers, slid, pinched, lifted, pans: m.pans,
                after: ["touchstart", "touchmove", "touchend", "touchcancel", "mousedown", "click"].map((e) => m.count(e)) };
  process.stdout.write(JSON.stringify(out));
})();
