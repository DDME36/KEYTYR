"""Write the workshop's shared, newly authored keyboard geometry and motion data."""

import json
import math
from pathlib import Path


OUT = Path(__file__).resolve().parent / 'hand-workshop' / 'keyboard-layout-v2.json'
WHITE_PITCH = .0235
BLACK_OFFSET = {1: -WHITE_PITCH/10, 3: WHITE_PITCH/10,
                6: -WHITE_PITCH/7, 8: 0, 10: WHITE_PITCH/7}
TOP_WIDTH = .0095
SIDE_CLEARANCE = .00035
FRONT_CLEARANCE = .0015


def matrix(position, pivot=(0, 0, 0), angle=0):
    x, y, z = position
    px, py, pz = pivot
    c, s = math.cos(angle), math.sin(angle)
    return [1, 0, 0, 0, 0, c, s, 0, 0, -s, c, 0,
            x, y+py-c*py+s*pz, z+pz-s*py-c*pz, 1]


def point(matrix_values, p):
    return [sum(matrix_values[col*4+row]*p[col] for col in range(3))+matrix_values[12+row] for row in range(3)]


def box_layout():
    keys = []
    white_count = 0
    for pitch in range(21, 109):
        white = pitch % 12 in (0, 2, 4, 5, 7, 9, 11)
        if white:
            size = [.0228, .016, .15]
            center = [(white_count+.5-26)*.0235, -.008, -.075]
            white_count += 1
            travel = .009
            contact_z = [.025, .063]
        else:
            size = [.0133, .0125, .092]
            center = [(white_count-26)*.0235, .00625, -.104]
            travel = .007
            contact_z = [-.020, .034]
        pivot = [0, -size[1]/2, -size[2]/2]
        a, b = size[1], size[2]
        angle = math.acos((a-travel)/math.hypot(a, b))-math.atan2(b, a)
        rest = matrix(center)
        down = matrix(center, pivot, angle)
        tip = [0, size[1]/2, size[2]/2]
        assert math.isclose(point(rest, tip)[1]-point(down, tip)[1], travel, abs_tol=1e-10)
        keys.append({
            'id': f'Key{pitch}', 'pitch': pitch, 'white': white,
            'geometry': {'type': 'box', 'sizeM': size}, 'restPositionM': center,
            'restMatrix': rest, 'fullyDepressedMatrix': down,
            'motion': {'type': 'hinge', 'pivotLocalM': pivot, 'axisLocal': [1, 0, 0],
                       'maxAngleRad': angle, 'frontTopTravelM': travel, 'status': 'authored design values'},
            'contactRegion': {'frame': 'moving-key-local', 'surfaceY': size[1]/2,
                              'xMin': -size[0]*.40, 'xMax': size[0]*.40,
                              'zMin': contact_z[0], 'zMax': contact_z[1]},
            'collision': {'type': 'box', 'halfExtentsM': [value/2 for value in size],
                          'frame': 'moving-key-local', 'exactForCurrentPreviewBox': True},
        })
    assert white_count == 52 and sum(not key['white'] for key in keys) == 36
    assert keys[0]['restPositionM'][0] < keys[-1]['restPositionM'][0]
    result = {
        'version': 1, 'revision': 'workshop-keyboard-v1', 'units': 'metres',
        'matrixOrder': 'column-major', 'coordinates': {'X': 'bass to treble', 'Y': 'up', 'Z': 'toward player'},
        'provenance': 'Authored workshop box keyboard; no Concert Creator geometry is used.',
        'handSceneTranslationM': [0, .052, .060],
        'limitations': [
            'Travel and hinge positions are design values for this prototype, not measurements of a real piano.',
            'White keys are full boxes, without rear notches. Collision matches this preview geometry only.',
            'The physical model does not include hammer escapement or dynamic forces.',
        ],
        'keys': keys,
        'bodyColliders': [{'id': 'keyboard-case', 'sizeM': [1.26, .05, .185], 'positionM': [0, -.043, -.074]}],
        'decorations': [{'id': 'felt', 'sizeM': [1.23, .002, .003], 'positionM': [0, .001, -.153]}],
    }
    return result


def prism(vertices, faces, x_min, x_max, height, z_min, z_max, top_inset=0):
    start = len(vertices)
    for y, inset in [(-height/2, 0), (height/2, top_inset)]:
        left, right = x_min+inset, x_max-inset
        vertices.extend([[left, y, z_min], [right, y, z_min],
                         [right, y, z_max], [left, y, z_max]])
    faces.extend([[start+i for i in face] for face in [
        (0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1),
        (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0),
    ]])


