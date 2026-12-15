"""Assess the bounded-smooth corpus once its native worker actually exits."""
import importlib.util,json,hashlib,subprocess,sys,os
from pathlib import Path
HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('supervisor',HERE/'finish-regression-pair.py');helper=importlib.util.module_from_spec(spec);spec.loader.exec_module(helper)
folder=HERE/'out-bounded-smooth-v1';manifest=json.loads((folder/'RUN-MANIFEST.json').read_text());names=manifest['names']
if len(names)!=14 or len(set(names))!=14:raise ValueError('fourteen distinct fixtures required')
state={'stage':'waiting','supervisorPid':os.getpid(),'workerPid':int(sys.argv[1])}
def tick(active):
 state['activeWorkerPids']=active;state['attempts']=helper.attempts(folder,names);helper.write_json(folder/'ASSESSMENT-STATE.json',state)
try:
 state['exitCodes']=helper.wait_control([int(sys.argv[1])],tick);tick([])
 for name,digest in manifest['sourceHashes'].items():
  if hashlib.sha256((HERE/name).read_bytes()).hexdigest()!=digest:raise RuntimeError('source changed: '+name)
 for name,digest in manifest['additionalHashes'].items():
  if hashlib.sha256(Path(name).read_bytes()).hexdigest()!=digest:raise RuntimeError('input changed: '+name)
 if any(value not in ['reported','solver_failed'] for value in state['attempts'].values()):raise RuntimeError('incomplete or ambiguous corpus')
 for label,baseline in [('CONTROL',HERE/'out-regression-qp08-j100'),('ORIGINAL',HERE/'out')]:
  subprocess.run([sys.executable,str(HERE/'compare-replay.py'),str(folder),'--baseline',str(baseline)],check=True)
  (folder/(label+'-COMPARISON.json')).write_bytes((folder/'comparison.json').read_bytes())
  (folder/(label+'-COMPARISON.md')).write_bytes((folder/'COMPARISON.md').read_bytes())
 state['stage']='assessed-not-promoted';state['visualChecked']=False
except Exception as error:
 state['stage']='assessment-error';state['error']=str(error);raise
finally:helper.write_json(folder/'ASSESSMENT-STATE.json',state)
