import * as THREE from 'three';
import { OrbitControls } from './vendor/three/OrbitControls.js';
import { mergeGeometries } from './vendor/three/BufferGeometryUtils.js';

// PROTOTYPE page. Every stage file is read through loadStage() from data/stages/ (checked by scripts/check_stages.py).
const STAGE_ROOT = 'data/stages/';
async function loadStage(rel, kind = 'json') {
  const r = await fetch(STAGE_ROOT + rel);
  if (!r.ok) throw new Error(`${rel}: HTTP ${r.status}`);
  if (kind === 'json') return r.json();
  return new Uint8Array(await new Response(r.body.pipeThrough(new DecompressionStream('gzip'))).arrayBuffer());
}

const $ = (id) => document.getElementById(id);
const status = (t) => { $('status').textContent = t || ''; $('status').style.display = t ? 'block' : 'none'; };
const hexRGB = (h) => [0, 2, 4].map((i) => parseInt(h.replace('#', '').slice(i, i + 2), 16) / 255);
const BINS = [[0.05, '#b6d5f8'], [0.15, '#84b9f3'], [0.30, '#519ced'], [0.60, '#2370cd'], [1.00, '#1757ac'], [2.00, '#0e3d7e']];
const COL = { real: '#3a7d44', mock: '#b5651d', realBldg: '#8c929b', mockBldg: '#d8c39a', chan: '#3fb8a8' };
let LABEL = '';
let renderer;
const views = {};
let active = null;

// ---------- generic 3D view ----------
function makeView() {
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0xeef1f4);
  scene.add(new THREE.HemisphereLight(0xffffff, 0x8a8a80, 1.8));
  const sun = new THREE.DirectionalLight(0xffffff, 1.4);
  sun.position.set(-120, 200, -90);
  scene.add(sun);
  const camera = new THREE.PerspectiveCamera(40, 1, 0.1, 5000);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  controls.maxPolarAngle = Math.PI * 0.49;
  controls.enabled = false;
  return { scene, camera, controls, tick: null };
}

function resize() {
  const v = $('view'), w = v.clientWidth, h = v.clientHeight;
  renderer.setSize(w, h);
  for (const k in views) { if (!views[k]) continue; views[k].camera.aspect = w / h; views[k].camera.updateProjectionMatrix(); }
}

// ---------- water shader (same depth colours as the main viewer) ----------
const WATER_VS = `
  attribute float ground; attribute float bed; attribute float depth;
  uniform float k, zref; varying float vDepth; varying float vChan; varying vec3 vView;
  void main() {
    float wse = bed + depth; vChan = wse < ground ? 1.0 : 0.0;
    vec3 p = vec3(position.x, (max(wse, ground) - zref) * k, position.z);
    vDepth = depth; vec4 mv = modelViewMatrix * vec4(p, 1.0); vView = mv.xyz; gl_Position = projectionMatrix * mv;
  }`;
const WATER_FS = `
  uniform float thr[6]; uniform vec3 cols[6]; uniform vec3 chanCol; varying float vDepth; varying float vChan; varying vec3 vView;
  void main() {
    if (vDepth < 0.05) discard;
    vec3 col = cols[0]; for (int i = 1; i < 6; i++) if (vDepth >= thr[i]) col = cols[i];
    if (vChan > 0.5) col = chanCol;
    vec3 n = normalize(cross(dFdx(vView), dFdy(vView)));
    gl_FragColor = vec4(col * (0.8 + 0.2 * clamp(dot(n, normalize(vec3(-0.3, 0.8, 0.5))), 0.0, 1.0)), 0.8);
  }`;

function gridGeometry(n, uv) {
  const N = n * n, pos = new Float32Array(N * 3), uvs = new Float32Array(N * 2), idx = new Uint32Array((n - 1) * (n - 1) * 6);
  for (let r = 0; r < n; r++) for (let c = 0; c < n; c++) {
    const i = r * n + c; pos[3 * i] = c - (n - 1) / 2; pos[3 * i + 2] = r - (n - 1) / 2; uvs[2 * i] = c / (n - 1); uvs[2 * i + 1] = 1 - r / (n - 1);
  }
  let k = 0;
  for (let r = 0; r < n - 1; r++) for (let c = 0; c < n - 1; c++) { const a = r * n + c, b = a + n; idx.set([a, b, a + 1, a + 1, b, b + 1], k); k += 6; }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  if (uv) g.setAttribute('uv', new THREE.BufferAttribute(uvs, 2));
  g.setIndex(new THREE.BufferAttribute(idx, 1));
  return g;
}

