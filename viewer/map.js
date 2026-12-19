import * as maplibregl from './vendor/maplibre/maplibre-gl.mjs';

maplibregl.setWorkerUrl(new URL('./vendor/maplibre/maplibre-gl-worker.mjs', import.meta.url).toString());

const STYLE = 'https://tiles.openfreemap.org/styles/liberty';
const TERRAIN = { type: 'raster-dem', tiles: ['https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png'], encoding: 'terrarium', tileSize: 256, maxzoom: 14,
  attribution: 'Terrain: AWS Terrain Tiles (Mapzen; SRTM and other public sources)' };
const FEATURED = ['Banjara Hills', 'Jubilee Hills', 'HITEC City', 'Gachibowli', 'Kukatpally', 'Ameerpet', 'Begumpet', 'Abids',
  'Malakpet', 'Chaderghat', 'Moosarambagh', 'LB Nagar', 'Uppal', 'Mehdipatnam', 'Tolichowki', 'Golconda'];

const $ = (id) => document.getElementById(id);
const status = (t) => { $('status').textContent = t || ''; $('status').style.display = t ? 'block' : 'none'; };
async function getJSON(url) { const r = await fetch(url); if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`); return r.json(); }
async function gunzip(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
  return new Uint8Array(await new Response(r.body.pipeThrough(new DecompressionStream('gzip'))).arrayBuffer());
}
const hexRGB = (h) => [0, 2, 4].map((i) => parseInt(h.replace('#', '').slice(i, i + 2), 16));

let CFG, M3, META, PLACES, LINK, NX, NY, N, GROUND, BED, LAKE, map, marker, popup, popupTimer;
const S = { storm: null, src: 'sim', mode: 'frame', t: 0, playing: false, frames: {}, peak: {}, last: 0 };
const canvas = document.createElement('canvas');

function toMetres(u8) {
  const q = new Uint16Array(u8.buffer, u8.byteOffset, u8.byteLength / 2), a = new Float32Array(N);
  for (let i = 0; i < N; i++) a[i] = M3.zbase_m + q[i] * M3.height_scale_m;
  return a;
}

function cellAt(lon, lat) {
  const v = [1, lon, lat, lon * lon, lat * lat, lon * lat], dot = (k) => k.reduce((s, x, i) => s + x * v[i], 0);
  const c = Math.round(dot(LINK.lonlat_to_cell.c)), r = Math.round(dot(LINK.lonlat_to_cell.r));
  return c >= 0 && r >= 0 && c < NX && r < NY ? [r, c] : null;
}

const storm = () => META.storms.find((s) => s.id === S.storm);
const depthAt = (src, i) => {
  const f = S.frames[src];
  if (!f) return null;
  return (S.mode === 'peak' ? S.peak[src][i] : f[S.t * N + i]) * M3.depth_unit_m;
};

function draw() {
  const s = storm(), f = S.frames[S.src];
  if (!s || !f) return;
  const ctx = canvas.getContext('2d'), img = ctx.createImageData(NX, NY), px = img.data;
  const bins = CFG.bins.map((b) => [b[0], hexRGB(b[1])]), chan = hexRGB(CFG.channel_water_color);
  let wet = 0;
  for (let i = 0; i < N; i++) {
    const d = depthAt(S.src, i);
    if (LAKE[i] || d < CFG.min_depth_m) continue;
    if (d >= CFG.flood_threshold_m) wet++;
    let col = bins[0][1];
    for (const [t, c] of bins) if (d >= t) col = c;
    if (BED[i] + d < GROUND[i]) col = chan;
    px[4 * i] = col[0]; px[4 * i + 1] = col[1]; px[4 * i + 2] = col[2]; px[4 * i + 3] = 255;
  }
  ctx.putImageData(img, 0, 0);
  refreshDrape();
  if (popup && popup.p.isOpen()) popup.p.setHTML(popupHTML(popup.lon, popup.lat, popup.title));   // keep its depth on the shown time
  const label = S.mode === 'peak' ? 'deepest water over the whole storm' : timeLabel(s, S.t);
  $('time').textContent = label;
  $('slider').value = S.t;
  $('stats').innerHTML = `<b>${S.src === 'sim' ? 'Simulation' : 'AI surrogate v4'}</b> · ${s.name} · ${label}<br>Flooded (≥ ${CFG.flood_threshold_m} m, 150 m cells, lakes excluded): <b>${(wet * 0.0225).toFixed(1)} km²</b> · scores are vs our simulator, not real floods`;
}

// With terrain on, MapLibre drapes layers through cached ground textures. It clears that cache for style and image
// changes but not for canvas sources (6.23.0), so without this the water stays frozen until the camera moves.
// releaseAllRTT is internal to MapLibre: re-check it when updating vendor/maplibre (browser_check_map.py tests it).
function refreshDrape() {
  map.terrain?.tileManager.releaseAllRTT();
  map.triggerRepaint();
}

// Closer than the model can resolve, the water fades and the 150 m cell edges appear, so it can't pass for street detail.
const CLOSE_ZOOM = 14;
const waterOpacity = (v) => ['interpolate', ['linear'], ['zoom'], CLOSE_ZOOM, v, 17, v * 0.6];

function cellEdges() {
  const merc = ([lon, lat]) => { const m = maplibregl.MercatorCoordinate.fromLngLat([lon, lat]); return [m.x, m.y]; };
  const [tl, tr, br, bl] = LINK.corners.map(merc);
  const at = (u, v) => {
    const k = [0, 1].map((i) => (1 - v) * ((1 - u) * tl[i] + u * tr[i]) + v * ((1 - u) * bl[i] + u * br[i]));
    const p = new maplibregl.MercatorCoordinate(k[0], k[1]).toLngLat();
    return [p.lng, p.lat];
  };
  const lines = [];
  for (let c = 0; c <= NX; c++) lines.push([at(c / NX, 0), at(c / NX, 0.5), at(c / NX, 1)]);
  for (let r = 0; r <= NY; r++) lines.push([at(0, r / NY), at(0.5, r / NY), at(1, r / NY)]);
  return { type: 'Feature', properties: {}, geometry: { type: 'MultiLineString', coordinates: lines } };
}

function timeLabel(s, t) {
  const mins = t * 15, rel = `+${String(Math.floor(mins / 60)).padStart(2, '0')}:${String(mins % 60).padStart(2, '0')}`;
  if (!s.start) return `${rel} from storm start`;
  const d = new Date(s.start.replace(' ', 'T') + ':00');
  d.setMinutes(d.getMinutes() + mins);
  const p = (x) => String(x).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())} (${rel})`;
}

