"""Expose where temporal cost increases; do not turn diagnostic flags into acceptance."""
import argparse
import json
from pathlib import Path


def summarize(report):
    stages={}
    for side,trace in report.get('trajectoryTrace',{}).items():
        for row in trace:
            metrics=row.get('stageMetrics',{})
            for first,last in [('before','rawStep'),('rawStep','clippedStep'),('clippedStep','repairedStep'),('before','accepted')]:
                if first not in metrics or last not in metrics:continue
                a=metrics[first]['temporalCost'];b=metrics[last]['temporalCost']
                key=first+' -> '+last;increase=b-a
                record={'hand':side,'iteration':row['iteration'],'beforeCost':a,'afterCost':b,'increase':increase,
                    'ratio':b/a if a>1e-12 else None,'qpStatus':row['qpStatus'],
                    'repairDistance':row['feasibilityRepairScaled'],'alpha':row['alpha']}
                if key not in stages or increase>stages[key]['increase']:stages[key]=record
    return {'physicalPass':all(report['pass'].values()),'failedPhysicalChecks':[k for k,v in report['pass'].items() if not v],
        'worstCostIncreaseByStage':stages,'naturalnessAccepted':False}


def main(folder):
    rows={file.name.removesuffix('.report.json'):summarize(json.loads(file.read_text())) for file in folder.glob('*.report.json')}
    failures={file.name:json.loads(file.read_text()) for file in folder.glob('*.failure.json')}
    result={'reported':len(rows),'failures':failures,'fixtures':rows,'scope':'partial until fourteen unambiguous outcomes; cost change alone is not visual/physical acceptance'}
    (folder/'STAGE-ASSESSMENT.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'reported':len(rows),'failures':len(failures),'output':str(folder/'STAGE-ASSESSMENT.json')}))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('folder',type=Path);main(parser.parse_args().folder)
