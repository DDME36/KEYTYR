"""Verify first-note anticipation changes only approach, not MIDI or later events."""
import importlib.util
from pathlib import Path

import solver
from fixtures import fixtures
from fingering import plan_fingering
from keyboard import Keyboard

spec=importlib.util.spec_from_file_location('trial',Path(__file__).with_name('trial-anticipation.py'))
trial=importlib.util.module_from_spec(spec)
spec.loader.exec_module(trial)
fx=fixtures()['left-hand']
plan=plan_fingering(fx['notes'])
schedule=solver.Schedule(fx['notes'],plan['assignments'],Keyboard())
events=next(events for events in schedule.finger['L'].values() if events)
finger=next(f for f,evs in schedule.finger['L'].items() if evs is events)
first=events[0]
t=first['touch']-.25
kind,old=trial.original_state(schedule,'L',finger,t)
kind,new=trial.anticipated_state(schedule,'L',finger,t)
assert old['approach'] is None and new['approach']['id']==first['id']
assert 0<new['pull']<1 and 0<new['h']<solver.HOVER_M
for t in (first['on'],first['off'],first['end']+.1):
    assert trial.anticipated_state(schedule,'L',finger,t)==trial.original_state(schedule,'L',finger,t)
times=trial.anticipated_times(schedule,'L',first['touch']-.3,4.)
assert times==sorted(set(times)) and first['on'] in times and first['off'] in times
assert all(first['touch']-.3<=t<=4. for t in times)
print('PASS: first-note approach starts early; note-on/off, later states and ordered phase times preserved')
