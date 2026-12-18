"""3D-2 prototype: MOCK storm-pipe network coupled to the 2D surface solver.

Simplified 1D solver (not SWMM): links use the local-inertial momentum update with Manning friction on a
circular section; a Preissmann slot (width b = g A_full / c^2) above the crown handles surcharged (pressurised)
pipes. Nodes (manholes) keep their water VOLUME as the state; the head comes from inverting the node storage
curve V(y) = A_mh * y + sum over links of L/2 * A(y), so volume is conserved exactly.
Inlets exchange water with their surface cell through weir/orifice formulas (Chen et al. 2007); the sign
reverses when the pipe head is above the street water level (surcharge pushes water back onto the street).
"""
import numpy as np
from scipy import ndimage
from shapely.geometry import LineString, Point
from shapely.strtree import STRtree

from .common import V

G = 9.81


def section(y, D, b):
    """Area, hydraulic radius, top width of a circular pipe at depth y, with a Preissmann slot of width b."""
    yc = np.clip(y, 0.0, D)
    th = 2.0 * np.arccos(np.clip(1.0 - 2.0 * yc / D, -1.0, 1.0))
    A = D * D / 8.0 * (th - np.sin(th))
    P = D * th / 2.0
    T = D * np.sin(th / 2.0)
    full = y > D
    A = np.where(full, np.pi * D * D / 4.0 + b * (y - D), A)
    R = np.where(full, D / 4.0, A / np.maximum(P, 1e-9))
    T = np.where(full, b, np.maximum(T, b))
    return A, R, T


def manning_full(D, S, n):
    A, R = np.pi * D * D / 4.0, D / 4.0
    return A * R ** (2.0 / 3.0) * np.sqrt(S) / n


