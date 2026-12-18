"""Shared setup for the stage prototypes: assumptions, tiles and the 5 m static layers of each tile.

Every assumed value is read with V(section, key) from configs/stages_assumptions.yaml (checked by scripts/check_stages.py).
Real inputs: Copernicus GLO-30, Google Open Buildings v3 footprints, OpenStreetMap roads/waterways/heights,
and the 2D model's 150 m curve number and drain capacity. Everything else is mock.
"""
import csv
import json
import os

import netCDF4
import numpy as np
import rasterio
import yaml
from pyproj import Transformer
from rasterio.enums import Resampling
from rasterio.features import rasterize
from rasterio.transform import from_origin
from rasterio.warp import reproject
import shapely
from shapely import wkt
from shapely.geometry import LineString, Polygon, box

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA3D = os.path.join(os.path.dirname(ROOT), "hyderabad-3d-data")
SRC2D = os.path.join(os.path.dirname(ROOT), "hyderabad-flood-surrogate")
WORK = os.path.join(ROOT, "stages_data")
CRS = "EPSG:32644"
P = yaml.safe_load(open(os.path.join(ROOT, "configs", "stages_assumptions.yaml"), encoding="utf-8"))
COARSE_X0, COARSE_Y1, COARSE = 201450.0, 1954800.0, 150.0


def V(section, key):
    return P[section][key]["value"]


TO_UTM = Transformer.from_crs("EPSG:4326", CRS, always_xy=True)
TO_LL = Transformer.from_crs(CRS, "EPSG:4326", always_xy=True)


class Tile:
    def __init__(self, name):
        self.name = name
        self.x0, self.y1 = map(float, V("grid", "tile_origins_m")[name])
        self.dx = float(V("grid", "dx_m"))
        self.n = int(round(V("grid", "tile_size_m") / self.dx))
        self.transform = from_origin(self.x0, self.y1, self.dx, self.dx)
        self.x1, self.y0 = self.x0 + self.n * self.dx, self.y1 - self.n * self.dx
        self.coarse_c0 = int(round((self.x0 - COARSE_X0) / COARSE))
        self.coarse_r0 = int(round((COARSE_Y1 - self.y1) / COARSE))
        self.f = int(round(COARSE / self.dx))
        assert abs(COARSE_X0 + self.coarse_c0 * COARSE - self.x0) < 1e-6 and abs(COARSE_Y1 - self.coarse_r0 * COARSE - self.y1) < 1e-6
        self.dir = os.path.join(WORK, "tiles", name)

    def box_utm(self, pad=0.0):
        return box(self.x0 - pad, self.y0 - pad, self.x1 + pad, self.y1 + pad)

    def box_ll(self, pad=60.0):
        xs = [self.x0 - pad, self.x1 + pad]
        ys = [self.y0 - pad, self.y1 + pad]
        pts = [TO_LL.transform(x, y) for x in xs for y in ys]
        return min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)

    def to_px(self, x, y):
        """UTM to (col, row) of cell centres."""
        return (np.asarray(x) - self.x0) / self.dx - 0.5, (self.y1 - np.asarray(y)) / self.dx - 0.5


TILES = {k: Tile(k) for k in V("grid", "tile_origins_m")}


def _utm(geom):
    return shapely.transform(geom, lambda c: np.column_stack(TO_UTM.transform(c[:, 0], c[:, 1])))


def osm_lines(fname, key):
    els = json.load(open(os.path.join(DATA3D, "raw", "osm", fname), encoding="utf-8"))["elements"]
    out = []
    for e in els:
        g = e.get("geometry")
        if e["type"] != "way" or not g or len(g) < 2:
            continue
        out.append((e["tags"].get(key), _utm(LineString([(p["lon"], p["lat"]) for p in g])), e["tags"]))
    return out


