import importlib.util,json
from pathlib import Path
import numpy as np
root=Path(__file__).resolve().parent;spec=importlib.util.spec_from_file_location('diagnostic',root/'trial-stage-diagnostic.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
folder=root/'out-stage-diagnostic-v1';rows={}
for f in folder.glob('*.smooth-peak-line.npz'):
 stem=f.name.removesuffix('.smooth-peak-line.npz');name=stem.removesuffix('-repair')
 with np.load(folder/(stem+'.problem.npz'),allow_pickle=False) as z:d={k:z[k] for k in z.files}
 with np.load(f,allow_pickle=False) as z:step=z['candidateStep']
 motion=json.loads((root/'out'/(name+'.motion.json')).read_text());alpha=float(d['alpha'])
 old=m.stage_metrics(d['current']+alpha*d['repairedStep'],d['reference'],motion['step']);new=m.stage_metrics(d['current']+alpha*step,d['reference'],motion['step'])
 rows[name]={'old':old,'new':new,'p95RegressingAngularIndices':np.flatnonzero(np.array(new['angularJerkP95PerDof'])>np.array(old['angularJerkP95PerDof'])*(1+1e-6)+1e-5).tolist(),'peakRegressingAngularIndices':np.flatnonzero(np.array(new['angularJerkMaxPerDof'])>np.array(old['angularJerkMaxPerDof'])*(1+1e-6)+1e-5).tolist()}
 print(name,'p95 regressions',rows[name]['p95RegressingAngularIndices'],'peak regressions',rows[name]['peakRegressingAngularIndices'],flush=True)
(folder/'SMOOTH-PEAK-LINE-JOINTS.json').write_text(json.dumps(rows,indent=2),encoding='utf-8')
