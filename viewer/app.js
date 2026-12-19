import * as THREE from 'three';
import { OrbitControls } from './vendor/three/OrbitControls.js';

const $ = (id) => document.getElementById(id);
const status = (t) => { $('status').textContent = t; $('status').style.display = t ? 'block' : 'none'; };

async function getJSON(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
  return r.json();
}

async function gunzip(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
  return new Uint8Array(await new Response(r.body.pipeThrough(new DecompressionStream('gzip'))).arrayBuffer());
}

const hexRGB = (h) => [0, 2, 4].map((i) => parseInt(h.replace('#', '').slice(i, i + 2), 16) / 255);

let CFG, M3, META, PLACES, NX, NY, N, ZREF, UNIT;
let GROUND, BED, DOMAIN, LAKE, NALA;
let renderer, scene, camera, controls, terrain, water, depthAttr, scaleBar;
const SCALE_KM = 5;
// 3D-2 demo layer: display only. These names must never appear in showFrame or scoresBox (checked by the tests).
const DEMO_LABEL = 'ILLUSTRATIVE: mapped OpenStreetMap waterway lines only, not GHMC data. No depth, width or capacity is modelled. Not used in any score or prediction.';
let demoDrains = null;
const S = { storm: null, src: 'sim', mode: 'frame', t: 0, playing: false, exag: 3, frames: {}, peak: {}, lastTick: 0 };

function toMetres(u8) {
  const q = new Uint16Array(u8.buffer, u8.byteOffset, u8.byteLength / 2);
  const a = new Float32Array(N);
  for (let i = 0; i < N; i++) a[i] = M3.zbase_m + q[i] * M3.height_scale_m;
  return a;
}

