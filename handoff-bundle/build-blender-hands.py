"""Run inside Blender: adapt CC0 anatomical hands, rig, shade and export them."""

import json
import math
from pathlib import Path
import struct

import bpy
import bmesh
from mathutils import Matrix, Quaternion, Vector
from mathutils.bvhtree import BVHTree


ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / 'hand-workshop' / 'source-makehuman'
OUT = ROOT / 'hand-workshop' / 'blender-v3'
THUMB_ROLL_LIMIT_DEG = 35
DIGITS = ('Thumb', 'Index', 'Middle', 'Ring', 'Little')
TO_BLENDER = Matrix(((1, 0, 0), (0, 0, -1), (0, 1, 0)))


def read_source():
    verts, faces, group = [], [], ''
    for line in (SOURCE / 'base.obj').read_text().splitlines():
        if line.startswith('v '):
            verts.append(Vector([float(x)*.1 for x in line.split()[1:4]]))
        elif line.startswith('g '):
            group = line[2:].strip()
        elif line.startswith('f ') and group == 'body':
            faces.append([int(x.split('/')[0])-1 for x in line.split()[1:]])
    return verts, faces, json.loads((SOURCE / 'default.mhskel').read_text()), json.loads((SOURCE / 'default_weights.mhw').read_text())['weights']


def centroid(vertices, ids):
    return sum((vertices[i] for i in ids), Vector())/len(ids)


def create_materials():
    skin = bpy.data.materials.new('Skin / warm neutral anatomy study'); skin.use_nodes = True
    nodes = skin.node_tree.nodes; links = skin.node_tree.links
    bsdf = nodes.get('Principled BSDF')
    bsdf.inputs['Roughness'].default_value = .48
    bsdf.inputs['IOR'].default_value = 1.43
    bsdf.inputs['Specular IOR Level'].default_value = .30
    bsdf.inputs['Subsurface Weight'].default_value = .085
    bsdf.inputs['Subsurface Radius'].default_value = (1, .45, .23)
    bsdf.inputs['Subsurface Scale'].default_value = .0015
    texcoord = nodes.new('ShaderNodeTexCoord')
    noise = nodes.new('ShaderNodeTexNoise'); noise.inputs['Scale'].default_value = 115
    noise.inputs['Detail'].default_value = 3
    links.new(texcoord.outputs['Position'] if 'Position' in texcoord.outputs else texcoord.outputs['Object'], noise.inputs['Vector'])
    ramp = nodes.new('ShaderNodeValToRGB')
    ramp.color_ramp.elements[0].position = .18; ramp.color_ramp.elements[0].color = (.46, .242, .165, 1)
    ramp.color_ramp.elements[1].position = .82; ramp.color_ramp.elements[1].color = (.51, .275, .186, 1)
    links.new(noise.outputs['Fac'], ramp.inputs['Fac']); links.new(ramp.outputs['Color'], bsdf.inputs['Base Color'])
    pores = nodes.new('ShaderNodeTexNoise'); pores.inputs['Scale'].default_value = 3400;pores.inputs['Detail'].default_value=2
    links.new(texcoord.outputs['Object'], pores.inputs['Vector'])
    bump = nodes.new('ShaderNodeBump');bump.inputs['Strength'].default_value=.17;bump.inputs['Distance'].default_value=.00010
    links.new(pores.outputs['Fac'], bump.inputs['Height']);links.new(bump.outputs['Normal'],bsdf.inputs['Normal'])
    skin.diffuse_color=(.62,.37,.26,1)
    nails = bpy.data.materials.new('Natural nails / translucent rose');nails.use_nodes=True
    shader=nails.node_tree.nodes.get('Principled BSDF');shader.inputs['Base Color'].default_value=(.49,.235,.192,1)
    shader.inputs['Roughness'].default_value=.31;shader.inputs['IOR'].default_value=1.47
    shader.inputs['Coat Weight'].default_value=.08;shader.inputs['Subsurface Weight'].default_value=.035
    edge=nails.copy();edge.name='Nail free edge / ivory';edge.node_tree.nodes.get('Principled BSDF').inputs['Base Color'].default_value=(.71,.62,.49,1)
    return skin,nails,edge