// ---------- a 1.5 km tile: real ground, real footprints (real or MOCK heights), roads, channels, water ----------
async function loadTile(name, exag) {
  const meta = await loadStage(`tiles/${name}/meta.json`);
  const [g16, z16, bld, road, chan] = await Promise.all(['ground_dm.u16.gz', 'z_dm.u16.gz', 'building.u8.gz', 'road.u8.gz', 'channel.u8.gz'].map((f) => loadStage(`tiles/${name}/${f}`, 'bin')));
  const n = meta.n, N = n * n, toM = (u8) => { const q = new Uint16Array(u8.buffer); const a = new Float32Array(N); for (let i = 0; i < N; i++) a[i] = meta.zbase_m + q[i] * meta.height_scale_m; return a; };
  const T = { meta, n, N, ground: toM(g16), z: toM(z16), bld, road, chan, exag, group: new THREE.Group() };
  T.zref = Math.min(...T.ground);
  T.k = exag / meta.dx;
  // ground texture: plots, roads (real OSM), channels (real OSM, depth assumed)
  const cv = document.createElement('canvas'); cv.width = n; cv.height = n;
  const ctx = cv.getContext('2d'), id = ctx.createImageData(n, n);
  for (let i = 0; i < N; i++) {
    const c = road[i] ? [120, 120, 124] : chan[i] ? [110, 150, 170] : [214, 208, 196];
    id.data.set([...c, 255], 4 * i);
  }
  ctx.putImageData(id, 0, 0);
  const tex = new THREE.CanvasTexture(cv); tex.colorSpace = THREE.SRGBColorSpace; tex.magFilter = THREE.NearestFilter;
  const tg = gridGeometry(n, true), p = tg.attributes.position.array;
  for (let i = 0; i < N; i++) p[3 * i + 1] = (T.ground[i] - T.zref) * T.k;
  tg.computeVertexNormals();
  T.terrain = new THREE.Mesh(tg, new THREE.MeshLambertMaterial({ map: tex }));
  T.group.add(T.terrain);
  // buildings: extruded footprints; colour says whether the height is real (OSM) or MOCK (area rule)
  const bjs = await loadStage(`tiles/${name}/buildings.json`);
  const parts = { real: [], mock: [] };
  for (const b of bjs) {
    const pts = b.ring.map(([c, r]) => new THREE.Vector2(c - (n - 1) / 2, -(r - (n - 1) / 2)));
    if (pts.length < 4) continue;
    const ci = Math.min(n - 1, Math.max(0, Math.round(b.ring[0][0]))), ri = Math.min(n - 1, Math.max(0, Math.round(b.ring[0][1])));
    const geo = new THREE.ExtrudeGeometry(new THREE.Shape(pts), { depth: b.h * T.k, bevelEnabled: false });
    geo.rotateX(-Math.PI / 2);
    geo.translate(0, (T.ground[ri * n + ci] - T.zref) * T.k, 0);
    (b.real ? parts.real : parts.mock).push(geo);
  }
  T.bmat = {};
  for (const kind of ['real', 'mock']) {
    if (!parts[kind].length) continue;
    const m = new THREE.Mesh(mergeGeometries(parts[kind]), new THREE.MeshLambertMaterial({ color: kind === 'real' ? COL.realBldg : COL.mockBldg, transparent: true, opacity: kind === 'real' ? 1 : 0.92 }));
    T.bmat[kind] = m.material;
    T.group.add(m);
  }
  T.counts = { real: parts.real.length, mock: parts.mock.length };
  // water
  const wg = gridGeometry(n, false);
  wg.setAttribute('ground', new THREE.BufferAttribute(T.ground, 1));
  wg.setAttribute('bed', new THREE.BufferAttribute(T.z, 1));
  T.depth = new THREE.BufferAttribute(new Float32Array(N), 1); T.depth.setUsage(THREE.DynamicDrawUsage);
  wg.setAttribute('depth', T.depth);
  T.water = new THREE.Mesh(wg, new THREE.ShaderMaterial({
    vertexShader: WATER_VS, fragmentShader: WATER_FS, transparent: true, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2,
    uniforms: { k: { value: T.k }, zref: { value: T.zref }, thr: { value: BINS.map((b) => b[0]) }, cols: { value: BINS.map((b) => new THREE.Vector3(...hexRGB(b[1]))) }, chanCol: { value: new THREE.Vector3(...hexRGB(COL.chan)) } },
  }));
  T.water.frustumCulled = false; T.water.renderOrder = 1;
  T.group.add(T.water);
  T.setDepth = (u8, frame) => { const d = T.depth.array, o = frame * N; let wet = 0, open = 0; for (let i = 0; i < N; i++) { d[i] = u8[o + i] * 0.02; if (!bld[i]) { open++; if (d[i] >= 0.15) wet++; } } T.depth.needsUpdate = true; return wet * meta.dx * meta.dx / 1e6; };
  return T;
}

