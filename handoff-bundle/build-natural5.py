"""Build the Natural 5 render mesh from Natural 4. Requires NumPy, no DCC or external textures."""
import hashlib
import json
from pathlib import Path
import struct
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / 'hand-solver'))
from rig import WORKSHOP, read_glb

ROOT = WORKSHOP / 'blender-v8'
PROTECT_MM = 12
# Lateral centre on the right hand, proximal/distal limits and half width in the
# distal joint frame, measured on the v8 nail beds. Left uses the mirrored frame.
PLATES = [
    (-.55, 10.2, 24.4, 6.20), (.50, 10.9, 23.2, 4.64),
    (-.77, 9.6, 23.8, 5.04), (-.57, 10.8, 24.0, 4.60), (.53, 7.5, 18.2, 3.94),
]


def unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


def ramp(t):
    t = np.clip(t, 0, 1)
    return t*t*(3-2*t)


def bell(x, radius):
    return np.exp(-(x/radius)**2)


class Surface:
    """Weld UV seams for filtering only. Preserve vertex order for the skeleton and every morph."""
    def __init__(self, p, faces):
        _, index, self.weld = np.unique(p.round(3), axis=0, return_index=True, return_inverse=True)
        self.weld = self.weld.ravel()
        self.index = index
        self.tri = self.weld[faces]
        edge = self.tri[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2)
        self.a, self.b = np.unique(np.vstack([edge, edge[:, ::-1]]), axis=0).T
        self.count = np.bincount(self.a, minlength=len(index)).clip(1)

    def normals(self, p):
        tri = p[self.index][self.tri]
        face = np.cross(tri[:, 1]-tri[:, 0], tri[:, 2]-tri[:, 0])
        acc = np.zeros((len(self.index), 3))
        for corner in self.tri.T:
            np.add.at(acc, corner, face)
        return unit(acc)[self.weld]

    def soften(self, p, n):
        # Only fair the component normal to the surface. Sliding UVs would smear the nails.
        q = p[self.index].copy()
        nn = n[self.index]
        for _ in range(3):
            delta = q[self.b]-q[self.a]
            mean = np.column_stack([np.bincount(self.a, x, minlength=len(q)) for x in delta.T])
            height = (mean*nn).sum(1)/self.count
            q += nn * (.56 * height.clip(-.40, .40))[:, None]
        return (q-p[self.index])[self.weld]