async function loadStorm(id) {
  S.storm = id; S.playing = false; $('play').textContent = 'Play';
  const s = storm();
  status(`Loading ${s.name}…`);
  S.frames = {}; S.peak = {};
  for (const k of s.has_ai ? ['sim', 'ai'] : ['sim']) {
    const f = await gunzip(`data/${id}_${k}.u8.gz`);
    S.frames[k] = f;
    const pk = new Uint8Array(N);
    for (let t = 0; t < s.T; t++) { const o = t * N; for (let i = 0; i < N; i++) if (f[o + i] > pk[i]) pk[i] = f[o + i]; }
    S.peak[k] = pk;
  }
  if (!s.has_ai && S.src === 'ai') setSeg('src', S.src = 'sim');
  document.querySelector('#src button[data-v=ai]').disabled = !s.has_ai;
  $('slider').max = s.T - 1;
  let best = 0, bv = -1;
  s.rain_mm.forEach((v, i) => { if (v > bv) { bv = v; best = i; } });
  S.t = Math.min(s.T - 1, best + 4);
  $('stormInfo').textContent = `${s.split === 'test' ? 'Held-out test storm' : 'Training storm (the AI saw it)'} · rain ${s.rain_total_mm.toFixed(0)} mm (area mean) · ${s.T} frames of 15 min.`;
  status('');
  draw();
}

function setSeg(g, v) { document.querySelectorAll(`#${g} button`).forEach((b) => b.classList.toggle('on', b.dataset.v === v)); }

function flyTo(p) {
  map.flyTo({ center: [p.lon, p.lat], zoom: 15.6, pitch: 62, bearing: -25, duration: 3000, essential: true });
  if (marker) marker.remove();
  marker = new maplibregl.Marker({ color: '#dc3c3d' }).setLngLat([p.lon, p.lat]).addTo(map);
  clearTimeout(popupTimer);   // a newer pick replaces the one still flying
  popupTimer = setTimeout(() => popupAt(p.lon, p.lat, `Area of ${p.name}`), 3100);
}

