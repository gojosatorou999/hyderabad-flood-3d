# Progress (3D)

The plan and its gates are in `docs/HYDERABAD_3D_FLOOD_MODEL_GUIDE.md`. The 2D model lives in vishnu601/hyderabad-flood-surrogate (commit 3df272e used here).

## Stage 3D-1: 3D visualisation (18 Dec 2026)
**Scope decision.** Gate G0 is only partly met: CSI 0.89 vs the simulator passes, but wet-cell RMSE 0.14 m is above 0.08 m and the Oct 2020 real-places test fails. 3D-2/3/4 also need data nobody has yet (GHMC drain network, LiDAR/drone, buildings). So only the viewer was built. It adds no physics.

**Built.**
- `scripts/export_viewer_data.py` exports from the 2D repo: ground (`dem_m`) and simulator bed (`bed_m`) as uint16 dm, domain and lake masks, the 2D demo storm frames and base map, the test score summary, and the 2D commit.
- `viewer/` holds the static three.js page (r187 vendored, offline). It has a storm picker, Simulation/AI switch, water now vs deepest during the storm, play and time slider, rain bars, height exaggeration ×1–10, hover depth (simulator and AI) with the nearest named place, a compass, and the flooded area.

**Findings while building.**
1. The simulator measures depth from `bed_m`, which is up to 24 m below `dem_m` in burned nala cells. Water surface = bed + depth.
2. **20–36 % of wet cell-frames per storm are water inside a channel, below street level** (`check_viewer_data.py` INFO lines). Drawn in the normal depth colours, they would look like street flooding along every nala. They are now drawn at street level in teal, with their own legend entry. The stats line gives both totals: the flooded area as scored (all non-lake cells ≥ 0.15 m) and the part above street level. Example: 13–14 Oct 2020, simulation, 37 h in: 265.5 km² in total, 210.3 km² above street level.
3. Water drawn at max(bed + depth, ground) can never be below the terrain. Ground and water share one exaggeration factor, and the page says to read depth from the colours.

**Checks.**
- `check_viewer_data.py`: ALL CHECKS PASS (height round trip ≤ 0.05 m, bed ≤ ground, orientation, 10 storms × sim/AI frame counts, lakes dry).
- Browser test (Playwright, Chrome, 1440 × 900, Intel UHD graphics): no console errors. Hover, AI switch, peak view, storm switch, play and exaggeration all work. One frame (depth update + draw) takes **11.2 ms**. Playback looked slow only because the test window was throttled to 1 animation frame per second; that was measured separately.

**Not done / known limits.**
- No buildings (no footprints).
- No velocity arrows (the 2D runs save speed only, not u/v; guide Part E item 3).
- No drain fullness (needs 3D-2).
- 150 m cells: areas, not streets.

**Review round 1** (Flood 3D Reviewer, @flood3d in agentes.chat; it reviewed the written description, not the code). Verdict: APPROVE WITH CHANGES.
- Applied:
  - "G0 not met" box next to the source switch;
  - Simulation labelled "not yet validated against real floods" and AI labelled "AI surrogate v4";
  - ±0.14 m note and "shallow bands indicative";
  - the 0.05 m drawn vs 0.15 m flooded cut-off explained;
  - the < 150 m features (underpasses, small drains) note;
  - nala source and date (OSM, 17 Dec 2026, burned in, assumed);
  - both area figures side by side ("as scored" and "above street level");
  - `heights ×N` in the stats line;
  - hover says "true, not exaggerated", "~" and "model value for the whole 150 m cell", plus the channel bed depth;
  - the peak view says "maximum over the whole storm, not one moment";
  - no-buildings caption.
- New checks (PASS): cell (0,0) corner at x = 201450, y = 1954800 with the same transform as the 2D demo; Hussain Sagar (17.4239 N, 78.4738 E, assumed reference point) falls on lake cells.
- Not applied: running from `file://`. Chrome blocks ES modules and `fetch` from local files, so a local server is required; the README says so and says to test on the pitch laptop.
- Lake drawing: lake vertices have depth 0, but the interpolated edge of a wet neighbour reached up to half a cell into a lake.

