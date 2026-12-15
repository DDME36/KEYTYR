"""Generate and benchmark multiple real MIDI songs end-to-end with own_gen.py (--anatomical --hold-lock).

Measures every generated motion with the exact same metrics + Blender 120 Hz triangle checks
used in tasks/test-hold-corpus.py, and summarizes pass/fail status against all 9 target limits.
"""
import argparse
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import time

TASKS = Path(__file__).resolve().parent
ROOT = TASKS.parent
SOLVER = ROOT / 'handoff-bundle/hand-solver'
BAKES = SOLVER / 'runs-generator/out-hthesia'
sys.path.insert(0, str(SOLVER))

from metrics import mesh_check  # noqa: E402
import midi_io  # noqa: E402

SONGS = [
    ('bigass_chorus', r'C:\Users\satay\Downloads\อย่างน้อย_BigAss.mid', 190.0, 196.0),
    ('classical_023', str(ROOT / 'external/for_elise/dataset/023/midi.mid'), 10.0, 16.0),
    ('classical_057', str(ROOT / 'external/for_elise/dataset/057/midi.mid'), 10.0, 16.0),
    ('classical_061', str(ROOT / 'external/for_elise/dataset/061/midi.mid'), 10.0, 16.0),
    ('demo_pop', str(ROOT / 'external/3D-piano-animator/MIDIs/demo_song.mid'), 10.0, 16.0),
]

LIMITS = {
    'holdSlipMm': 1.5,
    'gapAtMidiOnMaxMm': 1.5,
    'externalKeyMm': 1.0,
    'ownKeyMm': 2.0,
    'caseMm': 0.0,
    'sameHand': 0,
    'betweenHands': 0,
    'jointStep120Deg': 8.0,
    'backwardHeldPercent': 0.0,
}


