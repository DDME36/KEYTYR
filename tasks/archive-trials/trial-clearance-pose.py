"""Fit saved contact anchors at one hold frame using bounded NumPy least squares."""
import json
import sys
from pathlib import Path

import numpy as np

root = Path(__file__).resolve().parents[1] / 'handoff-bundle' / 'hand-solver'
sys.path.insert(0, str(root))
from calibrate import load_overlay
from fixtures import fixtures
from keyboard import Keyboard
from motion import sample_dofs
from rig import load_hands
from solver import HandSolver, Schedule

kb = Keyboard()
hands, *_ = load_hands(kb.layout)
overlay = load_overlay(hands)
folder = root / 'out-gen-gap-guard'
results = {}
for name, time in [('octave', .7), ('chord-white', .9)]:
    motion = json.loads((folder / f'{name}.motion.json').read_bytes())
    motion['_dofs'] = {side: np.asarray(hand['dofs']) for side, hand in motion['hands'].items()}
    schedule = Schedule(fixtures()[name]['notes'], motion['assignments'], kb)
    hs = HandSolver(hands['R'], kb, schedule, overlay)
    anchors = motion['hands']['R']['solveInfo']['anchors']
    contacts = []
    for finger, events in schedule.finger['R'].items():
        for event in events:
            if event['on'] <= time <= event['off']:
                vertex, spot = anchors[event['id']]
                key = event['key']
                rotation, origin = kb.frame(key, schedule.key_angle(key, time))
                contacts.append((finger - 1, vertex, origin + rotation @ spot))
    assert len(contacts) >= 2

    def anchor_residual(x):
        pose = hands['R'].fk(x)
        return np.concatenate([
            pose['p'][f, 2] + pose['R'][f, 2] @ hs.tips[f][v] - target
            for f, v, target in contacts
        ])

    def residual(x):
        geometry = hs.evaluate(x, time)
        penetration = [geometry[key][0] for key in ('proxyPen', 'tipPen', 'fingerPen')]
        return np.r_[anchor_residual(x), 4 * np.asarray(penetration)]

    initial = sample_dofs(motion, 'R', time)
    columns = sorted(set(range(8)) | {i for f, _, _ in contacts for i in (8+f, 13+3*f, 14+3*f, 15+3*f)} | {28})
    for coupled in (True, False):
        active = [i for i in columns if not coupled or i not in {15+3*f for f, _, _ in contacts}]
        scale = np.array([.02 if i < 3 else .3 for i in active])
        x = np.clip(initial, hs.lo, hs.hi)

        def constrain(pose):
            if coupled:
                for f, _, _ in contacts:
                    ratio = 1 if f == 0 else .67
                    pip, dip = 14+3*f, 15+3*f
                    pose[pip] = np.clip(pose[pip], max(hs.lo[pip], hs.lo[dip]/ratio), min(hs.hi[pip], hs.hi[dip]/ratio))
                    pose[dip] = ratio * pose[pip]
            return pose

        x = constrain(x)
        for _ in range(100):
            error = residual(x)
            if np.linalg.norm(error) < 1e-6:
                break
            jac = np.column_stack([(residual(constrain(x + np.eye(len(x))[i]*s*1e-5))-error)/1e-5 for i,s in zip(active,scale)])
            delta = np.linalg.lstsq(np.vstack([jac, .003*np.eye(len(active))]), np.r_[-error,np.zeros(len(active))],rcond=None)[0]
            for fraction in (1,.5,.25,.125,.0625):
                trial = x.copy()
                trial[active] += np.clip(delta,-.5,.5)*scale*fraction
                trial = constrain(np.clip(trial,hs.lo,hs.hi))
                if np.linalg.norm(residual(trial)) < np.linalg.norm(error):
                    x = trial
                    break
            else:
                break
        assert np.all(x >= hs.lo-1e-9) and np.all(x <= hs.hi+1e-9)
        row = {'timeS':time,'initialAnchorErrorMm':(1000*np.linalg.norm(anchor_residual(initial).reshape(-1,3),axis=1)).tolist(),
               'fittedAnchorErrorMm':(1000*np.linalg.norm(anchor_residual(x).reshape(-1,3),axis=1)).tolist(),'dofs':x.tolist()}
        results[f'{name}/{coupled}'] = row
        print(name,coupled,row['fittedAnchorErrorMm'])
(folder/'CLEARANCE-POSE-TRIAL.json').write_text(json.dumps(results,indent=2))
