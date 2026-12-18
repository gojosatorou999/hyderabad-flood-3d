"""3D-4 "ROM method demo (analytic stand-in, no CFD)".

An ABSTRACT underbridge (no real place) fills with street inflow Q while a pump removes P. Each snapshot is made by
our own formulas, NOT by CFD: a level-pool water surface after `snapshot_min` minutes, and an ILLUSTRATIVE velocity
field (flux through each section shared out by the pool area still downstream, log-law profile in the vertical).
POD (SVD) keeps the modes with `energy` of the variance; a Gaussian process per mode coefficient maps (Q, P) to the
field. The held-out error only shows that POD + GP can interpolate our own formulas, not accuracy of anything physical.

  .venv/Scripts/python -m stages.s4_rom
"""
import numpy as np

from .common import V
from .export import write_json

NX, NZ = 141, 24


def geometry():
    Lr, W, Ds, Lf = V("rom", "length_m"), V("rom", "width_m"), V("rom", "sump_depth_m"), V("rom", "flat_m")
    x = np.linspace(0.0, Lr, NX)
    ramp = (Lr - Lf) / 2.0
    zr = np.where(x < ramp, -Ds * x / ramp, np.where(x > Lr - ramp, -Ds * (Lr - x) / ramp, -Ds))
    return x, zr, W, Ds


def snapshot(Q, P):
    x, zr, W, Ds = geometry()
    t = V("rom", "snapshot_min") * 60.0
    dxs = x[1] - x[0]
    # smooth stand-in formulas (no hard switches), so the ROM demo shows the method rather than fighting kinks
    sm = 20.0                                                   # m3, softplus smoothing of the stored volume
    vol = sm * np.log1p(np.exp(np.clip((Q - P) * t / sm, -50, 50)))
    lo, hi = -Ds, 0.5                    # level-pool: find level with storage == vol
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        v = W * dxs * np.clip(mid - zr, 0, None).sum()
        lo, hi = (mid, hi) if v < vol else (lo, mid)
    level = 0.5 * (lo + hi)
    d = np.clip(level - zr, 0, None)
    # illustrative depth-averaged velocity: flux through each section toward the centre
    half = NX // 2
    wet = 1.0 / (1.0 + np.exp(-(d - 0.05) / 0.02))
    left, right = np.cumsum(wet[: half + 1][::-1])[::-1], np.cumsum(wet[half:])
    area_beyond = np.r_[left, right[1:]]
    tot = max(float(wet[: half + 1].sum()), 1.0)
    flux = wet * (P / 2 + (Q - P) / 2 * area_beyond / tot) + (1 - wet) * Q / 2
    sheet = 0.02 + 0.03 * Q                   # thin sheet depth on the dry ramp (illustrative)
    depth_flow = wet * d + (1 - wet) * sheet + 1e-3
    U = np.where(x <= x[half], 1, -1) * flux / (W * depth_flow)
    z0 = V("rom", "z0_m")
    zz = np.linspace(0.0, 1.0, NZ)[:, None] * np.maximum(depth_flow, 1e-3)[None, :]
    prof = np.log(np.maximum(zz, z0) / z0) / np.maximum(np.log(np.maximum(depth_flow, 2 * z0) / z0) - 1.0, 1e-3)
    u = U[None, :] * np.clip(prof, 0, None)
    return np.r_[d, u.ravel()], level


def lhs(n, rng):
    q0, q1 = V("rom", "q_range_m3s")
    p0, p1 = V("rom", "pump_range_m3s")
    a = (rng.permutation(n) + rng.random(n)) / n
    b = (rng.permutation(n) + rng.random(n)) / n
    return np.c_[q0 + a * (q1 - q0), p0 + b * (p1 - p0)]


def rbf(A, B, ls):
    d2 = ((A[:, None, :] - B[None, :, :]) / ls) ** 2
    return np.exp(-0.5 * d2.sum(-1))


def fit_gp(Xn, y):
    best = None
    for ls in (0.06, 0.1, 0.15, 0.25, 0.4, 0.6, 0.9, 1.3):
        for noise in (1e-8, 1e-6, 1e-4, 1e-2):
            K = rbf(Xn, Xn, ls) + noise * np.eye(len(Xn))
            s2 = max(y.var(), 1e-12)
            try:
                Lc = np.linalg.cholesky(K * s2)
            except np.linalg.LinAlgError:
                continue
            alpha = np.linalg.solve(Lc.T, np.linalg.solve(Lc, y))
            nll = 0.5 * y @ alpha + np.log(np.diag(Lc)).sum()
            if best is None or nll < best[0]:
                best = (nll, ls, noise, s2, alpha)
    _, ls, noise, s2, alpha = best
    return dict(ls=ls, noise=noise, s2=s2, alpha=alpha)


