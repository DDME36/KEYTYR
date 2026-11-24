"""Dense checks of a baked motion: contact, timing, limits, proxy + skinned-mesh penetration, smoothness.

Proxy results (capsule spheres / tip cloud vs key boxes) and mesh results (linear-blend-skinned GLB hand
vertices vs key boxes) are reported separately. Neither is a proof of collision freedom between samples;
the swept check samples 4x finer than the bake step.
"""

import time

import numpy as np

import solver
from calibrate import skin_data
from motion import sample_dofs, sample_motion
from rig import rig_paths, read_glb, quat_to_matrix, quat_mul, quat_inv

DENSE = 1 / 480


class Skin:
    """Hand skin as the renderer deforms it: corrective morphs (rig manifest surfaceCorrectives) then LBS.
    v7 nails are part of this mesh (separate nail meshes were removed)."""

    def __init__(self, hand):
        doc, accessor = read_glb(rig_paths(hand.asset_version)[0])
        pos, W, ibm, prim = skin_data(hand, doc, accessor)
        self.pos = pos
        self.W = W
        self.ibm = ibm
        self.dominant = W.argmax(1)
        self.hand = hand
        sc = hand.manifest.get('surfaceCorrectives')
        names = doc['meshes'][next(n for n in doc['nodes'] if n.get('name') == f'Blender_{hand.side}_Hand')['mesh']].get('extras', {}).get('targetNames', [])
        self.targets = []   # (bone index, axis, minDeg, maxDeg, delta positions)
        if sc:
            assert sc['order'].startswith('relative morph POSITION before linear blend skinning')
            for t in sc['hands'][hand.side]['targets']:
                k = names.index(t['name'])
                delta = accessor(prim['targets'][k]['POSITION']).astype(float)
                a = np.asarray(t['axisLocal'], float)
                self.targets.append((hand.bone_order.index(t['jointName']), a / np.linalg.norm(a), *t['angleRangeDeg'], delta))

    def weights(self, x):
        _, q = self.hand.local_quats(x)
        out = []
        for b, axis, lo, hi, _ in self.targets:   # qDelta = inv(qRest) * qLocal, angle = 2 atan2(xyz.axis, w)
            d = quat_mul(quat_inv(self.hand.q_rest_bones[b]), q[b])
            if d[3] < 0:
                d = -d
            ang = np.degrees(2 * np.arctan2(d[:3] @ axis, d[3]))
            u = np.clip((ang - lo) / (hi - lo), 0, 1)
            out.append(u * u * (3 - 2 * u))
        return out

    def vertices(self, x):
        p = self.pos.copy()
        for w, t in zip(self.weights(x), self.targets):
            if w > 0:
                p += w * t[4]
        p = np.hstack([p, np.ones((len(p), 1))])
        M = self.hand.bone_world(x) @ self.ibm            # (17,4,4)
        return np.einsum('nk,kab,nb->na', self.W, M[:, :3, :], p, optimize=True)


def quat_fk_positions(hand, root_t, forearm_t, quats):
    """Joint positions from exported local rotations (what the viewer composes)."""
    R = quat_to_matrix(quats)
    Rf = R[0]; pf = root_t + forearm_t
    Rw = Rf @ R[1]; pw = pf + Rf @ hand.t_wrist
    out = [pf, pw]
    for f in range(5):
        Rp, pp = Rw, pw
        for j in range(3):
            pp = pp + Rp @ hand.t_joint[f, j]
            Rp = Rp @ R[2 + 3 * f + j]
            out.append(pp)
    return np.array(out)


def note_on_timing(motion, sch, kb, hands, hs):
    """Compare pad depth to the fully depressed surface on the existing 1/1920 s grid (coarse 1/120 s + binary search)."""
    timing_err = {}
    fine_step = 1 / 1920
    coarse_step = 1 / 120
    for s in ('L', 'R'):
        hand_s = hands[s]
        hs_s = hs[s]
        for f in range(1, 6):
            tip = hs_s.tips[f - 1]
            for e in sch.finger[s][f]:
                ki = e['key']
                R, o = kb.frame(ki, kb.max_angle[ki])
                y_target = kb.region_lo[ki][1] + 0.0003
                ry = R[:, 1]
                t0 = e['touch']
                stop = min(e['off'], e['on'] + 0.05)

                def _is_hit(t):
                    k = hand_s.fk(sample_dofs(motion, s, t))
                    pts = k['p'][f - 1, 2] + tip @ k['R'][f - 1, 2].T
                    return float(((pts - o) @ ry).min()) <= y_target

                hit = None
                if t0 < stop:
                    t = t0
                    prev_t = None
                    while t < stop - 1e-12:
                        if _is_hit(t):
                            if prev_t is None:
                                hit = t
                            else:
                                lo, hi = prev_t, t
                                while hi - lo > fine_step + 1e-9:
                                    mid = 0.5 * (lo + hi)
                                    if _is_hit(mid):
                                        hi = mid
                                    else:
                                        lo = mid
                                hit = hi
                            break
                        prev_t = t
                        t = min(stop, t + coarse_step)
                    if hit is None and prev_t is not None and _is_hit(stop):
                        lo, hi = prev_t, stop
                        while hi - lo > fine_step + 1e-9:
                            mid = 0.5 * (lo + hi)
                            if _is_hit(mid):
                                hi = mid
                            else:
                                lo = mid
                        hit = hi
                timing_err[e['id']] = None if hit is None else (hit - e['on']) * 1000
    vals = [abs(v) for v in timing_err.values() if v is not None]
    return {'perNote': timing_err, 'maxAbs': max(vals, default=None),
            'neverReached': [k for k, v in timing_err.items() if v is None]}


