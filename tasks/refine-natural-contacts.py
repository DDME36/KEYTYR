"""Repair measured gross misses and shallow downstrokes in a complete Natural take."""
import argparse
import json
from pathlib import Path
import runpy

import numpy as np

T = runpy.run_path(str(Path(__file__).with_name('trial-finger-anatomy.py')))
from arrival import ease, held_pad_path, landing, repair_arrivals
from gen.generate import RATIO
from metrics import note_on_timing
from motion import bake_changed_frames, sample_dofs
from held_sway import damp_held_sway
import rest_pose
import forearm_pass
import hand_expression

OUT = T['SOLVER'] / 'runs-generator/out-hthesia'


def bridge(x, lo, hi):
    if hi-lo < 3 or lo < 1 or hi+1 >= len(x):
        return
    u = np.linspace(0., 1., hi-lo+1)[:, None]
    left, right = x[lo].copy(), x[hi].copy()
    v0, v1 = x[lo]-x[lo-1], x[hi+1]-x[hi]
    x[lo:hi+1] = (1-3*u*u+2*u**3)*left + (3*u*u-2*u**3)*right + (hi-lo)*(u*(1-u)**2*v0+u*u*(u-1)*v1)
    lift = min(.018, .09*np.linalg.norm((right-left)[[0,2]]))
    x[lo:hi+1, 1] += lift*np.sin(np.pi*u[:,0])**2


def candidates(group, poses, proposed, sch, anatomy):
    side = group['hand']
    ts, x = sch.times, poses[side]
    evs = [(f,e) for f,events in sch.finger[side].items() for e in events]
    targets = [(f,e) for f,e in evs if e['id'] in group['misses']]
    def alone(e):
        return all(o is e or o['end'] <= e['touch'] or o['touch'] >= e['end'] for _,o in evs)
    if len(targets)==1:
        f, e = targets[0]
        if e['off']-e['on'] >= .4 and alone(e):
            donors = [d for digit,d in evs if digit==f and d['key']==e['key'] and d is not e and alone(d)
                      and d['off']-d['on'] >= .15 and anatomy['holdPeakByNoteMm'].get(d['id'],99)<1.5
                      and anatomy['strikeGapByNoteMm'].get(d['id'],99)<1.]
            previous = max([ts[0]]+[d['end'] for _,d in evs if d['end'] <= e['touch']])
            following = min([ts[-1]]+[d['touch'] for _,d in evs if d['touch'] >= e['end']])
            a = ts.searchsorted(max(previous, e['touch']-.4), side='right')
            b = ts.searchsorted(min(following, e['end']+.45))-1
            first, last = ts.searchsorted(e['touch']), ts.searchsorted(e['end'])-1
            if first-a >= 3 and b-last >= 3:
                for d in sorted(donors, key=lambda d:abs(np.log((d['off']-d['on'])/(e['off']-e['on']))))[:4]:
                    result = x.copy()
                    # Reuse the same hand, digit and physical key. Preserve the target's three key phases.
                    phase = ('touch','on','off','end')
                    clock = np.interp(ts[first:last+1], [e[k] for k in phase], [d[k] for k in phase])
                    result[first:last+1] = np.column_stack([np.interp(clock,ts,v) for v in x.T])
                    bridge(result, a, first)
                    bridge(result, last, b)
                    yield 'same-key '+d['id'], a, b+1, result
    a,b = ts.searchsorted([group['start'],group['end']])
    b += 1
    result = x.copy()
    result[a:b] = proposed[side][a:b]
    # Spread the return across the actual free interval before the following attack.
    end = max(e['end'] for _,e in targets)
    end = max([end]+[e['end'] for _,e in evs if e['touch'] < end < e['end']])
    following = min([ts[-1]]+[d['touch'] for _,d in evs if d['touch'] >= end])
    if end <= group['end'] and following-end >= .11:
        lo, hi = ts.searchsorted(end), ts.searchsorted(min(following,end+.45))-1
        bridge(result,lo,hi)
        b = max(b,hi+1)
    yield 'arrival IK', a, b, result


