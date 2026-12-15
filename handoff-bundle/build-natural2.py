"""Build the Natural 2 performance skin and standalone glTF. The reference photo is IMG_3878."""
import argparse
import io
import json
import struct
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageOps

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / 'hand-solver'))
from rig import read_glb

ASSETS = HERE / 'hand-workshop/blender-v8'


def smooth(x):
    t = np.clip(x, 0, 1)
    return t*t*(3-2*t)


def unit(x):
    return x / np.maximum(1e-9, np.linalg.norm(x, axis=-1, keepdims=True))


def png(rgb):
    buf = io.BytesIO()
    Image.fromarray(np.clip(rgb, 0, 255).round().astype('uint8')).save(buf, 'PNG')
    return buf.getvalue()


def embed_image(doc, binary, index):
    view = doc['bufferViews'][doc['images'][doc['textures'][index]['source']]['bufferView']]
    start = view['byteOffset']
    return np.asarray(Image.open(io.BytesIO(binary[start:start+view['byteLength']])).convert('RGB'))


def sculpt(pos, normal, hand, bones, nails):
    relief = np.zeros(len(pos))
    for digit, finger in hand['fingers'].items():
        joints = [bones[n] for n in finger['jointNames']]
        nail = nails[digit]
        distal = joints[-1]
        top = unit(distal[:3,:3] @ nail['normalDistalLocal'])
        center = distal[:3,:3] @ nail['centerDistalLocalM'] + distal[:3,3]
        axis = unit(distal[:3,1] - top*np.dot(distal[:3,1],top))
        lateral = unit(np.cross(axis,top))
        rel = pos-center
        width = finger['collisionRadiiM'][2]
        x = rel @ lateral/(width*.90)
        y = rel @ axis/(finger['segmentLengthsM'][2]*.37)
        dist = np.hypot(x,y)
        gate = smooth((normal @ top-.16)/.55)*np.exp(-((rel @ top)/.006)**4)
        # Transverse nail arch, with raised lateral folds and a proximal cuticle.
        relief += gate*(.00047*np.exp(-1.3*dist**4)+.00029*np.exp(-((dist-1.04)/.22)**2))
        for j, joint in enumerate(joints[:2]):
            if digit=='1' and j==0:
                continue
            origin = joint[:3,3]
            delta = pos-origin
            direction = unit(joints[j+1][:3,3]-origin)
            side = unit(np.cross(direction,top))
            r = finger['collisionRadiiM'][j]
            a = delta @ side/r
            b = delta @ direction/r
            mask = smooth((normal @ top-.08)/.70)*np.exp(-((delta @ top)/(.022 if j==0 else .014))**4)
            relief += mask*(.00165 if j==0 else .00085)*np.exp(-((a-.12)/.91)**2-(b/.78)**2)
        if digit!='1':
            origin = joints[0][:3,3]
            wrist = bones[hand['wrist']][:3,3]
            t = np.clip((pos[:,2]-wrist[2])/(origin[2]-wrist[2]),0,1)
            xline = wrist[0]+(origin[0]-wrist[0])*(.37+.63*t)
            ridge = np.exp(-((pos[:,0]-xline)/.0048)**2)
            relief += .00069*ridge*np.sin(np.pi*t)**2*smooth((normal[:,1]-.34)/.52)
    # Preserve the vertices that bear weight on a depressed key (thumb included).
    for finger in hand['fingers'].values():
        distal=bones[finger['jointNames'][-1]]
        pad=distal[:3,:3] @ finger['padOffsetDistalLocal']+distal[:3,3]
        axis=unit(distal[:3,:3] @ finger['padNormalDistalLocal'])
        distance=np.linalg.norm(pos-pad,axis=1)
        protected=(1-smooth((distance-.011)/.004))*smooth((normal @ axis-.12)/.35)
        relief*=1-protected
    return pos+normal*relief[:,None]


def smooth_normals(pos, original, triangles, adjusted):
    # Transfer the change in geometric normal, preserving artist-authored seam normals.
    _, weld = np.unique(np.round(pos,6), axis=0, return_inverse=True)
    def normals(points):
        tri = points[triangles]
        faces = np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0])
        acc = np.zeros((int(weld.max())+1,3))
        for corner in triangles.T:
            np.add.at(acc,weld[corner],faces)
        return unit(acc)[weld]
    return unit(original + normals(adjusted)-normals(pos))



