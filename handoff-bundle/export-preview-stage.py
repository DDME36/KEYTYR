"""Build the local preview stage from the installed Concert Creator data."""

import csv
from functools import cache
import json
from pathlib import Path
import re
import struct
import sys
from urllib.parse import quote

import numpy as np
import UnityPy
from UnityPy.helpers.MeshHelper import MeshHandler


BUNDLE = Path(__file__).resolve().parent
MIRROR = np.diag([-1, 1, 1, 1])
KEY_NAME = re.compile(r'Key (\d+) - ')


def flatten(matrix):
    return matrix.T.ravel().round(8).tolist()


class Scene:
    def __init__(self, data, level):
        with (BUNDLE / 'layout-export' / f'{level}.csv').open(encoding='utf-8') as file:
            self.rows = {int(row['id']): row for row in csv.DictReader(file)}
        self.env = UnityPy.load(str(data / level))
        self.meshes, self.renderers = {}, {}
        self.transforms = {item.path_id: item for item in self.env.objects if item.type.name == 'Transform'}
        near, far = set(), set()
        for item in self.env.objects:
            if item.type.name == 'LODGroup':
                for i, lod in enumerate(item.read().m_LODs):
                    (far if i else near).update(ref.renderer.path_id for ref in lod.renderers if ref.renderer)
            if item.type.name not in ('MeshFilter', 'MeshRenderer'):
                continue
            component = item.read()
            transform = next(c.component.path_id for c in component.m_GameObject.read().m_Component if c.component.type.name == 'Transform')
            if item.type.name == 'MeshRenderer':
                self.renderers[transform] = component
            elif component.m_Mesh:
                self.meshes[transform] = component.m_Mesh
        self.low_detail = far - near

    @cache
    def under(self, id, root):
        return bool(id and (id == root or self.under(int(self.rows[id]['parent_id']), root)))

    @cache
    def active(self, id, root):
        if id == root:
            return True
        transform = self.transforms[id].read()
        return transform.m_GameObject.read().m_IsActive and self.active(int(self.rows[id]['parent_id']), root)

    @cache
    def world(self, id):
        if not id:
            return np.eye(4)
        row = self.rows[id]
        x, y, z, w = [float(row[f'rot_{axis}']) for axis in 'xyzw']
        matrix = np.eye(4)
        matrix[:3, :3] = [
            [1 - 2*(y*y + z*z), 2*(x*y - z*w), 2*(x*z + y*w)],
            [2*(x*y + z*w), 1 - 2*(x*x + z*z), 2*(y*z - x*w)],
            [2*(x*z - y*w), 2*(y*z + x*w), 1 - 2*(x*x + y*y)],
        ]
        matrix[:3, :3] *= [float(row[f'scale_{axis}']) for axis in 'xyz']
        matrix[:3, 3] = [float(row[f'pos_{axis}']) for axis in 'xyz']
        return self.world(int(row['parent_id'])) @ matrix

    def web_world(self, id):
        return MIRROR @ self.world(id) @ MIRROR