def prepare_hand(side, vertices, faces, definition, weights, material):
    def point(name, endpoint):
        return centroid(vertices, definition['joints'][definition['bones'][name][endpoint]])
    sign=1 if side=='R' else -1
    wrist=point('wrist.'+side,'head')
    forward=(point('finger3-3.'+side,'tail')-wrist).normalized()
    across=point('finger5-1.'+side,'head')-point('finger2-1.'+side,'head')
    across=(across-forward*across.dot(forward)).normalized()
    normal=sign*across.cross(forward).normalized()
    source_basis=Matrix((across,normal,forward)).transposed()
    target_basis=Matrix(((sign,0,0),(0,1,0),(0,0,-1))).transposed()
    rotation=target_basis @ source_basis.transposed()
    assert abs(rotation.determinant()-1)<1e-5
    offset=Vector((.105*sign,0,0))
    def web(p):
        return rotation @ (p-wrist)+offset
    def blend(p):
        return TO_BLENDER @ web(p)
    mapping={'wrist.'+side:f'Piano_{side}_Wrist', 'lowerarm01.'+side:f'Piano_{side}_Forearm','lowerarm02.'+side:f'Piano_{side}_Forearm'}
    for d in range(1,6):mapping[f'metacarpal{d}.{side}']=f'Piano_{side}_Wrist'
    names=[f'Piano_{side}_Forearm',f'Piano_{side}_Wrist']
    for d,digit in enumerate(DIGITS,1):
        for j,joint in enumerate(('CMC','MCP','IP') if d==1 else ('MCP','PIP','DIP'),1):
            name=f'Piano_{side}_{digit}_{joint}';mapping[f'finger{d}-{j}.{side}']=name;names.append(name)
    influences={}
    totals={}
    for old,new in mapping.items():
        for i,w in weights.get(old,[]):
            influences.setdefault(i,{})[new]=influences.setdefault(i,{}).get(new,0)+w
            totals[i]=totals.get(i,0)+w
    arm_direction=(point('lowerarm01.'+side,'head')-wrist).normalized()
    keep={i for i,total in totals.items() if total>.94 and (vertices[i]-wrist).dot(arm_direction)<.185}
    selected=[face for face in faces if all(i in keep for i in face)]
    used=sorted({i for face in selected for i in face});lookup={old:new for new,old in enumerate(used)}
    assert len(selected)>300 and len(used)>300
    mesh=bpy.data.meshes.new(f'Anatomical_{side}_quad_cage')
    mesh.from_pydata([blend(vertices[i]) for i in used],[],[[lookup[i] for i in face] for face in selected]);mesh.update()
    obj=bpy.data.objects.new(f'Blender_{side}_Hand',mesh);bpy.context.collection.objects.link(obj)
    for poly in mesh.polygons:poly.use_smooth=True
    # Close only the cut forearm boundary; preserve the anatomical finger topology.
    bm=bmesh.new();bm.from_mesh(mesh)
    boundary=[edge for edge in bm.edges if edge.is_boundary]
    if boundary:bmesh.ops.holes_fill(bm,edges=boundary,sides=0)
    bmesh.ops.recalc_face_normals(bm,faces=list(bm.faces))
    if bm.calc_volume(signed=True)<0:bmesh.ops.reverse_faces(bm,faces=list(bm.faces))
    assert bm.calc_volume(signed=True)>0
    bm.to_mesh(mesh);bm.free();mesh.update()
    for name in names:obj.vertex_groups.new(name=name)
    for old,i in lookup.items():
        values=influences[old];total=sum(values.values())
        for name,w in values.items():obj.vertex_groups[name].add([i],w/total,'REPLACE')
    rig_data=bpy.data.armatures.new(f'Piano_{side}_anatomy_rig')
    rig=bpy.data.objects.new(f'Piano_{side}_Rig',rig_data);bpy.context.collection.objects.link(rig)
    bpy.context.view_layer.objects.active=rig;rig.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    geometry={}
    for name in names:
        bone=rig_data.edit_bones.new(name)
        if name.endswith('Forearm'):
            head=point('lowerarm01.'+side,'head');tail=wrist;parent=None
        elif name.endswith('Wrist'):
            head=wrist;tail=point('wrist.'+side,'tail');parent=names[0]
        else:
            old=next(k for k,v in mapping.items() if v==name)
            head=point(old,'head');tail=point(old,'tail')
            parent=mapping[definition['bones'][old]['parent']]
        bone.head=blend(head);bone.tail=blend(tail)
        if parent:bone.parent=rig_data.edit_bones[parent]
        bone.use_deform=True
        geometry[name]={'headWeb':list(web(head)),'tailWeb':list(web(tail))}
    bpy.ops.object.mode_set(mode='OBJECT');rig.select_set(False);rig.show_in_front=True
    modifier=obj.modifiers.new('Linear skin deformation','ARMATURE');modifier.object=rig;modifier.use_deform_preserve_volume=False
    obj.parent=rig
    subdivision=obj.modifiers.new('Anatomical surface / editable quad cage','SUBSURF');subdivision.levels=2;subdivision.render_levels=2
    obj.data.materials.append(material)
    obj['provenance']='Adapted from MakeHuman hm08 CC0 base mesh; isolated and rigged in Blender for this project.'
    obj['scope']='Hand and partial forearm only; not extracted from Concert Creator.'
    return obj,rig,names,geometry


