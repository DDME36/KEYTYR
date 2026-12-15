"""Natural 6, a separate performance skin. Run from any directory with NumPy.

Rebuild both finger surfaces on an adaptively refined cage. Positions, angles
and dimensions are in bind space and millimetres until the GLB is written.
"""
from pathlib import Path
import hashlib
import json
import runpy
import struct

import numpy as np

shared = runpy.run_path(str(Path(__file__).with_name('build-natural5.py')))
ROOT, read_glb, Surface, unit, bell, ramp, read_morph, replace = (
    shared[k] for k in ('ROOT','read_glb','Surface','unit','bell','ramp','read_morph','replace'))


def split_edges(p, faces, safe):
    """Conforming refinement: use the same edge decision on both sides of a UV seam.
    Keep the original triangles at every pad. One to four children per triangle.
    """
    edges, ids = np.unique(np.sort(faces[:, [0,1,1,2,2,0]].reshape(-1,2), axis=1),
                           axis=0, return_inverse=True)
    a, b = edges.T
    mid = .5*(p[a]+p[b])
    length = np.linalg.norm(p[a]-p[b], axis=1)
    use = (mid[:,2] < -42) & (length > np.where(mid[:,2] < -88, 1.22, 1.95))
    use &= (safe[a] > 0) & (safe[b] > 0)
    which = np.full(len(a), -1)
    which[use] = len(p) + np.arange(use.sum())
    halves = which[ids.reshape(-1, 3)]
    count = (halves >= 0).sum(1)
    out = [faces[count == 0]]
    # Rotate so that the lone split edge (or lone intact edge) is AB.
    for k in range(3):
        for total in (1, 2):
            mask = (count == total) & ((halves[:,k] >= 0) == (total == 1))
            i,j,h = np.roll(faces[mask], -k, axis=1).T
            x,y,z = np.roll(halves[mask], -k, axis=1).T
            tris = [(i,x,h),(x,j,h)] if total == 1 else [(i,j,y),(i,y,z),(z,y,h)]
            out.extend(np.column_stack(t) for t in tris)
    i,j,h = faces[count == 3].T
    x,y,z = halves[count == 3].T
    out.extend(np.column_stack(t) for t in [(i,x,z),(j,y,x),(h,z,y),(x,y,z)])
    triangles = np.vstack(out)
    assert triangles.min() >= 0 and triangles.max()+1 == len(p)+use.sum() < 65536
    return edges[use].T, triangles


def skin_weights(joints, weights, a, b, bone_count):
    # At the inserted knots combine influences by joint, not slot number.
    full = np.zeros((len(a),bone_count))
    for ends in (a,b):
        np.add.at(full,(np.arange(len(a))[:,None],joints[ends]),.5*weights[ends])
    ids = np.argsort(-full, axis=1)[:,:4]
    w = np.take_along_axis(full, ids, axis=1)
    return np.vstack([joints,ids]), np.vstack([weights,w/w.sum(1,keepdims=True)])


def pad_distance(p, bones, hand):
    pads = []
    for digit in hand['fingers'].values():
        tip = bones[digit['jointNames'][-1]]
        pads.append(tip[:3,3]+tip[:3,:3] @ (1000*np.array(digit['padOffsetDistalLocal'])))
    return np.minimum.reduce([np.linalg.norm(p-pad,axis=1) for pad in pads])


def smooth_field(surface, field, passes):
    v = field[surface.index].copy()
    for _ in range(passes):
        avg = np.stack([np.bincount(surface.a, c[surface.b], minlength=len(v))
                        for c in v.T],axis=1)/surface.count[:,None]
        v += .52*(avg-v)
    return v[surface.weld]


