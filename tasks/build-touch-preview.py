"""Pack the studio renderer, motion comparisons and piano samples in an offline HTML file.

Run with the hand solver Python environment and esbuild (or npm).
Takes come from compare-hand-expression.py. The exported file needs no server.
"""
import argparse
import base64
import gzip
import json
from pathlib import Path
import shutil
import subprocess
import sys

import numpy as np
from scipy.ndimage import gaussian_filter1d

BUNDLE = Path(__file__).resolve().parents[1] / 'handoff-bundle'
SOLVER = BUNDLE / 'hand-solver'
WORKSHOP = BUNDLE / 'hand-workshop'
RIG = WORKSHOP / 'blender-v8'
VENDOR = BUNDLE / 'character-viewer/vendor'
sys.path.insert(0, str(SOLVER))
from prepare_baked import Keyboard, load_hands


def encode(data):
    return base64.b64encode(data).decode('ascii')


def bundle_renderer():
    # Resolve all imports at build time. A local preview must still load in
    # browsers where import maps or data: module URLs are unavailable.
    esbuild = shutil.which('esbuild')
    if esbuild:
        command = [esbuild]
    else:
        npm = shutil.which('npm.cmd') or shutil.which('npm')
        if not npm:
            raise RuntimeError('Install esbuild or npm to build the offline preview')
        command = [npm, 'exec', '--yes', '--prefer-offline', '--package=esbuild@0.25.12', '--', 'esbuild']
    script = subprocess.check_output([
        *command, 'hand-solver/stage-engine.mjs', '--bundle', '--format=iife',
        '--global-name=KeytyrStage', '--target=es2020', '--minify',
        '--alias:three=./character-viewer/vendor/three.module.js',
        '--define:import.meta.url=document.baseURI', '--legal-comments=inline',
    ], cwd=BUNDLE).decode('utf-8')
    if '</script' in script.lower():
        raise ValueError('Unsafe inline script terminator in the bundled renderer')
    return script


def compact(m):
    result = {k: m[k] for k in ('t0', 'step', 'frameCount', 'rootTranslationM', 'notes',
                                  'contacts', 'keys', 'soundEnd', 'pedals')}
    result['hands'] = {s: {k: h[k] for k in ('bones', 'forearmTranslationM', 'localRotations')}
                       for s, h in m['hands'].items()}
    return gzip.compress(json.dumps(result, separators=(',', ':')).encode(), compresslevel=5, mtime=0)


def pads(m, hands, offsets):
    tracks = {}
    for s, hand in hands.items():
        points = []
        for x in np.asarray(m['hands'][s]['dofs']):
            fk = hand.fk(x)
            points.append(fk['p'][:, 2] + (fk['R'][:, 2] @ offsets[s][:, :, None])[..., 0])
        tracks[s] = np.asarray(points)
    return tracks


def highlights(m, before, after):
    # Seek to a sustained visible difference in the run-up to a real strike.
    dt = m['step']
    times = m['t0'] + dt * np.arange(m['frameCount'])
    scores = {s: gaussian_filter1d(np.linalg.norm(after[s] - before[s], axis=-1), .045/dt, axis=0)
              for s in before}
    best = {}
    for c in m['contacts']:
        s, f = c['hand'], c['finger']
        t = c['phases']['press'][0]
        a, b = times.searchsorted([max(t-.35, times[0]+.15), min(t-.05, times[-1]-.15)])
        if b <= a:
            continue
        i = a + np.argmax(scores[s][a:b, f-1])
        score = float(scores[s][i, f-1])
        if s not in best or best[s]['score'] < score:
            best[s] = dict(finger=f, score=score, time=round(float(times[i]), 5), hand=s)
    return best


