"""Audit free-pad clearance against the exact source take at 120 Hz."""
import argparse
import json
import runpy
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parent
audit = runpy.run_path(str(ROOT/'audit-standard-anticipation.py'))
mesh = runpy.run_path(str(ROOT/'audit-p2-preview-mesh.py'))


def inspect(prefix, candidate):
    folder = audit['SOLVER']/'runs-generator/out-hthesia'
    kb = audit['Keyboard']()
    hands,*_ = audit['load_hands'](kb.layout)
    audit['load_overlay'](hands)
    report = {}
    for variant in ('restrike',candidate):
        m = json.loads((folder/f'{prefix}-{variant}.motion.json').read_bytes())
        if variant=='restrike':
            source = m
        assert all(m[k]==source[k] for k in ('notes','pedals','assignments','contacts','keys'))
        m['_dofs'] = {s:np.array(h['dofs']) for s,h in m['hands'].items()}
        dt = m['step']
        times = m['t0']+np.arange(m['frameCount'])*dt
        acc = []
        for side,x in m['_dofs'].items():
            ref = np.array(source['hands'][side]['dofs'])
            if candidate=='freepad':
                assert np.array_equal(ref[:,:13],x[:,:13])
            acc.extend(np.abs(np.diff(x[:,13:],axis=0,n=2)).ravel()*180/np.pi/dt**2)
            for c in m['contacts']:
                if c['hand']!=side: continue
                mask=(times>=c['phases']['press'][0])&(times<=c['phases']['release'][1])
                j=13+3*(c['finger']-1)
                if candidate=='freepad':
                    assert np.array_equal(x[mask,j:j+3],ref[mask,j:j+3])
        metrics = mesh['mesh_check'](m,dict(schedule=mesh['BakedSchedule'](m),kb=kb,hands=hands),None,1/120)
        report[variant] = dict(**audit['measure'](m,kb,hands),fingerAccelP95DegS2=float(np.percentile(acc,95)),
                               collision=metrics['collision'],compression=metrics['contactCompression'],case=metrics['case'])
    print(prefix,[(r['collision']['depthMm'],r['fingerAccelP95DegS2']) for r in report.values()],flush=True)
    (ROOT/f'{prefix}-{candidate}-audit.json').write_text(json.dumps(report,indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('prefix')
    parser.add_argument('--candidate',choices=('freepad','footprint','padcombined','skinfit-trial','softskin-trial','holdstable','holdwrist'),default='freepad')
    args=parser.parse_args()
    inspect(args.prefix,args.candidate)