class Network:
    """kind: 0 junction with an inlet, 1 outfall into a channel cell, 2 free outfall out of the tile."""

    def __init__(self, inv, rim, kind, cell, a, b, L, D):
        self.inv, self.rim = np.asarray(inv, float), np.asarray(rim, float)
        self.kind, self.cell = np.asarray(kind, int), np.asarray(cell, int)
        self.a, self.b = np.asarray(a, int), np.asarray(b, int)
        self.L, self.D = np.asarray(L, float), np.asarray(D, float)
        self.nn, self.nl = len(self.inv), len(self.a)
        self.n = V("pipes", "manning_n")
        self.Amh = V("pipes", "manhole_area_m2")
        c = V("pipes", "slot_celerity_ms")
        self.slot = G * (np.pi * self.D * self.D / 4.0) / c ** 2
        self.Co = V("inlets", "orifice_coeff")
        Dn = np.zeros(self.nn)
        np.maximum.at(Dn, self.a, self.D)
        np.maximum.at(Dn, self.b, self.D)
        self.D_node = np.where(Dn > 0, Dn, self.D.mean())
        self.Afull_node = np.pi * self.D_node ** 2 / 4.0
        self.Q = np.zeros(self.nl)
        self.vol = np.zeros(self.nn)
        self.y = np.zeros(self.nn)
        self.vol_edge_out = 0.0
        self.vol_clip = 0.0
        self.steps = 0
        self.limiter_steps = 0          # steps in which the outflow limiter cut any node's outflow
        self.limited_node_steps = 0     # node-steps cut by the limiter
        self.vol_limited = 0.0          # m3 of requested outflow the limiter refused
        self.peak_slot_vol = 0.0        # m3 held in the fictitious Preissmann slot at its largest
        self.max_courant = 0.0          # largest c dt / L_min seen

    # ---- storage curve per node: V(y) = Amh*y + sum_links L/2 * A(y - (inv_link_end - inv_node))
    def _node_vol(self, y):
        vol = self.Amh * np.maximum(y, 0.0)
        dvdy = np.full(self.nn, self.Amh)
        for ends in (self.a, self.b):
            A, _, T = section(np.maximum(y[ends], 0.0), self.D, self.slot)
            np.add.at(vol, ends, 0.5 * self.L * A)
            np.add.at(dvdy, ends, 0.5 * self.L * T)
        return vol, dvdy

    def set_level(self, H):
        self.y = np.maximum(np.asarray(H, float) - self.inv, 0.0)
        self.vol, _ = self._node_vol(self.y)

    def _solve_y(self):
        y = self.y.copy()
        for _ in range(30):
            v, dv = self._node_vol(y)
            dy = (self.vol - v) / dv
            y = np.maximum(y + dy, 0.0)
            if np.abs(dy).max() < 1e-7:
                break
        self.y = y

    @property
    def H(self):
        return self.inv + self.y

    def storage(self):
        return float(self.vol.sum())

    def step(self, dt, q_in, eta_out, back_limit):
        """q_in: m3/s per node from the surface (+ into the pipes, - surcharge out; already limited).
        eta_out: water surface level at each node's surface cell (used by kind-1 outfalls);
        back_limit: largest backflow (m3/s) a kind-1 outfall may take from its cell (the water standing there).
        Returns (m3/s from each node to its surface cell, the q_in actually applied)."""
        H = self.H
        Hi, Hj = H[self.a], H[self.b]
        invf = np.maximum(self.inv[self.a], self.inv[self.b])
        y = np.maximum(np.maximum(Hi, Hj) - invf, 0.0)
        A, R, _ = section(y, self.D, self.slot)
        Q = (self.Q - G * A * dt * (Hj - Hi) / self.L) / (1.0 + G * dt * self.n ** 2 * np.abs(self.Q) / (np.maximum(A, 1e-6) * np.maximum(R, 1e-6) ** (4.0 / 3.0)))
        Q = np.where(y > 1e-4, Q, 0.0)
        # outfalls: kind 1 to the channel cell (can reverse), kind 2 free out of the tile
        q_out = np.zeros(self.nn)
        k1 = self.kind == 1
        dh = H - np.maximum(self.inv, eta_out)
        q_out[k1] = np.sign(dh[k1]) * self.Co * self.Afull_node[k1] * np.sqrt(2 * G * np.abs(dh[k1]))
        q_out[k1] = np.maximum(q_out[k1], -back_limit[k1])   # backflow from the channel cannot exceed the water there
        if V("pipes", "outfall_flap_gate"):
            q_out[k1] = np.maximum(q_out[k1], 0.0)            # non-return (flap) gate: no backflow from the channel
        k2 = self.kind == 2
        q_out[k2] = self.Co * self.Afull_node[k2] * np.sqrt(2 * G * self.y[k2])
        # limiter: a node cannot send more than it holds
        out = np.zeros(self.nn)
        np.add.at(out, self.a, np.maximum(Q, 0.0))
        np.add.at(out, self.b, np.maximum(-Q, 0.0))
        out += np.maximum(q_out, 0.0) + np.maximum(-q_in, 0.0)
        avail = self.vol + dt * (np.maximum(q_in, 0.0) + np.maximum(-q_out, 0.0))
        ratio = np.where(out * dt > avail, avail / np.maximum(out * dt, 1e-300), 1.0)
        self.steps += 1
        lim = ratio < 1.0
        self.limiter_steps += int(lim.any())
        self.limited_node_steps += int(lim.sum())
        self.vol_limited += float(((1.0 - ratio) * out * dt).sum())
        Q = np.where(Q > 0, Q * ratio[self.a], Q * ratio[self.b])
        q_out = np.where(q_out > 0, q_out * ratio, q_out)
        q_in = np.where(q_in < 0, q_in * ratio, q_in)
        net = q_in - q_out
        np.add.at(net, self.b, Q)
        np.add.at(net, self.a, -Q)
        vol = self.vol + dt * net
        if (vol < 0).any():
            self.vol_clip += float(-vol[vol < 0].sum())
            vol = np.maximum(vol, 0.0)
        self.vol, self.Q = vol, Q
        self.last_q_out = q_out
        self.vol_edge_out += dt * float(q_out[k2].sum())
        self._solve_y()
        slot_v = 0.0
        for ends in (self.a, self.b):
            slot_v += float((0.5 * self.L * self.slot * np.maximum(self.y[ends] - self.D, 0.0)).sum())
        self.peak_slot_vol = max(self.peak_slot_vol, slot_v)
        self.max_courant = max(self.max_courant, V("pipes", "slot_celerity_ms") * dt / float(self.L.min()))
        to_surface = np.where(k1, q_out, 0.0) - q_in        # m3/s added to each node's surface cell
        return to_surface, q_in