def anatomy(p, n, frames, hand, weights, side):
    """Fit individual tapered cross sections, palm arches and moving soft tissue.
    Angle-dependent offsets are relative to the sculpt, prior to skinning.
    """
    wrist = frames[hand['wrist']][:3,3]
    sign = 1 if side == 'R' else -1
    rel = p-wrist
    radial, height, depth = -sign*rel[:,0], rel[:,1], -rel[:,2]
    dorsal = ramp((n[:,1]+.14)/.86)
    back = dorsal*ramp((depth+15)/37)*ramp((107-depth)/34)
    down = ramp((-n[:,1]+.12)/.90)
    # A softer palm taper and asymmetric thenar / hypothenar lobes, continuous
    # into the forearm. The long axis is unchanged at the wrist and elbow.
    flank = ramp((abs(radial)-9)/13)
    width = 2.25*bell(depth-43,38) + 1.14*bell(depth-4,33) - 1.4*bell(depth+104,56)
    palm = ramp((104-depth)/38)*ramp((depth+197)/60)
    sculpt = np.zeros_like(p)
    sculpt[:,0] = -sign*np.sign(radial)*flank*width*palm
    sculpt[:,1] = (1.6*bell(height-10,12) - 1.1*down)*palm*bell(depth-35,56)
    sculpt[:,1] += back*(1.29*bell(radial,24)-.54*bell(radial+31,12))
    sculpt[:,1] -= down*bell(depth-49,36)*(2.*bell(radial-22,15)+2.4*bell(radial+20,12))
    # The thumb-index saddle fattens at opposition and flattens as the thumb opens.
    mound = bell(radial-30,15)*bell(depth-63,25)
    web = bell(radial-42,12)*bell(depth-68,23)
    sculpt[:,1] += (1.9*mound+1.3*web)*dorsal
    thumb_fan = n*(-1.62*mound-.8*web)[:,None]
    thumb_fan[:,0] -= sign*.94*web
    fan = np.zeros_like(p)
    fan[:,1] = back*(-1.22*bell(radial-1,26) + .79*bell(radial+30,10))
    fan[:,0] = -sign*.94*np.tanh(radial/16)*bell(depth-73,24)*flank
    morphs = {'PalmFan':fan,'ThumbFan':thumb_fan}
    # Local radius at base, proximal belly, PIP, middle waist, DIP, distal taper.
    # The thumb's starts at its MCP. Profiles blend over the bent centreline.
    sections = [
        [11.4,10.2,9.10,8.51,8.40,8.10],
        [9.90,8.78,8.61,7.15,7.16,6.72],
        [10.1,8.97,8.73,7.46,7.33,6.96],
        [9.42,8.33,8.12,6.98,6.86,6.50],
        [8.05,7.05,6.78,5.92,5.86,5.36],
    ]
    for k,f in enumerate(hand['fingers'].values()):
        names = f['jointNames']
        joints = [frames[name] for name in names]
        owner = ramp(sum(weights[name] for name in names))
        lengths = np.array(f['segmentLengthsM'])*1000
        thumb = k == 0
        first = int(thumb)
        l0, l1 = lengths[:2]
        stations = ([0,.29*l1,.74*l1,.92*l1,l1,l1+12] if thumb else
                    [0,.44*l0,l0,l0+.54*l1,l0+l1,l0+l1+12])
        # Piecewise swept superellipses, individual lateral lean and a fuller
        # finger pad below the shaft than above the extensor surface.
        change = np.zeros_like(p)
        denom = np.zeros(len(p))
        for j in range(first,3):
            m = joints[j]
            origin = m[:3,3]
            transverse, axis, up = m[:3,:3].T
            x,t,z = ((p-origin) @ m[:3,:3]).T
            s = t + sum(lengths[first:j])
            along = ramp((t+6)/12)*ramp((lengths[j]+6-t)/12)
            radius = np.interp(s,stations,sections[k])
            root = ramp((s+1)/14)
            y = z + .48 + .44*bell(s-stations[3],7)
            xx = x - sign*[.07,-.33,.33,.32,.54][k]*np.sin(np.pi*s/(stations[-1]+5))
            rz = radius + .45 - 1.05*ramp((s-stations[3])/13) + .42*ramp(-y/5)
            r = (abs(xx/radius)**2.35 + abs(y/rz)**2.35)**(1/2.35)
            taper = ramp((1.65-r)/.40)*ramp((r-.36)/.40)
            h = np.clip(1/np.maximum(r,.2)-1,-.245,.26)*taper*root
            w = along*owner
            change += (.92*w*h)[:,None]*(xx[:,None]*transverse+y[:,None]*up)
            denom += along
            # Two off-centre shoulders support each bending joint. Keep the
            # ridge low between them and round the root of the phalanx.
            inside = ramp((1.68-r)/.7)
            head = inside*bell(t+1,[11,6,4.2][j])
            crown = ramp((n@up+.08)/.74)*head
            sides = (n@transverse)**2*head
            if j == 0:
                crown *= ramp((z+2)/5)
            lateral = bell(x-.47*radius,4.3)+.77*bell(x+.49*radius,4.8)
            sculpt += n*(crown*([-.85,-.38,-.17][j]+.32*lateral)
                         + sides*[.11,.26,.13][j])[:,None]
            name = names[j].split('_',2)[2]+'_FlexCorrective'
            morphs[name] = n*(crown*(.51*lateral-.22)+sides*[.25,.33,.16][j])[:,None]
            if j == 0:
                # Broad, shallow tendon sheaths and a soft valley either side.
                root3 = wrist + (origin-wrist)*np.array([.31,0.,0.])
                line = origin-root3
                u = ((p-root3)@line)/(line@line)
                d = (p-root3) @ unit(np.cross(line,[0.,1.,0.]))
                zone = dorsal*ramp((u-.07)/.28)*ramp((1.15-u)/.32)
                cord = zone*(bell(d,5.2)-.48*bell(d,9.1))
                sculpt[:,1] -= .26*cord
                morphs[name][:,1] -= .42*cord
                fan[:,1] += .56*cord
        sculpt += change/np.maximum(denom,1.)[:,None]
    return sculpt,morphs