def evaluate(motion, ctx, mesh=True, mesh_step=1 / 240):   # 1/60 missed a thumb sweeping a key mid-jump
    report = {'thresholds': THRESHOLDS}
    timing = {}
    sch, kb, hands, overlay = ctx['schedule'], ctx['kb'], ctx['hands'], ctx['overlay']
    motion['_dofs'] = {s: np.asarray(v) for s, v in ctx['dofFrames'].items()}
    t0 = motion['t0']; t1 = t0 + motion['step'] * (motion['frameCount'] - 1)
    hs = {s: solver.HandSolver(hands[s], kb, sch, overlay) for s in ('L', 'R')}
    p0 = {}
    for s in ('L', 'R'):   # slip is measured on the skin points the solver anchored at touch
        for nid, (vi, p) in motion['hands'][s]['solveInfo'].get('anchors', {}).items():
            hs[s].anchors[nid] = (vi, np.array(p)); p0[nid] = np.array(p)
    note_by_id = {e['id']: e for evs in sch.key_events.values() for e in evs}
    c = time.perf_counter()
    dense_t = np.arange(t0, t1, DENSE)
    contact, slip = {}, {}
    worst = {'finger': (0, None, None), 'proxy': (0, None, None), 'tip': (0, None, None), 'body': (0, None, None), 'hands': (0, None, None)}
    worst120 = {'proxy': 0.0, 'tip': 0.0}
    for n_i, t in enumerate(dense_t):
        sph = {}
        for s in ('L', 'R'):
            x = sample_dofs(motion, s, t)
            ev = hs[s].evaluate(x, t)
            sph[s] = ev['geometry'][1]
            for f, (nid, err, gap, _, vi, lc) in ev['contact'].items():
                e = note_by_id[nid]
                # slip = drift of the skin point that touched first (the one the solver anchors), from touch to
                # note-off. Following the lowest point at hold start instead counted pad rolling as slip.
                if nid in p0 and t <= e['off']:
                    slip[nid] = max(slip.get(nid, 0.0), float(np.linalg.norm((lc - p0[nid])[[0, 2]])) * 1000)
                if e['on'] <= t <= e['off']:
                    c_ = contact.setdefault(nid, {'maxErrMm': 0.0, 'minGapMm': 1e9, 'maxGapMm': -1e9, 'samples': 0, 'slipMm': 0.0})
                    c_['slipMm'] = slip.get(nid, 0.0)
                    c_['maxErrMm'] = max(c_['maxErrMm'], err * 1000)
                    c_['minGapMm'] = min(c_['minGapMm'], gap * 1000); c_['maxGapMm'] = max(c_['maxGapMm'], gap * 1000)
                    c_['samples'] += 1
            for key, val, info in (('proxy', ev['proxyPen'][0], ev['proxyPen'][1]), ('tip', ev['tipPen'][0], ev['tipPen'][1]), ('body', ev['bodyPen'], None), ('finger', ev['fingerPen'][0], ev['fingerPen'][1])):
                if val > worst[key][0]:
                    worst[key] = (val, round(float(t), 5), dict(info or {}, hand=s))
            if n_i % 4 == 0:
                worst120['proxy'] = max(worst120['proxy'], ev['proxyPen'][0]); worst120['tip'] = max(worst120['tip'], ev['tipPen'][0])
        rL = hs['L'].sph_r; rR = hs['R'].sph_r
        d = np.linalg.norm(sph['L'][:, None] - sph['R'][None], axis=-1) - rL[:, None] - rR[None]
        if -d.min() > worst['hands'][0]:
            worst['hands'] = (float(-d.min()), round(float(t), 5), None)
    timing['proxyDense'] = time.perf_counter() - c
    report['denseSamples'] = len(dense_t)
    report['contactPerNote'] = contact
    report['holdSlipMm'] = max((v['slipMm'] for v in contact.values()), default=0.0)
    report['missingContact'] = [nid for nid, a in motion['assignments'].items() if a.get('finger') and nid not in contact]
    errs = [v['maxErrMm'] for v in contact.values()]
    gaps = [v['minGapMm'] for v in contact.values()] + [v['maxGapMm'] for v in contact.values()]
    report['contactErrorMm'] = {'max': max(errs, default=0), 'mean': float(np.mean(errs)) if errs else 0}
    report['contactSignedGapMm'] = {'min': min(gaps, default=0), 'max': max(gaps, default=0)}
    report['penetrationProxyMm'] = {k: {'depthMm': v[0] * 1000, 't': v[1], 'where': v[2]} for k, v in worst.items()}
    report['penetrationProxyAt120HzOnlyMm'] = {k: v * 1000 for k, v in worst120.items()}
    # note-on timing: when does the lowest tip point reach the fully depressed surface (within 0.3 mm)?
    c = time.perf_counter()
    report['noteOnTimingMs'] = note_on_timing(motion, sch, kb, hands, hs)
    timing['timing'] = time.perf_counter() - c
    # joint limits and smoothness from baked frames
    smooth, limits = {}, {}
    for s in ('L', 'R'):
        X = motion['_dofs'][s]
        lo, hi = hs[s].lo, hs[s].hi
        viol = np.maximum(lo - X, 0) + np.maximum(X - hi, 0)
        limits[s] = {'violations': int((viol[:, 3:] > 1e-6).sum()), 'maxDeg': float(np.degrees(viol[:, 3:].max()))}
        ang = np.degrees(X[:, 3:]); st = motion['step']
        v = np.diff(ang, axis=0) / st; a = np.diff(v, axis=0) / st; j = np.diff(a, axis=0) / st
        wp = X[:, :3]; wv = np.linalg.norm(np.diff(wp, axis=0), axis=1) / st
        wa = np.linalg.norm(np.diff(np.diff(wp, axis=0), axis=0), axis=1) / st ** 2
        smooth[s] = {'angVelDegS': {'max': float(np.abs(v).max()), 'p95': float(np.percentile(np.abs(v), 95))},
                     'angAccDegS2': {'max': float(np.abs(a).max()), 'p95': float(np.percentile(np.abs(a), 95))},
                     'angJerkDegS3': {'max': float(np.abs(j).max()), 'p95': float(np.percentile(np.abs(j), 95))},
                     'wristSpeedMS': {'max': float(wv.max())}, 'wristAccMS2': {'max': float(wa.max())},
                     'maxAccAtT': float(t0 + st * (1 + np.unravel_index(np.abs(a).argmax(), a.shape)[0]))}
    report['jointLimits'] = limits
    report['smoothness'] = smooth
    # exported quaternions vs DOF evaluation (mid-frame samples)
    c = time.perf_counter()
    dev = 0.0
    for t in np.linspace(t0 + motion['step'] * 0.5, t1 - motion['step'], 25):
        pose = sample_motion(motion, t)
        for s in ('L', 'R'):
            pq = quat_fk_positions(hands[s], np.array(motion['rootTranslationM']), pose[s]['forearmTranslationM'], pose[s]['localRotations'])
            m = hands[s].bone_world(sample_dofs(motion, s, t))[:, :3, 3]
            dev = max(dev, float(np.abs(pq - m).max()))
    report['quatVsDofSampleMm'] = dev * 1000
    n = motion['frameCount']
    c2 = time.perf_counter()
    for i in range(n):
        sample_motion(motion, t0 + (i + 0.37) * motion['step'])
    timing['samplePerFrameMsPython'] = (time.perf_counter() - c2) / n * 1000
    # stateless check: same t sampled after a different history gives identical pose
    ta = t0 + 0.4 * (t1 - t0)
    p1 = sample_motion(motion, ta); sample_motion(motion, t1); p2 = sample_motion(motion, ta)
    report['seekDeterministic'] = bool(all(np.array_equal(p1[s]['localRotations'], p2[s]['localRotations']) for s in ('L', 'R')))
    if mesh:
        c = time.perf_counter()
        report['mesh'] = mesh_check(motion, ctx, hs, mesh_step)
        timing['meshCheck'] = time.perf_counter() - c
    report['timing'] = timing
    report['pass'] = verdict(report)
    del motion['_dofs']
    return report


