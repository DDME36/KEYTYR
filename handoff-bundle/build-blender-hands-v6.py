"""Build visible resting creases and curved, seated nail plates using the v4 surface pipeline."""

import importlib.util
import math
from pathlib import Path
import sys

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

ROOT=Path(__file__).resolve().parent
MODULE_SPEC=importlib.util.spec_from_file_location('surface_builder',ROOT/'build-blender-hands-v4.py')
BUILD=importlib.util.module_from_spec(MODULE_SPEC)
MODULE_SPEC.loader.exec_module(BUILD)
REVISION='v6'
NAIL_METRICS={}
REST_POSITIONS={}
REST_DISPLACEMENT={}


def sculpt_rest(old, arm, side):
    REST_POSITIONS[side]=old.copy()
    points=old.copy()
    fingers=BUILD.MANIFEST['hands'][side]['fingers']
    for finger in fingers.values():
        mcp=arm.data.bones[finger['jointNames'][1 if finger['name']=='Thumb' else 0]]
        mask,_,dorsal=BUILD.joint_profile(old,mcp)
        points+=mask[:,None]*dorsal*.00095
        if finger['name']=='Thumb':
            continue
        wrist=arm.data.bones[f'Piano_{side}_Wrist'].head_local
        start=np.array(wrist)
        end=np.array(mcp.head_local)
        delta=end-start
        length=np.linalg.norm(delta)
        direction=delta/length
        relative=old-start
        t=relative@direction/length
        nearest=start+np.clip(t,0,1)[:,None]*delta
        distance=np.linalg.norm((old-nearest)[:,:2],axis=1)
        dorsal_gate=np.clip((old[:,2]-nearest[:,2]-.002)/.004,0,1)
        tendon=np.exp(-(distance/.0028)**2)*np.sin(np.pi*np.clip(t,0,1))**2
        points[:,2]+=.00028*tendon*dorsal_gate
    return points


def math_node(material, operation, a, b=None):
    node=material.node_tree.nodes.new('ShaderNodeMath')
    node.operation=operation
    for index,value in enumerate([a,b]):
        if value is None:
            continue
        if isinstance(value,(int,float,np.floating)):
            node.inputs[index].default_value=float(value)
        else:
            material.node_tree.links.new(value,node.inputs[index])
    return node.outputs[0]


def gaussian(material,x):
    return math_node(material,'EXPONENT',math_node(material,'MULTIPLY',
                     math_node(material,'MULTIPLY',x,x),-1))


def dot_coordinate(material,position,center,direction):
    subtract=material.node_tree.nodes.new('ShaderNodeVectorMath')
    subtract.operation='SUBTRACT'
    material.node_tree.links.new(position,subtract.inputs[0])
    subtract.inputs[1].default_value=center
    dot=material.node_tree.nodes.new('ShaderNodeVectorMath')
    dot.operation='DOT_PRODUCT'
    material.node_tree.links.new(subtract.outputs[0],dot.inputs[0])
    dot.inputs[1].default_value=direction
    return dot.outputs['Value']


