"""Build original skinned piano hands from an authored anatomical volume."""

from io import BytesIO
import json
from pathlib import Path
import struct

import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter, label
from skimage.measure import marching_cubes


OUT = Path(__file__).resolve().parent / 'hand-workshop' / 'assets'
STEP = .00115
LOW = np.array([-.111, -.041, -.184])
HIGH = np.array([.067, .041, .241])
FINGERS = [
    ('Thumb', [[-.023, -.002, -.020], [-.050, -.003, -.047], [-.068, -.005, -.064], [-.082, -.008, -.077]], [.012, .010, .008]),
    ('Index', [[-.027, .001, -.068], [-.029, -.001, -.104], [-.030, -.004, -.127], [-.030, -.006, -.145]], [.0094, .0084, .0072]),
    ('Middle', [[-.007, .002, -.074], [-.007, -.001, -.115], [-.007, -.004, -.142], [-.007, -.007, -.162]], [.0100, .0088, .0075]),
    ('Ring', [[.013, .001, -.070], [.014, -.001, -.108], [.015, -.004, -.133], [.015, -.007, -.152]], [.0093, .0080, .0070]),
    ('Little', [[.030, -.001, -.058], [.034, -.003, -.087], [.036, -.006, -.106], [.037, -.008, -.122]], [.0080, .0069, .0061]),
]


def smooth_min(a, b, width):
    mix = np.clip(.5 + .5 * (b - a) / width, 0, 1)
    return b * (1 - mix) + a * mix - width * mix * (1 - mix)


def ellipsoid(x, y, z, center, radii):
    px, py, pz = (x - center[0]) / radii[0], (y - center[1]) / radii[1], (z - center[2]) / radii[2]
    k0 = np.sqrt(px * px + py * py + pz * pz)
    k1 = np.sqrt((px / radii[0])**2 + (py / radii[1])**2 + (pz / radii[2])**2)
    return k0 * (k0 - 1) / np.maximum(k1, 1e-8)


def segment(x, y, z, a, b, radius_a, radius_b, flatten=.87):
    a, b = np.asarray(a), np.asarray(b)
    delta = b - a
    t = np.clip(((x-a[0])*delta[0] + (y-a[1])*delta[1] + (z-a[2])*delta[2]) / (delta @ delta), 0, 1)
    radius = radius_a * (1-t) + radius_b * t
    return np.sqrt((x-a[0]-t*delta[0])**2 + ((y-a[1]-t*delta[1])/flatten)**2 + (z-a[2]-t*delta[2])**2) - radius


def hand_field(x, y, z):
    field = ellipsoid(x, y, z, [0, -.0015, -.035], [.0375, .0140, .044])
    volumes = [
        ([0, -.002, -.006], [.025, .015, .027], .009),
        ([.000, .001, -.060], [.0355, .012, .021], .006),
        ([-.022, -.0065, -.031], [.023, .014, .030], .008),
        ([.024, -.004, -.029], [.014, .012, .031], .006),
    ]
    for center, radii, blend in volumes:
        field = smooth_min(field, ellipsoid(x, y, z, center, radii), blend)
    # Authored tapered forearm, with a closed cap outside the main inspection area.
    arm_t = np.clip(z / .215, 0, 1)
    arm_x = np.interp(arm_t, [0, .2, .6, 1], [.023, .027, .034, .030])
    arm_y = np.interp(arm_t, [0, .2, .6, 1], [.0145, .019, .025, .025])
    radial = (np.sqrt((x / arm_x)**2 + ((y+.003)/arm_y)**2) - 1) * np.minimum(arm_x, arm_y)
    end_distance = np.maximum(-z-.007, z-.218)
    arm = np.minimum(np.maximum(radial, end_distance), 0) + np.hypot(np.maximum(radial, 0), np.maximum(end_distance, 0))
    field = smooth_min(field, arm, .009)
    for name, path, radii in FINGERS:
        p = np.array(path)
        for j in range(3):
            r0 = radii[j]
            r1 = radii[min(j+1, 2)] * (.90 if j == 2 else 1)
            field = smooth_min(field, segment(x, y, z, p[j], p[j+1], r0, r1), .0036)
        field = smooth_min(field, ellipsoid(x, y, z, p[0] + [0, .001, .001], [radii[0]*1.04, radii[0]*.92, radii[0]*1.2]), .004)
    # Small dorsal tendon ridges; no geometry from the reference model is read.
    for name, path, radii in FINGERS[1:]:
        end = np.array(path[0]) + [0, .0105, .010]
        start = np.array([end[0] * .40, .012, -.011])
        field = smooth_min(field, segment(x, y, z, start, end, .0018, .0020), .0025)
    return field.astype(np.float32)


