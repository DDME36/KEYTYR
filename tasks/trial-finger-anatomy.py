"""Compare the directional finger rule on the same baked notes, key motion and assigned fingers."""
import argparse
import json
import os
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SOLVER = ROOT/'handoff-bundle/hand-solver'
sys.path.insert(0, str(SOLVER))
from prepare_baked import BakedSchedule, Keyboard, HandSolver, load_hands, load_overlay, _bake_chunk
import run
from metrics import mesh_check
from fingering import plan_baked_fingering, plan_fingering
import solver


def window(m, start, end):
    dt = m['step']
    a, b = [round((t-m['t0'])/dt) for t in (start,end)]
    if not 0 <= a < b < m['frameCount']:
        raise ValueError('Requested window outside performance')
    m.update(t0=m['t0']+a*dt,frameCount=b-a+1)
    m['keys']['anglesRad'] = m['keys']['anglesRad'][a:b+1]
    for h in m['hands'].values():
        for field in ('localRotations','dofs','forearmTranslationM'):
            h[field] = h[field][a:b+1]
    m['contacts'] = [c for c in m['contacts'] if c['phases']['release'][1]>=start and c['phases']['approach'][0]<=end]
    ids = {c['noteId'] for c in m['contacts']}
    m['assignments'] = {k:v for k,v in m['assignments'].items() if k in ids}
    m['notes'] = [n for n in m['notes'] if n['id'] in ids]
    for h in m['hands'].values():
        anchors=h['solveInfo']['anchors']
        h['solveInfo']['anchors']={k:v for k,v in anchors.items() if k in ids}
    return m


