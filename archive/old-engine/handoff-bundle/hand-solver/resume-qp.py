"""Continue the failed chord-shapes trial from verified NPZ checkpoints, not repeated IK."""
import hashlib
import importlib.util
import json
from pathlib import Path

import numpy as np

HERE=Path(__file__).resolve().parent


def read_checkpoint(path,times,shape):
    with np.load(path,allow_pickle=False) as saved:
        dofs=saved['dofs'].copy();extra=saved['extra'].copy()
        if saved['times'].shape!=times.shape or not np.allclose(saved['times'],times,rtol=0,atol=1e-10):
            raise ValueError('checkpoint times differ from input motion')
        if dofs.shape!=shape or not np.isfinite(dofs).all():
            raise ValueError('invalid checkpoint DOFs')
        if not np.isfinite(extra).all() or np.any(extra<=times[0]) or np.any(extra>=times[-1]):
            raise ValueError('invalid checkpoint adaptive times')
        trace=json.loads(str(saved['trace']))
        if not isinstance(trace,list) or not trace:
            raise ValueError('checkpoint has no iteration history')
    return {'dofs':dofs,'extra':extra,'trace':trace}


def main():
    name='chord-shapes';parent=HERE/'out-trajectory-qp-v6-all';output=HERE/'out-trajectory-qp-resumed'
    manifest=json.loads((parent/'RUN-MANIFEST.json').read_text())
    source=HERE/'out'/f'{name}.motion.json'
    if hashlib.sha256(source.read_bytes()).hexdigest()!=manifest['inputHashes'][source.name]:
        raise ValueError('original input changed since the failed run')
    spec=importlib.util.spec_from_file_location('resumed_qp',HERE/'trajectory-qp.py')
    qp=importlib.util.module_from_spec(spec);spec.loader.exec_module(qp)
    core=qp.core
    core.two_tier=lambda *args:qp.two_tier(*args,qp_time_limit=120,repair_time_limit=120)
    original_refine=core.refine
    checkpoints={}
    def resumed(hs,times,initial,iterations,checkpoint=None):
        path=parent/f'{name}-{hs.side}.checkpoint.npz'
        state=read_checkpoint(path,times,initial.shape)
        if np.any(state['dofs']<hs.lo-1e-6) or np.any(state['dofs']>hs.hi+1e-6):
            raise ValueError('checkpoint exceeds current anatomical bounds')
        checkpoints[hs.side]={'path':str(path),'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
            'iterationsAlreadySaved':len(state['trace'])}
        provenance['checkpoints']=checkpoints
        (output/'RUN-MANIFEST.json').write_text(json.dumps(provenance,indent=2)+'\n',encoding='utf-8')
        if hs.side=='L' and state['trace'][-1]['denseViolationMm']<=.02:
            print('Resume: reuse left-hand checkpoint; dense constraints already within target',flush=True)
            return state['dofs'],state['trace']
        return original_refine(hs,times,initial,iterations,checkpoint,resume=state)
    core.refine=resumed
    output.mkdir(exist_ok=True)
    provenance={'status':'running','parentRun':str(parent),'sourceMotionSha256':hashlib.sha256(source.read_bytes()).hexdigest(),
        'additionalIterations':5,'revision':'trajectory-qp-resumed-0.7-budget120',
        'qpTimeLimitS':120,'repairTimeLimitS':120,
        'sourceHashes':{f:hashlib.sha256((HERE/f).read_bytes()).hexdigest() for f in ['resume-qp.py','trajectory-lp.py','trajectory-qp.py']}}
    (output/'RUN-MANIFEST.json').write_text(json.dumps(provenance,indent=2)+'\n',encoding='utf-8')
    try:
        core.main([name],5,output,'Resume verified failed-run DOFs, adaptive times and history; keep original reference/anchors/MIDI',
            HERE/'out',revision='trajectory-qp-resumed-0.7-budget120')
        provenance['status']='completed'
        motion=json.loads((output/f'{name}.motion.json').read_text())
        motion['metadata']['checkpointSources']=checkpoints
        report=json.loads((output/f'{name}.report.json').read_text())
        core.run.write(name,report,motion)
    except Exception as error:
        provenance['status']='failed';provenance['error']=str(error)
        raise
    finally:
        provenance['checkpoints']=checkpoints
        (output/'RUN-MANIFEST.json').write_text(json.dumps(provenance,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