def nails_for_hand(obj,rig,names,geometry,nail_material,edge_material,detailed=False):
    bpy.context.view_layer.update()
    bvh=BVHTree.FromObject(obj,bpy.context.evaluated_depsgraph_get())
    objects=[]
    for d,digit in enumerate(DIGITS):
        name=names[4+d*3];g=geometry[name]
        start=TO_BLENDER @ Vector(g['headWeb']);end=TO_BLENDER @ Vector(g['tailWeb'])
        tangent=(end-start).normalized()
        dorsal=(Vector((0,0,1))-tangent*tangent.z).normalized()
        lateral=tangent.cross(dorsal).normalized()
        length=(end-start).length
        # Width is fitted to the anatomical distal segment rather than to the old model.
        radius=[.0071,.0070,.0073,.0067,.0057][d]
        center=start.lerp(end,.57);verts=[];values=[];rings=7;sectors=48
        for attempt in range(12):
            verts=[];values=[];fit=.90**attempt;missing=False
            for ring in range(rings+1):
                count=1 if ring==0 else sectors
                r=ring/rings
                for j in range(count):
                    t=2*math.pi*j/sectors
                    u=math.copysign(abs(math.cos(t))**.63,math.cos(t))*r
                    v=math.copysign(abs(math.sin(t))**.63,math.sin(t))*r
                    p=center+lateral*(u*radius*.68*fit)+tangent*(v*length*.30*fit)
                    hit,normal,_,_=bvh.ray_cast(p+dorsal*.018,-dorsal,.018)
                    if hit is None or normal.dot(dorsal)<.25:missing=True;break
                    lift=(.00003+.00032*(1-u*u)*max(0,1-v*v)) if detailed else (.00016+.00010*(1-r*r))
                    verts.append(hit+dorsal*lift);values.append(v)
                if missing:break
            if not missing:break
        if missing:raise RuntimeError(f'Could not fit nail to support surface: {name}')
        faces=[[0,1+j,1+(j+1)%sectors] for j in range(sectors)]
        for ring in range(rings-1):
            a=1+ring*sectors;b=1+(ring+1)*sectors
            for j in range(sectors):
                k=(j+1)%sectors;faces.append([a+j,b+j,b+k,a+k])
        mesh=bpy.data.meshes.new(f'{name}_nail_surface');mesh.from_pydata(verts,[],faces);mesh.update()
        nail=bpy.data.objects.new(f'{digit}_{rig.name}_Nail',mesh);bpy.context.collection.objects.link(nail)
        mesh.materials.append(nail_material);mesh.materials.append(edge_material)
        for face in mesh.polygons:
            face.use_smooth=True;face.material_index=int(sum(values[i] for i in face.vertices)/len(face.vertices)>(.70 if detailed else .84))
        group=nail.vertex_groups.new(name=name);group.add(list(range(len(verts))),1,'REPLACE')
        modifier=nail.modifiers.new('Nail attached to distal phalanx','ARMATURE');modifier.object=rig
        nail.parent=rig
        objects.append(nail)
    return objects


