"""Redistribute fast airborne wrist travel within the available time between key contacts."""
import argparse
import json
from pathlib import Path
import runpy

import numpy as np
from scipy.ndimage import distance_transform_edt, gaussian_filter1d
from scipy.spatial.transform import Rotation

TRIAL = runpy.run_path(str(Path(__file__).with_name('trial-finger-anatomy.py')))
from motion import bake_changed_frames
OUT = TRIAL['SOLVER'] / 'runs-generator/out-hthesia'


def peaks(x, dt):
    v = np.diff(x, axis=0) / dt
    a = np.diff(v, axis=0) / dt
    return np.array([np.linalg.norm(v[:, :3], axis=1).max(), np.linalg.norm(a[:, :3], axis=1).max(),
                     np.abs(v[:, 3:]).max(), np.abs(a[:, 3:]).max()])


def smooth_travel(padded, dt):
    # Fixed contact frames on both sides supply the arrival/departure velocities.
    eye = np.eye(len(padded))
    d2 = np.diff(eye, n=2, axis=0) / (dt*60)**2
    d3 = np.diff(eye, n=3, axis=0) / (dt*60)**3
    penalty = 12*(d2.T@d2) + 20*(d3.T@d3)
    prior = padded[:, [0, 2]]
    delta = np.linalg.solve((eye+penalty)[2:-2, 2:-2], -(penalty@prior)[2:-2])
    trial = padded[2:-2].copy()
    trial[:, [0, 2]] += delta
    return trial


def penetration(pose, hs, other_spheres, other_r, kb, angles):
    _, _, pads, spheres = hs.geometry(pose)
    points = np.vstack((spheres, pads))
    radii = np.r_[hs.sph_r, np.zeros(len(pads))]
    keys = kb.near(np.min(points[:, 0] - radii), np.max(points[:, 0] + radii))
    key = kb.signed_distance(points, radii, keys, angles[keys]).min() if len(keys) else np.inf
    hand = np.linalg.norm(spheres[:, None] - other_spheres, axis=-1) - hs.sph_r[:, None] - other_r
    return np.maximum(0., -np.array([key, hand.min(), kb.body_distance(points, radii).min()]))


def calm_forearm(x, hs, peer, peer_spheres, kb, dt):
    """Use redundant wrist rotation to ease forearm shocks while holding the palm's world transform."""
    h = hs.h
    forearm = Rotation.from_euler('YXZ', x[:, 3:6]).as_matrix() @ h.R_forearm
    def axis_rot(axis, angles):
        return Rotation.from_rotvec(angles[:, None]*axis).as_matrix()
    flex = axis_rot(h.wrist_flex_axis, x[:, 6])
    root = forearm @ h.R_wrist
    palm = root @ flex @ axis_rot(h.wrist_dev_axis, x[:, 7])
    lever = -(forearm @ h.t_wrist)
    elbow = x[:, :3] + lever
    desired = gaussian_filter1d(elbow, .045/dt, axis=0, mode='nearest') - elbow
    axes = np.stack((root @ h.wrist_flex_axis, (root @ flex) @ h.wrist_dev_axis), axis=1)
    jac = np.cross(lever[:, None], axes).transpose(0, 2, 1)
    jt = jac.transpose(0, 2, 1)
    delta = np.linalg.solve(jt@jac + .035**2*np.eye(2), jt@desired[:, :, None])[:, :, 0]
    delta *= np.minimum(1., np.deg2rad(3.)/np.maximum(1e-12, np.linalg.norm(delta, axis=1)))[:, None]
    delta = np.clip(x[:, 6:8]+delta, hs.lo[6:8], hs.hi[6:8]) - x[:, 6:8]

    def rotations(weight):
        bends = x[:, 6:8] + weight[:, None]*delta
        local = h.R_wrist @ axis_rot(h.wrist_flex_axis, bends[:, 0]) @ axis_rot(h.wrist_dev_axis, bends[:, 1])
        rf = palm @ local.transpose(0, 2, 1)
        angles = Rotation.from_matrix(rf @ h.R_forearm.T).as_euler('YXZ')
        return bends, angles, rf

    _, angles, _ = rotations(np.ones(len(x)))
    unsafe = ((angles < hs.lo[3:6]-1e-7) | (angles > hs.hi[3:6]+1e-7)).any(1)
    # Keep the swept forearm completely in front of the case and all rotating keys.
    key_front = np.max((kb.rest_pos+kb.pivot)[:, 2] + np.linalg.norm(np.abs(kb.pivot[:, 1:]) + kb.half[:, 1:], axis=1))
    front = max(key_front, max(c[2]+size[2] for c, size in kb.body))
    arm = x[:, None, :3] + np.array([.25, .6, 1.])[None, :, None]*lever[:, None]
    # Both hands may turn, so reserve their full possible displacement.
    margin = np.sqrt(2)*np.deg2rad(3.)*(np.linalg.norm(h.t_wrist) + np.linalg.norm(peer.h.t_wrist)) + .001
    unsafe |= np.min(arm[:, :, 2] - hs.sph_r[-3:], axis=1) <= front + margin
    for a in range(0, len(x), 512):
        sl = slice(a, a+512)
        gap = np.linalg.norm(arm[sl, :, None] - peer_spheres[sl, None], axis=-1)
        unsafe[sl] |= (gap <= hs.sph_r[-3:, None] + peer.sph_r + margin).any((1, 2))
    unsafe[[0, -1]] = True
    w = np.clip((distance_transform_edt(~unsafe)-1)*dt/.1, 0., 1.)
    bends, angles, new_rot = rotations(w*w*(3-2*w))
    changed = np.linalg.norm(bends-x[:, 6:8], axis=1) > 1e-8
    def acceleration(p):
        return np.percentile(np.linalg.norm(np.diff(p, n=2, axis=0), axis=1)/dt**2, [95, 99, 100])
    before = acceleration(elbow)
    after = acceleration(x[:, :3] - new_rot@h.t_wrist)
    if not changed.any() or np.any(after > before+1e-8) or after[1] >= .98*before[1]:
        return None
    new_palm = new_rot @ h.R_wrist @ axis_rot(h.wrist_flex_axis, bends[:, 0]) @ axis_rot(h.wrist_dev_axis, bends[:, 1])
    assert np.allclose(new_palm, palm, atol=1e-10, rtol=0.)
    assert np.all(angles[changed] >= hs.lo[3:6]-1e-7) and np.all(angles[changed] <= hs.hi[3:6]+1e-7)
    x[changed, 3:6], x[changed, 6:8] = angles[changed], bends[changed]
    return dict(frames=int(changed.sum()), accelP95P99MaxMS2=[before.tolist(), after.tolist()])


