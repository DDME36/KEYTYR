"""Correct thumb rest axes, use integrated anatomical nails, and soften skin details."""
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import shutil

import bpy
import numpy as np
from mathutils import Quaternion, Vector

ROOT = Path(__file__).resolve().parent
WORKSHOP = ROOT / 'hand-workshop'
OUT = WORKSHOP / 'blender-v7'
spec = importlib.util.spec_from_file_location('surface', ROOT / 'build-blender-hands-v4.py')
SURFACE = importlib.util.module_from_spec(spec)
spec.loader.exec_module(SURFACE)


def smooth(a, b, x):
    t = np.clip((x-a)/(b-a), 0, 1)
    return t*t*(3-2*t)


def texture_node(material, path):
    node = material.node_tree.nodes.new('ShaderNodeTexImage')
    node.image = bpy.data.images.load(str(path), check_existing=False)
    node.image.colorspace_settings.name = 'sRGB' if 'color' in path.name else 'Non-Color'
    node.image.pack()
    return node


def vertex_colors(obj, image):
    pixels = np.array(image.pixels[:], dtype=np.float32).reshape(image.size[1], image.size[0], 4)
    result = np.zeros((len(obj.data.vertices), 3))
    counts = np.zeros(len(result))
    for loop in obj.data.loops:
        uv = obj.data.uv_layers.active.data[loop.index].uv
        x = min(image.size[0]-1, max(0, int(uv.x*image.size[0])))
        y = min(image.size[1]-1, max(0, int(uv.y*image.size[1])))
        result[loop.vertex_index] += pixels[y, x, :3]
        counts[loop.vertex_index] += 1
    return result / np.maximum(1, counts[:, None])


def attribute_node(obj, material, name, values):
    attr = obj.data.attributes.new(name, 'FLOAT', 'POINT')
    attr.data.foreach_set('value', np.asarray(values, np.float32))
    node = material.node_tree.nodes.new('ShaderNodeAttribute')
    node.attribute_name = name
    return node.outputs['Fac']


def update_material(obj, side, points, nail_mask, material):
    nodes, links = material.node_tree.nodes, material.node_tree.links
    bsdf = nodes.get('Principled BSDF')
    # Fade the authored crease field on the palm and remove the misplaced thumb-web lines.
    dorsal = smooth(-.004, .010, points[:, 2])
    thumb_web = np.exp(-(((points[:, 0]-(.080 if side=='R' else -.080))/.026)**4 + ((points[:, 1]-.052)/.035)**4))
    detail = (.10+.90*dorsal)*(1-thumb_web)
    detail *= 1-.92*nail_mask
    detail_socket = attribute_node(obj, material, 'v7_detail_fade', detail)
    for suffix in ('normal', 'wrinkle-normal'):
        original = texture_node(material, WORKSHOP/'blender-v6'/f'skin-{side.lower()}-{suffix}.png')
        mix = nodes.new('ShaderNodeMixRGB')
        mix.inputs[1].default_value = (.5, .5, 1, 1)
        links.new(original.outputs['Color'], mix.inputs[2])
        links.new(detail_socket, mix.inputs[0])
        SURFACE.bake_image(obj, material, f'skin-{side.lower()}-{suffix}', 'EMIT', mix.outputs[0], size=2048)
    color = texture_node(material, WORKSHOP/'blender-v6'/f'skin-{side.lower()}-cc0-color.png')
    arm_fade = 1-smooth(-.060, -.004, points[:, 1])
    arm_socket = attribute_node(obj, material, 'v7_forearm_color_fade', arm_fade*.86)
    mix = nodes.new('ShaderNodeMixRGB')
    links.new(arm_socket, mix.inputs[0])
    links.new(color.outputs['Color'], mix.inputs[1])
    srgb = np.array([.79, .655, .565])
    linear = np.where(srgb <= .04045, srgb/12.92, ((srgb+.055)/1.055)**2.4)
    mix.inputs[2].default_value = (*linear, 1)
    albedo = SURFACE.bake_image(obj, material, f'skin-{side.lower()}-color', 'EMIT', mix.outputs[0], size=2048)
    links.new(albedo.outputs['Color'], bsdf.inputs['Base Color'])
    roughness = attribute_node(obj, material, 'v7_skin_roughness', .55-.27*nail_mask)
    rough_map = SURFACE.bake_image(obj, material, f'skin-{side.lower()}-roughness', 'EMIT', roughness, size=2048)
    links.new(rough_map.outputs['Color'], bsdf.inputs['Roughness'])
    normal = nodes.new('ShaderNodeNormalMap')
    neutral = texture_node(material, OUT/f'skin-{side.lower()}-normal.png')
    links.new(neutral.outputs['Color'], normal.inputs['Color'])
    links.new(normal.outputs['Normal'], bsdf.inputs['Normal'])
    return normal