def mesh_check(motion, ctx, hs, step, frame_depths=None):
    sch, kb, hands = ctx['schedule'], ctx['kb'], ctx['hands']
    t0 = motion['t0']; t1 = t0 + motion['step'] * (motion['frameCount'] - 1)
    times = set(np.arange(t0, t1, step).round(6))
    for evs in sch.key_events.values():
        for e in evs:
            times.update([e['on'], e['off'], (e['on'] + e['off']) / 2])
    times = sorted(t for t in times if t0 <= t <= t1)
    out = {'samples': len(times), 'vertices': None, 'collision': {'depthMm': 0.0}, 'contactCompression': {'depthMm': 0.0},
           'case': {'depthMm': 0.0},
           'note': 'hand skin + nail surfaces; compression = playing finger distal/middle skin inside its own key'}
    for s in ('L', 'R'):
        sk = Skin(hands[s])
        out['vertices'] = len(sk.pos)
        for t in times:
            if frame_depths is not None:
                depths=np.zeros(3)
                frame_depths[s,t]=depths
            x = sample_dofs(motion, s, t)
            v = sk.vertices(x)
            low = v[:, 1] < 0.02
            if not low.any():
                continue
            vl, dom = v[low], sk.dominant[low]
            near = kb.near(vl[:, 0].min() - 0.02, vl[:, 0].max() + 0.02)
            ang = sch.angles(near, t)
            sd = kb.signed_distance(vl, np.zeros(len(vl)), near, ang)
            own = {}
            for f in range(5):
                st, info = sch.finger_state(s, f + 1, t)
                if st == 'contact':
                    own[info['key']] = {2 + 3 * f + 1, 2 + 3 * f + 2}
            for kk, ki in enumerate(near):
                col = sd[:, kk]
                bad = col < 0
                if not bad.any():
                    continue
                comp = np.isin(dom, list(own.get(int(ki), set())))
                for name, mask in (('contactCompression', bad & comp), ('collision', bad & ~comp)):
                    if mask.any():
                        d = float(-col[mask].min()) * 1000
                        if frame_depths is not None:
                            column=0 if name=='collision' else 1
                            depths[column]=max(depths[column],d)
                        if d > out[name]['depthMm']:
                            vi = np.nonzero(mask)[0][np.argmin(col[mask])]
                            out[name] = {'depthMm': d, 't': float(t), 'hand': s, 'key': int(ki) + 21,
                                         'bone': hands[s].bone_order[dom[vi]], 'vertexCount': int(mask.sum())}
            bd = kb.body_distance(vl, np.zeros(len(vl)))
            if frame_depths is not None:
                depths[2]=max(0.,-bd.min()*1000)
            if -bd.min() * 1000 > out['case']['depthMm']:
                out['case'] = {'depthMm': float(-bd.min() * 1000), 't': float(t), 'hand': s}
    return out


