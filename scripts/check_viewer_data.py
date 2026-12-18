"""Checks for the 3D viewer data. Exits with an error if any check fails.

  .venv/Scripts/python scripts/check_viewer_data.py [--src ../hyderabad-flood-surrogate]
"""
import argparse
import gzip
import json
import os
import sys

import netCDF4
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "viewer", "data")
fails = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg)
    if not ok:
        fails.append(msg)


def load(name, dtype):
    return np.frombuffer(gzip.decompress(open(os.path.join(DATA, name), "rb").read()), dtype=dtype)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=os.path.join(ROOT, "..", "hyderabad-flood-surrogate"))
    src = os.path.abspath(ap.parse_args().src)
    m3, meta = json.load(open(os.path.join(DATA, "meta3d.json"))), json.load(open(os.path.join(DATA, "meta.json")))
    ny, nx, n = m3["ny"], m3["nx"], m3["ny"] * m3["nx"]

    ds = netCDF4.Dataset(os.path.join(src, "data", "hyderabad", "static_layers_150m.nc"))
    for name, var in (("ground_dm.u16.gz", "dem_m"), ("bed_dm.u16.gz", "bed_m")):
        dec = load(name, "<u2").astype("float64") * m3["height_scale_m"] + m3["zbase_m"]
        err = np.abs(dec - np.ma.filled(ds[var][:], np.nan).ravel()).max()
        check(dec.size == n and err <= 0.05 + 1e-9, f"{name}: {dec.size} cells, round-trip error {err:.3f} m (limit 0.05)")
    ground = load("ground_dm.u16.gz", "<u2").astype("float64") * m3["height_scale_m"]
    bed = load("bed_dm.u16.gz", "<u2").astype("float64") * m3["height_scale_m"]
    check((bed <= ground + 0.1).all(), "simulator bed is never above the ground (within 0.1 m)")

    lat = np.ma.filled(ds["lat"][:], np.nan)
    lon = np.ma.filled(ds["lon"][:], np.nan)
    check(lat[0].mean() > lat[-1].mean() and lon[:, 0].mean() < lon[:, -1].mean(),
          "orientation: row 0 is north, column 0 is west (viewer maps row to +z = south, column to +x = east)")
    tr = m3["transform"]
    check(tr == meta["transform"] and tr[0] == 150 and tr[4] == -150 and (tr[2], tr[5]) == (201450.0, 1954800.0),
          f"cell (0,0) corner at x={tr[2]}, y={tr[5]} (EPSG:32644), 150 m cells, same transform as the 2D demo")
    # Hussain Sagar centre, approx. 17.4239 N, 78.4738 E (assumed reference point)
    r, c = np.unravel_index(np.argmin((lat - 17.4239) ** 2 + (lon - 78.4738) ** 2), lat.shape)
    lake2d = np.ma.filled(ds["lake_mask"][:], 0) == 1
    check(bool(lake2d[r - 1:r + 2, c - 1:c + 2].any()), f"landmark: Hussain Sagar (17.4239 N, 78.4738 E) falls on lake cells near row {r}, col {c}")

    lake = load("lake.u8.gz", "u1").astype(bool)
    for s in meta["storms"]:
        for kind in ("sim", "ai") if s["has_ai"] else ("sim",):
            a = load(f"{s['id']}_{kind}.u8.gz", "u1")
            ok = a.size == s["T"] * n
            check(ok, f"{s['id']} {kind}: {a.size // n if n else 0} frames, meta says {s['T']}")
            if ok:
                f = a.reshape(s["T"], n)
                check(int(f[:, lake].max()) == 0, f"{s['id']} {kind}: lakes carry no flood depth")
                wet = f >= 3
                below = wet & (bed[None, :] + f * m3["depth_unit_m"] < ground[None, :])
                share = below.sum() / max(wet.sum(), 1)
                print(f"INFO {s['id']} {kind}: {share:.1%} of wet cell-frames hold water inside a channel below street level "
                      f"(the viewer draws these at street level)")

    if fails:
        sys.exit(f"{len(fails)} check(s) failed")
    print("ALL CHECKS PASS")


if __name__ == "__main__":
    main()
