"""Bake rest and flexed tangent-space detail onto the playing rig's own UVs."""
import argparse
import io
import json
import struct
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageOps
from scipy.ndimage import distance_transform_edt, gaussian_filter, map_coordinates
from scipy.spatial import cKDTree

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / 'hand-solver'))
from rig import read_glb

OUT = HERE / 'hand-workshop/blender-v8'
MODEL = OUT / 'hands-v8.glb'


def unit(a):
    return a / np.maximum(np.linalg.norm(a, axis=-1, keepdims=True), 1e-10)


def smooth(x):
    t = np.clip(x, 0, 1)
    return t*t*(3-2*t)


def skin_grain(point, side):
    # Irregular skin furrows and broad pigment variation in bind space, continuous across UV seams.
    rng = np.random.default_rng(1807 if side=='L' else 1808)
    plane = point[:,[0,2]].T
    noise = rng.normal(size=(96,96)).astype('f')
    def field(period, offset):
        return map_coordinates(noise,plane/period+offset,order=1,mode='grid-wrap')
    pigment = .60*field(.006,12) + .40*field(.0021,28)
    uv = plane.T / [.00135,.00085]
    uv[:,0] += .55*field(.0032,30)
    uv[:,1] += .6*field(.0041,4)
    lo, hi = np.floor(uv.min(0)).astype(int)-2, np.ceil(uv.max(0)).astype(int)+2
    centers = np.mgrid[lo[0]:hi[0],lo[1]:hi[1]].reshape(2,-1).T
    tree = cKDTree(centers+rng.uniform(-.44,.44,centers.shape))
    near = tree.query(uv,k=2)[0]
    groove = np.exp(-((near[:,1]-near[:,0])/.18)**2)
    return groove, np.clip(pigment, -2, 2)


SAMPLES = OUT / 'joint-relief-samples.png'
PALM = OUT / 'palm-relief-sample.png'
BACK = OUT / 'back-relief-sample.png'
TILE = 128


def extract_folds(left_photo, right_photo):
    """One row per finger joint and hand. Keep local luminance detail only."""
    # PIP, DIP and half-width in fractions of the upright photo. Thumb supplies its IP only.
    landmarks = (
        [((.810,.512),(.862,.436),.020), ((.645,.292),(.672,.194),.036),
         ((.456,.270),(.456,.156),.039), ((.326,.306),(.321,.199),.035),
         ((.152,.396),(.125,.337),.026)],
        [None, ((.251,.305),(.244,.218),.032), ((.472,.267),(.494,.161),.034),
         ((.629,.308),(.655,.203),.032), ((.771,.396),(.800,.331),.023)]
    )
    patches = np.full((4*TILE,5*TILE),128,np.uint8)
    down, right = (np.indices((TILE,TILE))+.5)/TILE*2-1
    for side, path in enumerate((left_photo,right_photo)):
        lum = np.asarray(ImageOps.exif_transpose(Image.open(path)).convert('L'),dtype=np.float32)
        size = np.array(lum.shape[::-1])
        for digit, marks in enumerate(landmarks[side]):
            if marks is None:
                # The right thumb is cropped out of the reference.
                patches[2*TILE:3*TILE, :TILE] = patches[:TILE,:TILE][:,::-1]
                continue
            a,b,half = marks
            a,b = np.array(a)*size,np.array(b)*size
            forward = unit(b-a)
            lateral = np.array([-forward[1],forward[0]])
            for j, center in enumerate((a,b) if digit else (a,)):
                offset = right[...,None]*lateral - down[...,None]*forward*(.73 if j==0 else .57)
                xy = center + offset*(half*size[0])
                sample = np.log1p(map_coordinates(lum,[xy[:,:,1],xy[:,:,0]],order=1))
                relief = gaussian_filter(sample,.7)-gaussian_filter(sample,8)
                assert np.std(relief) > .004, (side,digit,j)
                row = (side*2+j)*TILE
                patches[row:row+TILE,digit*TILE:(digit+1)*TILE] = np.clip(128+relief*760,0,255).round()
    Image.fromarray(patches).save(SAMPLES)