def fields(p, n, bones, hand, nails, mesh):
    """All length fields use mm in the neutral bind pose. Each muscle is driven by its own joint."""
    up = np.array([0., 1., 0.])
    wrist = bones[hand['wrist']][:3, 3]
    shapes = {}
    masks = np.zeros((len(p), 4))
    plates = np.zeros_like(masks)
    creases = np.zeros_like(masks)
    safe = np.ones(len(p))
    surface = np.zeros_like(p)
    targets = mesh['extras']['targetNames']
    back = ramp((n[:, 1]-.05)/.8)
    for digit, finger in hand['fingers'].items():
        joints = [bones[name] for name in finger['jointNames']]
        distal = joints[-1]
        pad = distal[:3, :3] @ (1000*np.array(finger['padOffsetDistalLocal'])) + distal[:3, 3]
        safe *= ramp((np.linalg.norm(p-pad, axis=1)-PROTECT_MM)/6)
        tip = ramp((29 - np.linalg.norm(p-pad, axis=1))/17)
        take = tip > masks[:, 2]
        masks[take, 2] = tip[take]
        masks[take, 3] = targets.index('PadContact_'+digit)
        nail = unit(distal[:3, :3] @ nails[digit]['normalDistalLocal'])
        thumb = digit == '1'
        k = int(digit)-1
        cx, lo, hi, radius = PLATES[k]
        u, v, height = ((p-distal[:3, 3]) @ distal[:3, :3]).T
        u = (u - (cx if hand['wrist'].startswith('Piano_R_') else -cx))/radius
        v = (v - .5*(lo+hi))/(.5*(hi-lo))
        facing = ramp((height+.5)/3) * ramp((n @ nail+.22)/.66)
        near = (abs(u)<2.3) & (abs(v)<2.3) & (height<11) & (facing>plates[:, 2])
        plates[near] = np.column_stack([u, v, facing, np.full(len(p), radius/8)])[near]
        for j, bone in enumerate(joints):
            if thumb and j == 0:
                continue
            origin = bone[:3, 3]
            length = 1000*finger['segmentLengthsM'][j]
            axis = unit(bone[:3, 1])
            dorsal = unit(nail - axis*(axis @ nail))
            lateral = np.cross(axis, dorsal)
            rel = p-origin
            x, y, z = rel @ lateral, rel @ axis, rel @ dorsal
            width = [9.5, 8, 7][j] * [1.16, 1., 1.03, .96, .84][k]
            radial = np.hypot(x, z)
            local = ramp((width*1.72-radial)/(width*.65))
            crown = ramp((n @ dorsal + .08)/.8) * ramp((z+1)/4)
            sides = (n @ lateral)**2 * ramp((z+5)/5)
            joint = local * bell(y+1, [10., 6.7, 4.9][j])
            dome = crown * joint * bell(x, width*.93)
            zone = joint*(.4+.6*crown)
            mark = zone > masks[:, 0]
            name = finger['jointNames'][j].split('_', 2)[2]+'_FlexCorrective'
            masks[mark, 0] = zone[mark]
            masks[mark, 1] = targets.index(name)
            # Local millimetres across and along the joint. The mask fades out before
            # the next joint's coordinate frame, including between adjoining fingers.
            creases[mark, 0] = x[mark]
            creases[mark, 1] = y[mark]
            creases[mark, 2] = dome[mark]
            creases[mark, 3] = (masks[mark, 1]+1)/16
            # Flatter heads and a continuous, tapered shaft, with a little more volume
            # either side of the hinge. Keep the palmar edge out of the displacement.
            shaft = local * ramp(y/6) * ramp((length-y)/6)
            roll = (.40-.65*y/length) * shaft
            relief = sides*(joint*[.08, .28, .18][j]+roll)
            relief += dome*[-.68, -.19, .05][j] + shaft*crown*.21
            surface += n * relief[:, None]
            spread = joint*sides*[.17, .22, .12][j]
            change = n * (spread+dome*[.82, .42, .18][j])[:, None]
            if j == 0:
                # Fan out from the wrist. For a flexed MCP the tendon follows the rounded
                # metacarpal head instead of ending abruptly at the finger base.
                root = wrist+(origin-wrist)*np.array([.34, 0., 0.])
                line = origin-root
                t = ((p-root) @ line)/(line @ line)
                dist = (p-root) @ unit(np.cross(line, up)) + (2.1-k)*np.sin(np.pi*t)
                fade = back*ramp((t+.06)/.34)*ramp((1.13-t)/.32)
                tendon = fade*(bell(dist, 4.3)-.34*bell(dist, 8.8))
                lift = [.0, .86, 1., .86, .62][k]
                surface[:, 1] += lift*.59*tendon
                change[:, 1] += lift*1.05*tendon
            shapes[name] = change

    # First dorsal interosseous, with a smooth saddle at the thumb web.
    index = bones[hand['fingers']['2']['jointNames'][0]][:3, 3]
    thumb = bones[hand['fingers']['1']['jointNames'][1]][:3, 3]
    center = .49*index + .41*thumb + .10*wrist
    across = unit(np.cross(index-wrist, up))
    web = back*bell((p-center) @ across, 10.5)*bell((p-center) @ unit(index-wrist), 23.)
    surface[:, 1] += 1.06*web
    # Continue the palm into the wrist. Keep the forearm axis and palm height,
    # broadening only the flanks and blending out before the elbow seam.
    handed = np.sign(index[0]-wrist[0])
    radial = (p[:, 0]-wrist[0])*handed
    z = p[:, 2]-wrist[2]
    flank = ramp((abs(radial)-5)/17)
    breadth = 2.55*bell(z-10, 41.) + .64*bell(z-60, 38.)
    styloid = .85*bell(z+1, 10.)*ramp((-radial-9)/13)
    surface[:, 0] += handed*np.sign(radial)*flank*(breadth+styloid)*ramp((z+50)/31)*ramp((142-z)/45)
    return surface, shapes, masks, plates, creases, safe


