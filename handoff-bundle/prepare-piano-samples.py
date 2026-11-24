"""Fetch a pinned, attributed three-layer Salamander bank for local playback."""

from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
from pathlib import Path
import time
from urllib.parse import quote
from urllib.request import urlopen


COMMIT = '3382bf9496bba2486f5ab0de55a264d1dfc38404'
BASE = f'https://raw.githubusercontent.com/sfzinstruments/SalamanderGrandPiano/{COMMIT}/'
OUT = Path(__file__).resolve().parent / 'piano-audio' / 'salamander'
LAYERS = [(4, 28/127), (9, 68/127), (14, 108/127)]
NAMES = ('C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B')


def fetch(path):
    url = BASE+quote(path)
    for attempt in range(3):
        try:
            return urlopen(url, timeout=45).read()
        except Exception:
            if attempt == 2:
                raise
            time.sleep(attempt+1)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    entries = json.loads(urlopen(f'https://api.github.com/repos/sfzinstruments/SalamanderGrandPiano/contents/Samples?ref={COMMIT}', timeout=30).read())
    source = {entry['name']: entry for entry in entries}
    jobs = []
    for root in range(21, 109, 3):
        name = NAMES[root % 12]+str(root//12-1)
        for layer, velocity in LAYERS:
            jobs.append({'root': root, 'layer': layer, 'velocity': velocity, 'filename': f'{name}v{layer}.flac'})
    noises = [{'kind': 'pedal-down', 'filename': 'pedalD1.flac'}, {'kind': 'pedal-up', 'filename': 'pedalU1.flac'}]

    def download(item):
        item = dict(item)
        name = item['filename'];expected = source[name]
        path = OUT/name
        data = path.read_bytes() if path.exists() else b''
        def valid(payload):
            return payload.startswith(b'fLaC') and len(payload) == expected['size'] and hashlib.sha1(b'blob '+str(len(payload)).encode()+b'\0'+payload).hexdigest() == expected['sha']
        if not valid(data):
            data = fetch('Samples/'+name)
            if not valid(data):
                raise ValueError('Sample content did not match pinned source: '+name)
            temporary = path.with_suffix('.part');temporary.write_bytes(data);temporary.replace(path)
        item.update(file='salamander/'+name, sha256=hashlib.sha256(data).hexdigest(), bytes=len(data))
        return item

    done = []
    with ThreadPoolExecutor(max_workers=5) as pool:
        pending = [pool.submit(download, item) for item in jobs+noises]
        for future in as_completed(pending):
            done.append(future.result())
            if len(done) % 15 == 0 or len(done) == len(pending):
                print(f'Samples checked: {len(done)}/{len(pending)}', flush=True)
    (OUT/'LICENSE').write_bytes(fetch('LICENSE'))
    (OUT/'UPSTREAM-README.md').write_bytes(fetch('README.md'))
    manifest = {
        'version': 1, 'id': 'salamander-v3-three-layer', 'title': 'Salamander Grand Piano v3',
        'author': 'Alexander Holm', 'license': 'CC BY 3.0',
        'licenseUrl': 'https://creativecommons.org/licenses/by/3.0/',
        'sourceUrl': 'https://github.com/sfzinstruments/SalamanderGrandPiano', 'sourceCommit': COMMIT,
        'adaptation': 'Selected original FLAC samples: velocity layers 4, 9 and 14. Custom browser playback; not the upstream SFZ engine.',
        'samples': sorted((item for item in done if 'root' in item), key=lambda item: (item['root'], item['layer'])),
        'noises': sorted((item for item in done if 'kind' in item), key=lambda item: item['kind']),
    }
    assert len(manifest['samples']) == 90 and len(manifest['noises']) == 2
    destination = OUT.parent/'bank.json';temporary = destination.with_suffix('.tmp')
    temporary.write_text(json.dumps(manifest, indent=2)+'\n', encoding='utf-8');temporary.replace(destination)
    (OUT/'ATTRIBUTION.txt').write_text(
        'Salamander Grand Piano v3, by Alexander Holm.\n'
        'Source: https://github.com/sfzinstruments/SalamanderGrandPiano\n'
        f'Pinned source commit: {COMMIT}\n'
        'License: Creative Commons Attribution 3.0 Unported.\n'
        'https://creativecommons.org/licenses/by/3.0/\n'
        'This preview selects layers 4, 9 and 14 plus pedal noises; it uses a custom sample player.\n'
        'No claim of endorsement by the original author. Original audio samples are unmodified.\n', encoding='utf-8')
    print(f'Bank ready: {len(done)} files, {sum(item["bytes"] for item in done)/1e6:.1f} MB', flush=True)


if __name__ == '__main__':
    main()