def repair_large(m, poses, hs, sch, kb, anatomy):
    gap, slip = anatomy['strikeGapByNoteMm'], anatomy['holdPeakByNoteMm']
    focus = {k for k in gap if gap[k] > 5 or slip.get(k, 0) > 8}
    if not focus:
        return []
    proposed, groups = repair_arrivals(hs, poses, sch, kb, changed=focus, focus=focus)
    decisions = []
    for group in groups:
        side = group['hand']
        for method,a,b,test in candidates(group, poses, proposed, sch, anatomy):
            result = check_candidate(m, poses, hs, sch, kb, gap, slip, group, a, b, test)
            decisions.append(dict(**group, method=method, **result))
            print(group['misses'], method, 'kept' if result['accepted'] else 'rejected', flush=True)
            if result['accepted']:
                poses[side][a:b] = test[a:b]
                break
    return decisions


def _lr_pen(pose_s, solver_s, pose_o, solver_o):
    """Max L/R hand sphere overlap penetration (metres)."""
    sph_s = solver_s.geometry(pose_s)[3]
    sph_o = solver_o.geometry(pose_o)[3]
    gap = np.linalg.norm(sph_s[:, None] - sph_o[None, :], axis=-1) - solver_s.sph_r[:, None] - solver_o.sph_r[None, :]
    return max(0.0, -float(gap.min()))


def check_candidate(m, poses, hs, sch, kb, gap, slip, group, a, b, test):
    side = group['hand']
    changed = []
    for f, events in sch.finger[side].items():
        for e in events:
            if e['off'] < sch.times[a] or e['on'] > sch.times[b-1]:
                continue
            i, j = sch.times.searchsorted(e['on']), sch.times.searchsorted(e['off'], side='right')
            if i >= j:
                continue
            _, _, g = landing(hs[side].h, test[i], sch, kb, f-1, e['key'], sch.times[i])
            _, _, d = held_pad_path(hs[side], test, sch, e, f-1, i, j)
            k = e['id']
            changed.append((k, np.array([gap[k], slip[k]]), np.array([1000*g, 1000*d])))
    targets = [r for r in changed if r[0] in group['misses']]
    accepted = bool(targets) and all(np.all(v <= np.maximum(u, 1.5) + .2) for _, u, v in changed)
    accepted &= sum(v.max() for _, _, v in targets) < .85*sum(u.max() for _, u, _ in targets)
    local = slice(max(0, a-2), min(len(test), b+2))
    dt = m['step']
    def motion_peaks(x):
        wrist = x[local, :3]
        return np.array([np.linalg.norm(np.diff(wrist, axis=0), axis=1).max()/dt,
                         np.linalg.norm(np.diff(wrist, n=2, axis=0), axis=1).max()/dt**2])
    accepted &= np.all(motion_peaks(test) <= np.maximum(motion_peaks(poses[side]), [1.5, 35.]))
    other = 'R' if side == 'L' else 'L'
    if accepted and other in poses and other in hs:
        lr_before = max((_lr_pen(poses[side][fi], hs[side], poses[other][fi], hs[other]) for fi in range(a, b)), default=0.0)
        lr_after = max((_lr_pen(test[fi], hs[side], poses[other][fi], hs[other]) for fi in range(a, b)), default=0.0)
        accepted &= lr_after <= max(lr_before + 0.0002, 0.0015)
    surface = []
    if accepted:
        for x in (poses[side], test):
            crop = {s:(x if s == side else p)[local] for s, p in poses.items()}
            depth = {}
            T['mesh_check'](dict(t0=sch.times[local.start], step=dt, frameCount=len(crop[side]), _dofs=crop),
                            dict(schedule=sch, kb=kb, hands={s:h.h for s,h in hs.items()}), None, 1/120, depth)
            surface.append(np.max([d for (s, _), d in depth.items() if s == side], axis=0))
        accepted &= np.all(surface[1] <= np.maximum(surface[0], [1., 2., 0.])+.05)
    return dict(accepted=bool(accepted), startFrame=int(a), endFrame=int(b-1),
                targets={k:[u.tolist(),v.tolist()] for k,u,v in targets},
                surfaceBeforeAfterMm=[v.tolist() for v in surface])