def main():
    rng = np.random.default_rng(V("storms", "seed"))
    th_tr, th_te = lhs(V("rom", "n_train"), rng), lhs(V("rom", "n_test"), rng)
    Xtr = np.array([snapshot(q, p)[0] for q, p in th_tr]).T
    Xte = np.array([snapshot(q, p)[0] for q, p in th_te]).T
    mean = Xtr.mean(1, keepdims=True)
    scale = np.r_[np.full(NX, Xtr[:NX].std() + 1e-9), np.full(Xtr.shape[0] - NX, Xtr[NX:].std() + 1e-9)]   # depth and velocity blocks
    U, S, _ = np.linalg.svd((Xtr - mean) / scale[:, None], full_matrices=False)
    e = np.cumsum(S ** 2) / (S ** 2).sum()
    r = int(np.searchsorted(e, V("rom", "energy")) + 1)
    modes = U[:, :r]
    coef = modes.T @ ((Xtr - mean) / scale[:, None])
    lo, hi = th_tr.min(0), th_tr.max(0)
    norm = lambda th: (th - lo) / (hi - lo)
    gps = [fit_gp(norm(th_tr), coef[k]) for k in range(r)]

    def predict(th):
        c = np.array([(rbf(norm(np.atleast_2d(th)), norm(th_tr), g["ls"]) * g["s2"]) @ g["alpha"] for g in gps]).ravel()
        return mean[:, 0] + scale * (modes @ c)

    rel = [float(np.linalg.norm(predict(th) - Xte[:, i]) / max(np.linalg.norm(Xte[:, i]), 1e-9)) for i, th in enumerate(th_te)]
    typical = float(np.mean([np.linalg.norm(Xtr[:, i]) for i in range(Xtr.shape[1])]))
    rel_typ = [float(np.linalg.norm(predict(th) - Xte[:, i]) / typical) for i, th in enumerate(th_te)]
    for th, a, b in zip(th_te, rel, rel_typ):
        print(f"  test Q {th[0]:.2f} P {th[1]:.2f}: error {a:.3f} of its own field, {b:.3f} of a typical field")
    x, zr, W, Ds = geometry()
    write_json("s4/rom.json", dict(
        label="ROM method demo (analytic stand-in, no CFD). ABSTRACT underbridge, no real place. Snapshots come from our own "
              "formulas (level pool + ILLUSTRATIVE log-law velocity), not CFD. The held-out error only shows POD + GP can interpolate "
              "these formulas; it is not accuracy of anything physical.",
        geometry=dict(x=x.round(3).tolist(), z_road=zr.round(3).tolist(), width_m=W, sump_depth_m=Ds, deck_m=1.0, nz=NZ),
        params=dict(names=["inflow Q (m3/s)", "pump P (m3/s)"], lo=lo.tolist(), hi=hi.tolist(),
                    q_range=V("rom", "q_range_m3s"), p_range=V("rom", "pump_range_m3s"), snapshot_min=V("rom", "snapshot_min")),
        pod=dict(r=r, energy=[round(float(v), 6) for v in e[:max(r, 8)]], mean=mean[:, 0].round(5).tolist(),
                 scale=[round(float(scale[0]), 6), round(float(scale[-1]), 6)], modes=modes.T.round(6).tolist()),
        gp=[dict(ls=g["ls"], s2=g["s2"], alpha=g["alpha"].round(8).tolist()) for g in gps],
        train=norm(th_tr).round(6).tolist(), train_raw=th_tr.round(4).tolist(), test_raw=th_te.round(4).tolist(),
        test_rel_error=[round(v, 4) for v in rel], test_err_vs_typical=[round(v, 4) for v in rel_typ],
        test_truth=[Xte[:, i].round(4).tolist() for i in range(len(th_te))]))
    print(f"POD: {r} modes keep {e[r - 1]:.4f} of the variance; GP length scales {[g['ls'] for g in gps]}; "
          f"held-out relative L2 error {np.round(rel, 4).tolist()} (interpolating our own formulas)")


if __name__ == "__main__":
    main()
