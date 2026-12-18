"""3D-3 prototype: MOCK hi-res runs (10 m) on tiles A, B, C for the downscaler. Surface solver + the 2D model's drain sink.

  .venv/Scripts/python -m stages.s3_sims
"""
import multiprocessing as mp
import os
import time

import numpy as np

from .common import TILES, V, WORK, load_static
from .solver import Rain, Surface
from .storms import BLOCK_S, blocks_with_recession, storm_list

OUT = os.path.join(WORK, "s3")


def run(args):
    import torch
    torch.set_num_threads(1)
    tname, st = args
    path = os.path.join(OUT, f"{tname}_{st['id']}.npz")
    if os.path.exists(path):
        return path, None
    t = TILES[tname]
    s = load_static(t)
    wall = s["building"] == 1
    sf, rain = Surface(s["z"], s["manning"], wall, t.dx), Rain(s["cn"], wall, t.dx)
    sink_ms = s["drain_mmph"] * (1 - V("losses", "drain_blockage")) / 1000.0 / 3600.0 * (~wall)
    every = int(V("storms", "output_every_min") * 60 / BLOCK_S)
    frames, vol_sink, t0 = [], 0.0, time.time()
    for k, p in enumerate(blocks_with_recession(st)):
        src = rain.block(p, BLOCK_S)
        tt = 0.0
        while tt < BLOCK_S - 1e-9:
            dt = min(sf.stable_dt(), BLOCK_S - tt)
            h = sf.h
            take = np.minimum(sink_ms, h / dt + src)            # drain sink, never more than is there
            vol_sink += dt * float(take.sum()) * t.dx * t.dx
            sf.step(dt, torch.as_tensor(src - take))
            tt += dt
        if (k + 1) % every == 0:
            frames.append(sf.h.astype("float16"))
    inflow = rain.vol_rain - rain.vol_loss
    err = 100 * (inflow - sf.storage() - sf.vol_out - vol_sink + sf.vol_clip) / max(inflow, 1e-9)
    np.savez_compressed(path, h=np.array(frames), mass_error_pct=err, seconds=time.time() - t0, **{k: v for k, v in st.items() if k != "id"})
    return path, err


def main():
    os.makedirs(OUT, exist_ok=True)
    jobs = []
    for i, (name, t) in enumerate(TILES.items()):
        for st in storm_list(V("storms", "per_tile"), V("storms", "seed") + i):
            jobs.append((name, st))
    t0 = time.time()
    with mp.Pool(4) as pool:
        for path, err in pool.imap_unordered(run, jobs):
            print(f"{os.path.basename(path)}  mass error {err if err is None else round(float(err), 5)} %  ({time.time() - t0:.0f} s)", flush=True)


if __name__ == "__main__":
    main()
