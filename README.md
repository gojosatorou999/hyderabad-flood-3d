# Hyderabad flood model: 3D view (prototype)

A 3D viewer for the Hyderabad flood model in
[vishnu601/hyderabad-flood-surrogate](https://github.com/vishnu601/hyderabad-flood-surrogate).
It shows the city's terrain, and on top of it the water from the physics simulator or the AI surrogate,
every 15 minutes, on the same 150 m grid.

This is **stage 3D-1 (3D visualisation)** of the plan in `docs/HYDERABAD_3D_FLOOD_MODEL_GUIDE.md`.
It changes no physics and no model. It is a **prototype, not a warning system**.

## Run it

The page works offline (no internet needed). It must be served by a local web server: opening `index.html` directly (`file://`) does not work. Chrome blocks the module scripts and the `fetch` calls that load `viewer/data/`. Python's built-in server is enough. Test it on the pitch laptop beforehand.

```bash
python3 -m http.server 8766 -d viewer     # Mac / Linux
python -m http.server 8766 -d viewer      # Windows
```

Open http://localhost:8766.
- Drag to rotate, right-drag to pan, scroll to zoom.
- Hover for the depth at a point, from both the simulator and the AI.

The pitch build is the git tag **`pitch-2026-12-19`** (`git checkout pitch-2026-12-19`). `main` adds the stage prototypes (below) but does not change the pitch viewer: the tests check that `index.html`, `app.js` and their data are unchanged and do not link to the prototypes.

## Real 3D map with place search (`viewer/map.html`)

Open http://localhost:8766/map.html, or use the link at the top of the main viewer. **It needs internet** for the map tiles; the main viewer stays offline.
- **Map:** an OpenStreetMap map (OpenFreeMap tiles) with 3D buildings and real terrain, and the model's water on top.
- **Places:** type one of 1,332 names or use a quick button. The map flies there and shows the model's depth. Click anywhere for the depth at that point.
- **Controls:** storm, simulation or AI, time, play, deepest water, water opacity, buildings, terrain exaggeration.
- **Limits:** each water square is one 150 m model cell, not a street, and is placed within about 25 m of its true position. A label on the map always says so. Up close the water fades, the cell edges appear, and water never colours a building. The flood model does not include buildings. Many building heights are not tagged in OpenStreetMap.
- **Code:** MapLibre GL JS 6.23.0 is vendored in `viewer/vendor/maplibre/`. `refreshDrape()` in `map.js` uses a MapLibre internal, so run the test after updating the library.
- **Test:** `python scripts/browser_check_map.py` (screenshots in `docs/map/`).

## Stage prototypes: 3D-2, 3D-3, 3D-4 (`viewer/stages.html`)

A separate page, open at http://localhost:8766/stages.html. It is **not linked from the pitch viewer**. Every tab carries a red banner: "PROTOTYPE WITH MOCK DATA. Locations are real, values are not… Not a warning system. Not used in any score." The 3D view also carries a watermark. Every assumed value is in `configs/stages_assumptions.yaml`, which also generates the page's Assumptions tab.

| Tab | What it shows | Real inputs | Mock / stand-in |
|---|---|---|---|
| **3D-2 Drains (method demo)** | Tile A (1.5 km, 10 m cells): street water coupled to a pipe network. Manholes are coloured by how full the pipes are, and spilling manholes are shown. Cases: surface only, and pipes with inlets 0 / 25 / 50 % clogged. | GLO-30 ground, Open Buildings footprints, OSM roads and waterways | the pipe network (collectors along major roads), pipe sizes and depths, inlet coefficients, the storm shape. The solver is simplified local-inertial with a Preissmann slot, not SWMM. |
| **3D-3 Street level (method demo)** | A downscaler from 150 m to 10 m on held-out Tile C. It is compared with bilinear and bathtub baselines and with the mock hi-res simulator. There is also an ILLUSTRATIVE downscale of the real 2D output for Oct 2020. | as above, plus the 2D model's CN and drain capacity | 36 mock hi-res runs (design storm shapes), building heights where OSM has none. Scores are a closed-loop check, not skill. |
| **3D-4 ROM method demo (analytic stand-in, no CFD)** | An abstract underbridge with no real place. Inflow and pump sliders drive a POD + Gaussian-process reduced-order model live in the browser. | none | everything. Snapshots come from our own formulas, and the velocities are illustrative. |

Rebuild everything:
```bash
python -m stages.common          # tile layers from ../hyderabad-3d-data (streams the 633 MB Open Buildings file once)
python -m stages.s2_run          # 3D-2: four coupled runs on Tile A (~4 min on a 4-core laptop)
python -m stages.s3_sims         # 3D-3: 36 hi-res runs (~35 min)
python -m stages.s3_train        # 3D-3: downscaler + baselines + viewer data
python -m stages.s4_rom          # 3D-4: POD + GP
python scripts/check_stages.py   # assumptions, isolation, labels, physics tests, water budgets
python scripts/browser_check_stages.py   # headless Chrome run of every tab, with screenshots in docs/stages/
```
GHMC/TGRAC layers (licence unclear) are used only to pick tile locations. They are not drawn, shipped or committed, and the tiles are called A, B, C on purpose.

## Deploy on Vercel (static, no build)

`vercel.json` serves the `viewer/` folder as a static site: framework "Other", `outputDirectory: viewer`, no build step. The `.gz` data files are served as `application/octet-stream`, and the pages send `X-Robots-Tag: noindex`.

1. In Vercel: **Add New → Project → Import** `gojosatorou999/hyderabad-flood-3d`. The repo is private, so allow Vercel's GitHub app to see it. Keep the preset "Other" and leave the build settings empty, since `vercel.json` sets them.
2. Deploy. `/` is the pitch viewer, `/map.html` is the real 3D map and `/stages.html` is the prototypes page.
3. Use Git deploys, not `vercel deploy` from the command line: the CLI upload limit on the free Hobby plan is 100 MB, and `viewer/` is close to that.
4. After the first deploy, open `/` and check that the storms load. If you see "Could not load data", look in the browser's network tab for a `.gz` response with `Content-Encoding: gzip`; tell us and we will rename the files.
5. **Before making it public**, decide on the data terms. `/map.html` also loads OpenFreeMap tiles and AWS Terrain Tiles from their public servers; the team should read their usage terms. A public site republishes OpenStreetMap-derived data (ODbL: attribution and share-alike), Google Open Buildings (CC BY 4.0: attribution) and the Copernicus DEM (attribution). The credits are on both pages. To keep it to the team, turn on Vercel **Deployment Protection** (Vercel Authentication or a password) in the project settings.

## What it shows

| Element | Source | Notes |
|---|---|---|
| Terrain | `dem_m` from `static_layers_150m.nc` (Copernicus GLO-30, bridges removed, 20th percentile in built-up cells) | 368 × 352 cells of 150 m, EPSG:32644, EGM2008. Height exaggeration ×1–10 (default ×3). |
| Ground colour | the 2D demo's `base.png` (hillshade, lakes, outside-domain dimming) + OSM nalas | – |
| Water | the 2D demo's storm frames (uint8, 2 cm steps, lakes set to 0) | Water surface = simulator bed (`bed_m`) + depth. The same six depth bands and colours as the 2D demo. |
| Teal water | water still inside a nala or channel, below street level | Drawn at street level so it stays visible. 20–36 % of wet cell-frames per storm (see the checks). |
| Scores | `runs/model/test_summary.csv` and the per-storm scores in `meta.json` | **Against our simulator, not real floods.** The Oct 2020 real-places test (FAIL) is stated on the page. |

**City map and 3D buildings** (`scripts/export_city_map.py` → `viewer/data/city/`, 12 MB):
- **Default map:** a city map (about 6.7 m per pixel) drawn here from OpenStreetMap data (roads, water, nalas) plus 2.17 million Google Open Buildings footprints. It is not scraped map tiles, so it works offline and respects the OSM tile policy. "Hillshade" switches back to the old base map.
- **3D buildings:** the 249,091 largest footprints (≥ 204 m²) as oriented boxes. Heights come from OSM for 1,424 of them (grey, REAL); all others are ASSUMED from the footprint area (tan). The boxes use the same height exaggeration as the terrain.
- **Buildings are context only:** the 150 m flood model does not include them, so water can appear to pass through them.
- **Gaps:** when the map was built (19 Dec 2026), the Overpass servers were overloaded, so minor streets came through for only 1 of 16 map areas, and railways and parks are missing. Re-run the script later to fill them; downloads are cached in `data_audit/raw/osm_city/`.
- **Test:** `scripts/browser_check_city.py` (headless Chrome) runs the switch and toggle and checks for console errors and requests outside the local server. About 24 fps with all buildings in view.

## Rebuild the data

Needs a clone of the 2D repo next to this one (or pass `--src`):

```bash
python -m venv .venv && .venv/bin/pip install numpy netCDF4        # Windows: .venv\Scripts\...
.venv/bin/python scripts/export_viewer_data.py --src ../hyderabad-flood-surrogate
.venv/bin/python scripts/check_viewer_data.py  --src ../hyderabad-flood-surrogate
```

The export copies the 2D demo files, writes the ground and bed heights (uint16 decimetres) and records the 2D repo's commit in `viewer/data/meta3d.json`.
The checks cover:
- height round-trip error ≤ 0.05 m;
- the bed is never above the ground;
- the grid orientation (row 0 north, column 0 west);
- frame counts match `meta.json`;
- lakes carry no flood depth;
- how much of each storm's water sits inside a channel below street level.

Change colours, depth bands, the default exaggeration and the playback speed in `viewer/config.json`.

## Status against the 3D guide's gates

| Gate | Status |
|---|---|
| G0 (start 3D) | **Partly met.** AI vs simulator on 8 test storms: CSI 0.89 and peak-area error −1.6 % pass. Wet-cell RMSE is 0.14 m, above the 0.08 m target. The Oct 2020 real-places test fails. Only 3D-1 (visualisation, no physics) is built. |
| G1 (after 3D-1) | Water ≥ ground everywhere by construction, checked. Hover, AI switch, peak view and storm switching tested in a browser. One frame takes 11 ms on an Intel UHD laptop GPU. |
| 3D-2 drains | **Don't start it until a real GHMC pipe network is found.** If the team wants a demo anyway, the drain layer must be labelled "assumed, synthetic, not GHMC data" where the panel can see it, and it must not feed any score. |
| 3D-3 street level | **Don't start it until LiDAR or a DSM finer than about 10 m exists.** Without one, a street-level view would only be the 150 m grid redrawn, which would mislead. |
| 3D-4 CFD | **Don't start it until 3D-2 and 3D-3 exist** and a hotspot with real surveyed geometry is chosen. |
| Every stage | Keep the honesty rules. Don't invent buildings. Send the code and tests to the reviewer (@flood3d in agentes.chat) at each checkpoint. |

## 3D-2 preview: illustrative OSM nala layer (demo only)

- **What it is:** a checkbox, **off by default**, that draws 503 mapped OpenStreetMap waterway segments (drain, canal, stream, river) in magenta on the terrain. These are pieces as mapped, not a complete network. Some are culvert pieces drawn as surface lines.
- **Not independent evidence:** the simulator's burned-in channels come from the same OSM source, so the lines lining up with the teal channel water is not a check.
- **Where it lives:** `viewer/data/demo_drains/osm_nalas.json`, built by `scripts/build_demo_drains.py`.
- **What it holds:** centreline geometry and the OSM waterway kind only. No widths, depths, capacities or pipes, and **not GHMC data**.
- **Label:** while the layer is on, a red banner that cannot be closed stays at the top of the panel: "ILLUSTRATIVE: mapped OpenStreetMap waterway lines only, not GHMC data. No depth, width or capacity is modelled. Not used in any score or prediction." The legend gains its own entry, which also says it is the same OSM source as the model's channels, so it is not a check.
- **No effect on results:** turning it on changes no depth frame, stats line or score.
- **Tests:**
  - `scripts/check_viewer_data.py` checks that every data file is byte-identical to the export, that the layer code never touches depths or scores, that no export, simulator or scoring code reads `demo_drains`, and the banner and credit wording.
  - `scripts/browser_check_demo.py` runs headless Chrome and compares stats, scores and hover depths with the layer off and on.

## Data audits (`data_audit/`)

- `osm_counts.md` (`scripts/audit_osm_counts.py`) shows what OSM holds around the domain (the lat/lon box is slightly larger than the grid):
  - 503 waterway pieces, 129 waterway culverts;
  - no storm drains or inlets;
  - about 800,000 buildings, but only 0.26 % with a height or level count.
- `terrain_check.md` (`scripts/audit_terrain.py`): away from bridges, the viewer ground equals the 5 × 5 aggregate of the public Copernicus GLO-30 tile (95th-percentile difference 0.000 m). Bridge cells differ by up to 12 m because the 2D build removed bridges. This shows the pipeline is **reproducible**, not that the terrain is accurate: GLO-30 is a surface model.

Extra packages for the audits and the browser test: `pyproj rasterio playwright` (the browser test uses the installed Chrome).

## Pitch

- `pitch/PITCH_CHECKLIST.md` has the wifi-off test to do on the pitch laptop and what to say aloud.
- `pitch/backup_oct2020_3d.mp4` is a 26.8 s screen recording ending in a closing card, the backup if the live page fails.
- `pitch/still_*.png` are two stills.
- `pitch/next_steps_slide.png` / `.md` is the text-only "next steps" slide (real GHMC drains, better terrain, observed flood points). It claims nothing built.

## Credits

Copernicus DEM GLO-30 (© DLR e.V. / Airbus, provided under COPERNICUS by the European Union and ESA); ESA WorldCover 2021;
EC JRC Global Surface Water / Google; SoilGrids (ISRIC); © OpenStreetMap contributors (ODbL); Open-Meteo;
Telangana Development Planning Society rain gauges via data.telangana.gov.in.
3D drawing: three.js r187 (MIT, `viewer/vendor/three/LICENSE`). Check each licence before any commercial use.

Model, simulator and data preparation: Vishnu, Varun and Rishanth (MGIT, Hyderabad).
