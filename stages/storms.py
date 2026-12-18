"""Design storm SHAPES (assumed): alternating-block hyetographs in 5-minute blocks. Not return-period storms."""
import numpy as np

from .common import V

BLOCK_S = 300.0


def hyetograph(total_mm, duration_h, peak_frac):
    """5-min block depths (mm) summing to total_mm: a power-law IDF shape arranged by alternating blocks."""
    nb = int(round(duration_h * 3600 / BLOCK_S))
    t = np.arange(1, nb + 1) * BLOCK_S / 3600.0
    cum = total_mm * (t / duration_h) ** 0.33           # depth-duration shape (IMD-style (t/T)^(1/3)), assumed
    inc = np.diff(np.r_[0.0, cum])
    inc = np.sort(inc)[::-1]
    out = np.zeros(nb)
    pk = int(round(peak_frac * (nb - 1)))
    order = [pk]
    for k in range(1, nb):
        for cand in (pk + k, pk - k):
            if 0 <= cand < nb and len(order) < nb:
                order.append(cand)
    out[order[:nb]] = inc
    return out


def storm_list(n, seed):
    rng = np.random.default_rng(seed)
    lo, hi = V("storms", "peak_fraction")
    out = []
    for i in range(n):
        d = float(rng.choice(V("storms", "durations_h")))
        p = float(rng.choice(V("storms", "totals_mm")))
        f = float(rng.uniform(lo, hi))
        out.append(dict(id=f"s{i:02d}", duration_h=d, total_mm=p, peak_frac=round(f, 2)))
    return out


def blocks_with_recession(st):
    b = hyetograph(st["total_mm"], st["duration_h"], st["peak_frac"])
    return np.r_[b, np.zeros(int(round(V("storms", "recession_h") * 3600 / BLOCK_S)))]
