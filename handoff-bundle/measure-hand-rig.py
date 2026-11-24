"""Measure the existing exported rig and keys for local solver calibration."""

import itertools
import hashlib
import json
from pathlib import Path
import struct

import numpy as np


ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / 'handoff-bundle' / 'calibration'
FINGERS = ('Thumb', 'Index', 'Mid', 'Ring', 'Pinky')


def read_glb(path):
    raw = path.read_bytes()
    magic, version, size = struct.unpack_from('<III', raw)
    if magic != 0x46546C67 or version != 2 or size != len(raw):
        raise ValueError(f'Invalid GLB header: {path}')
    count, kind = struct.unpack_from('<II', raw, 12)
    if kind != 0x4E4F534A or 20 + count > size:
        raise ValueError(f'Invalid GLB JSON chunk: {path}')
    return json.loads(raw[20:20 + count])


def transforms(doc):
    nodes = doc['nodes']
    parents = {child: i for i, node in enumerate(nodes) for child in node.get('children', [])}
    world = {}

    def matrix(index):
        if index not in world:
            node = nodes[index]
            # This measures our matrix-based exports, not arbitrary glTF TRS rigs.
            if any(key in node for key in ('translation', 'rotation', 'scale')):
                raise ValueError('TRS nodes require an explicit adapter before measurement')
            local = np.array(node['matrix'], dtype=float).reshape(4, 4, order='F') if 'matrix' in node else np.eye(4)
            world[index] = matrix(parents[index]) @ local if index in parents else local
        return world[index]

    for i in range(len(nodes)):
        matrix(i)
    return parents, world


def packed(matrix):
    return matrix.flatten(order='F').tolist()


def hand_measurements(doc):
    nodes = doc['nodes']
    ids = {node['name']: i for i, node in enumerate(nodes) if 'name' in node}
    parents, world = transforms(doc)
    result = {}
    for side in ('L', 'R'):
        wrist = ids[f'CC_Base_{side}_Hand']
        inverse_wrist = np.linalg.inv(world[wrist])
        digits = {}
        for finger, name in enumerate(FINGERS, 1):
            chain = [ids[f'CC_Base_{side}_{name}{j}'] for j in (1, 2, 3)]
            assert parents[chain[1]] == chain[0] and parents[chain[2]] == chain[1]
            points = [world[index][:3, 3] for index in chain]
            lengths = [float(np.linalg.norm(b - a)) for a, b in zip(points, points[1:])]
            assert all(np.isfinite(length) and 0 < length < .15 for length in lengths)
            digits[str(finger)] = {
                'name': name,
                'jointNames': [nodes[index]['name'] for index in chain],
                'parentNames': [nodes[parents[index]].get('name') for index in chain],
                'jointWorldPositions': [point.tolist() for point in points],
                'jointLocalMatrices': [nodes[index]['matrix'] for index in chain],
                'jointMatricesRelativeToWrist': [packed(inverse_wrist @ world[index]) for index in chain],
                'measuredSegmentLengthsM': lengths,
                'distalToPadLengthM': None,
                'padOffsetLocal': None,
                'collisionRadiiM': None,
                'jointAxesAndLimits': None,
            }
        result[side] = {'wristBone': nodes[wrist]['name'], 'sourceWristWorldMatrix': packed(world[wrist]), 'fingers': digits}
    return {
        'version': 1, 'source': 'extracted/character-female.glb',
        'units': 'metres', 'matrixOrder': 'column-major',
        'space': 'source GLB pose before browser seated retargeting and virtual forearm insertion',
        'status': 'partial measurements; not a complete calibrated solver rig',
        'limitations': [
            'Measurements describe exported bone pivots, not a measured human hand.',
            'Two pivot-to-pivot segments per digit are measured; final segment and pad are unmeasured.',
            'Thickness, anatomical axes, joint limits, skin collision and dynamic wrist pose are not measured.',
            'The browser changes non-finger rotations and creates a virtual forearm; adapt before applying poses.',
        ],
        'hands': result,
    }


def keyboard_measurements(doc):
    _, world = transforms(doc)
    keys = []
    for i, node in enumerate(doc['nodes']):
        name = node.get('name', '')
        if not name.startswith('Key') or not name[3:].isdigit():
            continue
        primitive = doc['meshes'][node['mesh']]['primitives'][0]
        bounds = doc['accessors'][primitive['attributes']['POSITION']]
        minimum, maximum = np.array(bounds['min']), np.array(bounds['max'])
        corners = np.array([(*xyz, 1) for xyz in itertools.product(*zip(minimum, maximum))])
        transformed = (world[i] @ corners.T).T[:, :3]
        keys.append({
            'pitch': int(name[3:]), 'name': name,
            'white': int(name[3:]) % 12 in (0, 2, 4, 5, 7, 9, 11),
            'sourceRestWorldMatrix': packed(world[i]),
            'localBounds': {'min': minimum.tolist(), 'max': maximum.tolist()},
            'sourceWorldBounds': {'min': transformed.min(axis=0).tolist(), 'max': transformed.max(axis=0).tolist()},
        })
    keys.sort(key=lambda key: key['pitch'])
    assert [key['pitch'] for key in keys] == list(range(21, 109))
    middle_c = next(key for key in keys if key['pitch'] == 60)
    center_x = sum((key['sourceWorldBounds']['min'][0] + key['sourceWorldBounds']['max'][0]) / 2 for key in (keys[0], keys[-1])) / 2
    top = middle_c['sourceWorldBounds']['max'][1]
    front = middle_c['sourceWorldBounds']['min'][2]
    canonical = np.diag([-1., 1., -1., 1.])
    canonical[:3, 3] = (center_x, -top, front)
    assert np.isclose(np.linalg.det(canonical[:3, :3]), 1)
    for key in keys:
        key['canonicalRestWorldMatrix'] = packed(canonical @ np.array(key['sourceRestWorldMatrix']).reshape(4, 4, order='F'))
    low_x = keys[0]['canonicalRestWorldMatrix'][12]
    high_x = keys[-1]['canonicalRestWorldMatrix'][12]
    assert low_x < high_x
    return {
        'version': 1, 'source': 'extracted/piano-preview-stage.glb',
        'units': 'metres', 'matrixOrder': 'column-major',
        'canonicalAxes': {'X': 'bass to treble', 'Y': 'up', 'Z': 'toward player'},
        'sourceToCanonicalMatrix': packed(canonical),
        'origin': 'keyboard midpoint X, C4 rest top Y, C4 front Z',
        'limitations': [
            'Bounds enclose each key; white-key notches require the source mesh or a fitted profile.',
            'Only rest geometry is measured; depression pivots, travel, body colliders and contact regions are not calibrated.',
        ],
        'keys': keys,
    }


if __name__ == '__main__':
    rig = hand_measurements(read_glb(ROOT / 'extracted' / 'character-female.glb'))
    keyboard = keyboard_measurements(read_glb(ROOT / 'extracted' / 'piano-preview-stage.glb'))
    OUTPUT.mkdir(exist_ok=True)
    for filename, data in [('reference-hand-rig.json', rig), ('reference-keyboard.json', keyboard)]:
        data['sourceSha256'] = hashlib.sha256((ROOT / data['source']).read_bytes()).hexdigest()
        encoded = json.dumps(data, indent=2, allow_nan=False)
        (OUTPUT / filename).write_text(encoded + '\n', encoding='utf-8')
        print(filename)
    print('Checked 10 three-joint digit chains, 20 segment lengths, 88 keys and right-handed coordinate conversion.')