def pose_rig(rig,names,geometry,amounts,frame,thumb_roll_deg=0):
    for d in range(5):
        for j in range(3):
            name=names[2+d*3+j];g=geometry[name]
            delta=(Vector(g['tailWeb'])-Vector(g['headWeb'])).normalized()
            axis_web=delta.cross(Vector((0,-1,0))).normalized()
            axis_local=rig.data.bones[name].matrix_local.to_3x3().inverted() @ (TO_BLENDER @ axis_web)
            pb=rig.pose.bones[name];pb.rotation_mode='QUATERNION'
            pb.rotation_quaternion=Quaternion(axis_local,math.radians(([27,48,35] if d==0 else [28,58,38])[j]*amounts[d]))
            if d==0 and j==0:
                pb.rotation_quaternion @= Quaternion((0,1,0),math.radians(thumb_roll_deg))
            pb.keyframe_insert('rotation_quaternion',frame=frame,group=DIGITS[d])


def add_cube(name,loc,scale,material,bevel=.0004):
    bpy.ops.mesh.primitive_cube_add(size=1,location=loc);obj=bpy.context.object;obj.name=name;obj.dimensions=scale
    bpy.ops.object.transform_apply(location=False,rotation=False,scale=True);obj.data.materials.append(material)
    if bevel:
        modifier=obj.modifiers.new('Soft manufactured edges','BEVEL');modifier.width=bevel;modifier.segments=2
    return obj


def basic_material(name,color,roughness):
    m=bpy.data.materials.new(name);m.use_nodes=True;n=m.node_tree.nodes.get('Principled BSDF');n.inputs['Base Color'].default_value=(*color,1);n.inputs['Roughness'].default_value=roughness
    return m


def studio():
    white=basic_material('New keyboard / ivory',(.78,.75,.69),.25)
    black=basic_material('New keyboard / ebony',(.010,.013,.016),.24)
    shell=basic_material('New keyboard / case',(.017,.025,.029),.32)
    layout=json.loads((OUT.parent/'keyboard-layout-v2.json').read_text(encoding='utf-8'))
    for key in layout['keys']:
        geometry=key['geometry'];name='Preview_'+key['id']
        mesh=bpy.data.meshes.new(name)
        mesh.from_pydata([TO_BLENDER @ Vector(v) for v in geometry['verticesLocalM']],[],geometry['faces'])
        mesh.update()
        obj=bpy.data.objects.new(name,mesh);bpy.context.collection.objects.link(obj)
        obj.location=TO_BLENDER @ Vector(key['restPositionM'])
        mesh.materials.append(white if key['white'] else black)
    case=layout['bodyColliders'][0]
    x,y,z=case['sizeM']
    add_cube('New keyboard case',TO_BLENDER @ Vector(case['positionM']),(x,z,y),shell,0)
    add_cube('Studio ground',(0,0,-.077),(3,3,.01),basic_material('Studio ground',(.035,.047,.050),.9),0)
    world=bpy.context.scene.world;world.use_nodes=True;world.node_tree.nodes['Background'].inputs[0].default_value=(.25,.32,.40,1);world.node_tree.nodes['Background'].inputs[1].default_value=.25
    for name,loc,power,size,color in [
        ('Large warm key',(-.35,-.15,.65),20,.5,(1,.83,.70)),
        ('Soft cool fill',(.5,.3,.5),10,.6,(.72,.84,1)),
        ('Forearm rim',(.1,-.5,.35),8,.45,(1,.91,.83)),
    ]:
        data=bpy.data.lights.new(name,'AREA');data.energy=power;data.shape='DISK';data.size=size;data.color=color
        obj=bpy.data.objects.new(name,data);bpy.context.collection.objects.link(obj);obj.location=loc;obj.rotation_euler=(Vector((0,0,.04))-obj.location).to_track_quat('-Z','Y').to_euler()
    camera_data=bpy.data.cameras.new('Piano hands camera');camera=bpy.data.objects.new('Piano hands camera',camera_data);bpy.context.collection.objects.link(camera)
    camera.location=(0,-.12,.77);focus=Vector((0,.015,.015));camera.rotation_euler=(focus-camera.location).to_track_quat('-Z','Y').to_euler();camera_data.type='ORTHO';camera_data.ortho_scale=.55
    bpy.context.scene.camera=camera
    return camera