def exchange(H_pipe, rim, h_surf, cell_area, dt, clog, node_vol):
    """Surface <-> pipe exchange at inlets (m3/s, + into the pipe). Chen et al. (2007) weir/orifice forms."""
    Cw, Co = V("inlets", "weir_coeff"), V("inlets", "orifice_coeff")
    Pm, Ao = V("inlets", "perimeter_m"), V("inlets", "open_area_m2")
    Hs = rim + h_surf
    q = np.zeros_like(h_surf)
    below = H_pipe < rim
    free = below & (h_surf > 0)
    sub = (~below) & (H_pipe < Hs)
    sur = (~below) & (H_pipe >= Hs)
    hw = h_surf[free]
    # free inflow: the smaller of the weir and orifice laws, so there is no jump where one hands over to the other
    q[free] = np.minimum((2.0 / 3.0) * Cw * Pm * np.sqrt(2 * G) * hw ** 1.5, Co * Ao * np.sqrt(2 * G * hw))
    q[sub] = Co * Ao * np.sqrt(2 * G * (Hs[sub] - H_pipe[sub]))
    q[sur] = -Co * Ao * np.sqrt(2 * G * (H_pipe[sur] - Hs[sur]))
    q *= (1.0 - clog)
    q = np.maximum(q, -V("inlets", "surcharge_cap_frac") * node_vol / dt)   # cannot spill more than the manhole holds
    return q


def cap_per_cell(q, cells, h_flat, cell_area, dt):
    """Scale inflows so all inlets sharing one cell together take no more than the water standing in it."""
    pos = np.maximum(q, 0.0)
    tot = np.zeros(h_flat.size)
    np.add.at(tot, cells, pos)
    cap = h_flat * cell_area / dt
    ratio = np.where(tot > cap, cap / np.maximum(tot, 1e-300), 1.0)
    return np.where(q > 0, q * ratio[cells], q)