function gridGeometry(withUV) {
  const pos = new Float32Array(N * 3), uv = new Float32Array(N * 2);
  for (let r = 0; r < NY; r++) for (let c = 0; c < NX; c++) {
    const i = r * NX + c;
    pos[3 * i] = c - (NX - 1) / 2;          // +x = east (column)
    pos[3 * i + 2] = r - (NY - 1) / 2;      // +z = south (row 0 is north)
    uv[2 * i] = c / (NX - 1);
    uv[2 * i + 1] = 1 - r / (NY - 1);
  }
  const idx = new Uint32Array((NX - 1) * (NY - 1) * 6);
  let k = 0;
  for (let r = 0; r < NY - 1; r++) for (let c = 0; c < NX - 1; c++) {
    const a = r * NX + c, b = a + NX, d = a + 1, e = b + 1;
    idx[k++] = a; idx[k++] = b; idx[k++] = d; idx[k++] = d; idx[k++] = b; idx[k++] = e;
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  if (withUV) g.setAttribute('uv', new THREE.BufferAttribute(uv, 2));
  g.setIndex(new THREE.BufferAttribute(idx, 1));
  return g;
}

async function baseTexture() {
  const img = new Image();
  img.src = 'data/base.png';
  await img.decode();
  const cv = document.createElement('canvas');
  cv.width = img.width; cv.height = img.height;
  const ctx = cv.getContext('2d');
  ctx.drawImage(img, 0, 0);
  if (img.width === NX && img.height === NY) {
    const id = ctx.getImageData(0, 0, NX, NY);
    const [r, g, b] = hexRGB(CFG.nala_color).map((v) => Math.round(v * 255));
    for (let i = 0; i < N; i++) if (NALA[i] && !LAKE[i]) { id.data[4 * i] = r; id.data[4 * i + 1] = g; id.data[4 * i + 2] = b; }
    ctx.putImageData(id, 0, 0);
  }
  const tex = new THREE.CanvasTexture(cv);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = renderer.capabilities.getMaxAnisotropy();
  return tex;
}

// City map (drawn from OSM data + Open Buildings footprints by scripts/export_city_map.py); falls back to the hillshade if absent
// phones, tablets and low-memory devices get the 4096 px map and fewer 3D buildings
const LOWPOWER = (navigator.maxTouchPoints > 0 && Math.min(screen.width, screen.height) < 900) || (navigator.deviceMemory !== undefined && navigator.deviceMemory < 4);
const LOWPOWER_BUILDINGS = 40000;
let noteTimer = 0;
function flash(msg, ms = 8000) {
  status(msg);
  clearTimeout(noteTimer);
  noteTimer = setTimeout(() => status(''), ms);
}

async function cityTexture(file) {
  try {
    const img = new Image();
    img.src = `data/city/${file}`;
    await img.decode();
    const max = renderer.capabilities.maxTextureSize;
    let src = img;
    if (img.width > max || img.height > max) {
      const s = max / Math.max(img.width, img.height), cv = document.createElement('canvas');
      cv.width = Math.floor(img.width * s); cv.height = Math.floor(img.height * s);
      cv.getContext('2d').drawImage(img, 0, 0, cv.width, cv.height);
      src = cv;
    }
    const tex = new THREE.Texture(src);
    tex.needsUpdate = true;
    tex.colorSpace = THREE.SRGBColorSpace;
    tex.anisotropy = renderer.capabilities.getMaxAnisotropy();
    return tex;
  } catch (e) {
    console.warn(`city map ${file} could not be loaded`, e);
    return null;
  }
}

async function upgradeCityMap() {
  if (LOWPOWER || renderer.capabilities.maxTextureSize < 8192 || !TEX.osm) return;
  const big = await cityTexture('basemap.jpg');
  if (!big) return;
  const was = terrain.material.map === TEX.osm;
  TEX.osm.dispose();
  TEX.osm = big;
  if (was) setBase('osm');
}

let buildings = null, BLD = null;
async function loadBuildings() {
  try {
    const meta = await getJSON('data/city/meta.json');
    const [f, real] = await Promise.all([gunzip('data/city/buildings.f32.gz'), gunzip('data/city/buildings_real.u8.gz')]);
    const a = new Float32Array(f.buffer, f.byteOffset, f.byteLength / 4), n = meta.n_boxes;
    BLD = { n, c: a.subarray(0, n), r: a.subarray(n, 2 * n), L: a.subarray(2 * n, 3 * n), W: a.subarray(3 * n, 4 * n), ang: a.subarray(4 * n, 5 * n), h: a.subarray(5 * n, 6 * n), real, meta };
  } catch (e) {
    console.warn('3D buildings not available', e);
    $('bldg').disabled = true; $('bldg').checked = false; $('bldgLegend').style.display = 'none';
    return;
  }
  if (LOWPOWER && BLD.n > LOWPOWER_BUILDINGS) BLD.n = LOWPOWER_BUILDINGS;     // boxes are sorted largest first
  const geo = new THREE.BoxGeometry(1, 1, 1);
  geo.translate(0, 0.5, 0);
  buildings = new THREE.InstancedMesh(geo, new THREE.MeshLambertMaterial({ color: 0xffffff }), BLD.n);
  const cr = new THREE.Color('#8c929b'), cm = new THREE.Color('#d8c39a');
  for (let i = 0; i < BLD.n; i++) buildings.setColorAt(i, BLD.real[i] ? cr : cm);
  buildings.frustumCulled = false;
  scene.add(buildings);
  placeBuildings();
  buildings.visible = $('bldg').checked;
  $('bldgNote').textContent = BLD.meta.label + (BLD.n < BLD.meta.n_boxes ? ` On this device only the ${BLD.n.toLocaleString()} largest are drawn in 3D.` : '');
}

function groundAt(c, r) {
  const c0 = Math.min(NX - 2, Math.max(0, Math.floor(c))), r0 = Math.min(NY - 2, Math.max(0, Math.floor(r)));
  const fc = Math.min(1, Math.max(0, c - c0)), fr = Math.min(1, Math.max(0, r - r0)), g = (rr, cc) => GROUND[rr * NX + cc];
  return (1 - fr) * ((1 - fc) * g(r0, c0) + fc * g(r0, c0 + 1)) + fr * ((1 - fc) * g(r0 + 1, c0) + fc * g(r0 + 1, c0 + 1));
}

function placeBuildings() {
  if (!buildings) return;
  const k = S.exag / M3.cell_m, m = new THREE.Matrix4(), q = new THREE.Quaternion(), up = new THREE.Vector3(0, 1, 0), p = new THREE.Vector3(), s = new THREE.Vector3();
  for (let i = 0; i < BLD.n; i++) {
    const c = BLD.c[i], r = BLD.r[i];
    p.set(c - (NX - 1) / 2, (groundAt(c, r) - ZREF) * k, r - (NY - 1) / 2);
    q.setFromAxisAngle(up, BLD.ang[i]);                    // UTM angle (east->north) = rotation about +y in this scene
    s.set(BLD.L[i] / M3.cell_m, Math.max(BLD.h[i] * k, 1e-4), BLD.W[i] / M3.cell_m);
    buildings.setMatrixAt(i, m.compose(p, q, s));
  }
  buildings.instanceMatrix.needsUpdate = true;
}

const TEX = {};
function setBase(v) {
  if (!TEX[v]) v = 'hill';
  terrain.material.map = TEX[v];
  terrain.material.needsUpdate = true;
  document.querySelectorAll('#basemap button').forEach((b) => b.classList.toggle('on', b.dataset.v === v));
}

const WATER_VS = `
  attribute float ground;
  attribute float bed;
  attribute float depth;
  attribute float lake;
  uniform float exag, zref, cell;
  varying float vDepth;
  varying float vChan;
  varying float vLake;
  varying vec3 vView;
  void main() {
    vLake = lake;
    float wse = bed + depth;
    vChan = wse < ground ? 1.0 : 0.0;       // inside a channel, below street level: drawn at street level, own colour
    vec3 p = vec3(position.x, (max(wse, ground) - zref) * exag / cell, position.z);
    vDepth = depth;
    vec4 mv = modelViewMatrix * vec4(p, 1.0);
    vView = mv.xyz;
    gl_Position = projectionMatrix * mv;
  }`;

const WATER_FS = `
  uniform float minDepth, opacity;
  uniform float thr[6];
  uniform vec3 cols[6];
  uniform vec3 chanCol;
  varying float vDepth;
  varying float vChan;
  varying float vLake;
  varying vec3 vView;
  void main() {
    if (vDepth < minDepth || vLake > 0.5) discard;   // no water drawn over the lake half of an edge triangle
    vec3 col = cols[0];
    for (int i = 1; i < 6; i++) if (vDepth >= thr[i]) col = cols[i];
    if (vChan > 0.5) col = chanCol;
    vec3 n = normalize(cross(dFdx(vView), dFdy(vView)));
    float sh = 0.8 + 0.2 * clamp(dot(n, normalize(vec3(-0.3, 0.8, 0.5))), 0.0, 1.0);
    gl_FragColor = vec4(col * sh, opacity);
  }`;

function buildScene(tex) {
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  $('view').appendChild(renderer.domElement);
  scene = new THREE.Scene();
  scene.background = new THREE.Color(0xeef1f4);
  camera = new THREE.PerspectiveCamera(40, 1, 0.1, 4000);
  camera.position.set(0, 330, 400);
  controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  controls.maxPolarAngle = Math.PI * 0.47;
  controls.minDistance = 1;     // 150 m: close enough to see streets and buildings
  controls.maxDistance = 1400;
  scene.add(new THREE.HemisphereLight(0xffffff, 0x8a8a80, 1.7));
  const sun = new THREE.DirectionalLight(0xffffff, 1.5);
  sun.position.set(-200, 300, -150);   // from the north-west, like a hillshade
  scene.add(sun);

  terrain = new THREE.Mesh(gridGeometry(true), new THREE.MeshLambertMaterial({ map: tex }));
  scene.add(terrain);

  const wg = gridGeometry(false);
  wg.setAttribute('ground', new THREE.BufferAttribute(GROUND, 1));
  wg.setAttribute('bed', new THREE.BufferAttribute(BED, 1));
  wg.setAttribute('lake', new THREE.BufferAttribute(Float32Array.from(LAKE), 1));
  depthAttr = new THREE.BufferAttribute(new Float32Array(N), 1);
  depthAttr.setUsage(THREE.DynamicDrawUsage);
  wg.setAttribute('depth', depthAttr);
  water = new THREE.Mesh(wg, new THREE.ShaderMaterial({
    vertexShader: WATER_VS, fragmentShader: WATER_FS, transparent: true, depthWrite: false,
    polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2,
    uniforms: {
      exag: { value: S.exag }, zref: { value: ZREF }, cell: { value: M3.cell_m },
      minDepth: { value: CFG.min_depth_m }, opacity: { value: CFG.water_opacity },
      thr: { value: CFG.bins.map((b) => b[0]) },
      cols: { value: CFG.bins.map((b) => new THREE.Vector3(...hexRGB(b[1]))) },   // sRGB values, written unconverted
      chanCol: { value: new THREE.Vector3(...hexRGB(CFG.channel_water_color)) },
    },
  }));
  water.frustumCulled = false;
  water.renderOrder = 1;
  scene.add(water);

  // 5 km bar of 1 km blocks lying on the terrain near the south-west corner, so it stays true in perspective
  scaleBar = new THREE.Group();
  const km = 1000 / M3.cell_m;
  for (let k = 0; k < SCALE_KM; k++) {
    const b = new THREE.Mesh(new THREE.BoxGeometry(km, 0.5, 1.4), new THREE.MeshBasicMaterial({ color: k % 2 ? 0xffffff : 0x191919 }));
    b.position.x = (k + 0.5) * km;
    scaleBar.add(b);
  }
  scene.add(scaleBar);
}

function placeScaleBar() {
  const r = NY - 14, c0 = 12, c1 = c0 + Math.ceil(SCALE_KM * 1000 / M3.cell_m);
  let zmax = -Infinity;
  for (let c = c0; c <= c1; c++) zmax = Math.max(zmax, GROUND[r * NX + c]);
  scaleBar.position.set(c0 - (NX - 1) / 2, (zmax - ZREF) * S.exag / M3.cell_m + 0.6, r - (NY - 1) / 2);
}

async function loadDemoDrains() {
  const d = await getJSON('data/demo_drains/osm_nalas.json');
  if (d.meta.label !== DEMO_LABEL) throw new Error('demo drain layer label does not match the viewer label');
  const inside = ([c, r]) => c >= 0 && r >= 0 && c <= NX - 1 && r <= NY - 1;
  const pts = [];
  for (const l of d.lines) {
    for (let k = 0; k + 1 < l.pts.length; k++) if (inside(l.pts[k]) && inside(l.pts[k + 1])) pts.push(l.pts[k], l.pts[k + 1]);
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(new Float32Array(pts.length * 3), 3));
  // transparent so it is drawn after the (transparent) water, which would otherwise tint it out of sight
  demoDrains = new THREE.LineSegments(g, new THREE.LineBasicMaterial({ color: CFG.demo_drain_color, transparent: true, opacity: 1 }));
  demoDrains.userData.pts = pts;
  demoDrains.renderOrder = 2;
  scene.add(demoDrains);
  placeDemoDrains();
}

function placeDemoDrains() {
  if (!demoDrains) return;
  const attr = demoDrains.geometry.attributes.position, pts = demoDrains.userData.pts, k = S.exag / M3.cell_m;
  for (let i = 0; i < pts.length; i++) {
    const [c, r] = pts[i];
    const c0 = Math.min(NX - 2, Math.floor(c)), r0 = Math.min(NY - 2, Math.floor(r)), fc = c - c0, fr = r - r0;
    const g = (rr, cc) => GROUND[rr * NX + cc];
    const z = (1 - fr) * ((1 - fc) * g(r0, c0) + fc * g(r0, c0 + 1)) + fr * ((1 - fc) * g(r0 + 1, c0) + fc * g(r0 + 1, c0 + 1));
    attr.array[3 * i] = c - (NX - 1) / 2;
    attr.array[3 * i + 1] = (z - ZREF) * k + 0.35;   // same surface as the terrain mesh, lifted slightly so it shows
    attr.array[3 * i + 2] = r - (NY - 1) / 2;
  }
  attr.needsUpdate = true;
  demoDrains.geometry.computeBoundingSphere();
}

async function setDemoDrains(on) {
  const b = $('demoBanner');
  b.textContent = DEMO_LABEL;
  b.style.display = on ? 'block' : 'none';
  $('demoLegend').style.display = on ? '' : 'none';
  if (on && !demoDrains) await loadDemoDrains();
  if (demoDrains) demoDrains.visible = on;
}

function placeScaleLabel() {
  const p = new THREE.Vector3(SCALE_KM * 500 / M3.cell_m, 1.5, 0).applyMatrix4(scaleBar.matrixWorld).project(camera);
  const el = $('scalelab');
  if (p.z > 1 || Math.abs(p.x) > 1 || Math.abs(p.y) > 1) { el.style.display = 'none'; return; }
  const v = $('view');
  el.style.display = 'block';
  el.style.left = `${(p.x + 1) / 2 * v.clientWidth}px`;
  el.style.top = `${(1 - p.y) / 2 * v.clientHeight}px`;
}

function setExag(e) {
  S.exag = e;
  $('exagVal').textContent = `×${e}`;
  const p = terrain.geometry.attributes.position;
  for (let i = 0; i < N; i++) p.array[3 * i + 1] = (GROUND[i] - ZREF) * e / M3.cell_m;
  p.needsUpdate = true;
  terrain.geometry.computeVertexNormals();
  terrain.geometry.computeBoundingSphere();
  water.material.uniforms.exag.value = e;
  placeScaleBar();
  placeDemoDrains();
  placeBuildings();
  if (S.storm) showFrame();
}

function resize() {
  const v = $('view'), w = v.clientWidth, h = v.clientHeight;
  renderer.setSize(w, h);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
  drawRain();
}

const storm = () => META.storms.find((s) => s.id === S.storm);
const frameDepth = (src, i) => {
  const f = S.frames[src];
  if (!f) return null;
  return S.mode === 'peak' ? S.peak[src][i] * UNIT : f[S.t * N + i] * UNIT;
};

function timeLabel(s, t) {
  const mins = t * CFG.frame_minutes;
  const rel = `+${String(Math.floor(mins / 60)).padStart(2, '0')}:${String(mins % 60).padStart(2, '0')}`;
  if (!s.start) return `${rel} from storm start`;
  const d = new Date(s.start.replace(' ', 'T') + ':00');
  d.setMinutes(d.getMinutes() + mins);
  const p = (x) => String(x).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())} (${rel})`;
}

function showFrame() {
  const s = storm(), f = S.frames[S.src];
  if (!s || !f) return;
  const d = depthAttr.array;
  let wet = 0;
  if (S.mode === 'peak') {
    const pk = S.peak[S.src];
    for (let i = 0; i < N; i++) d[i] = pk[i] * UNIT;
  } else {
    const off = S.t * N;
    for (let i = 0; i < N; i++) d[i] = f[off + i] * UNIT;
  }
  let street = 0;
  for (let i = 0; i < N; i++) {
    if (d[i] >= CFG.flood_threshold_m && DOMAIN[i] && !LAKE[i]) { wet++; if (BED[i] + d[i] >= GROUND[i]) street++; }
  }
  depthAttr.needsUpdate = true;
  const a = M3.cell_m * M3.cell_m / 1e6;
  const what = S.mode === 'peak' ? 'Deepest water at each place over the whole storm (not one moment)' : timeLabel(s, S.t);
  $('stats').innerHTML = `<b>${S.src === 'sim' ? 'Simulation' : 'AI surrogate v4'}</b> · ${what} · heights ×${S.exag}<br>` +
    `Flooded (as scored, ≥ ${CFG.flood_threshold_m} m, lakes excluded): <b>${(wet * a).toFixed(1)} km²</b>` +
    ` · above street level: <b>${(street * a).toFixed(1)} km²</b>`;
  $('time').textContent = S.mode === 'peak' ? 'whole storm' : timeLabel(s, S.t);
  $('slider').value = S.t;
  drawRain();
}

function drawRain() {
  const s = storm(), cv = $('rain');
  if (!s) return;
  const dpr = window.devicePixelRatio || 1, w = cv.clientWidth, h = cv.clientHeight;
  cv.width = w * dpr; cv.height = h * dpr;
  const ctx = cv.getContext('2d');
  ctx.scale(dpr, dpr);
  ctx.clearRect(0, 0, w, h);
  const r = s.rain_mm, mx = Math.max(0.5, ...r), bw = w / r.length;
  ctx.fillStyle = '#6aabf1';
  r.forEach((v, i) => { const bh = (v / mx) * (h - 14); ctx.fillRect(i * bw, h - bh, Math.max(bw - 0.3, 0.5), bh); });
  ctx.fillStyle = '#5f5f5f';
  ctx.font = '11px system-ui';
  ctx.fillText(`max ${mx.toFixed(1)} mm / 15 min`, 2, 10);
  if (S.mode === 'frame') {
    ctx.strokeStyle = '#dc3c3d';
    ctx.beginPath(); ctx.moveTo((S.t + 0.5) * bw, 0); ctx.lineTo((S.t + 0.5) * bw, h); ctx.stroke();
  }
}

function scoresBox(s) {
  const sm = M3.test_summary.surrogate, ns = M3.test_summary.nearest_storm;
  const overall = `Across ${M3.n_test_storms} held-out test storms, AI vs <b>our simulator</b>: CSI ${sm.csi.toFixed(2)} ` +
    `(nearest-storm baseline ${ns.csi.toFixed(2)}), false alarms ${sm.far.toFixed(2)}, wet-cell RMSE ${sm.wet_rmse.toFixed(2)} m, ` +
    `peak flooded area ${sm.peak_area_err_pct.toFixed(1)} %.`;
  let one;
  if (s.split !== 'test') one = `<b>Training storm:</b> the AI saw this storm while learning, so it is not a fair test of the AI.`;
  else if (s.ai_scores) {
    const a = s.ai_scores;
    one = `<b>Held-out test storm</b> (the AI never saw it). AI vs simulator here: CSI ${a.csi.toFixed(2)}, false alarms ${a.far.toFixed(2)}, ` +
      `wet-cell RMSE ${a.wet_rmse.toFixed(2)} m, peak flooded area ${a.peak_area_err_pct.toFixed(1)} %.`;
  } else one = '<b>Held-out test storm.</b>';
  $('scores').innerHTML = `${one}<br><br>${overall}`;
}

async function loadStorm(id) {
  S.playing = false; $('play').textContent = 'Play';
  S.storm = id;
  const s = storm();
  status(`Loading ${s.name}…`);
  S.frames = {}; S.peak = {};
  const kinds = s.has_ai ? ['sim', 'ai'] : ['sim'];
  const arrs = await Promise.all(kinds.map((k) => gunzip(`data/${id}_${k}.u8.gz`)));
  kinds.forEach((k, j) => {
    const f = arrs[j];
    if (f.length !== s.T * N) throw new Error(`${id}_${k}: ${f.length} bytes, expected ${s.T * N}`);
    S.frames[k] = f;
    const pk = new Uint8Array(N);
    for (let t = 0; t < s.T; t++) { const o = t * N; for (let i = 0; i < N; i++) if (f[o + i] > pk[i]) pk[i] = f[o + i]; }
    S.peak[k] = pk;
  });
  if (!s.has_ai && S.src === 'ai') setSrc('sim');
  document.querySelector('#src button[data-v=ai]').disabled = !s.has_ai;
  $('slider').max = s.T - 1;
  let best = 0, bv = -1;
  s.rain_mm.forEach((v, i) => { if (v > bv) { bv = v; best = i; } });
  S.t = Math.min(s.T - 1, best + 4);   // start one hour after the heaviest rain
  $('stormInfo').innerHTML = `${s.start ? `Starts ${s.start}. ` : ''}Rain ${s.rain_total_mm.toFixed(0)} mm (area mean), ` +
    `up to ${s.rain_max_cell_mm.toFixed(0)} mm in the wettest cell. Ground wetness AMC ${s.amc}, drains ${s.drain}. ${s.T} frames of 15 min.`;
  scoresBox(s);
  showFrame();
  status('');
}

function setSeg(group, v) {
  document.querySelectorAll(`#${group} button`).forEach((b) => b.classList.toggle('on', b.dataset.v === v));
}
function setSrc(v) { S.src = v; setSeg('src', v); showFrame(); }

