"""Run in Blender. Build joint details and portable morph correctives from the v3 scene."""

import hashlib
import importlib.util
import json
import math
from pathlib import Path
import struct

import bpy
import numpy as np
from mathutils import Vector, Quaternion

ROOT = Path(__file__).resolve().parent
WORKSHOP = ROOT / 'hand-workshop'
OUT = WORKSHOP / 'blender-v4'
DETAILS = None
SPEC = importlib.util.spec_from_file_location('hand_builder', ROOT / 'build-blender-hands.py')
BASE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BASE)
MANIFEST = json.loads((WORKSHOP / 'blender-v3/hands-v3.rig.json').read_text())


def coords(mesh):
    values = np.empty(len(mesh.vertices)*3, np.float32)
    mesh.vertices.foreach_get('co', values)
    return values.reshape(-1, 3).astype(float)


def set_coords(block, values):
    block.foreach_set('co', np.asarray(values, np.float32).ravel())


def frame(bone):
    center = np.array(bone.head_local)
    forward = np.array((bone.tail_local-bone.head_local).normalized())
    dorsal = np.array([0., 0., 1.])
    dorsal -= forward*forward[2]
    dorsal /= np.linalg.norm(dorsal)
    lateral = np.cross(forward, dorsal)
    return center, forward, dorsal, lateral


def joint_profile(points, bone):
    center, forward, dorsal, lateral = frame(bone)
    offset = points-center
    along, across, height = offset@forward, offset@lateral, offset@dorsal
    mask = np.exp(-.5*((along/.0045)**2+(across/.0065)**2))
    mask *= np.clip(height/.004, 0, 1)
    return mask, along, dorsal


def driver(key, bone, axis, limits):
    bone['v4_flex_deg']=0.0
    fc = bone.driver_add('["v4_flex_deg"]')
    fc.driver.type = 'SCRIPTED'
    for index in range(4):
        var = fc.driver.variables.new()
        var.name = 'q'+str(index)
        var.type = 'SINGLE_PROP'
        var.targets[0].id = bone.id_data
        var.targets[0].data_path = f'pose.bones["{bone.name}"].rotation_quaternion[{index}]'
    dot = '+'.join(f'q{i+1}*({value:.12g})' for i, value in enumerate(axis))
    # Quaternion sign is canonicalized before taking the signed flex twist.
    fc.driver.expression = f'2*atan2(({dot})*(1 if q0>=0 else -1),abs(q0))*180/pi'
    assert len(fc.driver.expression)<255
    fc=key.driver_add('value')
    fc.driver.type='SCRIPTED'
    var=fc.driver.variables.new()
    var.name='angle'
    var.type='SINGLE_PROP'
    var.targets[0].id=bone.id_data
    var.targets[0].data_path=f'pose.bones["{bone.name}"]["v4_flex_deg"]'
    low, high = limits
    t = f'min(1,max(0,(angle-{low})/{high-low}))'
    fc.driver.expression = f'({t})*({t})*(3-2*({t}))'


def image_node(material, image):
    node = material.node_tree.nodes.new('ShaderNodeTexImage')
    node.image = image
    node.interpolation = 'Linear'
    return node


def bake_image(obj, material, name, mode, source=None, size=1024):
    image = bpy.data.images.new(name, width=size, height=size)
    image.colorspace_settings.name = 'sRGB' if name.endswith('-color') else 'Non-Color'
    target = image_node(material, image)
    nodes, links = material.node_tree.nodes, material.node_tree.links
    out = nodes.get('Material Output')
    previous = out.inputs['Surface'].links[0].from_socket
    emission = None
    if source is not None:
        emission = nodes.new('ShaderNodeEmission')
        links.new(source, emission.inputs['Color'])
        links.new(emission.outputs[0], out.inputs['Surface'])
    nodes.active = target
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.select_all(action='DESELECT')
    obj.select_set(True)
    bpy.context.scene.render.engine = 'CYCLES'
    bpy.context.scene.cycles.samples = 1
    bpy.context.scene.render.bake.margin = 8
    bpy.ops.object.bake(type=mode, normal_space='TANGENT')
    links.new(previous, out.inputs['Surface'])
    if emission:
        nodes.remove(emission)
    image.filepath_raw = str(OUT/(name+'.png'))
    image.file_format = 'PNG'
    image.save()
    image.pack()
    return target