def audit(m, poses, hs, sch, kb, run_mesh=True):
    angles, pressed, gaps, slip = [], [], {}, []
    ready_offset, wrist_accel, finger_accel = [], [], []
    finger_pen = 0.
    worst_hold = None
    hold_peaks = {}
    holds_without_sample = []
    for side, solver in hs.items():
        anchors = {}
        dt=m['step']
        accel=np.diff(poses[side],n=2,axis=0)/dt**2
        wrist_accel.extend(np.linalg.norm(accel[:,:3],axis=-1))
        finger_accel.extend(np.abs(np.rad2deg(accel[:,13:28])).ravel())
        held_by_frame=[[] for _ in sch.times]
        for f in range(5):
            last_end=-np.inf
            for e in sch.finger[side][f+1]:
                # Each physical hold must be measured even when two notes claim the same finger.
                begin=sch.times.searchsorted(e['on'])
                end=sch.times.searchsorted(e['off'],side='right')
                for j in range(begin,end):
                    held_by_frame[j].append((f,e))
                if begin==end and e['off']>=sch.times[0] and e['on']<=sch.times[-1]:
                    holds_without_sample.append(e['id'])
                j=round((e['touch']-.05-m['t0'])/dt)
                if 0<=j<len(sch.times) and sch.times[j]>=last_end and e['touch']<=sch.times[-1]:
                    fk=solver.h.fk(poses[side][j])
                    pad=fk['p'][f,2]+solver.tips[f]@fk['R'][f,2].T
                    ready_offset.append(abs(pad[:,0].mean()-kb.rest_pos[e['key'],0])*1000)
                last_end=max(last_end,e['end'])
        use_gpu = len(sch.times) >= 64 and os.environ.get('AUDIT_CPU') != '1'
        if use_gpu:
            try:
                import torch
                use_gpu = torch.cuda.is_available()
            except ImportError:
                use_gpu = False
        curl_all = None
        if use_gpu:
            import gpu_refine as g
            dev = torch.device('cuda')
            th = g.TorchHand(solver, dev)
            with torch.no_grad():
                sph, _, _, ext = th.geometry(torch.as_tensor(poses[side], dtype=torch.float32, device=dev), extra=True, need_tips=False, need_tip_c=False)
                R2, palm_axis = ext[1], ext[2]
                curl_all = g.distal_curl_deg(R2[:, 1:, :, 1], palm_axis).cpu().numpy()
                for a, b in solver.ff_idx:
                    a_t = torch.as_tensor(a, dtype=torch.long, device=dev)
                    b_t = torch.as_tensor(b, dtype=torch.long, device=dev)
                    gap = (sph[:, a_t, None] - sph[:, None, b_t]).norm(dim=-1) - th.r[a_t][None, :, None] - th.r[b_t][None, None, :]
                    finger_pen = max(finger_pen, float(-gap.min().item() * 1000))
            angles.extend(curl_all.ravel().tolist())
        for i,(t,x) in enumerate(zip(sch.times,poses[side])):
            if use_gpu:
                if not held_by_frame[i]:
                    continue
                fk = solver.h.fk(x)
                curl = curl_all[i]
            else:
                fk,_,_,spheres = solver.geometry(x)
                forward = fk['p'][2,0]-x[:3]
                forward[1]=0
                forward/=np.linalg.norm(forward)
                distal=fk['R'][1:,2,:,1]
                curl=np.degrees(np.arctan2(np.maximum(.001,-distal[:,1]),distal@forward))
                angles.extend(curl)
                for a,b in solver.ff_idx:
                    gap=np.linalg.norm(spheres[a,None]-spheres[b],axis=-1)-solver.sph_r[a,None]-solver.sph_r[b]
                    finger_pen=max(finger_pen,-gap.min()*1000)
            for f,e in held_by_frame[i]:
                if f: pressed.append(curl[f-1])
                k=e['key']
                r,o=kb.frame(k,sch.key_angle(k,t))
                cloud=(fk['p'][f,2]+solver.tips[f]@fk['R'][f,2].T-o)@r
                if e['id'] not in anchors:
                    v=int(cloud[:,1].argmin())
                    anchors[e['id']]=(v,cloud[v].copy())
                    m['hands'][side]['solveInfo']['anchors'][e['id']]=[v,cloud[v].tolist()]
                    gaps[e['id']]=1000*min(np.linalg.norm(cloud-np.clip(cloud,lo[k],hi[k]),axis=1).min() for lo,hi in ((kb.region_lo,kb.region_hi),(kb.region2_lo,kb.region2_hi)))
                v,first=anchors[e['id']]
                travel=1000*np.linalg.norm((cloud[v]-first)[[0,2]])
                hold_peaks[e['id']]=max(hold_peaks.get(e['id'],0.),travel)
                slip.append(travel)
                if worst_hold is None or travel>worst_hold['mm']:
                    worst_hold=dict(note=e['id'],hand=side,finger=f+1,pitch=k+21,time=t,mm=travel)
    mesh=mesh_check(dict(m,_dofs=poses),dict(schedule=sch,kb=kb,hands={s:h.h for s,h in hs.items()}),None,1/120) if run_mesh else None
    return dict(worstHold=worst_hold,holdPeakByNoteMm=hold_peaks,wristAccelP95MS2=float(np.percentile(wrist_accel,95)),fingerAccelP95DegS2=float(np.percentile(finger_accel,95)),
                readyOffsetMedianMm=float(np.median(ready_offset)) if ready_offset else None,readySamples=len(ready_offset),
                heldAngleP95Deg=float(np.percentile(pressed,95)) if pressed else None,backwardHeldPercent=100*np.mean(np.array(pressed)>90) if pressed else None,
                allAngleP95Deg=float(np.percentile(angles,95)),strikeGapMm=max(gaps.values(),default=None),strikeGapByNoteMm=gaps,
                holdsWithoutSample=holds_without_sample,holdSlipMm=max(slip,default=None),
                fingerProxyOverlapMm=finger_pen,
                externalKeyMm=mesh['collision']['depthMm'] if mesh else None,
                ownKeyMm=mesh['contactCompression']['depthMm'] if mesh else None,
                caseMm=mesh['case']['depthMm'] if mesh else None)


