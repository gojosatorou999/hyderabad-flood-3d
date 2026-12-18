"""Write stage-prototype data for viewer/stages.html. Writes only under viewer/data/stages/ (checked by scripts/check_stages.py)."""
import gzip
import json
import os

import numpy as np

from .common import P, ROOT, V, load_static

OUT = os.path.join(ROOT, "viewer", "data", "stages")


def write_gz(rel, arr):
    path = os.path.join(OUT, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(gzip.compress(np.ascontiguousarray(arr).tobytes(), 6, mtime=0))


def write_json(rel, obj):
    path = os.path.join(OUT, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    json.dump(obj, open(path, "w", encoding="utf-8"), separators=(",", ":"), ensure_ascii=False)


def depth_u8(h):
    return np.clip(np.round(np.asarray(h) / 0.02), 0, 255).astype("u1")


def export_tile(tile):
    s = load_static(tile)
    zbase = float(np.floor(min(s["ground"].min(), s["z"].min())))
    for name in ("ground", "z"):
        write_gz(f"tiles/{tile.name}/{name}_dm.u16.gz", np.round((s[name] - zbase) * 10).astype("<u2"))
    write_gz(f"tiles/{tile.name}/building.u8.gz", s["building"].astype("u1"))
    write_gz(f"tiles/{tile.name}/road.u8.gz", (s["road_cls"] > 0).astype("u1"))
    write_gz(f"tiles/{tile.name}/channel.u8.gz", (s["chan_depth"] > 0).astype("u1"))
    b = json.load(open(os.path.join(tile.dir, "buildings.json")))
    r = json.load(open(os.path.join(tile.dir, "roads.json")))
    write_json(f"tiles/{tile.name}/buildings.json", [dict(ring=x["ring"], h=x["h"], real=x["real"]) for x in b])
    write_json(f"tiles/{tile.name}/roads.json", [dict(kind=x["kind"], pts=x["pts"]) for x in r])
    write_json(f"tiles/{tile.name}/meta.json", dict(
        name=tile.name, n=tile.n, dx=tile.dx, origin=[tile.x0, tile.y1], crs="EPSG:32644", zbase_m=zbase, height_scale_m=0.1,
        coarse_cell=[tile.coarse_c0, tile.coarse_r0], buildings=len(b), real_heights=int(sum(x["real"] for x in b)),
        sources=["Copernicus GLO-30 (real, 30 m, bilinear to the tile grid)", "Google Open Buildings v3 footprints (real, CC BY 4.0)",
                 "OpenStreetMap roads, waterways and heights (real, ODbL)", "2D model curve number and drain capacity (150 m)"],
        label=V("label", "banner")))


def export_assumptions():
    rows = []
    for sec, items in P.items():
        for key, e in items.items():
            rows.append(dict(section=sec, key=key, value=e["value"], reason=e["reason"], range=e["range"], used_in=e["used_in"]))
    write_json("assumptions.json", dict(label=V("label", "banner"), rows=rows))
