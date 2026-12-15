"""planFingering -> solveMotion -> bake -> sampleMotion. Output contract: motion JSON (see README).

The renderer only samples the baked frames (sample_motion); it never runs the optimizer.
"""

import hashlib
import json
import time
from concurrent.futures import ProcessPoolExecutor

import numpy as np
try:
    from scipy.interpolate import PchipInterpolator
except ImportError:
    PchipInterpolator = None

import solver
from calibrate import load_overlay
from fingering import plan_fingering
from keyboard import Keyboard
from rig import DOF_NAMES, I_ABD, I_ARM, I_FLEX, I_POS, I_ROLL, I_WRIST, load_hands

MOTION_VERSION = 1
STEP = 1 / 120


def note_window(notes, schedule):
    touches = [e['touch'] for evs in schedule.key_events.values() for e in evs]
    ends = [e['end'] for evs in schedule.key_events.values() for e in evs]
    return min(touches) - 0.3, max(ends) + 0.3


def sound_ends(notes, pedals):
    """Sound end per note with sustain pedal (CC64 >= 64 on the same channel). Reported only; never used as note-off."""
    out = {}
    for n in notes:
        ch = n.get('channel', 0)
        evs = sorted((p['t'], p['value']) for p in pedals if p.get('channel', 0) == ch and p.get('controller', 64) == 64)
        down = False
        for t, v in evs:
            if t <= n['off']:
                down = v >= 64
        end = n['off']
        if down:
            ups = [t for t, v in evs if t > n['off'] and v < 64]
            end = ups[0] if ups else max(n['off'], evs[-1][0] if evs else n['off'])
        out[n['id']] = end
    return out


def _solve_side(args):
    side, notes, assignments, settings = args
    kb = Keyboard()
    hands, *_ = load_hands(kb.layout)
    overlay = load_overlay(hands)
    sch = solver.Schedule(notes, assignments, kb)
    hs = solver.HandSolver(hands[side], kb, sch, overlay)
    if settings.get('seed'):   # stability tests: perturb the start pose by ~0.2 mm / 0.2 deg
        rng = np.random.default_rng(settings['seed'])
        hs.home = hs.home + rng.normal(size=len(hs.home)) * np.where(np.arange(len(hs.home)) < 3, 2e-4, np.radians(0.2))
    t0, t1 = settings['t0'], settings['t1']
    c0 = time.perf_counter(); p0 = time.process_time()
    if settings.get('generator') == 'procedural':
        import gen.generate as gg
        ts, xs, info = gg.generate_side(hs, t0, t1, settings['step'])
    elif any(sch.finger[side][f] for f in range(1, 6)):
        ts, xs, info = solver.solve_hand(hs, t0, t1)
    else:   # idle hand: one solve at a hover pose
        x, n = hs.solve_at(t0, hs.home, 0.01)
        ts, xs, info = np.array([t0, t1]), np.array([x, x]), {'nfev': n, 'keyframes': 2, 'timing': {}}
    info['wall'] = time.perf_counter() - c0
    # touch anchors (tip-cloud vertex, key-local point): the contract records them and metrics measures slip on them
    info['anchors'] = {nid: [int(vi), np.round(p, 7).tolist()] for nid, (vi, p) in hs.anchors.items()}
    info['cpu'] = time.process_time() - p0
    return side, ts, xs, info


def _bake_chunk(hand, X):
    if hasattr(hand, 'local_quats_batch'):
        tr, q = hand.local_quats_batch(X)
        return list(tr), list(q)
    trans, rots = [], []
    for x in X:
        t_rig, q = hand.local_quats(x)
        trans.append(t_rig); rots.append(q)
    return trans, rots


