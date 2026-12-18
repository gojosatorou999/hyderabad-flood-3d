"""Tests for the 3D-2 prototype network and coupling. Each returns (ok, message)."""
import numpy as np

from .coupled import Coupled
from .network import Network, manning_full, section


def _chain(nn, L, S, D, rim_above=1.6, outfall=True):
    inv = 500.0 - S * L * np.arange(nn)
    rim = inv + rim_above
    kind = np.zeros(nn, int)
    if outfall:
        kind[-1] = 2
    a, b = np.arange(nn - 1), np.arange(1, nn)
    return Network(inv, rim, kind, np.arange(nn), a, b, np.full(nn - 1, L), np.full(nn - 1, D))


def _run(net, q0, seconds, dt=1.0):
    q_in = np.zeros(net.nn)
    q_in[0] = q0
    for _ in range(int(seconds / dt)):
        net.step(dt, q_in, np.full(net.nn, -1e9), np.zeros(net.nn))


def normal_depth(Q, D, S, n):
    lo, hi = 1e-4, D * 0.938          # partial-flow capacity peaks near 0.938 D
    for _ in range(60):
        y = 0.5 * (lo + hi)
        A, R, _ = section(np.array([y]), D, 0.0)
        q = A[0] * R[0] ** (2 / 3) * np.sqrt(S) / n
        lo, hi = (y, hi) if q < Q else (lo, y)
    return 0.5 * (lo + hi)


def test_still_water():
    net = _chain(10, 50.0, 0.0, 0.6, outfall=False)
    net.set_level(np.full(10, 500.3))
    v0 = net.storage()
    for _ in range(600):
        net.step(1.0, np.zeros(10), np.full(10, -1e9), np.zeros(10))
    dv = abs(net.storage() - v0) / v0
    return np.abs(net.Q).max() < 1e-9 and dv < 1e-9, f"still water in a closed flat pipe: max |Q| {np.abs(net.Q).max():.1e} m3/s, volume change {dv:.1e}"


def test_uniform_flow():
    D, S, L = 0.6, 0.005, 50.0
    net = _chain(21, L, S, D)
    qf = manning_full(D, S, net.n)
    q0 = 0.5 * qf
    _run(net, q0, 3600)
    yn = normal_depth(q0, D, S, net.n)
    ym = net.y[10]
    ok = abs(net.Q[10] - q0) / q0 < 0.02 and abs(ym - yn) / yn < 0.10
    return ok, (f"steady uniform pipe flow (D {D} m, S {S}, n {net.n}): Manning full capacity {qf:.3f} m3/s; inflow {q0:.3f}; "
                f"mid-pipe Q {net.Q[10]:.3f} ({100*(net.Q[10]-q0)/q0:+.1f} %); depth {ym:.3f} m vs Manning normal depth {yn:.3f} m ({100*(ym-yn)/yn:+.1f} %)")


def _flat_static(n):
    return dict(z=np.full((n, n), 500.0), manning=np.full((n, n), 0.04), building=np.zeros((n, n), np.uint8),
                cn=np.full((n, n), 98.0))


def test_clog_one():
    n = 12
    st = _flat_static(n)
    net = _chain(n, 10.0, 0.0, 0.6)
    net.cell = np.arange(n) * n + n // 2          # inlets along one column of cells
    net.rim[:] = 500.0
    net.inv[:] = 500.0 - 1.6
    c = Coupled(st, 10.0, net, clog=1.0)
    c.sf.h = np.full((n, n), 0.2)
    for _ in range(300):
        c.step(1.0, np.zeros((n, n)))
    return c.vol_exch_in == 0.0 and net.storage() == 0.0, f"clog = 1: street -> pipe exchange {c.vol_exch_in:.3f} m3, pipe storage {net.storage():.3f} m3 with 0.2 m of water on the street"


def test_surcharge_backflow():
    n = 12
    st = _flat_static(n)
    D = 0.3
    net = _chain(n, 10.0, 0.002, D, outfall=False)  # no outfall: the network can only fill up
    net.cell = np.arange(n) * n + n // 2
    net.rim[:] = 500.0
    net.inv = 500.0 - 1.0 - D - 0.002 * 10 * np.arange(n)
    c = Coupled(st, 10.0, net, clog=0.0)
    extra = np.zeros(n)
    extra[0] = 2.0 * manning_full(D, 0.002, net.n)
    for _ in range(1800):
        c.step(1.0, np.zeros((n, n)), extra_q=extra)
    spilled = c.sf.storage()
    above = int((net.H > net.rim).sum())
    b = c.budget()
    ok = above > 0 and spilled > 1.0 and c.vol_exch_out > 1.0 and abs(b["error_pct"]) < 1.0
    return ok, (f"surcharge: inflow 2 x pipe capacity, no outfall -> {above}/{n} manholes above street level, "
                f"{c.vol_exch_out:.0f} m3 pushed back onto the street over 30 min, {spilled:.0f} m3 standing on a street that got no rain; "
                f"mass error {b['error_pct']:+.4f} %")


