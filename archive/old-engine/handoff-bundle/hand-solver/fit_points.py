"""Position-based retarget: fit the v7 rig to the source's joint POSITIONS for all frames at once on the GPU.

  python fit_points.py <export.json> <existing init cache .npz> <out cache .npz>

Why: the angle-copy retarget in retarget_hthesia.py left our fingertips 20-28 mm (more than a key width) from the real
pianist's fingertips on FurElise piece 112, and the refine then dragged fingers onto keys; the result looked worse than
the Hand-thesia runs. Here every finger joint and tip is pulled to the source's point, tips strongest, so the pose is the
source's pose. The output replaces the init cache (same format), so retarget_file / gpu_refine run on top unchanged.
"""
import json
import sys
import time

import numpy as np
import torch

sys.path.insert(0, '.')
import gpu_refine as g  # noqa: E402
import retarget_hthesia as rt  # noqa: E402
import solver  # noqa: E402

W_TIP, W_JOINT, W_WRIST, W_FOREARM, W_ACC, ITERS, LR = 4.0, 1.0, 1.0, 4000.0, 0.05, 400, 0.5
DEG = np.pi / 180


def fit(th, lo, hi, X0, P, dev):
    """X0 (nf,29) start, P (nf,27,3) source points in our scene (m). Returns fitted DOFs and the final tip error (mm)."""
    T = lambda a: torch.as_tensor(np.asarray(a), dtype=torch.float32, device=dev)
    scale = np.full(29, DEG); scale[:3] = 1e-3
    st = T(scale)
    Z = torch.nn.Parameter(T(X0 / scale))
    zlo, zhi = T(lo / scale), T(hi / scale)
    # source targets (mm): per finger its 3 joints and tip. thumb: points 0,1,2 + tip 3; finger f: b+1, b+2, b+3 + tip b+4
    idx = [[0, 1, 2, 3]] + [[4 + 5 * (f - 1) + k for k in (1, 2, 3, 4)] for f in range(1, 5)]
    tgt = T(P[:, idx] * 1000)                                           # (nf,5,4,3)
    wr = T(0.5 * (P[:, 24] + P[:, 25]) * 1000)
    el = T(P[:, 26] * 1000)
    u_fa_src = torch.nn.functional.normalize((wr - el)[:, [0, 2]], dim=-1)
    w = T([W_JOINT, W_JOINT, W_JOINT, W_TIP])[None, None, :, None]
    opt = torch.optim.Adam([Z], lr=LR)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, ITERS, eta_min=LR * 0.05)
    for it in range(ITERS):
        opt.zero_grad()
        X = g.full_x(Z, st, th.ratio)
        _, pf, _, pw, R, J = th.fk(X)
        end = J[:, :, 2] + torch.einsum('nfab,fb->nfa', R[:, :, 2], th.tip_dir)            # fingertip end
        ours = torch.cat([J, end[:, :, None]], 2) * 1000                                    # (nf,5,4,3)
        e = ((ours - tgt).pow(2) * w).sum() / len(P)
        ew = W_WRIST * (pw * 1000 - wr).pow(2).sum() / len(P)
        u_fa_ours = torch.nn.functional.normalize(((pw - pf) * 1000)[:, [0, 2]], dim=-1)
        efa = W_FOREARM * (u_fa_ours - u_fa_src).pow(2).sum() / len(P)
        ewrist = 0.02 * (Z[:, 6].pow(2) + Z[:, 7].pow(2)).sum() / len(P)
        acc = Z[2:] - 2 * Z[1:-1] + Z[:-2]
        loss = e + ew + efa + ewrist + W_ACC * acc.pow(2).sum() / len(P)
        loss.backward()
        opt.step(); sched.step()
        with torch.no_grad():
            Z.data = torch.maximum(torch.minimum(Z.data, zhi), zlo)
    with torch.no_grad():
        X = g.full_x(Z, st, th.ratio)
        _, _, _, pw, R, J = th.fk(X)
        end = (J[:, :, 2] + torch.einsum('nfab,fb->nfa', R[:, :, 2], th.tip_dir)) * 1000
        tip_err = (end - tgt[:, :, 3]).norm(dim=-1).median(0).values.cpu().numpy()
        joint_err = (J * 1000 - tgt[:, :, :3]).norm(dim=-1).median(0).values.cpu().numpy()
    return X.double().cpu().numpy(), tip_err, joint_err


if __name__ == '__main__':
    exp, cache_in, cache_out = sys.argv[1:4]
    dev = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    c = time.perf_counter()
    rt.PLAN_PATH = False
    _, _, ctx = rt.retarget_file(exp, None, do_eval=False, quiet=True, init_cache=cache_in)
    d = json.load(open(exp))
    to_ours = rt.key_map(d, ctx['kb'])
    old = np.load(cache_in)
    out = {k: old[k] for k in old.files}
    for s in 'LR':
        hs = solver.HandSolver(ctx['hands'][s], ctx['kb'], ctx['schedule'], ctx['overlay'])
        th = g.TorchHand(hs, dev)
        P = to_ours(np.array(d['hands'][s]['frames']).reshape(-1, 27, 3))
        X, tip_err, joint_err = fit(th, hs.lo, hs.hi, ctx['dofFrames'][s], P, dev)
        out[s] = X
        print(s, 'fitted. median error to the source (mm): tips per finger', tip_err.round(1), '| joints (finger x joint)', joint_err.round(0).tolist(), flush=True)
    np.savez(cache_out, **out)
    print(f'wrote {cache_out} ({time.perf_counter() - c:.0f} s on {dev})')