def normals(vertices, faces):
    out = np.zeros_like(vertices)
    face = np.cross(vertices[faces[:, 1]] - vertices[faces[:, 0]], vertices[faces[:, 2]] - vertices[faces[:, 0]])
    for j in range(3):
        np.add.at(out, faces[:, j], face)
    return out / np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-12)


def skin_weights(vertices):
    # Bone 0 is forearm, 1 is wrist, then three joints per digit.
    count = len(vertices)
    weights = np.zeros((count, 17), dtype=np.float32)
    weights[:, 1] = 1
    best = np.full(count, np.inf)
    candidates = []
    for f, (name, points, radii) in enumerate(FINGERS):
        points = np.asarray(points)
        lengths = np.linalg.norm(np.diff(points, axis=0), axis=1)
        cum = np.r_[0, np.cumsum(lengths)]
        distance = np.full(count, np.inf)
        along = np.zeros(count)
        for j in range(3):
            delta = points[j+1] - points[j]
            t = np.clip((vertices-points[j]) @ delta / (delta @ delta), 0, 1)
            d = np.linalg.norm(vertices - points[j] - t[:, None]*delta, axis=1) / radii[j]
            better = d < distance
            along[better] = cum[j] + t[better]*lengths[j]
            distance = np.minimum(distance, d)
        candidates.append((distance, along, cum))
        best = np.minimum(best, distance)
    for f, (distance, along, cum) in enumerate(candidates):
        selected = (distance <= best + 1e-6) & (distance < 2.0)
        root = np.array(FINGERS[f][1][0])
        direction = np.array(FINGERS[f][1][1]) - root
        direction /= np.linalg.norm(direction)
        signed = (vertices-root) @ direction
        attach = np.clip((signed+.009)/.022, 0, 1)
        attach = attach*attach*(3-2*attach)
        attach *= selected
        w1 = np.clip((along - cum[1] + .006) / .012, 0, 1)
        w2 = np.clip((along - cum[2] + .005) / .010, 0, 1)
        weights[:, 1] -= attach
        weights[:, 2+f*3] += attach*(1-w1)
        weights[:, 3+f*3] += attach*w1*(1-w2)
        weights[:, 4+f*3] += attach*w2
    wrist = np.clip((.025-vertices[:, 2])/.040, 0, 1)
    wrist = wrist*wrist*(3-2*wrist)
    weights[:, 0] += weights[:, 1]*(1-wrist)
    weights[:, 1] *= wrist
    joints = np.argsort(-weights, axis=1)[:, :4]
    selected = np.take_along_axis(weights, joints, axis=1)
    selected /= selected.sum(axis=1, keepdims=True)
    assert np.isfinite(selected).all() and np.all(selected >= 0)
    assert np.allclose(selected.sum(axis=1), 1, atol=1e-6)
    return joints.astype(np.uint16), selected.astype(np.float32)