function popupHTML(lon, lat, title) {
  const cell = cellAt(lon, lat);
  let html = `<b>${title || 'Selected point'}</b><br>150 m model cell containing this point (±25 m)<br>`;
  if (!cell) html += 'Outside the model area.';
  else {
    const i = cell[0] * NX + cell[1], fmt = (v) => (v === null ? '–' : v < 0.05 ? 'under 0.05 m' : `about ${v.toFixed(1)} m`);
    html += LAKE[i] ? 'Lake: normal lake water is not counted.' :
      `Water depth, our simulator: <b>${fmt(depthAt('sim', i))}</b>${S.frames.ai ? `<br>Water depth, AI copy of it: <b>${fmt(depthAt('ai', i))}</b>` : ''}<br>Model values, not observed. Both failed the Oct 2020 real-flood check.<br>${S.mode === 'peak' ? 'Deepest over the whole storm' : timeLabel(storm(), S.t)}<br>Ground in the model: ${GROUND[i].toFixed(0)} m` +
      (BED[i] < GROUND[i] - 0.1 ? '<br>Channel cell: depth is from the burned-in nala bed (assumed).' : '');
  }
  return html;
}

function popupAt(lon, lat, title) {
  if (popup) popup.p.remove();
  popup = { lon, lat, title, p: new maplibregl.Popup({ closeButton: true, maxWidth: '300px' }).setLngLat([lon, lat]).setHTML(popupHTML(lon, lat, title)).addTo(map) };
}

function nearest(lon, lat) {
  let best = null, bd = Infinity;
  for (const p of PLACES) { const d = (p.lon - lon) ** 2 + (p.lat - lat) ** 2; if (d < bd) { bd = d; best = p; } }
  return bd < 0.0001 ? best : null;
}

function wire() {
  const order = [...META.storms].sort((a, b) => (a.split === 'test' ? 0 : 1) - (b.split === 'test' ? 0 : 1));
  $('storm').innerHTML = order.map((s) => `<option value="${s.id}">${s.name} (${s.split === 'test' ? 'held-out test' : 'training'})</option>`).join('');
  $('storm').onchange = () => loadStorm($('storm').value).catch(fail);
  document.querySelectorAll('#src button').forEach((b) => (b.onclick = () => { if (b.disabled) return; S.src = b.dataset.v; setSeg('src', S.src); draw(); }));
  document.querySelectorAll('#mode button').forEach((b) => (b.onclick = () => { S.mode = b.dataset.v; setSeg('mode', S.mode); draw(); }));
  $('slider').oninput = (e) => { S.t = +e.target.value; if (S.mode === 'peak') { S.mode = 'frame'; setSeg('mode', 'frame'); } draw(); };
  $('play').onclick = () => { S.playing = !S.playing; $('play').textContent = S.playing ? 'Pause' : 'Play'; if (S.playing) { S.mode = 'frame'; setSeg('mode', 'frame'); } };
  $('opacity').oninput = (e) => map.setPaintProperty('flood', 'raster-opacity', waterOpacity(+e.target.value));
  $('bldg').onchange = (e) => { if (map.getLayer('building-3d')) map.setLayoutProperty('building-3d', 'visibility', e.target.checked ? 'visible' : 'none'); };
  $('exag').oninput = (e) => { $('exagVal').textContent = `×${e.target.value}`; map.setTerrain({ source: 'terrain', exaggeration: +e.target.value }); };
  $('legend').innerHTML = CFG.bins.map((b) => `<span><i style="background:${b[1]}"></i>${b[2]}</span>`).join('') +
    `<span><i style="background:${CFG.channel_water_color}"></i>inside a nala, below street level</span>`;
  const names = [...new Set(PLACES.map((p) => p.name))].sort();
  $('placelist').innerHTML = names.map((n) => `<option value="${n.replace(/"/g, '&quot;')}">`).join('');
  const byName = new Map(PLACES.map((p) => [p.name.toLowerCase(), p]));
  const go = () => {
    const q = $('place').value.trim().toLowerCase();
    const p = byName.get(q) || PLACES.find((x) => x.name.toLowerCase().startsWith(q)) || PLACES.find((x) => x.name.toLowerCase().includes(q));
    if (p && q) flyTo(p); else status(q ? `No place called "${$('place').value}" in the list.` : ''), setTimeout(() => status(''), 2500);
  };
  $('fly').onclick = go;
  $('place').addEventListener('keydown', (e) => { if (e.key === 'Enter') go(); });
  $('place').addEventListener('change', () => { if (byName.get($('place').value.trim().toLowerCase())) go(); });
  $('chips').innerHTML = FEATURED.filter((n) => byName.has(n.toLowerCase())).map((n) => `<button data-n="${n}">${n}</button>`).join('');
  $('chips').querySelectorAll('button').forEach((b) => (b.onclick = () => { $('place').value = b.dataset.n; flyTo(byName.get(b.dataset.n.toLowerCase())); }));
  $('home').onclick = () => map.flyTo({ center: LINK.center, zoom: 10.6, pitch: 50, bearing: 0, duration: 2500 });
  map.on('click', (e) => { const p = nearest(e.lngLat.lng, e.lngLat.lat); popupAt(e.lngLat.lng, e.lngLat.lat, p ? `Near ${p.name}` : null); });
}

