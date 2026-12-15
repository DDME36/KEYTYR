"""Evaluate a bounded contact correction on saved motion without rerunning trajectory IK.

Writes isolated replay experiments; production motion and solver settings stay intact.
"""
import copy
import argparse
import json
from pathlib import Path
import time

import numpy as np
from scipy.ndimage import gaussian_filter1d

from calibrate import load_overlay
from fixtures import fixtures
from keyboard import Keyboard
from metrics import evaluate
from motion import sample_dofs
from rig import load_hands
from run import classify_contacts
import solver

HERE = Path(__file__).resolve().parent


def correct(hs, times, frames):
    result = frames.copy()
    for i, t in enumerate(times):
        for f in range(5):
            kind, event = hs.s.finger_state(hs.side, f+1, t)
            ramp = 1.
            if kind == 'free':
                ramp = event['pull']
                event = event['approach']
            if event is None or event['id'] not in hs.anchors:
                continue
            before_finger = result[i].copy()
            vertex, anchor = hs.anchors[event['id']]
            rotation, origin = hs.kb.frame(event['key'], hs.s.key_angle(event['key'], t))
            ramp *= 1-solver.smoothstep((t-event['off'])/max(event['end']-event['off'], .001))
            columns = [8+f, 13+3*f, 14+3*f, 15+3*f] + ([28] if f == 0 else [])

            def local(x):
                fk = hs.h.fk(x)
                point = fk['p'][f, 2] + fk['R'][f, 2] @ hs.tips[f][vertex]
                value = rotation.T @ (point-origin)
                cloud = hs.tips[f] @ fk['R'][f, 2].T + fk['p'][f, 2]
                value[1] = ((cloud-origin) @ rotation[:, 1]).min()
                return value

            start = local(result[i])
            target = start.copy()
            desired = anchor.copy()
            # Anchor the tangential skin point, but place the lowest pad surface on the key.
            # Anchored-point height is not pad height when the finger rolls.
            desired[1] = min(start[1], hs.kb.region_lo[event['key']][1] + .0006)
            target += ramp*(desired-start)
            for _ in range(6):
                point = local(result[i])
                error = target-point
                if np.linalg.norm(error) < .00002:
                    break
                fk = hs.h.fk(result[i])
                world = fk['p'][f, 2] + fk['R'][f, 2] @ hs.tips[f][vertex]
                derivative = hs._pj(hs._axes(result[i], fk), world, f, 3)[0]
                jac = rotation.T @ derivative[:, columns]
                cloud = hs.tips[f] @ fk['R'][f, 2].T + fk['p'][f, 2]
                lowest = cloud[np.argmin((cloud-origin) @ rotation[:, 1])]
                jac[1] = rotation[:, 1] @ hs._pj(hs._axes(result[i], fk), lowest, f, 3)[0][:, columns]
                # Preserve pad height more strongly than the two tangential directions.
                weighted = jac*np.array([1., 4., 1.])[:, None]
                rhs = error*np.array([1., 4., 1.])
                step = weighted.T @ np.linalg.solve(weighted@weighted.T+1e-8*np.eye(3), rhs)
                step = np.clip(step, -np.radians(5), np.radians(5))
                before = np.linalg.norm(rhs)
                for scale in (1., .5, .25):
                    trial = result[i].copy()
                    trial[columns] = np.clip(trial[columns]+scale*step, hs.lo[columns], hs.hi[columns])
                    if np.linalg.norm((target-local(trial))*[1,4,1]) < before:
                        result[i] = trial
                        break
                else:
                    break
            # A contact correction must not introduce a new proxy collision elsewhere in the hand.
            def collision(x):
                ev = hs.evaluate(x,t)
                return max(ev['proxyPen'][0],ev['tipPen'][0],ev['fingerPen'][0],ev['bodyPen'])
            allowed = max(.00035,collision(before_finger))
            delta = result[i]-before_finger
            for scale in (1.,.5,.25,0.):
                trial = before_finger+scale*delta
                if collision(trial)<=allowed+1e-9:
                    result[i]=trial
                    break
    assert np.isfinite(result).all()
    return result


def guard_intervals(hs,times,baseline,candidate):
    """Back off corrections whose interpolated spans worsen proxy collision.

    shortcut: checks four samples per bake interval; swept geometry is needed for continuous guarantees.
    """
    delta=candidate-baseline
    scale=np.ones(len(times))
    def penetration(x,t):
        ev=hs.evaluate(x,t)
        return max(ev['proxyPen'][0],ev['tipPen'][0],ev['fingerPen'][0],ev['bodyPen'])
    samples=[]
    for i in range(len(times)-1):
        if np.max(np.abs(delta[i:i+2]))<1e-10:
            continue
        for a in (.0,.25,.5,.75):
            t=times[i]+a*(times[i+1]-times[i])
            base=(1-a)*baseline[i]+a*baseline[i+1]
            samples.append((i,a,t,base,max(.0004,penetration(base,t))))
    for iteration in range(7):
        bad=set()
        for i,a,t,base,allowed in samples:
            x=base+(1-a)*scale[i]*delta[i]+a*scale[i+1]*delta[i+1]
            if penetration(x,t)>allowed+1e-8:
                bad.update((i,i+1))
        if not bad:
            break
        indices=list(bad)
        scale[indices]=scale[indices]*.5 if iteration<5 else 0.
    return baseline+scale[:,None]*delta