def add_pad_targets(doc, mesh, additions, shaped, normals, triangles, hand, bones):
    """Spread the mobile pulp around a fixed contact patch in each fingertip's own frame."""
    primitive = mesh['primitives'][0]
    def add_vector(values):
        data = np.ascontiguousarray(values, dtype='<f4')
        view = len(doc['bufferViews'])
        additions[view] = data.tobytes()
        doc['bufferViews'].append({'buffer': 0, 'byteLength': data.nbytes, 'target': 34962})
        doc['accessors'].append({'bufferView': view, 'componentType': 5126, 'type': 'VEC3',
                                 'count': len(data), 'min': data.min(0).tolist(), 'max': data.max(0).tolist()})
        return len(doc['accessors'])-1

    for digit,finger in hand['fingers'].items():
        distal = bones[finger['jointNames'][-1]]
        axis = unit(distal[:3,:3] @ finger['padNormalDistalLocal'])
        center = distal[:3,:3] @ finger['padOffsetDistalLocal']+distal[:3,3]
        along = unit(distal[:3,1]-axis*np.dot(axis,distal[:3,1]))
        across = unit(np.cross(along,axis))
        r = finger['collisionRadiiM'][2]
        rel = shaped-center
        x,y,z = rel @ across, rel @ along, rel @ axis
        radial = (x/(1.35*r))**2 + (y/(1.85*r))**2
        # Keep the nail plate rigid. Widen the shoulders but leave the central pad in place.
        mask = np.exp(-radial**2)*smooth((z/r+1.42)/.88)*smooth((normals @ axis+.62)/.67)
        delta = mask[:,None]*((.25*x)[:,None]*across+(.10*y)[:,None]*along)
        delta[np.linalg.norm(delta,axis=1)<1e-6]=0
        assert .00020 < np.max(np.linalg.norm(delta,axis=1)) < .002
        deformed_normals = smooth_normals(shaped,normals,triangles,shaped+delta)
        primitive['targets'].append({'POSITION': add_vector(delta), 'NORMAL': add_vector(deformed_normals-normals)})
        mesh['weights'].append(0)
        mesh['extras']['targetNames'].append('PadContact_'+digit)


def photo_detail(path):
    image = ImageOps.exif_transpose(Image.open(path)).convert('RGB')
    # Clean dorsal patch on the spread hand, excluding fingers, keyboard and background.
    w,h = image.size
    image = image.crop(tuple(round(t*n) for t,n in zip((.337,.57,.619,.734),(w,h,w,h))))
    image = image.resize((512,384),Image.Resampling.LANCZOS)
    raw = np.asarray(image,dtype='float32')
    fine = raw-np.asarray(image.filter(ImageFilter.GaussianBlur(3.0)),dtype='float32')
    broad = raw-np.asarray(image.filter(ImageFilter.GaussianBlur(40)),dtype='float32')
    return np.clip(fine,-9,9)*.90 + np.clip(broad,-14,14)*.52