function legendHTML(extra = '') {
  return `<div class="legend">${BINS.map((b, i) => `<span><i style="background:${b[1]}"></i>${['5–15 cm', '15–30 cm', '30–60 cm', '0.6–1 m', '1–2 m', '> 2 m'][i]}</span>`).join('')}
    <span><i style="background:${COL.chan}"></i>water inside a channel</span></div>
    <div class="legend"><span><i style="background:${COL.realBldg}"></i>building, real OSM height <span class="tag real">REAL</span></span>
    <span><i style="background:${COL.mockBldg}"></i>building, MOCK height (area rule) <span class="tag mock">MOCK</span></span>
    <span><i style="background:#78787c"></i>OSM road <span class="tag real">REAL</span></span><span><i style="background:#6e96aa"></i>OSM waterway, depth assumed</span>${extra}</div>
    <p class="note">Footprints: Google Open Buildings v3 (real, confidence ≥ 0.7, so some real buildings are missing). Ground: Copernicus GLO-30 (real, 30 m) under 10 m cells, so street-scale flow paths are not real.</p>`;
}

function framePlayer(px, nFrames, minutes, onFrame) {
  const P = { t: Math.min(nFrames - 1, 9), playing: false, last: 0 };
  const html = `<label class="row">Time</label><input type="range" id="${px}slider" min="0" max="${nFrames - 1}" value="${P.t}">
    <div class="controls"><button id="${px}play">Play</button><span id="${px}label" class="note"></span></div>`;
  const wire = () => {
    $(px + 'slider').oninput = (e) => { P.t = +e.target.value; onFrame(P.t); };
    $(px + 'play').onclick = () => { P.playing = !P.playing; $(px + 'play').textContent = P.playing ? 'Pause' : 'Play'; };
  };
  const tick = (now) => { if (P.playing && now - P.last > 350) { P.last = now; P.t = (P.t + 1) % nFrames; $(px + 'slider').value = P.t; onFrame(P.t); } };
  const label = (t) => `+${String(Math.floor(t * minutes / 60)).padStart(2, '0')}:${String((t * minutes) % 60).padStart(2, '0')} from storm start`;
  return { P, html, wire, tick, label };
}