def extract_skin(path, output, corners):
    # Sample only the skin between the wrist and knuckle row, along the hand's own axes.
    im = ImageOps.exif_transpose(Image.open(path)).convert('L')
    im.thumbnail((1680,2240))
    u,v = (np.indices((512,512),dtype='f')[::-1]+.5)/512
    a,b,c,d = np.array(corners)
    distal = a + u[...,None]*(b-a)
    proximal = c + u[...,None]*(d-c)
    xy = ((1-v[...,None])*distal+v[...,None]*proximal)*[im.width/420,im.height/560]
    light = np.log1p(map_coordinates(np.asarray(im,dtype='f'),[xy[:,:,1],xy[:,:,0]],order=1))
    relief = gaussian_filter(light,.85)-gaussian_filter(light,15)
    assert .003 < relief.std() < .12
    Image.fromarray(np.clip(128+relief*900,0,255).round().astype('uint8')).save(output)


def heights(p, normal, bones, prefix, thumb_dorsal, samples):
    """Heights in metres. Finger-local frames keep folds across rather than along each digit."""
    neutral = np.zeros(len(p), np.float32)
    flex = np.zeros_like(neutral)
    coverage = np.zeros_like(neutral)
    folds = np.zeros_like(neutral)
    sign = 1 if '_R_' in prefix else -1
    x, y = sign*p[:,0], -p[:,2]
    dorsal = smooth((p[:,1]+.003)/.014)*smooth((normal[:,1]-.12)/.68)
    for digit, finger in enumerate(('Thumb', 'Index', 'Middle', 'Ring', 'Little')):
        joints = ('MCP','IP') if digit == 0 else ('MCP','PIP','DIP')
        chain = [bones[prefix+finger+'_'+name] for name in joints]
        if digit:
            cx,cy = sign*chain[0][0], -chain[0][2]
            u = np.clip((y-.008)/(cy-.008),0,1)
            line = .103+(cx-.103)*(.30+.70*u)+.0015*np.sin(np.pi*u)
            ridge = dorsal*np.exp(-((x-line)/.0035)**2-((y-.054)/.034)**4)
            # Soften the narrow ridge sculpted into the v8 mesh. Restore some relief at full spread.
            neutral -= .00075*ridge
            flex += .00049*ridge
        for j, center in enumerate(chain):
            forward = unit(chain[min(j+1,len(chain)-1)] - chain[max(0,j-1)])
            radial = unit(np.cross(forward, [0.,1.,0.]))
            if not digit:
                # Dorsal thumb turns radially in the v8 bind pose.
                radial = unit(np.cross(forward, thumb_dorsal))
            up = unit(np.cross(radial, forward))
            across, along = (p-center) @ radial, (p-center) @ forward
            width = (.0086,.0065,.005)[j] * (.83 if digit==4 else 1)
            v = across/width
            gate = np.exp(-((p-center) @ up/.018)**4)*smooth((normal @ up-.22)/.56)
            crown = np.exp(-v**2-(along/(.006 if j==0 else .0042))**2)
            neutral += gate * (.00022 if j==0 else .00018) * crown
            if j==0 and digit:
                flex += .00050*gate*crown
            replace = smooth((normal @ up+.18)/.6)*np.exp(-(v/1.6)**4-(along/(width*1.05))**4)
            coverage = np.maximum(coverage,replace)
            if j==0:
                continue
            row = j-1
            depth = along/(width*(.73 if row==0 else .57))
            mask = gate*smooth((1-abs(v))/.31)*smooth((1-abs(depth))/.34)
            active = mask>.001
            stamp = gaussian_filter(samples[row*TILE:(row+1)*TILE,digit*TILE:(digit+1)*TILE],1.35)
            pixels = (np.vstack((-depth[active],v[active]))+1)*.5*(TILE-1)
            fold = mask[active]*map_coordinates(stamp,pixels,order=1,mode='nearest')
            amplitude = .000105 if j==1 and digit else .000065
            neutral[active] += amplitude*fold
            # On the curled reference hand the dorsal skin stretches over the joint.
            flex[active] -= amplitude*.68*fold
            coverage = np.maximum(coverage,mask)
            folds[active] += (.020 if j==1 and digit else .012)*fold
    u = (.143-x)/.071
    depth = (.081+.014*u-y)/.078
    palm_mask = (smooth(-normal[:,1]/.66)*smooth(u/.14)*smooth((1-u)/.14)
                 *smooth(depth/.12)*smooth((1-depth)/.16))
    def sample_skin(path, depth, lateral):
        sample = (np.asarray(Image.open(path),dtype='f')-128)/128
        return map_coordinates(sample,[depth*(sample.shape[0]-1),lateral*(sample.shape[1]-1)],order=1,mode='nearest')
    palm_detail = sample_skin(PALM,depth,u)
    neutral += .00014*palm_detail*palm_mask
    folds += .027*palm_detail*palm_mask
    back_depth = (.091+.014*u-y)/.11
    back_mask = (smooth((normal[:,1]-.05)/.66)*smooth((u+.31)/.28)*smooth((1.33-u)/.28)
                 *smooth((back_depth+.04)/.18)*smooth((1.05-back_depth)/.26))
    back_detail = sample_skin(BACK,(back_depth+.04)/1.09,(u+.31)/1.64)
    neutral += .000070*back_mask*back_detail
    return neutral, flex, coverage, folds, palm_mask, back_mask, back_detail