**Review round 1b.** APPROVE WITH CHANGES; the reviewer accepted the `file://` reasoning.
- Fixed: a per-vertex lake flag; the water shader discards the lake half of edge triangles. Checked visually at Osman Sagar and Himayat Sagar: water stops at the shoreline. No console or shader errors.
- Also: "not surveyed" on the channel hover; "colours are per cell, blended at cell edges".
- Already in place: lake hover says "normal lake water is not counted"; training storms are labelled in the picker and the scores box.
- Pitch-day risk (reviewer): run `python -m http.server` on the pitch laptop with wifi off the night before. Have a screen recording as backup.
- Pitch wording (reviewer): the 20–36 % in-channel share comes from the burned-in nala assumption, not a fact about real Hyderabad drains.
- Final verdict round 1c: APPROVE.

## 3D-1 pitch checks (18 Dec 2026)
- **Scale bar.** A 5 km bar of 1 km blocks lies on the terrain near the south-west corner and follows the height exaggeration, so it stays true in perspective. Its label follows the bar on screen and hides when the bar is off screen.
- **No internet needed (checked here, not on the pitch laptop).** A full browser session listed every resource it loaded: the page, three.js, config, city layers, storm frames, and the AI switch. **0 requests went anywhere but the local server.** The favicon 404 is silenced. No console errors.
- **Backup recording.** `pitch/backup_oct2020_3d.mp4` (20.8 s, 1.5 MB, H.264) shows 13–14 Oct 2020 in simulation (+24 h to +50 h, every hour), then the AI at +37 h, then the deepest water over the storm. Two stills are in `pitch/`. Recorded in Chrome at 1440 × 900 on Windows.
- **Still to do by the team:** the wifi-off test on the actual pitch laptop (`pitch/PITCH_CHECKLIST.md`). It can't be done from this PC.
- **Reviewer checkpoint 2: APPROVE.** Its should-fix was that the FAIL box was not in the backup video. Done: the video now ends with a 6 s closing card (`pitch/closing_card.png`) showing the prototype badge, G0 not met, the Oct 2020 FAIL, the scores-vs-simulator line, the 150 m limit, the teal and burned-in assumption, no buildings, and next steps. The video is now 26.8 s. The checklist adds: play the video in the pitch laptop's own player, and say the scale bar is true at the front edge.

## Reviewer task list, 19 Dec 2026 (no accounts, RTIs or licence decisions)

