"""Transfer the CC0 MakeHuman skin through its original UVs onto the authored hand UVs.

Run inside the saved v6 Blender scene. This uses no Concert Creator texture pixels.
"""
import hashlib
import json
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Vector

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / 'hand-workshop/source-makehuman'
TEXTURE = SOURCE / 'young_lightskinned_female_diffuse.png'
EXPECTED_SHA256 = 'b2a6ac8cd4f9febdb447368e29c76cd68410bb66e46d9dcfa2d5f75126eea8fc'


def source_hand(side, material):
    vertices, uvs, faces, face_uvs = [], [], [], []
    group = ''
    for line in (SOURCE / 'base.obj').read_text().splitlines():
        parts = line.split()
        if not parts:
            continue
        if parts[0] == 'v':
            vertices.append(Vector([float(v) * .1 for v in parts[1:4]]))
        elif parts[0] == 'vt':
            uvs.append(tuple(float(v) for v in parts[1:3]))
        elif parts[0] == 'g':
            group = parts[1]
        elif parts[0] == 'f' and group == 'body':
            corners = [p.split('/') for p in parts[1:]]
            faces.append([int(p[0]) - 1 for p in corners])
            face_uvs.append([int(p[1]) - 1 for p in corners])
    definition = json.loads((SOURCE / 'default.mhskel').read_text())
    weights = json.loads((SOURCE / 'default_weights.mhw').read_text())['weights']

    def point(name, end):
        ids = definition['joints'][definition['bones'][name][end]]
        return sum((vertices[i] for i in ids), Vector()) / len(ids)

    sign = 1 if side == 'R' else -1
    wrist = point('wrist.' + side, 'head')
    forward = (point('finger3-3.' + side, 'tail') - wrist).normalized()
    across = point('finger5-1.' + side, 'head') - point('finger2-1.' + side, 'head')
    across = (across - forward * across.dot(forward)).normalized()
    normal = sign * across.cross(forward).normalized()
    source_basis = Matrix((across, normal, forward)).transposed()
    target_basis = Matrix(((sign, 0, 0), (0, 1, 0), (0, 0, -1))).transposed()
    rotation = target_basis @ source_basis.transposed()
    to_blender = Matrix(((1, 0, 0), (0, 0, -1), (0, 1, 0)))
    offset = Vector((.105 * sign, 0, 0))
    totals = {}
    for name, items in weights.items():
        if name.endswith('.' + side) and name.startswith(('wrist.', 'lowerarm01.', 'lowerarm02.', 'metacarpal', 'finger')):
            for index, weight in items:
                totals[index] = totals.get(index, 0) + weight
    direction = (point('lowerarm01.' + side, 'head') - wrist).normalized()
    keep = {i for i, weight in totals.items() if weight > .94 and (vertices[i] - wrist).dot(direction) < .185}
    selected = [i for i, face in enumerate(faces) if all(v in keep for v in face)]
    used = sorted({v for i in selected for v in faces[i]})
    lookup = {old: new for new, old in enumerate(used)}
    mesh = bpy.data.meshes.new('CC0 UV transfer surface')
    mesh.from_pydata([to_blender @ (rotation @ (vertices[i] - wrist) + offset) for i in used], [],
                     [[lookup[v] for v in faces[i]] for i in selected])
    uv = mesh.uv_layers.new(name='MakeHuman original UV')
    for polygon, original in zip(mesh.polygons, selected):
        polygon.use_smooth = True
        for loop, uv_index in zip(polygon.loop_indices, face_uvs[original]):
            uv.data[loop].uv = uvs[uv_index]
    obj = bpy.data.objects.new('CC0 texture transfer ' + side, mesh)
    bpy.context.collection.objects.link(obj)
    mesh.materials.append(material)
    subdivision = obj.modifiers.new('Same source subdivision as authored skin', 'SUBSURF')
    subdivision.levels = subdivision.render_levels = 2
    return obj


