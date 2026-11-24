"""Measures for the three things the user saw on 2026-11-23, on any motion in runs-generator/out-hthesia:

  python tasks/technique-measure.py NAME [NAME ...]

  octave    thumb and little finger down, 2-3-4 idle: index-to-ring distance and how far the middle finger sits from
            the middle of the octave (mm) ("the hand opens like a fan on octaves")
  spread    idle hand width: thumb-to-little and index-to-little pad distance (mm) while the whole hand presses nothing,
            and the same for a finger that is idle while others play ("fingers stay spread all the time")
  groove    share of idle-finger frames whose pad sits below the black-key tops inside the black-key zone (the pad is down
            in the gap between black keys, where a sideways hand move must lift it out: the "warp")
  warp      idle pads moving faster than 600 mm/s up or down (count of frames per minute) and their 99th percentile speed
  weight    wrist height just after a strike against the hand's median height (mm), loudest vs softest third
  skim      fingertip 2-5 moving sideways (>100 mm/s) over a black key, inside the black-key zone, lower than 3 mm
            above its top: frames per minute ("the finger slides across the black key")
  idle bend idle fingers 2-5: median knuckle + middle-joint bend (deg) and share of idle frames with the knuckle bent
            under 5 deg ("idle fingers stick out straight"; pressing knuckles bend 11-23 deg)
  arc       wrist moves along the keys (ruler/leaps.py): median rise above the straight line per 100 mm travelled, time
Prints one table and writes tasks/technique-measure.json (merged by name).
"""
import json
import os
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SOLVER = ROOT / 'handoff-bundle/hand-solver'
sys.path.insert(0, str(SOLVER)); sys.path.insert(0, str(SOLVER / 'ruler'))


def pads_world(m):
    """-> {side: (nf,5,3) pad centres in mm, (nf,3) wrist in mm}"""
    import torch
    import gpu_refine as g
    import solver
    from calibrate import load_overlay
    from keyboard import Keyboard
    from rig import load_hands
    kb = Keyboard()
    hands, *_ = load_hands(kb.layout)
    overlay = load_overlay(hands)
    sch = solver.Schedule([], {}, kb)
    out = {}
    for s in 'LR':
        D = torch.as_tensor(np.array(m['hands'][s]['dofs']), dtype=torch.float32)
        th = g.TorchHand(solver.HandSolver(hands[s], kb, sch, overlay), torch.device('cpu'))
        with torch.no_grad():
            _, _, _, pw, _, _ = th.fk(D)
            _, tips, _ = th.geometry(D)
        tp = tips.numpy() * 1000
        valid = np.abs(tp).sum(-1) > 0
        pad = np.nanmean(np.where(valid[..., None], tp, np.nan), axis=2)
        low = np.nanmin(np.where(valid, tp[..., 1], np.nan), axis=2)          # lowest skin point of each fingertip
        out[s] = (pad, low, pw.numpy() * 1000)
    return out, kb


def busy_mask(m, nf, times):
    """(side -> (nf,5) bool): the finger approaches, holds or releases a key."""
    busy = {s: np.zeros((nf, 5), bool) for s in 'LR'}
    for c in m['contacts']:
        p = c['phases']
        a, b = times.searchsorted([p['approach'][0], p['release'][1]])
        busy[c['hand']][a:b, c['finger'] - 1] = True
    return busy