def _proxy_pen(pose, solver, kb, active_keys, t):
    """External key penetration and finger-finger proxy overlap (metres) at one pose."""
    _, _, sub, sph = solver.geometry(pose)
    pts = np.vstack((sph, sub))
    rad = np.r_[solver.sph_r, np.zeros(len(sub))]
    near = [ki for ki in kb.near(pts[:, 0].min() - .012, pts[:, 0].max() + .012) if ki not in active_keys]
    ext_pen = max(0., -float(kb.signed_distance(pts, rad, np.asarray(near, int), solver.s.angles(near, t)).min())) if near else 0.
    ff_pen = 0.
    for a_i, b_i in solver.ff_idx:
        gap = np.linalg.norm(sph[a_i, None] - sph[b_i], axis=-1) - solver.sph_r[a_i, None] - solver.sph_r[b_i]
        ff_pen = max(ff_pen, -float(gap.min()))
    return ext_pen, ff_pen


def _ff_pen_only(pose, solver):
    """Max intra-hand finger-finger proxy overlap (metres) at one pose."""
    _, _, _, sph = solver.geometry(pose)
    ff_pen = 0.
    for a_i, b_i in solver.ff_idx:
        gap = np.linalg.norm(sph[a_i, None] - sph[b_i], axis=-1) - solver.sph_r[a_i, None] - solver.sph_r[b_i]
        ff_pen = max(ff_pen, -float(gap.min()))
    return ff_pen


