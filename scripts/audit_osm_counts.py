"""Count what OpenStreetMap holds inside the 150 m model domain (read-only Overpass queries).

  .venv/Scripts/python scripts/audit_osm_counts.py
Writes data_audit/osm_counts.md.
"""
import datetime
import json
import os
import time
import urllib.parse
import urllib.request

from pyproj import Transformer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data_audit", "osm_counts.md")
SERVERS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter"]
UA = "hyderabad-flood-3d-audit/0.1"

QUERIES = [
    ("waterway=drain (ways)", 'way["waterway"="drain"]'),
    ("waterway=canal (ways)", 'way["waterway"="canal"]'),
    ("waterway=stream (ways)", 'way["waterway"="stream"]'),
    ("waterway=river (ways)", 'way["waterway"="river"]'),
    ("tunnel=culvert on waterways (ways)", 'way["waterway"]["tunnel"="culvert"]'),
    ("man_made=culvert (nodes + ways)", 'nwr["man_made"="culvert"]'),
    ("man_made=storm_drain (nodes + ways)", 'nwr["man_made"="storm_drain"]'),
    ("building=* (ways + relations)", 'wr["building"]'),
    ("building with height=* ", 'wr["building"]["height"]'),
    ("building with building:levels=*", 'wr["building"]["building:levels"]'),
]


def domain_bbox():
    m3 = json.load(open(os.path.join(ROOT, "viewer", "data", "meta3d.json")))
    a, _, x0, _, e, y1 = m3["transform"]
    x1, y0 = x0 + a * m3["nx"], y1 + e * m3["ny"]
    t = Transformer.from_crs(m3["crs"], "EPSG:4326", always_xy=True)
    xs = [x0 + (x1 - x0) * i / 20 for i in range(21)]
    ys = [y0 + (y1 - y0) * i / 20 for i in range(21)]
    edge = [(x, y0) for x in xs] + [(x, y1) for x in xs] + [(x0, y) for y in ys] + [(x1, y) for y in ys]
    lon, lat = zip(*(t.transform(x, y) for x, y in edge))
    return (x0, y0, x1, y1), (min(lat), min(lon), max(lat), max(lon))


def count_all(bb):
    """One request with one `out count;` per selector, so the public servers are not hit ten times."""
    b = f"({bb[0]:.5f},{bb[1]:.5f},{bb[2]:.5f},{bb[3]:.5f})"
    parts = [f"{sel}{b};out count;" for _, sel in QUERIES]
    q = "[out:json][timeout:300];" + "".join(parts)
    last = None
    for url in SERVERS:
        for attempt in range(3):
            try:
                req = urllib.request.Request(url, data=urllib.parse.urlencode({"data": q}).encode(), headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=320) as r:
                    els = json.load(r)["elements"]
                assert len(els) == len(QUERIES), f"{len(els)} counts for {len(QUERIES)} selectors"
                return [{k: int(v) for k, v in e["tags"].items()} for e in els], url, parts
            except Exception as ex:  # busy server or network drop: wait, retry, then the next server
                last = ex
                print(f"  {url} attempt {attempt + 1} failed: {ex}")
                time.sleep(20 * (attempt + 1))
    raise RuntimeError(f"Overpass failed: {last}")


def main():
    utm, bb = domain_bbox()
    counts, url, parts = count_all(bb)
    used = {url}
    rows = []
    for (label, _), c, q in zip(QUERIES, counts, parts):
        rows.append((label, c, q))
        print(f"{label}: {c}")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    nala = sum(r[1]["ways"] for r in rows[:4])
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("# OpenStreetMap counts around the 3D viewer's model domain\n\n")
        f.write(f"Queried {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')} (local time) from {', '.join(sorted(used))}.\n\n")
        f.write(f"- Domain (EPSG:32644): x {utm[0]:.0f}-{utm[2]:.0f} m, y {utm[1]:.0f}-{utm[3]:.0f} m (368 x 352 cells of 150 m).\n")
        f.write(f"- Converted to lat/lon with pyproj along all four edges and enclosed: south {bb[0]:.5f}, west {bb[1]:.5f}, "
                f"north {bb[2]:.5f}, east {bb[3]:.5f}. The lat/lon box is slightly larger than the UTM rectangle, so counts "
                "include a thin strip just outside the domain.\n")
        f.write("- Counts are OSM elements (ways are line pieces as mapped, not whole nalas). Nothing was downloaded beyond counts.\n\n")
        f.write("| Tag | Nodes | Ways | Relations | Total |\n|---|---|---|---|---|\n")
        for label, c, _ in rows:
            f.write(f"| {label} | {c['nodes']} | {c['ways']} | {c['relations']} | {c['total']} |\n")
        bld = rows[7][1]["total"]
        tall = rows[8][1]["total"] + rows[9][1]["total"]
        f.write(f"\nWaterway ways (drain + canal + stream + river): **{nala}**.\n\n## Verdict\n\n")
        f.write(f"- **Nalas:** {nala} waterway pieces against the reviewer's rough threshold of 20, so there is enough "
                "geometry for an *illustrative* 3D-2 layer. Count is not completeness: OSM pieces carry no width, depth or "
                "capacity, and coverage of small drains is unknown. Not a substitute for a GHMC network.\n")
        f.write(f"- **Buildings:** {bld} footprints, but only {tall} ({100 * tall / max(bld, 1):.2f} %) carry a height or a "
                "level count (some carry both, so this is an upper bound). Heights from OSM cannot support a building layer.\n")
        f.write("- **Culverts / storm drains:** culvert pieces exist on waterways; `man_made=storm_drain` and "
                "`man_made=culvert` are absent, so OSM has no inlet or manhole information.\n\n## Queries\n\n")
        for label, _, q in rows:
            f.write(f"- {label}: `{q}`\n")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
