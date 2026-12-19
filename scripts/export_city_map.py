"""City-wide OpenStreetMap-style base map and 3D building boxes for the main viewer.

  .venv/Scripts/python scripts/export_city_map.py [--src ../hyderabad-flood-surrogate] [--data ../hyderabad-3d-data]

- Map: drawn here from OpenStreetMap data (one Overpass query per layer, cached in data_audit/raw/osm_city/),
  not scraped map tiles (the OSM tile servers forbid bulk downloads). Building footprints on the map come from
  Google Open Buildings v3 (CC BY 4.0, confidence >= 0.7), already downloaded in ../hyderabad-3d-data.
- 3D: the largest footprints as oriented boxes. Height = OSM height or levels x 3 m where OSM has one (REAL),
  otherwise an assumed area rule (MOCK); the viewer colours the two differently.
The image spans cell centre to cell centre of the 150 m grid, which is how the terrain mesh places its texture.
"""
import argparse
import csv
import gzip
import json
import os
import time
import urllib.parse
import urllib.request

import netCDF4
import numpy as np
import shapely
from PIL import Image
from pyproj import Transformer
from rasterio.features import rasterize
from rasterio.transform import from_bounds
from scipy import ndimage
from shapely.geometry import LineString, Polygon

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "viewer", "data", "city")
RAW = os.path.join(ROOT, "data_audit", "raw", "osm_city")
SERVERS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter"]
UA = "hyderabad-flood-3d-map/0.1"
WIDTH_PX = 8192
N_3D = 250_000                     # boxes drawn in 3D (largest footprints first)
MIN_CONF = 0.70
STOREY_M = 3.0
LEVELS_BY_AREA = [(80, 2), (200, 3), (500, 4), (float("inf"), 5)]   # same MOCK rule as the stage prototypes
ROADS = {  # class: (width m, fill RGB, casing RGB or None)
    "motorway": (18, (232, 146, 162), (196, 96, 112)), "trunk": (16, (249, 178, 156), (200, 120, 100)),
    "primary": (14, (252, 214, 164), (190, 150, 90)), "secondary": (11, (247, 250, 191), (170, 170, 110)),
    "tertiary": (9, (255, 255, 255), (170, 170, 170)), "unclassified": (6, (255, 255, 255), None),
    "residential": (6, (255, 255, 255), None), "living_street": (5, (255, 255, 255), None),
}
COLOURS = dict(land=(242, 239, 233), green=(205, 235, 176), water=(170, 211, 223), building=(217, 208, 201), rail=(140, 140, 140))


def overpass(name, body, bbox, required=True, attempts=3, http_timeout=960):
    os.makedirs(RAW, exist_ok=True)
    path = os.path.join(RAW, f"{name}.json")
    if os.path.exists(path):
        return json.load(open(path, encoding="utf-8"))["elements"]
    s, w, n, e = bbox
    q = f"[out:json][timeout:900][maxsize:2000000000][bbox:{s:.5f},{w:.5f},{n:.5f},{e:.5f}];({body});out geom qt;"
    last = None
    for url in SERVERS:
        for attempt in range(attempts):
            try:
                req = urllib.request.Request(url, data=urllib.parse.urlencode({"data": q}).encode(), headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=http_timeout) as r:
                    raw = r.read()
                data = json.loads(raw)
                open(path, "wb").write(raw)
                print(f"  {name}: {len(data['elements'])} elements from {url} ({len(raw) / 1e6:.1f} MB)")
                return data["elements"]
            except Exception as ex:
                last = ex
                print(f"  {name}: {url} attempt {attempt + 1} failed: {ex}")
                time.sleep(10 if not required else 30 * (attempt + 1))
    if required:
        raise SystemExit(f"Overpass failed for {name}: {last}")
    print(f"  {name}: skipped (Overpass busy: {last})")
    return None


def overpass_tiled(name, body, bbox, n):
    """Split a heavy query into n x n smaller boxes (cached one by one), merging ways by id."""
    s, w, nn, e = bbox
    seen, out, missing = set(), [], []
    fails_in_row = 0
    for i in range(n):
        for j in range(n):
            sub = (s + (nn - s) * i / n, w + (e - w) * j / n, s + (nn - s) * (i + 1) / n, w + (e - w) * (j + 1) / n)
            if fails_in_row >= 2:                 # the servers are overloaded: stop asking, mark the rest missing
                missing.append(f"{i}{j}")
                continue
            got = overpass(f"{name}_{i}{j}", body, sub, required=False, attempts=1, http_timeout=200)
            if got is None:
                missing.append(f"{i}{j}")
                fails_in_row += 1
                continue
            fails_in_row = 0
            for el in got:
                if el["id"] not in seen:
                    seen.add(el["id"])
                    out.append(el)
            time.sleep(2)
    return out, missing


