"""Pack a KEYTYR hand GLB smaller without changing how it looks (user 2026-11-26: smaller files before the .exe).

The pose correctives (morph targets: 19 per hand, ~70 % of the 41 MB file) were stored for every vertex, though each
moves only the skin around one joint. They are rewritten as glTF sparse accessors: only the vertices a target moves.
A position delta of at most 1e-7 m (0.0001 mm) or a normal delta of at most 1e-4 counts as not moved (float noise from
the builders). Everything else - base mesh, weights, bones, textures, materials - is copied byte for byte.

three.js GLTFLoader reads sparse accessors as full arrays, so the app needs no change. No Python reader of these files
reads the morph targets (build-natural4.py reads only the base mesh of hands-natural2.glb). Re-run this after
build-natural2.py / build-natural4.py write a new file.

  python tasks/pack-hand-glb.py FILE.glb [FILE2.glb ...]     rewrites in place; already packed targets are left alone
"""
import json
import struct
import sys
from pathlib import Path

import numpy as np

KEEP = {'POSITION': 1e-7, 'NORMAL': 1e-4, 'TANGENT': 1e-4}     # largest delta length that counts as "not moved"
COMPS = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4, 'MAT4': 16}
DTYPES = {5126: '<f4', 5125: '<u4', 5123: '<u2', 5121: 'u1'}


def read(path):
    raw = Path(path).read_bytes()
    magic, version, size = struct.unpack_from('<III', raw)
    assert magic == 0x46546C67 and version == 2 and size == len(raw), f'not a GLB: {path}'
    length, kind = struct.unpack_from('<II', raw, 12)
    assert kind == 0x4E4F534A
    doc = json.loads(raw[20:20 + length])
    blen, bkind = struct.unpack_from('<II', raw, 20 + length)
    assert bkind == 0x004E4942
    return doc, raw[28 + length:28 + length + blen]


def view_bytes(doc, binary, i):
    v = doc['bufferViews'][i]
    return binary[v.get('byteOffset', 0):v.get('byteOffset', 0) + v['byteLength']]


def accessor(doc, binary, index):
    """Full array of one accessor, sparse or not."""
    a = doc['accessors'][index]
    comps, dtype = COMPS[a['type']], np.dtype(DTYPES[a['componentType']])
    if 'bufferView' in a:
        v = doc['bufferViews'][a['bufferView']]
        arr = np.array(np.ndarray((a['count'], comps), dtype=dtype, buffer=binary,
                                  offset=v.get('byteOffset', 0) + a.get('byteOffset', 0),
                                  strides=(v.get('byteStride', comps * dtype.itemsize), dtype.itemsize)))
    else:
        arr = np.zeros((a['count'], comps), dtype)       # glTF: no bufferView = all zeros before the sparse values
    s = a.get('sparse')
    if s:
        idx = np.frombuffer(view_bytes(doc, binary, s['indices']['bufferView']), DTYPES[s['indices']['componentType']],
                            s['count'], s['indices'].get('byteOffset', 0))
        val = np.frombuffer(view_bytes(doc, binary, s['values']['bufferView']), dtype, s['count'] * comps,
                            s['values'].get('byteOffset', 0)).reshape(-1, comps)
        arr[idx] = val
    return arr