def sculpt_hand(obj, arm, side):
    bpy.context.scene.frame_set(1)
    bpy.context.scene.render.threads_mode='FIXED'
    bpy.context.scene.render.threads=6
    bpy.ops.object.select_all(action='DESELECT')
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    subdivision = next(m for m in obj.modifiers if m.type == 'SUBSURF')
    # Freeze the existing smooth cage before adding shapes, so GLB and Blender share one topology.
    bpy.ops.object.modifier_apply(modifier=subdivision.name)
    mesh = obj.data
    # Match the four normalized influences carried by GLB before sculpting and verification.
    for vertex in mesh.vertices:
        influences=sorted([(item.group,item.weight) for item in vertex.groups],
                          key=lambda item:item[1],reverse=True)
        retained=influences[:4]
        total=sum(weight for _,weight in retained)
        for index,_ in influences[4:]:
            obj.vertex_groups[index].remove([vertex.index])
        for index,weight in retained:
            obj.vertex_groups[index].add([vertex.index],weight/total,'REPLACE')
    old = coords(mesh)
    points = old.copy()
    fingers = MANIFEST['hands'][side]['fingers']
    geometry = {}
    for finger in fingers.values():
        for name in finger['jointNames']:
            bone = arm.data.bones[name]
            geometry[name] = {'headWeb': list(BASE.TO_BLENDER.inverted()@bone.head_local),
                              'tailWeb': list(BASE.TO_BLENDER.inverted()@bone.tail_local)}
        mcp = arm.data.bones[finger['jointNames'][1 if finger['name']=='Thumb' else 0]]
        mask, _, dorsal = joint_profile(old, mcp)
        points += mask[:, None]*dorsal*(.00065 if finger['name']=='Thumb' else .00085)
        distal = arm.data.bones[finger['jointNames'][-1]]
        center, forward, dorsal, lateral = frame(distal)
        center += forward*distal.length*.57
        rel = old-center
        radius = [.0071,.0070,.0073,.0067,.0057][int(next(k for k,v in fingers.items() if v is finger))-1]
        u, v = rel@lateral/(radius*.68), rel@forward/(distal.length*.30)
        rim = (np.abs(u)**3.17+np.abs(v)**3.17)**(1/3.17)
        dorsal_gate = np.clip((rel@dorsal-.001)/.003, 0, 1)
        bed = -.00022*np.exp(-(rim/.84)**8)
        groove = -.00013*np.exp(-((rim-1.02)/.07)**2)
        fold = .00020*np.exp(-((rim-1.14)/.11)**2)
        points += ((bed+groove+fold)*dorsal_gate)[:,None]*dorsal
    if DETAILS:
        points = DETAILS.sculpt_rest(old, arm, side)
    set_coords(mesh.vertices, points)
    mesh.update()
    basis = obj.shape_key_add(name='Basis', from_mix=False)
    groups = {g.index:g.name for g in obj.vertex_groups}
    influence = {name:np.zeros(len(points)) for name in groups.values()}
    for vertex in mesh.vertices:
        for item in vertex.groups:
            influence[groups[item.group]][vertex.index] = item.weight
    entries, masks, wrinkle_heights = [], [], []
    for finger in fingers.values():
        for j, name in enumerate(finger['jointNames']):
            if finger['name']=='Thumb' and j==0:
                continue
            bone = arm.data.bones[name]
            center, forward, dorsal, lateral = frame(bone)
            axis_world = np.cross(forward, [0.,0.,-1.])
            axis_world /= np.linalg.norm(axis_world)
            axis_local = np.array(bone.matrix_local.to_3x3().inverted()@Vector(axis_world))
            high = (65 if j==0 else 80 if j==1 else 60)
            angle = math.radians(high)
            R = np.array(Quaternion(Vector(axis_world), angle).to_matrix())
            children = [bone, *bone.children_recursive]
            weight = sum((influence.get(child.name,np.zeros(len(points))) for child in children))
            weight = np.clip(weight,0,1)
            A = (1-weight[:,None,None])*np.eye(3)+weight[:,None,None]*R
            relative = points-center
            linear = np.einsum('nij,nj->ni', A, relative)+center
            half = angle/2
            twist = 2*np.arctan2(weight*math.sin(half),1-weight+weight*math.cos(half))
            cross = np.cross(np.broadcast_to(axis_world,relative.shape),relative)
            axial = np.outer(relative@axis_world,axis_world)
            round_pose = center+relative*np.cos(twist)[:,None]+cross*np.sin(twist)[:,None]+axial*(1-np.cos(twist))[:,None]
            correction = np.linalg.solve(A,(round_pose-linear)[...,None])[...,0]
            mask, along, dorsal = joint_profile(points,bone)
            # Small dorsal fullness and shallow creases supplement the single-joint volume correction.
            fullness = .00045 if j==0 else .00028
            crease = -.000055*np.exp(-((along-.0012)/.0007)**2)
            crease += -.000035*np.exp(-((along+.0014)/.00055)**2)
            correction += (mask*(fullness+crease))[:,None]*dorsal
            key_name = name.removeprefix('Piano_'+side+'_')+'_FlexCorrective'
            shape = obj.shape_key_add(name=key_name,from_mix=False)
            set_coords(shape.data,points+correction)
            shape.value=0
            driver(shape,arm.pose.bones[name],axis_local,[8,high])
            entries.append({'name':key_name,'jointName':name,'axisLocal':axis_local.tolist(),
                            'angleRangeDeg':[8,high],'weightFunction':'smoothstep',
                            'maxBindDeltaM':float(np.linalg.norm(correction,axis=1).max())})
            masks.append(mask)
            # Fine wrinkles are shading detail, with the same joint weight as the corrective.
            height = -.000035*np.exp(-((along-.0011)/.00045)**2)
            height += -.000025*np.exp(-((along+.0010)/.00040)**2)
            wrinkle_heights.append(height*mask)
    obj.data.update()
    rest_delta = np.linalg.norm(points-old,axis=1)
    spec = {'meshName':obj.name,'targets':entries,'vertexCount':len(points),
            'restMaxDisplacementM':float(rest_delta.max()),
            'restBoundsBeforeM':[old.min(0).tolist(),old.max(0).tolist()],
            'restBoundsAfterM':[points.min(0).tolist(),points.max(0).tolist()]}
    return spec,geometry,np.array(masks),np.array(wrinkle_heights).sum(0)


