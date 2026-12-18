"""Check that the viewer's ground (dem_m) is a clean 150 m aggregate of the public Copernicus GLO-30 tile.

  .venv/Scripts/python scripts/audit_terrain.py [--src ../hyderabad-flood-surrogate]
Repeats the 2D build's steps (scripts/build_static.py): bilinear warp to a 30 m grid on the same origin, then 5 x 5
blocks, mean (or the 20th percentile where built-up > 50 %). Bridge removal is not repeated (no OSM file here), so
bridge cells show up as differences. Writes data_audit/terrain_check.md.
"""
import argparse
import json
import os
import urllib.request

import netCDF4
import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.transform import from_origin
from rasterio.warp import reproject

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TILE = "Copernicus_DSM_COG_10_N17_00_E078_00_DEM"
URL = f"https://copernicus-dem-30m.s3.amazonaws.com/{TILE}/{TILE}.tif"
RAW = os.path.join(ROOT, "data_audit", "raw", f"{TILE}.tif")
OUT = os.path.join(ROOT, "data_audit", "terrain_check.md")


def stats(d):
    a = np.abs(d)
    return dict(n=int(d.size), mean=float(d.mean()), mean_abs=float(a.mean()), p95_abs=float(np.percentile(a, 95)),
                p99_abs=float(np.percentile(a, 99)), max_abs=float(a.max()))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=os.path.join(ROOT, "..", "hyderabad-flood-surrogate"))
    src = os.path.abspath(ap.parse_args().src)
    if not os.path.exists(RAW) or os.path.getsize(RAW) < 5_000_000:
        os.makedirs(os.path.dirname(RAW), exist_ok=True)
        print(f"downloading {URL}")
        urllib.request.urlretrieve(URL, RAW)
    m3 = json.load(open(os.path.join(ROOT, "viewer", "data", "meta3d.json")))
    a, _, x0, _, _, y1 = m3["transform"]
    ny, nx = m3["ny"], m3["nx"]
    dem30 = np.full((ny * 5, nx * 5), np.nan, dtype="float32")
    with rasterio.open(RAW) as s:
        reproject(rasterio.band(s, 1), dem30, src_crs=s.crs, dst_transform=from_origin(x0, y1, 30, 30), dst_crs=m3["crs"],
                  resampling=Resampling.bilinear, src_nodata=s.nodata, dst_nodata=np.nan)
    blk = dem30.reshape(ny, 5, nx, 5).transpose(0, 2, 1, 3).reshape(ny, nx, 25)

    ds = netCDF4.Dataset(os.path.join(src, "data", "hyderabad", "static_layers_150m.nc"))
    dem_m = np.ma.filled(ds["dem_m"][:], np.nan)
    built = np.ma.filled(ds["built_frac"][:], 0) > 0.5
    dom = np.ma.filled(ds["domain_mask"][:], 0) == 1
    covered = ~np.isnan(blk).any(-1)
    agg = np.where(built, np.nanpercentile(blk, 20, axis=-1), np.nanmean(blk, axis=-1))
    plain_mean = np.nanmean(blk, axis=-1)

    ok = dom & covered
    res = {
        "all domain cells (same rule as 2D: mean, p20 in built-up)": stats((agg - dem_m)[ok]),
        "not built-up cells (mean)": stats((agg - dem_m)[ok & ~built]),
        "built-up cells (p20)": stats((agg - dem_m)[ok & built]),
        "plain mean everywhere vs dem_m (shows the effect of the p20 rule)": stats((plain_mean - dem_m)[ok]),
    }
    clean = res["not built-up cells (mean)"]
    verdict = ("CLEAN, meaning REPRODUCIBLE: away from bridges, dem_m equals the 5 x 5 aggregate of the public tile, so 3D-3 "
               "would start from the same ground as 3D-1. This is not a terrain accuracy check: GLO-30 is a surface model "
               "(trees and buildings included) and the p20 rule is a workaround for that"
               if clean["p95_abs"] < 0.05 else "NOT CLEAN: differences beyond bridge cells; investigate before 3D-3")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("# Terrain check: viewer ground vs Copernicus GLO-30\n\n")
        f.write(f"- Tile: `{TILE}` from {URL} (public, no account). Grid: {nx} x {ny} cells of 150 m, origin x={x0:.0f}, "
                f"y={y1:.0f}, {m3['crs']}. Domain cells covered by the tile: {int(ok.sum())} of {int(dom.sum())}.\n")
        f.write("- Method repeats `build_static.py`: bilinear warp to 30 m on the same origin, 5 x 5 blocks, mean, or the "
                "20th percentile where built-up > 50 %. Bridge removal is **not** repeated, so cells near highway bridges "
                "differ by design.\n\n")
        f.write("| Cells | n | mean diff (m) | mean abs (m) | p95 abs (m) | p99 abs (m) | max abs (m) |\n|---|---|---|---|---|---|---|\n")
        for k, v in res.items():
            f.write(f"| {k} | {v['n']} | {v['mean']:+.3f} | {v['mean_abs']:.3f} | {v['p95_abs']:.3f} | {v['p99_abs']:.3f} | {v['max_abs']:.2f} |\n")
        f.write(f"\n**Verdict:** {verdict}.\n")
    for k, v in res.items():
        print(f"{k}: mean {v['mean']:+.3f}, p95 abs {v['p95_abs']:.3f}, max abs {v['max_abs']:.2f} m (n={v['n']})")
    print(verdict)


if __name__ == "__main__":
    main()