def press_depth(m, poses, hs, sch, kb, *, strict_collision=False, ref_poses=None):
    sampled = dict(m, _dofs=poses)
    offsets = note_on_timing(sampled, sch, kb, {s:h.h for s,h in hs.items()}, hs)['perNote']
    kept = []
    pw_rights = None
    if strict_collision:
        import v6_audit
        pw_rights = v6_audit.build_pairwise_rights(m.get('contacts', ()), sch.times, tight=True)
    for s, solver in hs.items():
        h = solver.h
        all_events = [o for evs_f in sch.finger[s].values() for o in evs_f]
        for f, events in sch.finger[s].items():
            digit = f-1
            cols = [8+digit, 13+3*digit, 14+3*digit, 15+3*digit]
            for e in events:
                k, on = e['key'], e['on']
                if offsets[e['id']] is not None and offsets[e['id']] <= 8.4:
                    continue
                start = e['touch']
                short_end = min(e['off'], on+.10)
                next_same = min((o['touch'] for o in events if o is not e and o['touch'] > on), default=e['end'])
                hold_end = min(e['end'], next_same)
                if any(other is not e and other['touch'] < short_end and other['off'] > start for other in events):
                    continue
                a_s, b_s = sch.times.searchsorted([start, short_end])
                if short_end-on < 2*m['step'] or b_s <= a_s:
                    continue
                x = sample_dofs(sampled, s, on)
                rot, origin = kb.frame(k, kb.max_angle[k])
                fk = h.fk(x)
                cloud = (fk['p'][digit, 2] + solver.tips[digit] @ fk['R'][digit, 2].T - origin) @ rot
                vertex = cloud[:, 1].argmin()
                pt = cloud[vertex]
                height = pt[1] - kb.region_lo[k, 1]
                if not .0003 < height < .0035 or np.linalg.norm((pt - kb.project(k, pt))[[0, 2]]) > .0012:
                    continue

                # Iterative damped Gauss-Newton on finger DOFs before touching wrist height.
                x_cur = x.copy()
                lo_c = np.minimum(x[cols], solver.lo[cols])
                hi_c = np.maximum(x[cols], solver.hi[cols])
                dq_total = np.zeros(4)
                h_cur = height
                for _ in range(4):
                    fk_c = h.fk(x_cur)
                    cloud_c = (fk_c['p'][digit, 2] + solver.tips[digit] @ fk_c['R'][digit, 2].T - origin) @ rot
                    v_c = cloud_c[:, 1].argmin()
                    pt_c = cloud_c[v_c]
                    h_cur = pt_c[1] - kb.region_lo[k, 1]
                    if h_cur <= .00020:
                        break
                    point = origin + rot@pt_c
                    jac = solver._pj(solver._axes(x_cur, fk_c), point, digit, 3)[0][:, cols]
                    # PIP and DIP bend together, exactly as they do in the Natural solve.
                    j = np.column_stack((jac[:, :2], jac[:, 2]+RATIO[digit]*jac[:, 3]))
                    step3 = j.T @ np.linalg.solve(j@j.T + .002**2*np.eye(3), rot[:, 1]*(.00005-h_cur))
                    step4 = np.r_[step3, RATIO[digit]*step3[2]]
                    step4 *= min(1., np.deg2rad(2.5)/max(1e-12, np.abs(step4).max()))
                    dq_next = np.clip(dq_total + step4, -np.deg2rad(7.), np.deg2rad(7.))
                    q_next = np.clip(x[cols] + dq_next, lo_c, hi_c)
                    if np.abs(q_next - x_cur[cols]).max() < 1e-6:
                        break
                    dq_total = q_next - x[cols]
                    x_cur[cols] = q_next
                fk_c = h.fk(x_cur)
                cloud_c = (fk_c['p'][digit, 2] + solver.tips[digit] @ fk_c['R'][digit, 2].T - origin) @ rot
                h_cur = cloud_c[:, 1].min() - kb.region_lo[k, 1]

                # Fall back to a gentle wrist-Y lower only when no other finger on this hand is pressing.
                other_busy = any(o is not e and o['touch'] < short_end and o['off'] > start for o in all_events)
                dy = float(np.clip(.00005 - h_cur, -.0025, 0.)) if (h_cur > .00028 and not other_busy) else 0.

                i_on, j_off = int(sch.times.searchsorted(on)), min(len(sch.times), int(sch.times.searchsorted(e['off'], side='right')))
                # Finger-only nudges hold through the full note release to avoid mid-hold slip unless doing so would over-compress the key mid-hold.
                use_full_hold = (
                    dy == 0.
                    and hold_end > e['off'] + 1e-4
                    and not any(other is not e and other['touch'] < hold_end and other['off'] > start for other in events)
                )
                if use_full_hold and j_off > i_on:
                    for kf in range(i_on, j_off):
                        xk = poses[s][kf].copy()
                        xk[cols] = np.clip(xk[cols] + dq_total, np.minimum(xk[cols], solver.lo[cols]), np.maximum(xk[cols], solver.hi[cols]))
                        if digit >= 1 and xk[cols[1]] > np.deg2rad(30.0) and xk[cols[2]] < np.deg2rad(5.2) and poses[s][kf, cols[2]] >= np.deg2rad(5.2):
                            use_full_hold = False
                            break
                        r_k, o_k = kb.frame(k, sch.key_angle(k, sch.times[kf]))
                        fkk = h.fk(xk)
                        hk = ((fkk['p'][digit, 2] + solver.tips[digit] @ fkk['R'][digit, 2].T - o_k) @ r_k)[:, 1].min() - kb.region_lo[k, 1]
                        if hk < -.0014:
                            use_full_hold = False
                            break
                if use_full_hold:
                    a, b = int(sch.times.searchsorted(start)), min(len(sch.times), int(sch.times.searchsorted(hold_end, side='right')))
                    win_end, plateau_end = hold_end, e['off']
                else:
                    a, b = int(a_s), int(b_s)
                    win_end, plateau_end = short_end, min(short_end - .016, on)
                if b <= a:
                    continue

                other = 'R' if s == 'L' else 'L'
                x_other = sample_dofs(sampled, other, on) if (other in m.get('hands', {}) and other in hs) else None
                active_keys = {o['key'] for o in all_events if o['touch'] - .01 <= on <= o['end'] + .01}
                ext_before, ff_before = _proxy_pen(x, solver, kb, active_keys, on)
                lr_before = _lr_pen(x, solver, x_other, hs[other]) if x_other is not None else 0.0
                ff_win_before = max((_ff_pen_only(poses[s][kf], solver) for kf in range(a, b)), default=0.0)
                slip_before = float(held_pad_path(solver, poses[s], sch, e, digit, i_on, j_off)[2]) if j_off > i_on else 0.

                strict_frames = []
                strict_before = []
                strict_ref = []
                if strict_collision:
                    import v6_audit
                    nf_s = len(sch.times)
                    lo_chk = max(0, a - 1)
                    hi_chk = min(nf_s, b + 1)
                    strict_frames = list(range(lo_chk, hi_chk))
                    other_s = other if (other in poses and other in hs) else None
                    for kf in strict_frames:
                        t_kf = float(sch.times[kf])
                        r_kf = pw_rights[s][kf]
                        ex_b, ff_b, lr_b, ev_b = v6_audit.pairwise_penetration_frame(
                            poses[s][kf], solver, kb, sch, t_kf, r_kf,
                            pose_other=poses[other_s][kf] if other_s else None,
                            solver_other=hs[other_s] if other_s else None,
                            threshold_mm=2.0,
                        )
                        strict_before.append((ex_b, ff_b, lr_b, ev_b))
                        if ref_poses is not None and s in ref_poses:
                            ex_r, _, _, ev_r = v6_audit.pairwise_penetration_frame(
                                ref_poses[s][kf], solver, kb, sch, t_kf, r_kf,
                                threshold_mm=2.0,
                            )
                            strict_ref.append((ex_r, ev_r))
                        else:
                            strict_ref.append((ex_b, ev_b))

                times = sch.times[a:b]
                w = ease((times-start)/max(on-start, .001))*ease((win_end-times)/max(win_end-plateau_end, .001))
                old = poses[s][a:b, cols].copy()
                old_wy = poses[s][a:b, 1].copy()
                poses[s][a:b, cols] = np.clip(old+w[:, None]*dq_total, np.minimum(old, solver.lo[cols]), np.maximum(old, solver.hi[cols]))
                if dy < 0.:
                    poses[s][a:b, 1] = np.clip(old_wy+w*dy, np.minimum(old_wy, solver.lo[1]), solver.hi[1])

                x_after = sample_dofs(sampled, s, on)
                checked = h.fk(x_after)
                moved_cloud = (checked['p'][digit, 2] + solver.tips[digit] @ checked['R'][digit, 2].T - origin) @ rot
                moved_v = moved_cloud[:, 1].argmin()
                moved = moved_cloud[moved_v]
                moved_v0 = moved_cloud[vertex]
                moved_h = moved[1] - kb.region_lo[k, 1]
                ext_after, ff_after = _proxy_pen(x_after, solver, kb, active_keys, on)
                lr_after = _lr_pen(x_after, solver, x_other, hs[other]) if x_other is not None else 0.0
                ff_win_after = max((_ff_pen_only(poses[s][kf], solver) for kf in range(a, b)), default=0.0)
                slip_after = float(held_pad_path(solver, poses[s], sch, e, digit, i_on, j_off)[2]) if j_off > i_on else 0.
                ext_limit = ext_before + (.0001 if dy < 0. else .0006)
                if dy == 0. and not strict_collision:
                    ext_limit = max(ext_limit, .0035)
                elif strict_collision:
                    ext_limit = ext_before + .0003
                strict_fail = False
                if strict_collision:
                    import v6_audit
                    other_s = other if (other in poses and other in hs) else None
                    for idx_k, kf in enumerate(strict_frames):
                        t_kf = float(sch.times[kf])
                        r_kf = pw_rights[s][kf]
                        ex_a, ff_a, lr_a, ev_a = v6_audit.pairwise_penetration_frame(
                            poses[s][kf], solver, kb, sch, t_kf, r_kf,
                            pose_other=poses[other_s][kf] if other_s else None,
                            solver_other=hs[other_s] if other_s else None,
                            threshold_mm=2.0,
                        )
                        ex_b, ff_b, lr_b, ev_b = strict_before[idx_k]
                        ex_r, ev_r = strict_ref[idx_k]
                        born_or_worse = any(
                            (pk not in ev_b) or (pk not in ev_r) or (d_mm > ev_b[pk] + 0.15) or (d_mm > ev_r[pk] + 0.15)
                            for pk, d_mm in ev_a.items()
                        )
                        if (
                            born_or_worse
                            or ex_a > ex_b + 0.00025
                            or ex_a > ex_r + 0.00025
                            or (ex_a > 0.0018 and ex_a > ex_r + 0.00005)
                            or ff_a > max(ff_b + 0.0001, 0.0010)
                            or lr_a > max(lr_b + 0.0001, 0.0015)
                        ):
                            strict_fail = True
                            break
                    if not strict_fail and i_on > 0 and i_on < len(sch.times):
                        t_m = 0.5 * (float(sch.times[i_on - 1]) + float(sch.times[i_on]))
                        r_m = pw_rights[s][i_on - 1] | pw_rights[s][i_on]
                        ex_ma, _, _, _ = v6_audit.pairwise_penetration_frame(
                            0.5 * (poses[s][i_on - 1] + poses[s][i_on]), solver, kb, sch, t_m, r_m
                        )
                        ref_m_pose = 0.5 * (ref_poses[s][i_on - 1] + ref_poses[s][i_on]) if (ref_poses is not None and s in ref_poses) else 0.5 * (poses[s][i_on - 1] + poses[s][i_on])
                        ex_mr, _, _, _ = v6_audit.pairwise_penetration_frame(ref_m_pose, solver, kb, sch, t_m, r_m)
                        if ex_ma > ex_mr + 0.0003:
                            strict_fail = True
                if (
                    strict_fail
                    or moved_h > .00028
                    or moved_h < -.0012
                    or np.linalg.norm((moved - kb.project(k, moved))[[0, 2]]) > .0008
                    or np.linalg.norm((moved_v0 - pt)[[0, 2]]) > .0008
                    or slip_after > max(slip_before + .00005, .00145)
                    or ext_after > ext_limit
                    or ff_after > max(ff_before + .0001, .0010)
                    or ff_win_after > max(ff_win_before + .0001, .0010)
                    or lr_after > max(lr_before + .0001, .0015)
                ):
                    poses[s][a:b, cols] = old
                    poses[s][a:b, 1] = old_wy
                    continue
                kept.append(e['id'])
    return kept