def make_normals(obj, side, spec, masks, wrinkle_height):
    material = obj.data.materials[0]
    nodes,links = material.node_tree.nodes,material.node_tree.links
    bsdf = nodes.get('Principled BSDF')
    skin_bump = bsdf.inputs['Normal'].links[0].from_socket
    if DETAILS:
        skin_bump = DETAILS.rest_material(obj, arm=bpy.data.objects[f'Piano_{side}_Rig'],
                                         material=material, old_normal=skin_bump, bake=bake_image, side=side)
        links.new(skin_bump, bsdf.inputs['Normal'])
    neutral = bake_image(obj,material,f'skin-{side.lower()}-normal','NORMAL',size=2048)
    height = obj.data.attributes.new('joint_wrinkle_height','FLOAT','POINT')
    height.data.foreach_set('value',np.asarray(wrinkle_height,np.float32))
    attr = nodes.new('ShaderNodeAttribute')
    attr.attribute_name=height.name
    bump = nodes.new('ShaderNodeBump')
    bump.inputs['Strength'].default_value=1
    bump.inputs['Distance'].default_value=1
    links.new(skin_bump,bump.inputs['Normal'])
    links.new(attr.outputs['Fac'],bump.inputs['Height'])
    links.new(bump.outputs['Normal'],bsdf.inputs['Normal'])
    wrinkle = bake_image(obj,material,f'skin-{side.lower()}-wrinkle-normal','NORMAL',size=2048)
    mask_nodes = []
    for i in range(0,len(masks),3):
        attribute = obj.data.color_attributes.new(name=f'joint_mask_{i//3}',type='FLOAT_COLOR',domain='POINT')
        colors = np.zeros((len(obj.data.vertices),4),np.float32)
        colors[:,3]=1
        for channel,mask in enumerate(masks[i:i+3]):
            colors[:,channel]=mask
        attribute.data.foreach_set('color',colors.ravel())
        source=nodes.new('ShaderNodeVertexColor')
        source.layer_name=attribute.name
        mask_nodes.append(bake_image(obj,material,f'skin-{side.lower()}-joint-mask-{i//3}','EMIT',source.outputs['Color']))
        # The baked mask is sufficient for rendering; keep the exported mesh compact.
        obj.data.color_attributes.remove(attribute)
    normal = nodes.new('ShaderNodeNormalMap')
    links.new(neutral.outputs['Color'],normal.inputs['Color'])
    links.new(normal.outputs['Normal'],bsdf.inputs['Normal'])
    native_mix = nodes.new('ShaderNodeMixRGB')
    native_mix.blend_type='MIX'
    links.new(neutral.outputs['Color'],native_mix.inputs[1])
    links.new(wrinkle.outputs['Color'],native_mix.inputs[2])
    total=None
    for group,texture in enumerate(mask_nodes):
        weights=nodes.new('ShaderNodeCombineXYZ')
        for channel,entry in enumerate(spec['targets'][group*3:group*3+3]):
            fc=weights.inputs[channel].driver_add('default_value')
            var=fc.driver.variables.new()
            var.name='weight'
            var.type='SINGLE_PROP'
            var.targets[0].id_type='KEY'
            var.targets[0].id=obj.data.shape_keys
            var.targets[0].data_path=f'key_blocks["{entry["name"]}"].value'
            fc.driver.expression='weight'
        dot=nodes.new('ShaderNodeVectorMath')
        dot.operation='DOT_PRODUCT'
        links.new(weights.outputs[0],dot.inputs[0])
        links.new(texture.outputs['Color'],dot.inputs[1])
        if total is None:
            total=dot.outputs['Value']
        else:
            add=nodes.new('ShaderNodeMath')
            add.operation='ADD'
            links.new(total,add.inputs[0])
            links.new(dot.outputs['Value'],add.inputs[1])
            total=add.outputs[0]
    clamp=nodes.new('ShaderNodeClamp')
    links.new(total,clamp.inputs[0])
    links.new(clamp.outputs[0],native_mix.inputs[0])
    spec['wrinkle']={'neutralNormal':Path(neutral.image.filepath_raw).name,
                     'flexedNormal':Path(wrinkle.image.filepath_raw).name,
                     'maskTextures':[Path(n.image.filepath_raw).name for n in mask_nodes],
                     'maskOrder':[entry['name'] for entry in spec['targets']],
                     'blend':'clamp(sum(maskRGB dot targetWeights),0,1)',
                     'space':'tangent, OpenGL +Y','collisionEffect':'none; shading detail'}
    return normal,native_mix