def main():
    assert hashlib.sha256(TEXTURE.read_bytes()).hexdigest() == EXPECTED_SHA256
    folder = Path(bpy.data.filepath).parent
    assert folder.name == 'blender-v6', folder
    scene = bpy.context.scene
    scene.frame_set(1)
    coverage = {}
    for side in ('R', 'L'):
        bpy.data.objects[f'Piano_{side}_Rig'].location = (0, 0, 0)
    bpy.context.view_layer.update()
    source_material = bpy.data.materials.new('MakeHuman CC0 skin transfer')
    source_material.use_nodes = True
    nodes, links = source_material.node_tree.nodes, source_material.node_tree.links
    texture = nodes.new('ShaderNodeTexImage')
    texture.image = bpy.data.images.load(str(TEXTURE), check_existing=False)
    texture.image.colorspace_settings.name = 'sRGB'
    emission = nodes.new('ShaderNodeEmission')
    links.new(texture.outputs['Color'], emission.inputs['Color'])
    links.new(emission.outputs[0], nodes.get('Material Output').inputs['Surface'])
    scene.render.engine = 'CYCLES'
    scene.cycles.samples = 1
    scene.render.bake.margin = 12
    scene.render.bake.use_selected_to_active = True
    scene.render.bake.cage_extrusion = .003
    scene.render.bake.max_ray_distance = .006
    for side in ('R', 'L'):
        obj = bpy.data.objects[f'Blender_{side}_Hand']
        source = source_hand(side, source_material)
        material = obj.data.materials[0]
        target = material.node_tree.nodes.new('ShaderNodeTexImage')
        image = bpy.data.images.new(f'CC0 detailed skin {side}', width=2048, height=2048)
        image.colorspace_settings.name = 'sRGB'
        target.image = image
        material.node_tree.nodes.active = target
        bpy.ops.object.select_all(action='DESELECT')
        source.select_set(True)
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.bake(type='EMIT')
        # The authored forearm end cap has no source UV surface; preserve its existing skin color.
        previous = bpy.data.images.load(str(folder / f'skin-{side.lower()}-color.png'), check_existing=False)
        current_pixels = np.empty(2048 * 2048 * 4, dtype=np.float32)
        previous_pixels = np.empty_like(current_pixels)
        image.pixels.foreach_get(current_pixels)
        previous.pixels.foreach_get(previous_pixels)
        current_pixels = current_pixels.reshape(-1, 4)
        previous_pixels = previous_pixels.reshape(-1, 4)
        surface = previous_pixels[:, :3].max(axis=1) > .02
        missing = surface & (current_pixels[:, :3].max(axis=1) < .002)
        coverage[side] = float(missing.sum() / max(1, surface.sum()))
        assert coverage[side] < .10, ('source projection missed too much skin', side, coverage[side])
        current_pixels[missing] = previous_pixels[missing]
        image.pixels.foreach_set(current_pixels.ravel())
        image.filepath_raw = str(folder / f'skin-{side.lower()}-cc0-color.png')
        image.file_format = 'PNG'
        image.save()
        image.pack()
        material.node_tree.links.new(target.outputs['Color'], material.node_tree.nodes.get('Principled BSDF').inputs['Base Color'])
        bpy.data.objects.remove(source, do_unlink=True)
    scene.render.bake.use_selected_to_active = False
    exported = [o for o in scene.objects if o.name.startswith(('Piano_R_Rig', 'Piano_L_Rig', 'Blender_R_Hand', 'Blender_L_Hand')) or o.name.endswith('_Nail')]
    # The Blender material uses dynamic wrinkle mixing; glTF receives its neutral normal input.
    restore = []
    for side in ('R', 'L'):
        material = bpy.data.objects[f'Blender_{side}_Hand'].data.materials[0]
        normal = material.node_tree.nodes.get('Principled BSDF').inputs['Normal'].links[0].from_node
        previous = normal.inputs['Color'].links[0].from_socket
        neutral = next(n for n in material.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image and Path(n.image.filepath_raw).name == f'skin-{side.lower()}-normal.png')
        material.node_tree.links.new(neutral.outputs['Color'], normal.inputs['Color'])
        restore.append((material, normal, previous))
    bpy.ops.object.select_all(action='DESELECT')
    for obj in exported:
        obj.select_set(True)
    glb = folder / 'hands-v6.glb'
    bpy.ops.export_scene.gltf(filepath=str(glb), export_format='GLB', use_selection=True,
        export_apply=False, export_animations=False, export_skins=True, export_yup=True,
        export_morph=True, export_morph_normal=True, export_morph_tangent=False,
        export_try_sparse_sk=False, export_attributes=False)
    for material, normal, previous in restore:
        material.node_tree.links.new(previous, normal.inputs['Color'])
    for side in ('R', 'L'):
        bpy.data.objects[f'Piano_{side}_Rig'].location = (0, -.060, .052)
    manifest_path = folder / 'hands-v6.rig.json'
    manifest = json.loads(manifest_path.read_text())
    manifest['skinTextureSource'] = {
        'name': 'MakeHuman young_caucasian_female / young_lightskinned_female_diffuse.png',
        'license': 'CC0', 'sha256': EXPECTED_SHA256,
        'source': 'https://static.makehumancommunity.org/assets/assetpacks/makehuman_system_assets.html',
        'transfer': 'Original MakeHuman UVs projected onto authored hand UVs; no Concert Creator texture pixels.',
        'unmappedUvFractionFilledFromAuthoredSkin': coverage,
    }
    manifest['sourceHashes'][glb.name] = hashlib.sha256(glb.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest, indent=2) + '\n')
    scene.frame_set(80)
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(folder / 'piano-hands-v6.blend'))
    print('CC0_HAND_SKIN_TRANSFERRED')


if __name__ == '__main__':
    main()
