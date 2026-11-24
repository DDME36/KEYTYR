"""Run in Blender with piano-hands-v4.blend. Compare exported morph + LBS with native deformation."""

import json
import math
from pathlib import Path
import struct

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Quaternion, Vector
from mathutils.kdtree import KDTree

FOLDER=Path(bpy.data.filepath).parent
asset=Path(bpy.data.filepath).stem.removeprefix('piano-')
manifest=json.loads((FOLDER/(asset+'.rig.json')).read_text())
raw=(FOLDER/(asset+'.glb')).read_bytes()
length=struct.unpack_from('<I',raw,12)[0]
doc=json.loads(raw[20:20+length])
binary=raw[28+length:]
nodes=doc['nodes']
parents={child:i for i,node in enumerate(nodes) for child in node.get('children',[])}
C=Matrix(((1,0,0,0),(0,0,1,0),(0,-1,0,0),(0,0,0,1)))
scene_offset=np.array([0,.052,.060])


def accessor(index):
    item=doc['accessors'][index]
    assert 'sparse' not in item, 'v4 uses dense target buffers for the solver reader'
    view=doc['bufferViews'][item['bufferView']]
    count={'SCALAR':1,'VEC2':2,'VEC3':3,'VEC4':4,'MAT4':16}[item['type']]
    dtype=np.dtype({5126:'<f4',5125:'<u4',5123:'<u2',5121:'u1'}[item['componentType']])
    return np.ndarray((item['count'],count),dtype=dtype,buffer=binary,
                      offset=view.get('byteOffset',0)+item.get('byteOffset',0),
                      strides=(view.get('byteStride',count*dtype.itemsize),dtype.itemsize)).astype(float)


def skeleton(document):
    return {node['name']:{k:node.get(k) for k in ('translation','rotation','scale','children')}
            for node in document['nodes']
            if node.get('name','').startswith('Piano_') and not node['name'].endswith('_Rig')}


def world_matrices(arm):
    result={}
    def world(i):
        if i not in result:
            node=nodes[i]
            xyzw=node.get('rotation',[0,0,0,1])
            q=Quaternion((xyzw[3],*xyzw[:3]))
            if node.get('name') in arm.pose.bones:
                q=q@arm.pose.bones[node['name']].rotation_quaternion
            local=Matrix.LocRotScale(Vector(node.get('translation',[0,0,0])),q,Vector(node.get('scale',[1,1,1])))
            result[i]=world(parents[i])@local if i in parents else local
        return result[i]
    return [np.array(world(i)) for i in range(len(nodes))]


old_raw=(FOLDER.parent/'blender-v3/hands-v3.glb').read_bytes()
old=json.loads(old_raw[20:20+struct.unpack_from('<I',old_raw,12)[0]])
# Compare by names because mesh allocation can change node indices.
def bone_transforms(document):
    return {name:{k:v for k,v in value.items() if k!='children'} for name,value in skeleton(document).items()}

same_rest = bone_transforms(doc)==bone_transforms(old)
if manifest['revision']=='blender-hands-v7':
    current, previous = bone_transforms(doc), bone_transforms(old)
    assert current.keys()==previous.keys()
    assert all(current[name]==previous[name] for name in current if '_Thumb_' not in name)
else:
    assert same_rest,'bone rest transforms changed'
old_manifest=json.loads((FOLDER.parent/'blender-v3/hands-v3.rig.json').read_text())
if manifest['revision']!='blender-hands-v7':
    assert manifest['hands']==old_manifest['hands'],'v3 skeleton contract or cmcRoll changed'
report={'revision':manifest['revision'],'boneRestTransformsMatchV3':same_rest,'hands':{},
        'frames':[1,40,80,120,200,240],'limits':'Checks morph/skin equivalence, finite geometry and drivers; piano collision and natural motion need solver recalibration.'}
for side,spec in manifest['surfaceCorrectives']['hands'].items():
    obj=bpy.data.objects[spec['meshName']]
    arm=bpy.data.objects[f'Piano_{side}_Rig']
    bm=bmesh.new()
    bm.from_mesh(obj.data)
    assert bm.calc_volume(signed=True)>0
    assert all(edge.is_manifold for edge in bm.edges)
    bm.free()
    tree=KDTree(len(obj.data.vertices))
    for vertex in obj.data.vertices:
        tree.insert(C@vertex.co,vertex.index)
    tree.balance()
    node=next(node for node in nodes if node.get('name')==spec['meshName'])
    mesh=doc['meshes'][node['mesh']]
    primitive=mesh['primitives'][0]
    attrs=primitive['attributes']
    position=accessor(attrs['POSITION'])
    skin=doc['skins'][node['skin']]
    bind=accessor(skin['inverseBindMatrices']).reshape(-1,4,4).transpose(0,2,1)
    joints=accessor(attrs['JOINTS_0']).astype(int)
    weights=accessor(attrs['WEIGHTS_0'])
    assert np.allclose(weights.sum(1),1,atol=1e-5)
    assert mesh['extras']['targetNames']==[entry['name'] for entry in spec['targets']]
    targets=[accessor(target['POSITION']) for target in primitive['targets']]
    assert len(targets)==14 and all(np.isfinite(target).all() for target in targets)
    indices=[]
    for point in position:
        _,index,distance=tree.find(point)
        assert distance<1e-6,'GLB bind vertices differ from Blender'
        indices.append(index)
    maximum_error=0.
    maximum_driver_error=0.
    for frame in report['frames']:
        bpy.context.scene.frame_set(frame)
        world=world_matrices(arm)
        values=[]
        for entry in spec['targets']:
            q=arm.pose.bones[entry['jointName']].rotation_quaternion.normalized()
            if q.w<0:q.negate()
            angle=math.degrees(2*math.atan2(Vector((q.x,q.y,q.z)).dot(Vector(entry['axisLocal'])),q.w))
            low,high=entry['angleRangeDeg']
            t=max(0,min(1,(angle-low)/(high-low)))
            value=t*t*(3-2*t)
            native=obj.data.shape_keys.key_blocks[entry['name']].value
            maximum_driver_error=max(maximum_driver_error,abs(value-native))
            assert abs(value-native)<1e-5,(frame,entry['name'],value,native)
            values.append(value)
        if frame==120:
            assert min(values)>.01,'flex pose did not activate all correctives'
        morphed=position+sum(value*target for value,target in zip(values,targets))
        homogeneous=np.column_stack([morphed,np.ones(len(morphed))])
        matrices=np.array([world[index]@ibm for index,ibm in zip(skin['joints'],bind)])
        predicted=np.zeros((len(position),3))
        for influence in range(4):
            transformed=np.einsum('nij,nj->ni',matrices[joints[:,influence]],homogeneous)[:,:3]
            predicted+=weights[:,influence,None]*transformed
        predicted+=scene_offset
        evaluated=obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
        native=np.array([C@(obj.matrix_world@v.co) for v in evaluated.data.vertices])
        assert np.isfinite(native).all()
        error=np.linalg.norm(predicted-native[indices],axis=1).max()
        maximum_error=max(maximum_error,float(error))
        assert error<.0001,(side,frame,'GLB/native position error',error)
    report['hands'][side]={'targets':len(targets),'glbVertices':len(position),
                            'meshEquivalenceMaxMm':maximum_error*1000,
                            'driverWeightMaxError':maximum_driver_error,
                            'restMaxDisplacementMm':spec['restMaxDisplacementM']*1000}

(FOLDER/'verification.json').write_text(json.dumps(report,indent=2)+'\n')
print('V4_VERIFIED',json.dumps(report))