def skin_textures():
    height, width = 2048, 1024
    rng = np.random.default_rng(518)
    x = np.linspace(LOW[0], HIGH[0], width)[None, :]
    z = np.linspace(LOW[2], HIGH[2], height)[:, None]
    fine = rng.normal(0, 1, (height, width)).astype(np.float32)
    mottled = gaussian_filter(fine, 12)
    mottled /= max(mottled.std(), .0001)
    base = np.empty((height, width, 3), dtype=np.float32)
    base[:] = [203, 151, 125]
    base += mottled[:, :, None]*np.array([2.1, 1.9, 1.5])
    base += fine[:, :, None]*.85
    for f, (name, path, radii) in enumerate(FINGERS):
        p = np.asarray(path)
        for j in range(3):
            patch = np.exp(-((x-p[j, 0])/.011)**2 - ((z-p[j, 2])/.008)**2)
            base += patch[:, :, None]*np.array([5, -3, -3])
        for j in (1, 2):
            span = np.exp(-((x-p[j, 0])/(radii[j]*.82))**6)
            for offset, strength in [(-.0014, .22), (.0002, .48), (.0016, .25)]:
                curve = p[j, 2] + offset + .0010*((x-p[j, 0])/(radii[j]+1e-6))**2
                line = np.exp(-((z-curve)/.00038)**2)*span*strength
                base -= line[:, :, None]*np.array([13, 17, 15])
    for offset in (.000, .004):
        crease = np.exp(-((z-offset-.0015*np.sin(x*90))/.0005)**2)*np.exp(-(x/.021)**8)
        base -= crease[:, :, None]*[8, 10, 9]
    base = np.clip(base, 0, 255).astype(np.uint8)
    grain = gaussian_filter(fine, .5)
    dy, dx = np.gradient(grain)
    normal = np.stack([-dx*.12, dy*.12, np.ones_like(dx)], axis=-1)
    normal /= np.linalg.norm(normal, axis=-1, keepdims=True)
    normal = np.clip((normal*.5+.5)*255, 0, 255).astype(np.uint8)
    encoded = []
    for filename, values in [('skin-basecolor.png', base), ('skin-normal.png', normal)]:
        im = Image.fromarray(values)
        data = BytesIO(); im.save(data, format='PNG')
        (OUT / filename).write_bytes(data.getvalue())
        encoded.append(data.getvalue())
    return encoded


def nail_mesh(path, radius):
    p = np.asarray(path)
    forward = p[3]-p[2]; forward /= np.linalg.norm(forward)
    across = np.cross(forward, [0, 1, 0]); across /= np.linalg.norm(across)
    up = np.cross(across, forward)
    center = p[2]*.43 + p[3]*.57
    center += up*radius*.86
    length = np.linalg.norm(p[3]-p[2])*.67
    vertices, colors = [center + up*.0005], [[.92, .69, .64, 1]]
    sectors, rings = 48, 7
    for ring in range(1, rings+1):
        r = ring/rings
        for step in range(sectors):
            t = step*2*np.pi/sectors
            cx = np.sign(np.cos(t))*abs(np.cos(t))**.65
            cz = np.sign(np.sin(t))*abs(np.sin(t))**.65
            vx = cx*r*radius*.72
            vz = cz*r*length*.5
            height = .0005*(1-r*r) - .0015*(cx*r)**2
            vertices.append(center + across*vx + forward*vz + up*height)
            edge = np.clip((cz*r-.72)/.20, 0, 1)
            colors.append((np.array([.89, .64, .59, 1])*(1-edge)+np.array([.96, .91, .82, 1])*edge).tolist())
    faces = [[0, 1+i, 1+(i+1)%sectors] for i in range(sectors)]
    for ring in range(rings-1):
        a, b = 1+ring*sectors, 1+(ring+1)*sectors
        for i in range(sectors):
            j = (i+1)%sectors
            faces.extend([[a+i, b+i, b+j], [a+i, b+j, a+j]])
    v, f = np.array(vertices), np.array(faces)
    if np.dot(normals(v, f).mean(axis=0), up) < 0:
        f = f[:, ::-1]
    return v, f, np.array(colors, dtype=np.float32)


