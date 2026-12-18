# Hyderabad 3D Flood Model Guide

A step-by-step plan to grow the **2D flood surrogate** (built with `HYDERABAD_FLOOD_SURROGATE_GUIDE.md`) into a **3D flood system**. It has four stages, and each one stands on its own and can be improved separately:

| Stage | Name | What you get | Retraining? |
|---|---|---|---|
| **3D-1** | 3D visualisation | Terrain, water surface, buildings and drains you can rotate and animate in the browser | No |
| **3D-2** | 1D/2D drain coupling | The underground drain and nala network connected to the surface flood: drains fill, surcharge and overflow | Yes (coupled simulations; drain graph surrogate) |
| **3D-3** | 2.5D street-level model | 1–5 m flood depth and velocity, with buildings blocking and steering the water | Yes (high-resolution simulations; downscaling surrogate) |
| **3D-4** | Full 3D CFD hotspots | True 3D flow at one or two sites (an underpass, a bridge, a junction): velocities, hazard, forces | New model (CFD + reduced-order model) |

> **Rule:** don't start 3D work until the 2D model passes its acceptance targets (2D guide, C11.7: test CSI ≥ 0.80, |peak area error| ≤ 15%, FAR ≤ 0.15, wet RMSE ≤ 8 cm). Every 3D stage takes its boundary conditions or inputs from the 2D model, so 2D errors carry into every 3D stage.

Values marked *(verify)* are Hyderabad facts or data-availability claims you must confirm. Values marked *(calibrate)* are starting points to tune against observations. Library calls marked *(check docs)* should be checked against the current library documentation before use.

---

## Contents

0. Ground rules: hardware, efficiency strategy, gates
1. Stage 3D-1: 3D visualisation
2. Stage 3D-2: 1D/2D drain coupling
3. Stage 3D-3: 2.5D street-level model
4. Stage 3D-4: full 3D CFD hotspots
5. How the stages connect (nesting architecture)
6. Extra data dictionary for 3D
7. Master parameter tables
8. Code and folder structure
9. Validation and go/no-go gates
10. Improvement paths for each stage
11. Mac and Colab practical notes
12. Glossary and key references

---

## 0. Ground rules

### 0.1 Why the stages come in this order