def bake(doc, accessor, skin, binary):
    side = doc['nodes'][skin['joints'][0]]['name'].split('_')[1]
    prefix = 'Piano_'+side+'_'
    inverse = accessor(skin['inverseBindMatrices']).reshape(-1,4,4).transpose(0,2,1)
    bind = np.linalg.inv(inverse)
    names = [doc['nodes'][i]['name'] for i in skin['joints']]
    bones = dict(zip(names, bind[:,:3,3]))
    thumb_dorsal = bind[names.index(prefix+'Thumb_IP'),:3,2]
    mesh = next(n for n in doc['nodes'] if n['name']=='Blender_'+side+'_Hand')
    prim = doc['meshes'][mesh['mesh']]['primitives'][0]
    attr = prim['attributes']
    tri = accessor(prim['indices']).reshape(-1,3)
    pos, normals, uv = (accessor(attr[key])[tri] for key in ('POSITION','NORMAL','TEXCOORD_0'))
    material = doc['materials'][prim['material']]
    def embedded(index):
        image = doc['images'][doc['textures'][index]['source']]
        view = doc['bufferViews'][image['bufferView']]
        start = view.get('byteOffset',0)
        return Image.open(io.BytesIO(binary[start:start+view['byteLength']])).convert('RGB')
    source = embedded(material['normalTexture']['index'])
    w,h = source.size
    # Rasterize a face index, then interpolate rest position and normal at each covered texel.
    face_map = Image.new('I',(w,h),-1)
    draw = ImageDraw.Draw(face_map)
    pixel = uv*np.array([w,h])-.5
    for i, corners in enumerate(pixel):
        draw.polygon([tuple(pt) for pt in corners],fill=i)
    index = np.asarray(face_map)
    y,x = np.nonzero(index>=0)
    f = index[y,x]
    bounds = pixel[:,1:] - pixel[:,:1]
    a,b = bounds[:,0], bounds[:,1]
    det = a[:,0]*b[:,1] - a[:,1]*b[:,0]
    valid = abs(det[f]) > .01
    y,x,f = y[valid],x[valid],f[valid]
    delta = np.column_stack((x,y))-pixel[f,0]
    u = np.clip((delta[:,0]*b[f,1]-delta[:,1]*b[f,0])/det[f],0,1)
    v = np.clip((a[f,0]*delta[:,1]-a[f,1]*delta[:,0])/det[f],0,1-u)
    weights = np.column_stack((1-u-v,u,v)).astype('f')
    point = np.einsum('ij,ijk->ik',weights,pos[f])
    normal = unit(np.einsum('ij,ijk->ik',weights,normals[f]))
    samples = (np.asarray(Image.open(SAMPLES),np.float32)-128)/128
    assert samples.shape == (4*TILE,5*TILE)
    if side == 'R':
        samples = samples[2*TILE:]
    rest,bent,coverage,folds,palm,back,back_detail = heights(point,normal,bones,prefix,thumb_dorsal,samples)
    cover = np.zeros((h,w),bool)
    cover[y,x] = True
    nearest = distance_transform_edt(~cover, return_distances=False, return_indices=True)
    # Preserve local detail in the existing skin photograph, limited to dorsal skin.
    albedo = Image.open(OUT/f'skin-{side.lower()}-color.png').convert('RGB')
    color = np.asarray(albedo.convert('L'),np.float32)/255
    occupied = (color > .08).astype(np.float32)
    def local_color(radius):
        return color - gaussian_filter(color*occupied,radius)/np.maximum(gaussian_filter(occupied,radius),1e-5)
    photo = local_color(2.2)
    roughness = np.asarray(embedded(material['pbrMetallicRoughness']['metallicRoughnessTexture']['index']))[y,x,1]/255
    gate = smooth((normal[:,1]-.10)/.65)*smooth((roughness-.32)/.18)*smooth((.035-point[:,2])/.04)
    groove,pigment = skin_grain(point,side)
    photo = gate*(1-.88*coverage)*(np.clip(photo[y,x],-.08,.08)*.00055 - .000018*groove)
    local = np.clip(local_color(8)[y,x],-.055,.055)
    shading = gate*((.40-1.25*coverage)*local - .004*groove + .006*pigment) + folds - .78*palm*local
    rgb = np.asarray(albedo).copy()
    correction = np.zeros((h,w),np.float32)
    correction[y,x] = shading
    def padded(values):
        layer = np.zeros((h,w),np.float32)
        layer[y,x] = values
        return layer[tuple(nearest)][:,:,None]
    color_out = rgb + correction[tuple(nearest)][:,:,None]*[255,223,193]
    # The old diffuse bake has visible face boundaries over the knuckles.
    # Relight the sampled skin tone and local grain continuously in bind space.
    base_tone = np.median(rgb[y[back>.9],x[back>.9]],axis=0)
    back_color = base_tone*(1+padded(.11*back_detail+.012*pigment-.006*groove))
    color_out += padded(.97*back)*(back_color-color_out)
    nail = smooth((.50-roughness)/.19)*smooth((.008-point[:,2])/.055)
    color_out += padded(nail)*[10,-2,12] + padded(palm)*[6,5,5]
    rgb = np.clip(color_out,0,255).round().astype(np.uint8)
    Image.fromarray(rgb).save(OUT/f'skin-{side.lower()}-dorsal-color.png')
    dp = pos[:,1:] - pos[:,:1]
    scale = np.where(abs(det)>.01,det,1)[:,None]
    dx = (dp[:,0]*b[:,1,None]-dp[:,1]*a[:,1,None])/scale
    dy = (dp[:,1]*a[:,0,None]-dp[:,0]*b[:,0,None])/scale
    tangent = unit(dx[f] - normal*np.sum(dx[f]*normal,axis=1)[:,None])
    bitangent = unit(np.cross(normal,tangent)) * np.sign(np.sum(np.cross(dx[f],dy[f])*normal,axis=1))[:,None]
    for label, base, values in [('rest',source,rest), ('flex',Image.open(OUT/f'skin-{side.lower()}-wrinkle-normal.png'),rest+bent)]:
        field = np.zeros((h,w),np.float32)
        field[y,x] = values + photo
        field = field[tuple(nearest)]
        dv,du = np.gradient(field)
        sx = du[y,x]/np.maximum(np.sum(dx[f]*tangent,axis=1),1e-7)
        sy = (dv[y,x]-np.sum(dy[f]*tangent,axis=1)*sx)/np.maximum(np.sum(dy[f]*bitangent,axis=1),1e-7)
        rgb = np.asarray(base.convert('RGB')).copy()
        n = rgb[y,x].astype(np.float32)/127.5-1.
        retained = 1-np.maximum(.92*coverage,.82*palm)
        slopes = retained[:,None]*n[:,:2]/np.maximum(n[:,2:],.25)-np.clip(np.column_stack((sx,sy)),-.6,.6)
        detail = unit(np.column_stack((slopes,np.ones(len(y)))))
        assert np.isfinite(detail).all() and detail[:,2].min() > .3
        rgb[y,x] = np.round((detail+1)*127.5).astype(np.uint8)
        # Extend island borders for bilinear sampling and distant mip levels.
        rgb = rgb[tuple(nearest)]
        dst = OUT/f'skin-{side.lower()}-dorsal-{label}.png'
        Image.fromarray(rgb).save(dst)
        print(dst.name, len(f), flush=True)