def main(details=None, render_images=True):
    global DETAILS, OUT
    DETAILS=details
    version=details.REVISION if details else 'v4'
    OUT=WORKSHOP/('blender-'+version)
    OUT.mkdir(exist_ok=True)
    bpy.ops.wm.open_mainfile(filepath=str(WORKSHOP/'blender-v3/piano-hands-v3.blend'))
    bpy.context.scene.frame_set(1)
    for obj in list(bpy.data.objects):
        if obj.name.endswith('_Nail'):
            bpy.data.objects.remove(obj,do_unlink=True)
    nails=bpy.data.materials['Natural nails / translucent rose']
    nails.node_tree.nodes.get('Principled BSDF').inputs['Roughness'].default_value=.23
    edge=bpy.data.materials['Nail free edge / ivory']
    edge.node_tree.nodes.get('Principled BSDF').inputs['Roughness'].default_value=.26
    specs,links_to_restore,exported={},[],[]
    for side in ('R','L'):
        arm=bpy.data.objects[f'Piano_{side}_Rig']
        obj=bpy.data.objects[f'Blender_{side}_Hand']
        spec,geometry,masks,height=sculpt_hand(obj,arm,side)
        specs[side]=spec
        names=[f'Piano_{side}_Forearm',f'Piano_{side}_Wrist']
        names += [name for finger in MANIFEST['hands'][side]['fingers'].values() for name in finger['jointNames']]
        # Generation operates in mesh local coordinates, with the rig object offset applied only on export/view.
        offset=arm.location.copy()
        arm.location=(0,0,0)
        bpy.context.view_layer.update()
        if details:
            nail_objects=details.nails_for_hand(obj,arm,side,nails)
            spec['restBoundsAfterM']=[coords(obj.data).min(0).tolist(),coords(obj.data).max(0).tolist()]
        else:
            nail_objects=BASE.nails_for_hand(obj,arm,names,geometry,nails,edge,detailed=True)
        arm.location=offset
        normal,mix=make_normals(obj,side,spec,masks,height)
        links_to_restore.append((obj.data.materials[0],normal,mix))
        exported.extend([obj,arm,*nail_objects])
    bpy.context.scene.frame_set(1)
    # GLB binds at the origin. The workshop applies the keyboard's handSceneTranslationM once.
    for obj in exported:
        if obj.type=='ARMATURE':
            obj.location=(0,0,0)
    bpy.context.view_layer.update()
    bpy.ops.object.select_all(action='DESELECT')
    for obj in exported:
        obj.select_set(True)
    glb=OUT/f'hands-{version}.glb'
    bpy.ops.export_scene.gltf(filepath=str(glb),export_format='GLB',use_selection=True,
                              export_apply=False,export_animations=False,export_skins=True,
                              export_yup=True,export_morph=True,export_morph_normal=True,
                              export_morph_tangent=False,export_try_sparse_sk=False,export_attributes=False)
    manifest=json.loads(json.dumps(MANIFEST))
    manifest['revision']='blender-hands-'+version
    manifest['surfaceCorrectives']={
        'version':1,'order':'relative morph POSITION before linear blend skinning',
        'angleExtraction':'qDelta=inverse(qRest)*qLocal; normalize; negate if w<0; angleDeg=2*atan2(dot(xyz,axisLocal),w)*180/pi',
        'weightFormula':'t=clamp((angleDeg-minDeg)/(maxDeg-minDeg),0,1); weight=t*t*(3-2*t)',
        'positionFormula':'pMorphed=POSITION+sum(weight[i]*targets[i].POSITION); pWorld=sum(skinWeight[j]*jointWorld[j]*inverseBind[j]*vec4(pMorphed,1))',
        'normalFormula':'normalize(NORMAL+sum(weight[i]*targets[i].NORMAL)), then skin and normalize',
        'hands':specs,
        'limits':'Single-joint volume compensation with additive dorsal details. Combined poses need collision recalibration.',
    }
    manifest['surfaceChange']={
        'boneLengthsChanged':False,'boneRestTransformsChanged':False,'skinThicknessChanged':True,
        'skinWeightsNormalizedToFourInfluences':True,
        'recalibrationRequired':True,'invalidateMotionCache':True,
        'details':'MCP dorsal relief, depressed nail beds and folds; angle-driven joint volume and shallow crease morphs.',
    }
    manifest['sourceHashes']={'hands-v3.glb':hashlib.sha256((WORKSHOP/'blender-v3/hands-v3.glb').read_bytes()).hexdigest(),
                              glb.name:hashlib.sha256(glb.read_bytes()).hexdigest()}
    if details:
        details.update_manifest(manifest)
    (OUT/f'hands-{version}.rig.json').write_text(json.dumps(manifest,indent=2,allow_nan=False)+'\n')
    for material,normal,mix in links_to_restore:
        material.node_tree.links.new(mix.outputs[0],normal.inputs['Color'])
    for obj in exported:
        if obj.type=='ARMATURE':
            obj.location=(0,-.060,.052)
    bpy.context.scene.frame_set(80)
    bpy.context.preferences.filepaths.save_version=0
    bpy.ops.wm.save_as_mainfile(filepath=str(OUT/f'piano-hands-{version}.blend'))
    if not render_images:
        return
    camera=bpy.context.scene.camera
    camera.data.ortho_scale=.27
    camera.location=(.105,-.12,.60)
    camera.rotation_euler=(Vector((.105,.025,.052))-camera.location).to_track_quat('-Z','Y').to_euler()
    scene=bpy.context.scene
    scene.render.resolution_x=1200
    scene.render.resolution_y=1200
    scene.cycles.samples=32
    scene.render.filepath=str(OUT/f'hand-{version}-flex.png')
    bpy.ops.render.render(write_still=True)
    scene.frame_set(1)
    scene.render.filepath=str(OUT/f'hand-{version}-rest.png')
    bpy.ops.render.render(write_still=True)
    if details:
        details.render_details(scene, OUT)
    print('BLENDER_HANDS_V4_COMPLETE',json.dumps({s:{'targets':len(v['targets']),'vertices':v['vertexCount'],
                                                'restMaxDisplacementM':v['restMaxDisplacementM']} for s,v in specs.items()}))


if __name__=='__main__':
    main()
