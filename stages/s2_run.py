"""3D-2 prototype runs on Tile A: one design storm shape, surface only vs MOCK pipes at three clogging levels.

  .venv/Scripts/python -m stages.s2_run
"""
import json
import multiprocessing as mp
import os
import time

import numpy as np

from .common import P, TILES, V, WORK, load_static
from .coupled import Coupled
from .export import depth_u8, export_assumptions, export_tile, write_gz, write_json
from .network import build_network, manning_full
from .storms import BLOCK_S, blocks_with_recession

TILE = "A"
STORM = dict(id="s2_demo", duration_h=2.0, total_mm=90.0, peak_frac=0.4)


def run_case(args):
    import torch
    torch.set_num_threads(1)
    case, clog = args
    if case.endswith("_cap05"):            # sensitivity run only: surcharge cap 0.5 instead of the YAML value
        P["inlets"]["surcharge_cap_frac"]["value"] = 0.5
    t = TILES[TILE]
    s = load_static(t)
    net = None
    if case != "surface_only":
        net = build_network(t, s, json.load(open(os.path.join(t.dir, "roads.json"))), json.load(open(os.path.join(t.dir, "waterways.json"))))
    c = Coupled(s, t.dx, net, clog=clog)
    every = int(V("storms", "output_every_min") * 60 / BLOCK_S)
    frames, fill, spill, qf = [depth_u8(c.sf.h)], [], [], []
    t0, steps = time.time(), 0
    blocks = blocks_with_recession(STORM)
    for k, p in enumerate(blocks):
        src = c.rain.block(p, BLOCK_S)
        tt = 0.0
        while tt < BLOCK_S - 1e-9:
            dt = min(c.stable_dt(), BLOCK_S - tt)
            c.step(dt, src)
            tt += dt
            steps += 1
        if (k + 1) % every == 0:
            frames.append(depth_u8(c.sf.h))
            if net is not None:
                fill.append(np.clip(np.round(net.y / net.D_node * 100), 0, 255).astype("u1"))      # % of pipe height, >100 = surcharged
                spill.append((net.H > net.rim).astype("u1"))
                cap = manning_full(net.D, np.maximum(np.abs(net.inv[net.a] - net.inv[net.b]) / net.L, V("pipes", "min_slope")), net.n)
                qf.append(np.clip(np.round(np.abs(net.Q) / cap * 100), 0, 255).astype("u1"))
    el = time.time() - t0
    out = dict(case=case, clog=clog, steps=steps, seconds=round(el, 1), ms_per_step=round(1000 * el / steps, 2), budget=c.budget(),
               vol_street_to_pipes=round(c.vol_exch_in), vol_surcharge_to_street=round(c.vol_exch_out),
               vol_pipes_to_waterways=round(c.vol_outfall_out), vol_waterway_backflow=round(c.vol_outfall_back),
               vol_out_of_tile_in_pipes=round(net.vol_edge_out) if net is not None else 0,
               limiter_share_of_steps=round(net.limiter_steps / max(net.steps, 1), 4) if net is not None else 0,
               limiter_share_of_node_steps=round(net.limited_node_steps / max(net.steps * net.nn, 1), 5) if net is not None else 0,
               vol_refused_by_limiter=round(net.vol_limited, 1) if net is not None else 0,
               peak_slot_volume_m3=round(net.peak_slot_vol, 1) if net is not None else 0,
               max_slot_courant=round(net.max_courant, 3) if net is not None else 0,
               surcharge_cap_frac=V("inlets", "surcharge_cap_frac"),
               network=net.report if net is not None else None)
    np.savez_compressed(os.path.join(WORK, f"s2_{case}.npz"), frames=np.array(frames), fill=np.array(fill) if fill else np.zeros(0),
                        spill=np.array(spill) if spill else np.zeros(0), qf=np.array(qf) if qf else np.zeros(0))
    return out


def main():
    t = TILES[TILE]
    cases = [("surface_only", 0.0)] + [(f"pipes_clog{int(c * 100)}", c) for c in V("inlets", "clog_scenarios")] + [("pipes_clog0_cap05", 0.0)]
    with mp.Pool(min(5, len(cases))) as pool:
        results = pool.map(run_case, cases)
    export_tile(t)
    export_assumptions()
    s = load_static(t)
    net = build_network(t, s, json.load(open(os.path.join(t.dir, "roads.json"))), json.load(open(os.path.join(t.dir, "waterways.json"))))
    col, row = t.to_px(net.xy[:, 0], net.xy[:, 1])
    write_json("s2/network.json", dict(
        nodes=[dict(c=round(float(a), 2), r=round(float(b), 2), rim=round(float(rm), 2), inv=round(float(iv), 2), D=round(float(d), 2), kind=int(k))
               for a, b, rm, iv, d, k in zip(col, row, net.rim, net.inv, net.D_node, net.kind)],
        links=[dict(a=int(a), b=int(b), D=float(d)) for a, b, d in zip(net.a, net.b, net.D)],
        label="MOCK storm-pipe network: collectors along OSM major roads with assumed sizes and depths. Not GHMC data."))
    blocks = blocks_with_recession(STORM)
    every = int(V("storms", "output_every_min") * 60 / BLOCK_S)
    rain = [float(blocks[i:i + every].sum()) for i in range(0, len(blocks), every)]
    open_ = s["building"] == 0
    summary = []
    for r in results:
        d = np.load(os.path.join(WORK, f"s2_{r['case']}.npz"))
        write_gz(f"s2/{r['case']}_depth.u8.gz", d["frames"])
        if d["fill"].size:
            write_gz(f"s2/{r['case']}_fill.u8.gz", d["fill"])
            write_gz(f"s2/{r['case']}_spill.u8.gz", d["spill"])
            write_gz(f"s2/{r['case']}_qf.u8.gz", d["qf"])
        wet = [(f.astype(float) * 0.02 >= 0.15)[open_].mean() * open_.sum() * t.dx * t.dx / 1e6 for f in d["frames"]]
        r["peak_flooded_km2"] = round(max(wet), 4)
        r["flooded_km2"] = [round(w, 4) for w in wet]
        r["max_spilling_manholes"] = int(d["spill"].sum(1).max()) if d["spill"].size else 0
        summary.append(r)
        print(f"{r['case']}: {r['steps']} steps, {r['seconds']} s ({r['ms_per_step']} ms/step), mass error {r['budget']['error_pct']:+.4f} %, "
              f"peak flooded {r['peak_flooded_km2']:.3f} km2; m3: street->pipes {r['vol_street_to_pipes']}, surcharge->street {r['vol_surcharge_to_street']}, "
              f"pipes->waterways {r['vol_pipes_to_waterways']}, waterway backflow {r['vol_waterway_backflow']}, out of tile {r['vol_out_of_tile_in_pipes']}; "
              f"max manholes spilling {r['max_spilling_manholes']}; limiter in {100 * r['limiter_share_of_steps']:.1f} % of steps, "
              f"{100 * r['limiter_share_of_node_steps']:.2f} % of manhole-steps, refused {r['vol_refused_by_limiter']} m3; "
              f"peak slot volume {r['peak_slot_volume_m3']} m3; max c dt/L {r['max_slot_courant']}")
    write_json("s2/runs.json", dict(tile=TILE, storm=STORM, frame_minutes=V("storms", "output_every_min"), rain_mm_per_frame=rain,
                                    n_frames=len(rain) + 1, runs=summary, label=V("label", "banner")))


if __name__ == "__main__":
    main()