def bake_changed_frames(motion, poses, hands):
    """Update the edited samples while keeping the quaternion signs in the original take."""
    for side, x in poses.items():
        data = motion['hands'][side]
        changed = x != np.asarray(data['dofs'])
        idx = np.flatnonzero(changed.any(axis=1))
        if len(idx) == 0:
            continue
        if hasattr(hands[side], 'local_quats_batch'):
            trs, qs = hands[side].local_quats_batch(x[idx])
            prev_all = np.asarray(data['localRotations'])
            # Recomputing untouched bones from rounded DOFs introduces tiny
            # changes during a hold. Keep their original serialized values.
            # Match rig.local_quats_batch: forearm, wrist, then 5 x 3 joints.
            dirty = changed[idx]
            arm = dirty[:, I_ARM].any(axis=1)
            translate = arm | dirty[:, I_POS].any(axis=1)
            joints = dirty[:, I_FLEX].copy()
            joints[:, ::3] |= dirty[:, I_ABD]
            joints[:, 0] |= dirty[:, I_ROLL]
            rotate = np.column_stack((arm, dirty[:, I_WRIST].any(axis=1), joints))
            for k_i, i in enumerate(idx):
                q = qs[k_i].round(7)
                previous = prev_all[i].reshape(-1, 4)
                q[(q * previous).sum(-1) < 0] *= -1
                keep = ~rotate[k_i]
                q[keep] = previous[keep]
                data['dofs'][i] = x[i].round(7).tolist()
                if translate[k_i]:
                    data['forearmTranslationM'][i] = trs[k_i].round(6).tolist()
                data['localRotations'][i] = q.ravel().tolist()
            continue
        for i in idx:
            tr, q = hands[side].local_quats(x[i])
            q = np.asarray(q)
            previous = np.asarray(data['localRotations'][i]).reshape(-1, 4)
            q[(q*previous).sum(-1)<0] *= -1
            data['dofs'][i] = x[i].round(7).tolist()
            data['forearmTranslationM'][i] = np.asarray(tr).round(6).tolist()
            data['localRotations'][i] = q.round(7).ravel().tolist()


CROSS_TRIM = True    # see physical_notes
SAME_GAP_S = 0.15     # one finger moving to another key: lift, travel and land
CROSS_GAP_S = 0.09   # key release (solver.TAU_RELEASE 0.04) + press lead (~0.05) must fit before the crossing finger touches


def physical_notes(notes, assignments):
    """Key-release times the hand can actually perform. A note held past the onset of a later note that crosses it in the same
    hand (thumb passing under, finger crossing over) or that reuses its finger is released at that onset; the sound end is
    unchanged (sound_ends uses the MIDI note-off) and the assignment records physicalOff. Returns (notes, trimmed ids)."""
    if not CROSS_TRIM:
        return notes, []
    out = {n['id']: dict(n) for n in notes}
    trimmed = []
    for side, m in (('L', -1), ('R', 1)):
        hn = sorted((n for n in notes if assignments.get(n['id'], {}).get('hand') == side and assignments[n['id']].get('finger')), key=lambda n: n['on'])
        for i, a in enumerate(hn):
            fa = assignments[a['id']]['finger']
            for b in hn[i + 1:]:
                if b['on'] - max(CROSS_GAP_S, SAME_GAP_S) >= out[a['id']]['off']:
                    break
                if b['on'] <= a['on'] + 1e-6:
                    continue
                fb = assignments[b['id']]['finger']
                if fb == fa or (m * (b['pitch'] - a['pitch'])) * (fb - fa) < 0:
                    gap = SAME_GAP_S if fb == fa else CROSS_GAP_S
                    if b['on'] - gap >= out[a['id']]['off']:
                        continue
                    out[a['id']]['off'] = round(max(a['on'] + 0.03, b['on'] - gap), 6)
                    trimmed.append(a['id'])
                    break
    for nid in trimmed:
        assignments[nid]['physicalOff'] = out[nid]['off']
    return [out[n['id']] for n in notes], trimmed