def volume_corrective(points, obj, arm, bone, axis_world, angle):
    weight = np.zeros(len(points))
    group_ids = {obj.vertex_groups[b.name].index for b in [bone, *bone.children_recursive]}
    for vertex in obj.data.vertices:
        weight[vertex.index] = sum(g.weight for g in vertex.groups if g.group in group_ids)
    weight = np.clip(weight, 0, 1)
    rotation = np.array(Quaternion(Vector(axis_world), angle).to_matrix())
    matrix = (1-weight[:, None, None])*np.eye(3) + weight[:, None, None]*rotation
    center = np.array(bone.head_local)
    relative = points-center
    linear = np.einsum('nij,nj->ni', matrix, relative)
    twist = 2*np.arctan2(weight*math.sin(angle/2), 1-weight+weight*math.cos(angle/2))
    rounded = relative*np.cos(twist)[:, None]
    rounded += np.cross(axis_world, relative)*np.sin(twist)[:, None]
    rounded += np.outer(relative@axis_world, axis_world)*(1-np.cos(twist))[:, None]
    return np.linalg.solve(matrix, (rounded-linear)[..., None])[..., 0]


def main():
    OUT.mkdir(exist_ok=True)
    SURFACE.OUT = OUT
    # Recover the anatomical surface before the incorrectly positioned overlay nail beds were added.
    bpy.ops.wm.open_mainfile(filepath=str(WORKSHOP/'blender-v3/piano-hands-v3.blend'))
    bpy.context.scene.frame_set(1)
    native = {}
    for side in ('R', 'L'):
        obj = bpy.data.objects[f'Blender_{side}_Hand']
        bpy.context.view_layer.objects.active = obj
        subdivision = next(m for m in obj.modifiers if m.type=='SUBSURF')
        bpy.ops.object.modifier_apply(modifier=subdivision.name)
        native[side] = SURFACE.coords(obj.data)
    bpy.ops.wm.open_mainfile(filepath=str(WORKSHOP/'blender-v6/piano-hands-v6.blend'))
    bpy.context.scene.frame_set(1)
    manifest = json.loads((WORKSHOP/'blender-v6/hands-v6.rig.json').read_text())
    manifest['revision'] = 'blender-hands-v7'
    manifest.pop('nailDesign', None)
    manifest['nails'] = {'representation':'integrated skin surface with a slight crown and roughness mask; no overlay plates', 'hands':{}}
    manifest['thumbRevision'] = {'restBasis':'local Z aligned to the anatomical lateral nail normal',
        'geometryNote':'The source thumb skin and painted nail already face laterally. Rest bone bases are aligned to that skin, without twisting it a second time.',
        'flexion':'towards the little-finger side in the palm plane',
        'abduction':'positive CMC rotation moves away from the palm plane in the palmar direction', 'hands':{}}
    for obj in list(bpy.data.objects):
        if obj.name.endswith('_Nail'):
            bpy.data.objects.remove(obj, do_unlink=True)
    exported, normal_nodes = [], {}
    for side in ('R', 'L'):
        sign = 1 if side=='R' else -1
        obj = bpy.data.objects[f'Blender_{side}_Hand']
        arm = bpy.data.objects[f'Piano_{side}_Rig']
        arm.location = (0, 0, 0)
        arm.animation_data_clear()
        obj.data.shape_keys.animation_data_clear()
        for pb in arm.pose.bones:
            pb.rotation_mode = 'QUATERNION'
            pb.rotation_quaternion = Quaternion()
        old = SURFACE.coords(obj.data)
        points = native[side].copy()
        assert len(points)==len(old)
        material = obj.data.materials[0]
        color = texture_node(material, WORKSHOP/'blender-v6'/f'skin-{side.lower()}-cc0-color.png')
        sampled = vertex_colors(obj, color.image)
        nail_mask = np.zeros(len(points))
        regions = {}
        finger_specs = manifest['hands'][side]['fingers']
        for digit, finger in finger_specs.items():
            bone = arm.data.bones[finger['jointNames'][-1]]
            group = obj.vertex_groups[bone.name].index
            weights = np.array([sum(g.weight for g in v.groups if g.group==group) for v in obj.data.vertices])
            forward = np.array((bone.tail_local-bone.head_local).normalized())
            along = (points-np.array(bone.head_local))@forward
            candidate = (weights>.9) & (along>bone.length*.4)
            ratio = sampled[:, 2]/np.maximum(.01, sampled[:, 1])
            selected = candidate & (ratio>.965)
            assert selected.sum()>8, (side, digit, selected.sum())
            normals = np.array([v.normal[:] for v in obj.data.vertices])
            outward = normals[selected].mean(0)
            outward -= forward*(outward@forward)
            outward /= np.linalg.norm(outward)
            local_mask = smooth(.91, .975, ratio)*smooth(.3, .55, along/bone.length)*smooth(.7, .95, weights)
            local_mask *= smooth(.5, .85, normals@outward)
            nail_mask = np.maximum(nail_mask, local_mask)
            center = points[selected].mean(0)
            regions[digit] = {'jointName':bone.name, 'centerBindM':center.tolist(), 'normalBind':outward.tolist(),
                'vertexCount':int((local_mask>.5).sum()), 'crownAddedM':.00010}
            points += normals*(local_mask*.00010)[:, None]
        thumb_normal = Vector(regions['1']['normalBind'])
        bpy.context.view_layer.objects.active = arm
        bpy.ops.object.mode_set(mode='EDIT')
        rolls = {}
        for name in finger_specs['1']['jointNames']:
            bone = arm.data.edit_bones[name]
            before = bone.roll
            bone.align_roll(thumb_normal)
            rolls[name] = math.degrees(math.atan2(math.sin(bone.roll-before), math.cos(bone.roll-before)))
        bpy.ops.object.mode_set(mode='OBJECT')
        bpy.context.view_layer.update()
        thumb = finger_specs['1']
        thumb['flexAxesLocal'] = []
        for name in thumb['jointNames']:
            bone = arm.data.bones[name]
            forward = (bone.tail_local-bone.head_local).normalized()
            world_axis = forward.cross(Vector((sign, 0, 0))).normalized()
            thumb['flexAxesLocal'].append(list(bone.matrix_local.to_3x3().inverted()@world_axis))
        cmc = arm.data.bones[thumb['jointNames'][0]]
        forward = (cmc.tail_local-cmc.head_local).normalized()
        abduction = cmc.matrix_local.to_3x3().inverted()@forward.cross(Vector((0, 0, -1))).normalized()
        thumb['abduction'] = {'dof':'f1_abd', 'jointName':cmc.name, 'axisLocal':list(abduction), 'limitDeg':[-15,45],
            'positiveMeaning':'palmar abduction away from palm plane'}
        thumb['cmcRoll']['limitDeg'] = [-35, 35]
        thumb['cmcRoll']['composition'] = 'qRest * qFlex * qAbduction * qRoll; roll is a delta about the opposed rest pose'
        distal = arm.data.bones[thumb['jointNames'][-1]]
        pad_world = Vector(regions['1']['centerBindM'])-thumb_normal*.011
        thumb['padOffsetDistalLocal'] = list(distal.matrix_local.inverted()@pad_world)
        thumb['padNormalDistalLocal'] = list(distal.matrix_local.to_3x3().inverted()@(-thumb_normal))
        manifest['thumbRevision']['hands'][side] = {'boneRollDeltaDeg':rolls, 'nailNormalBind':list(thumb_normal),
            'nailAngleFromPalmNormalDeg':math.degrees(math.acos(abs(thumb_normal.z)))}
        for digit, region in regions.items():
            bone = arm.data.bones[region['jointName']]
            region['centerDistalLocalM'] = list(bone.matrix_local.inverted()@Vector(region['centerBindM']))
            region['normalDistalLocal'] = list(bone.matrix_local.to_3x3().inverted()@Vector(region['normalBind']))
        manifest['nails']['hands'][side] = regions
        keys = obj.data.shape_keys.key_blocks
        for key in keys:
            values = np.empty(len(points)*3, np.float32)
            key.data.foreach_get('co', values)
            SURFACE.set_coords(key.data, values.reshape(-1,3)-old+points)
            key.value = 0
        SURFACE.set_coords(obj.data.vertices, points)
        hand_spec = manifest['surfaceCorrectives']['hands'][side]
        for entry in hand_spec['targets']:
            bone = arm.data.bones[entry['jointName']]
            if '_Thumb_' in bone.name:
                j = thumb['jointNames'].index(bone.name)
                entry['axisLocal'] = thumb['flexAxesLocal'][j]
                world_axis = np.array(bone.matrix_local.to_3x3()@Vector(entry['axisLocal']))
                correction = volume_corrective(points, obj, arm, bone, world_axis, math.radians(entry['angleRangeDeg'][1]))
                SURFACE.set_coords(keys[entry['name']].data, points+correction)
                entry['maxBindDeltaM'] = float(np.linalg.norm(correction,axis=1).max())
            SURFACE.driver(keys[entry['name']], arm.pose.bones[bone.name], entry['axisLocal'], entry['angleRangeDeg'])
        hand_spec['restBoundsAfterM'] = [points.min(0).tolist(), points.max(0).tolist()]
        hand_spec['restMaxDisplacementM'] = float(np.linalg.norm(points-native[side],axis=1).max())
        for name in hand_spec['wrinkle']['maskTextures']:
            shutil.copyfile(WORKSHOP/'blender-v6'/name, OUT/name)
        normal_nodes[side] = update_material(obj, side, points, nail_mask, material)
        exported.extend([obj, arm])
    manifest['surfaceChange'].update(boneRestTransformsChanged=True, skinThicknessChanged=True,
        recalibrationRequired=True, invalidateMotionCache=True,
        details='Thumb rest bases match lateral native nails; in-palm flexion and palmar abduction are separated. Overlay plates and their wrong nail beds are removed. Integrated nails use the skin collision mesh.')
    scene = bpy.context.scene
    for frame, amount, roll in [(1,0,0),(40,.25,0),(80,.5,0),(120,.9,0),(200,0,-35),(240,0,35)]:
        for side in ('R','L'):
            arm = bpy.data.objects[f'Piano_{side}_Rig']
            for digit, finger in manifest['hands'][side]['fingers'].items():
                for j, name in enumerate(finger['jointNames']):
                    pb = arm.pose.bones[name]
                    degrees = ([28,50,42] if digit=='1' else [32,61,40])[j]*amount
                    pb.rotation_quaternion = Quaternion(Vector(finger['flexAxesLocal'][j]), math.radians(degrees))
                    if digit=='1' and j==0:
                        pb.rotation_quaternion @= Quaternion((0,1,0), math.radians(roll))
                    pb.keyframe_insert('rotation_quaternion', frame=frame)
    scene.frame_set(1)
    bpy.context.view_layer.update()
    bpy.ops.object.select_all(action='DESELECT')
    for obj in exported:
        obj.select_set(True)
    glb = OUT/'hands-v7.glb'
    bpy.ops.export_scene.gltf(filepath=str(glb),export_format='GLB',use_selection=True,
        export_apply=False,export_animations=False,export_skins=True,export_yup=True,
        export_morph=True,export_morph_normal=True,export_morph_tangent=False,
        export_try_sparse_sk=False,export_attributes=False)
    manifest['sourceHashes'] = {'hands-v6.glb':hashlib.sha256((WORKSHOP/'blender-v6/hands-v6.glb').read_bytes()).hexdigest(),
        glb.name:hashlib.sha256(glb.read_bytes()).hexdigest()}
    (OUT/'hands-v7.rig.json').write_text(json.dumps(manifest,indent=2,allow_nan=False)+'\n')
    # Restore native dynamic wrinkle mixing using the same packed masks as the browser.
    for side in ('R','L'):
        obj = bpy.data.objects[f'Blender_{side}_Hand']
        material = obj.data.materials[0]
        nodes, links = material.node_tree.nodes, material.node_tree.links
        normal = normal_nodes[side]
        mix = nodes.new('ShaderNodeMixRGB')
        neutral = texture_node(material,OUT/f'skin-{side.lower()}-normal.png')
        flexed = texture_node(material,OUT/f'skin-{side.lower()}-wrinkle-normal.png')
        links.new(neutral.outputs['Color'],mix.inputs[1])
        links.new(flexed.outputs['Color'],mix.inputs[2])
        old_mix = next(n for n in nodes if n.type=='MIX_RGB' and n!=mix and n.inputs[0].is_linked and n.inputs[0].links[0].from_node.type=='CLAMP')
        links.new(old_mix.inputs[0].links[0].from_socket,mix.inputs[0])
        links.new(mix.outputs[0],normal.inputs['Color'])
        bpy.data.objects[f'Piano_{side}_Rig'].location=(0,-.060,.052)
    scene.frame_set(80)
    bpy.context.preferences.filepaths.save_version=0
    bpy.ops.wm.save_as_mainfile(filepath=str(OUT/'piano-hands-v7.blend'))
    print('V7_BUILT',json.dumps(manifest['thumbRevision']))


if __name__=='__main__':
    main()
