"""Checks for the 3D viewer data. Exits with an error if any check fails.

  .venv/Scripts/python scripts/check_viewer_data.py [--src ../hyderabad-flood-surrogate]
"""
import argparse
import glob
import gzip
import hashlib
import json
import os
import re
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


def js_function(src_js, name):
    m = re.search(rf"(?:async )?function {name}\(.*?\n\}}\n", src_js, re.S)
    return m.group(0) if m else ""


def demo_layer_checks(src, m3):
    """3D-2 demo layer (OSM nalas) must stay display-only and always labelled."""
    demo_path = os.path.join(DATA, "demo_drains", "osm_nalas.json")
    if not os.path.exists(demo_path):
        check(False, "demo layer: viewer/data/demo_drains/osm_nalas.json exists (run scripts/build_demo_drains.py)")
        return
    demo = json.load(open(demo_path))
    app = open(os.path.join(ROOT, "viewer", "app.js"), encoding="utf-8").read()
    html = open(os.path.join(ROOT, "viewer", "index.html"), encoding="utf-8").read()
    js_label = re.search(r"const DEMO_LABEL = '([^']*)'", app).group(1)

    # 1. depths and scores cannot change: data files are byte-identical to the export, and the layer code never touches them
    bad = [f for f, h in m3["sha256"].items() if hashlib.sha256(open(os.path.join(DATA, f), "rb").read()).hexdigest() != h]
    check(not bad, f"demo test 1a: all {len(m3['sha256'])} depth/score/layer files byte-identical to the export (changed: {bad or 'none'})")
    layer_code = "".join(js_function(app, n) for n in ("loadDemoDrains", "placeDemoDrains", "setDemoDrains"))
    touches = [w for w in ("showFrame", "depthAttr", "S.frames", "S.peak", "scoresBox", "'stats'", "'scores'") if w in layer_code]
    check(len(layer_code) > 200 and not touches, f"demo test 1b: layer functions never touch depths, stats or scores (found: {touches or 'none'})")
    leaks = [n for n in ("showFrame", "scoresBox", "frameDepth") if "demo" in js_function(app, n).lower()]
    check(not leaks, f"demo test 1c: depth and score functions never read the demo layer (found in: {leaks or 'none'})")

    # 2. banner: same text everywhere, shown exactly when the layer is on, no way to dismiss it
    set_fn = js_function(app, "setDemoDrains")
    check(js_label == demo["meta"]["label"] and "b.textContent = DEMO_LABEL" in set_fn
          and "b.style.display = on ? 'block' : 'none'" in set_fn,
          "demo test 2a: banner text equals the data file's label and is shown whenever the layer is on")
    banner_html = re.search(r'<div id="demoBanner"[^>]*>(.*?)</div>', html, re.S)
    check(bool(banner_html) and "button" not in banner_html.group(0).lower() and "dd.checked = false" in app,
          "demo test 2b: the banner has no close control, and the layer starts off")

    # 3. nothing that produces depths or scores reads the demo files
    scoring = [os.path.join(ROOT, "scripts", "export_viewer_data.py")]
    for ext in ("py", "c", "sh", "ipynb"):   # every code file in the 2D repo, wherever it lives
        scoring += [p for p in glob.glob(os.path.join(src, "**", f"*.{ext}"), recursive=True) if ".venv" not in p]
    users = [os.path.relpath(p, os.path.dirname(ROOT)) for p in scoring
             if re.search(r"demo_drains|osm_nalas", open(p, encoding="utf-8", errors="ignore").read())]
    app_refs = [m.start() for m in re.finditer(r"demo_drains/", app)]
    in_loader = js_function(app, "loadDemoDrains")
    check(not users and len(app_refs) == 1 and "demo_drains/" in in_loader,
          f"demo test 3: no export/simulator/scoring code reads demo_drains ({len(scoring)} files checked; users: {users or 'none'}); "
          "the viewer loads it in one place only")

    # 4. credits and source: OpenStreetMap (ODbL); GHMC only ever as 'not GHMC'
    texts = [json.dumps(demo["meta"]), js_label, html, re.search(r'id="demoLegend".*?</span>', app, re.S).group(0)]
    ghmc_ok = all(t[max(0, m.start() - 4):m.start()] == "not " for t in texts for m in re.finditer("GHMC", t))
    check("OpenStreetMap contributors (ODbL)" in html and "OpenStreetMap contributors (ODbL)" in demo["meta"]["source"]
          and "GHMC" not in demo["meta"]["source"] and ghmc_ok,
          "demo test 4: credits name OpenStreetMap contributors (ODbL); GHMC appears only as 'not GHMC'")
    n_pts = sum(len(line["pts"]) for line in demo["lines"])
    print(f"INFO demo layer: {len(demo['lines'])} OSM lines, {n_pts} points, kinds {demo['meta']['counts']}, fetched {demo['meta']['fetched']}")


def city_checks(m3):
    """City map (OSM data + Open Buildings) and 3D building boxes in viewer/data/city/."""
    d = os.path.join(DATA, "city")
    if not os.path.exists(os.path.join(d, "meta.json")):
        print("INFO city map not exported (scripts/export_city_map.py); the viewer falls back to the hillshade")
        return
    meta = json.load(open(os.path.join(d, "meta.json"), encoding="utf-8"))
    n = meta["n_boxes"]
    f = np.frombuffer(gzip.decompress(open(os.path.join(d, "buildings.f32.gz"), "rb").read()), dtype="<f4")
    real = np.frombuffer(gzip.decompress(open(os.path.join(d, "buildings_real.u8.gz"), "rb").read()), dtype="u1")
    check(f.size == 6 * n and real.size == n and int(real.sum()) == meta["n_real_height"],
          f"city: {n:,} building boxes, {int(real.sum()):,} with real OSM heights, arrays consistent")
    c, r, L, W, ang, h = f.reshape(6, n)
    check(bool((c > -1).all() and (c < m3["nx"]).all() and (r > -1).all() and (r < m3["ny"]).all()),
          "city: every building box sits inside the viewer grid")
    check(bool((L > 0).all() and (W > 0).all() and (h >= 1).all() and (h <= 300).all()),
          f"city: box sizes plausible (length {L.min():.1f}-{L.max():.0f} m, height {h.min():.0f}-{h.max():.0f} m)")
    lab = meta["label"]
    check(all(w in lab for w in ("ASSUMED", "REAL", "context only", "OpenStreetMap", "Open Buildings")) and
          "(c) OpenStreetMap contributors (ODbL)" in meta["credits"] and "Google Open Buildings v3 (CC BY 4.0)" in meta["credits"],
          "city: label says heights ASSUMED except OSM (REAL), buildings are context only; credits OSM (ODbL) and Open Buildings (CC BY 4.0)")
    from PIL import Image
    w, hgt = Image.open(os.path.join(d, "basemap.jpg")).size
    a = m3["transform"][0]
    aspect = (m3["ny"] - 1) * a / ((m3["nx"] - 1) * a)
    check((w, hgt) == (meta["map"]["width"], meta["map"]["height"]) and abs(hgt / w - aspect) < 1e-3,
          f"city: map image {w} x {hgt} px spans cell centre to cell centre (aspect {hgt / w:.4f} vs grid {aspect:.4f})")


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

    demo_layer_checks(src, m3)
    city_checks(m3)

    if fails:
        sys.exit(f"{len(fails)} check(s) failed")
    print("ALL CHECKS PASS")


if __name__ == "__main__":
    main()
