"""Build a single-camera blind review. No server, import map or remote assets needed."""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
preview = runpy.run_path(str(HERE / 'build-touch-preview.py'))
TITLES = dict(titanic='Titanic', bigass='Big Ass', fujii='Fujii Kaze', spirit='Spirited Away')


def window(m, start, end):
    # Preserve the preceding preparation window and sustain. Never re-plan a MIDI excerpt here.
    dt = m['step']
    lo = max(0, math.floor((start-m['t0']-.5)/dt))
    hi = min(m['frameCount'], math.ceil((end-m['t0']+.5)/dt)+1)
    m['t0'] += lo*dt
    m['frameCount'] = hi-lo
    for h in m['hands'].values():
        for key in ('localRotations','forearmTranslationM','dofs'):
            h[key] = h[key][lo:hi]
    m['keys']['anglesRad'] = m['keys']['anglesRad'][lo:hi]
    m['contacts'] = [c for c in m['contacts'] if c['phases']['release'][1] >= m['t0']
                     and c['phases']['press'][0] <= end+.5]
    m['notes'] = [n for n in m['notes'] if n['on'] <= end+.5 and
                  m['soundEnd'].get(n['id'], n['off']) >= m['t0']]
    m['soundEnd'] = {n['id']: m['soundEnd'].get(n['id'], n['off']) for n in m['notes']}
    return m


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('directory', type=Path)
    ap.add_argument('output', type=Path)
    ap.add_argument('--pair', nargs=3, action='append', metavar=('SONG','BASE','CANDIDATE'), default=[])
    ap.add_argument('--ffmpeg', default='ffmpeg')
    args = ap.parse_args()
    manifest = json.loads((args.directory / 'inputs.json').read_text(encoding='utf-8'))
    content, clips = [], []

    def pack(name, data):
        encoded = preview['encode'](data)
        content.append(f'<script type="application/octet-stream" id="{name}">{encoded}</script>')

    def include(key, m, timing):
        data = preview['compact'](m)
        pack(key, data)
        return dict(key=key, lead=timing, hash=sha256(data).hexdigest())

    def add(song, mode, start, end, m, alternate=None, variant='guarded'):
        key = mode + '-' + song + ('' if mode=='viewer' else '-' + variant)
        if any(c['key']==key for c in clips):
            raise ValueError('Duplicate ' + key)
        # Pin the same camera for both versions for the entire passage.
        xs = [d[0] for h in m['hands'].values() for d in h['dofs']]
        base = include(key, m, 1)
        if alternate is None:
            candidate = dict(base, lead='guarded')
        else:
            for field in ('notes','contacts','assignments','pedals','soundEnd','keys','t0','step','frameCount'):
                if m[field] != alternate[field]:
                    raise ValueError(f'{key} changed {field}')
            candidate = include(key+'-alt', alternate, 1)
        clips.append(dict(key=key, title=TITLES[song], mode=mode, variant=variant, start=start, end=end,
                          center=(max(xs)+min(xs))/2, width=max(xs)-min(xs)+.29, takes=[base,candidate]))

    for row in manifest['files']:
        if row['mode'] == 'library':
            raw = (args.directory / row['name']).read_bytes()
            if sha256(raw).hexdigest() != row['sha256']:
                raise ValueError('Changed input ' + row['name'])
            a,b = row['from'],row['to']
            add(row['id'], 'viewer', a,b,window(json.loads(raw),a,b))
    for song, base, candidate in args.pair:
        m = json.loads(Path(base).read_bytes())
        variant = 'phraserebound' if 'phraserebound' in Path(candidate).name else 'phraseflow'
        add(song,'wrist',m['t0'],m['t0']+(m['frameCount']-1)*m['step'],m,
            json.loads(Path(candidate).read_bytes()),variant)
    assets = preview['pack_assets'](pack,args.ffmpeg)
    renderer = preview['bundle_renderer']()
    logo = (preview['BUNDLE']/'brand/keytyr-upright-transparent-256.png').read_bytes()
    license_text = (preview['VENDOR']/'LICENSE-three.txt').read_text(encoding='utf-8')
    html = (HERE/'hand-lab.html').read_text(encoding='utf-8')
    html = html.replace('LOGO_PNG',preview['encode'](logo)).replace('/*CLIPS*/[]',json.dumps(clips))
    html = html.replace('/*ASSETS*/{}',json.dumps(assets)).replace('<!--DATA-->','\n'.join(content))
    html = html.replace('<!--ENGINE-->',f'<!--{license_text}-->\n<script>{renderer}</script>')
    args.output.write_text(html,encoding='utf-8')
    print(len(clips),'pairs',args.output,args.output.stat().st_size,'bytes')


if __name__=='__main__':
    main()