def export(source):
    player, room = Scene(source, 'level1'), Scene(source, 'level3')
    nodes, meshes, materials, views, accessors = [], [], [], [], []
    images, textures = [], []
    colors, material_ids, texture_ids, mesh_ids = {}, {}, {}, {}
    extracted = BUNDLE.parent / 'extracted'
    data = bytearray()

    def accessor(values, dtype, shape, kind):
        values = np.asarray(values, dtype=dtype).reshape(shape)
        raw = values.tobytes()
        views.append({'buffer': 0, 'byteOffset': len(data), 'byteLength': len(raw)})
        data.extend(raw)
        accessors.append({'bufferView': len(views) - 1, 'componentType': {'<f4': 5126, '<u4': 5125, '<u2': 5123}[dtype], 'count': len(values), 'type': kind})
        return len(accessors) - 1

    def flat_material(color, metal):
        if (color, metal) not in colors:
            colors[color, metal] = len(materials)
            materials.append({'pbrMetallicRoughness': {'baseColorFactor': [*color, 1], 'metallicFactor': metal, 'roughnessFactor': .5}})
        return colors[color, metal]

    def texture_info(environment):
        ref = environment.m_Texture
        texture = ref.read()
        folder = extracted / 'Texture2D' / texture.object_reader.assets_file.name
        file = next(folder.glob(f'{ref.path_id}_*.png'), None)
        if file is None:
            return None
        if file not in texture_ids:
            texture_ids[file] = len(textures)
            textures.append({'source': len(images)})
            images.append({'uri': quote(file.relative_to(extracted).as_posix())})
        info = {'index': texture_ids[file]}
        x, y = environment.m_Scale.x, environment.m_Scale.y
        u, v = environment.m_Offset.x, environment.m_Offset.y
        if (x, y, u, v) != (1, 1, 0, 0):
            info['extensions'] = {'KHR_texture_transform': {'scale': [x, y], 'offset': [u, 1 - y - v]}}
        return info

    def original_material(ref):
        obj = ref.read()
        key = (obj.object_reader.assets_file.name, ref.path_id)
        if key in material_ids:
            return material_ids[key]
        saved = obj.m_SavedProperties
        props, floats = dict(saved.m_Colors), dict(saved.m_Floats)
        color = props.get('_BaseColor') or props.get('_Color')
        rgb = [float(np.clip(getattr(color, channel), 0, 1)) for channel in 'rgb'] if color else [1, 1, 1]
        metal = floats.get('_Metallic', .35 if 'Gold' in obj.m_Name else 0)
        pbr = {'baseColorFactor': [*rgb, 1], 'metallicFactor': float(np.clip(metal, 0, 1)), 'roughnessFactor': .55}
        mat = {'name': obj.m_Name, 'pbrMetallicRoughness': pbr}
        tex = {name: env for name, env in saved.m_TexEnvs if env.m_Texture}
        for name in ('_BaseMap', '_MainTex', '_AlbedoRGB', '_Art', '_Repeated', '_Light', '_Lightmap'):
            if name in tex and (info := texture_info(tex[name])):
                pbr['baseColorTexture'] = info
                if name == '_AlbedoRGB' or re.search(r'Floral|Flower|Strings|Portrait', obj.m_Name, re.I):
                    mat.update(alphaMode='MASK', alphaCutoff=.35, doubleSided=True)
                break
        if re.search(r'Bulb|Glow|Shine', obj.m_Name, re.I):
            mat['emissiveFactor'] = [.42, .30, .18]
        material_ids[key] = len(materials)
        materials.append(mat)
        return material_ids[key]

    def add_mesh(source, id, name, material=None, role=None, pitch=None):
        ref = source.meshes[id]
        obj = ref.read()
        renderer = source.renderers.get(id)
        batch = renderer.m_StaticBatchInfo if renderer else None
        first, count = (batch.firstSubMesh, batch.subMeshCount) if batch and batch.subMeshCount else (0, len(obj.m_SubMeshes))
        slots = [original_material(ref) for ref in renderer.m_Materials if ref] if material is None and renderer else []
        slots = slots or [material if material is not None else flat_material((.42, .36, .3), 0)]
        key = (obj.object_reader.assets_file.name, ref.path_id, first, count, tuple(slots))
        if key not in mesh_ids:
            handler = MeshHandler(obj); handler.process()
            primitives = []
            for i, sub in enumerate(handler.get_triangles()[first:first + count]):
                if not len(sub):
                    continue
                vertices, indices = np.unique(np.asarray(sub)[:, ::-1], return_inverse=True)
                points = np.asarray(handler.m_Vertices)[vertices, :3] * [-1, 1, 1]
                pos = accessor(points, '<f4', (-1, 3), 'VEC3')
                accessors[pos].update(min=points.min(axis=0).tolist(), max=points.max(axis=0).tolist())
                attrs = {'POSITION': pos}
                if handler.m_Normals is not None and len(handler.m_Normals) == len(handler.m_Vertices):
                    normals = np.asarray(handler.m_Normals)[vertices, :3] * [-1, 1, 1]
                    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-8)
                    attrs['NORMAL'] = accessor(normals, '<f4', (-1, 3), 'VEC3')
                if handler.m_UV0 is not None and len(handler.m_UV0) == len(handler.m_Vertices):
                    uv = np.asarray(handler.m_UV0)[vertices, :2].copy()
                    uv[:, 1] = 1 - uv[:, 1]
                    attrs['TEXCOORD_0'] = accessor(uv, '<f4', (-1, 2), 'VEC2')
                mat = slots[min(i, len(slots) - 1)]
                primitives.append({'attributes': attrs, 'indices': accessor(indices, '<u4', (-1,), 'SCALAR'), 'material': mat})
            if not primitives:
                return
            mesh_ids[key] = len(meshes)
            meshes.append({'primitives': primitives})
        # Unity's static batch vertices already include their original scene transforms.
        world = np.eye(4) if batch and batch.subMeshCount else source.web_world(id)
        node = {'name': name, 'mesh': mesh_ids[key], 'matrix': flatten(world)}
        if role:
            node['extras'] = {'role': role}
            if pitch is not None:
                node['extras']['pitch'] = pitch
        nodes.append(node)

    keys = {}
    for id, row in player.rows.items():
        match = KEY_NAME.match(row['name'])
        if int(row['parent_id']) == 2324 and match:  # non-batched StaticKeyboard with a separate mesh for each key
            keys[21 + int(match[1])] = id
    assert sorted(keys) == list(range(21, 109))
    assert player.web_world(keys[21])[0, 3] > player.web_world(keys[108])[0, 3]
    for pitch, id in sorted(keys.items()):
        white = pitch % 12 in (0, 2, 4, 5, 7, 9, 11)
        add_mesh(player, id, f'Key{pitch}', flat_material((.86, .82, .74) if white else (.026, .027, .03), 0))

    for id, renderer in room.renderers.items():
        if id not in room.meshes or not renderer.m_Enabled or renderer.object_reader.path_id in room.low_detail:
            continue
        if room.under(id, 2275) and room.active(id, 2275):
            add_mesh(room, id, room.rows[id]['name'], role='room')
        elif room.under(id, 2274) and not room.under(id, 2719) and room.active(id, 2274):
            name = room.rows[id]['name']
            if name != 'StringsLow' and not re.search(r'Shadow|Depth|Reflection|CoverVR', name):
                add_mesh(room, id, name, role='pedal' if id == 2356 else 'piano')
        elif id in (2264, 2268, 2278, 2282, 2316) or room.under(id, 2269):
            add_mesh(room, id, room.rows[id]['name'], role='piano')

    hammer = flat_material((.42, .23, .10), .12)
    damper = flat_material((.14, .075, .037), .05)
    hammer_x, damper_x = {}, {}
    for id in room.meshes:
        if room.under(id, 4289):
            parent = int(room.rows[id]['parent_id'])
            index = int(re.fullmatch(r'HammerParent \((\d+)\)', room.rows[parent]['name'])[1])
            hammer_x[index] = room.world(parent)[0, 3]
            add_mesh(room, id, f'Hammer{21 + index}', hammer, role='hammer', pitch=21 + index)
        elif room.under(id, 4149):
            index = int(re.fullmatch(r'Damper \((\d+)\)', room.rows[id]['name'])[1])
            damper_x[index] = room.world(id)[0, 3]
            add_mesh(room, id, f'Damper{21 + index}', damper, role='damper', pitch=21 + index)
    assert sorted(hammer_x) == list(range(79)) and sorted(damper_x) == list(range(63))
    assert all(abs(hammer_x[i] - x) < .0001 for i, x in damper_x.items())
    roles = [node.get('extras', {}).get('role') for node in nodes]
    assert roles.count('pedal') == 1 and roles.count('hammer') == 79 and roles.count('damper') == 63
    assert roles.count('room') >= 40

    # Identify this particular rig using the renderer, then include its missing limb ancestors.
    body = next(o.read() for o in player.env.objects if o.path_id == 4315)
    rig = {}
    for bone in body.m_Bones:
        id = bone.path_id
        rig[player.rows[id]['name']] = flatten(player.web_world(id))
        while (id := int(player.rows[id]['parent_id'])) and player.rows[id]['name'].startswith('CC_Base_'):
            rig.setdefault(player.rows[id]['name'] + '_virtual', flatten(player.web_world(id)))

    assert rig['CC_Base_Pelvis'][13] < rig['CC_Base_Head'][13]
    camera = room.web_world(2423)
    def camera_data(matrix, fov):
        return {'position': matrix[:3, 3].tolist(), 'direction': matrix[:3, 2].tolist(), 'up': matrix[:3, 1].tolist(), 'fov': fov}

    cameras = []
    for item in room.env.objects:
        if item.type.name != 'Camera':
            continue
        component = item.read()
        game_object = component.m_GameObject.read()
        name = game_object.m_Name.strip()
        if not re.fullmatch(r'BaroqueCamera( \(\d+\))?|EntireSceneCamera|ColumnCamera( \(\d+\))?', name):
            continue
        transform = next(ref.component.path_id for ref in game_object.m_Component if ref.component.type.name == 'Transform')
        cameras.append({'name': name, **camera_data(room.web_world(transform), component.field_of_view)})
    cameras.sort(key=lambda entry: entry['name'])

    clips = extracted / 'AnimationClip' / 'resources.assets'
    def hammer_curve(filename, rest=None):
        clip = json.loads((clips / filename).read_text(encoding='utf-8'))
        frames = clip['m_RotationCurves'][0]['curve']['m_Curve']
        values = np.array([[frame['value'][axis] for axis in 'xyzw'] for frame in frames])
        values /= np.linalg.norm(values, axis=1, keepdims=True)
        if rest is None:
            rest = values[0]
        angles = 2 * np.arccos(np.clip(np.abs(values @ rest), 0, 1))
        return [[frame['time'], float(angle)] for frame, angle in zip(frames, angles)], rest

    hammer_on, rest = hammer_curve('335_HammerON.json')
    hammer_off, _ = hammer_curve('334_HammerOFF.json', rest)
    scene = {'nodes': list(range(len(nodes))), 'extras': {
        'pose': rig, 'camera': camera_data(camera, 30), 'cameras': cameras,
        'mechanism': {'hammerOn': hammer_on, 'hammerOff': hammer_off},
    }}
    stage_extras = scene['extras']
    doc = {'asset': {'version': '2.0'}, 'scene': 0, 'scenes': [scene], 'nodes': nodes, 'meshes': meshes,
           'materials': materials, 'images': images, 'textures': textures, 'extensionsUsed': ['KHR_texture_transform'],
           'accessors': accessors, 'bufferViews': views, 'buffers': [{'byteLength': len(data)}]}
    js = json.dumps(doc, separators=(',', ':')).encode()
    js += b' ' * (-len(js) % 4)
    out = extracted / 'piano-preview-stage.glb'
    temp = out.with_suffix('.tmp')
    temp.write_bytes(struct.pack('<5I', 0x46546C67, 2, 28 + len(js) + len(data), len(js), 0x4E4F534A)
                     + js + struct.pack('<2I', len(data), 0x004E4942) + data)
    temp.replace(out)
    print(f'{out.name}: {len(keys)} keys, {len(nodes)} visible objects, {len(images)} textures, {out.stat().st_size:,} bytes')

    # Export complete seated characters with one shared skeleton and the original material slots.
    library = []
    characters = [('female', 'Female', 1792), ('steve', 'Steve', 1960), ('jamal', 'Jamal', 2632),
                  ('beethoven', 'Beethoven', 2710), ('victor', 'Victor', 2830), ('jon', 'Jon', 2985)]
    for slug, label, root in characters:
        data, views, accessors = bytearray(), [], []
        parts = []
        for item in player.env.objects:
            if item.type.name != 'SkinnedMeshRenderer':
                continue
            part = item.read()
            transform = next(ref.component.path_id for ref in part.m_GameObject.read().m_Component if ref.component.type.name == 'Transform')
            if not player.under(transform, root) or not part.m_Mesh or not part.m_Bones:
                continue
            if not part.m_GameObject.read().m_IsActive:
                continue
            if item.path_id in player.low_detail:
                continue
            parts.append(part)
        char_nodes, char_meshes, char_skins = [], [], []
        bone_ids = set()
        for part in parts:
            for bone in part.m_Bones:
                id = bone.path_id
                while id and id != root:
                    bone_ids.add(id)
                    id = int(player.rows[id]['parent_id'])
        bone_order = sorted(bone_ids)
        bone_index = {id: i for i, id in enumerate(bone_order)}
        roots = []
        for id in bone_order:
            row = player.rows[id]
            parent = int(row['parent_id'])
            matrix = player.web_world(id)
            if parent in bone_index:
                matrix = np.linalg.inv(player.web_world(parent)) @ matrix
            name = row['name']
            if re.fullmatch(r'CC_Base_[LR]_(Upperarm|Thigh)', name):
                name += '_virtual'
            node = {'name': name, 'matrix': flatten(matrix)}
            children = [bone_index[k] for k in bone_order if int(player.rows[k]['parent_id']) == id]
            if children:
                node['children'] = children
            if parent not in bone_index:
                roots.append(bone_index[id])
            char_nodes.append(node)
        for part in parts:
            mesh = part.m_Mesh.read()
            handler = MeshHandler(mesh); handler.process()
            if handler.m_BoneWeights is None:
                continue
            count = len(handler.m_Vertices)
            points = np.asarray(handler.m_Vertices)[:, :3] * [-1, 1, 1]
            pos = accessor(points, '<f4', (-1, 3), 'VEC3')
            accessors[pos].update(min=points.min(axis=0).tolist(), max=points.max(axis=0).tolist())
            attrs = {'POSITION': pos}
            if handler.m_Normals is not None:
                normals = np.asarray(handler.m_Normals)[:, :3] * [-1, 1, 1]
                normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-8)
                attrs['NORMAL'] = accessor(normals, '<f4', (-1, 3), 'VEC3')
            if handler.m_UV0 is not None:
                uv = np.asarray(handler.m_UV0)[:, :2].copy(); uv[:, 1] = 1 - uv[:, 1]
                attrs['TEXCOORD_0'] = accessor(uv, '<f4', (-1, 2), 'VEC2')
            indices = np.asarray(handler.m_BoneIndices)
            weights = np.asarray(handler.m_BoneWeights)
            assert len(indices) == count and indices.shape == weights.shape
            indices = np.pad(indices[:, :4], ((0, 0), (0, max(0, 4-indices.shape[1]))))
            weights = np.pad(weights[:, :4], ((0, 0), (0, max(0, 4-weights.shape[1]))))
            weights /= np.maximum(weights.sum(axis=1, keepdims=True), 1e-12)
            assert indices.max() < len(part.m_Bones)
            attrs['JOINTS_0'] = accessor(indices, '<u2', (-1, 4), 'VEC4')
            attrs['WEIGHTS_0'] = accessor(weights, '<f4', (-1, 4), 'VEC4')
            inverses = []
            for pose in mesh.m_BindPose:
                matrix = np.array([[getattr(pose, f'e{r}{c}') for c in range(4)] for r in range(4)])
                inverses.append((MIRROR @ matrix @ MIRROR).T.ravel())
            ibm = accessor(inverses, '<f4', (-1, 16), 'MAT4')
            char_skins.append({'joints': [bone_index[bone.path_id] for bone in part.m_Bones], 'inverseBindMatrices': ibm})
            primitives = []
            for i, sub in enumerate(handler.get_triangles()):
                if not len(sub):
                    continue
                mat = original_material(part.m_Materials[min(i, len(part.m_Materials) - 1)])
                # Hair cards need the source alpha mask and both sides visible.
                if re.search(r'hair|lash|tear|occlusion', materials[mat].get('name', ''), re.I):
                    materials[mat].update(alphaMode='MASK', alphaCutoff=.35, doubleSided=True)
                primitives.append({'attributes': attrs, 'indices': accessor(np.asarray(sub)[:, ::-1], '<u4', (-1,), 'SCALAR'), 'material': mat})
            char_meshes.append({'primitives': primitives})
            roots.append(len(char_nodes))
            char_nodes.append({'name': mesh.m_Name, 'mesh': len(char_meshes) - 1, 'skin': len(char_skins) - 1})
        assert char_skins and any(n['name'] == 'CC_Base_R_Hand' for n in char_nodes), label
        doc.update(scenes=[{'nodes': roots, 'extras': {'complete': True, 'label': label}}], nodes=char_nodes,
                   meshes=char_meshes, skins=char_skins, accessors=accessors, bufferViews=views, buffers=[{'byteLength': len(data)}])
        js = json.dumps(doc, separators=(',', ':')).encode(); js += b' ' * (-len(js) % 4)
        file = extracted / f'character-{slug}.glb'
        temp = file.with_suffix('.tmp')
        temp.write_bytes(struct.pack('<5I', 0x46546C67, 2, 28 + len(js) + len(data), len(js), 0x4E4F534A)
                         + js + struct.pack('<2I', len(data), 0x004E4942) + data)
        temp.replace(file)
        library.append({'id': slug, 'name': label, 'url': f'/extracted/{file.name}'})
        print(label, len(parts), 'parts', file.stat().st_size, flush=True)
    (extracted / 'characters.json').write_text(json.dumps(library, indent=2), encoding='utf-8')

    stages = [{'id': 'baroque', 'name': 'Baroque', 'url': '/extracted/piano-preview-stage.glb'}]
    for slug, label, level in [('neo', 'Neo Piano', 'level4'), ('mechanical', 'Mechanical Room', 'level2')]:
        data, views, accessors, nodes, meshes, mesh_ids = bytearray(), [], [], [], [], {}
        other = Scene(source, level)
        for pitch, id in sorted(keys.items()):
            add_mesh(player, id, f'Key{pitch}', flat_material((.86, .82, .74) if pitch % 12 in (0, 2, 4, 5, 7, 9, 11) else (.026, .027, .03), 0))
        for id, renderer in other.renderers.items():
            if id not in other.meshes or not renderer.m_Enabled or renderer.object_reader.path_id in other.low_detail or not other.active(id, 0):
                continue
            name = other.rows[id]['name']
            if re.search(r'Shadow|Depth|Reflection|Dissolve|Key \d|Collider', name, re.I):
                continue
            add_mesh(other, id, name, role='piano' if slug == 'neo' else 'room')
        doc.pop('skins', None)
        doc.update(scenes=[{'nodes': list(range(len(nodes))), 'extras': stage_extras}], nodes=nodes, meshes=meshes,
                   accessors=accessors, bufferViews=views, buffers=[{'byteLength': len(data)}])
        js = json.dumps(doc, separators=(',', ':')).encode(); js += b' ' * (-len(js) % 4)
        file = extracted / f'stage-{slug}.glb'; temp = file.with_suffix('.tmp')
        temp.write_bytes(struct.pack('<5I', 0x46546C67, 2, 28 + len(js) + len(data), len(js), 0x4E4F534A)
                         + js + struct.pack('<2I', len(data), 0x004E4942) + data)
        temp.replace(file)
        stages.append({'id': slug, 'name': label, 'url': f'/extracted/{file.name}'})
        print(label, len(nodes), 'objects', file.stat().st_size, flush=True)
    (extracted / 'stages.json').write_text(json.dumps(stages, indent=2), encoding='utf-8')


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('Usage: python export-preview-stage.py <Concert Creator_Data directory>')
    export(Path(sys.argv[1]))