def surface_maps(doc, binary, accessor, primitive, material, side, tissue, bones, hand, nails):
    attr = primitive['attributes']
    tri = accessor(primitive['indices']).reshape(-1,3)
    pbr = material['pbrMetallicRoughness']
    base = embed_image(doc,binary,pbr['baseColorTexture']['index']).astype('float32')
    rough = embed_image(doc,binary,pbr['metallicRoughnessTexture']['index']).copy()
    stem = ASSETS/('skin-'+side.lower())
    photo = np.asarray(Image.open(str(stem)+'-dorsal-color.png').convert('RGB'),dtype='float32')
    # Keep the original warm neutral complexion and use measured local variation.
    rgb = .70*base+.30*photo
    h,w = base.shape[:2]
    pixel = accessor(attr['TEXCOORD_0'])[tri]*[w,h]-.5
    mask = Image.new('I',(w,h),-1)
    pen = ImageDraw.Draw(mask)
    for i,pts in enumerate(pixel):
        pen.polygon([tuple(pt) for pt in pts],fill=i)
    idx = np.asarray(mask)
    position,normal = (accessor(attr[key])[tri] for key in ('POSITION','NORMAL'))
    # Sparse, tapered vellus hairs on the proximal fingers. Evaluate in bind space
    # so the strokes remain continuous across UV islands and bend with the skin.
    fine_hairs=[]
    rng=np.random.default_rng(418 if side=='L' else 419)
    beds=[]
    for digit,finger in hand['fingers'].items():
        joint=bones[finger['jointNames'][0]]
        knuckle=joint[:3,3]
        proximal=bones[finger['jointNames'][1]][:3,3]-knuckle
        direction=unit(proximal)
        lateral=unit(np.cross(direction,[0,1,0]))
        if digit!='1':
            hairs=[(rng.uniform(-.0042,.0042),rng.uniform(.22,.65)*np.linalg.norm(proximal),
                    rng.uniform(.0018,.0036),rng.uniform(-.001,.001)) for _ in range(rng.integers(3,7))]
            fine_hairs.append((knuckle,direction,lateral,hairs))
        distal=bones[finger['jointNames'][-1]]
        center=distal[:3,:3] @ nails[digit]['centerDistalLocalM']+distal[:3,3]
        up=unit(distal[:3,:3] @ nails[digit]['normalDistalLocal'])
        along=unit(distal[:3,1]-up*np.dot(up,distal[:3,1]))
        beds.append((center,up,along,unit(np.cross(along,up)),finger))
    for y0 in range(0,h,128):
        yy,xx=np.nonzero(idx[y0:y0+128]>=0)
        yy+=y0
        f=idx[yy,xx]
        a,b=(pixel[f,1:]-pixel[f,:1]).transpose(1,0,2)
        det=a[:,0]*b[:,1]-a[:,1]*b[:,0]
        det=np.where(abs(det)>.01,det,1)
        dx,dy=(np.column_stack((xx,yy))-pixel[f,0]).T
        u=np.clip((dx*b[:,1]-dy*b[:,0])/det,0,1)
        v=np.clip((dy*a[:,0]-dx*a[:,1])/det,0,1-u)
        weights=np.stack((1-u-v,u,v),axis=1)
        p=np.einsum('ij,ijk->ik',weights,position[f])
        n=unit(np.einsum('ij,ijk->ik',weights,normal[f]))
        x=abs(p[:,0]); length=-p[:,2]
        dorsal=smooth((n[:,1]-.14)/.70)
        back=dorsal*smooth((.111-length)/.025)*smooth((length+.023)/.033)
        # Scale the measured patch to the metacarpal area; mirror only for the opposite hand.
        tx=np.clip(((.148-x)/.089*511).astype(int),0,511)
        ty=np.clip(((.097-length)/.105*383).astype(int),0,383)
        edge=smooth(np.minimum(tx,511-tx)/36)*smooth(np.minimum(ty,383-ty)/32)
        local=back*edge
        rgb[yy,xx]+=tissue[ty,tx]*local[:,None]
        for origin,direction,lateral,hairs in fine_hairs:
            rel=p-origin
            select=np.flatnonzero((np.sum(rel*rel,axis=1)<.00085)&(dorsal>.14))
            across,along=rel[select] @ lateral,rel[select] @ direction
            for x0,y0,size,lean in hairs:
                t=np.clip((along-y0)/size,0,1)
                center=x0+lean*t+.00034*np.sin(np.pi*t)
                density=np.exp(-((across-center)/.000115)**2)*np.sin(np.pi*t)**.75
                rgb[yy[select],xx[select]]-=(density*dorsal[select])[:,None]*[28,24,22]
        # The original authored roughness already isolates the ten nail beds, including thumbs.
        nail=smooth((.49-rough[yy,xx,1]/255)/.21)*smooth((length-.072)/.025)
        rgb[yy,xx]+=nail[:,None]*[5,1,5]
        # A narrow ivory free edge and a soft cuticle follow each nail plate in 3D.
        for center,up,along,across,finger in beds:
            select=np.flatnonzero(np.sum((p-center)**2,axis=1)<.00017)
            rel=p[select]-center
            u=rel @ across/finger['collisionRadiiM'][2]
            v=rel @ along/(finger['segmentLengthsM'][2]*.36)
            # The source roughness is partly painted out by the old nail highlight.
            # Reconstruct the central bed from its contour; retain the authored edge.
            central=1-smooth((abs(u/.84)**3.0+abs(v/.94)**3.0-.62)/.48)
            tissue_gate=smooth((n[select] @ up-.15)/.55)*np.exp(-((rel @ up)/.004)**4)
            plate=np.maximum(nail[select],central)*tissue_gate
            nail[select]=np.maximum(nail[select],plate)
            edge=plate*smooth((v+.22*u*u-.59)/.16)
            cuticle=plate*np.exp(-((v+.79-.16*u*u)/.13)**2)
            # A translucent rose bed surrounded by paler keratin; the thumb crescent is broader.
            crescent_depth=.41 if finger['name']=='Thumb' else .23
            crescent=plate*smooth((-v-.82+crescent_depth*(1-(u/.84)**2))/.12)
            bed=plate*(1-smooth((v+.22*u*u-.56)/.18))
            patch=rgb[yy[select],xx[select]]
            # Compress baked-in contrast so a dark baked highlight does not follow the hand.
            luminance=patch @ [.213,.715,.072]
            rose=np.array([213.,157.,154.])+(.36*(luminance-160))[:,None]
            patch+=.64*bed[:,None]*(rose-patch)
            patch+=edge[:,None]*[19,22,18]+cuticle[:,None]*[5,6,5]+crescent[:,None]*[7,10,10]
            rgb[yy[select],xx[select]]=patch
        rough[yy,xx,1]=np.clip(rough[yy,xx,1].astype(float)-nail*10+back*4,48,252)
    result = {}
    def replace(index,data):
        view = doc['images'][doc['textures'][index]['source']]['bufferView']
        result[view]=png(data)
    replace(pbr['baseColorTexture']['index'],rgb)
    replace(pbr['metallicRoughnessTexture']['index'],rough)
    for kind, old in [('rest',embed_image(doc,binary,material['normalTexture']['index'])),
                      ('flex',np.asarray(Image.open(str(stem)+'-wrinkle-normal.png').convert('RGB')))]:
        measured=np.asarray(Image.open(str(stem)+'-dorsal-'+kind+'.png').convert('RGB'))
        direction=unit(.73*old.astype('float32')+.27*measured.astype('float32')-127.5)
        out=(direction+1)*127.5
        if kind=='rest':
            replace(material['normalTexture']['index'],out)
        else:
            (ASSETS/('natural2-'+side.lower()+'-flex.png')).write_bytes(png(out))
    return result