def read_morph(doc, access, raw, index):
    item = doc['accessors'][index]
    if 'sparse' not in item:
        return access(index).astype(float)
    sparse = item['sparse']
    assert 'bufferView' not in item and sparse['indices']['componentType'] == 5123
    def data(part, dtype):
        sub = sparse[part]
        view = doc['bufferViews'][sub['bufferView']]
        return np.frombuffer(raw, dtype, view['byteLength']//np.dtype(dtype).itemsize, view['byteOffset'])
    out = np.zeros((item['count'], 3))
    out[data('indices', '<u2')] = data('values', '<f4').reshape(-1, 3)
    return out


def replace(doc, buffers, index, values):
    item = doc['accessors'][index]
    data = np.ascontiguousarray(values, dtype='<f4')
    assert np.isfinite(data).all()
    if 'min' in item:
        item.update(min=data.min(0).tolist(), max=data.max(0).tolist())
    if 'sparse' in item:
        sparse = item['sparse']
        rows = np.flatnonzero(np.any(data != 0, axis=1))
        assert len(data) < 65536
        sparse['count'] = len(rows)
        buffers[sparse['indices']['bufferView']] = rows.astype('<u2').tobytes()
        buffers[sparse['values']['bufferView']] = data[rows].tobytes()
    else:
        buffers[item['bufferView']] = data.tobytes()


def bake(doc, access, raw, buffers, rig, skin):
    names = [doc['nodes'][i]['name'] for i in skin['joints']]
    side = names[0].split('_')[1]
    inv = access(skin['inverseBindMatrices']).reshape(-1, 4, 4).transpose(0, 2, 1)
    matrices = np.linalg.inv(inv).astype(float)
    matrices[:, :3, 3] *= 1000
    bones = dict(zip(names, matrices))
    spec = rig['surfaceCorrectives']['hands'][side]
    node = next(n for n in doc['nodes'] if n['name'] == spec['meshName'])
    mesh = doc['meshes'][node['mesh']]
    prim = mesh['primitives'][0]
    attr = prim['attributes']
    base = access(attr['POSITION'])
    p, n = base.astype(float)*1000, access(attr['NORMAL']).astype(float)
    surf = Surface(p, access(prim['indices']).reshape(-1, 3))
    delta, shapes, masks, plates, creases, safe = fields(p, n, bones, rig['hands'][side], rig['nails']['hands'][side], mesh)
    delta += surf.soften(p, n)
    delta = delta[surf.index][surf.weld] * safe[:, None]
    shaped = p+delta
    # The source skin ends about 53 mm short of the existing elbow pivot. Continue the
    # forearm along its own bone, only where vertices follow that bone exclusively.
    hand = rig['hands'][side]
    wrist = bones[hand['wrist']][:3, 3]
    arm = bones[hand['forearm']][:3, 3]-wrist
    axis = unit(arm)
    depth = (p-wrist) @ axis
    arm_weight = (access(attr['WEIGHTS_0'])*(access(attr['JOINTS_0']) == names.index(hand['forearm']))).sum(1)
    extension = max(0., np.linalg.norm(arm)-depth.max())
    assert extension < 60 and np.all(arm_weight[depth>75] > .999)
    shaped += np.outer(extension*ramp((depth-75)/84), axis)
    def area_vectors(points):
        tri = points[surf.index][surf.tri]
        return np.cross(tri[:, 1]-tri[:, 0], tri[:, 2]-tri[:, 0])
    assert np.all((area_vectors(p)*area_vectors(shaped)).sum(1) > 0), 'inverted bind triangle'
    old_normal, new_normal = surf.normals(p), surf.normals(shaped)
    normals = unit(n + new_normal-old_normal)
    assert np.array_equal((shaped[safe == 0]/1000).astype('<f4'), base[safe == 0])
    replace(doc, buffers, attr['POSITION'], shaped/1000)
    replace(doc, buffers, attr['NORMAL'], normals)
    max_change = 0
    for target in spec['targets']:
        name = target['name']
        morph = prim['targets'][mesh['extras']['targetNames'].index(name)]
        old = read_morph(doc, access, raw, morph['POSITION'])*1000
        change = shapes[name][surf.index][surf.weld]*safe[:, None]
        change[np.linalg.norm(change, axis=1)<.002] = 0
        new = old + change
        assert np.array_equal(old[safe == 0], new[safe == 0])
        # Transfer the change in the *morphed* normal as well as the bind normal.
        dn = (surf.normals(shaped+new)-new_normal) - (surf.normals(p+old)-old_normal)
        dn[np.linalg.norm(dn, axis=1)<.0001] = 0
        replace(doc, buffers, morph['POSITION'], new/1000)
        replace(doc, buffers, morph['NORMAL'], read_morph(doc, access, raw, morph['NORMAL'])+dn)
        target['maxBindDeltaM'] = float(np.linalg.norm(new, axis=1).max()/1000)
        max_change = max(max_change, np.linalg.norm(change, axis=1).max())

    # Store weight and index pairs as four bytes. The GPU reads existing morph weights,
    # with no second contact timeline or per-frame traversal of the mesh.
    masks[:, ::2] *= 255
    plates[:, :2] = plates[:, :2]/5 + .5
    creases[:, :2] = creases[:, :2]/36 + .5
    for name, values in [('_TISSUE', masks), ('_PLATE', plates*255), ('_CREASE', creases*255)]:
        view = len(doc['bufferViews'])
        buffers[view] = np.rint(values).clip(0, 255).astype('u1').tobytes()
        doc['bufferViews'].append(dict(buffer=0, byteLength=len(buffers[view]), target=34962))
        attr[name] = len(doc['accessors'])
        doc['accessors'].append(dict(bufferView=view, componentType=5121, count=len(p), type='VEC4', normalized=True))
    mat = doc['materials'][prim['material']]
    mat['name'] = 'Natural 5 / ' + side
    mat['extensions']['KHR_materials_sheen']['sheenColorFactor'] = [.13, .086, .074]
    mat['extensions']['KHR_materials_specular']['specularFactor'] = .78
    mat['normalTexture']['scale'] = 1.38
    maximum = np.linalg.norm(delta, axis=1).max()
    assert 0 < maximum < 3.8 and .4 < max_change < 1.5
    assert np.linalg.norm(delta[p[:, 2] < -55], axis=1).max() < 2.0
    print(f'{side}  protected vertices {np.count_nonzero(safe==0)}  shape {maximum:.3f} mm  '
          f'flex {max_change:.3f} mm  arm extension {extension:.2f} mm')


def main():
    source = ROOT/'hands-natural4.glb'
    doc, access = read_glb(source)
    data = source.read_bytes()
    raw = data[28+struct.unpack_from('<I', data, 12)[0]:]
    rig = json.loads((ROOT/'hands-natural4.rig.json').read_bytes())
    rig['sourceHashes'][source.name] = hashlib.sha256(data).hexdigest()
    rig['appearance'] = 'natural5'
    buffers = {}
    for skin in doc['skins']:
        bake(doc, access, raw, buffers, rig, skin)
    blob = bytearray()
    for i, view in enumerate(doc['bufferViews']):
        start = view.get('byteOffset', 0)
        chunk = buffers.get(i, raw[start:start+view['byteLength']])
        blob.extend(bytes(-len(blob) % 4))
        view.update(byteOffset=len(blob), byteLength=len(chunk))
        blob.extend(chunk)
    doc['buffers'][0]['byteLength'] = len(blob)
    blob.extend(bytes(-len(blob) % 4))
    header = json.dumps(doc, separators=(',', ':')).encode()
    header += b' ' * (-len(header) % 4)
    (ROOT/'hands-natural5.glb').write_bytes(
        struct.pack('<4sIII4s', b'glTF', 2, 28+len(header)+len(blob), len(header), b'JSON')
        + header + struct.pack('<I4s', len(blob), b'BIN\0') + blob)
    (ROOT/'hands-natural5.rig.json').write_text(json.dumps(rig, indent=2)+'\n', encoding='utf8')


if __name__ == '__main__':
    main()