def nail_beds(p, n, frames, hand, side):
    # Follow the change of width and the slight lateral deviation toward each
    # tip. The distal edge sits inside the fingertip even in a side view.
    beds = [(-.53,-.35,10.6,23.25,5.95), (.50,.02,10.05,22.05,4.43),
            (-.78,-.91,9.95,22.45,4.68),(-.35,-.47,10.8,23.95,4.33),
            (.29,-.06,8.25,17.90,3.50)]
    result = np.zeros((len(p),4))
    best = np.full(len(p),np.inf)
    for finger,(a,b,start,end,width) in zip(hand['fingers'].values(),beds):
        distal = frames[finger['jointNames'][-1]]
        x,y,z = ((p-distal[:3,3]) @ distal[:3,:3]).T
        v = (y-start)/(end-start)
        u = (x-(a+(b-a)*v)*(1 if side=='R' else -1))/width
        v = 2*v-1
        score = u*u+v*v
        near = (score<best) & (score<6.25) & (abs(z)<11)
        cover = ramp((z-.7)/2.7)*ramp((n@distal[:3,2]+.16)/.67)
        result[near] = np.column_stack((u,v,cover,np.full(len(p),width/8)))[near]
        best[near] = score[near]
    return result


def extra_morph(doc, mesh, prim, buffers, count, name, offsets, normals):
    mesh['extras']['targetNames'].append(name)
    mesh['weights'].append(0.)
    target = {}
    for key,data in [('POSITION',offsets/1000),('NORMAL',normals)]:
        j = len(doc['bufferViews'])
        doc['bufferViews'].extend([{'buffer':0},{'buffer':0}])
        target[key] = len(doc['accessors'])
        doc['accessors'].append(dict(componentType=5126,type='VEC3',count=count,
            min=[],max=[],sparse=dict(indices=dict(bufferView=j,componentType=5123),
                                     values=dict(bufferView=j+1))))
        replace(doc,buffers,target[key],data)
    prim['targets'].append(target)


