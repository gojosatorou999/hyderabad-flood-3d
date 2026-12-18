"""2D local-inertial surface solver (Bates et al. 2010) on a 5 m tile, numpy.

Buildings are walls (no flux through their faces); rain on roofs is routed to the nearest open cell, so the
volume budget closes. An outflow limiter keeps depths non-negative without creating water. Tile edges are open:
water may only leave, as if the ground kept falling at `edge_slope`.
"""
import numpy as np
import torch
from scipy import ndimage

from .common import V

G = 9.81


def scs_q(p_mm, cn, lam):
    s = 25400.0 / np.maximum(cn, 1.0) - 254.0
    ia = lam * s
    return np.where(p_mm > ia, (p_mm - ia) ** 2 / (p_mm - ia + s), 0.0)


class Surface:
    """State lives in float64 torch tensors on the CPU (multi-threaded); `h` is exposed as a numpy array."""

    def __init__(self, z, manning, wall, dx):
        T = lambda a: torch.as_tensor(np.ascontiguousarray(a), dtype=torch.float64)
        self.wall_np = wall.astype(bool)
        self.z = T(z)
        n2 = T(manning) ** 2
        self.wall = torch.as_tensor(self.wall_np)
        self.dx = float(dx)
        ny, nx = z.shape
        self._h = torch.zeros((ny, nx), dtype=torch.float64)
        self.qx = torch.zeros((ny, nx + 1), dtype=torch.float64)
        self.qy = torch.zeros((ny + 1, nx), dtype=torch.float64)
        open_ = ~self.wall
        self.ox = torch.zeros((ny, nx + 1), dtype=torch.bool)
        self.ox[:, 1:-1] = open_[:, :-1] & open_[:, 1:]
        self.ox[:, 0], self.ox[:, -1] = open_[:, 0], open_[:, -1]
        self.oy = torch.zeros((ny + 1, nx), dtype=torch.bool)
        self.oy[1:-1, :] = open_[:-1, :] & open_[1:, :]
        self.oy[0, :], self.oy[-1, :] = open_[0, :], open_[-1, :]
        self.s_edge = V("surface", "edge_slope") * self.dx
        self.hmin = V("surface", "h_min_m")
        self.alpha = V("surface", "cfl_alpha")
        self.max_dt = V("surface", "max_dt_s")
        self.vol_out = 0.0       # m3 left through the tile edges
        self.vol_clip = 0.0      # m3 created by clipping tiny negatives (mass error)
        # padded constants (ghost cells at the edges sit lower by s_edge)
        zpx = torch.cat([self.z[:, :1] - self.s_edge, self.z, self.z[:, -1:] - self.s_edge], 1)
        zpy = torch.cat([self.z[:1, :] - self.s_edge, self.z, self.z[-1:, :] - self.s_edge], 0)
        n2px = torch.cat([n2[:, :1], n2, n2[:, -1:]], 1)
        n2py = torch.cat([n2[:1, :], n2, n2[-1:, :]], 0)
        self.n2fx = 0.5 * (n2px[:, :-1] + n2px[:, 1:])
        self.n2fy = 0.5 * (n2py[:-1, :] + n2py[1:, :])
        self.zfx = torch.maximum(zpx[:, :-1], zpx[:, 1:])
        self.zfy = torch.maximum(zpy[:-1, :], zpy[1:, :])
        self.ones_c = torch.ones((ny, 1), dtype=torch.float64)
        self.ones_r = torch.ones((1, nx), dtype=torch.float64)

    @property
    def h(self):
        return self._h.numpy()

    @h.setter
    def h(self, a):
        self._h = torch.as_tensor(np.array(a, dtype="float64"))

    def stable_dt(self):
        return min(self.max_dt, self.alpha * self.dx / float(np.sqrt(G * max(float(self._h.max()), 0.01))))

    def _flux(self, q, eta_l, eta_r, zf, n2f, open_, dt):
        hf = torch.clamp(torch.maximum(eta_l, eta_r) - zf, min=0.0)
        hc = torch.clamp(hf, min=1e-3)
        q = (q - G * hf * dt * (eta_r - eta_l) / self.dx) / (1.0 + G * dt * n2f * q.abs() / (hc * hc * hc.pow(1.0 / 3.0)))
        return torch.where(open_ & (hf > self.hmin), q, torch.zeros_like(q))

    def step(self, dt, src):
        """src: m/s per cell (rain gain, exchange; negative only if already limited by the caller)."""
        src = torch.as_tensor(src, dtype=torch.float64)
        h, dx = self._h, self.dx
        eta = self.z + h
        etax = torch.cat([eta[:, :1] - self.s_edge, eta, eta[:, -1:] - self.s_edge], 1)
        etay = torch.cat([eta[:1, :] - self.s_edge, eta, eta[-1:, :] - self.s_edge], 0)
        qx = self._flux(self.qx, etax[:, :-1], etax[:, 1:], self.zfx, self.n2fx, self.ox, dt)
        qy = self._flux(self.qy, etay[:-1, :], etay[1:, :], self.zfy, self.n2fy, self.oy, dt)
        qx[:, 0].clamp_(max=0.0)     # edges: outflow only
        qx[:, -1].clamp_(min=0.0)
        qy[0, :].clamp_(max=0.0)
        qy[-1, :].clamp_(min=0.0)
        # outflow limiter: a cell cannot send more than it holds
        out = dt / dx * (qx[:, 1:].clamp(min=0) + (-qx[:, :-1]).clamp(min=0) + qy[1:, :].clamp(min=0) + (-qy[:-1, :]).clamp(min=0))
        avail = torch.clamp(h + dt * src, min=0.0)
        ratio = torch.where(out > avail, avail / torch.clamp(out, min=1e-300), torch.ones_like(out))
        rx = torch.cat([self.ones_c, ratio, self.ones_c], 1)
        ry = torch.cat([self.ones_r, ratio, self.ones_r], 0)
        qx = torch.where(qx > 0, qx * rx[:, :-1], qx * rx[:, 1:])
        qy = torch.where(qy > 0, qy * ry[:-1, :], qy * ry[1:, :])
        self.vol_out += dt * dx * float(-qx[:, 0].sum() + qx[:, -1].sum() - qy[0, :].sum() + qy[-1, :].sum())
        hn = h - dt * ((qx[:, 1:] - qx[:, :-1]) + (qy[1:, :] - qy[:-1, :])) / dx + dt * src
        neg = hn < 0
        if bool(neg.any()):
            self.vol_clip += float(-hn[neg].sum()) * dx * dx
            hn = torch.clamp(hn, min=0.0)
        hn[self.wall] = 0.0
        self._h, self.qx, self.qy = hn, qx, qy

    def storage(self):
        return float(self._h.sum()) * self.dx * self.dx

    def qmax(self):
        return max(float(self.qx.abs().max()), float(self.qy.abs().max()))