def plan_conflict_fingers(source):
    """Re-plan overlapping, teleport-rapid, or biomechanically overstretched fingerings."""
    by_slot = {}
    for c in source['contacts']:
        by_slot.setdefault((c['hand'], c['finger']), []).append(c)
    flagged = set()
    keep_comfortable_5ths = set()
    flagged_spans = []
    for (hand, _), group in by_slot.items():
        group.sort(key=lambda c: c['phases']['press'][0])
        for prev, cur in zip(group, group[1:]):
            p_prev, p_cur = prev['phases'], cur['phases']
            overlap = p_prev['hold'][1] > p_cur['press'][0] - 0.005
            teleport = (
                prev['keyId'] != cur['keyId']
                and abs(int(cur['keyId'][3:]) - int(prev['keyId'][3:])) >= 3
                and p_cur['press'][0] - p_prev['hold'][1] < 0.055
            )
            if overlap or teleport:
                flagged.update((prev['noteId'], cur['noteId']))
                flagged_spans.append((hand, min(p_prev['press'][0], p_cur['press'][0]) - 0.40, max(p_prev['hold'][1], p_cur['hold'][1]) + 0.40))
    MAX_PAIR_ST = {
        (1, 2): 7, (1, 3): 10, (1, 4): 12, (1, 5): 14,
        (2, 3): 5, (2, 4): 8, (2, 5): 11,
        (3, 4): 4, (3, 5): 7,
        (4, 5): 5,
    }
    for hand in ('L', 'R'):
        m_dir = -1 if hand == 'L' else 1
        cs = sorted([c for c in source['contacts'] if c['hand'] == hand], key=lambda x: x['phases']['press'][0])
        for i, a_c in enumerate(cs):
            for b_c in cs[i + 1:]:
                if b_c['phases']['press'][0] >= a_c['phases']['hold'][1] - 0.005:
                    break
                if a_c['keyId'] == b_c['keyId']:
                    continue
                if (b_c['finger'] - a_c['finger']) * m_dir * (int(b_c['keyId'][3:]) - int(a_c['keyId'][3:])) < 0:
                    flagged.update((a_c['noteId'], b_c['noteId']))
                    flagged_spans.append((hand, min(a_c['phases']['press'][0], b_c['phases']['press'][0]) - 0.50, max(a_c['phases']['hold'][1], b_c['phases']['hold'][1]) + 0.50))
        for i, (prev, cur) in enumerate(zip(cs, cs[1:])):
            gap = cur['phases']['press'][0] - prev['phases']['hold'][1]
            gap_on = cur['phases']['hold'][0] - prev['phases']['hold'][0]
            dk_step = abs(int(cur['keyId'][3:]) - int(prev['keyId'][3:]))
            if gap_on < 0.45 and {prev['finger'], cur['finger']} == {1, 2} and dk_step >= 8:
                hi_hp = max(m_dir * int(prev['keyId'][3:]), m_dir * int(cur['keyId'][3:]))
                has_anchor = any(
                    abs(o['phases']['hold'][0] - prev['phases']['hold'][0]) <= 0.45
                    and m_dir * int(o['keyId'][3:]) > hi_hp + 2
                    for o in cs[max(0, i - 3):min(len(cs), i + 4)]
                )
                if not has_anchor:
                    flagged.update((prev['noteId'], cur['noteId']))
                    flagged_spans.append((hand, min(prev['phases']['press'][0], cur['phases']['press'][0]) - 0.50, max(prev['phases']['hold'][1], cur['phases']['hold'][1]) + 0.50))
            if prev['finger'] == cur['finger'] != 1 and dk_step >= 3 and gap_on < 0.32:
                flagged.update((prev['noteId'], cur['noteId']))
                flagged_spans.append((hand, min(prev['phases']['press'][0], cur['phases']['press'][0]) - 0.45, max(prev['phases']['hold'][1], cur['phases']['hold'][1]) + 0.45))
            if prev['keyId'] == cur['keyId'] and prev['finger'] != cur['finger'] and ((abs(cur['finger'] - prev['finger']) >= 3 and gap < 0.30) or (gap_on >= 0.14 and gap < 0.40)):
                flagged.update((prev['noteId'], cur['noteId']))
                flagged_spans.append((hand, min(prev['phases']['press'][0], cur['phases']['press'][0]) - 0.55, max(prev['phases']['hold'][1], cur['phases']['hold'][1]) + 0.55))
            if gap < 0.30 and prev['finger'] != cur['finger']:
                df = cur['finger'] - prev['finger']
                dp = m_dir * (int(cur['keyId'][3:]) - int(prev['keyId'][3:]))
                if dp * df < 0 and (1 not in (prev['finger'], cur['finger']) or abs(dp) >= 5 or (prev['finger'] == 5 and cur['finger'] == 1) or (prev['finger'] == 1 and cur['finger'] == 5)):
                    flagged.update((prev['noteId'], cur['noteId']))
                    flagged_spans.append((hand, min(prev['phases']['press'][0], cur['phases']['press'][0]) - 0.55, max(prev['phases']['hold'][1], cur['phases']['hold'][1]) + 0.55))
            if gap < 0.09 and prev['finger'] != cur['finger']:
                a, b = min(prev['finger'], cur['finger']), max(prev['finger'], cur['finger'])
                dk = abs(int(cur['keyId'][3:]) - int(prev['keyId'][3:]))
                if dk > MAX_PAIR_ST[(a, b)]:
                    flagged.update((prev['noteId'], cur['noteId']))
                    flagged_spans.append((hand, min(prev['phases']['press'][0], cur['phases']['press'][0]) - 0.40, max(prev['phases']['hold'][1], cur['phases']['hold'][1]) + 0.40))
                df = cur['finger'] - prev['finger']
                dp = m_dir * (int(cur['keyId'][3:]) - int(prev['keyId'][3:]))
                if abs(df) >= 3 and dp * df > 0 and abs(dp) < abs(df):
                    flagged.update((prev['noteId'], cur['noteId']))
                    flagged_spans.append((hand, min(prev['phases']['press'][0], cur['phases']['press'][0]) - 0.45, max(prev['phases']['hold'][1], cur['phases']['hold'][1]) + 0.45))
        ordered = sorted([c for c in source['contacts'] if c['hand'] == hand], key=lambda x: (x['phases']['hold'][0], m_dir * int(x['keyId'][3:])))
        clusters = []
        for c in ordered:
            if clusters and abs(c['phases']['hold'][0] - clusters[-1][0]['phases']['hold'][0]) < 0.035:
                clusters[-1].append(c)
            else:
                clusters.append([c])
        for g in clusters:
            if len(g) == 2:
                g.sort(key=lambda c: m_dir * int(c['keyId'][3:]))
                span = abs(int(g[1]['keyId'][3:]) - int(g[0]['keyId'][3:]))
                fs = (g[0]['finger'], g[1]['finger'])
                if span == 7 and fs == (2, 5):
                    keep_comfortable_5ths.update((g[0]['noteId'], g[1]['noteId']))
                awkward_dyad = (span >= 8 and fs != (1, 5)) or (span == 7 and fs not in ((1, 5), (1, 4), (2, 5)))
                if awkward_dyad:
                    flagged.update((g[0]['noteId'], g[1]['noteId']))
                    flagged_spans.append((hand, min(g[0]['phases']['press'][0], g[1]['phases']['press'][0]) - 0.55, max(g[0]['phases']['hold'][1], g[1]['phases']['hold'][1]) + 0.55))
    by_id = {c['noteId']: c for c in source['contacts']}
    unlocked = set(flagged)
    for c in source['contacts']:
        if c['noteId'] in keep_comfortable_5ths and c['noteId'] not in flagged:
            continue
        a0, a1 = c['phases']['press'][0], c['phases']['hold'][1]
        if any(h == c['hand'] and a1 >= s0 and a0 <= s1 for h, s0, s1 in flagged_spans):
            unlocked.add(c['noteId'])

    for _pass in range(2):
        notes = []
        for n in source['notes']:
            c = by_id[n['id']]
            start = max(0., c['phases']['press'][0])
            phys = dict(n, on=start, off=max(start + 1e-6, c['phases']['hold'][1]), lockedHand=c['hand'])
            if n['id'] not in unlocked or source['assignments'][n['id']].get('status') == 'locked':
                phys['lockedFinger'] = c['finger']
            notes.append(phys)
        plan = plan_fingering(notes, hold_tolerance=0.)
        if not plan['warnings']:
            break
        warn_ids = {w.split(':', 1)[0].strip() for w in plan['warnings'] if ':' in w}
        for wid in warn_ids:
            if wid in by_id:
                wc = by_id[wid]
                w0, w1 = wc['phases']['press'][0] - 0.50, wc['phases']['hold'][1] + 0.50
                for c in source['contacts']:
                    if c['hand'] == wc['hand'] and c['phases']['hold'][1] >= w0 and c['phases']['press'][0] <= w1:
                        unlocked.add(c['noteId'])

    if plan['warnings'] or any(a['finger'] not in range(1, 6) for a in plan['assignments'].values()):
        raise ValueError(f"Unresolved conflict-finger plan: {plan['warnings'][:5]}")
    changes = {k: [source['assignments'][k]['finger'], a['finger']] for k, a in plan['assignments'].items()
               if source['assignments'][k]['finger'] != a['finger']}
    slots = {}
    for c in sorted(source['contacts'], key=lambda x: x['phases']['press'][0]):
        nid = c['noteId']
        slot = (c['hand'], plan['assignments'][nid]['finger'])
        prev_end = slots.get(slot, -np.inf)
        if prev_end > c['phases']['press'][0] + 1e-6:
            raise ValueError(f"Remaining physical overlap on {slot} at {nid}")
        slots[slot] = max(prev_end, c['phases']['hold'][1])
    return plan, changes