def rest_material(obj,arm,material,old_normal,bake,side):
    nodes,links=material.node_tree.nodes,material.node_tree.links
    coordinates=nodes.new('ShaderNodeTexCoord')
    position=coordinates.outputs['Object']
    total=0
    warmth=0
    for digit,finger in BUILD.MANIFEST['hands'][side]['fingers'].items():
        for j,name in enumerate(finger['jointNames']):
            if digit=='1' and j==0:
                continue
            center,forward,dorsal,lateral=BUILD.frame(arm.data.bones[name])
            x=dot_coordinate(material,position,center,lateral)
            y=dot_coordinate(material,position,center,forward)
            h=dot_coordinate(material,position,center,dorsal)
            joint_warm=gaussian(material,math_node(material,'DIVIDE',y,.0045))
            joint_warm=math_node(material,'MULTIPLY',joint_warm,gaussian(material,math_node(material,'DIVIDE',x,.009)))
            warmth=math_node(material,'ADD',warmth,joint_warm)
            gate=math_node(material,'MINIMUM',1,math_node(material,'MAXIMUM',0,
                           math_node(material,'MULTIPLY',math_node(material,'SUBTRACT',h,.0015),300)))
            # Short, curved, unequal folds follow each knuckle in rest space.
            span=.0068 if j==0 else .0058 if j==1 else .0045
            transverse=math_node(material,'DIVIDE',x,span)
            envelope=gaussian(material,math_node(material,'MULTIPLY',transverse,transverse))
            curve=math_node(material,'MULTIPLY',math_node(material,'MULTIPLY',transverse,transverse),.00065)
            wave=math_node(material,'MULTIPLY',math_node(material,'SINE',
                           math_node(material,'ADD',math_node(material,'MULTIPLY',x,800),int(digit)*1.7)),.00016)
            shaped_y=math_node(material,'SUBTRACT',math_node(material,'SUBTRACT',y,curve),wave)
            local=0
            offsets=[-.0028,-.0010,.0008,.0026] if j<2 else [-.0015,.0003,.0019]
            for line,offset in enumerate(offsets):
                width=.00024+.000045*((int(digit)+line)%3)
                ridge=gaussian(material,math_node(material,'DIVIDE',
                               math_node(material,'SUBTRACT',shaped_y,offset),width))
                shifted_x=math_node(material,'ADD',x,.0008*math.sin(int(digit)+line))
                line_span=span*[.95,.83,.68,.90][line%4]
                line_envelope=gaussian(material,math_node(material,'POWER',
                                       math_node(material,'DIVIDE',shifted_x,line_span),2))
                value=math_node(material,'MULTIPLY',ridge,-.000095*[.70,1,.65,.35][line%4])
                value=math_node(material,'MULTIPLY',value,line_envelope)
                local=math_node(material,'ADD',local,value)
            local=math_node(material,'MULTIPLY',math_node(material,'MULTIPLY',local,envelope),gate)
            total=math_node(material,'ADD',total,local)
            # Palmar joint creases have a different position and depth from dorsal folds.
            palm_gate=math_node(material,'MINIMUM',1,math_node(material,'MAXIMUM',0,
                math_node(material,'MULTIPLY',math_node(material,'SUBTRACT',-.0015,h),300)))
            for offset,depth in ((-.0008,.00013),(.0012,.000065)):
                line=gaussian(material,math_node(material,'DIVIDE',math_node(material,'SUBTRACT',y,offset),.00030))
                line=math_node(material,'MULTIPLY',line,math_node(material,'MULTIPLY',envelope,palm_gate))
                total=math_node(material,'ADD',total,math_node(material,'MULTIPLY',line,-depth))
    # Independently drawn palm lines, in wrist-local coordinates; no reference pixels are reused.
    wrist=np.array(arm.data.bones[f'Piano_{side}_Wrist'].head_local)
    x=dot_coordinate(material,position,wrist,(1 if side=='R' else -1,0,0))
    y=dot_coordinate(material,position,wrist,(0,1,0))
    z=dot_coordinate(material,position,wrist,(0,0,1))
    palm_gate=math_node(material,'MINIMUM',1,math_node(material,'MAXIMUM',0,
        math_node(material,'MULTIPLY',math_node(material,'SUBTRACT',-.003,z),180)))
    palm_lines=0
    irregularity=nodes.new('ShaderNodeTexNoise')
    irregularity.inputs['Scale'].default_value=620
    irregularity.inputs['Detail'].default_value=2
    links.new(position,irregularity.inputs['Vector'])
    wobble=math_node(material,'MULTIPLY',math_node(material,'SUBTRACT',irregularity.outputs['Fac'],.5),.00055)
    for intercept,slope,curve,width,depth in ((.075,-.16,4,.00036,.00016),(.052,.38,7,.00032,.00014),(.012,.04,2,.00028,.00008),(.008,.02,2,.00023,.00005),(.061,.45,3,.00013,.000035),(.042,.54,5,.00014,.00003),(.035,-.65,4,.00012,.000025),(.066,-.4,3,.00012,.000025)):
        line_y=math_node(material,'ADD',intercept,math_node(material,'ADD',
            math_node(material,'MULTIPLY',x,slope),math_node(material,'MULTIPLY',math_node(material,'MULTIPLY',x,x),curve)))
        line_y=math_node(material,'ADD',line_y,wobble)
        line=gaussian(material,math_node(material,'DIVIDE',math_node(material,'SUBTRACT',y,line_y),width))
        taper=gaussian(material,math_node(material,'POWER',math_node(material,'DIVIDE',x,.034 if depth>.00004 else .022),4))
        palm_lines=math_node(material,'ADD',palm_lines,math_node(material,'MULTIPLY',math_node(material,'MULTIPLY',line,taper),-depth))
    # The thenar crease arcs around the thumb pad rather than crossing it in a straight line.
    t=math_node(material,'DIVIDE',math_node(material,'SUBTRACT',y,.045),.035)
    arc_x=math_node(material,'ADD',-.009,math_node(material,'MULTIPLY',math_node(material,'MULTIPLY',t,t),-.018))
    arc=gaussian(material,math_node(material,'DIVIDE',math_node(material,'SUBTRACT',x,arc_x),.00038))
    arc=math_node(material,'MULTIPLY',arc,gaussian(material,math_node(material,'POWER',t,4)))
    palm_lines=math_node(material,'ADD',palm_lines,math_node(material,'MULTIPLY',arc,-.00016))
    total=math_node(material,'ADD',total,math_node(material,'MULTIPLY',palm_lines,palm_gate))
    bump=nodes.new('ShaderNodeBump')
    bump.inputs['Strength'].default_value=1
    bump.inputs['Distance'].default_value=1
    links.new(total,bump.inputs['Height'])
    links.new(old_normal,bump.inputs['Normal'])
    bsdf=nodes.get('Principled BSDF')
    bsdf.inputs['Roughness'].default_value=.53
    color=bsdf.inputs['Base Color'].links[0].from_socket
    tint=nodes.new('ShaderNodeMixRGB')
    tint.blend_type='MULTIPLY'
    tint.inputs[0].default_value=1
    links.new(color,tint.inputs[1])
    # A small crease undertone survives soft frontal lighting.
    shade=math_node(material,'MAXIMUM',.79,math_node(material,'ADD',1,
                    math_node(material,'MULTIPLY',total,1150)))
    tone=nodes.new('ShaderNodeCombineColor')
    tone.mode='RGB'
    links.new(shade,tone.inputs[0])
    links.new(math_node(material,'MULTIPLY',shade,1.20),tone.inputs[1])
    links.new(math_node(material,'MULTIPLY',shade,1.32),tone.inputs[2])
    links.new(tone.outputs[0],tint.inputs[2])
    variation=nodes.new('ShaderNodeTexNoise')
    variation.inputs['Scale'].default_value=550
    variation.inputs['Detail'].default_value=3
    links.new(position,variation.inputs['Vector'])
    pigment=nodes.new('ShaderNodeMixRGB')
    pigment.blend_type='MULTIPLY'
    pigment.inputs[0].default_value=.06
    links.new(tint.outputs[0],pigment.inputs[1])
    links.new(variation.outputs['Fac'],pigment.inputs[2])
    blush=nodes.new('ShaderNodeMixRGB')
    blush.blend_type='MULTIPLY'
    links.new(math_node(material,'MINIMUM',.18,math_node(material,'MULTIPLY',warmth,.11)),blush.inputs[0])
    links.new(pigment.outputs[0],blush.inputs[1])
    blush.inputs[2].default_value=(1,.72,.70,1)
    palmar_tone=nodes.new('ShaderNodeMixRGB')
    links.new(math_node(material,'MULTIPLY',palm_gate,.22),palmar_tone.inputs[0])
    links.new(blush.outputs[0],palmar_tone.inputs[1])
    palmar_tone.inputs[2].default_value=(.67,.43,.35,1)
    baked=bake(obj,material,f'skin-{side.lower()}-color','EMIT',palmar_tone.outputs[0],size=2048)
    links.new(baked.outputs['Color'],bsdf.inputs['Base Color'])
    return bump.outputs['Normal']