def solve_motion(inp, parallel=True):
    """inp: {'notes', 'pedals', 'settings'} -> motion dict (baked)."""
    timing = {}
    notes, pedals = inp['notes'], inp.get('pedals', [])
    settings = dict(inp.get('settings', {}))
    step = settings.get('step', STEP)
    c = time.perf_counter()
    plan = plan_fingering(notes)
    timing['fingering'] = time.perf_counter() - c
    kb = Keyboard()
    hands, *_ = load_hands(kb.layout)
    overlay = load_overlay(hands)
    pnotes, trimmed = physical_notes(notes, plan['assignments'])
    if trimmed:
        plan['warnings'].append(f"{len(trimmed)} notes released early by the hand (a later note crosses them or reuses the finger); sound end unchanged: " + ', '.join(trimmed[:10]))
    sch = solver.Schedule(pnotes, plan['assignments'], kb)
    t0, t1 = note_window(pnotes, sch)
    t0 = min(t0, settings.get('leadIn', t0))
    settings.update(t0=t0, t1=t1, step=step)
    c = time.perf_counter()
    jobs = [(s, pnotes, plan['assignments'], settings) for s in ('L', 'R')]
    if parallel:
        if settings.get('generator') == 'procedural':   # threads: each hand mostly waits on the shared finger/refine process pool
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(2) as ex:
                results = list(ex.map(_solve_side, jobs))
        else:
            with ProcessPoolExecutor(2) as ex:   # hands are independent solves; time is never split across workers
                results = list(ex.map(_solve_side, jobs))
    else:
        results = [_solve_side(j) for j in jobs]
    timing['ikWall'] = time.perf_counter() - c
    keyframes = {s: (ts, xs, info) for s, ts, xs, info in results}
    c = time.perf_counter()
    times = t0 + step * np.arange(int(np.ceil((t1 - t0) / step)) + 1)
    out_hands, dof_frames, solvers = {}, {}, {}
    for s in ('L', 'R'):
        ts, xs, info = keyframes[s]
        X = xs if (settings.get('generator') and len(ts) == len(times)) else PchipInterpolator(ts, xs, axis=0, extrapolate=False)(np.clip(times, ts[0], ts[-1]))
        hs = solver.HandSolver(hands[s], kb, sch, overlay)
        hs.anchors = {nid: (vi, np.array(p)) for nid, (vi, p) in info.get('anchors', {}).items()}
        if settings.get('generator') != 'procedural':
            X = solver.hold_slip_correct(hs, times, X)
        dof_frames[s] = X
        solvers[s] = hs
    if settings.get('generator') == 'procedural' and settings.setdefault('anticipatePose', True):
        from anticipation import prepare_performance
        anchors = {s: keyframes[s][2]['anchors'] for s in hands}
        dof_frames = prepare_performance(solvers, dof_frames, anchors, sch, kb, times, stabilize_holds=settings.get('stabilizeHolds'),
                                         decision=settings.setdefault('anticipationResult', {}))
    for s in ('L','R'):
        ts, _, info = keyframes[s]
        X = dof_frames[s]
        if settings.get('generator') == 'procedural' and len(X) >= 600:   # frames are independent: bake chunks in the generator's pool
            import gen.generate as gg
            if gg.FINGER_JOBS > 1:
                parts = list(gg._pool().map(_bake_chunk, [hands[s]] * gg.FINGER_JOBS, np.array_split(X, gg.FINGER_JOBS)))
                trans = [t_ for p_ in parts for t_ in p_[0]]; rots = [q_ for p_ in parts for q_ in p_[1]]
            else:
                trans, rots = _bake_chunk(hands[s], X)
        else:
            trans, rots = _bake_chunk(hands[s], X)
        rots = np.array(rots)
        for i in range(1, len(rots)):     # hemisphere continuity for interpolation
            flip = (rots[i] * rots[i - 1]).sum(-1) < 0
            rots[i, flip] *= -1
        out_hands[s] = {'bones': hands[s].bone_order,
                        'forearmTranslationM': np.round(np.array(trans), 6).tolist(),
                        'localRotations': np.round(rots.reshape(len(times), -1), 6).tolist(),
                        'dofs': np.round(X, 7).tolist(),
                        'keyframes': {'t': np.round(ts, 6).tolist(), 'count': len(ts)},
                        'solveInfo': {k: v for k, v in info.items()}}
    key_idx = sch.keys
    key_angles = np.array([[sch.key_angle(int(k), t) for k in key_idx] for t in times]) if len(key_idx) else np.zeros((len(times), 0))
    timing['bake'] = time.perf_counter() - c
    contacts = []
    for s in ('L', 'R'):
        for f in range(1, 6):
            for e in sch.finger[s][f]:
                contacts.append({'noteId': e['id'], 'hand': s, 'finger': f, 'keyId': f'Key{e["key"] + 21}',
                                 'phases': {'approach': [round(e['touch'] - solver.TAU_APPROACH, 6), round(e['touch'], 6)],
                                            'press': [round(e['touch'], 6), e['on']], 'hold': [e['on'], e['off']],
                                            'release': [e['off'], round(e['end'], 6)]},
                                 'contactPoint': 'lowest distal-tip skin point (calibration tip cloud) inside the key contactRegion'})
    src = json.dumps({'notes': notes, 'pedals': pedals}, sort_keys=True).encode()
    motion = {
        'version': MOTION_VERSION,
        'metadata': {'solverVersion': solver.SOLVER_VERSION, 'rigRevision': overlay['rigRevision'],
                     'keyboardRevision': kb.revision, 'calibrationSources': overlay['sources'],
                     'sourceSha256': hashlib.sha256(src).hexdigest(), 'settings': settings,
                     'rotationConvention': 'full local rotation (rest composed with delta), [x,y,z,w], parent-relative as glTF',
                     'rootConvention': 'Piano_<side>_Rig root at rootTranslationM in scene space; forearmTranslationM is the Forearm node translation inside the rig root',
                     'dofNames': list(DOF_NAMES)},
        't0': t0, 'step': step, 'frameCount': len(times),
        'rootTranslationM': kb.layout['handSceneTranslationM'],
        'hands': out_hands,
        'keys': {'ids': [f'Key{k + 21}' for k in key_idx], 'anglesRad': np.round(key_angles, 6).tolist(),
                 'hinge': 'rotation about key-local +X through motion.pivotLocalM; +angle = front edge down'},
        'assignments': plan['assignments'], 'planWarnings': plan['warnings'] + sch.warnings,
        'contacts': contacts,
        'soundEnd': sound_ends(notes, pedals),
        'timing': timing,
    }
    return motion, {'schedule': sch, 'hands': hands, 'kb': kb, 'overlay': overlay, 'keyframes': keyframes, 'dofFrames': dof_frames, 'times': times}