class Glb:
    def __init__(self):
        self.data = bytearray()
        self.doc = {'asset': {'version': '2.0', 'generator': 'PIANO authored hand builder v1'},
                    'scenes': [{'nodes': [], 'extras': {'authored': True, 'units': 'metres'}}],
                    'scene': 0, 'nodes': [], 'meshes': [], 'skins': [], 'bufferViews': [], 'accessors': []}

    def blob(self, data):
        self.data.extend(b'\0'*(-len(self.data)%4))
        self.doc['bufferViews'].append({'buffer': 0, 'byteOffset': len(self.data), 'byteLength': len(data)})
        self.data.extend(data)
        return len(self.doc['bufferViews'])-1

    def accessor(self, values, dtype, kind):
        a = np.asarray(values, dtype=dtype)
        components = {'<f4': 5126, '<u4': 5125, '<u2': 5123}
        view = self.blob(a.tobytes())
        value = {'bufferView': view, 'componentType': components[dtype], 'count': len(a), 'type': kind}
        if kind == 'VEC3' and dtype == '<f4':
            value.update(min=a.min(axis=0).tolist(), max=a.max(axis=0).tolist())
        self.doc['accessors'].append(value)
        return len(self.doc['accessors'])-1

    def mesh(self, name, vertices, faces, joints, weights, material, skin, uv=None, colors=None):
        attrs = {'POSITION': self.accessor(vertices, '<f4', 'VEC3'), 'NORMAL': self.accessor(normals(vertices, faces), '<f4', 'VEC3'),
                 'JOINTS_0': self.accessor(joints, '<u2', 'VEC4'), 'WEIGHTS_0': self.accessor(weights, '<f4', 'VEC4')}
        if uv is not None:
            attrs['TEXCOORD_0'] = self.accessor(uv, '<f4', 'VEC2')
        if colors is not None:
            attrs['COLOR_0'] = self.accessor(colors, '<f4', 'VEC4')
        mesh = {'primitives': [{'attributes': attrs, 'indices': self.accessor(faces.reshape(-1), '<u4', 'SCALAR'), 'material': material}]}
        self.doc['meshes'].append(mesh)
        self.doc['scenes'][0]['nodes'].append(len(self.doc['nodes']))
        self.doc['nodes'].append({'name': name, 'mesh': len(self.doc['meshes'])-1, 'skin': skin})

    def save(self, path):
        self.data.extend(b'\0'*(-len(self.data)%4))
        self.doc['buffers'] = [{'byteLength': len(self.data)}]
        payload = json.dumps(self.doc, separators=(',', ':'), allow_nan=False).encode()
        payload += b' '*(-len(payload)%4)
        raw = struct.pack('<5I', 0x46546C67, 2, 28+len(payload)+len(self.data), len(payload), 0x4E4F534A)
        path.write_bytes(raw + payload + struct.pack('<II', len(self.data), 0x004E4942) + self.data)


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    axes = [np.arange(LOW[i], HIGH[i]+STEP, STEP, dtype=np.float32) for i in range(3)]
    x, y, z = np.meshgrid(*axes, indexing='ij', sparse=True)
    field = hand_field(x, y, z)
    assert label(field < 0)[1] == 1, 'Hand volume must be connected'
    v, f, _, _ = marching_cubes(field, 0, spacing=(STEP,)*3, allow_degenerate=False)
    v += LOW
    signed_volume = np.einsum('ij,ij->i', v[f[:, 0]], np.cross(v[f[:, 1]], v[f[:, 2]])).sum()/6
    if signed_volume < 0:
        f = f[:, ::-1]
    edges = np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1)
    _, counts = np.unique(edges, axis=0, return_counts=True)
    assert np.all(counts == 2), 'Skin surface must be watertight'
    joints, weights = skin_weights(v)
    uv = (v[:, [0, 2]]-LOW[[0, 2]])/(HIGH[[0, 2]]-LOW[[0, 2]])
    uv[:, 1] = 1-uv[:, 1]
    glb = Glb()
    images = skin_textures()
    glb.doc['images'] = [{'bufferView': glb.blob(im), 'mimeType': 'image/png'} for im in images]
    glb.doc['textures'] = [{'source': i, 'sampler': 0} for i in range(2)]
    glb.doc['samplers'] = [{'magFilter': 9729, 'minFilter': 9987, 'wrapS': 33071, 'wrapT': 33071}]
    glb.doc['materials'] = [
        {'name': 'Authored warm skin', 'pbrMetallicRoughness': {'baseColorTexture': {'index': 0}, 'metallicFactor': 0, 'roughnessFactor': .64}, 'normalTexture': {'index': 1, 'scale': .22}},
        {'name': 'Natural unpolished nails', 'pbrMetallicRoughness': {'baseColorFactor': [1, 1, 1, 1], 'metallicFactor': 0, 'roughnessFactor': .31}, 'doubleSided': True},
    ]
    manifest = {'version': 1, 'revision': 'authored-hands-v1', 'authored': True, 'units': 'metres',
                'coordinates': {'X': 'bass to treble', 'Y': 'up', 'Z': 'toward player'},
                'status': 'first authored geometry and skinning prototype; limits are design seeds, not measured anatomy', 'hands': {}}
    for side, mirror, offset in [('R', 1, .105), ('L', -1, -.105)]:
        bone_start = len(glb.doc['nodes'])
        locations = [[0, 0, .200], [0, 0, 0]] + [p for _, path, _ in FINGERS for p in path[:3]]
        locations = np.asarray(locations, dtype=float)
        locations[:, 0] = locations[:, 0]*mirror+offset
        names = [f'Piano_{side}_Forearm', f'Piano_{side}_Wrist'] + [f'Piano_{side}_{name}_{joint}' for name, _, _ in FINGERS for joint in (('CMC', 'MCP', 'IP') if name == 'Thumb' else ('MCP', 'PIP', 'DIP'))]
        parents = [-1, 0] + [parent for j in range(5) for parent in [1, 2+j*3, 3+j*3]]
        for i, name in enumerate(names):
            position = locations[i] - locations[parents[i]] if parents[i] >= 0 else locations[i]
            children = [bone_start+j for j, parent in enumerate(parents) if parent == i]
            node = {'name': name, 'translation': position.tolist(), 'rotation': [0, 0, 0, 1]}
            if children:
                node['children'] = children
            glb.doc['nodes'].append(node)
        glb.doc['scenes'][0]['nodes'].append(bone_start)
        inverses = np.repeat(np.eye(4)[None, :, :], 17, axis=0)
        inverses[:, :3, 3] = -locations
        inverse_rows = np.array([matrix.flatten(order='F') for matrix in inverses])
        skin = len(glb.doc['skins'])
        glb.doc['skins'].append({'joints': list(range(bone_start, bone_start+17)), 'skeleton': bone_start,
                                 'inverseBindMatrices': glb.accessor(inverse_rows, '<f4', 'MAT4')})
        hand_v = v.copy(); hand_v[:, 0] = hand_v[:, 0]*mirror+offset
        hand_f = f if mirror == 1 else f[:, ::-1]
        glb.mesh(f'Authored_{side}_Skin', hand_v, hand_f, joints, weights, 0, skin, uv=uv)
        fingers = {}
        for digit, (name, path, radii) in enumerate(FINGERS):
            nail_v, nail_f, colors = nail_mesh(path, radii[-1])
            nail_v[:, 0] = nail_v[:, 0]*mirror+offset
            if mirror == -1:
                nail_f = nail_f[:, ::-1]
            nail_j = np.zeros((len(nail_v), 4), dtype=np.uint16); nail_j[:, 0] = 4+digit*3
            nail_w = np.zeros((len(nail_v), 4), dtype=np.float32); nail_w[:, 0] = 1
            glb.mesh(f'Authored_{side}_{name}_Nail', nail_v, nail_f, nail_j, nail_w, 1, skin, colors=colors)
            points = np.array(path); points[:, 0] = points[:, 0]*mirror+offset
            flex_axes = []
            for delta in np.diff(points, axis=0):
                axis = np.cross(delta/np.linalg.norm(delta), [0, -1, 0])
                flex_axes.append((axis/np.linalg.norm(axis)).tolist())
            tip = points[3]-points[2]
            pad = tip + [0, -radii[-1]*.85, 0]
            fingers[str(digit+1)] = {'name': name, 'jointNames': names[2+digit*3:5+digit*3],
                                    'flexAxesLocal': flex_axes, 'abductionAxisLocal': [0, 1, 0],
                                    'segmentLengthsM': np.linalg.norm(np.diff(points, axis=0), axis=1).tolist(),
                                    'padOffsetDistalLocal': pad.tolist(), 'padNormalDistalLocal': [0, -1, 0],
                                    'collisionRadiiM': radii, 'flexLimitDesignDeg': [[-8, 65], [0, 95], [0, 75]] if digit else [[-20, 55], [-5, 65], [0, 70]]}
        manifest['hands'][side] = {'forearm': names[0], 'wrist': names[1], 'restWristPosition': [offset, 0, 0], 'fingers': fingers}
    glb.doc['scenes'][0]['extras'].update(rigRevision=manifest['revision'], skinVerticesPerHand=len(v), trianglesPerHand=len(f), provenance='Procedural geometry, nails and textures authored for this project; no Concert Creator geometry or textures read.')
    glb.save(OUT / 'hands-v1.glb')
    (OUT / 'hands-v1.rig.json').write_text(json.dumps(manifest, indent=2, allow_nan=False)+'\n', encoding='utf-8')
    print(json.dumps({'verticesPerHand': len(v), 'trianglesPerHand': len(f), 'bones': 34, 'sizeMB': round((OUT/'hands-v1.glb').stat().st_size/1e6, 2), 'checks': 'connected, watertight, outward winding, normalized skin weights'}))


if __name__ == '__main__':
    build()
