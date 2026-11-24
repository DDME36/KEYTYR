"""Measure joint velocity, acceleration, and jerk in an exported browser trace."""

import json
from pathlib import Path
import sys
import numpy as np


def analyze(frames):
    speeds = {}
    for previous, current in zip(frames, frames[1:]):
        dt = current['dt']
        if dt <= 0 or current['time'] < previous['time']:
            continue
        for name, values in current['joints'].items():
            if name not in previous['joints']:
                continue
            a, b = np.asarray(values), np.asarray(previous['joints'][name])
            cosine = abs(np.dot(a, b)) / max(1e-12, np.linalg.norm(a) * np.linalg.norm(b))
            speed = np.degrees(2 * np.arccos(np.clip(cosine, 0, 1))) / dt
            speeds.setdefault(name, []).append((speed, dt))
    result = {}
    for name, values in speeds.items():
        velocity, dt = np.array(values).T
        acceleration = np.diff(velocity) / dt[1:]
        jerk = np.diff(acceleration) / dt[2:]
        result[name] = {'peak_deg_per_s': float(max(velocity)), 'p95_deg_per_s': float(np.percentile(velocity, 95)),
                        'peak_acceleration': float(max(abs(acceleration), default=0)),
                        'peak_jerk': float(max(abs(jerk), default=0))}
    gaps = [np.linalg.norm(contact['error']) * 1000 for frame in frames for contact in frame.get('contacts', [])]
    return {'joints': result, 'contact_samples': len(gaps),
            'contact_median_mm': float(np.median(gaps)) if gaps else None,
            'contact_p95_mm': float(np.percentile(gaps, 95)) if gaps else None}


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('Usage: python analyze-joints.py <joint-trace.json>')
    print(json.dumps(analyze(json.loads(Path(sys.argv[1]).read_text())['frames']), indent=2))