def nail_frame(bone,side,thumb):
    center,forward,dorsal,lateral=BUILD.frame(bone)
    if thumb:
        dorsal=dorsal*.98+lateral*(-.20 if side=='R' else .20)
        dorsal/=np.linalg.norm(dorsal)
        lateral=np.cross(forward,dorsal)
    return center,forward,dorsal,lateral


def nail_material():
    material=bpy.data.materials.new('Nail plate / soft ivory free edge')
    material.use_nodes=True
    bsdf=material.node_tree.nodes.get('Principled BSDF')
    bsdf.inputs['Roughness'].default_value=.35
    bsdf.inputs['Coat Weight'].default_value=.06
    width,height=256,512
    yy,xx=np.mgrid[0:height,0:width].astype(float)
    u=(xx/(width-1)-.5)*2
    v=yy/(height-1)
    edge=np.clip((v-(.91-.025*u*u))/.025,0,1)
    edge=edge*edge*(3-2*edge)
    pink=np.array([.80,.64,.61])
    ivory=np.array([.89,.86,.79])
    rgb=pink[None,None,:]*(1-edge[:,:,None])+ivory[None,None,:]*edge[:,:,None]
    lunula=np.exp(-((v-.035)/.04)**2)*np.exp(-(u/.72)**4)*.10
    rgb+=lunula[:,:,None]
    pixels=np.ones((height,width,4),np.float32)
    pixels[:,:,:3]=rgb
    image=bpy.data.images.new('Nail natural plate color',width=width,height=height)
    image.pixels.foreach_set(pixels.ravel())
    image.pack()
    texture=material.node_tree.nodes.new('ShaderNodeTexImage')
    texture.image=image
    material.node_tree.links.new(texture.outputs['Color'],bsdf.inputs['Base Color'])
    return material


