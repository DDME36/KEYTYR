"""Isolated first-note approach trial; leaves production scheduling and outputs unchanged."""
import json
from pathlib import Path
import sys

import solver
import run
from fixtures import fixtures

FIRST_APPROACH_S=.30
original_state=solver.Schedule.finger_state
original_times=solver.Schedule.keyframe_times


def anticipated_state(schedule,side,finger,t):
    kind,info=original_state(schedule,side,finger,t)
    events=schedule.finger[side][finger]
    if kind!='free' or not events:
        return kind,info
    first=events[0]
    if not first['touch']-FIRST_APPROACH_S<=t<first['touch']:
        return kind,info
    amount=solver.smoothstep((first['touch']-t)/FIRST_APPROACH_S)
    return kind,{**info,'approach':first,'pull':float(1-amount),'h':solver.HOVER_M*float(amount)}


def anticipated_times(schedule,side,t0,t1):
    times=set(original_times(schedule,side,t0,t1))
    for events in schedule.finger[side].values():
        if events:
            for lead in (FIRST_APPROACH_S,FIRST_APPROACH_S*2/3,FIRST_APPROACH_S/3):
                t=events[0]['touch']-lead
                if t0<=t<=t1:
                    times.add(t)
    return sorted(times)


if __name__=='__main__':
    solver.Schedule.finger_state=anticipated_state
    solver.Schedule.keyframe_times=anticipated_times
    run.OUT=Path(__file__).resolve().parent/'out-anticipation'
    for name in sys.argv[1:] or ['chord-white']:
        report,motion=run.run_one(name,fixtures()[name],mesh=True,parallel=False,seed=0)
        motion['metadata']['experiment']='First-note approach .30 s with intermediate keyframes; later notes retain original scheduling'
        report['experiment']=motion['metadata']['experiment']
        run.write(name,report,motion)
        print(name,json.dumps(run.fmt(report)),flush=True)