def build_v2():
    layout = box_layout()
    layout.update(version=2, revision='workshop-keyboard-v2',
                  provenance='Authored workshop keyboard with offset tapered black keys and notched white keys.')
    layout['limitations'][1] = 'Collision descriptors match the authored solids. Black-key taper is across X only.'
    keys = layout['keys']
    blacks = {key['pitch']: key for key in keys if not key['white']}
    black_sample = next(iter(blacks.values()))
    black_z = black_sample['restPositionM'][2]
    black_front = black_z + black_sample['geometry']['sizeM'][2]/2
    black_contact_back = black_z + black_sample['contactRegion']['zMin']
    for pitch, key in blacks.items():
        center = key['restPositionM']
        center[0] += BLACK_OFFSET[pitch % 12]
        key['restMatrix'] = matrix(center)
        key['fullyDepressedMatrix'] = matrix(center, key['motion']['pivotLocalM'], key['motion']['maxAngleRad'])

    for key in keys:
        width, height, depth = key['geometry']['sizeM']
        front = key.pop('contactRegion')
        vertices, faces = [], []
        if key['white']:
            x, _, z = key['restPositionM']
            lo, hi = -width/2, width/2
            rear_lo, rear_hi = lo, hi
            left, right = (blacks.get(key['pitch']+delta) for delta in (-1, 1))
            if left:
                rear_lo = left['restPositionM'][0]+left['geometry']['sizeM'][0]/2+SIDE_CLEARANCE-x
            if right:
                rear_hi = right['restPositionM'][0]-right['geometry']['sizeM'][0]/2-SIDE_CLEARANCE-x
            for black in (left, right):
                if black:
                    # Bound the swept Z edges over both independent hinge ranges.
                    black_advance = black['geometry']['sizeM'][1]*math.sin(black['motion']['maxAngleRad'])
                    white_retreat = depth*(1-math.cos(key['motion']['maxAngleRad']))
                    assert black_advance+white_retreat < FRONT_CLEARANCE
            rear_z = black_front+FRONT_CLEARANCE-z
            rear_contact = {**front,
                            'xMin': rear_lo+.001, 'xMax': rear_hi-.001,
                            'zMin': black_contact_back-z,
                            'zMax': front['zMin']}
            assert lo <= rear_lo < rear_hi <= hi and rear_contact['xMin'] < rear_contact['xMax']
            assert -depth/2 < rear_contact['zMin'] < rear_z < rear_contact['zMax'] < depth/2
            sections = ([(lo, hi, rear_z, depth/2), (rear_lo, rear_hi, -depth/2, rear_z)]
                        if left or right else [(lo, hi, -depth/2, depth/2)])
            for x0, x1, z0, z1 in sections:
                prism(vertices, faces, x0, x1, height, z0, z1)
            collision = {'type': 'boxUnion', 'boxes': [
                {'centerLocalM': [(a+b)/2, 0, (c+d)/2], 'halfExtentsM': [(b-a)/2, height/2, (d-c)/2]}
                for a, b, c, d in sections
            ]}
            regions = [front, rear_contact]
        else:
            prism(vertices, faces, -width/2, width/2, height, -depth/2, depth/2, (width-TOP_WIDTH)/2)
            collision = {'type': 'taperedBox', 'baseWidthM': width, 'topWidthM': TOP_WIDTH,
                         'heightM': height, 'depthM': depth}
            regions = [{**front, 'xMin': -TOP_WIDTH*.40, 'xMax': TOP_WIDTH*.40}]
        key['geometry'] = {'type': 'mesh', 'sizeM': [width, height, depth],
                           'verticesLocalM': vertices, 'faces': faces}
        key['collision'] = {**collision, 'frame': 'moving-key-local'}
        key['contactRegions'] = regions

    xs = [key['restPositionM'][0] for key in keys]
    assert xs == sorted(xs) and len(set(xs)) == 88
    gaps = [blacks[b]['restPositionM'][0]-blacks[a]['restPositionM'][0]
            for a, b in [(61, 63), (66, 68), (68, 70)]]
    assert all(.0135 <= gap-.0133 <= .015 for gap in gaps)
    return layout, gaps


if __name__ == '__main__':
    result, gaps = build_v2()
    OUT.write_text(json.dumps(result, indent=2, allow_nan=False)+'\n', encoding='utf-8')
    print('Keyboard v2: 88 keys. Black-key gaps at base/top (mm):',
          [(round((gap-.0133)*1000, 2), round((gap-TOP_WIDTH)*1000, 2)) for gap in gaps])