def articulate_motion_contacts(motion, kb=None, rebuild_keys=True):
    """Shorten overly tight key/finger releases cleanly and rebuild keys.anglesRad without touching audio."""
    by_key = {}
    for c in motion['contacts']:
        by_key.setdefault(c['keyId'], []).append(c)
    for group in by_key.values():
        group.sort(key=lambda c: c['phases']['hold'][0])
        for prev, nxt in zip(group, group[1:]):
            p_on, p_off = prev['phases']['hold']
            n_on = nxt['phases']['hold'][0]
            if -0.05 <= n_on - p_off < 0.130 and n_on - p_on > 0.065:
                new_off = min(p_off, max(p_on + 0.04, n_on - 0.115))
                gap = n_on - new_off
                if gap >= 0.095:
                    rel_end = min(new_off + 0.030, n_on - 0.075)
                    press0 = max(rel_end + 0.035, n_on - 0.040)
                else:
                    rel_end = new_off + 0.30 * gap
                    press0 = n_on - 0.30 * gap
                press0 = min(press0, n_on - 0.005)
                rel_end = max(new_off + 0.005, min(rel_end, press0 - 0.005))
                prev['phases']['hold'][1] = round(new_off, 6)
                prev['phases']['release'] = [round(new_off, 6), round(rel_end, 6)]
                nxt['phases']['press'] = [round(press0, 6), round(n_on, 6)]
                nxt['phases']['approach'] = [round(press0 - 0.12, 6), round(press0, 6)]

    by_slot = {}
    for c in motion['contacts']:
        by_slot.setdefault((c['hand'], c['finger']), []).append(c)
    for group in by_slot.values():
        group.sort(key=lambda c: c['phases']['hold'][0])
        for prev, nxt in zip(group, group[1:]):
            if prev['keyId'] == nxt['keyId']:
                continue
            p_on, p_off = prev['phases']['hold']
            n_press0 = nxt['phases']['press'][0]
            dk = abs(int(nxt['keyId'][3:]) - int(prev['keyId'][3:]))
            want_gap = 0.115 if dk >= 4 else 0.075
            if p_off <= nxt['phases']['hold'][0] + 0.005 and n_press0 - p_off < want_gap and n_press0 - p_on > 0.055:
                new_off = max(p_on + 0.045, n_press0 - want_gap)
                if new_off < p_off:
                    rel_end = min(prev['phases']['release'][1], max(new_off + 0.020, n_press0 - 0.040))
                    rel_end = max(new_off + 0.005, min(rel_end, n_press0 - 0.008))
                    prev['phases']['hold'][1] = round(new_off, 6)
                    prev['phases']['release'] = [round(new_off, 6), round(rel_end, 6)]

    for hand in ('L', 'R'):
        hcs = sorted([c for c in motion['contacts'] if c['hand'] == hand], key=lambda x: x['phases']['hold'][0])
        hgroups = []
        for c in hcs:
            if hgroups and abs(c['phases']['hold'][0] - hgroups[-1][0]['phases']['hold'][0]) < 0.035:
                hgroups[-1].append(c)
            else:
                hgroups.append([c])
        for g_prev, g_nxt in zip(hgroups, hgroups[1:]):
            if len(g_prev) < 2 or len(g_nxt) < 2:
                continue
            nxt_on = min(c['phases']['hold'][0] for c in g_nxt)
            nxt_press0 = min(c['phases']['press'][0] for c in g_nxt)
            prev_k = np.mean([int(c['keyId'][3:]) for c in g_prev])
            nxt_k = np.mean([int(c['keyId'][3:]) for c in g_nxt])
            want_ch = 0.105 if abs(nxt_k - prev_k) >= 2.0 else 0.075
            for prev in g_prev:
                p_on, p_off = prev['phases']['hold']
                if p_off <= nxt_on + 0.005 and nxt_press0 - p_off < want_ch and nxt_press0 - p_on > 0.055:
                    new_off = max(p_on + 0.045, nxt_press0 - want_ch)
                    if new_off < p_off:
                        rel_end = max(new_off + 0.005, min(prev['phases']['release'][1], max(new_off + 0.025, nxt_press0 - 0.045), nxt_press0 - 0.008))
                        prev['phases']['hold'][1] = round(new_off, 6)
                        prev['phases']['release'] = [round(new_off, 6), round(rel_end, 6)]

    if rebuild_keys:
        OFF = (0.0, 2.0, 4.0, 5.5, 7.0)
        ARP_SPAN = {12: 7, 13: 9, 14: 10, 15: 12, 23: 5, 24: 7, 25: 9, 34: 4, 35: 6, 45: 4}
        for hand in ('L', 'R'):
            m_dir = -1.0 if hand == 'L' else 1.0
            hcs = sorted([c for c in motion['contacts'] if c['hand'] == hand], key=lambda x: x['phases']['hold'][0])
            hgroups = []
            for c in hcs:
                if hgroups and abs(c['phases']['hold'][0] - hgroups[-1][0]['phases']['hold'][0]) < 0.035:
                    hgroups[-1].append(c)
                else:
                    hgroups.append([c])
            g_pos = [float(np.mean([int(c['keyId'][3:]) - m_dir * OFF[c['finger'] - 1] for c in g])) for g in hgroups]
            note_gpos = {c['noteId']: gp for g, gp in zip(hgroups, g_pos) for c in g}
            note_glen = {c['noteId']: len(g) for g in hgroups for c in g}
            for gi in range(1, len(hgroups)):
                g_nxt = hgroups[gi]
                nxt_on = min(c['phases']['hold'][0] for c in g_nxt)
                nxt_press0 = min(c['phases']['press'][0] for c in g_nxt)
                pos_nxt = g_pos[gi]
                for prev in hcs:
                    p_on, p_off = prev['phases']['hold']
                    if p_on >= nxt_on - 0.085:
                        break
                    if not (nxt_press0 - 0.28 <= p_off <= nxt_on + 0.015):
                        continue
                    shift_mm = abs(pos_nxt - note_gpos[prev['noteId']]) * 13.8
                    if shift_mm < 90.0:
                        continue
                    if note_glen[prev['noteId']] == 1 and len(g_nxt) == 1 and prev['finger'] != g_nxt[0]['finger']:
                        f1, f2 = prev['finger'], g_nxt[0]['finger']
                        if abs(int(g_nxt[0]['keyId'][3:]) - int(prev['keyId'][3:])) <= ARP_SPAN[min(f1, f2) * 10 + max(f1, f2)]:
                            continue
                    want_air = min(0.240, max(0.085, shift_mm / 750.0))
                    want_gap = want_air + 0.025
                    min_hold = 0.060 if shift_mm >= 140.0 else 0.075
                    if nxt_press0 - p_off < want_gap and nxt_press0 - p_on > min_hold + 0.025:
                        new_off = max(p_on + min_hold, nxt_press0 - want_gap)
                        if new_off < p_off:
                            rel_end = max(new_off + 0.008, min(prev['phases']['release'][1], new_off + 0.025, nxt_press0 - 0.012))
                            prev['phases']['hold'][1] = round(new_off, 6)
                            prev['phases']['release'] = [round(new_off, 6), round(rel_end, 6)]

    if rebuild_keys and kb is not None:
        times = motion['t0'] + motion['step'] * np.arange(motion['frameCount'])
        cols = {kid: i for i, kid in enumerate(motion['keys']['ids'])}
        angles = np.zeros((motion['frameCount'], len(cols)), float)
        for c in motion['contacts']:
            col = cols.get(c['keyId'])
            if col is None:
                continue
            ki = kb.index(int(c['keyId'][3:]))
            amp = kb.max_angle[ki]
            touch, on_t = c['phases']['press']
            off_t, end_t = c['phases']['hold'][1], c['phases']['release'][1]
            a, b = np.searchsorted(times, [touch, end_t], side='left')
            b = min(motion['frameCount'], b + 1)
            if b <= a:
                continue
            ts = times[a:b]
            v = np.ones(len(ts), float)
            m_down = ts < on_t
            if m_down.any():
                v[m_down] = solver.smoothstep((ts[m_down] - touch) / max(on_t - touch, 1e-6))
            m_up = ts > off_t
            if m_up.any():
                v[m_up] = 1.0 - solver.smoothstep((ts[m_up] - off_t) / max(end_t - off_t, 1e-6))
            angles[a:b, col] = np.maximum(angles[a:b, col], amp * v)
        motion['keys']['anglesRad'] = np.round(angles, 6).tolist()