def build_network(tile, static, roads, waterways):
    """MOCK network: collectors along OSM major roads, manholes every `manhole_spacing_m`, outfalls at waterways and edges."""
    dx, n = tile.dx, tile.n
    spacing, snap = V("pipes", "manhole_spacing_m"), V("pipes", "node_snap_m")
    diam = V("pipes", "diameter_m")
    pts, node_of, raw_links = [], {}, []

    def node_id(x, y):
        key = (int(round(x / snap)), int(round(y / snap)))
        for kx in (key[0] - 1, key[0], key[0] + 1):
            for ky in (key[1] - 1, key[1], key[1] + 1):
                for i in node_of.get((kx, ky), []):
                    if (pts[i][0] - x) ** 2 + (pts[i][1] - y) ** 2 <= snap * snap:
                        return i
        pts.append((x, y))
        node_of.setdefault(key, []).append(len(pts) - 1)
        return len(pts) - 1

    for r in roads:
        line = LineString(r["utm"])
        if line.length < 1.0 or r["kind"] not in diam:
            continue
        k = max(1, int(np.ceil(line.length / spacing)))
        ids = [node_id(*line.interpolate(i * line.length / k).coords[0]) for i in range(k + 1)]
        for u, w in zip(ids[:-1], ids[1:]):
            if u != w:
                raw_links.append((min(u, w), max(u, w), diam[r["kind"]]))
    # merge the ends of links shorter than `min_link_m` (slot-wave stability), then rebuild the link list
    xy0 = np.array(pts)
    parent = list(range(len(pts)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    lmin = V("pipes", "min_link_m")
    merged = 0
    for u, w, _ in raw_links:
        if np.hypot(*(xy0[u] - xy0[w])) < lmin and root(u) != root(w):
            parent[root(w)] = root(u)
            merged += 1
    roots = sorted({root(i) for i in range(len(pts))})
    new_id = {r: k for k, r in enumerate(roots)}
    groups = {}
    for i in range(len(pts)):
        groups.setdefault(new_id[root(i)], []).append(i)
    pts = [tuple(xy0[groups[k]].mean(0)) for k in range(len(roots))]
    links = {}
    for u, w, d in raw_links:
        u2, w2 = new_id[root(u)], new_id[root(w)]
        if u2 != w2:
            key = (min(u2, w2), max(u2, w2))
            links[key] = max(d, links.get(key, 0.0))
    xy = np.array(pts)
    col = np.clip(((xy[:, 0] - tile.x0) / dx).astype(int), 0, n - 1)
    row = np.clip(((tile.y1 - xy[:, 1]) / dx).astype(int), 0, n - 1)
    wall = static["building"] == 1
    _, (ri, ci) = ndimage.distance_transform_edt(wall, return_indices=True)
    row, col = ri[row, col], ci[row, col]
    cell = row * n + col
    rim = static["z"].ravel()[cell].astype(float)
    a = np.array([k[0] for k in links]); b = np.array([k[1] for k in links]); D = np.array(list(links.values()))
    L = np.hypot(*(xy[a] - xy[b]).T)
    Dn = np.zeros(len(pts)); np.maximum.at(Dn, a, D); np.maximum.at(Dn, b, D)
    inv = rim - V("pipes", "cover_m") - Dn
    # lay pipes at least `min_slope` downhill (deepen the lower end), a few sweeps from the highest rims
    smin = V("pipes", "min_slope")
    for _ in range(5):
        for li in np.argsort(-np.maximum(rim[a], rim[b])):
            up, dn = (a[li], b[li]) if rim[a[li]] >= rim[b[li]] else (b[li], a[li])
            inv[dn] = min(inv[dn], inv[up] - smin * L[li])
    kind = np.zeros(len(pts), int)
    chans = [LineString(c["utm"]) for c in waterways if len(c["utm"]) >= 2]
    chan_cell = static["chan_depth"] > 0
    if chans and chan_cell.any():
        tree = STRtree(chans)
        _, (cr, cc) = ndimage.distance_transform_edt(~chan_cell, return_indices=True)
        for i, (x, y) in enumerate(pts):
            near = tree.query(Point(x, y).buffer(V("pipes", "outfall_dist_m")))
            if len(near):
                kind[i] = 1
                cell[i] = cr[row[i], col[i]] * n + cc[row[i], col[i]]
    deg = np.bincount(np.r_[a, b], minlength=len(pts))
    edge = (xy[:, 0] - tile.x0 < 2 * dx) | (tile.x1 - xy[:, 0] < 2 * dx) | (xy[:, 1] - tile.y0 < 2 * dx) | (tile.y1 - xy[:, 1] < 2 * dx)
    kind[(kind == 0) & edge & (deg <= 1)] = 2
    # outfalls sit no lower than the channel bed they discharge onto (otherwise backflow is permanent)
    k1 = kind == 1
    bed = static["z"].ravel()[cell]
    below_bed = int((k1 & (inv < bed + V("pipes", "outfall_above_bed_m"))).sum())
    inv = np.where(k1, np.maximum(inv, bed + V("pipes", "outfall_above_bed_m")), inv)
    slope = (inv[a] - inv[b]) / L
    downhill = np.where(rim[a] >= rim[b], slope, -slope)          # + means the invert falls the way the street falls
    net = Network(inv, rim, kind, cell, a, b, L, D)
    net.xy = xy
    net.report = dict(manholes=int(len(pts)), pipes=int(len(a)), km=round(float(L.sum()) / 1000, 2), merged_short_links=merged,
                      min_link_m=round(float(L.min()), 1), outfalls_to_waterways=int(k1.sum()), edge_outfalls=int((kind == 2).sum()),
                      outfalls_raised_to_channel_bed=below_bed, links_below_min_slope=int((np.abs(slope) < smin - 1e-9).sum()),
                      links_adverse=int((downhill < -1e-9).sum()), median_depth_m=round(float(np.median(rim - inv)), 2))
    return net