def refine(m):
    kb = TRIAL['Keyboard']()
    hands, *_ = TRIAL['load_hands'](kb.layout, m['metadata']['rigRevision'].rsplit('-', 1)[1])
    sch = TRIAL['BakedSchedule'](m)
    overlay = TRIAL['load_overlay'](hands)
    solvers = {s: TRIAL['HandSolver'](h, kb, sch, overlay) for s, h in hands.items()}
    poses = {s: np.asarray(h['dofs']) for s, h in m['hands'].items()}
    stats = []
    dt = m['step']
    for side, x in poses.items():
        other = 'L' if side == 'R' else 'R'
        busy = np.zeros(len(x), dtype=bool)
        for c in m['contacts']:
            if c['hand'] == side:
                a = int(np.floor((c['phases']['press'][0]-m['t0'])/dt))
                b = int(np.ceil((c['phases']['release'][1]-m['t0'])/dt))
                busy[max(0, a):max(0, b+1)] = True
        edges = np.flatnonzero(np.diff(np.r_[False, ~busy, False])).reshape(-1, 2)
        for a, b in edges:
            if a < 2 or b >= len(x)-2 or not .10 <= (b-a)*dt <= 1.1:
                continue
            src = x[a:b]
            if np.linalg.norm(src[-1, :3]-src[0, :3]) < .012:
                continue
            trial = smooth_travel(x[a-2:b+2], dt)
            peaks_before = peaks(x[a-2:b+2], dt)
            peaks_after = peaks(np.vstack((x[a-2:a], trial, x[b:b+2])), dt)
            if (peaks_after[0] > peaks_before[0] + 1e-6 or peaks_after[1] > .95*peaks_before[1]
                    or np.linalg.norm(trial[:, :3]-src[:, :3], axis=1).max() < .0003):
                continue
            # Compare the same key and opposite-hand states at frames and midframes.
            for j in range(2*len(src)-1):
                i, frac = j//2, (j%2)*.5
                k = min(i+1, len(src)-1)
                local = lambda arr: (1-frac)*arr[i]+frac*arr[k]
                other_spheres = solvers[other].geometry(local(poses[other][a:b]))[3]
                angles = sch.angles(np.arange(88), sch.times[a+i] + frac*dt)
                args = (solvers[side], other_spheres, solvers[other].sph_r, kb, angles)
                if np.any(penetration(local(trial), *args) > penetration(local(src), *args) + .00015):
                    break
            else:
                x[a:b] = trial
                stats.append(dict(hand=side, start=sch.times[a], end=sch.times[b-1],
                                  peakSpeedMS=[peaks_before[0], peaks_after[0]],
                                  peakAccelMS2=[peaks_before[1], peaks_after[1]]))
        assert np.array_equal(np.asarray(m['hands'][side]['dofs'])[busy], x[busy])
    import torch
    from gpu_refine import TorchHand
    spheres = {}
    with torch.no_grad():
        for s, x in poses.items():
            th = TorchHand(solvers[s], 'cpu')
            spheres[s] = np.concatenate([th.geometry(torch.as_tensor(batch, dtype=torch.float32))[0].numpy()
                                         for batch in np.array_split(x, max(1, int(np.ceil(len(x)/500))))])
    arms = {}
    for s, x in poses.items():
        peer = 'R' if s == 'L' else 'L'
        result = calm_forearm(x, solvers[s], solvers[peer], spheres[peer], kb, dt)
        if result:
            arms[s] = result
    return poses, stats, arms, hands, solvers, sch, kb


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source')
    parser.add_argument('--out', help='Write the refined take. Omit to measure only.')
    args = parser.parse_args()
    if any(Path(s).name != s or not s for s in (args.source, args.out or args.source)) or args.source == args.out:
        parser.error('Choose distinct fixture names')
    m = json.loads((OUT/(args.source+'.motion.json')).read_bytes())
    poses, stats, arms, hands, solvers, sch, kb = refine(m)
    print(json.dumps(dict(intervals=stats, forearms=arms)), flush=True)
    if args.out:
        bake_changed_frames(m, poses, hands)
        m['metadata']['airborneTravel'] = dict(source=args.source, intervals=stats, forearms=arms)
        report = TRIAL['audit'](m, poses, solvers, sch, kb, run_mesh=False)
        TRIAL['run'].OUT = OUT
        TRIAL['run'].write(args.out, dict(preview=True, previewLabel='Natural · airborne travel', anatomy=report), m)