def layer_text(layers):
    parts = ["major roads"]
    parts.append("minor streets in " + layers["minor_street_areas"] + " map areas" if layers["minor_street_areas"] != "16 of 16" else "minor streets")
    parts += ["railways", "parks", "water"] if layers.get("rail_parks") else ["water bodies"]
    parts.append("nalas and rivers")
    return ", ".join(parts) + ("; railways and parks missing, the OSM server was busy" if not layers.get("rail_parks") else "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=os.path.join(ROOT, "..", "hyderabad-flood-surrogate"))
    ap.add_argument("--data", default=os.path.join(ROOT, "..", "hyderabad-3d-data"))
    args = ap.parse_args()
    m3 = json.load(open(os.path.join(ROOT, "viewer", "data", "meta3d.json")))
    a, _, x0, _, e_, y1 = m3["transform"]
    nx, ny = m3["nx"], m3["ny"]
    # image bounds: centre of the first cell to centre of the last (matches the terrain mesh UVs)
    bx0, bx1 = x0 + a / 2, x0 + a * (nx - 0.5)
    by1, by0 = y1 + e_ / 2, y1 + e_ * (ny - 0.5)
    W = WIDTH_PX
    H = int(round(W * (by1 - by0) / (bx1 - bx0)))
    px_m = (bx1 - bx0) / W
    tr = from_bounds(bx0, by0, bx1, by1, W, H)
    to_utm = Transformer.from_crs("EPSG:4326", m3["crs"], always_xy=True)
    to_ll = Transformer.from_crs(m3["crs"], "EPSG:4326", always_xy=True)
    lons, lats = to_ll.transform([bx0, bx1, bx0, bx1], [by0, by0, by1, by1])
    bbox = (min(lats) - 0.002, min(lons) - 0.002, max(lats) + 0.002, max(lons) + 0.002)
    print(f"map {W} x {H} px, {px_m:.2f} m/px, bbox {np.round(bbox, 5).tolist()}")

    def utm_line(g):
        x, y = to_utm.transform([p["lon"] for p in g], [p["lat"] for p in g])
        return list(zip(x, y))

    major = ["motorway", "trunk", "primary", "secondary", "tertiary"]
    roads = overpass("roads_major", 'way["highway"~"^(' + "|".join(major + [k + "_link" for k in major]) + ')$"];', bbox)
    minor, minor_missing = overpass_tiled("roads_minor", 'way["highway"~"^(unclassified|residential|living_street)$"];', bbox, 4)
    roads += minor
    other = overpass("other", 'way["railway"="rail"];way["natural"="water"];way["landuse"="reservoir"];way["leisure"="park"];'
                              'way["landuse"~"^(grass|forest|recreation_ground|cemetery|meadow)$"];way["natural"="wood"];', bbox,
                     required=False, attempts=1, http_timeout=300)
    layers = dict(major_roads=True, minor_street_areas=f"{16 - len(minor_missing)} of 16", rail_parks=other is not None)
    if other is None:      # fallback: OSM water bodies via Lakeer (in ../hyderabad-3d-data/raw), no parks or rail
        other = []
        wb = json.load(open(os.path.join(args.data, "raw", "lakeer", "general", "Waterbodies.geojson"), encoding="utf-8"))
        for ft in wb["features"]:
            g = ft.get("geometry") or {}
            if g.get("type") not in ("Polygon", "MultiPolygon"):
                continue
            polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
            for poly in polys:
                if poly and len(poly[0]) >= 4:
                    other.append(dict(geometry=[dict(lon=pt[0], lat=pt[1]) for pt in poly[0]], tags={"natural": "water"}))
        layers["water_fallback"] = "Lakeer Waterbodies.geojson (OpenStreetMap)"

    cls = np.zeros((H, W), dtype="uint8")        # 0 land, 1 green, 2 water, 3 building, 4 rail, 10+ road casing, 20+ road fill
    green, water, rail = [], [], []
    for el in other:
        g = el.get("geometry") or []
        t = el.get("tags", {})
        if len(g) < 2:
            continue
        pts = utm_line(g)
        if t.get("railway") == "rail":
            rail.append(LineString(pts).buffer(3.0))
        elif len(pts) >= 4 and pts[0] == pts[-1]:
            poly = Polygon(pts).buffer(0)
            (water if t.get("natural") == "water" or t.get("landuse") == "reservoir" else green).append(poly)
    for geoms, v in ((green, 1), (water, 2)):
        if geoms:
            rasterize([(gm, v) for gm in geoms], out=cls, transform=tr)
    # waterways (rivers, nalas) from Lia's OSM file
    ww = json.load(open(os.path.join(args.data, "raw", "osm", "waterways.json"), encoding="utf-8"))["elements"]
    wlines = [(LineString(utm_line(el["geometry"])).buffer({"river": 15, "canal": 5}.get(el["tags"].get("waterway"), 2.5)), 2)
              for el in ww if el.get("geometry") and len(el["geometry"]) >= 2]
    rasterize(wlines, out=cls, transform=tr)

    # buildings: stream Open Buildings in chunks; draw every footprint, keep box parameters of the larger ones
    t0 = time.time()
    keep = dict(x=[], y=[], L=[], Wd=[], ang=[], area=[])
    n_all = 0
    path = os.path.join(args.data, "raw", "open_buildings", "v3_polygons_3bcb_bbox_subset.csv")
    box_ll = (min(lons), min(lats), max(lons), max(lats))
    chunk = []

    def flush(rows):
        nonlocal n_all
        if not rows:
            return
        polys = shapely.from_wkt(np.array([r[0] for r in rows]))
        polys = shapely.transform(polys, lambda c: np.column_stack(to_utm.transform(c[:, 0], c[:, 1])))
        rasterize(((p, 3) for p in polys), out=cls, transform=tr)
        n_all += len(polys)
        area = np.array([r[1] for r in rows])
        big = area >= 60.0
        if big.any():
            env = shapely.oriented_envelope(polys[big])
            co = shapely.get_coordinates(env).reshape(-1, 5, 2)[:, :4]
            e1, e2 = co[:, 1] - co[:, 0], co[:, 2] - co[:, 1]
            l1, l2 = np.hypot(*e1.T), np.hypot(*e2.T)
            ang = np.arctan2(e1[:, 1], e1[:, 0])
            cen = co.mean(1)
            keep["x"].append(cen[:, 0]); keep["y"].append(cen[:, 1]); keep["L"].append(l1); keep["Wd"].append(l2)
            keep["ang"].append(ang); keep["area"].append(area[big])

    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            lat, lon = float(row["latitude"]), float(row["longitude"])
            if not (box_ll[0] <= lon <= box_ll[2] and box_ll[1] <= lat <= box_ll[3]) or float(row["confidence"]) < MIN_CONF:
                continue
            chunk.append((row["geometry"], float(row["area_in_meters"])))
            if len(chunk) >= 200_000:
                flush(chunk); chunk = []
                print(f"  buildings drawn: {n_all:,} ({time.time() - t0:.0f} s)", flush=True)
    flush(chunk)
    print(f"buildings drawn: {n_all:,} footprints ({time.time() - t0:.0f} s)")

    # roads last, casing under fill, wide classes over narrow ones
    order = ["living_street", "residential", "unclassified", "tertiary", "secondary", "primary", "trunk", "motorway"]
    lines = {k: [] for k in order}
    for el in roads:
        k = el.get("tags", {}).get("highway", "").replace("_link", "")
        g = el.get("geometry") or []
        if k in lines and len(g) >= 2:
            lines[k].append(LineString(utm_line(g)))
    if rail:
        rasterize([(gm, 4) for gm in rail], out=cls, transform=tr)
    for i, k in enumerate(order):
        wm, _, casing = ROADS[k]
        if not lines[k]:
            continue
        if casing:
            rasterize([(ln.buffer(wm / 2 + px_m, cap_style="flat"), 10 + i) for ln in lines[k]], out=cls, transform=tr, all_touched=True)
        if wm / px_m >= 1.5:
            rasterize([(ln.buffer(wm / 2, cap_style="flat"), 20 + i) for ln in lines[k]], out=cls, transform=tr, all_touched=True)
        else:
            rasterize([(ln, 20 + i) for ln in lines[k]], out=cls, transform=tr, all_touched=True)
    pal = np.zeros((256, 3), dtype="float32")
    pal[0], pal[1], pal[2], pal[3], pal[4] = COLOURS["land"], COLOURS["green"], COLOURS["water"], COLOURS["building"], COLOURS["rail"]
    for i, k in enumerate(order):
        pal[10 + i] = ROADS[k][2] or ROADS[k][1]
        pal[20 + i] = ROADS[k][1]
    img = pal[cls]

    # gentle hillshade from the viewer's own ground, and the outside-domain dimming of the old base map
    ds = netCDF4.Dataset(os.path.join(args.src, "data", "hyderabad", "static_layers_150m.nc"))
    z = np.ma.filled(ds["dem_m"][:], np.nan).astype("float64")
    gy, gx = np.gradient(z, 150.0)
    sl, asp = np.arctan(np.hypot(gx, gy) * 3), np.arctan2(-gx, gy)
    hs = np.clip(np.sin(np.radians(45)) * np.cos(sl) + np.cos(np.radians(45)) * np.sin(sl) * np.cos(np.radians(315) - asp), 0, 1)
    rr = np.linspace(0, ny - 1, H)
    cc = np.linspace(0, nx - 1, W)
    hs_big = ndimage.map_coordinates(hs, np.meshgrid(rr, cc, indexing="ij"), order=1)
    shade = 0.86 + 0.18 * (hs_big - hs.mean())
    img *= np.clip(shade, 0.75, 1.05)[..., None]
    dom = np.ma.filled(ds["domain_mask"][:], 0).astype("float32")
    dom_big = ndimage.map_coordinates(dom, np.meshgrid(rr, cc, indexing="ij"), order=0)
    img = np.where(dom_big[..., None] > 0.5, img, img * 0.6 + 255 * 0.4)
    os.makedirs(OUT, exist_ok=True)
    big = Image.fromarray(np.clip(img, 0, 255).astype("uint8"))
    big.save(os.path.join(OUT, "basemap.jpg"), quality=85, optimize=True)
    small = big.resize((4096, round(4096 * H / W)), Image.LANCZOS)      # loads first and fits phones / Safari limits
    small.save(os.path.join(OUT, "basemap_4k.jpg"), quality=85, optimize=True)

    # 3D boxes: the largest N_3D footprints; real height from OSM where its polygon holds the centroid
    xs, ys = np.concatenate(keep["x"]), np.concatenate(keep["y"])
    L, Wd, ang, area = (np.concatenate(keep[k]) for k in ("L", "Wd", "ang", "area"))
    inside = (xs >= bx0) & (xs <= bx1) & (ys >= by0) & (ys <= by1)      # the lat/lon query box is a little larger than the grid
    area = np.where(inside, area, -1.0)
    sel = np.argsort(-area)[:min(N_3D, int(inside.sum()))]
    xs, ys, L, Wd, ang, area = xs[sel], ys[sel], L[sel], Wd[sel], ang[sel], area[sel]
    hts = json.load(open(os.path.join(args.data, "raw", "osm", "buildings_height.json"), encoding="utf-8"))["elements"]
    hp, hv = [], []
    for el in hts:
        g, t = el.get("geometry"), el.get("tags", {})
        if el["type"] != "way" or not g or len(g) < 4:
            continue
        h = None
        try:
            h = float(str(t.get("height", "")).replace("m", "").strip())
        except ValueError:
            pass
        if h is None:
            try:
                h = float(t.get("building:levels")) * STOREY_M
            except (TypeError, ValueError):
                continue
        hp.append(Polygon(utm_line(g)).buffer(0)); hv.append(h)
    real = np.zeros(len(xs), bool)
    height = np.array([next(l for u, l in LEVELS_BY_AREA if ar <= u) * STOREY_M for ar in area])
    if hp:
        tree = shapely.STRtree(hp)
        pi, gi = tree.query(shapely.points(xs, ys), predicate="within")
        height[pi] = np.array(hv)[gi]
        real[pi] = True
    c = (xs - x0) / a - 0.5
    r = (y1 - ys) / (-e_) - 0.5
    arr = np.concatenate([c.astype("<f4"), r.astype("<f4"), L.astype("<f4"), Wd.astype("<f4"), ang.astype("<f4"),
                          np.clip(height, 1, 300).astype("<f4")])
    open(os.path.join(OUT, "buildings.f32.gz"), "wb").write(gzip.compress(arr.tobytes(), 6, mtime=0))
    open(os.path.join(OUT, "buildings_real.u8.gz"), "wb").write(gzip.compress(real.astype("u1").tobytes(), 6, mtime=0))
    meta = dict(
        n_boxes=int(len(xs)), n_real_height=int(real.sum()), n_footprints_on_map=int(n_all), min_area_3d_m2=round(float(area.min()), 1),
        layout=["col", "row", "length_m", "width_m", "angle_rad", "height_m"], map=dict(file="basemap.jpg", width=W, height=H, m_per_px=round(px_m, 3)),
        map_small=dict(file="basemap_4k.jpg", width=small.size[0], height=small.size[1]),
        label=(f"Map drawn from OpenStreetMap data ({layer_text(layers)}) and Google Open Buildings footprints. "
               f"3D: the {len(xs):,} largest of {n_all:,} footprints. Heights: OSM where tagged ({int(real.sum()):,} buildings, REAL); "
               "all others ASSUMED from footprint area (2-5 storeys x 3 m). Buildings are context only: the flood model on this page does not include them."),
        credits=["(c) OpenStreetMap contributors (ODbL)", "Google Open Buildings v3 (CC BY 4.0)"], layers=layers,
        fetched=time.strftime("%Y-%m-%d"))
    json.dump(meta, open(os.path.join(OUT, "meta.json"), "w", encoding="utf-8"), indent=1)
    size = sum(os.path.getsize(os.path.join(OUT, f)) for f in os.listdir(OUT))
    print(f"3D boxes {len(xs):,} (>= {area.min():.0f} m2), real heights {int(real.sum()):,}; files {size / 1e6:.1f} MB in {OUT}")


if __name__ == "__main__":
    main()
