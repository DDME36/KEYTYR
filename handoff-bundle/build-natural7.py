"""Build Natural 7 from the unmodified Natural 6 mesh and rig. Units here are mm."""
import hashlib
import json
import runpy
import struct
from pathlib import Path
import numpy as np

v6 = runpy.run_path(str(Path(__file__).with_name('build-natural6.py')))
ROOT, read_glb, Surface, bell, ramp, read_morph, replace, smooth, add_shape = (
    v6[k] for k in ('ROOT','read_glb','Surface','bell','ramp','read_morph','replace','smooth_field','extra_morph'))


def vessel_field(x, depth, sign):
    # Each tributary ends at a branch of the arch. Soften the optical edge
    # beyond the ridge to approximate scattering through overlying tissue.
    paths = [
        [(-36,14),(4,18),(24,16),(42,20),(56,14),(69,16),(83,24)],
        [(-22,-17),(7,-19),(30,-25),(49,-20),(61,-21),(77,-29)],
        [(49,-20),(56,-8),(54,3),(56,14)],
        [(56,-8),(69,-5),(82,-11)],
        [(54,3),(67,7),(76,6)],
        [(24,16),(33,8),(37,1)],
        [(30,-25),(42,-32),(57,-35)]
    ]
    result = np.zeros_like(depth)
    for j,path in enumerate(paths):
        shifted = x-.76*np.sin(depth*.23+sign)-sign*1.3
        width = (2.05 if j<2 else 1.67)+.24*np.sin(depth*.32+j)
        for (d,u),(e,v) in zip(path,path[1:]):
            # Segment distance also covers branches that double back across the hand.
            t = np.clip(((depth-d)*(e-d)+(shifted-u)*(v-u))/((e-d)**2+(v-u)**2),0,1)
            dist = np.hypot(depth-d-t*(e-d),shifted-u-t*(v-u))
            gate = ramp((depth-path[0][0]+3)/9) if j<2 else 1
            if j!=2:
                gate = gate*ramp((path[-1][0]-depth)/10)
            result = np.maximum(result,gate*bell(dist,width)*(1 if j<2 else .77))
    return result


