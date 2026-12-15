import importlib.util,json
from pathlib import Path
import numpy as np
root=Path('handoff-bundle/hand-solver');spec=importlib.util.spec_from_file_location('line',root/'trial-peak-line.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
folder=root/'out-stage-diagnostic-v1'; rows={}
for file in folder.glob('*.smooth-repair.npz'):
 stem=file.name.removesuffix('.smooth-repair.npz')
 with np.load(folder/(stem+'.problem.npz'),allow_pickle=False) as z:d={k:z[k] for k in z.files}
 with np.load(file,allow_pickle=False) as z:c=z['candidateStep']
 result,report=m.repair(d,c);rows[stem]=report
 np.savez_compressed(folder/(stem+'.smooth-peak-line.npz'),candidateStep=result)
 print(stem,report['fractionTowardCandidate'],report['costReductionPercent'],flush=True)
(folder/'SMOOTH-PEAK-LINE-ASSESSMENT.json').write_text(json.dumps(rows,indent=2),encoding='utf-8')
