"""3D-3 prototype: train and score a small downscaling U-Net (150 m -> 10 m) on MOCK hi-res runs.

Closed-loop check, not skill: the 150 m input is the block average of the same hi-res run that is the target, so
volume and broad shape agree by construction. One held-out tile cannot show generalisation. Scores are against the
mock hi-res simulator with mock storms. A real deployment would need nested runs driven by the 2D model.

  .venv/Scripts/python -m stages.s3_train
"""
import glob
import gzip
import os
import time

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from scipy import ndimage

from .common import SRC2D, TILES, V, WORK, load_static
from .export import depth_u8, export_tile, write_gz, write_json

THR = 0.15


def static_channels(tile):
    s = load_static(tile)
    g = s["ground"].astype("float64")
    f = tile.f
    zb = s["z"].reshape(tile.n // f, f, tile.n // f, f)
    blockmin = np.kron(zb.min((1, 3)), np.ones((f, f)))
    ch = np.stack([
        (g - g.mean()) / (g.std() + 1e-6),
        np.clip(g - ndimage.gaussian_filter(g, 3), -5, 5) / 5,
        np.clip(s["z"] - blockmin, 0, 10) / 5,
        s["building"].astype(float), (s["road_cls"] > 0).astype(float), (s["chan_depth"] > 0).astype(float)]).astype("float32")
    return ch, s


def coarse_of(h, f):
    n = h.shape[-1] // f
    return h.reshape(*h.shape[:-2], n, f, n, f).mean((-3, -1))


def upsample(c, f):
    t = torch.as_tensor(c, dtype=torch.float32)[None, None]
    return F.interpolate(t, scale_factor=f, mode="bilinear", align_corners=False)[0, 0].numpy()


def bathtub(c, z, open_, f):
    """Pour each 150 m cell's volume into its lowest open 10 m cells (level-pool per block)."""
    n = c.shape[0]
    zb = z.reshape(n, f, n, f).transpose(0, 2, 1, 3).reshape(n, n, f * f)
    ob = open_.reshape(n, f, n, f).transpose(0, 2, 1, 3).reshape(n, n, f * f)
    vol = c[..., None] * f * f                                  # in units of cell area x metres
    lo = np.where(ob, zb, np.inf).min(-1)
    lo = np.where(np.isfinite(lo), lo, 0.0)
    hi = lo + vol[..., 0] + 1.0
    lo, hi = lo[..., None], hi[..., None]
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        v = (np.clip(mid - zb, 0, None) * ob).sum(-1, keepdims=True)
        lo, hi = np.where(v < vol, mid, lo), np.where(v < vol, hi, mid)
    h = np.clip(0.5 * (lo + hi) - zb, 0, None) * ob
    h = np.where(vol > 0, h, 0.0)
    return h.reshape(n, n, f, f).transpose(0, 2, 1, 3).reshape(n * f, n * f)


class Block(nn.Module):
    def __init__(self, a, b):
        super().__init__()
        self.c = nn.Sequential(nn.Conv2d(a, b, 3, padding=1), nn.GroupNorm(4, b), nn.SiLU(), nn.Conv2d(b, b, 3, padding=1), nn.GroupNorm(4, b), nn.SiLU())

    def forward(self, x):
        return self.c(x)


class UNet(nn.Module):
    def __init__(self, cin, w):
        super().__init__()
        self.e1, self.e2, self.e3 = Block(cin, w[0]), Block(w[0], w[1]), Block(w[1], w[2])
        self.d2, self.d1 = Block(w[2] + w[1], w[1]), Block(w[1] + w[0], w[0])
        self.head = nn.Conv2d(w[0], 1, 1)

    def forward(self, x):
        a = self.e1(x)
        b = self.e2(F.avg_pool2d(a, 2))
        c = self.e3(F.avg_pool2d(b, 2))
        b2 = self.d2(torch.cat([F.interpolate(c, size=b.shape[-2:]), b], 1))
        a2 = self.d1(torch.cat([F.interpolate(b2, size=a.shape[-2:]), a], 1))
        return self.head(a2)[:, 0] + x[:, 0]                     # residual on the upsampled coarse log-depth


def make_inputs(up, ch):
    return np.concatenate([np.log1p(10 * up)[None], ch], 0).astype("float32")


def predict(model, up, ch, building):
    x = torch.as_tensor(make_inputs(up, ch))[None]
    pad = (-x.shape[-1]) % 4
    x = F.pad(x, (0, pad, 0, pad), mode="replicate")
    with torch.no_grad():
        y = model(x)[0, : up.shape[0], : up.shape[1]].numpy()
    return np.clip(np.expm1(np.clip(y, 0, None)) / 10, 0, None) * (building == 0)


def volume_correct(pred, c, z, open_, f):
    """Rescale the U-Net depths in each 150 m cell so the cell holds exactly the water it was given; bathtub where the U-Net is dry."""
    n = c.shape[0]
    pb = coarse_of(pred, f)
    scale = np.where(pb > 1e-6, c / np.maximum(pb, 1e-12), 0.0)
    out = pred * np.kron(scale, np.ones((f, f)))
    dry = (pb <= 1e-6) & (c > 0)
    if dry.any():
        bt = bathtub(np.where(dry, c, 0.0), z, open_, f)
        out = np.where(np.kron(dry, np.ones((f, f), bool)), bt, out)
    return out * open_


def metrics(pred, truth, coarse, open_, f):
    p, t = pred >= THR, truth >= THR
    hits, miss, fa = (p & t & open_).sum(), (~p & t & open_).sum(), (p & ~t & open_).sum()
    csi = hits / max(hits + miss + fa, 1)
    wet = t & open_
    rmse = float(np.sqrt(((pred - truth)[wet] ** 2).mean())) if wet.any() else np.nan
    vb, cb = coarse_of(pred, f), coarse
    vol_err = float(np.abs(vb - cb).sum() / max(cb.sum(), 1e-9))
    return dict(csi=float(csi), wet_rmse=rmse, vol_err=vol_err, hits=int(hits), misses=int(miss), false_alarms=int(fa))


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--eval-only", action="store_true", help="load stages_data/s3_model/unet.pt instead of training")
    ap.add_argument("--test-tile", default=None, help="leave-one-tile-out fold: train on the other tiles, score this one, write scores_loto_<tile>.json only")
    args = ap.parse_args()
    eval_only, fold = args.eval_only, args.test_tile
    torch.manual_seed(V("storms", "seed"))
    torch.set_num_threads(4)
    rng = np.random.default_rng(V("storms", "seed"))
    f = TILES["A"].f
    data = {}
    for name, tile in TILES.items():
        ch, s = static_channels(tile)
        runs = []
        for p in sorted(glob.glob(os.path.join(WORK, "s3", f"{name}_s*.npz"))):
            d = np.load(p)
            runs.append(dict(id=os.path.basename(p)[2:-4], h=d["h"].astype("float32"), err=float(d["mass_error_pct"]),
                             total=float(d["total_mm"]), dur=float(d["duration_h"])))
        data[name] = dict(ch=ch, s=s, runs=runs, open=s["building"] == 0)
    train_t, test_t = V("grid", "train_tiles"), V("grid", "test_tiles")
    if fold:
        train_t, test_t = [k for k in TILES if k != fold], [fold]
    samples = [(k, ri, fi) for k in train_t for ri, r in enumerate(data[k]["runs"]) for fi in range(len(r["h"])) if r["h"][fi].max() > 0.02]
    print(f"training frames: {len(samples)} from {sum(len(data[k]['runs']) for k in train_t)} runs; max mass error "
          f"{max(abs(r['err']) for d in data.values() for r in d['runs']):.5f} %")

    model = UNet(7, V("downscaler", "widths"))
    mpath = os.path.join(WORK, "s3_model", f"unet{'_loto_' + fold if fold else ''}.pt")
    steps, bs, ps = V("downscaler", "steps"), V("downscaler", "batch"), V("downscaler", "patch_px")
    opt = torch.optim.AdamW(model.parameters(), lr=V("downscaler", "lr"), weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=V("downscaler", "lr"), total_steps=steps)
    ww, vw = V("downscaler", "wet_weight"), V("downscaler", "volume_weight")
    t0 = time.time()
    if eval_only:
        model.load_state_dict(torch.load(mpath))
    for it in range(0 if eval_only else steps):
        xs, ys, ms, cs = [], [], [], []
        for _ in range(bs):
            k, ri, fi = samples[rng.integers(len(samples))]
            h = data[k]["runs"][ri]["h"][fi]
            c = coarse_of(h, f)
            x = make_inputs(upsample(c, f), data[k]["ch"])
            o = data[k]["open"]
            r0, c0 = rng.integers(0, h.shape[0] - ps + 1, 2)
            r0, c0 = (r0 // f) * f, (c0 // f) * f                 # crops on whole coarse cells, so block volumes are exact
            r0, c0 = min(r0, h.shape[0] - ps), min(c0, h.shape[1] - ps)
            xs.append(x[:, r0:r0 + ps, c0:c0 + ps]); ys.append(np.log1p(10 * h[r0:r0 + ps, c0:c0 + ps]))
            ms.append(o[r0:r0 + ps, c0:c0 + ps]); cs.append((r0, c0, c))
        x, y, m = torch.as_tensor(np.array(xs)), torch.as_tensor(np.array(ys)), torch.as_tensor(np.array(ms)).float()
        out = model(x)
        w = m * (1 + ww * (y >= np.log1p(10 * THR)).float())
        loss = (w * (out - y) ** 2).sum() / w.sum()
        hp = torch.clamp(torch.expm1(torch.clamp(out, min=0)) / 10, min=0) * m
        vl = 0.0
        for j, (r0, c0, c) in enumerate(cs):
            nb = ps // f
            pb = hp[j, : nb * f, : nb * f].reshape(nb, f, nb, f).mean((1, 3))
            tb = torch.as_tensor(c[r0 // f: r0 // f + nb, c0 // f: c0 // f + nb], dtype=torch.float32)
            vl = vl + ((pb - tb) ** 2).mean() / max(float(tb.mean()), 1e-3) ** 2
        loss = loss + vw * vl / len(cs)
        opt.zero_grad(); loss.backward(); torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0); opt.step(); sched.step()
        if it % 250 == 0 or it == steps - 1:
            print(f"step {it}: loss {float(loss):.4f} ({time.time() - t0:.0f} s)", flush=True)
    model.eval()

    # score on the held-out tile(s): U-Net vs bilinear vs bathtub, all against the MOCK hi-res simulator
    res = {m: [] for m in ("unet", "unet_vc", "bilinear", "bathtub")}
    for k in test_t:
        dk = data[k]
        z, o = dk["s"]["z"], dk["open"]
        for r in dk["runs"]:
            for h in r["h"]:
                if h.max() <= 0.02:
                    continue
                c = coarse_of(h, f)
                up = upsample(c, f)
                un = predict(model, up, dk["ch"], dk["s"]["building"])
                preds = dict(unet=un, unet_vc=volume_correct(un, c, z, o, f), bilinear=np.clip(up, 0, None) * o, bathtub=bathtub(c, z, o, f))
                for mth, pr in preds.items():
                    res[mth].append(metrics(pr, h, c, o, f))
    summary = {}
    for mth, lst in res.items():
        hits, miss, fa = (sum(x[k] for x in lst) for k in ("hits", "misses", "false_alarms"))
        summary[mth] = dict(csi=round(hits / max(hits + miss + fa, 1), 4), wet_rmse=round(float(np.nanmean([x["wet_rmse"] for x in lst])), 4),
                            vol_err=round(float(np.mean([x["vol_err"] for x in lst])), 4), frames=len(lst))
        print(f"held-out tile {test_t}: {mth:9s} CSI {summary[mth]['csi']:.3f}  wet RMSE {summary[mth]['wet_rmse']:.3f} m  "
              f"volume error {summary[mth]['vol_err']:.3f}  ({len(lst)} frames)")
    os.makedirs(os.path.join(WORK, "s3_model"), exist_ok=True)
    if not eval_only:
        torch.save(model.state_dict(), mpath)
    if fold:
        write_json(f"s3/scores_loto_{fold}.json", dict(test_tile=fold, train_tiles=train_t, methods=summary,
                   label="Leave-one-tile-out fold, vs the MOCK hi-res simulator with mock storms (the same 12 storm shapes on every tile)."))
        return

    # viewer data: held-out tile, the two wettest storms, every method
    k = test_t[0]
    dk = data[k]
    export_tile(TILES[k])
    order = sorted(range(len(dk["runs"])), key=lambda i: -dk["runs"][i]["h"].max())[:2]
    storms = []
    for i in order:
        r = dk["runs"][i]
        fr = {m: [] for m in ("truth", "unet", "unet_vc", "bilinear", "bathtub", "coarse")}
        for h in r["h"]:
            c = coarse_of(h, f)
            up = upsample(c, f)
            fr["truth"].append(depth_u8(h)); fr["coarse"].append(depth_u8(np.kron(c, np.ones((f, f)))))
            un = predict(model, up, dk["ch"], dk["s"]["building"])
            fr["unet"].append(depth_u8(un))
            fr["unet_vc"].append(depth_u8(volume_correct(un, c, dk["s"]["z"], dk["open"], f)))
            fr["bilinear"].append(depth_u8(np.clip(up, 0, None) * dk["open"]))
            fr["bathtub"].append(depth_u8(bathtub(c, dk["s"]["z"], dk["open"], f)))
        for m, arr in fr.items():
            write_gz(f"s3/{k}_{r['id']}_{m}.u8.gz", np.array(arr))
        storms.append(dict(id=r["id"], total_mm=r["total"], duration_h=r["dur"], frames=len(r["h"])))

    # ILLUSTRATIVE: the downscaler applied to the real 2D AI surrogate output (13-14 Oct 2020), where no street truth exists
    t = TILES[k]
    nxy = 368 * 352
    raw = np.frombuffer(gzip.decompress(open(os.path.join(SRC2D, "demo", "data", "real_20201014_ai.u8.gz"), "rb").read()), dtype="u1")
    frames2d = raw.reshape(-1, 352, 368)
    nb = t.n // f
    cut = frames2d[:, t.coarse_r0:t.coarse_r0 + nb, t.coarse_c0:t.coarse_c0 + nb].astype("float32") * 0.02
    peak = int(cut.sum((1, 2)).argmax())
    c2 = cut[peak]
    write_gz(f"s3/{k}_real2d_coarse.u8.gz", depth_u8(np.kron(c2, np.ones((f, f))))[None])
    un2 = predict(model, upsample(c2, f), dk["ch"], dk["s"]["building"])
    write_gz(f"s3/{k}_real2d_unet.u8.gz", depth_u8(un2)[None])
    write_gz(f"s3/{k}_real2d_unet_vc.u8.gz", depth_u8(volume_correct(un2, c2, dk["s"]["z"], dk["open"], f))[None])
    write_json("s3/scores.json", dict(
        label="Scores vs the MOCK hi-res simulator with mock storms, on one held-out tile. Closed-loop check, not skill: the 150 m "
              "input is the block average of the same run that is the target. 10 m cells over 30 m terrain: street-scale flow "
              "paths are not real.",
        train_tiles=train_t, test_tiles=test_t, threshold_m=THR, methods=summary, storms=storms, tile=k,
        n_train_runs=sum(len(data[x]["runs"]) for x in train_t), n_test_runs=sum(len(data[x]["runs"]) for x in test_t),
        real2d=dict(storm="real_20201014 (AI surrogate v4, 150 m)", frame=peak,
                    label="ILLUSTRATIVE: the mock-trained downscaler applied to the real 2D surrogate output for 13-14 Oct 2020. "
                          "No street-level truth exists for this; do not read it as street flooding.")))


if __name__ == "__main__":
    main()
