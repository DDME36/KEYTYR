"""Replay the same fixed-finger hold correction on independent baked performances."""
import argparse
from collections import Counter
import contextlib
import hashlib
import io
import json
from pathlib import Path
import runpy
import sys

import numpy as np

TASKS=Path(__file__).resolve().parent
SOLVER=TASKS.parent/'handoff-bundle/hand-solver'
BAKES=SOLVER/'runs-generator/out-hthesia'
sys.path.insert(0,str(SOLVER))
from arrival import landing
from fixtures import fixtures
from fingering import plan_fingering
from midi_io import read_midi
from motion import sample_dofs
from prepare_baked import BakedSchedule, HandSolver, Keyboard, load_hands, load_overlay, main as prepare
from run import write
import run

anatomy=runpy.run_path(str(TASKS/'trial-finger-anatomy.py'))
triangles=runpy.run_path(str(TASKS/'audit-finger-surfaces.py'))['audit']
CASES={
    'bigass': ('yang-noi-bigass-full-p2',57.5,60.5),
    'titanic': ('titanic-60s-v7size-p2',32,35),
    'take112': ('furelise-112-fit',14,17),
}
PATTERNS=('fast-repeat','long-over-short','arpeggio-wide','hand-cross')


def check_score(notes):
    snapshot=json.dumps(notes,sort_keys=True)
    entries=plan_fingering(notes,hold_tolerance=0)['assignments']
    assert snapshot==json.dumps(notes,sort_keys=True) and set(entries)=={n['id'] for n in notes}
    for n in notes:
        for lock,field in [('lockedHand','hand'),('lockedFinger','finger')]:
            if n.get(lock) is not None:
                assert entries[n['id']][field]==n[lock]
    return entries


def score_suite():
    files=sorted((TASKS.parent/'external/for_elise/dataset').glob('*/midi.mid'))
    if not files:
        raise ValueError('No repertoire MIDI files found')
    repertoire={}
    for f in files:
        notes,_,info=read_midi(f)
        entries=check_score(notes)
        flags=[dict(note=n['id'],time=n['on'],pitch=n['pitch'],**entries[n['id']]) for n in notes
               if entries[n['id']]['status'] not in ('ok','locked')]
        repertoire[f.parent.name]=dict(midiSHA256=hashlib.sha256(f.read_bytes()).hexdigest(),
                                       duration=info['durationS'],notes=len(notes),
                                       status=Counter(a['status'] for a in entries.values()),flags=flags)
    patterns=fixtures()
    for case in patterns.values():
        check_score(case['notes'])
    occupancy=runpy.run_path(str(TASKS/'audit-full-p2-contacts.py'))
    physical={}
    for name,_,_ in CASES.values():
        data=(BAKES/(name+'.motion.json')).read_bytes()
        motion=json.loads(data)
        baseline=occupancy['double_booked_presses'](motion['contacts'])
        trial=occupancy['physical_fingering_preview'](motion,0.)
        physical[name]=dict(sourceSHA256=hashlib.sha256(data).hexdigest(),notes=len(motion['notes']),
                            before=baseline,after=trial['candidateConflicts'],unassigned=trial['unassigned'],
                            changedFingers=len(trial['changes']),warnings=trial['warnings'])
    (TASKS/'hold-corpus-score-check.json').write_text(json.dumps(dict(scoreOnly=repertoire,fixtureCount=len(patterns),
                                                                     physicalFingering=physical),indent=2))
    print(len(files),'MIDI performances and',len(patterns),'fixture ID and lock checks')


def measure(m):
    kb=Keyboard()
    hands,*_=load_hands(kb.layout,m['metadata']['rigRevision'].rsplit('-',1)[1])
    overlay=load_overlay(hands)
    schedule=BakedSchedule(m)
    solvers={s:HandSolver(h,kb,schedule,overlay) for s,h in hands.items()}
    poses={s:np.asarray(h['dofs']) for s,h in m['hands'].items()}
    vals=anatomy['audit'](m,poses,solvers,schedule,kb)
    gaps=[]
    note_on={n['id']:n['on'] for n in m['notes']}
    motion=dict(m,_dofs=poses)
    for c in m['contacts']:
        t=note_on[c['noteId']]
        if schedule.times[0]<=t<=schedule.times[-1]:
            s=c['hand']
            _,_,gap=landing(hands[s],sample_dofs(motion,s,t),schedule,kb,c['finger']-1,kb.index(int(c['keyId'][3:])),t)
            gaps.append(1000*gap)
    vals['gapAtMidiOnMaxMm']=max(gaps,default=None)
    vals['midiAttacksMeasured']=len(gaps)
    sample_times=np.arange(schedule.times[0],schedule.times[-1],1/120)
    sample_times=np.r_[sample_times,schedule.times[-1]]
    vals['jointStep120Deg']=max(float(np.abs(np.rad2deg(np.diff([sample_dofs(motion,s,t)[3:] for t in sample_times],axis=0))).max()) for s in hands)
    return {k:vals[k] for k in ('holdSlipMm','gapAtMidiOnMaxMm','midiAttacksMeasured','externalKeyMm','ownKeyMm',
                                 'caseMm','backwardHeldPercent','wristAccelP95MS2','jointStep120Deg','holdPeakByNoteMm','holdsWithoutSample')}