def sample_motion(motion, t):
    """Stateless pose at time t: linear translation, normalised quaternion lerp between baked frames."""
    u = (t - motion['t0']) / motion['step']
    n = motion['frameCount']
    i = int(np.clip(np.floor(u), 0, n - 1)); j = min(i + 1, n - 1); a = float(np.clip(u - i, 0, 1))
    pose = {}
    for s, h in motion['hands'].items():
        ta, tb = np.array(h['forearmTranslationM'][i]), np.array(h['forearmTranslationM'][j])
        qa, qb = np.array(h['localRotations'][i]).reshape(-1, 4), np.array(h['localRotations'][j]).reshape(-1, 4)
        qb = np.where(((qa * qb).sum(-1) < 0)[:, None], -qb, qb)
        q = (1 - a) * qa + a * qb
        q /= np.linalg.norm(q, axis=1, keepdims=True)
        pose[s] = {'forearmTranslationM': (1 - a) * ta + a * tb, 'localRotations': q}
    ka, kb_ = np.array(motion['keys']['anglesRad'][i]), np.array(motion['keys']['anglesRad'][j])
    pose['keys'] = dict(zip(motion['keys']['ids'], (1 - a) * ka + a * kb_))
    return pose


def sample_dofs(motion, side, t):
    """Linear DOF interpolation between baked frames (used by metrics; matches sample_motion to <0.1 mm, checked in metrics)."""
    u = (t - motion['t0']) / motion['step']
    D = motion['_dofs'][side]
    i = int(np.clip(np.floor(u), 0, len(D) - 1)); j = min(i + 1, len(D) - 1); a = float(np.clip(u - i, 0, 1))
    return (1 - a) * D[i] + a * D[j]
