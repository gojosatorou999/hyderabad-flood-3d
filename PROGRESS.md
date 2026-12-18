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

## Rules for the next stages (agreed with the reviewer, 18 Dec 2026)
- **3D-2 (drains):** not before a real GHMC pipe network is found. A demo is allowed only with a drain layer labelled "assumed, synthetic, not GHMC data" where the panel can see it, and that layer must not feed any score.
- **3D-3 (street level):** not before LiDAR or a DSM finer than about 10 m exists. Without one, a street-level view would only be the 150 m grid redrawn, which would mislead.
- **3D-4 (CFD):** not before 3D-2 and 3D-3 exist and a hotspot with real surveyed geometry is chosen.
- **Every stage:** keep the honesty rules, don't invent buildings, and send code and tests to @flood3d at each checkpoint.