def _inlet_q(h):
    from .common import V
    Cw, Co, Pm, Ao = V("inlets", "weir_coeff"), V("inlets", "orifice_coeff"), V("inlets", "perimeter_m"), V("inlets", "open_area_m2")
    return min((2 / 3) * Cw * Pm * np.sqrt(2 * 9.81) * h ** 1.5, Co * Ao * np.sqrt(2 * 9.81 * h)) if h > 0 else 0.0


def test_puddle_drain():
    """A 0.2 m puddle in one walled-in 10 m cell drains through one inlet into an empty, deep pipe; compare with the inlet law."""
    n, A = 3, 100.0
    st = _flat_static(n)
    st["building"] = np.ones((n, n), np.uint8); st["building"][1, 1] = 0
    net = Network([495.0, 494.9], [500.0, 500.0], [0, 2], [4, 4], [0], [1], [20.0], [1.0])
    c = Coupled(st, 10.0, net, clog=0.0)
    h0 = np.zeros((n, n)); h0[1, 1] = 0.2
    c.sf.h = h0
    T, t = 120.0, 0.0
    while t < T - 1e-9:
        dt = min(c.stable_dt(), T - t); c.step(dt, np.zeros((n, n))); t += dt
    h, tt, d = 0.2, 0.0, 0.01                    # reference: RK4 on dh/dt = -q(h) / A
    while tt < T - 1e-9:
        f = lambda x: -_inlet_q(max(x, 0.0)) / A
        k1 = f(h); k2 = f(h + d / 2 * k1); k3 = f(h + d / 2 * k2); k4 = f(h + d * k3)
        h += d / 6 * (k1 + 2 * k2 + 2 * k3 + k4); tt += d
    sim = c.sf.h[1, 1]
    drained_sim, drained_ref = 0.2 - sim, 0.2 - h
    ok = abs(drained_sim - drained_ref) / drained_ref < 0.03
    return ok, f"puddle drain (0.2 m in one cell, one inlet, 2 min): depth left {sim:.4f} m vs inlet law {h:.4f} m (drained {100*(drained_sim-drained_ref)/drained_ref:+.1f} %)"


def test_slot_fill():
    """A closed, already-full flat pipe: pouring Q in raises the head by Q t / (manhole areas + slot area)."""
    D, L, Q, T = 0.6, 20.0, 0.05, 200.0
    net = _chain(3, L, 0.0, D, outfall=False)
    net.set_level(np.full(3, net.inv[0] + D + 0.5))
    H0 = net.H.mean()
    q = np.zeros(3); q[0] = Q
    for _ in range(int(T / 0.5)):
        net.step(0.5, q, np.full(3, -1e9), np.zeros(3))
    area = 3 * net.Amh + 2 * L * net.slot[0]
    rise, expect = net.H.mean() - H0, Q * T / area
    return abs(rise - expect) / expect < 0.02, f"slot fill (closed full pipe, Q {Q} m3/s for {T:.0f} s): mean head rise {rise:.3f} m vs Q t / (A_mh + b L) {expect:.3f} m"


def test_cell_cap():
    """Two inlets in one cell cannot together take more water than stands in it."""
    from .network import cap_per_cell, exchange
    h = np.array([0.01]); cells = np.array([0, 0]); dt = 1000.0       # long step: the cell holds 1 m3, so at most 0.001 m3/s
    q = exchange(np.array([490.0, 490.0]), np.array([500.0, 500.0]), np.array([0.01, 0.01]), 100.0, dt, 0.0, np.zeros(2))
    q2 = cap_per_cell(q, cells, h, 100.0, dt)
    cap = 0.01 * 100.0 / dt
    return q.sum() > cap and abs(q2.sum() - cap) < 1e-12, f"per-cell cap: two inlets asked {q.sum():.4f} m3/s from a cell holding 1.0 m3 over {dt:.0f} s; allowed {q2.sum():.4f} (cap {cap:.4f})"


ALL = [test_still_water, test_uniform_flow, test_clog_one, test_surcharge_backflow, test_puddle_drain, test_slot_fill, test_cell_cap]
