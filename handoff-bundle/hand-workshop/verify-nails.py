"""Inspect authored nail solids and dorsal seating in the Blender rest pose."""
import json
from pathlib import Path

import bpy
import numpy as np
from mathutils.bvhtree import BVHTree

bpy.context.scene.frame_set(1)
bpy.context.view_layer.update()
report = {}
for side in ('R', 'L'):
    skin = bpy.data.objects[f'Blender_{side}_Hand']
    surface = BVHTree.FromObject(skin, bpy.context.evaluated_depsgraph_get())
    for nail in [o for o in bpy.data.objects if o.name.endswith('_Nail') and f'_{side}_' in o.name]:
        points = np.array([v.co[:] for v in nail.data.vertices])
        assert np.isfinite(points).all(), nail.name
        edges = {}
        for face in nail.data.polygons:
            indices = list(face.vertices)
            for a, b in zip(indices, indices[1:] + indices[:1]):
                key = tuple(sorted((a, b)))
                edges[key] = edges.get(key, 0) + 1
        assert all(count == 2 for count in edges.values()), ('open nail solid', nail.name)
        count = len(points) // 2
        clearance = []
        for vertex in nail.data.vertices[:count]:
            closest, normal, _, distance = surface.find_nearest(vertex.co)
            clearance.append(distance if (vertex.co - closest).dot(normal) >= 0 else -distance)
        report[nail.name] = {
            'closedManifold': True,
            'topVertices': count,
            'topClearanceMinMm': min(clearance) * 1000,
            'topClearanceMaxMm': max(clearance) * 1000,
            'topVerticesInsideSkin': sum(d < -.00002 for d in clearance),
            'interiorVerticesInsideSkin': sum(d < -.00002 for i, d in enumerate(clearance)
                if 3 <= i % 33 <= 29 and 4 <= i // 33 <= 36),
            'interiorMinClearanceMm': min(d for i, d in enumerate(clearance)
                if 3 <= i % 33 <= 29 and 4 <= i // 33 <= 36) * 1000,
        }
        # The outer rim is intentionally seated under the cuticle; the visible center must remain clear.
        assert report[nail.name]['interiorVerticesInsideSkin'] == 0, ('skin penetrates nail center', nail.name)
assert len(report) == 10, len(report)
(Path(bpy.data.filepath).parent / 'nail-verification.json').write_text(json.dumps(report, indent=2))
print('NAIL_INSPECTION', json.dumps(report))