function pickCell(ev) {
  const rect = renderer.domElement.getBoundingClientRect();
  const ndc = new THREE.Vector2(((ev.clientX - rect.left) / rect.width) * 2 - 1, -((ev.clientY - rect.top) / rect.height) * 2 + 1);
  const ray = new THREE.Raycaster();
  ray.setFromCamera(ndc, camera);
  const o = ray.ray.origin, d = ray.ray.direction, k = S.exag / M3.cell_m;
  for (let t = 0; t < 4000; t += 0.25) {
    const c = Math.round(o.x + d.x * t + (NX - 1) / 2), r = Math.round(o.z + d.z * t + (NY - 1) / 2);
    if (c < 0 || r < 0 || c >= NX || r >= NY) continue;
    if (o.y + d.y * t <= (GROUND[r * NX + c] - ZREF) * k) return [r, c];
  }
  return null;
}

function nearestPlace(r, c) {
  let best = null, bd = 16;
  for (const p of PLACES) { const dd = (p.r - r) ** 2 + (p.c - c) ** 2; if (dd < bd) { bd = dd; best = p; } }
  return best;
}

function hover(ev) {
  const tip = $('tip'), hit = pickCell(ev);
  if (!hit || !S.storm) { tip.style.display = 'none'; return; }
  const [r, c] = hit, i = r * NX + c, p = nearestPlace(r, c);
  const lines = [];
  if (p) lines.push(`<b>${p.name}</b> (nearest named place)`);
  lines.push(`Ground ${GROUND[i].toFixed(0)} m`);
  if (!DOMAIN[i]) lines.push('Outside the model domain');
  else if (LAKE[i]) lines.push('Lake: normal lake water is not counted');
  else {
    const fmt = (v) => (v === null ? '–' : `~${v.toFixed(2)} m`);
    lines.push(`Water depth (true, not exaggerated): simulation ${fmt(frameDepth('sim', i))}` + (S.frames.ai ? `, AI ${fmt(frameDepth('ai', i))}` : ''));
    lines.push('Model value for the whole 150 m cell');
    const sd = frameDepth(S.src, i);
    if (BED[i] < GROUND[i] - 0.1) {
      lines.push(`Channel cell: bed ${(GROUND[i] - BED[i]).toFixed(1)} m below street (burned in, assumed, not surveyed); depth is from the bed`);
      if (sd !== null && sd > 0 && BED[i] + sd < GROUND[i]) lines.push(`Water surface ${(GROUND[i] - BED[i] - sd).toFixed(1)} m below street level`);
    }
  }
  const vr = $('view').getBoundingClientRect();
  tip.innerHTML = lines.join('<br>');
  tip.style.left = `${ev.clientX - vr.left + 14}px`;
  tip.style.top = `${ev.clientY - vr.top + 14}px`;
  tip.style.display = 'block';
}

