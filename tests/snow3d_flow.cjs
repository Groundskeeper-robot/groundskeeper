// Snow in 3D (web/robot3d.js, #155): the grid over the snow canvas's box, the ground read under it, and each point
// raised by the depth times the Height menu where the canvas has snow. Run against stubs: no browser, no three.js
// (BufferGeometry and friends are stand-ins that keep their arrays), a map whose ground is a slope. Prints JSON.
// Run by tests/test_robot3d_js.py. Synthetic values only: a box of about 2 m by 1 m near 0,0.
"use strict";
const fs = require("fs");
const vm = require("vm");

const M = 1 / 111320;                                  // about a metre in degrees near the equator
let ground = (lng) => 10 + lng / M;                    // 10 m at the box's west edge, rising 1 m a metre east
let exaggeration = 2;
let repaints = 0;
const map = {
  queryTerrainElevation: ([lng]) => (ground ? ground(lng) * exaggeration : null),
  getTerrain: () => ({ exaggeration }),
  triggerRepaint() { repaints++; },
};
// The shrunk copy of the canvas: its alpha is whatever `alphaAt(i, j)` says (snow on the west half only).
let alphaAt = (i, nx) => (i < nx / 2 ? 255 : 0);
const small = {
  width: 0, height: 0,
  getContext() {
    const c = this;
    return { clearRect() {}, drawImage() {}, getImageData: (x, y, w, h) => {
      const data = new Uint8ClampedArray(w * h * 4);
      for (let j = 0; j < h; j++) for (let i = 0; i < w; i++) data[4 * (j * w + i) + 3] = alphaAt(i, c.width);
      return { data };
    } };
  },
};
class Attr { constructor(array, size) { this.array = array; this.itemSize = size; } }
class Geo {
  constructor() { this.attributes = {}; this.normals = 0; }
  setAttribute(k, a) { this.attributes[k] = a; }
  setIndex(a) { this.index = a; }
  computeVertexNormals() { this.normals++; }
}
const THREE = { BufferGeometry: Geo, BufferAttribute: Attr };

let depthM = 0.1;
const sandbox = { state: { run: null, map }, document: { createElement: () => small }, setTimeout,
                  snowDepthM: () => depthM };
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(process.argv[2], "utf8") +
  "\n;globalThis.T = { S3D, s3dGrid, s3dRaise, s3dGroundMoved, snow3dShow, snow3dUpdate, snow3dDepth, S3D_GROUND_TRIES };", sandbox);
const { S3D, s3dGrid, s3dRaise, s3dGroundMoved, snow3dShow, snow3dUpdate, snow3dDepth, S3D_GROUND_TRIES } = sandbox.T;

const out = {};
const box = { w: 0, e: 2 * M, s: 0, n: 1 * M };
const canvas = { width: 40, height: 20 };

// Off: a drawing is kept but nothing is redrawn.
snow3dUpdate(canvas, box);
out.offRepaints = repaints;
snow3dShow(true);
out.onRepaints = repaints;

const g = s3dGrid(THREE, map);
out.grid = { nx: g.nx, ny: g.ny, base: g.base, exag: g.exag, origin: g.origin, triangles: g.geo.index.array.length / 3 };
const z = (i, j) => g.geo.attributes.position.array[3 * (j * g.nx + i) + 2];
const x = (i, j) => g.geo.attributes.position.array[3 * (j * g.nx + i)];
const y = (i, j) => g.geo.attributes.position.array[3 * (j * g.nx + i) + 1];
out.corners = { swX: x(0, g.ny - 1), swY: y(0, g.ny - 1), neX: x(g.nx - 1, 0), neY: y(g.nx - 1, 0) };
out.groundEast = z(g.nx - 1, 0);                        // the ground's rise across the box, with the Height menu in
s3dRaise(g, g.exag);
out.raised = { west: z(0, 0), east: z(g.nx - 1, 0), normals: g.geo.normals };
depthM = 0.3;                                          // a new depth: only the snow moves
snow3dDepth();
s3dRaise(g, g.exag);
out.deeper = z(0, 0);

// The ground read again: unchanged keeps the grid; a change (tiles that came in late) is seen, at most once a second.
g.checked = 0;
out.sameGround = s3dGroundMoved(g, map);
const was = ground;
ground = (lng) => was(lng) + 1;                        // a pan: MapLibre's heights are from the map's centre
g.checked = 0;
out.panned = s3dGroundMoved(g, map);
ground = (lng) => was(lng) + (lng > M ? 1 : 0);        // tiles that came in late: the east half a metre higher
out.tooSoon = s3dGroundMoved(g, map);
g.checked = 0;
out.moved = s3dGroundMoved(g, map);
ground = was;

// A new ground from the panel (its version changes): the grid says which it was read from.
sandbox.state.ground3dMeta = { version: "a" };
out.groundVersion = s3dGrid(THREE, map).ver;

// The ground's tiles not in yet: asked again, then after S3D_GROUND_TRIES the snow lies on the map's flat level.
ground = null;
S3D.tries = 0;
const tries = [];
for (let t = 0; t < S3D_GROUND_TRIES; t++) tries.push(s3dGrid(THREE, map) ? "grid" : "wait");
out.tries = tries;
out.flatBase = s3dGrid(THREE, map) && S3D.tries >= S3D_GROUND_TRIES;

// A new box starts the tries over; the same box keeps them. No drawing hides the snow.
S3D.mesh = { visible: true };
snow3dUpdate(canvas, box);
out.sameBoxTries = S3D.tries;
snow3dUpdate(canvas, { ...box, e: 3 * M });
out.newBoxTries = S3D.tries;
snow3dUpdate(null);
out.noneVisible = S3D.mesh.visible;
snow3dShow(false);
out.offVisible = S3D.mesh.visible;
process.stdout.write(JSON.stringify(out));
