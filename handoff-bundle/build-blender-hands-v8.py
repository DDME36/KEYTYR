"""Build the model-only v8 surface from the editable v7 rig."""
import hashlib
import importlib.util
import json
import shutil
from pathlib import Path

import bpy
import numpy as np

root = Path(__file__).resolve().parent / 'hand-workshop'
source = root / 'blender-v7'
out = root / 'blender-v8'
out.mkdir(exist_ok=True)
bpy.ops.wm.open_mainfile(filepath=str(source / 'piano-hands-v7.blend'))
spec = importlib.util.spec_from_file_location('surface_baker', root.parent/'build-blender-hands-v4.py')
baker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(baker)
baker.OUT = out
scene = bpy.context.scene
scene.frame_set(1)
manifest = json.loads((source / 'hands-v7.rig.json').read_text())
bpy.ops.object.select_all(action='DESELECT')
saved_links = []
for side, sign in [('R', 1), ('L', -1)]:
    arm = bpy.data.objects[f'Piano_{side}_Rig']
    obj = bpy.data.objects[f'Blender_{side}_Hand']
    arm.location = (0, 0, 0)
    arm.select_set(True)
    obj.select_set(True)
    blocks = obj.data.shape_keys.key_blocks
    p = np.array([v.co[:] for v in blocks[0].data])
    x, y, z = p.T
    x = sign*x
    def bump(cx, cy, sx, sy):
        return np.exp(-((x-cx)/sx)**2-((y-cy)/sy)**2)
    # Move the commissure forward and radially, feathering into both metacarpals.
    web = bump(.071, .068, .014, .019)
    delta = np.zeros_like(p)
    delta[:, 0] = -sign*.0033*web
    delta[:, 1] = .0048*web
    dorsal = np.clip((z+.003)/.014, 0, 1)
    dorsal = dorsal**2*(3-2*dorsal)
    for digit in ('2','3','4','5'):
        bone = arm.data.bones[manifest['hands'][side]['fingers'][digit]['jointNames'][0]]
        cx, cy, _ = bone.head_local
        cx *= sign
        u = np.clip((y-.008)/(cy-.008), 0, 1)
        line = .103 + (cx-.103)*(.30+.70*u) + .0015*np.sin(np.pi*u)
        ridge = np.exp(-((x-line)/.0035)**2-((y-.054)/.034)**4)
        delta[:, 2] += dorsal*(.00115*ridge+.00155*bump(cx,cy,.007,.009))
    assert .003 < np.linalg.norm(delta, axis=1).max() < .007
    # Preserve every existing relative corrective by moving its basis by the same field.
    for block in blocks:
        coords = np.empty(p.size, np.float32)
        block.data.foreach_get('co', coords)
        block.data.foreach_set('co', (coords.reshape(-1,3)+delta).astype(np.float32).ravel())
    obj.data.update()
    nodes = obj.data.materials[0].node_tree
    bsdf = nodes.nodes.get('Principled BSDF')
    color_node = bsdf.inputs['Base Color'].links[0].from_node
    image = color_node.image.copy()
    h, w = image.size[1], image.size[0]
    pixels = np.empty((h, w, 4), np.float32)
    image.pixels.foreach_get(pixels.ravel())
    rgb = pixels[:, :, :3]
    # Work in linear light. Retain the photographed creases and pigment variation.
    luminance = rgb @ np.array([.2126, .7152, .0722], np.float32)
    local = luminance.copy()
    for axis in (0, 1):
        local = (2*local + np.roll(local, 6, axis) + np.roll(local, -6, axis))*.25
    relief = np.clip((luminance-local)/(local+.04), -.18, .18)
    # Cap contrast near atlas boundaries. Keep nail highlights and faint palm lines.
    rgb *= (1+.48*relief[:, :, None])
    rgb[:] = np.clip(rgb**1.10 * np.array([.79, .73, .70]), 0, 1)
    image.pixels.foreach_set(pixels.ravel())
    image.update()
    image.filepath_raw = str(out/f'skin-{side.lower()}-color.png')
    image.file_format = 'PNG'
    image.save()
    # Reload the saved PNG so Blender and the GLB exporter use identical encoded bytes.
    color_node.image = bpy.data.images.load(image.filepath_raw, check_existing=False)
    color_node.image.pack()
    bpy.data.images.remove(image)
    # Local reflection changes reveal the knuckles as the hand turns under the key light.
    relief = np.zeros(len(p))
    for finger in manifest['hands'][side]['fingers'].values():
        for joint in finger['jointNames']:
            center = np.array(arm.data.bones[joint].head_local)
            radius = .010 if joint.endswith('MCP') else .006
            relief += np.exp(-np.sum(((p-center)/[radius,radius,.019])**2,axis=1))
    attribute = obj.data.attributes.new('dorsal_joint_roughness','FLOAT','POINT')
    attribute.data.foreach_set('value', (.065*dorsal*np.minimum(relief,1)).astype(np.float32))
    mask = nodes.nodes.new('ShaderNodeAttribute')
    mask.attribute_name = attribute.name
    rough = bsdf.inputs['Roughness']
    add = nodes.nodes.new('ShaderNodeMath')
    add.operation = 'ADD'
    nodes.links.new(rough.links[0].from_socket, add.inputs[0])
    nodes.links.new(mask.outputs['Fac'], add.inputs[1])
    rough_map = baker.bake_image(obj,obj.data.materials[0],f'skin-{side.lower()}-joint-roughness',
                                 'EMIT',add.outputs[0],size=2048)
    nodes.links.new(rough_map.outputs['Color'],rough)
    normal = bsdf.inputs['Normal'].links[0].from_node
    normal.inputs['Strength'].default_value = 1.18
    socket = normal.inputs['Color']
    mix = socket.links[0].from_node
    saved_links.append((nodes, mix.outputs[0], socket))
    nodes.links.new(mix.inputs[1].links[0].from_socket, socket)
    wrinkle = manifest['surfaceCorrectives']['hands'][side]['wrinkle']
    for image in [wrinkle['flexedNormal'], *wrinkle['maskTextures']]:
        shutil.copyfile(source/image, out/image)
bpy.ops.object.select_all(action='DESELECT')
for side in ('L','R'):
    for name in (f'Blender_{side}_Hand',f'Piano_{side}_Rig'):
        bpy.data.objects[name].select_set(True)
bpy.context.view_layer.update()
glb = out/'hands-v8.glb'
bpy.ops.export_scene.gltf(filepath=str(glb), export_format='GLB', use_selection=True,
    export_apply=False, export_animations=False, export_skins=True, export_yup=True,
    export_morph=True, export_morph_normal=True, export_try_sparse_sk=False, export_attributes=False)
manifest['revision'] = 'blender-hands-v8'
manifest['surfaceChange'].update(boneRestTransformsChanged=False, skinThicknessChanged=True,
    recalibrationRequired=True, invalidateMotionCache=True,
    details='Broader first web, raised dorsal extensor contours and MCP heads. Bone lengths and axes match v7.')
manifest['sourceHashes'] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in [source/'hands-v7.glb', glb]}
(out/'hands-v8.rig.json').write_text(json.dumps(manifest,indent=2)+'\n')
for tree, output, socket in saved_links:
    tree.links.new(output, socket)
for side in ('L','R'):
    bpy.data.objects[f'Piano_{side}_Rig'].location = (0,-.060,.052)
scene.frame_set(80)
bpy.context.preferences.filepaths.save_version=0
bpy.ops.wm.save_as_mainfile(filepath=str(out/'piano-hands-v8.blend'))