def main(args):
    if args.iters < 1 or any(Path(part).name!=part for part in (args.tag,args.source)):
        raise ValueError('Choose a fixture name, a tag and a positive iteration count')
    if args.out_name is not None:
        if not args.trial_only:
            raise ValueError('--out-name requires --trial-only')
        if not args.out_name or Path(args.out_name).name!=args.out_name or args.out_name==args.source:
            raise ValueError('Choose a separate single-component fixture name for --out-name')
    folder=SOLVER/'runs-generator/out-hthesia'
    source=json.loads((folder/(args.source+'.motion.json')).read_bytes())
    changes={}
    if args.physical and not args.fingering:
        raise ValueError('--physical requires --fingering')
    if args.conflict_fingers:
        if not args.trial_only or args.whole_song_fingers or args.fingering or args.physical:
            raise ValueError('--conflict-fingers requires --trial-only and cannot combine with --whole-song-fingers or --fingering')
        if args.articulate_repeats:
            articulate_motion_contacts(source, rebuild_keys=False)
        plan,changes=plan_conflict_fingers(source)
    elif args.whole_song_fingers:
        if not args.trial_only or args.fingering or args.physical:
            raise ValueError('--whole-song-fingers requires --trial-only and a separate source comparison')
        plan=plan_baked_fingering(source)
        if plan['warnings'] or any(a['finger'] not in range(1,6) for a in plan['assignments'].values()):
            raise ValueError(f"Cannot bake the whole-song fingering preview: {plan['warnings']}")
        changes={k:[source['assignments'][k]['finger'],a['finger']] for k,a in plan['assignments'].items()
                 if source['assignments'][k]['finger']!=a['finger']}
    elif args.fingering:
        if not args.trial_only:
            raise ValueError('Compare the fingering trial against a separately baked source')
        phrase=[dict(n,lockedHand=source['assignments'][n['id']]['hand']) for n in source['notes']
                if n['off']>=args.start-1.5 and n['on']<=args.end+1.5 and n['id'] in source['assignments']]
        for n in phrase:
            old=source['assignments'][n['id']]
            if old.get('status')=='locked' or not args.start<=n['on']<=args.end:
                n['lockedFinger']=old['finger']
        if args.physical:
            by_contact={c['noteId']:c for c in source['contacts']}
            for n in phrase:
                phases=by_contact[n['id']]['phases']
                n['on']=max(0.,phases['press'][0])
                n['off']=max(n['on']+1e-6,phases['hold'][1])
        by_id={n['id']:n for n in phrase}
        editable={n['id'] for n in phrase if n.get('lockedFinger') is None}
        while True:
            plan=plan_fingering(phrase)
            if plan['warnings'] and not args.physical:
                raise ValueError(plan['warnings'])
            for k,v in plan['assignments'].items():
                if k in editable and v.get('finger') not in range(1,6):
                    raise ValueError(f'Cannot assign a playable finger: {k}')
                if v.get('status')=='conflict' and k in editable:
                    raise ValueError(f'Unresolved fingering conflict: {k}')
            changes={k:[source['assignments'][k]['finger'],n['finger']] for k,n in plan['assignments'].items()
                     if source['assignments'][k]['finger']!=n['finger']}
            occupied={}
            conflicts=set()
            for c in sorted(source['contacts'],key=lambda c:c['phases']['press'][0]):
                k=c['noteId']
                digit=changes[k][1] if k in changes else c['finger']
                slot=(c['hand'],digit)
                end,previous=occupied.get(slot,(-np.inf,None))
                if end>c['phases']['press'][0]+1e-6:
                    conflicts.update(i for i in (k,previous) if i in changes)
                if c['phases']['hold'][1]>end:
                    occupied[slot]=(c['phases']['hold'][1],k)
            if not conflicts:
                break
            # A sounding-note plan may consume the next finger's physical approach.
            # Lock only the conflicting changes and replan the remaining alternatives.
            for k in conflicts:
                by_id[k]['lockedFinger']=changes[k][0]
    if args.fingering or args.whole_song_fingers or args.conflict_fingers:
        src_lbl='conflict-only physical trial' if args.conflict_fingers else ('whole-song physical trial' if args.whole_song_fingers else 'phrase fingering trial')
        for c in source['contacts']:
            k=c['noteId']
            if k in changes:
                c['finger']=changes[k][1]
                source['assignments'][k]=dict(plan['assignments'][k],source=src_lbl)
    m=window(source,args.start,args.end)
    changes={k:v for k,v in changes.items() if k in m['assignments']}
    if changes:
        if len(changes)>40:
            print('Fingering changes count:',len(changes),flush=True)
        else:
            print('Fingering changes:',changes,flush=True)
    kb=Keyboard()
    if args.articulate_repeats:
        articulate_motion_contacts(m,kb,rebuild_keys=True)
    rig_ver=m['metadata']['rigRevision'].rsplit('-',1)[1] if args.rig=='auto' else args.rig
    m['metadata']['rigRevision']='blender-hands-'+rig_ver
    hands,*_=load_hands(kb.layout,rig_ver)
    overlay=load_overlay(hands)
    sch=BakedSchedule(m)
    hs={s:HandSolver(h,kb,sch,overlay) for s,h in hands.items()}
    poses={s:np.array(h['dofs']) for s,h in m['hands'].items()}
    if args.audit_only:
        metrics=audit(m,poses,hs,sch,kb,run_mesh=not args.no_mesh_audit)
        if len(metrics['holdPeakByNoteMm'])>60:
            print(json.dumps({k:v for k,v in metrics.items() if k not in ('holdPeakByNoteMm','strikeGapByNoteMm')},indent=2))
        else:
            print(json.dumps(metrics,indent=2))
        (ROOT/'tasks'/(args.source+f'-{args.start:g}-{args.end:g}-audit.json')).write_text(json.dumps(metrics,indent=2))
        return
    import gpu_refine
    stem=f'{args.source}-{args.start:g}-{args.end:g}-{args.tag}'
    stats={}
    run.OUT=folder
    for label in (['trial'] if args.trial_only else ['source','control','trial']):
        if label=='source':
            fitted=poses
        elif label=='trial' and (args.focused_holds or args.calm_arm or args.articulate_repeats or args.natural_hand):
            fitted=gpu_refine.refine(hs,poses,sch,kb,sch.times,quiet=not args.verbose,iters=args.iters,anatomical=True,
                                     hold_lock=args.focused_holds,preserve_source=args.focused_holds,changed_notes=set(changes.keys()),
                                     calm_arm=args.calm_arm,articulate=args.articulate_repeats,natural_hand=args.natural_hand)[0]
        else:
            fitted=gpu_refine.refine(hs,poses,sch,kb,sch.times,quiet=not args.verbose,iters=args.iters,anatomical=label=='trial')[0]
        for s,x in fitted.items():
            tr,q=_bake_chunk(hands[s],x)
            q=np.asarray(q)
            for i in range(1,len(q)):
                q[i,(q[i]*q[i-1]).sum(-1)<0]*=-1
            m['hands'][s].update(dofs=x.round(7).tolist(),forearmTranslationM=np.round(tr,6).tolist(),localRotations=q.reshape(len(q),-1).round(7).tolist())
        stats[label]=audit(m,fitted,hs,sch,kb,run_mesh=not args.no_mesh_audit)
        m['metadata']['anatomyTrial']=dict(source=args.source,variant=label,tag=args.tag,rig=rig_ver,iterations=0 if label=='source' else args.iters,focusedHolds=args.focused_holds,conflictFingers=args.conflict_fingers,articulateRepeats=args.articulate_repeats,calmArm=args.calm_arm,naturalHand=args.natural_hand)
        if len(stats[label]['holdPeakByNoteMm'])>60:
            compact={k:v for k,v in stats[label].items() if k not in ('holdPeakByNoteMm','strikeGapByNoteMm')}
            compact['noteCount']=len(stats[label]['holdPeakByNoteMm'])
            print(label,compact,flush=True)
        else:
            print(label,stats[label],flush=True)
        out_fixture=args.out_name or (stem+'-'+label)
        run.write(out_fixture,{'preview':True,'previewLabel':'Finger anatomy comparison - '+label,'anatomy':stats[label]},m)
    json_name=(args.out_name or stem)+'.json'
    (ROOT/'tasks'/json_name).write_text(json.dumps(dict(source=args.source,rig=rig_ver,iterations=args.iters,start=args.start,end=args.end,focusedHolds=args.focused_holds,naturalHand=args.natural_hand,fingeringChanges=changes,results=stats),indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('source')
    parser.add_argument('start',type=float)
    parser.add_argument('end',type=float)
    parser.add_argument('--tag',default='anatomy')
    parser.add_argument('--out-name',help='Exact output fixture name (requires --trial-only)')
    parser.add_argument('--rig',choices=('auto','v7','v8'),default='auto',help='Override hand rig asset version (default keeps source rigRevision)')
    parser.add_argument('--trial-only',action='store_true')
    parser.add_argument('--audit-only',action='store_true',help='Measure a baked fixture without refitting or exporting motion')
    parser.add_argument('--no-mesh-audit',action='store_true',help='Skip slow skinned mesh_check during full-song refinement')
    parser.add_argument('--verbose',action='store_true',help='Print per-chunk refinement progress')
    parser.add_argument('--fingering',action='store_true',help='Audition the existing phrase planner on the same notes and hands')
    parser.add_argument('--physical',action='store_true',help='Plan from start of physical key travel through held contact')
    parser.add_argument('--whole-song-fingers',action='store_true',help='Plan exact physical occupancy on the full source before cutting the trial window')
    parser.add_argument('--conflict-fingers',action='store_true',help='Re-plan only overlapping or teleport-rapid finger assignments, keeping all other fingers locked')
    parser.add_argument('--articulate-repeats',action='store_true',help='Ensure clean physical key-up and fingertip re-strike lift between repeated notes')
    parser.add_argument('--calm-arm',action='store_true',help='Damp high-frequency forearm whip and rapid wrist leaps')
    parser.add_argument('--natural-hand',action='store_true',help='Prevent non-crossing thumb tuck, backwards knuckles, and stiff idle fingers')
    parser.add_argument('--focused-holds',action='store_true',help='Focus GPU refit on affected contacts, guard own-key depth, and preserve already-good supporting holds')
    parser.add_argument('--iters',type=int,default=180)
    main(parser.parse_args())
