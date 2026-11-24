"""Run in Blender with piano-hands-v2.blend or piano-hands-v3.blend."""

import json
from pathlib import Path
import struct

import bmesh
import bpy
import numpy as np
from mathutils import Quaternion


folder = Path(bpy.data.filepath).parent
asset = Path(bpy.data.filepath).stem.removeprefix('piano-')
raw = (folder / (asset + '.glb')).read_bytes()
length = struct.unpack_from('<I', raw, 12)[0]
doc = json.loads(raw[20:20+length])
binary = raw[28+length:]
rig = json.loads((folder / (asset + '.rig.json')).read_text())
v3 = rig['revision'] == 'blender-hands-v3'


def accessor(index):
    item = doc['accessors'][index]
    view = doc['bufferViews'][item['bufferView']]
    components = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4, 'MAT4': 16}[item['type']]
    dtype = np.dtype({5126: '<f4', 5125: '<u4', 5123: '<u2', 5121: 'u1'}[item['componentType']])
    return np.ndarray((item['count'], components), dtype=dtype, buffer=binary,
                      offset=view.get('byteOffset', 0)+item.get('byteOffset', 0),
                      strides=(view.get('byteStride', components*dtype.itemsize), dtype.itemsize))


assert len(doc['skins']) == 2
assert all(len(skin['joints']) == 17 for skin in doc['skins'])
for mesh in doc['meshes']:
    for primitive in mesh['primitives']:
        attrs = primitive['attributes']
        positions = accessor(attrs['POSITION'])
        weights = accessor(attrs['WEIGHTS_0'])
        joints = accessor(attrs['JOINTS_0'])
        assert np.isfinite(positions).all() and np.isfinite(weights).all()
        assert np.allclose(weights.sum(axis=1), 1, atol=1e-5)
        assert weights.min() >= 0 and joints.max() < 17

report = {'skins': 2, 'bones': 34, 'hands': {}, 'checkedPoseFrames': [1, 40, 80, 120]}
if v3:
    report['checkedPoseFrames'] += [200, 240]
    old_raw = (folder.parent / 'blender-v2' / 'hands-v2.glb').read_bytes()
    old_doc = json.loads(old_raw[20:20+struct.unpack_from('<I', old_raw, 12)[0]])

    def skeleton(gltf):
        nodes = gltf['nodes']
        parents = {child: node['name'] for node in nodes for child in node.get('children', [])}
        return {node['name']: (parents[i], node.get('translation'), node.get('rotation'), node.get('scale'))
                for i, node in enumerate(nodes) if node['name'].startswith('Piano_') and not node['name'].endswith('_Rig')}

    assert skeleton(doc) == skeleton(old_doc), 'v3 rest transforms changed from v2'
    report['v2BoneRestTransformsUnchanged'] = True
for side in ('R', 'L'):
    hand = bpy.data.objects[f'Blender_{side}_Hand']
    armature = bpy.data.objects[f'Piano_{side}_Rig']
    assert hand.parent == armature and len(armature.data.bones) == 17
    bm = bmesh.new(); bm.from_mesh(hand.data)
    boundary = sum(edge.is_boundary for edge in bm.edges)
    nonmanifold = sum(not edge.is_manifold for edge in bm.edges)
    volume = bm.calc_volume(signed=True)
    bm.free()
    assert boundary == 0 and nonmanifold == 0
    if v3:
        assert volume > 0, 'hand skin faces inward'
    totals = [sum(group.weight for group in vertex.groups) for vertex in hand.data.vertices]
    assert np.allclose(totals, 1, atol=1e-5)
    dorsal_clearance = {}
    for finger in rig['hands'][side]['fingers'].values():
        assert all(.005 < size < .085 for size in finger['segmentLengthsM'])
        assert all(np.isclose(np.linalg.norm(axis), 1, atol=1e-4) for axis in finger['flexAxesLocal'])
        if not v3:
            continue
        node = next(n for n in doc['nodes'] if n['name'] == f"{finger['name']}_Piano_{side}_Rig_Nail")
        skin = doc['skins'][node['skin']]
        distal = next(i for i, j in enumerate(skin['joints']) if doc['nodes'][j]['name'] == finger['jointNames'][-1])
        bind = accessor(skin['inverseBindMatrices'])[distal].reshape(4, 4, order='F')
        pad = np.array(finger['padNormalDistalLocal'])
        pad[1] = 0  # Measure relative to the distal axis rather than along it.
        pad /= np.linalg.norm(pad)
        distances = []
        for primitive in doc['meshes'][node['mesh']]['primitives']:
            attrs = primitive['attributes']
            weights = accessor(attrs['WEIGHTS_0'])
            joints = accessor(attrs['JOINTS_0'])
            assert np.all(joints[weights > .0001] == distal)
            points = accessor(attrs['POSITION']) @ bind[:3, :3].T + bind[:3, 3]
            distances.append(float((-points @ pad).min()*1000))
        assert min(distances) > 1, f"nail crosses distal axis: {side} {finger['name']}"
        dorsal_clearance[finger['name']] = round(min(distances), 2)
    if v3:
        thumb = rig['hands'][side]['fingers']['1']['cmcRoll']
        assert thumb['axisLocal'] == [0, 1, 0] and thumb['limitDeg'] == [-35, 35]
        for frame, angle in zip((200, 240), thumb['limitDeg']):
            bpy.context.scene.frame_set(frame)
            bone = armature.pose.bones[thumb['jointName']]
            expected = Quaternion(thumb['axisLocal'], np.deg2rad(angle))
            assert abs(bone.rotation_quaternion.dot(expected)) > .99999
    maximum = 0
    for frame in report['checkedPoseFrames']:
        bpy.context.scene.frame_set(frame)
        evaluated = hand.evaluated_get(bpy.context.evaluated_depsgraph_get())
        coords = np.array([vertex.co[:] for vertex in evaluated.data.vertices])
        assert np.isfinite(coords).all()
        assert (coords.max(axis=0)-coords.min(axis=0)).max() < .65
        maximum = max(maximum, len(coords))
    report['hands'][side] = {'quadCageVertices': len(hand.data.vertices), 'cageFaces': len(hand.data.polygons),
                             'evaluatedVertices': maximum, 'boundaryEdges': boundary, 'nonManifoldEdges': nonmanifold}
    if v3:
        report['hands'][side]['nailMinDorsalMm'] = dorsal_clearance

report['limits'] = 'Checks geometry, weights and finite deformation; does not certify anatomy, collisions or MIDI motion.'
(folder / 'verification.json').write_text(json.dumps(report, indent=2)+'\n')
print('BLENDER_RIG_VERIFIED', json.dumps(report))
