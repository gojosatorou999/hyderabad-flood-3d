# OpenStreetMap counts inside the 3D viewer's model domain

Queried 2026-12-19 01:14 (local time) from https://overpass-api.de/api/interpreter.

- Domain (EPSG:32644): x 201450-256650 m, y 1902000-1954800 m (368 x 352 cells of 150 m).
- Converted to lat/lon with pyproj along all four edges and enclosed: south 17.18335, west 78.18611, north 17.66679, east 78.71199. The lat/lon box is slightly larger than the UTM rectangle, so counts include a thin strip just outside the domain.
- Counts are OSM elements (ways are line pieces as mapped, not whole nalas). Nothing was downloaded beyond counts.

| Tag | Nodes | Ways | Relations | Total |
|---|---|---|---|---|
| waterway=drain (ways) | 0 | 215 | 0 | 215 |
| waterway=canal (ways) | 0 | 71 | 0 | 71 |
| waterway=stream (ways) | 0 | 165 | 0 | 165 |
| waterway=river (ways) | 0 | 52 | 0 | 52 |
| tunnel=culvert on waterways (ways) | 0 | 129 | 0 | 129 |
| man_made=culvert (nodes + ways) | 0 | 0 | 0 | 0 |
| man_made=storm_drain (nodes + ways) | 0 | 0 | 0 | 0 |
| building=* (ways + relations) | 0 | 799450 | 1310 | 800760 |
| building with height=*  | 0 | 173 | 6 | 179 |
| building with building:levels=* | 0 | 1871 | 45 | 1916 |

Waterway ways (drain + canal + stream + river): **503**.

## Verdict

- **Nalas:** 503 waterway pieces against the reviewer's rough threshold of 20, so there is enough geometry for an *illustrative* 3D-2 layer. Count is not completeness: OSM pieces carry no width, depth or capacity, and coverage of small drains is unknown. Not a substitute for a GHMC network.
- **Buildings:** 800760 footprints, but only 2095 (0.26 %) carry a height or a level count (some carry both, so this is an upper bound). Heights from OSM cannot support a building layer.
- **Culverts / storm drains:** culvert pieces exist on waterways; `man_made=storm_drain` and `man_made=culvert` are absent, so OSM has no inlet or manhole information.

## Queries

- waterway=drain (ways): `way["waterway"="drain"](17.18335,78.18611,17.66679,78.71199);out count;`
- waterway=canal (ways): `way["waterway"="canal"](17.18335,78.18611,17.66679,78.71199);out count;`
- waterway=stream (ways): `way["waterway"="stream"](17.18335,78.18611,17.66679,78.71199);out count;`
- waterway=river (ways): `way["waterway"="river"](17.18335,78.18611,17.66679,78.71199);out count;`
- tunnel=culvert on waterways (ways): `way["waterway"]["tunnel"="culvert"](17.18335,78.18611,17.66679,78.71199);out count;`
- man_made=culvert (nodes + ways): `nwr["man_made"="culvert"](17.18335,78.18611,17.66679,78.71199);out count;`
- man_made=storm_drain (nodes + ways): `nwr["man_made"="storm_drain"](17.18335,78.18611,17.66679,78.71199);out count;`
- building=* (ways + relations): `wr["building"](17.18335,78.18611,17.66679,78.71199);out count;`
- building with height=* : `wr["building"]["height"](17.18335,78.18611,17.66679,78.71199);out count;`
- building with building:levels=*: `wr["building"]["building:levels"](17.18335,78.18611,17.66679,78.71199);out count;`