def open_buildings_for_tiles():
    """Stream the 633 MB Open Buildings subset once and keep footprints in any tile (cached)."""
    cache = os.path.join(WORK, "open_buildings_tiles.json")
    if os.path.exists(cache):
        return json.load(open(cache))
    boxes = {k: t.box_ll() for k, t in TILES.items()}
    keep = {k: [] for k in TILES}
    minc = V("buildings", "min_confidence")
    with open(os.path.join(DATA3D, "raw", "open_buildings", "v3_polygons_3bcb_bbox_subset.csv"), newline="") as f:
        for row in csv.DictReader(f):
            lat, lon = float(row["latitude"]), float(row["longitude"])
            for k, (w, s, e, n) in boxes.items():
                if w <= lon <= e and s <= lat <= n and float(row["confidence"]) >= minc:
                    keep[k].append([row["geometry"], float(row["area_in_meters"]), float(row["confidence"])])
    os.makedirs(WORK, exist_ok=True)
    json.dump(keep, open(cache, "w"))
    return keep


def osm_heights():
    els = json.load(open(os.path.join(DATA3D, "raw", "osm", "buildings_height.json"), encoding="utf-8"))["elements"]
    out = []
    for e in els:
        g = e.get("geometry")
        if e["type"] != "way" or not g or len(g) < 4:
            continue
        t = e["tags"]
        h = None
        try:
            h = float(str(t.get("height", "")).replace("m", "").strip())
        except ValueError:
            pass
        if h is None:
            try:
                h = float(t.get("building:levels")) * V("buildings", "storey_m")
            except (TypeError, ValueError):
                continue
        out.append((_utm(Polygon([(p["lon"], p["lat"]) for p in g])), h))
    return out


def mock_height(area_m2):
    for upper, levels in V("buildings", "levels_by_area"):
        if area_m2 <= upper:
            return levels * V("buildings", "storey_m")
    return 5 * V("buildings", "storey_m")


