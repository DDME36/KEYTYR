"""Assert thumb flexion approaches the little-finger side, independently of abduction."""
import json
import math
from pathlib import Path
import bpy
from mathutils import Quaternion, Vector

folder=Path(bpy.data.filepath).parent
manifest=json.loads((folder/'hands-v7.rig.json').read_text())
report={}
bpy.context.scene.frame_set(1)
assert not any(o.name.endswith('_Nail') for o in bpy.data.objects), 'overlay nail remains'
for side in ('R','L'):
    sign=1 if side=='R' else -1
    arm=bpy.data.objects[f'Piano_{side}_Rig']
    arm.animation_data_clear()
    thumb=manifest['hands'][side]['fingers']['1']
    records=[]
    for j,name in enumerate(thumb['jointNames']):
        for pb in arm.pose.bones:
            pb.rotation_quaternion=Quaternion()
        bpy.context.view_layer.update()
        before=arm.pose.bones[name].tail.copy()
        arm.pose.bones[name].rotation_quaternion=Quaternion(Vector(thumb['flexAxesLocal'][j]),math.radians(25))
        bpy.context.view_layer.update()
        delta=arm.pose.bones[name].tail-before
        assert delta.x*sign>.001, (side,name,tuple(delta))
        assert abs(delta.z)<abs(delta.x), (side,name,'vertical flex dominates',tuple(delta))
        records.append({'joint':name,'flex25TailDeltaBindM':list(delta)})
    for pb in arm.pose.bones:
        pb.rotation_quaternion=Quaternion()
    bpy.context.view_layer.update()
    name=thumb['jointNames'][0]
    before=arm.pose.bones[name].tail.copy()
    arm.pose.bones[name].rotation_quaternion=Quaternion(Vector(thumb['abduction']['axisLocal']),math.radians(25))
    bpy.context.view_layer.update()
    delta=arm.pose.bones[name].tail-before
    assert delta.z<-.001, ('abduction must leave palm plane',side,tuple(delta))
    assert thumb['cmcRoll']['limitDeg']==[-35,35]
    report[side]={'flexion':records,'abduction25TailDeltaBindM':list(delta),'cmcRollDeg':[-35,35]}
(folder/'thumb-verification.json').write_text(json.dumps(report,indent=2)+'\n')
print('THUMB_DIRECTION_PASS',json.dumps(report))
