"""Run inside Blender: dump pose-bone world heads/rotations at frame 1 for the GLB comparison in calibrate.py.

& 'C:/Program Files/Blender Foundation/Blender 5.2/blender.exe' --background handoff-bundle/hand-workshop/blender-v7/piano-hands-v7.blend --python-exit-code 1 --python handoff-bundle/hand-solver/blender_dump.py
"""

import json
from pathlib import Path

import bpy

out = Path(__file__).resolve().parent / 'out' / 'blender-rest.json'
out.parent.mkdir(exist_ok=True)
scene = bpy.context.scene
scene.frame_set(1)
bones = {}
for side in ('L', 'R'):
    arm = bpy.data.objects[f'Piano_{side}_Rig']
    for pb in arm.pose.bones:
        m = arm.matrix_world @ pb.matrix
        bones[pb.name] = {'head': list(m.translation), 'matrix3': [list(r) for r in m.to_3x3()]}
out.write_text(json.dumps({'frame': 1, 'version': bpy.app.version_string, 'bones': bones}, indent=1))
print('wrote', out, len(bones))
