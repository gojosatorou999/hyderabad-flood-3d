"""Checks for the stage prototypes (3D-2, 3D-3, 3D-4) and their isolation from the pitch viewer.

  .venv/Scripts/python scripts/check_stages.py [--skip-physics]
"""
import argparse
import glob
import hashlib
import json
import os
import re
import sys

import numpy as np
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
VIEW = os.path.join(ROOT, "viewer")
SD = os.path.join(VIEW, "data", "stages")
fails = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg)
    if not ok:
        fails.append(msg)


def read(p):
    return open(p, encoding="utf-8", errors="ignore").read()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-physics", action="store_true")
    args = ap.parse_args()
    P = yaml.safe_load(open(os.path.join(ROOT, "configs", "stages_assumptions.yaml"), encoding="utf-8"))
    code = {p: read(p) for p in glob.glob(os.path.join(ROOT, "stages", "*.py"))}

    # 1. assumptions: single source
    used = {m for s in code.values() for m in re.findall(r'V\("(\w+)", "(\w+)"\)', s)}
    have = {(sec, k) for sec, v in P.items() for k in v}
    malformed = [f"{s}.{k}" for s, v in P.items() for k, e in v.items() if set(e) != {"value", "reason", "range", "used_in"}]
    check(not (used - have), f"assumptions: every V(section, key) read by stage code exists in the YAML ({len(used)} keys; missing: {sorted(used - have) or 'none'})")
    check(not (have - used - {('label', 'banner')}) , f"assumptions: no YAML entry is unused (unused: {sorted(have - used - {('label', 'banner')}) or 'none'})")
    check(not malformed, f"assumptions: every entry has value, reason, range, used_in (malformed: {malformed or 'none'})")
    label = P["label"]["banner"]["value"]
    check(all(w in label for w in ("Locations are real, values are not", "Not a warning system", "Not used in any score", "PROTOTYPE WITH MOCK DATA")),
          "label: banner says prototype with mock data, locations real / values not, not a warning system, not used in any score")
    page_json = json.load(open(os.path.join(SD, "assumptions.json"), encoding="utf-8"))
    check(page_json["label"] == label and len(page_json["rows"]) == sum(len(v) for v in P.values()),
          f"assumptions: the page's table is generated from the YAML ({len(page_json['rows'])} rows) and carries the same banner")

    # 2. tiles on the 150 m grid
    for meta_p in sorted(glob.glob(os.path.join(SD, "tiles", "*", "meta.json"))):
        m = json.load(open(meta_p, encoding="utf-8"))
        c0, r0 = m["coarse_cell"]
        ok = (abs(201450 + 150 * c0 - m["origin"][0]) < 1e-6 and abs(1954800 - 150 * r0 - m["origin"][1]) < 1e-6
              and abs(m["n"] * m["dx"] - 1500) < 1e-6 and (150 / m["dx"]).is_integer())
        check(ok and m["label"] == label, f"tile {m['name']}: corner ({m['origin'][0]:.0f}, {m['origin'][1]:.0f}) = 150 m cell ({c0}, {r0}); "
              f"{m['n']} x {m['n']} cells of {m['dx']} m = 1.5 km; row 0 north; banner label in the data")

    # 3. isolation from the pitch viewer
    m3 = json.load(open(os.path.join(VIEW, "data", "meta3d.json")))
    bad = [f for f, h in m3["sha256"].items() if hashlib.sha256(open(os.path.join(VIEW, "data", f), "rb").read()).hexdigest() != h]
    check(not bad, f"isolation: all {len(m3['sha256'])} pitch data files byte-identical (changed: {bad or 'none'})")
    pitch = read(os.path.join(VIEW, "index.html")) + read(os.path.join(VIEW, "app.js"))
    check("stages" not in pitch.lower(), "isolation: the pitch viewer (index.html, app.js) has no link or reference to the stages page")
    users = []
    for p in glob.glob(os.path.join(ROOT, "scripts", "*.py")) + glob.glob(os.path.join(ROOT, "..", "hyderabad-flood-surrogate", "**", "*.py"), recursive=True):
        if os.path.basename(p) == "check_stages.py":
            continue
        if re.search(r"^\s*(from|import)\s+stages\b", read(p), re.M):
            users.append(os.path.basename(p))
    check(not users, f"isolation: no export, scoring or 2D code imports the stage code (importers: {users or 'none'})")
    js = read(os.path.join(VIEW, "stages.js"))
    check(js.count("fetch(") == 1 and "const STAGE_ROOT = 'data/stages/';" in js and re.search(r"async function loadStage\([^)]*\) \{\n  const r = await fetch\(STAGE_ROOT \+ rel\)", js) is not None,
          "isolation: the stages page reads data through one function, from data/stages/ only")
    exp = read(os.path.join(ROOT, "stages", "export.py"))
    writers = [p for p, s in code.items() if re.search(r"open\([^)]*viewer", s) and not p.endswith("export.py")]
    check('OUT = os.path.join(ROOT, "viewer", "data", "stages")' in exp and not writers,
          "isolation: stage code writes viewer files only through stages/export.py, under viewer/data/stages/")

    # 4. labels and wording on the page
    html = read(os.path.join(VIEW, "stages.html"))
    check("PROTOTYPE, MOCK DATA" in html.split("<title>")[1].split("</title>")[0] and "PROTOTYPE · MOCK DATA" in html and 'id="banner"' in html,
          "labels: title, in-canvas watermark and banner are present")
    check("ROM method demo (analytic stand-in, no CFD)" in html and "CFD hotspot" not in html + js,
          "labels: 3D-4 is named 'ROM method demo (analytic stand-in, no CFD)', never 'CFD hotspot'")
    check(js.count("vs mock hi-res simulator, mock storms") >= 1 and "mock hi-res simulator" in js, "labels: scores carry 'vs mock hi-res simulator, mock storms'")
    check("COL.realBldg" in js and "COL.mockBldg" in js and re.search(r"realBldg: '(#\w+)'", js).group(1) != re.search(r"mockBldg: '(#\w+)'", js).group(1),
          "labels: real and MOCK building heights are drawn in different colours, with a legend")
    places = ["malakpet", "lakdikapul", "khairat", "tolichowki", "shaikpet", "punjagutta", "nampally", "himayat", "chilkalguda", "balkampet",
              "begum bazar", "banjara", "rethibowli", "ranigunj", "bandlaguda", "bhahadurpura", "chikkadpally"]
    blob = (html + js + "".join(read(p) for p in glob.glob(os.path.join(SD, "**", "*.json"), recursive=True))).lower()
    found = [p for p in places if p in blob]
    check(not found, f"labels: no Hyderabad place name from the GHMC list appears on the stages page or in its data (found: {found or 'none'})")
    check(not re.search(r"waterlogging hotspot|tgrac", blob) and not glob.glob(os.path.join(VIEW, "**", "*tgrac*"), recursive=True),
          "labels: no TGRAC layer is shipped and nothing calls a tile a waterlogging hotspot")
    mentions = list(re.finditer("ghmc", blob))
    check(all(blob[max(0, m.start() - 20):m.start()].strip().endswith(("not", "real")) for m in mentions),
          f"labels: GHMC is only mentioned as 'not GHMC' or 'real GHMC/HMWSSB pipes are not public' ({len(mentions)} mentions checked)")

    # 5. physics and budgets
    if not args.skip_physics:
        from stages import test_s2
        for t in test_s2.ALL:
            ok, msg = t()
            check(ok, "3D-2 " + msg)
    runs = json.load(open(os.path.join(SD, "s2", "runs.json"), encoding="utf-8"))
    check(all(abs(r["budget"]["error_pct"]) < 1.0 for r in runs["runs"]),
          "3D-2 coupled runs: water budget error < 1 % in every case (" + ", ".join(f"{r['case']} {r['budget']['error_pct']:+.4f} %" for r in runs["runs"]) + ")")
    errs = [float(np.load(p)["mass_error_pct"]) for p in glob.glob(os.path.join(ROOT, "stages_data", "s3", "*.npz"))]
    if errs:
        check(max(abs(e) for e in errs) < 1.0, f"3D-3 hi-res runs: water budget error < 1 % in all {len(errs)} runs (largest {max(abs(e) for e in errs):.5f} %)")
    sc = json.load(open(os.path.join(SD, "s3", "scores.json"), encoding="utf-8"))
    check({"unet", "bilinear", "bathtub"} <= set(sc["methods"]) and "closed-loop check, not skill" in sc["label"].lower(),
          "3D-3: U-Net reported next to the bilinear and bathtub baselines, labelled a closed-loop check, not skill")
    rom = json.load(open(os.path.join(SD, "s4", "rom.json"), encoding="utf-8"))
    check("not CFD" in rom["label"] and "ABSTRACT" in rom["label"] and "ILLUSTRATIVE" in rom["label"],
          f"3D-4: ROM labelled analytic stand-in (not CFD), abstract geometry, illustrative velocities; held-out error {[round(100 * e, 1) for e in rom['test_rel_error']]} %")

    if fails:
        sys.exit(f"{len(fails)} check(s) failed")
    print("ALL STAGE CHECKS PASS")


if __name__ == "__main__":
    main()