def evaluate(case,blender,candidate=None):
    if case in CASES:
        name,start,end=CASES[case]
        data=(BAKES/(name+'.motion.json')).read_bytes()
        m=anatomy['window'](json.loads(data),start,end)
    else:
        name=case
        data=(BAKES.parent/'out-gen-v13'/(name+'.motion.json')).read_bytes()
        m=json.loads(data)
        # Older fixture bakes store physical events only. Recover their original score by stable note ID.
        score=fixtures()[case]
        m['notes']=score['notes']
        m['pedals']=score.get('pedals',[])
        pitches={n['id']:n['pitch'] for n in m['notes']}
        assert set(pitches)==set(m['assignments']) and all(c['keyId']==f"Key{pitches[c['noteId']]}" for c in m['contacts'])
        start=m['t0']
        end=start+(m['frameCount']-1)*m['step']
    stem=f'hold-corpus-{case}'
    base,after=stem+'-source',stem+'-trial'
    run.OUT=BAKES
    write(base,{'preview':True,'source':name},m)
    if candidate:
        trial=anatomy['window'](json.loads((BAKES/(candidate+'.motion.json')).read_bytes()),start,end)
        after=candidate+'-center'
        write(after,{'preview':True,'source':candidate},trial)
    else:
        with contextlib.redirect_stdout(io.StringIO()):
            prepare(BAKES/(base+'.motion.json'),after,1,steady=True)
        trial=json.loads((BAKES/(after+'.motion.json')).read_bytes())
    for field in ('keys','notes','pedals','step','t0','frameCount'):
        assert m[field]==trial[field],field
    assert m['metadata']['rigRevision']==trial['metadata']['rigRevision']
    def physical(c):
        return c['noteId'],c['hand'],c['keyId'],c['phases']
    assert [physical(c) for c in m['contacts']]==[physical(c) for c in trial['contacts']]
    assignments_equal=m['contacts']==trial['contacts'] and m['assignments']==trial['assignments']
    assert candidate or assignments_equal
    results=[]
    for fixture,motion in [(base,m),(after,trial)]:
        values=measure(motion)
        triangles(blender,fixture,max(1,round(120*motion['step'])),True)
        mesh=json.loads((TASKS/(fixture+'-finger-mesh.json')).read_bytes())
        values.update(sameHand=mesh['framesWithCrossing'],betweenHands=mesh['betweenHands']['framesWithCrossing'],
                      meshSamples=mesh['frames'],meshStepSeconds=mesh['step'])
        results.append(values)
    a,b=results
    # Separate relative regressions from existing absolute quality failures.
    limits={'holdSlipMm':1.5,'gapAtMidiOnMaxMm':1.5,'externalKeyMm':1.,'ownKeyMm':2.,
            'caseMm':0.,'sameHand':0,'betweenHands':0,'jointStep120Deg':8.,'backwardHeldPercent':0.}
    tolerance={'sameHand':0,'betweenHands':0,'caseMm':1e-5}
    regressions=[k for k in limits if b[k] is not None and b[k]>max(a[k],limits[k])+tolerance.get(k,.001)]
    misses=[k for k,x in limits.items() if b[k] is not None and b[k]>x+1e-5]
    unmeasured=[k for k in limits if b[k] is None]
    slip_a,slip_b=a['holdPeakByNoteMm'],b['holdPeakByNoteMm']
    assert slip_a.keys()==slip_b.keys()
    worse=[k for k in slip_b if slip_b[k]>max(limits['holdSlipMm'],slip_a[k])+.1]
    return dict(source=name,sourceSHA256=hashlib.sha256(data).hexdigest(),start=start,end=end,
                rig=m['metadata']['rigRevision'],preservedMidiKeysAndContactTiming=True,assignmentsEqual=assignments_equal,
                input=a,trial=b,regressions=regressions,holdRegressionsOverPointOneMm=worse,missedTargets=misses,unmeasured=unmeasured)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('blender',nargs='?')
    parser.add_argument('--scores-only',action='store_true',help='Check MIDI preservation, assignment coverage and locks without rendering')
    parser.add_argument('--case',choices=(*CASES,*PATTERNS),action='append')
    parser.add_argument('--candidate',help='Measure a previously baked alternate fingering on one of the same music windows')
    parser.add_argument('--check',action='store_true',help='Fail on regressions against the input, including individual holds')
    parser.add_argument('--require-targets',action='store_true',help='Also require all measured targets to pass and at least one MIDI attack')
    args=parser.parse_args()
    if args.scores_only:
        score_suite()
        sys.exit(0)
    if not args.blender:
        parser.error('Provide the Blender executable for the motion and triangle checks')
    if args.candidate and (Path(args.candidate).name!=args.candidate or len(args.case or [])!=1 or args.case[0] not in CASES):
        parser.error('--candidate needs a single music --case and a fixture name')
    failed=[]
    for case in args.case or (*CASES,*PATTERNS):
        result=evaluate(case,args.blender,args.candidate)
        path=TASKS/(args.candidate+'-center-corpus.json' if args.candidate else f'hold-corpus-{case}.json')
        path.write_text(json.dumps(result,indent=2,allow_nan=False))
        print(case,'slip',result['input']['holdSlipMm'],result['trial']['holdSlipMm'],
              'regressions',result['regressions'],'missed targets',result['missedTargets'],flush=True)
        regression=result['regressions'] or result['holdRegressionsOverPointOneMm']
        if ((args.check or args.require_targets) and regression or
                args.require_targets and (result['missedTargets'] or not result['trial']['midiAttacksMeasured'])):
            failed.append(case)
    if failed:
        sys.exit('Motion checks failed: '+', '.join(failed))
