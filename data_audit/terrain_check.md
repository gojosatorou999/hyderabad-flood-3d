# Terrain check: viewer ground vs Copernicus GLO-30

- Tile: `Copernicus_DSM_COG_10_N17_00_E078_00_DEM` from https://copernicus-dem-30m.s3.amazonaws.com/Copernicus_DSM_COG_10_N17_00_E078_00_DEM/Copernicus_DSM_COG_10_N17_00_E078_00_DEM.tif (public, no account). Grid: 368 x 352 cells of 150 m, origin x=201450, y=1954800, EPSG:32644. Domain cells covered by the tile: 117696 of 117696.
- Method repeats `build_static.py`: bilinear warp to 30 m on the same origin, 5 x 5 blocks, mean, or the 20th percentile where built-up > 50 %. Bridge removal is **not** repeated, so cells near highway bridges differ by design.

| Cells | n | mean diff (m) | mean abs (m) | p95 abs (m) | p99 abs (m) | max abs (m) |
|---|---|---|---|---|---|---|
| all domain cells (same rule as 2D: mean, p20 in built-up) | 117696 | -0.003 | 0.006 | 0.000 | 0.121 | 12.20 |
| not built-up cells (mean) | 89648 | -0.000 | 0.002 | 0.000 | 0.010 | 2.17 |
| built-up cells (p20) | 28048 | -0.013 | 0.020 | 0.000 | 0.629 | 12.20 |
| plain mean everywhere vs dem_m (shows the effect of the p20 rule) | 117696 | +0.348 | 0.350 | 1.850 | 3.394 | 17.26 |

**Verdict:** CLEAN, meaning REPRODUCIBLE: away from bridges, dem_m equals the 5 x 5 aggregate of the public tile, so 3D-3 would start from the same ground as 3D-1. This is not a terrain accuracy check: GLO-30 is a surface model (trees and buildings included) and the p20 rule is a workaround for that.
