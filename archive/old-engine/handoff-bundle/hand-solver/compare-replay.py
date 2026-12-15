"""Record auditable before/after fixture results and verify the replay motion contract."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

import numpy as np

from fixtures import fixtures

HERE=Path(__file__).resolve().parent


def joint_metrics(motion):
    result={}
    for side,hand in motion['hands'].items():
        angles=np.degrees(np.asarray(hand['dofs'])[:,3:]);step=motion['step']
        velocity=np.diff(angles,axis=0)/step
        acceleration=np.diff(velocity,axis=0)/step
        jerk=np.diff(acceleration,axis=0)/step
        names=motion['metadata'].get('dofNames',[])
        for column in range(angles.shape[1]):
            name=names[column+3] if len(names)>column+3 else f'DOF{column+3}'
            result[f'{side}:{name}']={
                'speedDegS':float(np.max(np.abs(velocity[:,column]),initial=0)),
                'accelerationDegS2':float(np.max(np.abs(acceleration[:,column]),initial=0)),
                'jerkMaxDegS3':float(np.max(np.abs(jerk[:,column]),initial=0)),
                'jerkP95DegS3':float(np.percentile(np.abs(jerk[:,column]),95)) if len(jerk) else 0.}
    return result


def position_metrics(positions,step):
    velocity=np.diff(np.asarray(positions),axis=0)/step
    acceleration=np.diff(velocity,axis=0)/step
    jerk=np.linalg.norm(np.diff(acceleration,axis=0)/step,axis=1)
    return {'speedMS':float(np.max(np.linalg.norm(velocity,axis=1),initial=0)),
        'accelerationMS2':float(np.max(np.linalg.norm(acceleration,axis=1),initial=0)),
        'jerkMaxMS3':float(np.max(jerk,initial=0)),
        'jerkP95MS3':float(np.percentile(jerk,95)) if len(jerk) else 0.}


def landmark_metrics(motion):
    result={}
    for side,hand in motion['hands'].items():
        # Rig FK places the wrist directly at DOFs[:3]; exported forearm translation is its rendered root.
        result[f'{side}:wrist']=position_metrics(np.asarray(hand['dofs'])[:,:3],motion['step'])
        result[f'{side}:forearmRoot']=position_metrics(hand['forearmTranslationM'],motion['step'])
    return result


def worsened(before,after):
    return [key for key,value in before.items() if after[key]>value*(1+1e-6)+1e-5]


def execution_status(folder,name):
    report=(folder/f'{name}.report.json').exists()
    failure=folder/f'{name}.failure.json'
    if report and failure.exists():
        return {'status':'conflicting_artifacts'}
    if report:
        return {'status':'reported'}
    if failure.exists():
        return {'status':'solver_failed','error':json.loads(failure.read_text())['error']}
    return {'status':'missing'}


def optimizer_status(report):
    records=[row for history in report.get('trajectoryTrace',{}).values() for row in history if 'qpStatus' in row]
    return {'available':bool(records),'statusCounts':dict(Counter(row['qpStatus'] for row in records)),
        'innerSolves':len(records),'notExactlySolved':sum(row['qpStatus']!='solved' for row in records),
        'feasibilityRepairs':sum(row.get('feasibilityRepairScaled',0)>1e-9 for row in records),
        'maxRepairScaled':max((row.get('feasibilityRepairScaled',0) for row in records),default=0),
        'rejectedOuterSteps':sum(not row.get('accepted',False) for row in records)}


def main(folder,baseline=None):
    folder=Path(folder)
    baseline=Path(baseline) if baseline is not None else HERE/'out'
    rows={};execution={}
    for name in fixtures():
        execution[name]={'baseline':execution_status(baseline,name),'candidate':execution_status(folder,name)}
        report_path=folder/f'{name}.report.json'
        if any(value['status']!='reported' for value in execution[name].values()):
            continue
        before=json.loads((baseline/report_path.name).read_text())
        after=json.loads(report_path.read_text())
        assert before['thresholds']==after['thresholds'],'physical thresholds changed between compared corpora'
        original=json.loads((baseline/f'{name}.motion.json').read_text())
        motion=json.loads((folder/f'{name}.motion.json').read_text())
        assert motion['metadata']['calibrationSources']==original['metadata']['calibrationSources']
        assert motion['rootTranslationM']==original['rootTranslationM']
        assert motion['contacts']==original['contacts']
        assert motion['soundEnd']==original['soundEnd']
        assert set(motion['assignments'])==set(original['assignments'])
        for nid,assigned in motion['assignments'].items():
            assert (assigned['hand'],assigned['finger'])==(original['assignments'][nid]['hand'],original['assignments'][nid]['finger'])
        assert len(motion['keys']['anglesRad'])==motion['frameCount']
        assert np.isfinite(motion['keys']['anglesRad']).all()
        for hand in motion['hands'].values():
            assert all(len(hand[k])==motion['frameCount'] for k in ('dofs','localRotations','forearmTranslationM'))
            assert np.isfinite(hand['dofs']).all()
            assert np.isfinite(hand['forearmTranslationM']).all()
            q=np.array(hand['localRotations']).reshape(-1,4)
            assert np.isfinite(q).all() and np.allclose(np.linalg.norm(q,axis=1),1,atol=1e-5)
        def values(r):
            p=r['penetrationProxyMm']
            return {'contactMm':r['contactErrorMm']['max'],'slipMm':r['holdSlipMm'],
                'proxyMm':max(p[k]['depthMm'] for k in ('proxy','tip','finger','body','hands')),
                'meshMm':r['mesh']['collision']['depthMm'],'compressionMm':r['mesh']['contactCompression']['depthMm'],
                'timingMs':r['noteOnTimingMs']['maxAbs'],'failed':[k for k,v in r['pass'].items() if not v],
                'wristAccelerationMS2':max(h['wristAccMS2']['max'] for h in r['smoothness'].values()),
                'wristSpeedMS':max(h['wristSpeedMS']['max'] for h in r['smoothness'].values()),
                'angularAccelerationDegS2':max(h['angAccDegS2']['max'] for h in r['smoothness'].values()),
                'angularJerkP95DegS3':max(h['angJerkDegS3']['p95'] for h in r['smoothness'].values()),
                'angularJerkMaxDegS3':max(h['angJerkDegS3']['max'] for h in r['smoothness'].values())}
        old_joints,new_joints=joint_metrics(original),joint_metrics(motion)
        joints={joint:{'before':value,'after':new_joints[joint],
            'worseMetrics':worsened(value,new_joints[joint])} for joint,value in old_joints.items()}
        old_landmarks,new_landmarks=landmark_metrics(original),landmark_metrics(motion)
        landmarks={name:{'before':value,'after':new_landmarks[name],
            'worseMetrics':worsened(value,new_landmarks[name])} for name,value in old_landmarks.items()}
        old_values,new_values=values(before),values(after)
        motion_metrics=['wristAccelerationMS2','wristSpeedMS','angularAccelerationDegS2','angularJerkP95DegS3','angularJerkMaxDegS3']
        notes={nid:{'before':value,'after':after['contactPerNote'].get(nid),
            'timingBeforeMs':before['noteOnTimingMs']['perNote'].get(nid),
            'timingAfterMs':after['noteOnTimingMs']['perNote'].get(nid)} for nid,value in before['contactPerNote'].items()}
        for note in notes.values():
            note['worseMetrics']=worsened({key:note['before'][key] for key in ['maxErrMm','slipMm']},
                {key:note['after'][key] for key in ['maxErrMm','slipMm']}) if note['after'] is not None else ['missingContact']
            old_t,new_t=note['timingBeforeMs'],note['timingAfterMs']
            if old_t is not None and (new_t is None or abs(new_t)>abs(old_t)*(1+1e-6)+1e-5):
                note['worseMetrics'].append('timingAbsMs' if new_t is not None else 'neverReached')
        rows[name]={'before':old_values,'after':new_values,'joints':joints,'notes':notes,'landmarks':landmarks,
            'landmarksWithRegressions':[name for name,value in landmarks.items() if value['worseMetrics']],
            'optimizerBefore':optimizer_status(before),'optimizerAfter':optimizer_status(after),
            'worseMotionMetrics':worsened({key:old_values[key] for key in motion_metrics},{key:new_values[key] for key in motion_metrics}),
            'jointsWithRegressions':[joint for joint,value in joints.items() if value['worseMetrics']],
            'newFailures':[k for k,v in before['pass'].items() if v and not after['pass'][k]],
            'replaySeconds':after['replayWallS']}
    summary={'complete':len(rows)==len(fixtures()),'fixturesChecked':len(rows),'fixturesExpected':len(fixtures()),
        'execution':execution,
        'candidateAttemptsComplete':all(row['candidate']['status'] in ['reported','solver_failed'] for row in execution.values()),
        'candidateSolverFailures':[name for name,row in execution.items() if row['candidate']['status']=='solver_failed'],
        'baselineSolverFailures':[name for name,row in execution.items() if row['baseline']['status']=='solver_failed'],
        'uncomparedFixtures':[name for name in execution if name not in rows],
        'baselinePassCount':sum(not r['before']['failed'] for r in rows.values()),
        'candidatePassCount':sum(not r['after']['failed'] for r in rows.values()),
        'baselineFolder':str(baseline),'fixturesWithNewFailures':[name for name,row in rows.items() if row['newFailures']],
        'fixturesWithMotionRegressions':[name for name,row in rows.items() if row['worseMotionMetrics']],
        'fixturesWithJointRegressions':[name for name,row in rows.items() if row['jointsWithRegressions']],
        'fixturesWithLandmarkRegressions':[name for name,row in rows.items() if row['landmarksWithRegressions']],
        'fixturesWithNoteRegressions':[name for name,row in rows.items() if any(note['worseMetrics'] for note in row['notes'].values())],
        'candidateFixturesWithInexactInnerSolves':[name for name,row in rows.items() if row['optimizerAfter']['notExactlySolved']],
        'regressionTolerance':'relative 1e-6 plus absolute 1e-5 floating-point tolerance in displayed units; raw before/after retained; physical thresholds unchanged',
        'thresholdPolicy':'unchanged; unreachable contact verdict means detected and reported, not physical contact',
        'fixtures':rows}
    (folder/'comparison.json').write_text(json.dumps(summary,indent=2,allow_nan=False)+'\n')
    lines=['# Replay fixture comparison','',f"Checked {len(rows)}/{len(fixtures())} fixtures; baseline passes {summary['baselinePassCount']}, candidate passes {summary['candidatePassCount']}.",
        '', '| Fixture | Slip before/after mm | Proxy before/after mm | Mesh before/after mm | Remaining failures | New failures |',
        '|---|---|---|---|---|---|']
    for n,r in rows.items():
        a,b=r['before'],r['after']
        lines.append(f"| {n} | {a['slipMm']:.3f} / {b['slipMm']:.3f} | {a['proxyMm']:.3f} / {b['proxyMm']:.3f} | {a['meshMm']:.3f} / {b['meshMm']:.3f} | {', '.join(b['failed']) or 'pass'} | {', '.join(r['newFailures']) or '-'} |")
    lines+=['','## Motion regressions by fixture','',
        '| Fixture | Angular acc before/after °/s² | Jerk p95 before/after °/s³ | Jerk max before/after °/s³ | Wrist acc before/after m/s² | Joints with increases |',
        '|---|---|---|---|---|---|']
    for n,r in rows.items():
        a,b=r['before'],r['after']
        lines.append(f"| {n} | {a['angularAccelerationDegS2']:.0f} / {b['angularAccelerationDegS2']:.0f} | {a['angularJerkP95DegS3']:.0f} / {b['angularJerkP95DegS3']:.0f} | {a['angularJerkMaxDegS3']:.0f} / {b['angularJerkMaxDegS3']:.0f} | {a['wristAccelerationMS2']:.3f} / {b['wristAccelerationMS2']:.3f} | {len(r['jointsWithRegressions'])} |")
    lines+=['','Full per-joint and per-note before/after data are in comparison.json. Physical passes do not certify naturalness.']
    lines+=['','## Execution coverage','',
        '| Fixture | Control | Candidate |','|---|---|---|']
    for name,row in execution.items():
        lines.append(f"| {name} | {row['baseline']['status']} | {row['candidate']['status']} |")
    lines+=['','Solver failures count as attempted cases and remain uncomparable numerically; errors are retained in comparison.json.']
    lines+=['','## Inner solver convergence','',
        '| Fixture | Control status counts | Candidate status counts | Candidate max repair (scaled) |',
        '|---|---|---|---|']
    for name,row in rows.items():
        lines.append(f"| {name} | {json.dumps(row['optimizerBefore']['statusCounts'])} | {json.dumps(row['optimizerAfter']['statusCounts'])} | {row['optimizerAfter']['maxRepairScaled']:.6g} |")
    lines+=['','Timed-out or inaccurate inner solves are measured candidates, not certified optima; resource limits can affect comparisons.']
    lines+=['','## Rendered forearm movement','',
        '| Fixture | Forearm root max acceleration before/after m/s² | Forearm root jerk p95 before/after m/s³ | Landmarks with increases |',
        '|---|---|---|---|']
    for name,row in rows.items():
        roots=[value for key,value in row['landmarks'].items() if key.endswith(':forearmRoot')]
        a=max(value['before']['accelerationMS2'] for value in roots);b=max(value['after']['accelerationMS2'] for value in roots)
        c=max(value['before']['jerkP95MS3'] for value in roots);d=max(value['after']['jerkP95MS3'] for value in roots)
        lines.append(f"| {name} | {a:.3f} / {b:.3f} | {c:.3f} / {d:.3f} | {', '.join(row['landmarksWithRegressions']) or '-'} |")
    (folder/'COMPARISON.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    print(json.dumps({k:v for k,v in summary.items() if k not in ['fixtures','execution']}))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',nargs='?',type=Path,default=HERE/'out-replay-safe')
    parser.add_argument('--baseline',type=Path,help='completed control corpus; default: original out/')
    args=parser.parse_args()
    main(args.folder,args.baseline)
