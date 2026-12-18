"""3D-2 DEMO ONLY: fetch OpenStreetMap nala centrelines into viewer/data/demo_drains/.

  .venv/Scripts/python scripts/build_demo_drains.py

ILLUSTRATIVE layer, not GHMC data. It holds centreline geometry and the OSM waterway kind only:
no widths, depths, capacities or invented pipes. It writes nothing outside viewer/data/demo_drains/,
and nothing that produces depths or scores reads it.
"""
import datetime
import json
import os
import time
import urllib.parse
import urllib.request

from pyproj import Transformer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "viewer", "data", "demo_drains")
OUT = os.path.join(OUT_DIR, "osm_nalas.json")
SERVERS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter"]
UA = "hyderabad-flood-3d-audit/0.1"
LABEL = ("ILLUSTRATIVE: mapped OpenStreetMap waterway lines only, not GHMC data. No depth, width or capacity is modelled. "
         "Not used in any score or prediction.")


def main():
    m3 = json.load(open(os.path.join(ROOT, "viewer", "data", "meta3d.json")))
    a, _, x0, _, e, y1 = m3["transform"]
    nx, ny = m3["nx"], m3["ny"]
    to_ll = Transformer.from_crs(m3["crs"], "EPSG:4326", always_xy=True)
    to_utm = Transformer.from_crs("EPSG:4326", m3["crs"], always_xy=True)
    corners = [to_ll.transform(x, y) for x in (x0, x0 + a * nx) for y in (y1, y1 + e * ny)]
    s, w = min(c[1] for c in corners), min(c[0] for c in corners)
    n_, e_ = max(c[1] for c in corners), max(c[0] for c in corners)
    q = f'[out:json][timeout:300];way["waterway"~"^(drain|canal|stream|river)$"]({s:.5f},{w:.5f},{n_:.5f},{e_:.5f});out geom;'

    els, last = None, None
    for url in SERVERS:
        for attempt in range(3):
            try:
                req = urllib.request.Request(url, data=urllib.parse.urlencode({"data": q}).encode(), headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=320) as r:
                    els = json.load(r)["elements"]
                break
            except Exception as ex:
                last = ex
                print(f"  {url} attempt {attempt + 1} failed: {ex}")
                time.sleep(20 * (attempt + 1))
        if els is not None:
            break
    if els is None:
        raise SystemExit(f"Overpass failed: {last}")

    lines, kinds = [], {}
    for el in els:
        g = el.get("geometry") or []
        if len(g) < 2:
            continue
        xs, ys = to_utm.transform([p["lon"] for p in g], [p["lat"] for p in g])
        # grid coordinates: column/row of cell centres (cell c spans x0 + c*150 .. x0 + (c+1)*150)
        pts = [[round((x - x0) / a - 0.5, 2), round((y - y1) / e - 0.5, 2)] for x, y in zip(xs, ys)]
        if not any(0 <= c <= nx - 1 and 0 <= r <= ny - 1 for c, r in pts):
            continue
        kind = el["tags"]["waterway"]
        kinds[kind] = kinds.get(kind, 0) + 1
        lines.append({"kind": kind, "osm_way": el["id"], "pts": pts})

    os.makedirs(OUT_DIR, exist_ok=True)
    meta = {
        "label": LABEL,
        "status": "illustrative demo for stage 3D-2; display only",
        "source": "© OpenStreetMap contributors (ODbL), via the Overpass API",
        "fetched": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "query": q,
        "contents": "OSM waterway centrelines and their waterway kind only. No widths, depths, capacities or pipes.",
        "coords": "grid column/row of cell centres on the viewer grid (EPSG:32644, 150 m, origin in meta3d.json)",
        "counts": kinds,
    }
    json.dump({"meta": meta, "lines": lines}, open(OUT, "w"), separators=(",", ":"))
    print(f"{len(lines)} lines {kinds}, {os.path.getsize(OUT) / 1e3:.0f} kB -> {OUT}")


if __name__ == "__main__":
    main()
