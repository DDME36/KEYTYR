"""Check repair damage is distinguished from inner-QP and accepted-step changes."""
import importlib.util
from pathlib import Path

spec=importlib.util.spec_from_file_location('summary',Path(__file__).with_name('summarize-stage-diagnostic.py'))
trial=importlib.util.module_from_spec(spec);spec.loader.exec_module(trial)
row={'iteration':0,'qpStatus':'run time limit reached','feasibilityRepairScaled':2,'alpha':.5,
     'stageMetrics':{k:{'temporalCost':v} for k,v in [('before',10),('rawStep',4),('clippedStep',4),('repairedStep',30),('accepted',15)]}}
report={'pass':{'contact':True},'trajectoryTrace':{'R':[row]}}
result=trial.summarize(report)['worstCostIncreaseByStage']
assert result['clippedStep -> repairedStep']['increase']==26
assert result['before -> accepted']['increase']==5
assert result['before -> rawStep']['increase']==-6
assert not trial.summarize(report)['naturalnessAccepted']
print('PASS: stage summary distinguishes QP, repair and accepted trajectory')