// ---------- 3D-2: MOCK drain network coupled to the surface ----------
async function buildS2(el) {
  const V = makeView();
  const runs = await loadStage('s2/runs.json');
  const net = await loadStage('s2/network.json');
  const T = await loadTile(runs.tile, 2);
  V.scene.add(T.group);
  const n = T.n, k = T.k, off = (n - 1) / 2;
  const nodes = net.nodes;
  // pipes at their (MOCK) depth below the street
  const pp = new Float32Array(net.links.length * 6), pc = new Float32Array(net.links.length * 6);
  net.links.forEach((l, i) => {
    for (const [j, nd] of [[0, nodes[l.a]], [1, nodes[l.b]]]) {
      pp.set([nd.c - off, (nd.inv + l.D / 2 - T.zref) * k, nd.r - off], 6 * i + 3 * j);
    }
  });
  const pg = new THREE.BufferGeometry(); pg.setAttribute('position', new THREE.BufferAttribute(pp, 3)); pg.setAttribute('color', new THREE.BufferAttribute(pc, 3));
  const pipes = new THREE.LineSegments(pg, new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, opacity: 1 }));
  pipes.renderOrder = 3; V.scene.add(pipes);
  // manholes: shaft from invert to street, coloured by how full the pipe is
  const shaft = new THREE.CylinderGeometry(0.35, 0.35, 1, 8); shaft.translate(0, 0.5, 0);
  const mh = new THREE.InstancedMesh(shaft, new THREE.MeshLambertMaterial({ transparent: true, opacity: 1 }), nodes.length);
  const m4 = new THREE.Matrix4();
  nodes.forEach((nd, i) => {
    const y0 = (nd.inv - T.zref) * k, y1 = (nd.rim - T.zref) * k + 0.6;
    m4.compose(new THREE.Vector3(nd.c - off, y0, nd.r - off), new THREE.Quaternion(), new THREE.Vector3(1, Math.max(y1 - y0, 0.05), 1));
    mh.setMatrixAt(i, m4); mh.setColorAt(i, new THREE.Color('#7a7a7a'));
  });
  mh.renderOrder = 3; V.scene.add(mh);
  V.camera.position.set(0, 120, 150); V.controls.target.set(0, 0, 0);

  const cases = runs.runs.map((r) => r.case);
  const data = {};
  const P = framePlayer('s2', runs.n_frames, runs.frame_minutes, (t) => show(t));
  const caseName = { surface_only: 'Surface only (no pipes)', pipes_clog0: 'MOCK pipes, inlets clean', pipes_clog25: 'MOCK pipes, inlets 25 % clogged', pipes_clog50: 'MOCK pipes, inlets 50 % clogged', pipes_clog0_cap05: 'MOCK pipes, inlets clean, surcharge cap 0.5 (sensitivity)' };
  el.innerHTML = `<h2>3D-2 Drains: 1D/2D coupling (method demo)</h2>
    <div class="box warn"><b>MOCK network.</b> ${net.label} Real GHMC/HMWSSB pipes are not public. Solver: simplified local-inertial pipes with a Preissmann slot (not SWMM). Outfalls are assumed to have flap gates (no backflow from the nalas).</div>
    <label class="row">Case</label><select id="case">${cases.map((c) => `<option value="${c}">${caseName[c] || c}</option>`).join('')}</select>
    ${P.html}
    <label class="row"><input type="checkbox" id="xray" checked> X-ray: see pipes under the street</label>
    <div class="legend"><span><i style="background:#2a9d4b"></i>pipe < 70 % full</span><span><i style="background:#e0a800"></i>70–100 %</span><span><i style="background:#d62828"></i>surcharged (pressurised)</span><span><i style="background:#8b00c9"></i>manhole spilling onto street</span><span class="tag mock">MOCK</span></div>
    ${legendHTML()}
    <div class="box" id="s2box"></div>
    <p class="note">Storm: design storm SHAPE (assumed), ${runs.storm.total_mm} mm in ${runs.storm.duration_h} h, on Tile ${runs.tile}. Tile names are deliberate: nothing here says the tile is a known flood site.</p>`;
  P.wire();
  const xray = () => { const on = $('xray').checked; T.terrain.material.transparent = on; T.terrain.material.opacity = on ? 0.35 : 1; T.terrain.material.depthWrite = !on; for (const m of Object.values(T.bmat)) { m.opacity = on ? 0.35 : (m === T.bmat.real ? 1 : 0.92); m.depthWrite = !on; } };
  $('xray').onchange = xray; xray();
  async function loadCase(c) {
    if (!data[c]) {
      status('Loading…');
      const d = { depth: await loadStage(`s2/${c}_depth.u8.gz`, 'bin') };
      if (c !== 'surface_only') { d.fill = await loadStage(`s2/${c}_fill.u8.gz`, 'bin'); d.spill = await loadStage(`s2/${c}_spill.u8.gz`, 'bin'); d.qf = await loadStage(`s2/${c}_qf.u8.gz`, 'bin'); }
      data[c] = d; status('');
    }
    const r = runs.runs.find((x) => x.case === c), b = r.budget;
    const nw = r.network;
    $('s2box').innerHTML = `<b>${caseName[c] || c}</b> (mock hi-res simulator, mock storm)<br>Peak flooded area (water ≥ 0.15 m on open cells): ${r.peak_flooded_km2.toFixed(3)} km²<br>` +
      (c === 'surface_only' ? 'No pipes.' : `Street → pipes ${r.vol_street_to_pipes.toLocaleString()} m³ · surcharge back onto the street ${r.vol_surcharge_to_street.toLocaleString()} m³ · pipes → waterways ${r.vol_pipes_to_waterways.toLocaleString()} m³ · waterway backflow into pipes ${r.vol_waterway_backflow.toLocaleString()} m³ · up to ${r.max_spilling_manholes} of ${nodes.length} manholes spilling.<br>
        Diagnostics: the outflow limiter cut ${(100 * r.limiter_share_of_node_steps).toFixed(2)} % of manhole-steps (in ${(100 * r.limiter_share_of_steps).toFixed(0)} % of steps at least one manhole drained dry), refusing ${r.vol_refused_by_limiter.toLocaleString()} m³ of requested outflow; outfalls have flap gates (assumed); largest slot Courant number c·dt/L ${r.max_slot_courant}; fictitious slot storage at most ${r.peak_slot_volume_m3} m³ (counted in the budget).<br>
        Network: ${nw.manholes} manholes, ${nw.pipes} pipes, ${nw.km} km, shortest ${nw.min_link_m} m (${nw.merged_short_links} short links merged), ${nw.links_adverse} pipes slope against the street, ${nw.outfalls_raised_to_channel_bed} outfalls raised to the channel bed.`) +
      `<br>Water budget error: ${b.error_pct.toFixed(4)} %. Run time ${r.seconds} s (${r.ms_per_step} ms/step) on a laptop CPU.
      <p class="note">Reading: these MOCK pipes are small for this storm, so clogging changes the flow into the pipes far more than the flooded area. That is a property of the mock network, not of real Hyderabad drains. The manhole model lets water stand above the rim inside the shaft; that is a modelling choice, not what a real manhole does.</p>`;
    show(P.P.t);
  }
  function show(t) {
    const c = $('case').value, d = data[c];
    if (!d) return;
    const km2 = T.setDepth(d.depth, t);
    const col = new THREE.Color();
    let spilling = 0;
    if (d.fill && t > 0) {
      const o = (t - 1) * nodes.length;
      nodes.forEach((nd, i) => { const f = d.fill[o + i], s = d.spill[o + i]; spilling += s; col.set(s ? '#8b00c9' : f > 100 ? '#d62828' : f >= 70 ? '#e0a800' : '#2a9d4b'); mh.setColorAt(i, col); });
      const lo = (t - 1) * net.links.length;
      net.links.forEach((l, i) => { const q = d.qf[lo + i]; col.set(q > 100 ? '#d62828' : q >= 70 ? '#e0a800' : '#2a9d4b'); pc.set([col.r, col.g, col.b, col.r, col.g, col.b], 6 * i); });
    } else {
      nodes.forEach((nd, i) => mh.setColorAt(i, col.set('#7a7a7a')));
      pc.fill(0.45);
    }
    mh.instanceColor.needsUpdate = true; pg.attributes.color.needsUpdate = true;
    pipes.visible = mh.visible = c !== 'surface_only';
    $('s2label').textContent = P.label(t);
    $('stats').innerHTML = `<b>${caseName[c] || c}</b> · ${P.label(t)} · rain this 10 min: ${(runs.rain_mm_per_frame[t - 1] || 0).toFixed(1)} mm<br>Flooded ≥ 0.15 m: ${km2.toFixed(3)} km² · manholes spilling: ${spilling} · mock hi-res simulator`;
  }
  $('case').onchange = () => loadCase($('case').value);
  V.tick = P.tick;
  V.refresh = () => show(P.P.t);
  $('case').value = cases[1] || cases[0];
  await loadCase(cases[1] || cases[0]);
  return V;
}