def build_static(tile, ob=None, roads=None, waterways=None, heights=None):
    """5 m layers for one tile; returns dict and saves static.npz + buildings.json in the tile folder."""
    n, tr = tile.n, tile.transform
    ground = np.full((n, n), np.nan, dtype="float32")
    with rasterio.open(os.path.join(DATA3D, "raw", "glo30", "Copernicus_DSM_COG_10_N17_00_E078_00_DEM.tif")) as s:
        reproject(rasterio.band(s, 1), ground, src_crs=s.crs, dst_transform=tr, dst_crs=CRS,
                  resampling=Resampling.bilinear, src_nodata=s.nodata, dst_nodata=np.nan)
    assert not np.isnan(ground).any(), "GLO-30 does not cover the tile"
    clip = tile.box_utm(pad=50)

    road_cls = np.zeros((n, n), dtype="uint8")
    classes = list(V("roads", "width_m"))
    road_shapes = []
    for kind, line, _ in roads:
        if kind in classes and line.intersects(clip):
            road_shapes.append((line.buffer(V("roads", "width_m")[kind] / 2, cap_style="flat"), classes.index(kind) + 1))
    if road_shapes:
        road_cls = rasterize(road_shapes, out_shape=(n, n), transform=tr, dtype="uint8")

    chan = np.zeros((n, n), dtype="float32")
    chan_shapes = []
    for kind, line, _ in waterways:
        if kind in V("waterways", "width_m") and line.intersects(clip):
            chan_shapes.append((line.buffer(max(V("waterways", "width_m")[kind], tile.dx) / 2), V("waterways", "depth_m")[kind]))
    if chan_shapes:
        chan = rasterize(chan_shapes, out_shape=(n, n), transform=tr, dtype="float32", merge_alg=rasterio.enums.MergeAlg.replace)

    # buildings: Open Buildings footprints; real height where an OSM height polygon contains the centroid, else MOCK rule
    bpolys, bmeta = [], []
    hl = [(g, h) for g, h in heights if g.intersects(clip)]
    for gw, area, conf in ob:
        poly = _utm(wkt.loads(gw))
        if not poly.intersects(tile.box_utm()):
            continue
        c = poly.centroid
        real = next((h for g, h in hl if g.contains(c)), None)
        bpolys.append(poly)
        bmeta.append(dict(h=round(real if real is not None else mock_height(area), 1), real=real is not None, conf=conf))
    bmask = np.zeros((n, n), dtype="uint8")
    if bpolys:
        bmask = rasterize([(p, 1) for p in bpolys], out_shape=(n, n), transform=tr, dtype="uint8")
    bmask[(chan > 0) | (road_cls > 0)] = 0      # mapped channels and roads stay open

    z = ground.copy()
    z[road_cls > 0] -= V("terrain", "road_lowering_m")
    z[chan > 0] = ground[chan > 0] - chan[chan > 0]
    manning = np.full((n, n), V("surface", "manning_open"), dtype="float32")
    manning[road_cls > 0] = V("roads", "manning_n")
    manning[chan > 0] = V("waterways", "manning_n")

    ds = netCDF4.Dataset(os.path.join(SRC2D, "data", "hyderabad", "static_layers_150m.nc"))
    r0, c0, f = tile.coarse_r0, tile.coarse_c0, tile.f
    cut = lambda v: np.ma.filled(ds[v][r0:r0 + n // f, c0:c0 + n // f], np.nan).astype("float32")
    cn_c, drain_c, dem_c, lake_c = cut("curve_number"), cut("drain_capacity_mmph"), cut("dem_m"), cut("lake_mask")
    up = lambda a: np.kron(a, np.ones((f, f), dtype=a.dtype))
    cn = up(cn_c)
    cn[road_cls > 0] = V("losses", "road_cn")

    os.makedirs(tile.dir, exist_ok=True)
    out = dict(ground=ground, z=z.astype("float32"), road_cls=road_cls, chan_depth=chan, building=bmask, manning=manning,
               cn=cn.astype("float32"), drain_mmph=up(drain_c), coarse_dem=dem_c, coarse_lake=lake_c)
    np.savez_compressed(os.path.join(tile.dir, "static.npz"), **out)
    feats = []
    for p, m in zip(bpolys, bmeta):
        cs, rs = tile.to_px(*p.exterior.xy)
        feats.append(dict(m, ring=[[round(float(a), 2), round(float(b), 2)] for a, b in zip(cs, rs)]))
    json.dump(feats, open(os.path.join(tile.dir, "buildings.json"), "w"), separators=(",", ":"))
    roads_px = []
    for kind, line, _ in roads:
        if kind in classes and line.intersects(clip):
            seg = line.intersection(tile.box_utm())
            for g in getattr(seg, "geoms", [seg]):
                if g.is_empty or g.geom_type != "LineString":
                    continue
                cs, rs = tile.to_px(*g.xy)
                roads_px.append(dict(kind=kind, pts=[[round(float(a), 2), round(float(b), 2)] for a, b in zip(cs, rs)], utm=list(map(list, g.coords))))
    json.dump(roads_px, open(os.path.join(tile.dir, "roads.json"), "w"), separators=(",", ":"))
    chans_px = []
    for kind, line, _ in waterways:
        if kind in V("waterways", "width_m") and line.intersects(tile.box_utm()):
            seg = line.intersection(tile.box_utm())
            for g in getattr(seg, "geoms", [seg]):
                if g.is_empty or g.geom_type != "LineString":
                    continue
                chans_px.append(dict(kind=kind, utm=list(map(list, g.coords))))
    json.dump(chans_px, open(os.path.join(tile.dir, "waterways.json"), "w"), separators=(",", ":"))
    return out


def load_static(tile):
    return dict(np.load(os.path.join(tile.dir, "static.npz")))


if __name__ == "__main__":
    ob = open_buildings_for_tiles()
    roads, waterways, heights = osm_lines("roads_major.json", "highway"), osm_lines("waterways.json", "waterway"), osm_heights()
    for k, t in TILES.items():
        s = build_static(t, ob[k], roads, waterways, heights)
        b = json.load(open(os.path.join(t.dir, "buildings.json")))
        print(f"tile {k}: origin {t.x0:.0f},{t.y1:.0f}  ground {s['ground'].min():.1f}-{s['ground'].max():.1f} m  "
              f"buildings {len(b)} ({sum(x['real'] for x in b)} real heights)  building cells {s['building'].mean():.1%}  "
              f"road cells {(s['road_cls'] > 0).mean():.1%}  channel cells {(s['chan_depth'] > 0).mean():.1%}")