def build(photo):
    src=ASSETS/'hands-v8.glb'
    doc,access=read_glb(src)
    raw=src.read_bytes()
    binary=raw[28+struct.unpack_from('<I',raw,12)[0]:]
    rig=json.loads((ASSETS/'hands-v8.rig.json').read_text())
    if photo:
        tissue=photo_detail(photo)
    else:
        # The bundled, de-lit hand sample also makes builds reproducible without a personal photo.
        tile=Image.open(ASSETS/'back-relief-sample.png').convert('L').resize((512,384),Image.Resampling.LANCZOS)
        tissue=(np.asarray(tile,dtype='float32')[:,:,None]-128)*np.array([.12,.10,.09])
    replacements={}
    for skin in doc['skins']:
        names=[doc['nodes'][i]['name'] for i in skin['joints']]
        side=names[0].split('_')[1]
        bones=dict(zip(names,np.linalg.inv(access(skin['inverseBindMatrices']).reshape(-1,4,4).transpose(0,2,1))))
        node=next(n for n in doc['nodes'] if n['name']==f'Blender_{side}_Hand')
        prim=doc['meshes'][node['mesh']]['primitives'][0]
        attr=prim['attributes']
        pos,n=(access(attr[k]) for k in ('POSITION','NORMAL'))
        shaped=sculpt(pos,n,rig['hands'][side],bones,rig['nails']['hands'][side])
        normals=smooth_normals(pos,n,access(prim['indices']).reshape(-1,3),shaped)
        for key,array in [('POSITION',shaped),('NORMAL',normals)]:
            item=doc['accessors'][attr[key]]
            output=array.astype('<f4')
            assert np.isfinite(output).all()
            if 'min' in item:
                item.update(min=output.min(0).tolist(),max=output.max(0).tolist())
            replacements[item['bufferView']]=output.tobytes()
        add_pad_targets(doc,doc['meshes'][node['mesh']],replacements,shaped,normals,
                        access(prim['indices']).reshape(-1,3),rig['hands'][side],bones)
        mat=doc['materials'][prim['material']]
        mat['name']=f'Natural 2 / {side} skin and nail'
        replacements.update(surface_maps(doc,binary,access,prim,mat,side,tissue,bones,rig['hands'][side],rig['nails']['hands'][side]))
        print(side,'max displacement (mm)',round(np.linalg.norm(shaped-pos,axis=1).max()*1000,3),flush=True)
    for side, spec in rig['surfaceCorrectives']['hands'].items():
        spec['wrinkle']['flexedNormal']=f'natural2-{side.lower()}-flex.png'
    (ASSETS/'hands-natural2.rig.json').write_text(json.dumps(rig,indent=2)+'\n',encoding='utf-8')
    blob=bytearray()
    for i,view in enumerate(doc['bufferViews']):
        at=view.get('byteOffset',0)
        data=replacements.get(i,binary[at:at+view['byteLength']])
        blob.extend(bytes(-len(blob)%4))
        view.update(byteOffset=len(blob),byteLength=len(data))
        blob.extend(data)
    doc['buffers'][0]['byteLength']=len(blob)
    blob.extend(bytes(-len(blob)%4))
    header=json.dumps(doc,separators=(',',':')).encode()
    header+=b' '*(-len(header)%4)
    (ASSETS/'hands-natural2.glb').write_bytes(struct.pack('<4sIII4s',b'glTF',2,28+len(header)+len(blob),len(header),b'JSON')
        +header+struct.pack('<I4s',len(blob),b'BIN\0')+blob)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('photo',type=Path,nargs='?',help='Spread right hand reference (IMG_3878.jpeg)')
    build(parser.parse_args().photo)
