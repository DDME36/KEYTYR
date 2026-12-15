"""Measure feasible fingering alternatives over an entire baked P2 performance."""
import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'handoff-bundle/hand-solver'))
from calibrate import load_overlay
from keyboard import Keyboard
from rig import load_hands
from solver import HandSolver, Schedule
from p2_phrase_fingering import plan_phrase
from p2_key_releases import plan_releases
from p2_transfer_fingering import propose_transfer


def conflicts_after(contacts, proposals):
    assigned={r['note']:(r['hand'],r['finger']) for r in proposals}
    slots={}
    conflicts=[]
    for c in sorted(contacts,key=lambda c:c['phases']['press'][0]):
        slot=assigned.get(c['noteId'],(c['hand'],c['finger']))
        active=[a for a in slots.get(slot,[]) if a['phases']['release'][1]>c['phases']['press'][0]+1e-7]
        conflicts.extend([a['noteId'],c['noteId']] for a in active)
        slots[slot]=[*active,c]
    return conflicts


def main(path, output, rig=None):
    if path.resolve()==output.resolve():
        raise ValueError('Choose a separate file for the plan')
    started=time.perf_counter()
    data=path.read_bytes()
    motion=json.loads(data)
    kb=Keyboard()
    if motion['metadata']['keyboardRevision']!=kb.revision:
        raise ValueError('Keyboard revision differs from the baked performance')
    rig=rig or motion['metadata']['rigRevision'].rsplit('-',1)[-1]
    hands,*_=load_hands(kb.layout,rig)
    overlay=load_overlay(hands)
    schedule=Schedule([],{},kb)
    solvers={s:HandSolver(h,kb,schedule,overlay) for s,h in hands.items()}
    times=motion['t0']+np.arange(motion['frameCount'])*motion['step']
    poses={s:np.array(motion['hands'][s]['dofs']) for s in hands}
    releases=plan_releases(motion['contacts'],times[0],times[-1])
    press_before={c['noteId']:c['phases']['press'][0] for c in motion['contacts']}
    coverage=[]
    changes=plan_phrase(motion,times,poses,hands,solvers,kb,coverage)
    by_id={c['noteId']:c for c in motion['contacts']}
    for change in changes:
        c=by_id[change['note']]
        change.update(hand=c['hand'],time=c['phases']['hold'][0],key=c['keyId'])
        assert motion['assignments'][change['note']]['finger']==change['new']
    attacks=[dict(note=c['noteId'],key=c['keyId'],old=press_before[c['noteId']],new=c['phases']['press'][0],
                  strike=c['phases']['hold'][0]) for c in motion['contacts'] if c['phases']['press'][0]>press_before[c['noteId']]+1e-7]
    transfers=[]
    for group in coverage:
        if not group['feasible']:
            side=group['hand']
            proposal=propose_transfer([by_id[n] for n in group['notes']],hands[side],solvers[side],kb,times,poses[side])
            if proposal:
                transfers.extend(dict(row,hand=side) for row in proposal)
                continue
            # Try handing the start of an arpeggio to the other hand while reserving its held fingers.
            other='L' if side=='R' else 'R'
            notes=[by_id[n] for n in group['notes']]
            for cut in range(1,min(5,len(notes))):
                prefix,rest=notes[:cut],notes[cut:]
                if (side=='R' and max(int(c['keyId'][3:]) for c in prefix)>=min(int(c['keyId'][3:]) for c in rest)) or (side=='L' and min(int(c['keyId'][3:]) for c in prefix)<=max(int(c['keyId'][3:]) for c in rest)):
                    continue
                start,end=prefix[0]['phases']['press'][0],max(c['phases']['release'][1] for c in prefix)
                held=[c for c in motion['contacts'] if c['hand']==other and c['phases']['press'][0]<end and c['phases']['release'][1]>start]
                first=propose_transfer(prefix,hands[other],solvers[other],kb,times,poses[other])
                if not first or any(a['finger']==b['finger'] and by_id[a['note']]['phases']['press'][0]<b['phases']['release'][1] and by_id[a['note']]['phases']['release'][1]>b['phases']['press'][0] for a in first for b in held):
                    continue
                if held and max(abs(row['shiftM']) for row in first)>.008:
                    continue
                second=propose_transfer(rest,hands[side],solvers[side],kb,times,poses[side])
                if second:
                    transfers.extend(dict(row,hand=other) for row in first)
                    transfers.extend(dict(row,hand=side) for row in second)
                    break
    original_notes={n['id']:n for n in motion['notes']}
    blocked=set()
    for r in transfers:
        nid=r['note']
        n=original_notes[nid]
        c=by_id[nid]
        if (n.get('lockedHand') not in (None,r['hand']) or n.get('lockedFinger') not in (None,r['finger'])
                or motion['assignments'][nid].get('status')=='locked' and (r['hand'],r['finger'])!=(c['hand'],c['finger'])):
            blocked.add(nid)
    while True:
        conflicts=conflicts_after(by_id.values(),transfers)
        transferred={r['note'] for r in transfers}
        blocked.update(n for pair in conflicts for n in pair if n in transferred)
        if not blocked:
            break
        # Reverting a phrase can restore an occupied finger which another proposal assumed free.
        rejected={n for group in coverage if blocked.intersection(group['notes']) for n in group['notes']}
        transfers=[r for r in transfers if r['note'] not in rejected]
        blocked.clear()
    report=dict(song=path.name,sourceSha256=hashlib.sha256(data).hexdigest(),
                calibration=overlay['sources'],contactCount=len(by_id),durationSeconds=float(times[-1]-times[0]),
                rig=rig,remainingFingerConflicts=conflicts,transferProposals=transfers,plannedAttacks=attacks,physicalReleases=releases,phraseCoverage=coverage,changes=sorted(changes,key=lambda c:c['time']),wallSeconds=time.perf_counter()-started)
    output.write_text(json.dumps(report,indent=2))
    print(report['contactCount'],len(changes),report['wallSeconds'])


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',nargs='?',type=Path,help='Baked performance to plan, using its own rig')
    parser.add_argument('--output',type=Path)
    parser.add_argument('--rig',choices=('v7','v8'))
    args=parser.parse_args()
    if args.source:
        source=args.source
        output=args.output or ROOT/'tasks'/(source.name.removesuffix('.motion.json')+'-fingering.json')
        main(source,output,args.rig)
    else:
        main(ROOT/'handoff-bundle/hand-solver/runs-generator/out-hthesia/yang-noi-bigass-full-p2.motion.json',
             args.output or ROOT/'tasks/bigass-full-v8-fingering.json',args.rig or 'v8')
