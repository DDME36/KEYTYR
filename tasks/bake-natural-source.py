"""Fit a full Hand-thesia landmark export onto the Blender v8 rig for the natural pass."""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import torch
from scipy.spatial.transform import Rotation

SOLVER = Path(__file__).resolve().parents[1] / 'handoff-bundle/hand-solver'
sys.path.insert(0, str(SOLVER))
import fit_points
import retarget_hthesia as rt


def palm_basis(forward, lateral):
    def unit(v):
        return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)
    forward = unit(forward)
    normal = unit(np.cross(forward, lateral))
    return np.stack((forward, np.cross(normal, forward), normal), axis=-1)


def bake(export, name):
    data = json.loads(export.read_bytes())
    if Path(name).name != name or not name:
        raise ValueError('Choose a single fixture name')
    if not data.get('notes'):
        raise ValueError('No playable notes in the landmark export')
    kb = rt.Keyboard()
    hands, *_ = rt.load_hands(kb.layout, 'v8')
    overlay = rt.load_overlay(hands)
    device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    cache = {'fsig': np.array([n['finger'] for n in rt.fix_crossings(data['notes'])[0]])}
    fit_points.ITERS = 200
    for side, hand in hands.items():
        hs = rt.solver.HandSolver(hand, kb, rt.solver.Schedule([], {}, kb), overlay)
        if side not in data['hands']:
            cache[side] = np.tile(hs.home, (data['frames'], 1))
            cache['vi_' + side] = np.zeros(5, dtype=int)
            continue
        th = fit_points.g.TorchHand(hs, device)
        points = rt.key_map(data, kb)(np.asarray(data['hands'][side]['frames']).reshape(-1, 27, 3))
        wrist = points[:, 24:26].mean(1)
        palm = palm_basis(points[:, 10] - wrist, points[:, 20] - points[:, 5])
        local = palm_basis(hand.t_joint[2, 0], hand.t_joint[4, 0] - hand.t_joint[1, 0])
        seed = np.tile(hs.home, (len(points), 1))
        seed[:, :3] = wrist
        seed[:, 3:6] = Rotation.from_matrix(palm @ local.T @ (hand.R_forearm @ hand.R_wrist).T).as_euler('YXZ')
        fa_v = wrist - points[:, 26]
        fa_yaw = np.arctan2(-fa_v[:, 0], np.maximum(1e-4, -fa_v[:, 2]))
        d_yaw = np.arctan2(np.sin(fa_yaw - seed[:, 3]), np.cos(fa_yaw - seed[:, 3]))
        seed[:, 3] = np.clip(fa_yaw, hs.lo[3], hs.hi[3])
        seed[:, 7] = np.clip(d_yaw, hs.lo[7], hs.hi[7])
        seed = np.clip(seed, hs.lo, hs.hi)
        fitted = np.empty_like(seed)
        for start in range(0, len(seed), 2048):
            end = min(len(seed), start + 2048)
            a, b = max(0, start - 30), min(len(seed), end + 30)
            x, err, _ = fit_points.fit(th, hs.lo, hs.hi, seed[a:b], points[a:b], device)
            fitted[start:end] = x[start-a:end-a]
            print(f'{side} {end}/{len(seed)} median tip errors (mm) {err.round(1)}', flush=True)
        assert np.isfinite(fitted).all()
        cache[side] = fitted
        cache['vi_' + side] = [np.argmin((tip @ hand.fk(hs.home)['R'][f, 2].T)[:, 1]) for f, tip in enumerate(hs.tips)]
    path = export.with_name(name + '.npz')
    np.savez(path, **cache)
    motion, report, _ = rt.retarget_file(export, init_cache=path, do_eval=False, anticipate=False, rig='v8')
    motion['metadata']['landmarkFit'] = dict(method='fit_points', iterations=fit_points.ITERS, pointsPerHand=27)
    import run
    run.write(name, report, motion)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('export', type=Path)
    parser.add_argument('name')
    args = parser.parse_args()
    bake(args.export, args.name)