def pack_assets(pack, ffmpeg, base=4):
    """Share the exact same hand rig, keyboard and piano samples across offline reviews."""
    assets = {}
    for path in [WORKSHOP / 'keyboard-layout-v2.json', RIG / f'hands-natural{base}.rig.json',
                 RIG / f'hands-natural{base}.glb', *sorted(RIG.glob('natural4-*.png'))]:
        assets[path.name] = {'.glb': 'model/gltf-binary', '.json': 'application/json',
                             '.png': 'image/png'}[path.suffix]
        pack(path.name, path.read_bytes())

    bank = BUNDLE / 'piano-audio/salamander'
    for pitch in range(21, 109, 3):
        key = ['C', 'D#', 'F#', 'A'][(pitch % 12)//3] + str(pitch//12-1)
        sample = bank / (key + 'v9.flac')
        audio = subprocess.check_output([ffmpeg, '-v', 'error', '-i', str(sample),
                                         '-t', '6', '-ac', '1', '-ar', '32000', '-b:a', '80k',
                                         '-f', 'mp3', 'pipe:1'])
        pack(f'p{pitch}', audio)
    return assets


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('directory', type=Path)
    ap.add_argument('output', type=Path)
    ap.add_argument('--ffmpeg', default='ffmpeg')
    group = ap.add_mutually_exclusive_group()
    group.add_argument('--models', action='store_const', const=5, help='Compare Natural 4 and 5 with identical motion')
    group.add_argument('--natural6', dest='models', action='store_const', const=6,
                       help='Compare Natural 5 and 6 with identical motion')
    args = ap.parse_args()
    renderer = bundle_renderer()
    data = []

    def pack(name, content):
        data.append(f'<script id="{name}" type="application/octet-stream">{encode(content)}</script>')

    base = args.models - 1 if args.models else 4
    assets = pack_assets(pack, args.ffmpeg, base)
    if args.models:
        for suffix, mime in [('glb','model/gltf-binary'), ('rig.json','application/json')]:
            path = RIG / (f'hands-natural{args.models}.' + suffix)
            assets[path.name] = mime
            pack(path.name, path.read_bytes())
        info = {song: {} for song in ('titanic', 'spirit', 'bigass', 'fujii')}
    else:
        info = json.loads((args.directory / 'feel-results.json').read_bytes())
    hands = load_hands(Keyboard().layout, 'v8')[0]
    rig = json.loads((RIG / f'hands-natural{base}.rig.json').read_bytes())
    offsets = {s: np.array([rig['hands'][s]['fingers'][str(f)]['padOffsetDistalLocal']
                            for f in range(1, 6)]) for s in 'LR'}
    for song, styles in info.items():
        if args.models:
            m = json.loads((args.directory / f'{song}-feel-natural.motion.json').read_bytes())
            pack(song+'-off', compact(m))
            points = pads(m, hands, offsets)
            # Move the camera with the hand as a whole. Both panes share this track.
            styles['off'] = dict(camera={
                s: gaussian_filter1d(p.mean(axis=1), .095/m['step'], axis=0).round(5).tolist()
                for s, p in points.items()})
            focus = {}
            for s in points:
                events = [c for c in m['contacts'] if c['hand'] == s]
                if not events:
                    continue
                c = max(events, key=lambda c: c['phases']['hold'][1]-c['phases']['hold'][0])
                focus[s] = dict(hand=s, time=c['phases']['hold'][0], finger=c['finger'], score=0)
            styles['natural'] = dict(focus=focus)
            continue
        for style in ['off', *[s for s in styles if s != 'off']]:
            m = json.loads((args.directory / f'{song}-feel-{style}.motion.json').read_bytes())
            pack(f'{song}-{style}', compact(m))
            if style == 'off':
                before = pads(m, hands, offsets)
                track = {s: gaussian_filter1d(p.mean(axis=1), .18/m['step'], axis=0).round(5).tolist()
                         for s, p in before.items()}
                styles[style]['camera'] = track
            else:
                styles[style]['focus'] = highlights(m, before, pads(m, hands, offsets))
        print(song, styles['natural']['focus'], flush=True)

    html = Path(__file__).with_name('touch-preview.html').read_text(encoding='utf-8')
    html = html.replace('<!--DATA-->', '\n'.join(data))
    html = html.replace('/*ASSETS*/{}', json.dumps(assets)).replace('/*INFO*/{}', json.dumps(info))
    html = html.replace('LOGO_PNG', encode((BUNDLE / 'brand/keytyr-upright-transparent-256.png').read_bytes()))
    html = html.replace('<!--LICENSE-->', '<!--\n' + (VENDOR/'LICENSE-three.txt').read_text() + '\n-->')
    html = html.replace('<!--RENDERER-->', '<script>' + renderer + '</script>')
    args.output.write_text(html, encoding='utf-8')
    print(args.output, args.output.stat().st_size, 'bytes')


if __name__ == '__main__':
    main()