def export_model(doc, binary):
    replacements = {}
    for node in doc['nodes']:
        if node['name'] not in ('Blender_L_Hand','Blender_R_Hand'):
            continue
        side = node['name'].split('_')[1].lower()
        material = doc['materials'][doc['meshes'][node['mesh']]['primitives'][0]['material']]
        pbr = material['pbrMetallicRoughness']
        pbr['baseColorFactor'] = [.84,.82,.84,1]
        for texture,kind in ((pbr['baseColorTexture'],'color'),(material['normalTexture'],'rest')):
            image = doc['images'][doc['textures'][texture['index']]['source']]
            image['name'] = f'skin-{side}-dorsal-{kind}'
            replacements[image['bufferView']] = (OUT/(image['name']+'.png')).read_bytes()
    assert len(replacements)==4
    data = bytearray()
    for i,view in enumerate(doc['bufferViews']):
        start = view.get('byteOffset',0)
        chunk = replacements.get(i,binary[start:start+view['byteLength']])
        data.extend(bytes(-len(data)%4))
        view.update(byteOffset=len(data),byteLength=len(chunk))
        data.extend(chunk)
    doc['buffers'][0]['byteLength'] = len(data)
    data.extend(bytes(-len(data)%4))
    header = json.dumps(doc,separators=(',',':')).encode()
    header += b' '*(-len(header)%4)
    dest = OUT/'hands-v8-photo.glb'
    tmp = dest.with_suffix('.tmp')
    tmp.write_bytes(struct.pack('<4sIII4s',b'glTF',2,28+len(header)+len(data),len(header),b'JSON')
                    +header+struct.pack('<I4s',len(data),b'BIN\0')+data)
    tmp.replace(dest)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--photos', nargs=2, metavar=('LEFT','RIGHT'), type=Path,
                        help='refresh the de-lit joint atlas from upright hand photographs')
    parser.add_argument('--palm',type=Path,help='refresh the palmar relief tile from IMG_3879')
    parser.add_argument('--back',type=Path,help='refresh the dorsal relief tile from IMG_3875')
    args = parser.parse_args()
    if args.photos:
        extract_folds(*args.photos)
    if args.palm:
        extract_skin(args.palm,PALM,[(74,336),(224,296),(101,495),(258,496)])
    if args.back:
        extract_skin(args.back,BACK,[(300,271),(100,225),(295,475),(120,480)])
    doc, accessor = read_glb(MODEL)
    raw = MODEL.read_bytes()
    binary = raw[28+struct.unpack_from('<I',raw,12)[0]:]
    for skin in doc['skins']:
        bake(doc, accessor, skin, binary)
    export_model(doc,binary)