def bake(doc, access, raw, buffers, rig, skin):
    names = [doc['nodes'][i]['name'] for i in skin['joints']]
    side = names[0].split('_')[1]
    matrices = np.linalg.inv(access(skin['inverseBindMatrices']).reshape(-1,4,4).transpose(0,2,1)).astype(float)
    matrices[:,:3,3] *= 1000
    frames = dict(zip(names,matrices))
    hand = rig['hands'][side]
    spec = rig['surfaceCorrectives']['hands'][side]
    node = next(n for n in doc['nodes'] if n['name']==spec['meshName'])
    mesh = doc['meshes'][node['mesh']]
    mesh['name'] = 'Natural6_'+side+'_performance_skin'
    prim = mesh['primitives'][0]
    attr = prim['attributes']
    original = access(attr['POSITION'])
    cage = original.astype(float)*1000
    tri = access(prim['indices']).reshape(-1,3).astype(int)
    (a,b),faces = split_edges(cage,tri,pad_distance(cage,frames,hand)-12.3)

    def extend(data):
        return np.vstack((data,.5*(data[a]+data[b])))

    def put(idx,data,dtype):
        ac = doc['accessors'][idx]
        ac['count'] = len(data)
        buffers[ac['bufferView']] = np.ascontiguousarray(data,dtype=dtype).tobytes()

    p = extend(cage)
    n = unit(extend(access(attr['NORMAL']).astype(float)))
    ji,sw = skin_weights(access(attr['JOINTS_0']),access(attr['WEIGHTS_0']),a,b,len(names))
    put(prim['indices'],faces.ravel(),'<u2')
    put(attr['JOINTS_0'],ji,'u1')
    put(attr['WEIGHTS_0'],sw,'<f4')
    put(attr['TEXCOORD_0'],extend(access(attr['TEXCOORD_0'])),'<f4')
    weights = {name:(sw*(ji==i)).sum(1) for i,name in enumerate(names)}
    surf = Surface(p,faces)
    safe = ramp((pad_distance(p,frames,hand)-12.1)/6.6)
    shape,changes = anatomy(p,n,frames,hand,weights,side)
    # Reproject new knots to the limit surface before displacing the skin.
    edge = cage[b]-cage[a]
    curve = np.sum(edge*(n[b]-n[a]),axis=1)/8
    shape[len(cage):] += n[len(cage):]*curve.clip(-.12,.12)[:,None]
    shape += .74*surf.soften(p,n)
    delta = smooth_field(surf,shape,4)*safe[:,None]
    def areas(v):
        f = v[faces]
        return np.cross(f[:,1]-f[:,0], f[:,2]-f[:,0])
    original_area = areas(p)
    # Limit only local folds. Duplicated seam vertices receive the same limit.
    for _ in range(12):
        shaped = p+delta
        bad = (areas(shaped)*original_area).sum(1) <= .13*(original_area**2).sum(1)
        if not bad.any():
            break
        hold = np.ones(len(p))
        hold[faces[bad]] = 0
        np.minimum.at(hold,surf.index[surf.weld],hold)
        delta *= (.18+.82*smooth_field(surf,hold[surf.index][surf.weld,None],6))
    assert not bad.any(), f'folded triangles: {bad.sum()}'
    fixed = safe[:len(cage)]==0
    assert np.array_equal((shaped[:len(cage)][fixed]/1000).astype('<f4'),original[fixed])
    smooth_n = surf.normals(shaped)
    normals = unit(.87*smooth_n+.13*n)
    for key,data in [('POSITION',shaped/1000),('NORMAL',normals)]:
        doc['accessors'][attr[key]]['count'] = len(p)
        replace(doc,buffers,attr[key],data)
    for key,target in zip(mesh['extras']['targetNames'],prim['targets']):
        idx = target['POSITION']
        old = extend(read_morph(doc,access,raw,idx))*1000
        extra = changes.get(key)
        if extra is not None:
            change = smooth_field(surf,extra,3)*safe[:,None]
            change[np.linalg.norm(change,axis=1)<.003] = 0
            old += change
            next(t for t in spec['targets'] if t['name']==key)['maxBindDeltaM'] = float(np.linalg.norm(old,axis=1).max()/1000)
        dn = surf.normals(shaped+old)-smooth_n
        dn[np.linalg.norm(dn,axis=1)<.00025] = 0
        for typ,data in [('POSITION',old/1000),('NORMAL',dn)]:
            doc['accessors'][target[typ]]['count'] = len(p)
            replace(doc,buffers,target[typ],data)
    for key in ['PalmFan','ThumbFan']:
        move = smooth_field(surf,changes[key],4)*safe[:,None]
        move[np.linalg.norm(move,axis=1)<.004] = 0
        dn = surf.normals(shaped+move)-smooth_n
        dn[np.linalg.norm(dn,axis=1)<.00025] = 0
        extra_morph(doc,mesh,prim,buffers,len(p),key,move,dn)
    # Recompute joint-space skin coordinates on all knots. Never interpolate a
    # morph index at the seams between digits.
    _,_,tissue,_,crease,_ = shared['fields'](
        shaped,normals,frames,hand,rig['nails']['hands'][side],mesh)
    plate = nail_beds(shaped,normals,frames,hand,side)
    tissue[:,::2] *= 255
    plate[:,:2] = plate[:,:2]/5+.5
    crease[:,:2] = crease[:,:2]/36+.5
    for key,data in [('_TISSUE',tissue),('_PLATE',plate*255),('_CREASE',crease*255)]:
        put(attr[key],np.rint(data).clip(0,255),'u1')
    mat = doc['materials'][prim['material']]
    mat['name'] = 'Natural 6 / '+side
    mat['extensions']['KHR_materials_sheen']['sheenColorFactor'] = [.18,.12,.093]
    mat['extensions']['KHR_materials_specular']['specularFactor'] = .84
    mat['normalTexture']['scale'] = 1.12
    mat['occlusionTexture']['strength'] = .78
    spec['vertexCount'] = len(p)
    author = shaped[:,[0,2,1]] * [1,-1,1] / 1000
    spec['restBoundsAfterM'] = [author.min(0).tolist(),author.max(0).tolist()]
    print(side,len(cage),len(p),'vertices',len(faces),'faces',fixed.sum(),'protected',
          'max sculpt mm',round(float(np.linalg.norm(delta,axis=1).max()),2))