1. **OSM counts** (`data_audit/osm_counts.md`; one combined Overpass `out count` query):
   - waterways: drain 215, canal 71, stream 165, river 52, so **503 pieces**;
   - waterway culverts: 129; `man_made=storm_drain` and `man_made=culvert`: 0;
   - buildings: 800,760, of which height 179 and levels 1,916 (≤ 0.26 %).
   - Verdict: enough nala geometry for an illustrative 3D-2 layer (reviewer's rough bar: 20). OSM heights cannot support buildings. OSM has no inlet or manhole data.
2. **Terrain check** (`data_audit/terrain_check.md`): repeated the 2D build (bilinear to 30 m on the same origin, 5 × 5 mean, p20 in built-up cells) on the public GLO-30 tile.

   | Cells | mean diff | p95 abs | max abs |
   |---|---|---|---|
   | non-built (89,648) | 0.000 m | 0.000 m | 2.17 m |
   | built-up (28,048) | −0.013 m | 0.000 m | 12.2 m |

   The maxima are bridge cells, which the 2D build interpolated. Verdict: **clean**, so 3D-3 can start from the same ground as 3D-1 when finer terrain exists.
3. **3D-2 illustrative OSM nala layer**:
   - Files: `viewer/data/demo_drains/osm_nalas.json`, built by `scripts/build_demo_drains.py` (503 lines, 14,093 points, 241 kB).
   - Behaviour: checkbox off by default; a red, non-closable, sticky banner with the reviewer's exact text; its own legend entry; magenta lines.
   - Rendering: drawn after the transparent water so they are not tinted away; clipped to the grid; heights interpolated from the ground mesh.
   - Isolation: the export now records SHA-256 for all 28 data files, and gzip mtime=0 keeps re-exports byte-identical.
   - Tests: `check_viewer_data.py` demo tests 1a–4 PASS. A deliberately broken banner was caught, so the test is not vacuous. `browser_check_demo.py` (headless Chrome): 13 checks PASS. Stats, scores, time and six hover depths are identical with the layer off and on; the banner stays while scrolling and when the storm changes; it hides when the layer is off; no console errors.
   - Screenshot: `data_audit/demo_drains_banner.png`.
4. **Next-steps slide**: `pitch/next_steps_slide.png` / `.md`, text only; it says "Nothing on this slide is built yet".

Not started, per the reviewer: 3D-3 street view, a buildings layer, 3D-4 CFD, anything needing the real pipe network.

**Reviewer checkpoint 3: APPROVE WITH CHANGES.** Applied:
- Must-fix: the banner claimed "Depths and capacity are assumed", but the layer holds none. It now reads "ILLUSTRATIVE: mapped OpenStreetMap waterway lines only, not GHMC data. No depth, width or capacity is modelled. Not used in any score or prediction." It is updated in `app.js`, `build_demo_drains.py` and `osm_nalas.json`; tests 2a and 4 tie them together.
- The legend adds "same OSM source as the model's burned-in channels, so this is not a check".
- Wording: "503 mapped waterway segments", and counts are "around the domain".
- The terrain verdict now says "reproducible, not a terrain accuracy check".
- Test 3 now scans every `.py`, `.c`, `.sh` and `.ipynb` file in the 2D repo, not only `scripts/` and `sim/`.

**Code freeze for the pitch** (reviewer's recommendation). The optional "Oct 2020 places as hit/miss markers" layer waits until after the wifi-off laptop test.

## Stage prototypes 3D-2 / 3D-3 / 3D-4 with mock data (19 Dec 2026)
The team's decision: build quick prototypes of the later stages with Lia's data (`../hyderabad-3d-data`) plus mock data, with no large downloads (the 13.5 GB height tiles stay undownloaded), everything on `main`, ready for Vercel. The reviewer approved the plan with 13 changes, which are all applied. The pitch build is the tag `pitch-2026-12-19`.

**Common setup** (`stages/common.py`, `configs/stages_assumptions.yaml`):
- **Tiles:** A, B, C, each 1.5 km, exactly 10 × 10 cells of the 150 m grid, with checked corner transforms. They were picked near GHMC waterlogging points; that list is used for selection only and is never shown or shipped.
- **Real inputs:** GLO-30 ground (30 m, bilinear), Open Buildings v3 footprints at confidence ≥ 0.7 (A 4,996, B 7,883, C 6,968), OSM roads and waterways, and OSM heights for 41, 8 and 54 buildings.
- **Mock inputs:** all other building heights (an area rule, drawn in a different colour), road and channel widths and depths, kerbs, pipes and storms.
- **Cell size 10 m, not 5 m:** this laptop (i5-10310U, busy with other apps) took 27–37 ms per step at 5 m even after moving to PyTorch. At 10 m a 3 h storm takes 45 s.

**3D-2 drains** (`stages/network.py`, `coupled.py`, `s2_run.py`, `test_s2.py`):
- **Solver:** simplified 1D local-inertial pipes with a Preissmann slot (not SWMM). Node volume is the state, so mass is exact.
- **Exchange:** Chen et al. weir/orifice exchange, using the smaller of the two laws, so there is no jump at the handover.
- **Tests, 7 PASS:**
  - still water;
  - Manning normal depth (depth error 0.0 %);
  - clog = 1 gives zero exchange;
  - surcharge pushes water back onto a street that got no rain;
  - a puddle drains within 0.4 % of the inlet law;
  - the slot fill head rise equals Q t / (A_mh + b L);
  - the per-cell cap holds.
- **Fixes from reviewer P1:**
  - links shorter than 15 m merged (5 merged; the shortest is now 19.2 m);
  - time step ≤ 0.7 L_min / c (largest c·dt/L = 0.70);
  - per-cell inflow cap;
  - limiter and slot-storage diagnostics;
  - outfalls raised to the channel bed (34 of 48 were below it);
  - flap gates on outfalls (assumed).
- **Findings:** the first summary mixed outfall discharge into "back out". After the split, nala backflow was about 31,600 m³, an artefact of submerged mock outfalls, hence the flap-gate assumption. The surcharge cap (0.5 vs 1.0) changed nothing, so it does not control the results.
- **Final runs** on Tile A (90 mm in 2 h, a design storm shape; budget error ≤ 1e-5 % in all 5 cases; about 218 s each):

  | Case | Peak flooded (≥ 0.15 m) | Street → pipes | Surcharge → street | Pipes → waterways | Manholes spilling |
  |---|---|---|---|---|---|
  | surface only | 0.263 km² | – | – | – | – |
  | pipes, clog 0 | 0.249 km² | 26,994 m³ | 19,222 m³ | 3,562 m³ | 48 |
  | pipes, clog 25 % | 0.249 km² | 23,370 m³ | 15,592 m³ | 3,680 m³ | 49 |
  | pipes, clog 50 % | 0.250 km² | 20,387 m³ | 12,470 m³ | 3,917 m³ | 48 |

  - **Limiter:** 3.6 % of manhole-steps; it refused about 3,700 m³ of requested outflow. Nothing is lost, but the limiter does shape some flows. This is a known limit of the explicit scheme at this time step.
  - **Slot:** peak fictitious slot storage about 220 m³; largest c·dt/L 0.70.
  - **Reading:** the MOCK pipes are small for this storm, which says nothing about real drains.

**3D-3 street level** (`stages/s3_sims.py`, `s3_train.py`):
- **Runs:** 36 mock hi-res runs (12 design storm shapes × tiles A, B, C), 10 m cells, with the 2D model's drain sink. All budgets close (largest error 0.00000 %). They took 23 min with 4 in parallel.
- **Model:** a U-Net (16/32/64) trained on 580 frames from tiles A and B. Inputs: the 150 m block average spread back onto the 10 m grid, plus ground, relief, height above the block minimum, footprints, roads and channels. 1,500 steps, 14 min on the CPU.
- **Held-out Tile C,** 302 frames, scored against the MOCK hi-res simulator with mock storms (closed-loop check, not skill):

  | Method | CSI ≥ 0.15 m | Wet RMSE | Volume error |
  |---|---|---|---|
  | U-Net | 0.351 | 0.329 m | 43.2 % |
  | **U-Net + volume correction** | **0.368** | 0.327 m | 0.0 % |
  | bilinear | 0.046 | 0.388 m | 44.0 % |
  | bathtub | 0.291 | 0.415 m | 0.1 % |

  The raw U-Net lost 43 % of the volume. Per-cell volume correction fixes that and gives the best CSI, but the margin over the physically simple bathtub baseline is small. With one held-out tile and 24 training runs, this shows no generalisation.
- **ILLUSTRATIVE extra:** the downscaler applied to the real 2D surrogate output (13–14 Oct 2020 peak). No street truth exists for it.

**3D-4 "ROM method demo (analytic stand-in, no CFD)"** (`stages/s4_rom.py`):
- **Setup:** an abstract underbridge (140 m, 10 m wide, sump 4.5 m). Snapshots come from our own smooth formulas (a level pool after 15 min, plus an illustrative log-law velocity).
- **Model:** 40 training snapshots, POD with 7 modes (99.2 % of the variance), a Gaussian process per mode.
- **Held-out error:** 1.8–30 % on 5 cases, worst where the pump nearly matches the inflow. This only shows that POD + GP can interpolate our formulas.
- **First attempt:** errors up to 39 % because the formulas had kinks (volume cap, wet/dry switch). Making them smooth and scaling the depth and velocity blocks helped.

**Page** (`viewer/stages.html`, `stages.js`):
- four tabs, a red banner, an in-canvas watermark, real and mock heights in different colours, and an assumptions table generated from the YAML;
- not linked from the pitch viewer.

**Checks:**
- `scripts/check_stages.py`: assumptions single source (67 keys), tile alignment, pitch files byte-identical, no links or imports, one load path, label wording, no Hyderabad place names or GHMC data, 7 physics tests, all budgets. ALL PASS.
- `scripts/browser_check_stages.py` (headless Chrome): 13 checks, ALL PASS, with screenshots in `docs/stages/`.
- Error fixed along the way: the assumptions text first said the tiles were "picked near waterlogging reports", which implied known flood sites. Reworded.

**Deploy:** `vercel.json` (static, `outputDirectory: viewer`) and `.vercelignore`. Not deployed; going public is the team's decision (data licences are in the README).

**Reviewer P2: APPROVE WITH CHANGES.** Applied:
1. **The Oct 2020 downscale is not mock data,** so it now sits behind a toggle that is off by default. Its own warning says it uses the AI surrogate v4 output, which FAILED the real-flood check (10/15, no better than random), that G0 is not met, and that no street truth exists.
2. **Tile C was used for a design choice** (the volume correction was added after seeing its score). The page says so, and leave-one-tile-out folds were run (train on two tiles, test on the third):

   | Test tile | U-Net CSI | Bathtub CSI | Bilinear CSI | U-Net + correction CSI | U-Net volume error |
   |---|---|---|---|---|---|
   | A | 0.344 | 0.257 | 0.002 | 0.357 | 38.7 % |
   | B | 0.343 | 0.247 | 0.005 | 0.366 | 38.0 % |
   | C | 0.351 | 0.291 | 0.046 | 0.368 | 43.2 % |

   The U-Net beats the bathtub by about 0.06–0.10 CSI on every tile, and loses about 40 % of the volume without correction. All of this is against the mock simulator, with the same storm shapes on every tile.
3. **Every tile saw the same 12 storm shapes,** so a held-out tile tests a new neighbourhood, not a new storm. Stated on the page.
4. **3D-4 formulas were smoothed after the first 39 % errors,** which flatters the method (real CFD has sharp fronts). Stated on the page.
5. **Wording:**
   - the raw U-Net is the headline row, and the volume-corrected row is shown separately as "exact by construction here";
   - the narrow margin over the bathtub is stated;
   - in real use the correction would carry the 2D model's error;
   - the page warns not to compare these numbers with the 2D CSI 0.89;
   - the ROM shows the longest arrow's speed in m/s;
   - the flap-gate assumption is stated in the 3D-2 tab.
- **Reviewer guidance for the pitch:** show the main viewer, and show `stages.html` only if the panel asks how the full system would work, as a method demo. Keep Vercel Deployment Protection on until the data terms are decided. Stop adding prototype scope: the real gaps are data (GHMC pipes, finer terrain, observed flood points).

## Rules for the next stages (agreed with the reviewer, 18 Dec 2026)
- **3D-2 (drains):** not before a real GHMC pipe network is found. A demo is allowed only with a drain layer labelled "assumed, synthetic, not GHMC data" where the panel can see it, and that layer must not feed any score.
- **3D-3 (street level):** not before LiDAR or a DSM finer than about 10 m exists. Without one, a street-level view would only be the 150 m grid redrawn, which would mislead.
- **3D-4 (CFD):** not before 3D-2 and 3D-3 exist and a hotspot with real surveyed geometry is chosen.
- **Every stage:** keep the honesty rules, don't invent buildings, and send code and tests to @flood3d at each checkpoint.

## City map and 3D buildings in the main viewer (19 Dec 2026)
The team asked for a Hyderabad OSM map with 3D buildings in the 3D view.
- **Map:** `scripts/export_city_map.py` draws the map itself (8192 × 7835 px, 6.72 m/px, cell centre to cell centre, so it lines up with the terrain mesh). Sources:
  - OpenStreetMap major roads (13,159 ways; one Overpass query, cached);
  - nalas and rivers (Lia's OSM file);
  - water bodies (Lakeer OSM extract, as a fallback);
  - 2,174,092 Open Buildings footprints (confidence ≥ 0.7).

  No map tiles were scraped (the OSM tile policy forbids bulk downloads), and the viewer stays offline: 0 external requests in the browser test.
- **3D:** the 249,091 largest footprints (≥ 204 m²) as oriented boxes in one instanced mesh, following the height exaggeration. Heights are REAL for 1,424 buildings (OSM height or levels × 3 m) and ASSUMED for all others (area rule, 2–5 storeys), in different colours with a legend. The page says the buildings are context only and not in the flood model.
- **Gaps:** the Overpass servers returned 502/504 for most queries. Minor streets came through for 1 of 16 areas, and railways and parks are missing. The map label says so, generated from the layers actually drawn.
- **Fixed along the way:**
  - a first label claimed railways and parks that were not drawn;
  - 909 boxes fell just outside the grid (the lat/lon query box is larger), now filtered;
  - a credit rewording broke the demo layer's credit test, now reworded.
- **Checks:** `check_viewer_data.py` ALL PASS (5 new city checks); `browser_check_city.py` ALL PASS (about 24 fps headless, 0 console errors, 0 external requests); `browser_check_demo.py` and `check_stages.py` still pass.

## Real 3D map with place search (19 Dec 2026)
The team asked for a real 3D map where you can pick a place and view it: `viewer/map.html`, linked from the main viewer.
- **Map:** MapLibre GL JS 6.23.0 (vendored), OpenFreeMap tiles with 3D buildings, AWS Terrain Tiles for relief. This page needs internet; the main viewer does not.
- **Water:** the same storm frames, depth bands and teal channel rule as the main viewer, placed by the grid's four corners (position error 6 m mean, 19 m max, plus up to 4 m of corner rounding; the page says ±25 m). MapLibre's default perspective warp gave 24 m mean and 37 m max, so `setWarp('flat')` is set.
- **Bug fixed:** with terrain on, MapLibre caches the draped ground and never clears it for canvas sources. The water was missing on first load and frozen during Play until the camera moved. `refreshDrape()` clears the cache on every redraw.
- **Slow networks:** the page waited for every outside tile before adding the water, so one stuck tile blocked it for ever. It now waits only for the map style, and after 15 s without one it says so and points to the offline viewer.
- **Also fixed:** an open popup kept the old depth when the time changed; on phones the map sat far below the controls.
- **Checks:** `browser_check_map.py` ALL PASS, including pixel checks with the camera still; both fail when the fix is removed. A fixed 1.2 s wait in `browser_check_stages.py` was too short on one run; it now waits for the view itself.
- **Reviewer (@flood3d, from the written description only):** approve with changes. Done:
  - an always-visible label on the map (prototype, 150 m cells ±25 m, buildings not in the model);
  - from zoom 14, cell edges, fading water and a "zoom out" hint;
  - solid buildings: the map style drew them 80 % opaque, so water tinted the roofs (pixel test added);
  - popups say "area of", "150 m model cell", "not observed", and round to 0.1 m;
  - notes in the pitch checklist and README on internet use and tile terms.

  Not applied here: the building-height legend and the partial-minor-streets note. They concern the offline city map (which already states both), not this page's OpenStreetMap tiles.
- **Reviewer guidance for the pitch:** present from the tag `pitch-2026-12-19`. Treat this page as optional.