// ---------- 3D-3: downscaling 150 m -> 10 m on the held-out tile ----------
async function buildS3(el) {
  const V = makeView();
  const sc = await loadStage('s3/scores.json');
  const T = await loadTile(sc.tile, 2);
  V.scene.add(T.group);
  V.camera.position.set(0, 120, 150);
  const methods = { truth: 'Mock hi-res simulator (the target)', unet: 'U-Net downscaled from 150 m', unet_vc: 'U-Net + volume correction per 150 m cell', bilinear: 'Baseline: bilinear upsample', bathtub: 'Baseline: bathtub fill per 150 m cell', coarse: '150 m input (blocks)' };
  const cache = {};
  const st0 = sc.storms[0];
  const P = framePlayer('s3', st0.frames, 10, (t) => show(t));
  const M = sc.methods;
  const loto = {};
  for (const k of ['A', 'B']) { try { loto[k] = (await loadStage(`s3/scores_loto_${k}.json`)).methods; } catch (e) { /* fold not run */ } }
  loto[sc.tile] = M;
  const row = (m, label) => `<tr><td>${label}</td><td>${M[m].csi.toFixed(3)}</td><td>${M[m].wet_rmse.toFixed(3)}</td><td>${(100 * M[m].vol_err).toFixed(1)} %</td></tr>`;
  el.innerHTML = `<h2>3D-3 Street level: downscaling (method demo)</h2>
    <div class="box warn">${sc.label}</div>
    <label class="row">Storm on Tile ${sc.tile}</label><select id="s3storm">${sc.storms.map((s) => `<option value="${s.id}">${s.total_mm} mm in ${s.duration_h} h (design storm shape, assumed)</option>`).join('')}</select>
    <label class="row">Show</label><select id="s3m">${Object.entries(methods).map(([k, v]) => `<option value="${k}">${v}</option>`).join('')}</select>
    ${P.html}
    <div class="box"><b>Tile ${sc.tile} vs mock hi-res simulator, mock storms</b> (${sc.n_train_runs} training runs on tiles ${sc.train_tiles.join(', ')}; ${sc.n_test_runs} test runs; closed-loop check, not skill)
      <table><tr><th>Method</th><th>CSI ≥ 0.15 m</th><th>Wet RMSE (m)</th><th>Volume error</th></tr>
      ${row('unet', '<b>U-Net</b> (headline)')}${row('bilinear', 'Baseline: bilinear upsample')}${row('bathtub', 'Baseline: bathtub fill per 150 m cell')}
      <tr><td colspan="4" class="note">With correction (added after seeing this tile's score):</td></tr>${row('unet_vc', 'U-Net + volume correction (volume exact by construction here)')}</table>
      <p class="note">The U-Net beats the bathtub baseline only narrowly (CSI ${M.unet.csi.toFixed(3)} vs ${M.bathtub.csi.toFixed(3)}). Tile ${sc.tile} was used for a design choice (the volume correction), so it is no longer a clean test. Every tile saw the same 12 storm shapes: a held-out tile tests a new neighbourhood, not a new storm. In real use the correction would carry the 2D model's own error (wet RMSE 0.14 m). These numbers are a different test from the 2D model's CSI 0.89 (vs the real simulator); do not put them side by side.</p></div>
    <div class="box"><b>Leave-one-tile-out</b> (train on two tiles, test on the third; mock simulator, mock storms)
      <table><tr><th>Test tile</th><th>U-Net CSI</th><th>Bathtub CSI</th><th>Bilinear CSI</th><th>U-Net + correction CSI</th></tr>
      ${['A', 'B', 'C'].filter((k) => loto[k]).map((k) => `<tr><td>${k}</td><td>${loto[k].unet.csi.toFixed(3)}</td><td>${loto[k].bathtub.csi.toFixed(3)}</td><td>${loto[k].bilinear.csi.toFixed(3)}</td><td>${loto[k].unet_vc.csi.toFixed(3)}</td></tr>`).join('')}</table></div>
    <label class="row"><input type="checkbox" id="s3real"> Show the ILLUSTRATIVE downscale of the real 2D AI output (13–14 Oct 2020)</label>
    <div class="box warn" id="real2dnote" style="display:none"><b>This view is not mock data.</b> It uses the AI surrogate v4 output for 13–14 Oct 2020. That model FAILED the real-flood check (10 of 15 reported places, no better than random built-up points), and 3D gate G0 is not met. No street-level truth exists for this picture: do not read it as street flooding. ${sc.real2d.label}</div>
    ${legendHTML()}`;
  P.wire();
  async function get(key) { if (!cache[key]) { status('Loading…'); cache[key] = await loadStage(`s3/${key}.u8.gz`, 'bin'); status(''); } return cache[key]; }
  async function show(t) {
    const sid = $('s3storm').value, m = $('s3m').value;
    const real = $('s3real').checked;
    $('real2dnote').style.display = real ? 'block' : 'none';
    let arr, frame = t;
    if (real) { arr = await get(`${sc.tile}_real2d_${m === 'coarse' || m === 'unet_vc' ? m : 'unet'}`); frame = 0; }
    else arr = await get(`${sc.tile}_${sid}_${m}`);
    const km2 = T.setDepth(arr, frame);
    $('s3label').textContent = real ? 'peak frame of the 2D run' : P.label(t);
    $('stats').innerHTML = `<b>${real ? (m === 'coarse' ? '2D AI output, 150 m (real model, Oct 2020)' : 'ILLUSTRATIVE downscale of the real 2D output: no street truth exists') : methods[m]}</b> · Tile ${sc.tile}<br>Flooded ≥ 0.15 m: ${km2.toFixed(3)} km²${real ? '' : ' · mock hi-res simulator, mock storm'}`;
  }
  $('s3storm').onchange = () => show(P.P.t);
  $('s3m').onchange = () => show(P.P.t);
  $('s3real').checked = false;
  $('s3real').onchange = () => show(P.P.t);
  V.tick = P.tick;
  V.refresh = () => show(P.P.t);
  await show(P.P.t);
  return V;
}

