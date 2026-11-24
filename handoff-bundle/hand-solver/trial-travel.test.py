"""Check travel allocation changes physical phases without changing MIDI or locks."""
import copy
import importlib.util
from pathlib import Path

from fixtures import fixtures
from fingering import plan_fingering
from keyboard import Keyboard

spec = importlib.util.spec_from_file_location('trial_travel', Path(__file__).with_name('trial-travel.py'))
trial = importlib.util.module_from_spec(spec)
spec.loader.exec_module(trial)
kb = Keyboard()
for name, fixture in fixtures().items():
    notes = copy.deepcopy(fixture['notes'])
    assignments = plan_fingering(notes)['assignments']
    before_assignments = copy.deepcopy(assignments)
    original = trial.OriginalSchedule(notes, assignments, kb)
    schedule = trial.TravelSchedule(notes, assignments, kb)
    assert notes == fixture['notes'] and assignments == before_assignments
    original_events = {e['id']: e for events in original.key_events.values() for e in events}
    new_events = {e['id']: e for events in schedule.key_events.values() for e in events}
    for nid, event in new_events.items():
        old = original_events[nid]
        assert all(event[k] == old[k] for k in ('on', 'off', 'end', 'key'))
        assert old['touch'] <= event['touch'] < event['on']
    if name == 'locked-finger':
        assert len(schedule.travel_changes) == 1
        change = schedule.travel_changes[0]
        assert change['noteId'] == 'lf-02' and change['finger'] == 2
        assert abs(change['newTouch'] - change['previousOff'] - .035) < 1e-9
        event = next(e for e in schedule.finger['R'][2] if e['id'] == 'lf-02')
        assert event['touch'] == new_events['lf-02']['touch']
        assert abs(event['on'] - event['touch'] - .015) < 1e-9
        assert schedule.finger_state('R', 2, .96)[0] == 'free'
        assert schedule.finger_state('R', 2, .99)[1]['id'] == 'lf-02'
    elif name in ('arpeggio-wide','octave-run'):
        expected = {'ar-05','ar-06'} if name == 'arpeggio-wide' else {f'or-{i:02}' for i in range(2,18)}
        travel = .005 if name == 'arpeggio-wide' else .015
        assert {c['noteId'] for c in schedule.travel_changes} == expected
        for change in schedule.travel_changes:
            assert abs(change['newTouch'] - change['previousOff'] - travel) < 1e-9
        assert all(new_events[n] == original_events[n] for n in new_events.keys()-expected)
    else:
        assert not schedule.travel_changes and new_events == original_events

# Overlapping notes cannot gain travel time by silently shortening their holds.
notes = [{'id':'a','pitch':60,'on':.5,'off':1.,'velocity':.7},
         {'id':'b','pitch':64,'on':.9,'off':1.2,'velocity':.7}]
schedule = trial.TravelSchedule(notes, {n['id']:{'hand':'R','finger':2} for n in notes}, kb)
assert not schedule.travel_changes
print('PASS: locked travel 35 ms, wide arpeggio 5 ms, octave run 15 ms; MIDI, locks and other fixtures preserved')