def main():
    source = ROOT/'hands-natural5.glb'
    doc,access = read_glb(source)
    data = source.read_bytes()
    raw = data[28+struct.unpack_from('<I',data,12)[0]:]
    rig = json.loads((ROOT/'hands-natural5.rig.json').read_bytes())
    rig['sourceHashes'][source.name] = hashlib.sha256(data).hexdigest()
    rig['appearance'] = 'natural6'
    rig['surfaceChange'].update(recalibrationRequired=False,invalidateMotionCache=False,
        details='Natural 6: sectional fingers, palm arch, adaptive skin, palm and thumb splay.')
    buffers = {}
    for skin in doc['skins']:
        bake(doc,access,raw,buffers,rig,skin)
    blob = bytearray()
    for i,view in enumerate(doc['bufferViews']):
        if i in buffers:
            chunk = buffers[i]
        else:
            offset = view.get('byteOffset',0)
            chunk = raw[offset:offset+view['byteLength']]
        blob.extend(bytes(-len(blob)%4))
        view.update(byteOffset=len(blob),byteLength=len(chunk))
        blob.extend(chunk)
    doc['buffers'][0]['byteLength'] = len(blob)
    blob.extend(bytes(-len(blob)%4))
    header = json.dumps(doc,separators=(',',':'),allow_nan=False).encode()
    header += b' '*(-len(header)%4)
    (ROOT/'hands-natural6.glb').write_bytes(
        struct.pack('<4sIII4s',b'glTF',2,28+len(header)+len(blob),len(header),b'JSON')
        + header + struct.pack('<I4s',len(blob),b'BIN\0') + blob)
    (ROOT/'hands-natural6.rig.json').write_text(json.dumps(rig,indent=2)+'\n',encoding='utf8')


if __name__ == '__main__':
    main()