// ---------- 3D-4: POD + GP ROM on an ABSTRACT underbridge (analytic stand-in, no CFD) ----------
async function buildS4(el) {
  const V = makeView();
  V.scene.background = new THREE.Color(0xeef1f4);
  const R = await loadStage('s4/rom.json');
  const g = R.geometry, nx = g.x.length, nz = g.nz, W = g.width_m;
  const cx = g.x[nx - 1] / 2;
  // road surface, walls, deck (all ABSTRACT, assumed dimensions)
  const road = new THREE.BufferGeometry(), rp = new Float32Array(nx * 2 * 3), ri = [];
  for (let i = 0; i < nx; i++) { rp.set([g.x[i] - cx, g.z_road[i], -W / 2, g.x[i] - cx, g.z_road[i], W / 2], 6 * i); if (i < nx - 1) { const a = 2 * i; ri.push(a, a + 1, a + 2, a + 2, a + 1, a + 3); } }
  road.setAttribute('position', new THREE.BufferAttribute(rp, 3)); road.setIndex(ri); road.computeVertexNormals();
  V.scene.add(new THREE.Mesh(road, new THREE.MeshLambertMaterial({ color: '#77777c', side: THREE.DoubleSide })));
  const wallMat = new THREE.MeshLambertMaterial({ color: '#c9c2b4', transparent: true, opacity: 0.55, side: THREE.DoubleSide });
  for (const s of [-1, 1]) {
    const wp = new Float32Array(nx * 2 * 3);
    for (let i = 0; i < nx; i++) wp.set([g.x[i] - cx, g.z_road[i], s * W / 2, g.x[i] - cx, 0.3, s * W / 2], 6 * i);
    const wg = new THREE.BufferGeometry(); wg.setAttribute('position', new THREE.BufferAttribute(wp, 3)); wg.setIndex(ri); wg.computeVertexNormals();
    V.scene.add(new THREE.Mesh(wg, wallMat));
  }
  const ground = new THREE.Mesh(new THREE.PlaneGeometry(g.x[nx - 1] + 80, 60), new THREE.MeshLambertMaterial({ color: '#d6d0c4', transparent: true, opacity: 0.6, side: THREE.DoubleSide }));
  ground.rotation.x = -Math.PI / 2; ground.position.y = -0.01; V.scene.add(ground);
  const deck = new THREE.Mesh(new THREE.BoxGeometry(14, 1.2, W + 16), new THREE.MeshLambertMaterial({ color: '#5a4e44' }));
  deck.position.set(0, g.deck_m + 0.6, 0); V.scene.add(deck);
  // water surface strip + velocity arrows on the centre line
  const wpos = new Float32Array(nx * 2 * 3), wgeo = new THREE.BufferGeometry();
  wgeo.setAttribute('position', new THREE.BufferAttribute(wpos, 3)); wgeo.setIndex(ri);
  const water = new THREE.Mesh(wgeo, new THREE.MeshLambertMaterial({ color: '#2f7fd8', transparent: true, opacity: 0.6, side: THREE.DoubleSide, depthWrite: false }));
  water.frustumCulled = false; V.scene.add(water);
  const arrows = [];
  for (let ix = 2; ix < nx; ix += 4) for (let iz = 2; iz < nz; iz += 5) {
    const a = new THREE.ArrowHelper(new THREE.Vector3(1, 0, 0), new THREE.Vector3(), 1, 0xd62828, 0.6, 0.4);
    for (const m of [a.line.material, a.cone.material]) { m.depthTest = false; m.transparent = true; }
    a.renderOrder = 5;
    arrows.push({ a, ix, iz }); V.scene.add(a);
  }
  V.camera.position.set(-38, 18, 40); V.controls.target.set(0, -2.5, 0);
  const lo = R.params.lo, hi = R.params.hi, modes = R.pod.modes, mean = R.pod.mean, sc = R.pod.scale;
  function rom(Q, Pm) {
    const t = [(Q - lo[0]) / (hi[0] - lo[0]), (Pm - lo[1]) / (hi[1] - lo[1])];
    const out = mean.slice();
    R.gp.forEach((gp, kk) => {
      let c = 0;
      R.train.forEach((tr, i) => { const d0 = (t[0] - tr[0]) / gp.ls, d1 = (t[1] - tr[1]) / gp.ls; c += gp.s2 * Math.exp(-0.5 * (d0 * d0 + d1 * d1)) * gp.alpha[i]; });
      const m = modes[kk];
      for (let j = 0; j < out.length; j++) out[j] += (j < nx ? sc[0] : sc[1]) * c * m[j];
    });
    return out;
  }
  function draw(field, Q) {
    let maxd = 0, maxu = 0;
    for (let i = 0; i < nx; i++) {
      const d = Math.max(field[i], 0); maxd = Math.max(maxd, d);
      const y = g.z_road[i] + d, show = d > 0.01;
      wpos.set([g.x[i] - cx, show ? y : g.z_road[i] - 0.05, -W / 2 + 0.2, g.x[i] - cx, show ? y : g.z_road[i] - 0.05, W / 2 - 0.2], 6 * i);
    }
    wgeo.attributes.position.needsUpdate = true; wgeo.computeVertexNormals();
    for (const { ix, iz } of arrows) maxu = Math.max(maxu, Math.abs(field[nx + iz * nx + ix]));
    for (const { a, ix, iz } of arrows) {
      const d = Math.max(field[ix], 0), wet = 1 / (1 + Math.exp(-(d - 0.05) / 0.02)), df = wet * d + (1 - wet) * (0.02 + 0.03 * Q) + 1e-3;
      const u = field[nx + iz * nx + ix];
      const len = 6 * Math.abs(u) / Math.max(maxu, 1e-6);        // length relative to the fastest point in this field
      a.visible = len > 0.4;
      a.position.set(g.x[ix] - cx, g.z_road[ix] + 0.05 + (iz / (nz - 1)) * df, 0);
      a.setDirection(new THREE.Vector3(Math.sign(u) || 1, 0, 0)); a.setLength(len, Math.min(0.8, 0.4 * len), Math.min(0.5, 0.25 * len));
    }
    return { maxd, maxu };
  }
  const rel = R.test_rel_error, typ = R.test_err_vs_typical;
  el.innerHTML = `<h2>3D-4 ROM method demo (analytic stand-in, no CFD)</h2>
    <div class="box warn">${R.label}</div>
    <label class="row">Street inflow Q: <span id="qv"></span> m³/s</label><input type="range" id="q" min="${R.params.q_range[0]}" max="${R.params.q_range[1]}" step="0.01" value="1.5">
    <label class="row">Pump P: <span id="pv"></span> m³/s</label><input type="range" id="p" min="${R.params.p_range[0]}" max="${R.params.p_range[1]}" step="0.01" value="0.3">
    <label class="row">Or a held-out case</label><select id="tc"><option value="">(use the sliders)</option>${R.test_raw.map((t, i) => `<option value="${i}">Q ${t[0].toFixed(2)}, P ${t[1].toFixed(2)}: ROM vs formula</option>`).join('')}</select>
    <label class="row"><input type="checkbox" id="truth"> Show the formula result instead of the ROM (held-out case only)</label>
    <div class="box" id="s4box"></div>
    <div class="box"><b>ROM vs our own formulas on ${rel.length} held-out cases</b> (interpolation check only, not physical accuracy)
      <table><tr><th>Q, P (m³/s)</th><th>error vs its own field</th><th>vs a typical field</th></tr>${R.test_raw.map((t, i) => `<tr><td>${t[0].toFixed(2)}, ${t[1].toFixed(2)}</td><td>${(100 * rel[i]).toFixed(1)} %</td><td>${(100 * typ[i]).toFixed(1)} %</td></tr>`).join('')}</table>
      <p class="note">POD keeps ${R.pod.r} modes (${(100 * R.pod.energy[R.pod.r - 1]).toFixed(1)} % of the variance). The worst cases are where the pump nearly matches the inflow and the field is small. The velocity arrows are ILLUSTRATIVE: a log-law profile is not physically meaningful in a filling sump. Arrow length is relative to the fastest point in the current field (that speed is given above, in m/s).</p>
      <p class="note"><b>This demo flatters the method.</b> The first version reached 39 % error because the formulas had kinks (a volume cap, a wet/dry switch). We smoothed them so the ROM would work. Real CFD fields have sharp fronts, which POD handles worse.</p></div>
    <p class="note">ABSTRACT underbridge: ${g.x[nx - 1]} m long, ${W} m wide, sump ${g.sump_depth_m} m below the street (assumed). Snapshot ${R.params.snapshot_min} min after the inflow starts. No real place.</p>`;
  function update() {
    const tc = $('tc').value;
    let Q = +$('q').value, Pm = +$('p').value, field, src = 'ROM prediction';
    if (tc !== '') { [Q, Pm] = R.test_raw[+tc]; $('q').value = Q; $('p').value = Pm; }
    $('qv').textContent = Q.toFixed(2); $('pv').textContent = Pm.toFixed(2);
    if (tc !== '' && $('truth').checked) { field = R.test_truth[+tc]; src = 'our formula (not CFD)'; } else field = rom(Q, Pm);
    const { maxd, maxu } = draw(field, Q);
    $('s4box').innerHTML = `<b>${src}</b><br>Deepest water: ${maxd.toFixed(2)} m · longest arrow = ${maxu.toFixed(2)} m/s (illustrative speed)`;
    $('stats').innerHTML = `<b>ROM method demo, analytic stand-in, no CFD</b> · Q ${Q.toFixed(2)}, P ${Pm.toFixed(2)} m³/s · ${src}`;
  }
  $('q').oninput = () => { $('tc').value = ''; update(); };
  $('p').oninput = () => { $('tc').value = ''; update(); };
  $('tc').onchange = update; $('truth').onchange = update;
  V.refresh = update;
  update();
  return V;
}