def measure(name):
    import leaps
    m = json.loads((SOLVER / 'runs-generator/out-hthesia' / f'{name}.motion.json').read_bytes())
    nf, dt = m['frameCount'], m['step']
    times = m['t0'] + np.arange(nf) * dt
    P, kb = pads_world(m)
    busy = busy_mask(m, nf, times)
    blk = ~kb.white
    top = (kb.rest_pos[:, 1] + kb.half[:, 1]) * 1000
    white_top, black_top = np.median(top[~blk]), np.median(top[blk])
    bz0 = np.median((kb.rest_pos[blk, 2] - kb.half[blk, 2]) * 1000); bz1 = np.median((kb.rest_pos[blk, 2] + kb.half[blk, 2]) * 1000)
    res = {'spreadIdleHand15': [], 'spreadIdleHand25': [], 'groove': [0, 0], 'warpFrames': 0, 'idleSpeed': [], 'innerSpreadOct': [], 'innerToMid': [], 'skim': 0, 'idleFlex': [], 'idlePip': []}
    bx = kb.rest_pos[blk, 0] * 1000; bhx = kb.half[blk, 0] * 1000
    for s in 'LR':
        pad, low, wrist = P[s]
        dof = np.degrees(np.array(m['hands'][s]['dofs']))
        whole_idle = ~busy[s].any(1)
        if whole_idle.any():
            res['spreadIdleHand15'] += list(np.linalg.norm(pad[whole_idle, 0] - pad[whole_idle, 4], axis=-1))
            res['spreadIdleHand25'] += list(np.linalg.norm(pad[whole_idle, 1] - pad[whole_idle, 4], axis=-1))
        octv = busy[s][:, 0] & busy[s][:, 4] & ~busy[s][:, 1:4].any(1)   # thumb + little down, 2-3-4 idle (octaves)
        if octv.any():
            res['innerSpreadOct'] += list(np.abs(pad[octv, 1, 0] - pad[octv, 3, 0]))
            res['innerToMid'] += list(np.abs(pad[octv, 2, 0] - 0.5 * (pad[octv, 0, 0] + pad[octv, 4, 0])))
        for f in range(1, 5):                                   # fingers 2-5 (the thumb lies lower by nature)
            idle = ~busy[s][:, f]
            z, y = pad[:, f, 2], low[:, f]
            in_zone = idle & (z >= bz0) & (z <= bz1)
            res['groove'][0] += int((in_zone & (y < black_top - 1.0) & (y > white_top - 3.0)).sum())
            res['groove'][1] += int(idle.sum())
            vy = np.abs(np.gradient(pad[:, f, 1]) / dt)
            res['idleSpeed'] += list(vy[idle])
            res['warpFrames'] += int((idle & (vy > 600)).sum())
            res['idleFlex'] += list((dof[:, 13 + 3 * f] + dof[:, 14 + 3 * f])[idle])
            res['idlePip'] += list(dof[:, 13 + 3 * f][idle])   # knuckle (MCP)
            x = pad[:, f, 0]; vx = np.abs(np.gradient(x) / dt)
            over = (np.abs(x[:, None] - bx[None]) <= bhx[None]).any(1)
            res['skim'] += int(((vx > 100) & over & (z >= bz0) & (z <= bz1) & (y < black_top + 3.0)).sum())
    # weight: how far the wrist sinks into a strike (lowest point from press start to 0.08 s into the hold, against its
    # height 0.12 s before), loud strikes (velocity >= 0.7) against soft ones (<= 0.45); one row per strike group
    vel = {str(n['id']): float(n.get('velocity', 0.7)) for n in m['notes']}
    dips = {'loud': [], 'soft': []}
    rows_v = []
    for s in 'LR':
        wy = np.array(m['hands'][s]['dofs'])[:, 1] * 1000
        seen = set()
        for c in m['contacts']:
            if c['hand'] != s:
                continue
            h0 = round(c['phases']['hold'][0], 2)
            if h0 in seen:
                continue
            seen.add(h0)
            v = vel.get(str(c['noteId']), 0.7)
            i0, i1 = times.searchsorted([h0, h0 + 0.15])
            if i1 <= i0:
                continue
            # lowest wrist height in the 0.15 s after the key goes down, against this hand's median height (measuring
            # against 0.12 s before the press mixed in the preparatory lift and hid the sink, 2026-11-23)
            rows_v.append((v, float(wy[i0:i1].min() - np.median(wy))))
    if rows_v:   # loudest third against softest third of this take (absolute thresholds left some songs with none)
        vs = np.array([v for v, _ in rows_v]); lo, hi = np.percentile(vs, [33, 67])
        if hi > lo:
            dips['loud'] = [d for v, d in rows_v if v >= hi]; dips['soft'] = [d for v, d in rows_v if v <= lo]
    lp = leaps.ours(name)
    q = lambda v, p: round(float(np.percentile(v, p)), 1) if len(v) else None
    return {
        'spreadIdleHand15': q(res['spreadIdleHand15'], 50), 'spreadIdleHand25': q(res['spreadIdleHand25'], 50),
        'octInner24': q(res['innerSpreadOct'], 50), 'octFinger3OffMid': q(res['innerToMid'], 50),
        'groovePct': round(100 * res['groove'][0] / max(1, res['groove'][1]), 1),
        'warpPerMin': round(res['warpFrames'] / (nf * dt / 60), 1), 'skimPerMin': round(res['skim'] / (nf * dt / 60), 1), 'idleFlexDeg': q(res['idleFlex'], 50),
        'idleStraightPct': round(100 * float(np.mean(np.array(res['idlePip']) < 5.0)), 1) if res['idlePip'] else None, 'idleSpeedP99': q(res['idleSpeed'], 99),
        'arcPer100mm': lp.get('arc_per_100mm', [None] * 3)[1], 'travelS': lp.get('time_s', [None] * 3)[1],
        'moves': lp.get('moves'),
        'peakSpeed': lp.get('peak_speed_mm_s', [None] * 3)[1],
        'dipLoudMm': q(dips['loud'], 50), 'dipSoftMm': q(dips['soft'], 50),
    }


if __name__ == '__main__':
    path = ROOT / 'tasks/technique-measure.json'
    allr = json.loads(path.read_text()) if path.exists() else {}
    keys = ['spreadIdleHand15', 'spreadIdleHand25', 'octInner24', 'octFinger3OffMid', 'groovePct', 'warpPerMin', 'skimPerMin', 'idleFlexDeg', 'idleStraightPct', 'idleSpeedP99', 'arcPer100mm', 'travelS', 'peakSpeed', 'dipLoudMm', 'dipSoftMm']
    print(f'{"motion":34s}' + ''.join(f'{k[:12]:>13s}' for k in keys))
    for nm in sys.argv[1:]:
        r = measure(nm); allr[nm] = r
        print(f'{nm[-34:]:34s}' + ''.join(f'{str(r.get(k)):>13s}' for k in keys), flush=True)
    path.write_text(json.dumps(allr, indent=1))