1. **3D-1 visualisation** is cheap, needs no new physics and makes the 2D results easier to understand and check.
2. **3D-2 drains** are the biggest physical cause of Hyderabad's street flooding (undersized and blocked drains and nalas), and they improve even the 2D results.
3. **3D-3 2.5D** needs costly high-resolution data (LiDAR or drone surveys, building heights). Do it once you know where detail matters, using the 2D results and the hotspots.
4. **3D-4 CFD** only answers site questions (an underpass's pump capacity, danger to pedestrians and vehicles, forces on a bridge). It is never used city-wide.

### 0.2 Your hardware: MacBook Pro (M5) and Google Colab

You didn't say how much unified memory your MacBook has, so the settings below are given **by memory size**. Pick the row that matches your machine.

**What runs where (fastest, most efficient choice):**

| Task | Best place | Why |
|---|---|---|
| 2D surrogate training (150 m / 50 m) | Mac (PyTorch MPS) or Colab | Either works |
| ANUGA runs (the 2D truth) | **Mac** (many CPU cores, MPI) | Free Colab gives only about 2 vCPUs |
| Custom GPU local-inertial solver (written in PyTorch, Section 3.5) | **Colab A100 / L4** for big tiles; Mac MPS for small tiles | Stencil computations suit GPUs |
| LISFLOOD-FP GPU build | **Colab only** (CUDA) | No CUDA on Mac |
| SWMM / pyswmm (drain network) | **Mac** | CPU-based and light |
| OpenFOAM CFD | **Mac** (Docker, or a native build *(check docs)*) | Needs many CPU cores and long runs. Colab sessions time out. |
| 2.5D downscaling network training | **Colab A100 / L4**; Mac if it has ≥ 24 GB | Large tiles |
| Graph network (drains) training | Mac or Colab | Small model |
| 3D visualisation | **Mac** (browser) | WebGL |

**Mac memory tiers (unified memory is shared with macOS, so leave about 6 GB free):**

| Unified memory | 2.5D tile size | Batch | Local-inertial solver tile |
|---|---|---|---|
| 16 GB | 256 px | 4 | up to ~2,000 × 2,000 cells |
| 24 GB | 384–512 px | 4 | up to ~3,000 × 3,000 |
| 32 GB+ | 512 px | 8 | up to ~4,000 × 4,000 |

**Colab tiers:**

| GPU | Memory | Mixed precision | Notes |
|---|---|---|---|
| T4 (free tier) | 16 GB | **fp16 only** (no bf16) | The repository uses bf16 autocast, so on a T4 switch to fp16 with `torch.cuda.amp.GradScaler` *(check docs)* |
| L4 | 24 GB | bf16 | Good balance |
| A100 | 40 / 80 GB | bf16 | Best for high-resolution simulation and downscaling training |

Sessions can disconnect. Save checkpoints and outputs to Google Drive every 500–1000 steps, and write scripts that can resume.

### 0.3 The efficiency strategy (why this plan is fast)

| Expensive way | Efficient way used in this guide |
|---|---|
| Simulate the whole city at 2 m | **Multi-fidelity downscaling:** the 2D surrogate (50 m) gives the big picture, and a downscaling network adds 2–5 m street detail. It is trained on high-resolution simulations of only **10–15 sample tiles**. |
| Commercial 1D/2D software | **pyswmm + your own 2D solver**, exchanging water at the inlets |
| Thousands of transient CFD runs | **Quasi-steady CFD runs** at 15–30 discharge levels, plus a **POD reduced-order model** |
| A 3D voxel neural network | POD + Gaussian process regression (needs about 20–50 runs) |
| Re-render 3D every frame | Pre-tiled Terrarium PNGs + a GPU mesh (MapLibre / deck.gl) |

---

## 1. Stage 3D-1: 3D visualisation

### 1.1 Goal

An interactive browser scene with:
- **terrain**;
- the **water surface**, animated through time;
- **buildings** raised to their heights and coloured by the flood depth at their base;
- **drains and nalas** coloured by how full they are (after stage 3D-2);
- **hotspot markers**;
- optional CFD results as 3D objects (after stage 3D-4).

The repository already has a start: MapLibre 3D terrain with exaggeration ×12 for Bangkok and ×2 for Hat Yai, the Terrarium offset 32768, and `MAX_3D_CELLS = 45000`.

### 1.2 Inputs

| Input | From | Format |
|---|---|---|
| Ground DEM | 2D guide, D2 (`dem_m` at 30 m, or the 1–5 m DTM later) | GeoTIFF, EPSG:32644 |
| Depth through time | 2D surrogate output (t, y, x) | Zarr / npy, metres |
| Water surface elevation (WSE) | `WSE = DEM + depth`, where depth ≥ 0.05 m; otherwise NoData | computed |
| Speed / velocity | surrogate output | m/s |
| Building footprints + heights | Section 6.2 | GeoJSON / vector tiles with a `height_m` attribute |
| Drain network | Section 6.3 | GeoJSON lines and points |
| CFD surfaces (later) | Section 4 | glTF / GLB |

### 1.3 Encoding elevation for the browser (Terrarium)

Formula (checked against the MapLibre source): `elevation = (R·256 + G + B/256) − 32768`

```python
import numpy as np
def to_terrarium(elev_m):
    v = np.nan_to_num(elev_m, nan=0.0) + 32768.0
    r = np.floor(v / 256.0)
    g = np.floor(v - r * 256.0)
    b = np.floor((v - r * 256.0 - g) * 256.0)
    return np.dstack([r, g, b]).clip(0, 255).astype(np.uint8)   # save as PNG (lossless)
```

- Make **two** tile sets: `terrain/` (the DEM) and `water/` (the WSE). Set the water alpha to 0 where it is dry.
- Tile pyramid: web-mercator XYZ, zoom 10–16 for 30 m data and 10–18 for 1–5 m data. Warp to EPSG:3857 first. Keep the GeoTIFFs in EPSG:32644 for analysis.
- **Never use JPEG/WebP-lossy for elevation tiles.** The compression changes the encoded heights.

### 1.4 Depth and time-series encoding

| Layer | Encoding | Range / precision |
|---|---|---|
| Depth | uint8, value = depth / 0.02 m | 0–5.1 m in 2 cm steps |
| Depth (fine) | uint16 in mm | 0–65 m |
| Speed | uint8, value = speed / 0.02 | 0–5.1 m/s |
| Frames | one PNG per time step per tile, or one binary array per step | preload ±6 steps around the current frame |

### 1.5 Rendering options

| Library | What it does well | How to use it for floods |
|---|---|---|
| **MapLibre GL JS** (already in the repository) | Terrain (`raster-dem` + `setTerrain` with `exaggeration`), buildings (`fill-extrusion`) | Drape the depth colours as a raster on the terrain (simplest). Buildings: `fill-extrusion-height = height_m`, with `fill-extrusion-color` by depth. In terrain mode MapLibre offsets building bases by the terrain elevation (confirmed in its shader). |
| **deck.gl** (MapLibre overlay) | Multiple meshes, a separate water surface | A terrain layer with WSE tiles as a **separate transparent water mesh**, using an elevation decoder set to the Terrarium factors *(check docs)*. Simple-mesh and scenegraph layers for glTF CFD results. |
| **CesiumJS** | Full 3D globe, 3D Tiles, time-dynamic data | Best for later city-scale LOD2 buildings and CFD. Heavier. |
| **Three.js** (custom MapLibre layer) | Realistic animated water shader | Optional polish |
| **Blender + BlenderGIS** | Cinematic offline videos | Presentations |
| **ParaView** | CFD fields (stage 3D-4) | Iso-surfaces, streamlines, export to glTF |

**Recommended:** MapLibre (keep the repository's stack) + deck.gl for the separate water surface.

### 1.6 Visual parameters

| Parameter | Value |
|---|---|
| Vertical exaggeration, city view | **1.5–3×** (Hyderabad relief is about 150 m; Bangkok needed ×12 because it is flat) |
| Vertical exaggeration, street view (1–5 m data) | **1×** (true scale) |
| Water colour ramp | 0.05–0.15 m light blue → 0.15–0.30 m blue → 0.30–0.60 m dark blue → > 0.60 m navy (matches the thresholds: watch 0.10, warning 0.15, severe 0.30) |
| Water opacity | 0.55–0.75 |
| Minimum depth drawn | 0.05 m (avoids "wet everywhere" noise) |
| Mesh simplification | RTIN / Martini mesh error 1–4 m (city), 0.1–0.5 m (street) |
| Buildings coloured by flood | max depth within 5 m of the footprint: < 0.15 grey, 0.15–0.30 amber, > 0.30 red |
| Drain colours (after 3D-2) | fill fraction 0–0.7 green, 0.7–1.0 amber, surcharged red |
| Animation | 15-min steps, 2–4 frames per second, time slider, play/pause |

### 1.7 Performance rules

- Keep the repository's `MAX_3D_CELLS` approach. Only send the cells in view at the current zoom.
- Precompute the tiles in the worker step. The web server only serves static files (the repository's bundle model).
- Building tiles: use vector tiles (MVT / PMTiles) rather than raw GeoJSON once you have more than about 50k buildings.

### 1.8 Checks before you trust the 3D view

- The WSE is never below the terrain (`WSE − DEM ≥ 0` wherever depth > 0).
- Building bases sit on the terrain (no floating buildings).
- Cross-section views (a profile tool) show water levelling off flat in lakes and depressions.
- Compare screenshots with real photos of hotspots for Oct 2020.

### 1.9 Improvements (later)

Velocity arrows and particles, a flood-depth label on hover, before/after split screen, LOD2 roofs, Google Photorealistic 3D Tiles *(licence and cost; check terms)*, an AR view on mobile.

---

## 2. Stage 3D-2: 1D/2D drain coupling

### 2.1 Goal

Represent the **underground or covered drains (1D)** and the **surface (2D)** as one connected system. Water enters drains through inlets and manholes. When the drains are full they **surcharge** and spill back onto the streets. Nalas carry water to lakes and the Musi.

### 2.2 What changes compared with the 2D guide

| 2D guide (simplified) | 3D-2 (coupled) |
|---|---|
| Drain removal = fixed sink `min(h/Δt, C_drain)` (2D guide, C7.9) | Drain removal depends on how full the pipe is downstream, so it can **reverse** (surcharge) |
| Nalas burned into the DEM | Covered sections in the 1D model; open sections either in 1D or as 2D channels |
| No pipe state | Node heads, pipe flows, and surcharge/flood volumes at each manhole |

### 2.3 Engines (efficient, open choices first)

| Option | 1D engine | 2D engine | Runs on | Notes |
|---|---|---|---|---|
| **A (recommended)** | **EPA SWMM 5 via pyswmm** | **Your PyTorch local-inertial solver** (Section 3.5) at 10–50 m | Mac (SWMM on CPU, 2D on MPS) or Colab | Full control, fast, open source |
| B | SWMM via pyswmm | ANUGA | Mac | Reuses the 2D-guide ANUGA setup; slower |
| C | SWMM | **Itzï** (open-source 2D model coupled with SWMM, GRASS GIS based) *(check docs)* | Mac/Linux | Ready-made coupling |
| D | HEC-RAS 1D/2D, PCSWMM, TUFLOW, MIKE+ | built in | Windows, commercial | Industry tools; harder to script and run in large batches |

### 2.4 Coupling algorithm (explicit exchange, Option A)

At every coupling step `Δt_c` (1–5 s for 2–10 m grids, 10–30 s for 50 m grids):

```
for each inlet / manhole k located in 2D cell c:
    H_s = z_c + h_c                     # surface water level (m)
    H_p = node_head_k                   # pipe node head from SWMM (m)
    z_r = rim elevation of k (≈ z_c)

    if H_p < z_r:                       # pipe not surcharged above ground → drainage in
        if h_c < A_k / P_k:  Q = (2/3)·C_w·P_k·sqrt(2g)·h_c^1.5        # weir (shallow)
        else:                Q = C_o·A_k·sqrt(2g·h_c)                  # orifice (deep)
    elif H_p < H_s:          Q = C_o·A_k·sqrt(2g·(H_s − H_p))          # submerged orifice
    else:                    Q = −C_o·A_k·sqrt(2g·(H_p − H_s))         # surcharge back to street

    Q = min(Q, h_c·A_cell/Δt_c)         # don't drain more than the cell holds
    Q = min(Q, Q_inlet_capacity_k·(1 − clog_k))      if Q > 0
    surface:  h_c −= Q·Δt_c / A_cell
    pipe:     inject Q into node k (Q > 0), or take the surcharge volume out of SWMM (Q < 0)
```

| Symbol | Meaning | Typical / start value |
|---|---|---|
| `P_k` | inlet perimeter (grate or manhole) | 1.6–3.0 m (grate), π·D (manhole) |
| `A_k` | inlet open area | 0.1–0.5 m² |
| `C_w` | weir coefficient | 0.5–0.6 *(calibrate)* |
| `C_o` | orifice coefficient | 0.5–0.6 *(calibrate)* |
| `clog_k` | clogging fraction | 0–0.5 (scenario variable; Hyderabad drains often carry silt and garbage *(assumption)*) |
| `Q_inlet_capacity_k` | grate capacity | 0.02–0.10 m³/s per grate *(verify against design)* |

Reference basis: the dual-drainage exchange equations of Chen et al. (2007) and the laboratory calibration by Rubinato et al. (2017).

### 2.5 pyswmm coupling skeleton

The pyswmm calls `Simulation`, `Nodes`, `generated_inflow()`, `invert_elevation` and `total_inflow` were checked against the pyswmm docs. `step_advance`, `head` and `flooding` are *(check docs)*.

```python
from pyswmm import Simulation, Nodes

with Simulation("hyd_drains.inp") as sim:          # FLOW_UNITS CMS, FLOW_ROUTING DYNWAVE, ALLOW_PONDING NO
    sim.step_advance(dt_c)                         # yield every dt_c seconds (check docs)
    nodes = Nodes(sim)
    inlets = [nodes[k] for k in inlet_ids]
    for _ in sim:
        Hp = [n.head for n in inlets]              # node hydraulic head (check docs)
        Q = exchange(h_surface, Hp, ...)           # Section 2.4, positive = into the pipe
        for n, q in zip(inlets, Q):
            n.generated_inflow(max(q, 0.0))        # m³/s into the pipe
        surcharge = [n.flooding for n in inlets]   # m³/s spilling out (check docs)
        h_surface = surface_step(h_surface, -Q_pos + surcharge, dt_c)   # your 2D solver
```

Typical SWMM options: `FLOW_UNITS CMS`, `FLOW_ROUTING DYNWAVE`, `ROUTING_STEP 1–5 s`, `VARIABLE_STEP 0.75`, `ALLOW_PONDING NO` (the 2D model holds the surface water), `INERTIAL_DAMPING PARTIAL`, `NORMAL_FLOW_LIMITED BOTH` *(check docs for current names and defaults)*.

### 2.6 Drain network data

See Section 6.3 for the attribute tables. If GHMC pipe data **is not available**, you can build a *provisional* network. Label it clearly as an assumption and replace it as soon as real data arrives:

| Road class (OSM) | Assumed drain | Size | Inlet spacing | n |
|---|---|---|---|---|
| primary / trunk | box drain, both sides | 1.0 × 1.0 m | 30 m | 0.015 |
| secondary / tertiary | box drain, one side | 0.6 × 0.6 m | 40 m | 0.015 |
| residential | pipe | Ø 0.45 m | 50 m | 0.013 |
| nala (known) | open channel | real width/depth (2D guide, D4) | – | 0.025–0.05 |

- Pipe slope follows the road profile from the DEM, with a minimum of 0.001.
- Outfall to the nearest nala, lake or Musi reach.

### 2.7 Simulations for training

| Item | Value |
|---|---|
| Grid | 50 m for the whole city (matches the 2D v2 grid), or 10 m for selected sub-catchments |
| Events | Reuse the 2D scenario list (2D guide, B6.2). Add **drain-condition scenarios**: clog 0, 0.25 and 0.5. |
| Outputs to save | Surface `depth`, `u`, `v`, WSE (t, y, x); node `head`, `depth`, `flooding`, `inflow` (t, node); link `flow`, `depth`, `capacity_frac` (t, link); exchange `Q` per inlet (t, inlet) |
| Mass balance | rain + inflow = surface storage + pipe storage + outfall + infiltration, to within 1% |

### 2.8 Surrogate options for the coupled system

| Level | Model | Input | Output | When |
|---|---|---|---|---|
| **L1 (easiest)** | Keep the 2D U-Net + FiLM, retrained on coupled-simulation truth, with `drain_capacity_mmph` and `clog` as inputs | as in 2D + clog | surface depth and speed | First step: better surface accuracy without new architecture |
| **L2 (recommended)** | **Hybrid CNN + graph network**: the CNN handles the surface, a graph network (message passing) handles the drain network, and they exchange water at the inlet cells every step (autoregressive) | surface: static + rain + h(t); graph: node invert, rim, max depth, local surface depth, inflow; edges: length, size, slope, n, direction | surface h(t+1); node head(t+1); link Q(t+1) | When you need drain fullness and surcharge maps |
| L3 | A single graph network on a combined mesh (surface cells + drain nodes) | all | all | Research |

L2 graph network details:
- 6–10 message-passing layers, hidden size 64–128, edge updates;
- loss = MSE(head) + MSE(link Q) + λ·node continuity `(Σ Q_in − Σ Q_out + Q_exchange − ΔV/Δt)²`;
- libraries: plain PyTorch scatter ops (run on MPS and CUDA), or PyTorch Geometric *(check docs for Apple MPS support)*.

### 2.9 Validation

- Known overflow points (GHMC complaint and hotspot lists) should appear as **surcharge nodes** in the relevant events.
- Compare drain capacity versus the rational-method peak (2D guide, C7.3) for each sub-catchment.
- If a Musi or nala gauge exists, compare the outfall hydrographs: timing within ±30 min, peak within ±20%.

### 2.10 Improvements (later)

Pump stations at underpasses (SWMM pump curves) *(verify where pumps are)*, real-time gate control, drains that silt up over the season, real-time data assimilation of water-level sensors into node heads.

---

## 3. Stage 3D-3: 2.5D street-level model

### 3.1 Goal

Flood depth and velocity at **1–5 m** that follow streets, show buildings as obstacles, and show water trapped in underpasses and courtyards. This is still 2D shallow-water physics, but with 3D city geometry inside it, hence "2.5D".

### 3.2 How buildings are represented

| Method | How | Resolution needed | Accuracy | Cost |
|---|---|---|---|---|
| **Building hole** (recommended at 1–5 m) | Building cells removed from the grid: faces between a building and a street have zero flux | ≤ 5 m | High | Medium |
| Building block | DEM raised to the roof height inside footprints | ≤ 5 m | High (water can't enter) | Medium |
| Building resistance | Very high Manning n inside footprints (0.5–1.0 *(calibrate)*) | ≤ 10 m | Medium (lets some water through) | Low |
| **Porous shallow-water equations** (efficient city-wide option) | Each cell has a storage porosity φ (open fraction) and directional conveyance; Sanders et al. (2008) integral porosity | 10–20 m | Medium–high | **Low**; good for the whole city |

Porous continuity: `∂(φh)/∂t + ∇·(ψ·h·**u**) = φ·(R − I)`. Here φ = open-area fraction of the cell, and ψ = open fraction of each cell face. Building drag can be added as `F = ½·C_D·a·h·|u|·u`, with C_D ≈ 1–2 and `a` = frontal area per unit ground area.

### 3.3 Multi-fidelity downscaling (the efficient core of this stage)

Don't simulate the whole city at 2 m (about 160 million cells for GHMC). Instead:

```
             ┌────────────────────────────┐
rain, AMC ──►│ 2D surrogate (50 m), fast  │──► coarse depth h_c, WSE_c, u_c, v_c (t)
             └────────────────────────────┘
                          │  bilinear upsampling to 2–5 m
                          ▼
high-res static: DTM, building mask/height, roads, drains, n, HAND_hr, imperv
                          │
             ┌────────────────────────────┐
             │ Downscaling U-Net          │──► fine depth h_f, u_f, v_f (2–5 m)
             └────────────────────────────┘
```

**Training data:** high-resolution simulations on a small number of representative tiles, using boundaries nested inside the coarse model.

| Item | Value |
|---|---|
| Tile size | 1–2 km × 1–2 km (a whole sub-catchment where possible) |
| Resolution | 2 m (hotspots) or 5 m (general) |
| Number of tiles | **10–15**, chosen by **k-means clustering** of tile statistics (mean HAND, imperviousness, building density, slope, drain density, lake fraction) so that all urban types are covered, plus tiles around the known worst hotspots |
| Events per tile | 15–25 (a subset of the 2D scenario list, covering S, D, M and R classes and two clog levels) |
| Total runs | about 150–375 |
| Boundary conditions | Water level or inflow from the 50 m model along the tile edges (one-way nesting), plus rain over the tile |
| Solver | Your PyTorch local-inertial solver (Section 3.5) on Colab A100/L4; or LISFLOOD-FP GPU on Colab; or ANUGA on Mac for a few runs |
| Output saved | every 15 min: depth, u, v, WSE; plus maximum depth and maximum speed per event |

**Downscaling network:**

| Part | Choice |
|---|---|
| Inputs (channels) | upsampled coarse depth, upsampled coarse WSE − DTM, coarse u and v; fine DTM (z-score per tile), building mask, building height (/30), road mask, drain mask, fine n, HAND_hr, imperviousness, distance to building edge |
| Architecture | U-Net (4–5 levels, 32–256 channels) with **coarse features injected at each scale**. Option: an SRResNet-style residual network that predicts the *correction* to the upsampled coarse depth. |
| Output | fine log1p(10·depth), u, v, wet probability |
| Loss | masked MSE in log space (wet ×5, as in the 2D model) + focal loss on wet/dry + **volume consistency** (below) + λ·non-negativity |
| Tile size / overlap | 256–512 px training patches. At inference use 64 px overlap blended with a Hann window. |
| Training | AdamW lr 5e-4, weight decay 1e-3, cosine schedule, 20k–40k steps, EMA 0.999, bf16 (A100/L4) or fp16 (T4) |

Volume consistency: within each coarse cell `c`, the water volume should match:

```
Σ_{f ∈ c} h_f · a_f · (1 − b_f)  ≈  V_c     →   L_vol = mean_c ( (Σ h_f a_f (1−b_f) − V_c)² ) / A_c²
```
Here `b_f` = building mask and `a_f` = fine cell area. Use a small weight (0.01–0.1), because the coarse model treats buildings differently.

### 3.4 Data needed (details in Section 6)

| Data | Why | Source options |
|---|---|---|
| **DTM at 0.5–2 m** | Streets, kerbs, underpasses | LiDAR (GHMC, Survey of India, state remote sensing centre *(verify availability)*); your own **drone photogrammetry** for hotspots (OpenDroneMap with RTK ground control points); commercial stereo satellite (Cartosat-3, Pleiades) |
| Building footprints + heights | Obstacles, 3D view | LiDAR nDSM (DSM − DTM), Google Open Buildings 2.5D Temporal *(check coverage and licence)*, GHSL-BUILT-H, OSM `building:levels` × 3 m |
| Road surface and kerbs | Flow paths | OSM width + LiDAR |
| Walls and compound walls | Flow barriers | LiDAR / drone (often missing elsewhere) |
| Underpass geometry | Hotspot sumps | survey / drone |
| Drain inlets (from 3D-2) | Exchange | Section 6.3 |

### 3.5 Your own GPU local-inertial solver (PyTorch, runs on MPS and CUDA)

A simple, fast way to make high-resolution training data. The scheme follows Bates et al. (2010). This is a starter sketch: test it on analytic cases (a dam break, flow into a tilted basin) before production use.

```python
import torch
G = 9.81

def li_step(h, qx, qy, z, n, wall_x, wall_y, dx, dt, src_ms):
    """h:(H,W) depth m; qx:(H,W-1), qy:(H-1,W) unit discharge m²/s at faces;
    z: bed m; n: Manning; wall_x/wall_y: bool faces blocked by buildings; src_ms: rain-loss-drain m/s."""
    eta = z + h
    # x-faces
    hf = (torch.maximum(eta[:, 1:], eta[:, :-1]) - torch.maximum(z[:, 1:], z[:, :-1])).clamp(min=0)
    nf = 0.5 * (n[:, 1:] + n[:, :-1])
    s = (eta[:, 1:] - eta[:, :-1]) / dx
    qx = (qx - G * hf * dt * s) / (1 + G * dt * nf**2 * qx.abs() / hf.clamp(min=1e-3) ** (7 / 3))
    qx = torch.where((hf > 1e-4) & ~wall_x, qx, torch.zeros_like(qx))
    # y-faces
    hf = (torch.maximum(eta[1:, :], eta[:-1, :]) - torch.maximum(z[1:, :], z[:-1, :])).clamp(min=0)
    nf = 0.5 * (n[1:, :] + n[:-1, :])
    s = (eta[1:, :] - eta[:-1, :]) / dx
    qy = (qy - G * hf * dt * s) / (1 + G * dt * nf**2 * qy.abs() / hf.clamp(min=1e-3) ** (7 / 3))
    qy = torch.where((hf > 1e-4) & ~wall_y, qy, torch.zeros_like(qy))
    # continuity
    div = torch.zeros_like(h)
    div[:, :-1] += qx; div[:, 1:] -= qx
    div[:-1, :] += qy; div[1:, :] -= qy
    h = (h - dt * div / dx + dt * src_ms).clamp(min=0)   # track the clamp loss as mass error
    return h, qx, qy

def stable_dt(h, dx, alpha=0.7):
    return alpha * dx / torch.sqrt(G * h.max().clamp(min=0.01))
```

| Solver parameter | Value |
|---|---|
| α (CFL factor) | 0.5–0.7 |
| Minimum face depth for flow | 1e-4 m |
| Typical Δt | 2 m grid, 1 m depth → about 0.45 s; 5 m grid → about 1.1 s |
| Precision | **float32** (Apple MPS doesn't support float64) |
| Boundaries | edges driven by the coarse model's WSE (Dirichlet, i.e. fixed level) or inflow q; walls = reflective (q = 0) |
| Mass-balance check | Σ rain + Σ inflow − Σ outflow − Σ losses − Δstorage, and the clamp loss, < 1% |
| Known limits | First-order scheme; can oscillate at very low friction or deep flow (use the q-centred variant of de Almeida et al. 2012 if needed) |

### 3.6 2.5D parameters

| Parameter | Value |
|---|---|
| Resolution | 2 m (hotspots), 5 m (general), 10–20 m (porous, city-wide) |
| Manning n (fine) | asphalt 0.013–0.016; concrete 0.013–0.015; grass 0.03–0.05; bare soil 0.02–0.03; dense vegetation 0.08–0.15 |
| Building method | hole (≤ 5 m), porosity (10–20 m) |
| Kerb height | 0.10–0.20 m if not in the DTM *(verify locally)* |
| Underpasses | keep the real invert; never fill them |
| Time output | 15 min (to match 2D); 5 min for hotspot tiles |
| Hazard rating (output) | `HR = d·(v + 0.5) + DF` (UK Defra/EA FD2320 approach; DF = debris factor 0–1 *(check guidance)*) |
| People-safety threshold (output) | d·v > 0.5–0.6 m²/s is dangerous for adults *(check the literature used locally)* |

### 3.7 Validation

- Hotspot depth photos at street level (±10 cm target).
- High-water marks after events.
- CCTV frames (when legally cleared, as in the repository's legal gate).
- Check **downscaling against full high-resolution simulation** on 2–3 held-out tiles (CSI at 0.15 m ≥ 0.80, wet RMSE ≤ 10 cm).

### 3.8 Improvements (later)

City-wide porous model as the coarse model (in place of the 50 m model), diffusion-based downscaling for uncertainty, active learning (add simulation tiles where the downscaler is most uncertain), seasonal update of building footprints.

---

## 4. Stage 3D-4: full 3D CFD hotspots

### 4.1 When to use it

Only for site questions that 2D/2.5D can't answer:
- 3D flow at an **underpass** or ramp: pump sizing, how fast it fills, danger to vehicles;
- flow around **bridge piers** on the Musi, and backwater at the bridge;
- complex **junctions** with steps, walls or stairs into metro stations;
- **forces** on structures, or velocities near people.

### 4.2 Workflow

```
2.5D model (or survey) ──► inflow hydrograph and downstream level at the site edges
LiDAR / drone point cloud ──► DTM + buildings + structures ──► clean STL surfaces
                                  │
                       blockMesh (background) + snappyHexMesh (refine to the STL)
                                  │
                interFoam (two-phase water–air, VOF) quasi-steady or transient runs
                                  │
       water surface (alpha.water = 0.5), depth, velocity, hazard, forces ──► glTF for 3D-1 ; POD-ROM surrogate
```

### 4.3 Geometry

| Item | Value / tool |
|---|---|
| Domain | 200–500 m × 200–500 m horizontally; height = highest water level + 5–10 m of air |
| Sources | drone survey (5–10 cm), LiDAR, underpass drawings, measured section profiles |
| Tools | **City4CFD** (TU Delft; makes CFD-ready terrain + buildings from footprints and point clouds) *(check docs)*; Blender or MeshLab to clean the mesh; OpenFOAM `surfaceCheck` |
| Surface requirement | watertight STL, no self-intersections, units in metres, local coordinates (subtract the UTM origin so numbers stay small) |

### 4.4 Mesh

| Parameter | Value |
|---|---|
| Background cell | 1–2 m |
| Refinement near the water surface and walls | 0.25–0.5 m (levels 2–3) |
| Total cells | 1–20 million (start with about 2 million on a Mac) |
| Quality targets | non-orthogonality < 65°, skewness < 4 (`checkMesh`) |
| Parallel | `decomposePar` into as many parts as your Mac has performance cores |

### 4.5 Solver settings (OpenFOAM interFoam), starting points

| Setting | Value |
|---|---|
| Solver | `interFoam` (incompressible, two-phase, VOF) |
| Turbulence | RAS `kOmegaSST` (LES is too costly at this scale) |
| Time step | `adjustTimeStep yes`, `maxCo 0.5–1.0`, `maxAlphaCo 0.5` |
| Phase fraction | `nAlphaCorr 2`, `nAlphaSubCycles 1–3`, `cAlpha 1` |
| PIMPLE | `nOuterCorrectors 1–3`, `nCorrectors 2–3`, `momentumPredictor no` |
| Inlet | a variable-height flow-rate inlet for velocity and alpha, driven by the hydrograph from the 2.5D model *(check docs for exact names)* |
| Outlet | `zeroGradient` / `inletOutlet`; or fix the downstream level |
| Top (atmosphere) | `p_rgh` total pressure = 0; pressure inlet-outlet velocity; `inletOutlet` for alpha |
| Walls / ground | `noSlip`; a rough-wall function with roughness height `Ks` |
| Roughness from Manning (Strickler) | `Ks ≈ (21.1·n)^6` in metres (approximate): n = 0.015 gives about 1 mm, n = 0.03 about 6 cm |
| Rain | Usually neglected in CFD (short windows); bring in local runoff as a patch inflow |

**Efficient run strategy:** instead of long transient storms, run **quasi-steady** cases at 15–30 combinations of inflow Q and downstream level, reach steady state (2–10 min of simulated flow each) and record the fields. Run transient cases only for 1–2 key events (filling of an underpass).

### 4.6 Outputs

Water surface (the alpha = 0.5 iso-surface), depth, 3D velocity, wall shear, pressure and forces on structures, hazard rating, fill-time curves for underpasses. Export the surfaces to **glTF** for the 3D-1 viewer (ParaView or Blender).

### 4.7 CFD surrogate: POD reduced-order model (efficient)

1. Collect N steady-state snapshots (N = 20–50), each sampled on a fixed grid of points: depth, u, v, w.
2. Stack them into a matrix **X** (points × N) and subtract the mean.
3. SVD: `X = U Σ Vᵀ`. Keep r modes that capture 99% of the energy (`Σ σ_i² / Σ σ² ≥ 0.99`); usually r = 5–20.
4. Learn the coefficients `a(θ)` from the parameters θ = (inflow Q, downstream level, [clog]) with **Gaussian process regression** (best for small N, gives uncertainty) or a small MLP.
5. Predict: `field(θ) = mean + U_r · a(θ)`. It takes milliseconds, so it can run inside the dashboard.

Alternatives once you have more data: a 3D voxel U-Net, or MeshGraphNets on the CFD mesh (Pfaff et al. 2021).

### 4.8 Validation

- At the same inflow, the depth from CFD vs the 2.5D model at the site edges should agree within about 10%.
- Underpass fill time vs CCTV or eyewitness timings.
- Mesh convergence: refine the mesh once; key outputs should change by < 5%.

### 4.9 Improvements (later)

Transient runs coupled to the drain model (pump on/off), vehicle stability analysis, sediment and debris, LES for detailed turbulence.

---

## 5. How the stages connect (nesting architecture)

```
                ┌──────────────────────────────────────────────────────┐
 GFS / gauges ─►│ 2D city surrogate (150 m → 50 m)   [2D guide]         │──┐
                └──────────────────────────────────────────────────────┘  │ coarse h, WSE, u, v
                         ▲ exchange Q at inlets (3D-2)                     │
                ┌────────┴──────────┐                                      ▼
                │ Drain graph model │                   ┌──────────────────────────────────┐
                │ (SWMM / graph net)│◄─────────────────►│ 2.5D downscaler (2–5 m) (3D-3)    │
                └───────────────────┘   inlet exchange  └──────────────────────────────────┘
                                                                      │ edge hydrograph
                                                                      ▼
                                                     ┌──────────────────────────────────┐
                                                     │ CFD hotspot POD-ROM (3D-4)        │
                                                     └──────────────────────────────────┘
                                                                      │
                     all layers ─────────────────────────────────────► 3D viewer (3D-1)
```

**Interfaces** (keep them stable so each part can be improved independently):

| Interface | File / format | Content |
|---|---|---|
| City → anything | `runs/<sid>/city_50m.zarr` | `depth, u, v, wse` (t, y, x), EPSG:32644, `time` in UTC + `start_local` |
| City ↔ drains | `runs/<sid>/exchange.parquet` | t, inlet_id, Q_m3s, H_s, H_p |
| City → tile | `tiles/<tile>/<sid>/boundary.parquet` | t, edge cell, WSE, qn (normal flux) |
| Tile → CFD | `cfd/<site>/<sid>/inflow.csv` | t, Q_m3s, level_m per inlet patch |
| Anything → viewer | `viz/<sid>/{terrain,water,depth}/z/x/y.png`, `buildings.pmtiles`, `drains.geojson`, `cfd/*.glb` | tiles |

---

## 6. Extra data dictionary for 3D (beyond Part D of the 2D guide)

### 6.1 High-resolution elevation

| Layer | Attributes | Resolution | Source | Processing parameters |
|---|---|---|---|---|
| LiDAR point cloud | x, y, z, classification (2 = ground, 6 = building), intensity | ≥ 8 points/m² | agencies *(verify)* | classify ground (CSF / PMF filters, e.g. in PDAL *(check docs)*) |
| Drone point cloud | as above | 5–10 cm GSD | own survey (OpenDroneMap) | RTK/GCP accuracy < 5 cm; 75–80% image overlap; flight permissions under India's drone rules (DigitalSky zones near Begumpet and RGIA airports) *(verify)* |
| DTM | ground elevation | 0.5–2 m | from the point cloud | TIN interpolation of ground points; fill holes ≤ 20 m |
| DSM | top surface | 0.5–2 m | from the point cloud | highest return per cell |
| nDSM | DSM − DTM | 0.5–2 m | computed | building height = 90th percentile of nDSM inside the footprint |
| Kerbs, walls | line + height | vector | from the DTM (breaklines) or survey | burn as barriers (max aggregation) |

### 6.2 Buildings

| Attribute | Units | Source / rule |
|---|---|---|
| `bldg_id` | – | dataset id |
| geometry | polygon | Google Open Buildings, Microsoft, OSM, LiDAR-derived |
| `height_m` | m | nDSM p90 → GHSL-BUILT-H → OSM `building:levels` × 3.0 (+1.5 m roof) |
| `levels` | – | OSM or height/3 |
| `ground_elev_m` | m | DTM minimum within the footprint |
| `basement` | bool | survey / local knowledge (basements flood) *(verify)* |
| `use` | – | residential, commercial, hospital, school (for exposure) |
| `lod` | – | 1 (extruded block) now; 2 (roof shapes) later |
| Export | – | GeoJSON → PMTiles (viewer); raster masks at the 2–5 m grid (`bldg_mask`, `bldg_height_m`) for 2.5D; CityGML / CityJSON for CFD and Cesium |

### 6.3 Drain network (for 3D-2)

**Manholes and junctions (nodes):**

| Attribute | Units | Notes |
|---|---|---|
| `node_id` | – | – |
| x, y | m | EPSG:32644 |
| `rim_elev_m` | m | ground (DTM) |
| `invert_elev_m` | m | survey |
| `max_depth_m` | m | rim − invert |
| `diameter_m` | m | manhole shaft (0.9–1.2 m typical) |
| `type` | – | junction / outfall / storage / divider |
| `outfall_type` | – | FREE / FIXED (lake level) / TIMESERIES (Musi stage) |

**Pipes, boxes and open drains (links):**

| Attribute | Units | Notes |
|---|---|---|
| `link_id`, `from_node`, `to_node` | – | direction = downslope |
| `shape` | – | CIRCULAR, RECT_CLOSED, RECT_OPEN, TRAPEZOIDAL |
| `geom1`, `geom2` | m | diameter or height, width |
| `length_m` | m | – |
| `manning_n` | – | concrete 0.013–0.015; masonry 0.017–0.025; earthen 0.022–0.035; silted 0.05+ |
| `inlet_offset_m`, `outlet_offset_m` | m | from the invert levels |
| `clog_frac` | 0–1 | scenario variable |
| `material`, `year` | – | asset records |

**Inlets / gully grates:**

| Attribute | Units | Notes |
|---|---|---|
| `inlet_id`, x, y, `node_id` | – | which node it drains to |
| `type` | – | grate / kerb opening / combination |
| `perimeter_m`, `open_area_m2` | m, m² | exchange equations (Section 2.4) |
| `capacity_m3s` | m³/s | design or tested |
| `clog_frac` | 0–1 | – |

**Pumps (underpasses):** `pump_id`, `wet_well_node`, `on_level_m`, `off_level_m`, pump curve (Q vs head), `capacity_m3s`, `power_backup` *(verify GHMC pump locations)*.

### 6.4 Hotspot sites (for 3D-3 tiles and 3D-4 CFD)

| Attribute | Notes |
|---|---|
| `site_id`, name, location | GHMC and Traffic Police waterlogging list |
| `type` | underpass, low junction, colony depression, nala crossing, bridge |
| `typical_depth_m`, `events` | from news, photos, CCTV |
| `priority` | depth × traffic × frequency (for choosing CFD sites) |
| `survey_status` | none / drone / LiDAR / drawings |

---

## 7. Master parameter tables

### 7.1 Global

| Parameter | Value |
|---|---|
| CRS | EPSG:32644 (analysis), EPSG:3857 (web tiles) |
| Vertical datum | EGM2008 (convert LiDAR and drone heights from ellipsoidal heights) |
| Time base | UTC internally, Asia/Kolkata for display |
| Depth threshold (wet) | 0.05 m (display), 0.15 m (metrics; same as 2D) |

### 7.2 Configuration file: `configs/3d.yaml`

```yaml
viz:
  exaggeration_city: 2.0
  exaggeration_street: 1.0
  min_depth_m: 0.05
  water_opacity: 0.65
  depth_bins_m: [0.05, 0.15, 0.30, 0.60]
  tile_zoom: {city: [10, 16], street: [10, 18]}
  mesh_error_m: {city: 2.0, street: 0.25}
drains:
  engine: pyswmm
  surface_engine: torch_li          # or anuga
  dt_couple_s: {fine: 2, coarse: 20}
  Cw: 0.55
  Co: 0.55
  clog_scenarios: [0.0, 0.25, 0.5]
  swmm: {routing: DYNWAVE, routing_step_s: 2, ponding: false, flow_units: CMS}
  provisional_network: true          # set false once GHMC data arrives
hires:
  res_m: 5
  hotspot_res_m: 2
  building_method: hole             # hole | block | resistance | porosity
  tiles: {size_km: 1.5, count: 12, select: kmeans, features: [hand, imperv, bldg_density, slope, drain_density, lake_frac]}
  events_per_tile: 20
  solver: {type: torch_li, cfl_alpha: 0.6, h_min: 1.0e-4, dtype: float32}
  downscaler:
    widths: [32, 64, 128, 192, 256]
    patch_px: 384
    overlap_px: 64
    lr: 5.0e-4
    weight_decay: 1.0e-3
    steps: 30000
    ema: 0.999
    loss: {wet_weight: 4.0, focal_gamma: 2.0, volume_weight: 0.05}
cfd:
  solver: interFoam
  turbulence: kOmegaSST
  cell_bg_m: 1.5
  cell_fine_m: 0.35
  maxCo: 0.8
  maxAlphaCo: 0.5
  runs: {steady: 25, transient: 2}
  rom: {method: pod_gp, energy: 0.99}
```

---

## 8. Code and folder structure

Add this next to the repository's code (don't change the 2D code beyond the shared interfaces):

```
three_d/
  common/       grids.py (CRS, tiling, Hann blending)   io.py (zarr/netCDF interfaces in Section 5)
  viz/          make_tiles.py (Terrarium, depth, PMTiles)   viewer/ (MapLibre + deck.gl page)
  drains/       build_network.py (GHMC/OSM → SWMM .inp)   couple.py (Section 2.4–2.5)   gnn.py   train_gnn.py
  hires/        select_tiles.py (k-means)   solver_li.py (Section 3.5)   nest.py (boundary extraction)
                run_tiles.py   downscale_model.py   train_downscale.py   infer_downscale.py
  cfd/          case_template/ (OpenFOAM 0/, constant/, system/)   make_geometry.py   run_case.sh   pod_rom.py
  tests/        test_dambreak.py   test_mass_balance.py   test_exchange.py   test_terrarium.py
configs/3d.yaml
data/hyderabad/3d/   lidar/  drone/  buildings/  drains/  hotspots/  tiles/  cfd_sites/
runs/<sid>/          city_50m.zarr  exchange.parquet  tiles/<tile>/...  cfd/<site>/...
viz/<sid>/           terrain/  water/  depth/  buildings.pmtiles  drains.geojson  cfd/*.glb
```

**Rules that keep the system improvable:**
1. Each stage reads and writes only the interface files in Section 5.
2. Every run saves its config and git commit hash, plus `metrics.json`.
3. Version the data (`data/.../v1`, `v2`) and never overwrite.
4. Run the tests (dam break, mass balance, exchange signs, Terrarium round trip) before every new data generation.
5. Keep one baseline model per stage and compare new versions against it on the **same** held-out events and tiles.

---

## 9. Validation and go/no-go gates

| Gate | Pass criteria | If it fails |
|---|---|---|
| **G0** (enter 3D) | 2D model passes C11.7 targets | Keep improving 2D (2D guide, Part C) |
| **G1** (after 3D-1) | WSE ≥ DEM everywhere; building bases on terrain; stakeholders can read the view | Fix encoding, datum or exaggeration |
| **G2** (after 3D-2) | Coupled mass balance < 1%; ≥ 70% of known overflow points show surcharge in matching events; surface CSI does not drop below 2D | Calibrate C_w, C_o, clogging; improve network data |
| **G3** (after 3D-3) | Downscaler on held-out tiles: CSI ≥ 0.80, wet RMSE ≤ 10 cm; hotspot photo depths within ±15 cm | Add tiles (active learning), refine DTM, check nesting boundaries |
| **G4** (after 3D-4) | Mesh convergence < 5%; agreement with 2.5D at the edges within 10%; ROM error < 5% on held-out runs | Refine geometry and mesh, add snapshots |

---

## 10. Improvement paths for each stage

| Stage | Next improvements, in order |
|---|---|
| 3D-1 | velocity particles → hover depth labels → split before/after → LOD2 roofs → photorealistic tiles → mobile AR |
| 3D-2 | real GHMC network → pump stations → calibration against gauges → graph surrogate (L2) → real-time sensor assimilation → seasonal clogging model |
| 3D-3 | more tiles by active learning → porous city-wide model as the coarse layer → diffusion downscaling with uncertainty → 1 m hotspots → building and road updates each year |
| 3D-4 | more sites → transient runs coupled to drains and pumps → vehicle and pedestrian stability → 3D graph surrogate |
| All | ensemble forcing (GFS / ECMWF members) → probabilistic 3D maps (P(depth > 0.15 m)) → automated monthly retraining with new observations (as in the repository's self-calibration) |

**Optional extra:** a **3D space-time network**. In the 2D or downscaling surrogates, replace `Conv2d` with `Conv3d` over (time, y, x) windows of 8–16 steps for smoother rise and recession. Memory use is about 4–8 times higher (use Colab A100).

---

## 11. Mac and Colab practical notes

**Mac (Apple Silicon, M5):**
- PyTorch device `mps`. Set `PYTORCH_ENABLE_MPS_FALLBACK=1` so unsupported operations fall back to the CPU. Use `PYTORCH_MPS_HIGH_WATERMARK_RATIO` to cap memory *(check docs)*.
- **float32 only on MPS** (no float64). The solver in Section 3.5 is written for float32.
- The repository's bf16 autocast on MPS: if a layer fails, fall back to float32.
- ANUGA, SWMM/pyswmm and OpenFOAM run on the CPU cores. For OpenFOAM, Docker images are the simplest route *(check docs for Apple Silicon images)*.
- Keep large data on an external SSD. 2.5D tiles grow fast (Section 11.3).

**Colab:**
- T4: fp16 + gradient scaler (no bf16). L4/A100: bf16.
- Mount Google Drive, write checkpoints every 500–1000 steps, and make all scripts resumable from the last checkpoint.
- Copy datasets to the Colab local disk (`/content`) at session start. Reading from Drive during training is slow.
- Free Colab has few CPU cores: don't run ANUGA or OpenFOAM there.

**Storage estimates:**

| Product | Size |
|---|---|
| 1.5 km tile at 5 m (300 × 300) × 4 variables × float16 × 100 steps | ~72 MB per event |
| 12 tiles × 20 events | ~17 GB (compress with Zarr + zstd; keep maxima + every 2nd step if needed) |
| 1.5 km tile at 2 m (750 × 750) | ~6× larger |
| CFD case, 5 M cells, 30 saved times | 5–20 GB |
| Viewer tiles per event (city, z10–16) | 0.2–2 GB |

---

## 12. Glossary and key references

| Term | Meaning |
|---|---|
| 2.5D | 2D shallow-water physics on a grid that includes 3D city geometry (buildings, kerbs, walls) |
| 1D/2D coupling (dual drainage) | Underground drain network (1D) linked to the surface flow (2D) through inlets and manholes |
| CFD | Computational fluid dynamics: full 3D flow equations |
| VOF | Volume of fluid: tracks the water–air interface with a phase fraction (alpha) |
| WSE | Water surface elevation = ground + depth |
| nDSM | Normalised DSM = DSM − DTM (object heights) |
| Nesting | Passing boundary conditions from a coarse model to a finer one |
| Downscaling | Learning fine-resolution fields from coarse fields + fine static data |
| POD / ROM | Proper orthogonal decomposition / reduced-order model: compresses many simulations into a few modes |
| Terrarium | RGB elevation encoding: `(R·256 + G + B/256) − 32768` |
| PMTiles | Single-file tile archive for web maps |
| Surcharge | Drain node head above ground: water spills out |

**Key references** (to read before each stage):
- Bates, Horritt & Fewtrell (2010): local inertial formulation (LISFLOOD-FP). Section 3.5.
- de Almeida, Bates, Freer & Souvignet (2012): improved (q-centred) local inertial scheme.
- Sanders, Schubert & Gallegos (2008): integral porosity shallow-water model for urban floods. Section 3.2.
- Chen, Djordjević, Leandro & Savić (2007): surface/sewer interaction (dual drainage). Section 2.4.
- Rubinato et al. (2017): laboratory calibration of manhole exchange coefficients. Section 2.4.
- Pfaff et al. (2021): MeshGraphNets. Sections 2.8 and 4.7.
- Holmes, Lumley & Berkooz: POD (reduced-order modelling). Section 4.7.
- OpenFOAM `interFoam` user guide; City4CFD documentation; EPA SWMM 5 reference manual; pyswmm docs.