function wireUI() {
  const sel = $('storm');
  const order = [...META.storms].sort((a, b) => (a.split === 'test' ? 0 : 1) - (b.split === 'test' ? 0 : 1));
  sel.innerHTML = order.map((s) => `<option value="${s.id}">${s.name} (${s.split === 'test' ? 'held-out test' : 'training'})</option>`).join('');
  sel.onchange = () => loadStorm(sel.value).catch(fail);
  document.querySelectorAll('#src button').forEach((b) => (b.onclick = () => !b.disabled && setSrc(b.dataset.v)));
  document.querySelectorAll('#mode button').forEach((b) => (b.onclick = () => { S.mode = b.dataset.v; setSeg('mode', S.mode); showFrame(); }));
  $('slider').oninput = (e) => { S.t = +e.target.value; if (S.mode === 'peak') { S.mode = 'frame'; setSeg('mode', 'frame'); } showFrame(); };
  $('play').onclick = () => {
    S.playing = !S.playing;
    $('play').textContent = S.playing ? 'Pause' : 'Play';
    if (S.playing && S.mode === 'peak') { S.mode = 'frame'; setSeg('mode', 'frame'); }
  };
  $('fps').innerHTML = CFG.fps_options.map((v) => `<option value="${v}" ${v === CFG.fps ? 'selected' : ''}>${v} fps</option>`).join('');
  const ex = $('exag');
  [ex.min, ex.max] = CFG.exaggeration_range;
  ex.value = CFG.exaggeration;
  ex.oninput = () => setExag(+ex.value);
  $('legend').innerHTML = CFG.bins.map((b) => `<span><i style="background:${b[1]}"></i>${b[2]}</span>`).join('') +
    `<span><i style="background:${CFG.channel_water_color}"></i>inside a nala, below street level</span>` +
    `<span id="demoLegend" style="display:none"><i style="background:${CFG.demo_drain_color};height:3px"></i>ILLUSTRATIVE mapped OpenStreetMap waterway lines, not GHMC data (display only). Same OSM source as the model's burned-in channels, so this is not a check.</span>`;
  const dd = $('demoDrains');
  dd.checked = false;
  dd.onchange = () => setDemoDrains(dd.checked).catch(fail);
  document.querySelectorAll('#basemap button').forEach((b) => (b.onclick = () => setBase(b.dataset.v)));
  if (!TEX.osm) document.querySelector('#basemap button[data-v=osm]').disabled = true;
  $('bldg').onchange = () => { if (buildings) buildings.visible = $('bldg').checked; };
  let pending = false;
  renderer.domElement.addEventListener('pointermove', (ev) => {
    if (pending) return;
    pending = true;
    requestAnimationFrame(() => { pending = false; hover(ev); });
  });
  renderer.domElement.addEventListener('pointerleave', () => ($('tip').style.display = 'none'));
  window.addEventListener('resize', resize);
}