def bake_skin(obj,material,side):
    bpy.ops.object.select_all(action='DESELECT');obj.select_set(True);bpy.context.view_layer.objects.active=obj
    bpy.ops.object.mode_set(mode='EDIT');bpy.ops.mesh.select_all(action='SELECT');bpy.ops.uv.smart_project(angle_limit=1.15,island_margin=.018);bpy.ops.object.mode_set(mode='OBJECT')
    image=bpy.data.images.new(f'Blender_{side}_SkinColor',width=2048,height=2048)
    material=material.copy();obj.data.materials[0]=material
    nodes=material.node_tree.nodes;links=material.node_tree.links;bsdf=nodes.get('Principled BSDF');out=nodes.get('Material Output')
    source=bsdf.inputs['Base Color'].links[0].from_socket
    texture=nodes.new('ShaderNodeTexImage');texture.image=image;nodes.active=texture
    emission=nodes.new('ShaderNodeEmission');links.new(source,emission.inputs['Color']);links.new(emission.outputs[0],out.inputs['Surface'])
    bpy.context.scene.render.engine='CYCLES';bpy.context.scene.cycles.samples=1;bpy.context.scene.render.bake.margin=16
    bpy.ops.object.bake(type='EMIT')
    links.new(bsdf.outputs[0],out.inputs['Surface']);links.new(texture.outputs['Color'],bsdf.inputs['Base Color']);nodes.remove(emission)
    image.filepath_raw=str(OUT/f'skin-{side.lower()}-color.png');image.file_format='PNG';image.save();image.pack()
    return material