async function buildAssume(el) {
  const A = await loadStage('assumptions.json');
  el.innerHTML = `<h2>Assumptions (single source: configs/stages_assumptions.yaml)</h2>
    <p class="note">Every mock value used by the stage prototypes. Locations are real, values are not.</p>
    <table><tr><th>Section</th><th>Key</th><th>Value</th><th>Why</th><th>Plausible range</th><th>Used in</th></tr>
    ${A.rows.map((r) => `<tr><td>${r.section}</td><td>${r.key}</td><td>${typeof r.value === 'object' ? JSON.stringify(r.value) : r.value}</td><td>${r.reason}</td><td>${r.range}</td><td>${(r.used_in || []).join(', ')}</td></tr>`).join('')}</table>
    <p class="note" style="margin-top:12px">Credits: Copernicus DEM GLO-30 (© DLR e.V. / Airbus, provided under COPERNICUS by the European Union and ESA); Google Open Buildings v3 (CC BY 4.0); © OpenStreetMap contributors (ODbL); 2D model layers from the team's 2D repo. 3D drawing: three.js (MIT).</p>`;
  return null;
}

const builders = { s2: buildS2, s3: buildS3, s4: buildS4, assume: buildAssume };
const panels = {};
async function openTab(name) {
  document.querySelectorAll('#tabs button').forEach((b) => b.classList.toggle('on', b.dataset.tab === name));
  const isA = name === 'assume';
  $('wrap').style.display = isA ? 'none' : 'grid'; $('assume').style.display = isA ? 'block' : 'none';
  if (active) active.controls.enabled = false;
  active = null;
  $('stats').innerHTML = '';
  for (const k in panels) panels[k].style.display = k === name ? 'block' : 'none';
  try {
    if (!(name in panels)) {
      const el = document.createElement('div');
      (isA ? $('assume') : $('panel')).appendChild(el);
      panels[name] = el;
      status('Loading…');
      views[name] = await builders[name](el);
      status('');
      resize();
    }
  } catch (e) { console.error(e); status(`Could not load: ${e.message}`); return; }
  active = views[name];
  if (active) { active.controls.enabled = true; if (active.refresh) active.refresh(); }
}

function loop(now) {
  requestAnimationFrame(loop);
  if (!active) return;
  if (active.tick) active.tick(now);
  active.controls.update();
  renderer.render(active.scene, active.camera);
}

async function init() {
  const A = await loadStage('assumptions.json');
  LABEL = A.label;
  $('banner').textContent = LABEL;
  renderer = new THREE.WebGLRenderer({ antialias: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  $('view').prepend(renderer.domElement);
  window.addEventListener('resize', resize);
  document.querySelectorAll('#tabs button').forEach((b) => (b.onclick = () => openTab(b.dataset.tab)));
  resize();
  requestAnimationFrame(loop);
  await openTab('s2');
}
init().catch((e) => { console.error(e); status(`Could not load: ${e.message}`); });