function loop(now) {
  requestAnimationFrame(loop);
  const s = storm();
  if (S.playing && s && now - S.lastTick > 1000 / +$('fps').value) {
    S.lastTick = now;
    S.t = (S.t + 1) % s.T;
    showFrame();
  }
  controls.update();
  $('needle').style.transform = `rotate(${controls.getAzimuthalAngle()}rad)`;
  renderer.render(scene, camera);
  placeScaleLabel();
}

function fail(e) {
  console.error(e);
  status(`Could not load data: ${e.message}. Run scripts/export_viewer_data.py, then serve the viewer folder over http (see README).`);
}

async function init() {
  [CFG, M3, META, PLACES] = await Promise.all([getJSON('config.json'), getJSON('data/meta3d.json'), getJSON('data/meta.json'), getJSON('data/places.json')]);
  NX = M3.nx; NY = M3.ny; N = NX * NY; UNIT = M3.depth_unit_m;
  status('Loading city layers…');
  const [g, b, dom, lake, nala] = await Promise.all(['ground_dm.u16.gz', 'bed_dm.u16.gz', 'domain.u8.gz', 'lake.u8.gz', 'nala.u8.gz'].map((f) => gunzip(`data/${f}`)));
  GROUND = toMetres(g); BED = toMetres(b); DOMAIN = dom; LAKE = lake; NALA = nala;
  ZREF = M3.ground_min_m;
  S.exag = CFG.exaggeration;
  renderer = new THREE.WebGLRenderer({ antialias: true });
  renderer.domElement.addEventListener('webglcontextlost', (e) => {
    e.preventDefault();
    status('The graphics card ran out of memory. Reload the page; on this device, switch to "Hillshade" or turn off 3D buildings.');
  });
  status('Loading city map…');
  const [hill, osm] = await Promise.all([baseTexture(), cityTexture('basemap_4k.jpg')]);
  TEX.hill = hill;
  if (osm) TEX.osm = osm;
  buildScene(TEX.osm || hill);
  wireUI();
  setBase(TEX.osm ? 'osm' : 'hill');
  setExag(S.exag);
  resize();
  requestAnimationFrame(loop);
  await loadStorm($('storm').value);
  if (!osm) flash('The city map could not be loaded on this device, so the hillshade is shown instead.');
  status(osm ? 'Loading 3D buildings…' : '');
  await loadBuildings();
  status('');
  if (osm) upgradeCityMap();
}

init().catch(fail);
