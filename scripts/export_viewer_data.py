"""Stage 3D-1: export data for the 3D viewer from the 2D repo (vishnu601/hyderabad-flood-surrogate).

  .venv/Scripts/python scripts/export_viewer_data.py --src ../hyderabad-flood-surrogate
  .venv/Scripts/python scripts/check_viewer_data.py

Heights are written as uint16 decimetres above `zbase_m`. The simulator measures depth from `bed_m`
(ground with nalas burned in and lake beds lowered), so the viewer needs both `ground` and `bed`.
Storm frames are copied unchanged from the 2D demo export (uint8, 2 cm units, lakes set to 0).
"""
import argparse
import datetime
import gzip
import hashlib
import json
import os
import shutil
import subprocess

import netCDF4
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "viewer", "data")
HEIGHT_SCALE_M = 0.1


def read(ds, name):
    a = ds[name][:]
    return np.ma.filled(a, np.nan).astype("float64") if a.dtype.kind == "f" else np.ma.filled(a, 0)


def write_gz(name, arr):
    with open(os.path.join(OUT, name), "wb") as f:
        f.write(gzip.compress(np.ascontiguousarray(arr).tobytes(), 6, mtime=0))   # mtime=0: same data, same bytes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=os.path.join(ROOT, "..", "hyderabad-flood-surrogate"))
    src = os.path.abspath(ap.parse_args().src)
    demo = os.path.join(src, "demo", "data")
    os.makedirs(OUT, exist_ok=True)

    ds = netCDF4.Dataset(os.path.join(src, "data", "hyderabad", "static_layers_150m.nc"))
    ground, bed = read(ds, "dem_m"), read(ds, "bed_m")
    assert not np.isnan(ground).any() and not np.isnan(bed).any(), "NaN in heights"
    zbase = float(np.floor(min(ground.min(), bed.min())))
    for name, z in (("ground_dm.u16.gz", ground), ("bed_dm.u16.gz", bed)):
        q = np.round((z - zbase) / HEIGHT_SCALE_M)
        assert q.max() < 65535
        write_gz(name, q.astype("<u2"))
    write_gz("domain.u8.gz", (read(ds, "domain_mask") == 1).astype("u1"))
    write_gz("lake.u8.gz", (read(ds, "lake_mask") == 1).astype("u1"))

    meta = json.load(open(os.path.join(demo, "meta.json")))
    ny, nx = ground.shape
    assert (meta["ny"], meta["nx"]) == (ny, nx), "demo export and static layers disagree on grid size"
    files = ["meta.json", "base.png", "nala.u8.gz", "places.json"]
    for s in meta["storms"]:
        files.append(f"{s['id']}_sim.u8.gz")
        if s["has_ai"]:
            files.append(f"{s['id']}_ai.u8.gz")
    for f in files:
        shutil.copyfile(os.path.join(demo, f), os.path.join(OUT, f))

    summary = {}
    with open(os.path.join(src, "runs", "model", "test_summary.csv")) as f:
        head = f.readline().strip().split(",")
        for line in f:
            row = dict(zip(head, line.strip().split(",")))
            kind = row.pop("kind")
            summary[kind] = {k: float(v) for k, v in row.items()}
    test_info = json.load(open(os.path.join(src, "runs", "model", "test_info.json")))

    sha256 = {f: hashlib.sha256(open(os.path.join(OUT, f), "rb").read()).hexdigest() for f in
              files + ["ground_dm.u16.gz", "bed_dm.u16.gz", "domain.u8.gz", "lake.u8.gz"]}
    commit = subprocess.run(["git", "-C", src, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    meta3d = dict(
        ny=ny, nx=nx, cell_m=float(ds.cell_size_m), crs=ds.crs, vertical_datum=ds.vertical_datum,
        transform=[float(v) for v in ds.transform], zbase_m=zbase, height_scale_m=HEIGHT_SCALE_M, depth_unit_m=0.02,
        ground_min_m=round(float(ground.min()), 2), ground_max_m=round(float(ground.max()), 2),
        test_summary=summary, n_test_storms=test_info["n_test_storms"], test_threshold_m=test_info["threshold_m"],
        source_repo="vishnu601/hyderabad-flood-surrogate", source_commit=commit or "unknown",
        created=datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), files=files, sha256=sha256,
    )
    json.dump(meta3d, open(os.path.join(OUT, "meta3d.json"), "w"), indent=1)
    size = sum(os.path.getsize(os.path.join(OUT, f)) for f in sha256)
    print(f"grid {ny} x {nx}, ground {ground.min():.1f}-{ground.max():.1f} m, {len(meta['storms'])} storms, "
          f"{size / 1e6:.1f} MB in {OUT}, source commit {commit[:7]}")


if __name__ == "__main__":
    main()