def main(source, name, holds_only=False):
    if any(not n or Path(n).name != n for n in (source,name)) or source == name:
        raise ValueError('Choose distinct fixture names')
    m = json.loads((OUT/(source+'.motion.json')).read_bytes())
    baseline = json.loads((OUT/(source+'.report.json')).read_bytes())['anatomy']
    kb = T['Keyboard']()
    hands = T['load_hands'](kb.layout, m['metadata']['rigRevision'].rsplit('-',1)[1])[0]
    overlay = T['load_overlay'](hands)
    sch = T['BakedSchedule'](m)
    hs = {s:T['HandSolver'](h,kb,sch,overlay) for s,h in hands.items()}
    poses = {s:np.asarray(h['dofs']) for s,h in m['hands'].items()}
    if not holds_only:
        groups = repair_large(m, poses, hs, sch, kb, baseline)
        nudges = press_depth(m, poses, hs, sch, kb)
        m['metadata']['contactPolish'] = dict(source=source, arrivals=groups, pressDepthNotes=nudges)
        print('Presses corrected:', len(nudges), flush=True)
    grips = damp_held_sway(m, poses, hs, sch, kb)
    m['metadata']['heldSway'] = dict(source=source, grips=grips)
    print('Quiet grips adjusted:', len(grips), flush=True)
    if rest_pose.RESTPOSE:                 # last: it only touches frames away from each hand's notes
        m['metadata']['restPose'] = rest_pose.apply_rest_pose(m, poses, hs)
    if forearm_pass.ARMANGLE:              # after the rest pose: it turns forearms only, every hand frame kept
        m['metadata']['armAngle'] = forearm_pass.apply_forearm(m, poses, hs)
    if not holds_only and m['metadata'].get('expression', {}).get('style', 'off') == 'off':
        m['metadata']['expression'] = hand_expression.apply_expression(m, poses, hs, sch, kb)
    bake_changed_frames(m, poses, hands)
    audit = T['audit'](m, poses, hs, sch, kb, run_mesh=False)
    T['run'].OUT = OUT
    T['run'].write(name,dict(preview=True, previewLabel='Natural · ปรับน้ำหนักมือและระยะกด', anatomy=audit),m)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source')
    parser.add_argument('name')
    parser.add_argument('--holds-only', action='store_true', help='Apply to an already contact-polished take')
    args = parser.parse_args()
    main(args.source,args.name,args.holds_only)