THRESHOLDS = {
    # chosen before running fixtures; reasons in README
    'contactErrorMm': 1.0,        # ~11% of the 9 mm white-key front travel
    'noteOnTimingMs': 8.4,        # one 120 Hz frame
    'proxyPenetrationMm': 0.5,
    'holdSlipMm': 1.0,            # pad drift on a held key (added after user review: hand slid while holding)
    'meshCollisionMm': 1.0,
    'meshCompressionMm': 2.0,     # pad soft-tissue squash is not modelled; report beyond this
}


def verdict(r):
    v = {}
    v['contact'] = r['contactErrorMm']['max'] <= THRESHOLDS['contactErrorMm'] and not r['missingContact']
    mt = r['noteOnTimingMs']['maxAbs']
    v['timing'] = mt is not None and mt <= THRESHOLDS['noteOnTimingMs'] and not r['noteOnTimingMs']['neverReached']
    v['limits'] = all(h['violations'] == 0 for h in r['jointLimits'].values())
    p = r['penetrationProxyMm']
    v['holdSlip'] = r['holdSlipMm'] <= THRESHOLDS['holdSlipMm']
    v['fingerFinger'] = r['penetrationProxyMm']['finger']['depthMm'] <= THRESHOLDS['proxyPenetrationMm']
    v['proxyCollision'] = max(p['proxy']['depthMm'], p['tip']['depthMm'], p['body']['depthMm'], p['hands']['depthMm']) <= THRESHOLDS['proxyPenetrationMm']
    if 'mesh' in r:
        v['meshCollision'] = r['mesh']['collision']['depthMm'] <= THRESHOLDS['meshCollisionMm'] and r['mesh']['case']['depthMm'] <= THRESHOLDS['meshCollisionMm']
        v['meshCompression'] = r['mesh']['contactCompression']['depthMm'] <= THRESHOLDS['meshCompressionMm']
    v['seek'] = r['seekDeterministic']
    return v