def pack(path):
    doc, binary = read(path)
    before = len(Path(path).read_bytes())
    new_views = {}                                       # new bufferView index -> bytes
    targets = []
    for mesh in doc['meshes']:
        for prim in mesh['primitives']:
            for target in prim.get('targets', []):
                for key, index in target.items():
                    a = doc['accessors'][index]
                    if key in KEEP and 'sparse' not in a and 'bufferView' in a and a['componentType'] == 5126:
                        targets.append((key, index))
    for key, index in targets:
        a = doc['accessors'][index]
        data = accessor(doc, binary, index)
        moved = np.flatnonzero(np.linalg.norm(data, axis=1) > KEEP[key])
        if not len(moved):
            moved = np.array([0])                        # a sparse accessor needs at least one element
        values = data[moved].copy()
        values[np.linalg.norm(values, axis=1) <= KEEP[key]] = 0
        idx_type = 5123 if a['count'] <= 65535 else 5125
        iv, vv = len(doc['bufferViews']), len(doc['bufferViews']) + 1
        doc['bufferViews'] += [{'buffer': 0, 'byteLength': 0}, {'buffer': 0, 'byteLength': 0}]
        new_views[iv] = moved.astype(DTYPES[idx_type]).tobytes()
        new_views[vv] = np.ascontiguousarray(values, '<f4').tobytes()
        for k in ('bufferView', 'byteOffset'):
            a.pop(k, None)
        full = np.zeros_like(data)
        full[moved] = values
        if 'min' in a or key == 'POSITION':              # morph POSITION needs min / max (glTF 2.0)
            a['min'], a['max'] = full.min(0).tolist(), full.max(0).tolist()
        a['sparse'] = {'count': int(len(moved)), 'indices': {'bufferView': iv, 'componentType': idx_type},
                       'values': {'bufferView': vv}}

    # rebuild the binary chunk with only the views still in use, in their old order
    used = set()
    for a in doc['accessors']:
        if 'bufferView' in a:
            used.add(a['bufferView'])
        if 'sparse' in a:
            used |= {a['sparse']['indices']['bufferView'], a['sparse']['values']['bufferView']}
    for img in doc.get('images', []):
        if 'bufferView' in img:
            used.add(img['bufferView'])
    remap, views, blob = {}, [], bytearray()
    for i, v in enumerate(doc['bufferViews']):
        if i not in used:
            continue
        data = new_views.get(i) or view_bytes(doc, binary, i)
        blob.extend(bytes(-len(blob) % 4))
        remap[i] = len(views)
        views.append({**v, 'byteOffset': len(blob), 'byteLength': len(data)})
        blob.extend(data)
    doc['bufferViews'] = views
    for a in doc['accessors']:
        if 'bufferView' in a:
            a['bufferView'] = remap[a['bufferView']]
        if 'sparse' in a:
            for part in ('indices', 'values'):
                a['sparse'][part]['bufferView'] = remap[a['sparse'][part]['bufferView']]
    for img in doc.get('images', []):
        if 'bufferView' in img:
            img['bufferView'] = remap[img['bufferView']]
    doc['buffers'][0]['byteLength'] = len(blob)
    blob.extend(bytes(-len(blob) % 4))
    header = json.dumps(doc, separators=(',', ':')).encode()
    header += b' ' * (-len(header) % 4)
    out = (struct.pack('<4sIII4s', b'glTF', 2, 28 + len(header) + len(blob), len(header), b'JSON')
           + header + struct.pack('<I4s', len(blob), b'BIN\0') + bytes(blob))
    return out, before, len(targets)


def check(path, packed):
    """the packed file decodes to the original within the KEEP limits; every other accessor and image is identical"""
    doc0, bin0 = read(path)
    tmp = Path(path).with_suffix('.packcheck.glb')
    tmp.write_bytes(packed)
    try:
        doc1, bin1 = read(tmp)
    finally:
        tmp.unlink()
    target_keys = {i: k for m in doc0['meshes'] for p in m['primitives'] for t in p.get('targets', []) for k, i in t.items()}
    worst = {}
    for i in range(len(doc0['accessors'])):
        a0, a1 = accessor(doc0, bin0, i), accessor(doc1, bin1, i)
        assert a0.shape == a1.shape and a0.dtype == a1.dtype, i
        if i in target_keys and target_keys[i] in KEEP:
            err = float(np.abs(a0.astype(np.float64) - a1).max())
            assert err <= KEEP[target_keys[i]] + 1e-12, (i, err)
            worst[target_keys[i]] = max(worst.get(target_keys[i], 0), err)
        else:
            assert np.array_equal(a0, a1), f'accessor {i} changed'
    for img0, img1 in zip(doc0.get('images', []), doc1.get('images', [])):
        assert view_bytes(doc0, bin0, img0['bufferView']) == view_bytes(doc1, bin1, img1['bufferView'])
    strip = lambda d: {**{k: v for k, v in d.items() if k not in ('accessors', 'bufferViews', 'buffers', 'images')},
                       'images': [{k: v for k, v in im.items() if k != 'bufferView'} for im in d.get('images', [])]}
    assert strip(doc0) == strip(doc1), 'materials / nodes / skins changed'
    return worst


if __name__ == '__main__':
    for name in sys.argv[1:]:
        packed, before, n = pack(name)
        if not n:
            print(name, 'already packed')
            continue
        worst = check(name, packed)
        Path(name).write_bytes(packed)
        print(f'{name}: {before / 1e6:.1f} MB -> {len(packed) / 1e6:.1f} MB, {n} target arrays, '
              f'largest dropped delta {", ".join(f"{k} {v:.1e}" for k, v in worst.items())}')