def build_hand(doc,access,raw,buffers,rig,skin):
    names = [doc['nodes'][i]['name'] for i in skin['joints']]
    side = names[0].split('_')[1]
    hand = rig['hands'][side]
    frames = np.linalg.inv(access(skin['inverseBindMatrices']).reshape(-1,4,4).transpose(0,2,1)).astype(float)
    frames[:,:3,3] *= 1000
    bones = dict(zip(names,frames))
    node = next(n for n in doc['nodes'] if n['name']==rig['surfaceCorrectives']['hands'][side]['meshName'])
    mesh = doc['meshes'][node['mesh']]
    mesh['name'] = 'Natural7_'+side
    prim = mesh['primitives'][0]
    attr = prim['attributes']
    p = access(attr['POSITION']).astype(float)*1000
    faces = access(prim['indices']).reshape(-1,3).astype(int)
    surf = Surface(p,faces)
    normals = surf.normals(p)
    sign = 1 if side=='R' else -1
    wrist = bones[hand['wrist']][:3,3]
    x,h,d = ((p-wrist)*[sign,1,-1]).T
    dorsal = ramp((normals[:,1]-.18)/.70)*ramp((h-1)/8)*ramp((d+35)/35)*ramp((94-d)/24)
    vessel = vessel_field(x,d,sign)*dorsal
    targets = dict(zip(mesh['extras']['targetNames'],prim['targets']))

    def update(name,move):
        target = targets[name]
        old = read_morph(doc,access,raw,target['POSITION'])*1000
        full = old+move
        dn = surf.normals(p+full)-normals
        dn[np.linalg.norm(dn,axis=1)<.00025]=0
        replace(doc,buffers,target['POSITION'],full/1000)
        replace(doc,buffers,target['NORMAL'],dn)

    fields = []
    safe = v6["pad_distance"](p,bones,hand)>6.01
    for digit,f in hand['fingers'].items():
        distal = bones[f['jointNames'][-1]]
        # Retain the existing compression. Add lateral compliance outside
        # the 6 mm central zone. No motion along the pad normal or finger axis.
        local = (p-distal[:3,3])@distal[:3,:3]-1000*np.array(f['padOffsetDistalLocal'])
        lateral,along,up = local.T
        radius = np.linalg.norm(local,axis=1)
        band = bell(along+7,6.3)*bell(up-3.0,4.9)*ramp((abs(lateral)-1.4)/3.4)
        outward = np.cross([0,1,0],f['padNormalDistalLocal'])
        outward /= np.linalg.norm(outward)
        direction = distal[:3,:3]@outward
        extra = smooth(surf,(band*np.tanh((local@outward)/2))[:,None],2)
        extra *= (ramp((radius-6)/2.8)*ramp((17-radius)/4))[:,None]
        move = extra*direction*(.34 if digit=='5' else .44)
        move[~safe]=0
        move[np.linalg.norm(move,axis=1)<.001]=0
        assert np.max(np.abs(move[radius<=6])) == 0
        peak = np.max(np.linalg.norm(move,axis=1))
        assert .12<peak<=.44
        print(side+digit,'lateral expansion mm',round(float(peak),3))
        # Keep the original pad deformation separate: pressure can change
        # the silhouette without changing the core's contact trajectory.
        dn = surf.normals(p+move)-normals
        dn[np.linalg.norm(dn,axis=1)<.00025]=0
        add_shape(doc,mesh,prim,buffers,len(p),'Cushion_'+digit,move,dn)
        if digit=='1':
            continue
        end = bones[f['jointNames'][0]][:3,3]-wrist
        u = np.clip(d/-end[2],0,1)
        origin = [-10,-3,4,10][int(digit)-2]
        center = origin*(1-u)+end[0]*sign*u + (int(digit)-3.5)*.93*np.sin(u*np.pi)
        w = [3.25,3.5,3.1,2.9][int(digit)-2]
        profile = bell(x-center,w)-.17*bell(x-center,2.3*w)
        shape = dorsal*profile*ramp((d+10)/35)*ramp((-end[2]+1-d)/21)
        height = [.98,1.12,.88,.74][int(digit)-2]
        move = smooth(surf,normals*(height*shape)[:,None],2)
        move[np.linalg.norm(move,axis=1)<.002]=0
        fields.append(move)
        dn = surf.normals(p+move)-normals
        dn[np.linalg.norm(dn,axis=1)<.00025]=0
        add_shape(doc,mesh,prim,buffers,len(p),'Extensor_'+digit,move,dn)
    # Fan is already driven by span. The arch rides the underlying tendons.
    rise = smooth(surf,normals*(.26*vessel)[:,None],1)
    rise[np.linalg.norm(rise,axis=1)<.001]=0
    update('PalmFan',rise)
    def areas(points):
        a,b,c = points[faces].transpose(1,0,2)
        return np.cross(b-a,c-a)
    assert np.all((areas(p)*areas(p+rise+sum(fields))).sum(1)>0)
    channel = np.column_stack((vessel,dorsal))
    j = len(doc['bufferViews'])
    doc['bufferViews'].append(dict(buffer=0,target=34962))
    attr['_DERMIS'] = len(doc['accessors'])
    doc['accessors'].append(dict(bufferView=j,componentType=5126,type='VEC2',count=len(p)))
    buffers[j] = channel.astype('<f4').tobytes()
    print(side,'extensor peaks mm', [round(float(np.max(np.linalg.norm(a,axis=1))),3) for a in fields])


def main():
    source = ROOT/'hands-natural6.glb'
    doc,access = read_glb(source)
    data = source.read_bytes()
    raw = data[28+struct.unpack_from('<I',data,12)[0]:]
    rig = json.loads((ROOT/'hands-natural6.rig.json').read_bytes())
    rig['sourceHashes'][source.name] = hashlib.sha256(data).hexdigest()
    rig['appearance'] = 'natural7'
    rig['surfaceChange'].update(recalibrationRequired=False,invalidateMotionCache=False,
        details='Natural 7: independent extensors, dorsal vascular arch and compliant distal sidewalls.')
    buffers = {}
    for skin in doc['skins']:
        build_hand(doc,access,raw,buffers,rig,skin)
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
    (ROOT/'hands-natural7.glb').write_bytes(
        struct.pack('<4sIII4s',b'glTF',2,28+len(header)+len(blob),len(header),b'JSON')
        + header + struct.pack('<I4s',len(blob),b'BIN\0') + blob)
    (ROOT/'hands-natural7.rig.json').write_text(json.dumps(rig,indent=2)+'\n',encoding='utf8')


if __name__ == '__main__':
    main()