class Rain:
    """Uniform rain over the tile with SCS-CN losses on open cells; roofs shed all rain to the nearest open cell."""

    def __init__(self, cn, wall, dx):
        self.cn = cn.astype("float64")
        self.wall = wall.astype(bool)
        self.lam = V("losses", "initial_abstraction_ratio")
        self.dx = dx
        _, (ri, ci) = ndimage.distance_transform_edt(self.wall, return_indices=True)
        tgt = ri * wall.shape[1] + ci
        roof = np.zeros(wall.size)
        np.add.at(roof, tgt[self.wall].ravel(), 1.0)
        self.roof_count = roof.reshape(wall.shape)
        self.p = 0.0
        self.vol_rain = 0.0
        self.vol_loss = 0.0

    def block(self, p_inc_mm, seconds):
        """Return the source rate (m/s) for the next `seconds` given `p_inc_mm` of rain falling in them."""
        q0 = scs_q(self.p, self.cn, self.lam)
        self.p += p_inc_mm
        excess = (scs_q(self.p, self.cn, self.lam) - q0) * (~self.wall)
        src = (excess + p_inc_mm * self.roof_count) / 1000.0 / seconds
        cell = self.dx * self.dx
        self.vol_rain += p_inc_mm / 1000.0 * cell * self.wall.size
        self.vol_loss += float(((p_inc_mm - excess) * (~self.wall)).sum()) / 1000.0 * cell
        return src
