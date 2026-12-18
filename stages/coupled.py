"""Surface (2D) + MOCK pipe network (1D) coupling for the 3D-2 prototype. Explicit exchange each time step."""
import numpy as np
import torch

from .common import V
from .network import cap_per_cell, exchange
from .solver import Rain, Surface


class Coupled:
    def __init__(self, static, dx, net=None, clog=0.0):
        self.wall = static["building"] == 1
        self.sf = Surface(static["z"], static["manning"], self.wall, dx)
        self.rain = Rain(static["cn"], self.wall, dx)
        self.net, self.clog = net, clog
        self.area = dx * dx
        self.z = static["z"].ravel().astype(float)
        self.vol_exch_in = 0.0      # m3 street -> pipes through inlets
        self.vol_exch_out = 0.0     # m3 pipes -> street through inlets (surcharge)
        self.vol_outfall_out = 0.0  # m3 pipes -> waterway cells at outfalls
        self.vol_outfall_back = 0.0  # m3 waterway cells -> pipes at outfalls (backflow)
        self.vol_extra = 0.0        # m3 poured straight into pipes by tests

    def step(self, dt, rain_src, extra_q=None):
        """extra_q: optional m3/s per node poured straight into the pipes (tests only); counted as inflow."""
        src = rain_src.copy() if isinstance(rain_src, np.ndarray) else rain_src.numpy().copy()
        if self.net is not None:
            h = self.sf.h.ravel()
            net = self.net
            cells = net.cell
            inlet = net.kind == 0
            q = np.zeros(net.nn)
            q[inlet] = exchange(net.H[inlet], self.z[cells[inlet]], h[cells[inlet]], self.area, dt, self.clog, net.vol[inlet])
            q = cap_per_cell(q, cells, h, self.area, dt)
            self.last_exchange = q.copy()
            if extra_q is not None:
                self.vol_extra += dt * float(extra_q.sum())
                q = q + extra_q
            eta = self.z[cells] + h[cells]
            back = 0.9 * h[cells] * self.area / dt
            to_surf, q_used = net.step(dt, q, eta, back)
            if extra_q is not None:
                q_used = q_used - extra_q
            flat = np.zeros(h.size)
            np.add.at(flat, cells, (to_surf + (extra_q if extra_q is not None else 0.0)) / self.area)
            src = src + flat.reshape(src.shape)
            k1 = net.kind == 1
            qo = net.last_q_out
            self.vol_exch_in += dt * float(np.maximum(q_used, 0).sum())
            self.vol_exch_out += dt * float(np.maximum(-q_used, 0).sum())
            self.vol_outfall_out += dt * float(np.maximum(qo[k1], 0).sum())
            self.vol_outfall_back += dt * float(np.maximum(-qo[k1], 0).sum())
        self.sf.step(dt, torch.as_tensor(src))

    def stable_dt(self):
        dt = self.sf.stable_dt()
        if self.net is not None:   # pressurised (slot) waves: dt <= cfl * L_min / c
            dt = min(dt, V("pipes", "slot_cfl") * float(self.net.L.min()) / V("pipes", "slot_celerity_ms"))
        return dt

    def budget(self):
        inflow = self.rain.vol_rain - self.rain.vol_loss + self.vol_extra
        stored = self.sf.storage() + (self.net.storage() if self.net is not None else 0.0)
        left = self.sf.vol_out + (self.net.vol_edge_out if self.net is not None else 0.0)
        clip = self.sf.vol_clip + (self.net.vol_clip if self.net is not None else 0.0)
        err = inflow - stored - left + clip
        return dict(inflow=inflow, stored_surface=self.sf.storage(), stored_pipes=self.net.storage() if self.net is not None else 0.0,
                    left_tile=left, clip=clip, error_pct=100.0 * err / max(inflow, 1e-9))