function tick(now) {
  requestAnimationFrame(tick);
  const s = storm();
  if (S.playing && s && now - S.last > 250) { S.last = now; S.t = (S.t + 1) % s.T; draw(); }
}

function fail(e) { console.error(e); status(`Could not load: ${e.message}`); }

async function init() {
  [CFG, M3, META, PLACES, LINK] = await Promise.all(['config.json', 'data/meta3d.json', 'data/meta.json', 'data/places.json', 'data/maplink.json'].map(getJSON));
  NX = M3.nx; NY = M3.ny; N = NX * NY;
  canvas.width = NX; canvas.height = NY;
  const [g, b, lake] = await Promise.all(['ground_dm.u16.gz', 'bed_dm.u16.gz', 'lake.u8.gz'].map((f) => gunzip(`data/${f}`)));
  GROUND = toMetres(g); BED = toMetres(b); LAKE = lake;
  map = new maplibregl.Map({
    container: 'view', center: LINK.center, zoom: 10.6, pitch: 50, maxPitch: 80,
    attributionControl: { compact: true, customAttribution: 'Flood model: team prototype (not a warning system)' },
  });
  map.setStyle(STYLE, {
    transformStyle: (prev, next) => {
      next.sources = { ...next.sources, terrain: TERRAIN };
      next.terrain = { source: 'terrain', exaggeration: 1.5 };
      return next;
    },
  });
  map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }));
  window.floodMap = map;   // handle for the browser tests
  map.on('error', (e) => console.warn('map:', e && e.error ? e.error.message : e));
  wire();
  // 'style.load', not 'load': 'load' waits for every outside tile, so one stuck tile would hold back the water for ever
  const slow = setTimeout(() => status('The map server is not answering. Check the internet connection, or use the offline viewer (link in the panel).'), 15000);
  await new Promise((res) => map.once('style.load', res));
  clearTimeout(slow);
  // the flood layer: a canvas redrawn every frame, placed on the model grid's four corners, under the 3D buildings
  const under = map.getLayer('building-3d') ? 'building-3d' : undefined;
  // the style draws buildings 80 % opaque, so water under them would tint the roofs as if they were flooded
  if (under) map.setPaintProperty('building-3d', 'fill-extrusion-opacity', 1);
  map.addSource('flood', { type: 'canvas', canvas, coordinates: LINK.corners, animate: true });
  map.addLayer({ id: 'flood', type: 'raster', source: 'flood', paint: { 'raster-opacity': waterOpacity(+$('opacity').value), 'raster-resampling': 'nearest', 'raster-fade-duration': 0 } },
    under);
  map.addSource('cells', { type: 'geojson', data: cellEdges(), tolerance: 0 });
  map.addLayer({ id: 'cells', type: 'line', source: 'cells', minzoom: CLOSE_ZOOM, paint: { 'line-color': '#3b4a5a', 'line-width': 1.5, 'line-opacity': 0.65 } }, under);
  // 'flat' blends straight between the corners: 19 m worst error, against 37 m for MapLibre's default perspective warp
  map.getSource('flood').setWarp('flat');
  const closeUp = () => { $('closeHint').style.display = map.getZoom() >= CLOSE_ZOOM ? 'block' : 'none'; };
  map.on('zoom', closeUp); closeUp();
  await loadStorm($('storm').value);
  requestAnimationFrame(tick);
}

init().catch(fail);