def export_manifest(path,geometries):
    raw=path.read_bytes();length=struct.unpack_from('<I',raw,12)[0];doc=json.loads(raw[20:20+length]);nodes=doc['nodes']
    parents={c:i for i,n in enumerate(nodes) for c in n.get('children',[])};world={}
    def transform(i):
        if i not in world:
            n=nodes[i];q=n.get('rotation',[0,0,0,1])
            local=Matrix.LocRotScale(Vector(n.get('translation',[0,0,0])),Quaternion((q[3],q[0],q[1],q[2])),Vector(n.get('scale',[1,1,1])))
            world[i]=transform(parents[i])@local if i in parents else local
        return world[i]
    ids={n.get('name'):i for i,n in enumerate(nodes)}
    result={'version':1,'revision':'blender-hands-v3','units':'metres','provenance':'MakeHuman hm08 CC0 anatomy; outward skin winding and dorsal nail fit.',
            'status':'geometry and flex study; collision dimensions and bounds are initial estimates, not validated', 'hands':{}}
    for side in ('R','L'):
        finger_data={}
        for d,digit in enumerate(DIGITS,1):
            names=[f'Piano_{side}_{digit}_{j}' for j in (('CMC','MCP','IP') if d==1 else ('MCP','PIP','DIP'))]
            axes=[];lengths=[]
            for name in names:
                g=geometries[side][name];delta=Vector(g['tailWeb'])-Vector(g['headWeb']);lengths.append(delta.length)
                axis=delta.normalized().cross(Vector((0,-1,0))).normalized();axes.append(list(transform(ids[name]).to_3x3().inverted()@axis))
            distal=transform(ids[names[2]])
            tail=Vector(geometries[side][names[2]]['tailWeb']);pad=tail+Vector((0,-.0055,0))
            finger_data[str(d)]={'name':digit,'jointNames':names,'flexAxesLocal':axes,'segmentLengthsM':lengths,
                                 'padOffsetDistalLocal':list(distal.inverted()@pad),'padNormalDistalLocal':list(distal.to_3x3().inverted()@Vector((0,-1,0))),
                                 'collisionRadiiM':[.009,.0075,.006], 'flexLimitDesignDeg':[[-8,65],[0,95],[0,75]]}
            if d==1:
                finger_data['1']['cmcRoll']={'dof':'f1_roll','jointName':names[0],'axisLocal':[0,1,0],
                                             'limitDeg':[-THUMB_ROLL_LIMIT_DEG,THUMB_ROLL_LIMIT_DEG],
                                             'composition':'postmultiply after flex and abduction'}
        wrist=f'Piano_{side}_Wrist';w=transform(ids[wrist])
        result['hands'][side]={'wrist':wrist,'forearm':f'Piano_{side}_Forearm','wristFlexAxisLocal':list(w.to_3x3().inverted()@Vector((-1,0,0))),
                               'restWristPosition':list(w.translation),'fingers':finger_data}
    path.with_suffix('.rig.json').write_text(json.dumps(result,indent=2)+'\n')


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    bpy.ops.object.select_all(action='SELECT');bpy.ops.object.delete(use_global=False)
    vertices,faces,definition,weights=read_source();skin,nail,edge=create_materials()
    exported=[];rigs=[];geometries={};hands=[]
    for side in ('R','L'):
        obj,rig,names,geometry=prepare_hand(side,vertices,faces,definition,weights,skin)
        nail_objects=nails_for_hand(obj,rig,names,geometry,nail,edge)
        exported.extend([obj,rig,*nail_objects]);rigs.append((rig,names,geometry));hands.append((obj,side));geometries[side]=geometry
    for obj,side in hands:bake_skin(obj,skin,side)
    bpy.context.scene.frame_set(1)
    bpy.ops.object.select_all(action='DESELECT')
    for obj in exported:obj.select_set(True)
    bpy.ops.export_scene.gltf(filepath=str(OUT/'hands-v3.glb'),export_format='GLB',use_selection=True,export_apply=True,export_animations=False,export_skins=True,export_yup=True,export_morph=False)
    export_manifest(OUT/'hands-v3.glb',geometries)
    # The editable .blend retains pose tests and a new keyboard for inspection.
    for frame,amounts in [(1,[0]*5),(40,[.08,.12,.16,.20,.25]),(80,[.25,.45,.40,.46,.52]),(120,[.55,.90,.94,.94,.92]),(160,[0]*5)]:
        for rig,names,geometry in rigs:pose_rig(rig,names,geometry,amounts,frame)
    scene=bpy.context.scene;scene.frame_start=1;scene.frame_end=240;scene.render.fps=30
    for frame,roll in [(200,-THUMB_ROLL_LIMIT_DEG),(240,THUMB_ROLL_LIMIT_DEG)]:
        scene.timeline_markers.new(f'CMC roll {roll:+} deg',frame=frame)
        for rig,names,geometry in rigs:pose_rig(rig,names,geometry,[0]*5,frame,roll)
    for obj in exported:
        if obj.parent is None:obj.location.z+=.052;obj.location.y-=.060
    camera=studio();scene.render.engine='CYCLES';scene.cycles.samples=48;scene.cycles.use_denoising=True
    scene.render.resolution_x=1500;scene.render.resolution_y=1050;scene.render.resolution_percentage=100
    scene.view_settings.view_transform='AgX';scene.frame_set(40)
    for area in bpy.context.screen.areas:
        if area.type=='VIEW_3D':area.spaces.active.region_3d.view_perspective='CAMERA';area.spaces.active.shading.color_type='MATERIAL'
    bpy.ops.object.select_all(action='DESELECT');hands[0][0].select_set(True);bpy.context.view_layer.objects.active=hands[0][0]
    bpy.context.preferences.filepaths.save_version=0
    bpy.ops.wm.save_as_mainfile(filepath=str(OUT/'piano-hands-v3.blend'))
    scene.render.filepath=str(OUT/'hands-v3-overview.png');bpy.ops.render.render(write_still=True)
    camera.data.ortho_scale=.26;camera.location=(.105,-.11,.64);camera.rotation_euler=(Vector((.105,.025,.052))-camera.location).to_track_quat('-Z','Y').to_euler()
    scene.render.resolution_x=1200;scene.render.resolution_y=1200;scene.render.filepath=str(OUT/'hand-v3-detail.png');bpy.ops.render.render(write_still=True)
    print('BLENDER_HANDS_COMPLETE',str(OUT))


if __name__=='__main__':main()
