"""Isolated travel/press allocation trial; MIDI times, velocity and fingering stay unchanged."""
import argparse
import importlib.util
import json
from pathlib import Path

import run
import solver
from fixtures import fixtures
from keyboard import Keyboard

OriginalSchedule = solver.Schedule
MIN_PRESS_S = .015


class TravelSchedule(OriginalSchedule):
    def __init__(self, notes, assignments, kb):
        super().__init__(notes, assignments, kb)
        self.travel_changes = []
        by_id = {e['id']: e for events in self.key_events.values() for e in events}
        for side, fingers in self.finger.items():
            for finger, events in fingers.items():
                for previous, event in zip(events, events[1:]):
                    gap = event['on'] - previous['off']
                    if (previous['key'] == event['key'] or gap <= MIN_PRESS_S
                            or event['touch'] - previous['off'] >= solver.MIN_TRAVEL_S):
                        continue
                    press = min(event['on'] - event['touch'], max(MIN_PRESS_S, .3 * gap))
                    touch = event['on'] - press
                    if touch <= event['touch'] + 1e-9:
                        continue
                    self.travel_changes.append({'noteId': event['id'], 'hand': side, 'finger': finger,
                        'oldTouch': event['touch'], 'newTouch': touch, 'previousOff': previous['off']})
                    event['touch'] = by_id[event['id']]['touch'] = touch
        # Recompute the warning from actual trial times; the inherited warning contains the old gap.
        self.warnings = []
        for side, fingers in self.finger.items():
            for finger, events in fingers.items():
                for previous, event in zip(events, events[1:]):
                    travel = event['touch'] - previous['off']
                    if previous['key'] != event['key'] and travel < solver.MIN_TRAVEL_S:
                        self.warnings.append(f"{side} finger {finger}: {previous['id']} -> {event['id']} "
                            f"leaves {1000*travel:.0f} ms travel after experimental press compression; still below design target")


def main(refine=False, polish=False):
    name = 'locked-finger'
    solver.Schedule = TravelSchedule
    try:
        here = Path(__file__).resolve().parent
        if refine or polish:
            source = here / ('out-travel-qp' if polish else 'out-travel')
            output = here / ('out-travel-qp-polish' if polish else 'out-travel-qp')
            source_report = json.loads((source / f'{name}.report.json').read_text())
            spec = importlib.util.spec_from_file_location('travel_qp', here / 'trajectory-qp.py')
            qp = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(qp)
            qp.core.two_tier = qp.two_tier
            qp.core.main([name], 5 if polish else 10, output,
                'Short same-finger travel/press allocation followed by QP 0.6; MIDI timing and velocity unchanged',
                source, revision='travel-qp-0.1')
            # Core's historical report copy uses production IK time; this trial starts from its own raw solve.
            report = json.loads((run.OUT / f'{name}.report.json').read_text())
            motion = json.loads((run.OUT / f'{name}.motion.json').read_text())
            report['solveWallS'] = source_report['solveWallS']
            report['totalRefinementWallS'] = source_report.get('totalRefinementWallS', source_report.get('replayWallS', 0)) + report['replayWallS']
            run.write(name, report, motion)
            return
        run.OUT = here / 'out-travel'
        report, motion = run.run_one(name, fixtures()[name], mesh=True, parallel=False, seed=0)
        motion['metadata']['experiment'] = 'Travel/press allocation: reserve 70% of a short same-finger gap for travel, minimum press 15 ms; MIDI on/off and velocity unchanged'
        schedule = TravelSchedule(fixtures()[name]['notes'], motion['assignments'], Keyboard())
        motion['metadata']['scheduleChanges'] = schedule.travel_changes
        report['experiment'] = motion['metadata']['experiment']
        run.write(name, report, motion)
        print(name, json.dumps(run.fmt(report)), flush=True)
    finally:
        solver.Schedule = OriginalSchedule


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--refine', action='store_true', help='QP-refine existing out-travel without repeating the raw solve')
    group.add_argument('--polish', action='store_true', help='five more QP iterations from out-travel-qp into a separate output folder')
    args = parser.parse_args()
    main(args.refine, args.polish)