def main(names, output=None, interval_guard=False, smoothing_sigma=0):
    kb = Keyboard()
    hands, *_ = load_hands(kb.layout)
    overlay = load_overlay(hands)
    output = Path(output) if output is not None else HERE/'out-replay'
    output.mkdir(exist_ok=True)
    for name in names:
        started = time.perf_counter()
        original = json.loads((HERE/'out'/f'{name}.motion.json').read_text())
        assert original['metadata']['calibrationSources'] == overlay['sources'], 'stale source calibration'
        motion = copy.deepcopy(original)
        fx = fixtures()[name]
        schedule = solver.Schedule(fx['notes'], motion['assignments'], kb)
        original['_dofs'] = {side:np.array(hand['dofs']) for side,hand in original['hands'].items()}
        duration = motion['step']*(motion['frameCount']-1)
        motion['step'] = 1/240
        motion['metadata']['settings']['step'] = motion['step']
        times = motion['t0']+motion['step']*np.arange(round(duration/motion['step'])+1)
        motion['frameCount'] = len(times)
        motion['keys']['anglesRad'] = [[schedule.key_angle(int(key.removeprefix('Key'))-21,t)
            for key in motion['keys']['ids']] for t in times]
        frames = {}
        for side, hand in hands.items():
            hs = solver.HandSolver(hand, kb, schedule, overlay)
            hs.anchors = {key:(v,np.array(p)) for key,(v,p) in motion['hands'][side]['solveInfo'].get('anchors',{}).items()}
            base=np.array([sample_dofs(original,side,t) for t in times])
            frames[side] = correct(hs, times, base)
            if smoothing_sigma:
                delta=gaussian_filter1d(frames[side]-base,sigma=smoothing_sigma,axis=0,mode='nearest')
                frames[side]=np.clip(base+delta,hs.lo,hs.hi)
            if interval_guard:
                frames[side] = guard_intervals(hs,times,base,frames[side])
            trans, quats = zip(*(hand.local_quats(x) for x in frames[side]))
            motion['hands'][side]['dofs'] = frames[side].tolist()
            motion['hands'][side]['forearmTranslationM'] = np.array(trans).tolist()
            motion['hands'][side]['localRotations'] = np.array(quats).reshape(len(times),-1).tolist()
        ctx = {'schedule':schedule,'kb':kb,'hands':hands,'overlay':overlay,'dofFrames':frames}
        report = evaluate(motion, ctx, mesh=True)
        classify_contacts(motion,report,fx.get('expectInfeasible') or name=='unreachable')
        motion.pop('_dofs',None)
        motion['metadata']['experiment'] = 'key-local tangential anchor plus lowest-pad height; approach ramp, collision guard and 240 Hz bake'
        motion['metadata']['intervalGuard'] = interval_guard
        motion['metadata']['correctionSmoothingSigmaFrames'] = smoothing_sigma
        motion['diagnostics'] = {k:report[k] for k in ('contactErrorMm','penetrationProxyMm','jointLimits','noteOnTimingMs','mesh','infeasibleNotes')}
        (output/f'{name}.motion.json').write_text(json.dumps(motion,separators=(',',':'),default=lambda v:v.item()))
        baseline = json.loads((HERE/'out'/f'{name}.report.json').read_text())
        for key in ('expect','solveWallS','notes','durationS'):
            report[key] = baseline[key]
        report['replayWallS'] = time.perf_counter()-started
        (output/f'{name}.report.json').write_text(json.dumps(report,indent=1,default=lambda v:v.item()))
        def measures(r):
            return {'slip':r['holdSlipMm'],'contact':r['contactErrorMm']['max'],
                    'mesh':r['mesh']['collision']['depthMm'],'pass':r['pass']}
        print(json.dumps({'fixture':name,'seconds':round(time.perf_counter()-started,2),
                          'before':measures(baseline),'after':measures(report)},default=lambda v:v.item()),flush=True)


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('names',nargs='*',help='fixture names; default: chord-white left-hand octave')
    parser.add_argument('--all',action='store_true',help='evaluate every saved fixture')
    parser.add_argument('--safe',action='store_true',help='guard interpolated spans and write out-replay-safe')
    parser.add_argument('--smooth',action='store_true',help='smooth correction by sigma=3 frames, guard spans and write out-replay-smooth')
    args=parser.parse_args()
    if args.all and args.names:
        parser.error('choose --all or explicit fixture names')
    names=list(fixtures()) if args.all else args.names or ['chord-white','left-hand','octave']
    unknown=set(names)-set(fixtures())
    if unknown:
        parser.error('unknown fixtures: '+', '.join(sorted(unknown)))
    output=HERE/'out-replay-smooth' if args.smooth else HERE/'out-replay-safe' if args.safe else None
    main(names,output,interval_guard=args.safe or args.smooth,smoothing_sigma=3 if args.smooth else 0)