def run_song(song_id, midi_path, start, end, blender, gpu_py, iters, tag, skip_gen=False):
    path = Path(midi_path)
    if not path.exists():
        raise FileNotFoundError(f'Missing MIDI file for {song_id}: {path}')
    ns, _, info = midi_io.read_midi(str(path))
    dur = float(info['durationS'])
    s0 = max(0.0, float(start))
    e0 = min(dur, float(end))
    if e0 <= s0 + 0.5:
        raise ValueError(f'Invalid clamped window [{s0}, {e0}] for {song_id} (duration {dur:.2f} s)')
    name = f'own-multisong-{song_id}-{tag}'
    out_motion = BAKES / f'{name}.motion.json'

    gen_wall = 0.0
    if not skip_gen:
        env = dict(os.environ, OWN_EVAL='0', REFINE_ITERS=str(iters))
        t0 = time.perf_counter()
        subprocess.run(
            [str(gpu_py), str(SOLVER / 'own_gen.py'), str(path), name, f'{s0:g}', f'{e0:g}', '--anatomical', '--hold-lock'],
            cwd=str(ROOT),
            env=env,
            check=True,
        )
        gen_wall = time.perf_counter() - t0

    motion = json.loads(out_motion.read_bytes())
    corpus_mod = runpy.run_path(str(TASKS / 'test-hold-corpus.py'))
    measure = corpus_mod['measure']
    triangles = corpus_mod['triangles']
    audit_fn = corpus_mod['anatomy']['audit']

    # Run measure (same metrics as test-hold-corpus) and anatomy audit for posture extras
    values = measure(motion)
    # Remove any old finger-mesh report so we always read fresh Blender results
    triangles(blender, name, max(1, round(120 * motion['step'])), True)
    mesh = json.loads((TASKS / f'{name}-finger-mesh.json').read_bytes())
    values.update(
        sameHand=mesh['framesWithCrossing'],
        betweenHands=mesh['betweenHands']['framesWithCrossing'],
        meshSamples=mesh['frames'],
        meshStepSeconds=mesh['step'],
    )

    from prepare_baked import BakedSchedule, HandSolver, Keyboard, load_hands, load_overlay
    import numpy as np
    kb = Keyboard()
    hands, *_ = load_hands(kb.layout, motion['metadata']['rigRevision'].rsplit('-', 1)[1])
    overlay = load_overlay(hands)
    sch = BakedSchedule(motion)
    solvers = {s: HandSolver(h, kb, sch, overlay) for s, h in hands.items()}
    poses = {s: np.asarray(h['dofs']) for s, h in motion['hands'].items()}
    extra = audit_fn(json.loads(out_motion.read_bytes()), poses, solvers, sch, kb)

    passed = [k for k, lim in LIMITS.items() if values[k] is not None and values[k] <= lim + 1e-5]
    missed = [k for k, lim in LIMITS.items() if values[k] is not None and values[k] > lim + 1e-5]
    unmeasured = [k for k in LIMITS if values[k] is None]

    # Summarize per-song record (exclude giant per-note dicts from compact summary, keep top worst notes)
    per_note_slip = values.pop('holdPeakByNoteMm', {})
    top_slip = sorted(per_note_slip.items(), key=lambda kv: -kv[1])[:5]
    return {
        'songId': song_id,
        'fixture': name,
        'midi': str(path),
        'window': [round(s0, 3), round(e0, 3)],
        'durationS': round(dur, 3),
        'notesInWindow': len(motion.get('notes', [])),
        'contacts': len(motion.get('contacts', [])),
        'unassigned': sum(1 for a in motion.get('assignments', {}).values() if not a.get('finger')),
        'rig': motion['metadata']['rigRevision'],
        'genWallS': round(gen_wall, 1),
        'metrics': values,
        'postureExtras': {
            'heldAngleP95Deg': extra['heldAngleP95Deg'],
            'allAngleP95Deg': extra['allAngleP95Deg'],
            'readyOffsetMedianMm': extra['readyOffsetMedianMm'],
            'strikeGapMm': extra['strikeGapMm'],
            'fingerAccelP95DegS2': extra['fingerAccelP95DegS2'],
        },
        'topSlipNotesMm': [[k, round(v, 3)] for k, v in top_slip],
        'passedTargets': passed,
        'missedTargets': missed,
        'unmeasured': unmeasured,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('blender', help='Path to Blender executable')
    parser.add_argument('--gpu-python', default=str(ROOT / '.venv-gpu/Scripts/python.exe'))
    parser.add_argument('--iters', type=int, default=350)
    parser.add_argument('--tag', default='v1')
    parser.add_argument('--skip-gen', action='store_true')
    parser.add_argument('--out', default=str(TASKS / 'multi-song-own-benchmark.json'))
    args = parser.parse_args()

    gpu_py = Path(args.gpu_python)
    if not args.skip_gen and not gpu_py.exists():
        raise FileNotFoundError(f'GPU python not found: {gpu_py}')

    rows = []
    for song_id, midi_path, start, end in SONGS:
        print(f'\n=== Benchmarking {song_id} ({start:g}-{end:g} s) ===', flush=True)
        row = run_song(song_id, midi_path, start, end, args.blender, gpu_py, args.iters, args.tag, args.skip_gen)
        rows.append(row)
        m = row['metrics']
        fmt = lambda x: f'{x:.2f}' if x is not None else 'n/a'
        print(
            f"{song_id}: slip={fmt(m['holdSlipMm'])}mm gap={fmt(m['gapAtMidiOnMaxMm'])}mm "
            f"ext={fmt(m['externalKeyMm'])}mm own={fmt(m['ownKeyMm'])}mm case={fmt(m['caseMm'])}mm "
            f"sameH={m['sameHand']} betH={m['betweenHands']} step={fmt(m['jointStep120Deg'])}deg "
            f"back={fmt(m['backwardHeldPercent'])}% "
            f"| missed={row['missedTargets']}",
            flush=True,
        )

    pass_rate = {}
    for k in LIMITS:
        measured = [r for r in rows if k not in r['unmeasured']]
        ok = [r for r in measured if k in r['passedTargets']]
        pass_rate[k] = f'{len(ok)}/{len(measured)}'

    report = {
        'tag': args.tag,
        'iters': args.iters,
        'limits': LIMITS,
        'passRateByMetric': pass_rate,
        'songsPassingAllTargets': [r['songId'] for r in rows if not r['missedTargets']],
        'songs': rows,
    }
    Path(args.out).write_text(json.dumps(report, indent=2))
    print('\n=== Multi-Song Pass Rate ===', flush=True)
    for k, pr in pass_rate.items():
        print(f'  {k}: {pr}', flush=True)
    print('Wrote', args.out, flush=True)


if __name__ == '__main__':
    main()