def nails_for_hand(obj,arm,side,unused_material):
    bpy.context.view_layer.update()
    bvh=BVHTree.FromObject(obj,bpy.context.evaluated_depsgraph_get())
    material=nail_material()
    positions=BUILD.coords(obj.data)
    original=positions.copy()
    generated=[]
    data={}
    for digit,finger in BUILD.MANIFEST['hands'][side]['fingers'].items():
        bone=arm.data.bones[finger['jointNames'][-1]]
        center,forward,dorsal,lateral=nail_frame(bone,side,digit=='1')
        group=obj.vertex_groups[bone.name].index
        ids=[v.index for v in obj.data.vertices if any(g.group==group and g.weight>.65 for g in v.groups)]
        tip=float(((positions[ids]-center)@forward).max())
        y_max=tip-.0022
        y_min=max(.0045,y_max-(.0145 if digit=='1' else .0128 if digit!='5' else .0103))
        rows=[]
        for along in np.linspace(y_min,y_max,49):
            hits=[]
            for across in np.linspace(-.011,.011,65):
                start=Vector(center+forward*along+lateral*across+dorsal*.025)
                hit,normal,_,_=bvh.ray_cast(start,Vector(-dorsal),.025)
                if hit is not None and normal.dot(Vector(dorsal))>.25:
                    hits.append((across,float(np.dot(np.array(hit)-center,dorsal))))
            if not hits:
                raise RuntimeError(f'No dorsal nail support {side} {finger["name"]} {along}')
            peak=max(hits,key=lambda pair:pair[1])
            crown=peak[0]
            valid=[x for x,h in hits if h>peak[1]-.0025]
            half=max(.0001,min(crown-min(valid),max(valid)-crown)-.00045)
            half=min(half,.0058 if digit=='1' else .0049 if digit!='5' else .0036)
            rows.append((along,crown,half))
        rows=np.array(rows)
        # Fit the support profile continuously to avoid stepped specular bands from ray-sampling.
        normalized=(rows[:,0]-y_min)/(y_max-y_min)
        for column,degree in ((1,3),(2,4)):
            rows[:,column]=np.polyval(np.polyfit(normalized,rows[:,column],degree),normalized)
        rows[:,2]=np.maximum(.0001,rows[:,2])
        along=(positions-center)@forward
        across=(positions-center)@lateral
        u=(across-np.interp(along,rows[:,0],rows[:,1]))/np.interp(along,rows[:,0],rows[:,2])
        v=(along-(y_min+y_max)/2)/((y_max-y_min)/2)
        rim=(np.abs(u)**4+np.abs(v)**4)**.25
        gate=np.clip(((positions-center)@dorsal-.002)/.003,0,1)
        bed=-.00024*np.exp(-(rim/.88)**8)
        groove=-.00016*np.exp(-((rim-1.02)/.085)**2)
        fold=.00026*np.exp(-((rim-1.17)/.13)**2)
        shift=((bed+groove+fold)*gate)[:,None]*dorsal
        positions+=shift
        vertices,uv=[],[]
        support,parameters=[],[]
        nu,nv=32,40
        for row in range(nv+1):
            v=row/nv
            along=y_min+(y_max-y_min)*v
            crown,half=(np.interp(along,rows[:,0],rows[:,i]) for i in (1,2))
            cap=1.
            for column in range(nu+1):
                u=2*column/nu-1
                rounding=1-math.sqrt(max(0,1-u*u))
                plate_along=along+rounding*(.002*(1-v)-.0008*v)
                p=center+forward*plate_along+lateral*(crown+u*half*cap)
                hit,normal,_,_=bvh.ray_cast(Vector(p+dorsal*.025),Vector(-dorsal),.025)
                for attempt in range(6):
                    if hit is not None:
                        break
                    p=center+forward*plate_along+lateral*(crown+u*half*cap*.8**(attempt+1))
                    hit,normal,_,_=bvh.ray_cast(Vector(p+dorsal*.025),Vector(-dorsal),.025)
                if hit is None:
                    raise RuntimeError(f'Nail plate outside skin {side} {digit}')
                # The rim seats below the fold; the plate has an actual transverse arch.
                support.append(float((np.array(hit)-center)@dorsal))
                parameters.append((u,v))
                vertices.append(Vector(p))
                uv.append(((u+1)/2,v))
        u,v=np.array(parameters).T
        terms=np.column_stack([np.ones(len(u)),u,v,u*u,u*v,v*v,u**3,u*u*v,u*v*v,v**3])
        fitted=terms@np.linalg.lstsq(terms,np.array(support),rcond=None)[0]
        rise=.00015+.00032*(1-u*u)*np.sin(np.pi*v)**.7
        # A smooth plate must not inherit fingertip sampling ripples at its boundary.
        seated=fitted
        vertices=[point+Vector(dorsal)*(height+arch)
                  for point,height,arch in zip(vertices,seated,rise)]
        count=len(vertices)
        vertices += [v-Vector(dorsal)*.00022 for v in vertices]
        uv+=uv[:]
        faces=[]
        for row in range(nv):
            for column in range(nu):
                a=row*(nu+1)+column
                faces.append((a,a+1,a+nu+2,a+nu+1))
                faces.append((count+a+nu+1,count+a+nu+2,count+a+1,count+a))
        boundary=list(range(nu+1))
        boundary += [r*(nu+1)+nu for r in range(1,nv+1)]
        boundary += [nv*(nu+1)+c for c in range(nu-1,-1,-1)]
        boundary += [r*(nu+1) for r in range(nv-1,0,-1)]
        faces += [(a,count+a,count+b,b) for a,b in zip(boundary,boundary[1:]+boundary[:1])]
        mesh=bpy.data.meshes.new(f'{bone.name}_curved_plate')
        mesh.from_pydata(vertices,[],faces)
        mesh.update()
        layer=mesh.uv_layers.new(name='NailUV')
        for polygon in mesh.polygons:
            polygon.use_smooth=True
            for loop in polygon.loop_indices:
                layer.data[loop].uv=uv[mesh.loops[loop].vertex_index]
        nail=bpy.data.objects.new(f'{finger["name"]}_{arm.name}_Nail',mesh)
        bpy.context.collection.objects.link(nail)
        mesh.materials.append(material)
        group=nail.vertex_groups.new(name=bone.name)
        group.add(list(range(len(vertices))),1,'REPLACE')
        modifier=nail.modifiers.new('Distal attachment','ARMATURE')
        modifier.object=arm
        nail.parent=arm
        generated.append(nail)
        data[finger['name']]={'plateLengthM':y_max-y_min,'tipSkinMarginM':tip-y_max,
                              'maxHalfWidthM':float(rows[:,2].max()),'crownRiseM':float(rise.max()),
                              'plateThicknessM':.00022}
    displacement=positions-original
    for shape in obj.data.shape_keys.key_blocks:
        values=np.empty(len(positions)*3,np.float32)
        shape.data.foreach_get('co',values)
        BUILD.set_coords(shape.data,values.reshape(-1,3)+displacement)
    BUILD.set_coords(obj.data.vertices,positions)
    obj.data.update()
    NAIL_METRICS[side]=data
    REST_DISPLACEMENT[side]=float(np.linalg.norm(positions-REST_POSITIONS[side],axis=1).max())
    return generated


def update_manifest(manifest):
    manifest['surfaceChange']['details']='Smooth shorter dorsal nail plates, palmar joint and principal creases, localized joint pigmentation and fine skin variation.'
    manifest['nailDesign']=NAIL_METRICS
    for side,spec in manifest['surfaceCorrectives']['hands'].items():
        spec['restMaxDisplacementM']=REST_DISPLACEMENT[side]
        spec['wrinkle']['restCreasesAlwaysVisible']=True


def render_details(scene,folder):
    camera=scene.camera
    camera.data.ortho_scale=.11
    camera.location=(.035,-.11,.25)
    camera.rotation_euler=(Vector((.035,.025,.025))-camera.location).to_track_quat('-Z','Y').to_euler()
    scene.render.filepath=str(folder/'thumb-v6-detail.png')
    bpy.ops.render.render(write_still=True)


if __name__=='__main__':
    BUILD.main(details=sys.modules[__name__],render_images=False)
    transfer_spec=importlib.util.spec_from_file_location('skin_transfer',ROOT/'apply-cc0-hand-skin.py')
    transfer=importlib.util.module_from_spec(transfer_spec)
    transfer_spec.loader.exec_module(transfer)
    transfer.main()
