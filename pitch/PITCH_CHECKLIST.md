# Pitch-laptop checklist (3D viewer)

Do this **tonight, on the laptop you will present from**, in the browser you will present with. Write your name and the time next to each tick.

## 1. Get the files (needs internet, do it before turning wifi off)
- [ ] The repo `gojosatorou999/hyderabad-flood-3d` is **private**. Either the owner adds your GitHub account as a collaborator, or downloads it as a ZIP and copies it over.
- [ ] `git clone https://github.com/gojosatorou999/hyderabad-flood-3d.git`, or unzip it.
- [ ] `git checkout pitch-2026-12-19`, the exact build that was tested and approved. `main` also contains the stage prototypes on a separate page; the pitch viewer itself is unchanged.
- [ ] `python3 --version` prints a version. If macOS asks to install the command line tools, do it now, while you have internet.

## 2. Wifi off test
- [ ] Turn wifi **off**.
- [ ] `cd hyderabad-flood-3d`, then `python3 -m http.server 8766 -d viewer`.
- [ ] Open http://localhost:8766 in the browser you will present with. Opening `index.html` by double-click does **not** work: browsers block it.
- [ ] No red "Could not load data" message. The terrain appears within a few seconds.
- [ ] Visible without scrolling: the "Prototype, not a warning system" badge and the red "3D gate G0 not met" box.
- [ ] Scroll the left panel: the red "Real-flood check (Oct 2020): FAIL" box and the data credits are there.
- [ ] 13–14 Oct 2020: Play runs smoothly. Pause. Drag the time slider.
- [ ] Switch to AI surrogate v4, then "Deepest during storm", then back.
- [ ] Hover over a blue area: the box shows the true depth and "Model value for the whole 150 m cell".
- [ ] Hover over a lake: it says "normal lake water is not counted".
- [ ] The "5 km (1 km blocks)" scale bar shows in the south-west corner.
- [ ] Height slider ×1 to ×10 and back to ×3.
- [ ] Rotate (drag), pan (right-drag or two fingers), zoom (scroll or pinch).
- [ ] Projector or external screen: the page still fits (about 1280 × 800 or larger).

Tested by: ____________  Time: ________  Browser: ____________

## Optional: the real 3D map (`map.html`)
- [ ] It is **not** in the pitch tag and **needs internet**. The main viewer is the fallback if the venue wifi fails. Only use it if this whole checklist has been re-run on that commit, with wifi on.

## 3. Backup if the live page fails
- [ ] `pitch/backup_oct2020_3d.mp4` (26.8 s) plays offline **in the player on the pitch laptop** (QuickTime or VLC). It shows 13–14 Oct 2020 in simulation from +24 h to +50 h, then the AI surrogate, then the deepest water. It ends with a 6 s closing card: prototype, G0 not met, the Oct 2020 FAIL, and the limits. The card is also `pitch/closing_card.png`.
- [ ] Stills: `pitch/still_oct2020_sim.png` and `pitch/still_oct2020_ai_peak.png` are in the slides or on the desktop.
- [ ] Recorded on 18 Dec 2026 on a Windows PC (Chrome, 1440 × 900), with the code in commit `a9a89d5`. Re-record on the Mac if the page changes.

## 4. Say aloud during the demo
- Scores are against **our simulator**, not real floods. The Oct 2020 real-flood test fails.
- Each cell is 150 m. Features smaller than that, such as underpasses and small drains, are not resolved.
- The 5 km scale bar is true where it sits, at the front edge. Perspective makes the far side of the city look smaller.
- Teal = water inside a nala, below street level. The nala depths are burned into the elevation as a modelling assumption, not surveyed. The 20–36 % in-channel share comes from that assumption, not from real drain data.
- No buildings are drawn, because we have no footprints.
- If you turn on the magenta demo layer (off by default): it is "503 mapped OpenStreetMap waterway segments around the domain", not "503 nalas" and not GHMC data. It comes from the same OSM source as the model's burned-in channels, so the lines matching the teal water is **not** a check.
- Next step: real drain data (GHMC) and finer elevation (LiDAR), before any street-level or drain model.
