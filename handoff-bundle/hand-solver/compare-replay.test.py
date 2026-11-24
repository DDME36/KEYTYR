"""Keep individual joint regressions visible when aggregate physical checks still pass."""
import copy
import importlib.util
import json
from pathlib import Path
import tempfile

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('comparison',HERE/'compare-replay.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
module.fixtures=lambda:{'a':{},'b':{}}
assert not module.worsened({'jerk':0.},{'jerk':7.6e-7}),'do not classify sub-micro floating-point drift as visible shake'
assert module.worsened({'jerk':0.},{'jerk':1.})==['jerk']
status=module.optimizer_status({'trajectoryTrace':{'R':[{'qpStatus':'run time limit reached','feasibilityRepairScaled':2.,'accepted':True},
    {'qpStatus':'solved inaccurate','accepted':False}]}})
assert status['notExactlySolved']==2 and status['maxRepairScaled']==2 and status['feasibilityRepairs']==1
assert status['statusCounts']['solved inaccurate']==1 and not module.optimizer_status({})['available']
position=module.position_metrics([[0,0,0],[1,0,0],[0,0,0],[0,0,0],[0,0,0],[0,0,0]],1.)
assert position['speedMS']==1 and position['accelerationMS2']==2 and position['jerkMaxMS3']==3
hand={'dofs':[[0,0,0,0] for _ in range(6)],'localRotations':[[0,0,0,1] for _ in range(6)],'forearmTranslationM':[[0,0,0] for _ in range(6)]}
motion={'metadata':{'calibrationSources':{'test':'hash'},'dofNames':['x','y','z','testJoint']},'step':.01,'frameCount':6,
    'rootTranslationM':[0,0,0],'contacts':[],'soundEnd':{'note':1},'assignments':{'note':{'hand':'R','finger':1}},
    'keys':{'anglesRad':[[0] for _ in range(6)]},'hands':{'R':hand}}
report={'thresholds':{'contact':1},'penetrationProxyMm':{key:{'depthMm':0} for key in ['proxy','tip','finger','body','hands']},
    'contactErrorMm':{'max':0},'holdSlipMm':0,'mesh':{'collision':{'depthMm':0},'contactCompression':{'depthMm':0}},
    'noteOnTimingMs':{'maxAbs':0,'perNote':{'note':0}},'contactPerNote':{'note':{'maxErrMm':0,'slipMm':0}},
    'pass':{'contact':True,'timing':True},'smoothness':{'R':{'wristAccMS2':{'max':0},'wristSpeedMS':{'max':0},
    'angAccDegS2':{'max':0},'angJerkDegS3':{'p95':0,'max':0}}},'replayWallS':1}
with tempfile.TemporaryDirectory() as directory:
    root=Path(directory);baseline=root/'control';candidate=root/'candidate';baseline.mkdir();candidate.mkdir()
    for name in ['a','b']:
        for folder in [baseline,candidate]:
            (folder/f'{name}.motion.json').write_text(json.dumps(motion))
            (folder/f'{name}.report.json').write_text(json.dumps(report))
    bad=copy.deepcopy(report);bad['pass']['timing']=False;bad['contactPerNote']={}
    (candidate/'a.report.json').write_text(json.dumps(bad))
    changed=copy.deepcopy(motion);changed['hands']['R']['dofs'][3][3]=.1
    changed['hands']['R']['forearmTranslationM'][3][0]=.01
    (candidate/'b.motion.json').write_text(json.dumps(changed))
    bad=copy.deepcopy(report);bad['smoothness']['R']['angJerkDegS3']['max']=1
    (candidate/'b.report.json').write_text(json.dumps(bad))
    module.main(candidate,baseline)
    result=json.loads((candidate/'comparison.json').read_text())
    assert result['complete'] and result['fixturesWithNewFailures']==['a']
    assert result['fixtures']['a']['notes']['note']['after'] is None
    assert result['fixtures']['a']['notes']['note']['worseMetrics']==['missingContact']
    assert result['fixturesWithJointRegressions']==['b'] and result['fixturesWithNoteRegressions']==['a']
    assert result['fixturesWithLandmarkRegressions']==['b']
    assert 'accelerationMS2' in result['fixtures']['b']['landmarks']['R:forearmRoot']['worseMetrics']
    assert 'jerkMaxDegS3' in result['fixtures']['b']['joints']['R:testJoint']['worseMetrics']
    assert 'angularJerkMaxDegS3' in result['fixtures']['b']['worseMotionMetrics']
    (candidate/'b.report.json').unlink();module.main(candidate,baseline)
    assert not json.loads((candidate/'comparison.json').read_text())['complete']
    (candidate/'b.failure.json').write_text(json.dumps({'error':'solver timed out'}))
    module.main(candidate,baseline);result=json.loads((candidate/'comparison.json').read_text())
    assert result['candidateAttemptsComplete'] and result['candidateSolverFailures']==['b'] and not result['complete']
    assert result['uncomparedFixtures']==['b']
    (baseline/'b.report.json').unlink();(baseline/'b.failure.json').write_text(json.dumps({'error':'control failed'}))
    (candidate/'b.failure.json').unlink();(candidate/'b.report.json').write_text(json.dumps(report))
    module.main(candidate,baseline);result=json.loads((candidate/'comparison.json').read_text())
    assert result['baselineSolverFailures']==['b'] and not result['complete']
print('PASS: complete coverage, explicit baseline, missing-note regression, hidden joint jerk peak and partial-set rejection')
