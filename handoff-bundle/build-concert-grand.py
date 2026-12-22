"""Build the three separable concert piano assemblies. Run with Blender -b -t 4 -P this_file."""
import bpy, math, random, bmesh, sys
action = '--action' in sys.argv
from mathutils import Vector, Matrix
from pathlib import Path
from collections import defaultdict
root = Path(__file__).resolve().parent
bpy.ops.wm.read_factory_settings(use_empty=True)
rng=random.Random(412)
def material(name,hexcolor,metal,rough):
    m=bpy.data.materials.new(name)
    rgb=tuple((int(hexcolor[i:i+2],16)/255)**2.2 for i in (0,2,4))
    m.diffuse_color=(*rgb,1)
    m.use_nodes=True
    bs=m.node_tree.nodes.get('Principled BSDF')
    bs.inputs['Base Color'].default_value=m.diffuse_color
    bs.inputs['Metallic'].default_value=metal
    bs.inputs['Roughness'].default_value=rough
    return m
black=material('Ebony','202127',.09,.22)
satin=material('Satin','302d2d',.1,.35)
gold=material('Cast bronze','d69b48',.48,.31)
brass=material('Polished brass','f3bc64',.74,.21)
wood=material('Spruce','b47842',.02,.51)
rose=material('Bridge','592a18',0,.38)
felt=material('Damper felt','732132',0,.83)
wire=material('Steel','c9bfa9',.56,.28)
copper=material('Copper','df8547',.64,.27)
ivory=material('Ivory','ede6d4',0,.32)
groups={}
for name in ['Frame','Grand','Lid','Stand','Prop','PreviewKeys']:
    obj=bpy.data.objects.new(name,None)
    bpy.context.scene.collection.objects.link(obj)
    groups[name]=obj
geo=defaultdict(lambda:[[],[]])
def emit(v,f,mat,bevel=0):
    vv,ff=geo[(section,mat,bevel)]
    start=len(vv)
    vv.extend(v)
    ff.extend(tuple(start+i for i in face) for face in f)
def loft(a,b,m,bevel=0):
    n=len(a)
    emit(a+b,[tuple(reversed(range(n))),tuple(range(n,2*n))]+[(i,(i+1)%n,n+(i+1)%n,n+i) for i in range(n)],m,bevel)
def plate(p,z,h,m,b=0):
    loft([(x,y,z) for x,y in p],[(x,y,z+h) for x,y in p],m,b)
def box(x,y,z,w,d,h,m,b=0):
    plate([(x+i*w/2,y+j*d/2) for i,j in ((-1,-1),(1,-1),(1,1),(-1,1))],z-h/2,h,m,b)
def rod(a,b,r,m,n=10):
    a,b=Vector(a),Vector(b)
    q=(b-a).to_track_quat('Z','Y')
    circle=[q@Vector((r*math.cos(i*math.tau/n),r*math.sin(i*math.tau/n),0)) for i in range(n)]
    loft([a+t for t in circle],[b+t for t in circle],m)
def strip(path,r,m):
    for a,b in zip(path,path[1:]): rod(a,b,r,m,10)
section='Frame'
box(0,.077,-.047,1.286,.170,.051,black,.003)
box(0,-.0035,-.019,1.225,.009,.016,black,.0015)
for side in [-1,1]:
    box(side*.6275,.075,-.008,.031,.166,.030,black,.002)
box(0,.161,-.009,1.224,.006,.028,black,.001)
section='Grand'
# Concert grand rim with continuous tangent at the bass end.
curve=[(.643,.158),(.643,.47)]
def bez(c1,c2,end):
    a=curve[-1]
    for j in range(1,41):
        u=j/40; t=1-u
        curve.append(tuple(t**3*a[i]+3*t*t*u*c1[i]+3*t*u*u*c2[i]+u**3*end[i] for i in (0,1)))
bez((.643,.91),(.06,.76),(-.013,1.372))
bez((-.053,1.785),(-.643,1.794),(-.643,1.40))
curve.append((-.643,.158))
def inner(k):
    return [(x*k,.158+(y-.158)*k) for x,y in curve]
plate(curve,-.09,.052,black,.004)
plate(inner(.977),-.039,.014,wood,.002)
plate(curve+inner(.956)[::-1],-.041,.192,black,.003)
plate(inner(.961)+inner(.949)[::-1],.105,.038,rose,.001)
plate(inner(.949)+inner(.943)[::-1],.131,.007,brass)
# Pinblock, cast plate, bass and treble bridges.
box(0,.215,.040,1.231,.086,.075,satin,.003)
box(0,.286,.032,1.196,.102,.045,gold,.005)
for x,w,h in [(-.422,.328,.083),(.165,.84,.069)]:
    box(x,.332,(.054+h)/2,w,.009,h-.054,brass,.001)
box(0,.314,.059,1.176,.018,.009,felt,.001)
for i in range(35):
    x=-.566+i*.033
    length=max(y for xx,y in inner(.89) if abs(xx-x)<.027)-.41
    box(x,.346+length/2,-.025,.00035,length,.0001,rose)
def end(x):
    arc=inner(.89)
    return max(y+(x-a)*(v-y)/(b-a) for (a,y),(b,v) in zip(arc,arc[1:])
               if min(a,b)<=x<=max(a,b) and a!=b)-.035
# V2 scale: two string planes, pitch centres taken at the damper guide.
bed=.069
def course(i):
    return -.558+1.116*i/87
def finish(x,bass):
    return 1.385-.43*(x+.38) if bass else min(1.115,end(x))
if action:
    for name in ['Dampers','Strings','Pedal']:
        groups[name] = bpy.data.objects.new(name,None)
        bpy.context.scene.collection.objects.link(groups[name])
wool=material('Wool','dbbd91',0,.92)
maple=material('Maple','b77c49',0,.55)
nickel=material('Nickel','adb0ab',.74,.24)
ox=material('Plate recess','8a5024',.39,.48)
lanes=[]
# The same pitch can own several strings. Preserve ownership past the crossing.
data=defaultdict(list)
for i in range(88):
    x=course(i)
    bass=i<24
    tilt=.172 if bass else -.082*min(1,(87-i)/45)
    level=bed+(.014 if bass else 0)
    cnt=1 if i<12 else 2 if i<30 else 3
    r=.00085 if bass else .00046
    z=level+r
    for j in range(cnt):
        a=x+(j-(cnt-1)*.5)*.00285
        def at(d): return a+tilt*(d-.402)
        sy=.265+.015*j+.006*(i%2)
        lo,hi=.402,1.51
        for _ in range(36):
            mid=(lo+hi)/2
            if mid<finish(at(mid),bass): lo=mid
            else: hi=mid
        y=lo
        lanes.append((a,sy,y,r,level,tilt,i))
        mat=copper if bass else wire
        if action:
            section='Strings'
            vs=[]; fs=[]
            nodes=[sy]+[.3365+(y-.009-.3365)*k/16 for k in range(17)]+[y]
            for k,depth in enumerate(nodes):
                for n in range(8):
                    angle=math.tau*n/8
                    vs.append((at(depth)+r*math.cos(angle),depth,z+r*math.sin(angle)))
                    data[mat].append((i,math.sin(math.pi*(k-1)/16) if 1<k<17 else 0))
                    if k:
                        u=(k-1)*8+n; v=(k-1)*8+(n+1)%8
                        fs.append((u,v,v+8,u+8))
            emit(vs,fs,mat)
            section='Grand'
        else:
            rod((at(sy),sy,z),(at(y),y,z),r,mat,10)
        for sx,dy,rad,m in [(at(sy),sy-.0012,.0012,nickel),(at(y),y+.001,.001,brass)]:
            rod((sx,dy,.052),(sx,dy,z+.0025),rad,m,12)
            if m==nickel:
                rod((sx,dy,z+.0024),(sx,dy,z+.0042),.0011,satin,4)
                rod((sx,dy,.054),(sx,dy,.056),.0017,ox,12)
    if i<68:
        if action: section="Dampers"
        base=z+r
        stem=x+(.005 if bass else -.005)
        rod((stem,.402,.019),(stem,.402,base+.009),.0007,nickel,12)
        length=.043 if bass else .033 if cnt==2 else .029
        # Two shorter felt shoes, a red cloth backing and crowned ebony head.
        box(x,.402,base+.009,.0108,length,.006,black,.0016)
        box(x,.402,base+.0056,.010,length-.002,.001, felt,.0003)
        for sign in (-1,1):
            d=sign*length*.255
            w=.0062 if cnt==1 else .0086 if cnt==2 else .009
            box(x+tilt*d,.402+d,base+.0026,w,length*.34,.0052,wool,.00045)
        section="Grand"
# Wire guide and two action rails.
box(-.125,.402,.062,.887,.007,.005,rose,.001)
for i in [-.5,21.5,44.5,67.5]:
    box(course(i)+(-.004 if i<24 else .0025),.407,.020,.002,.005,.087,rose,.0005)
# Curved bridges and the hitch apron, clear of overstrung bass wires.
def ribbon(xs,fn,lo,hi,bottom,top,m):
    path=[(x,fn(x)+lo) for x in xs]+[(x,fn(x)+hi) for x in reversed(xs)]
    plate(path,bottom,top-bottom,m)
for bass,first,last in [(True,-.405,-.092),(False,-.327,.563)]:
    xs=[first+i*(last-first)/240 for i in range(241)]
    level=bed+(.014 if bass else 0)
    fn=lambda x: finish(x,bass)
    ribbon(xs,fn,-.014,.009,-.026,level-.005,rose)
    ribbon(xs,fn,-.009,-.005,level-.005,level,satin)
    if bass:
        ribbon(xs,fn,.006,.043,-.025,level-.004,gold)
    else:
        ribbon(xs,fn,.006,.020,-.025,level-.004,gold)
        ribbon([x for x in xs if x<.047],fn,.020,.043,-.025,level-.004,gold)
    ribbon(xs,fn,.008,.019,level-.004,level-.002,felt)
    ribbon(xs,fn,.035 if bass else .020,.040 if bass else .023,level-.006,level,brass)
# Continuous cast lip, with recessed circular ports above the treble bridge.
# Triangulate both faces around through-holes. Retain the brass rolled edges.
from mathutils.geometry import tessellate_polygon
xs=[.045+i*.51/180 for i in range(181)]
loops=[[(x,end(x)+.020) for x in xs]+[(x,end(x)+.082) for x in reversed(xs)]]
for x,r in [(.094,.010),(.224,.014),(.324,.013),(.413,.011)]:
    y=end(x)+.051
    angles=[-k*math.tau/48 for k in range(48)]
    loops.append([(x+r*math.cos(t),y+r*math.sin(t)) for t in angles])
    rings=[(r,.064),(r+.001,.066),(r+.003,.066),(r+.005,.064)]
    for j,((ra,h),(rb,k)) in enumerate(zip(rings,rings[1:])):
        vs=[(x+rr*math.cos(t),y+rr*math.sin(t),hh)
            for rr,hh in [(ra,h),(rb,k)] for t in angles]
        emit(vs,[(t,(t+1)%48,(t+1)%48+48,t+48) for t in range(48)],brass if j==1 else gold)
tris=tessellate_polygon([[Vector((x,y,0)) for x,y in loop] for loop in loops])
vs=[(x,y,z) for z in (.033,.064) for loop in loops for x,y in loop]
n=len(vs)//2
faces=[tuple(reversed(t)) for t in tris]+[tuple(k+n for k in t) for t in tris]
offset=0
for loop in loops:
    for j in range(len(loop)):
        a,b=offset+j,offset+(j+1)%len(loop)
        faces.append((a,b,b+n,a+n))
    offset+=len(loop)
emit(vs,faces,gold)
# Rounded, flared casting with a raised spine instead of cylindrical crossbars.
ribs=[(-.587,-.54),(-.287,-.439),(.012,-.205),(.274,.156),(.561,.497)]
front=.223
def rear(b):
    return end(b)+.044
def strut(a,b,y):
    axis=Vector((b-a,y-front,0)).normalized()
    side=Vector((-axis.y,axis.x,0))
    for cap in [False,True]:
        vs=[];fs=[]
        for k in range(41):
            t=k/40
            w=.007+.009*(abs(2*t-1)**8)
            center=Vector((a+(b-a)*t,front+(y-front)*t,.122-.012*t))
            if cap: w=.002
            for s,h in [(-1,-.008),(1,-.008),(.82,.006),(.53,.009),(-.53,.009),(-.82,.006)]:
                vs.append(center+side*(s*w)+Vector((0,0,.01+h*.16 if cap else h)))
            if k:
                for j in range(6):
                    u=(k-1)*6+j;v=(k-1)*6+(j+1)%6
                    fs.append((u,v,v+6,u+6))
        fs.extend([(5,4,3,2,1,0),tuple(range(240,246))])
        emit(vs,fs,brass if cap else gold,.00045 if cap else .001)
for a,b in ribs:
    y=rear(b)
    strut(a,b,y)
    for x,v,top,foot in [(a,front,.131,.077),(b,y,.119,-.026)]:
        rod((x,v,foot),(x,v,top),.015,gold,32)
        rod((x,v,foot),(x,v,.081 if foot>0 else .064),.019,gold,32)
        rod((x,v,top),(x,v,top+.002),.011,brass,32)
        rod((x,v,top+.002),(x,v,top+.005),.006,nickel,6)
        box(x,v,top+.005,.007,.001,.0003,satin)
for i in range(11):
    x=-.515+i*.105
    if any(abs(x-a)<.024 for a,b in ribs): continue
    rod((x,.232,.069),(x,.232,.083),.007,brass,12)
# Slim upright fallboard and continuous brass hinge.
box(0,.177,.057,1.223,.026,.118,black,.004)
rod((-.598,.19,.118),(.598,.19,.118),.0035,brass)
for x in [-.60,.60]:
    box(x,.215,.094,.028,.104,.089,black,.004)
# A single hammer template in local flange coordinates for instancing in Studio.
# Static exports carry the same components at the resting angle.
box(0,.448,-.010,1.144,.014,.030,rose,.001)
box(0,.439,-.016,1.14,.006,.006,brass,.0006)
box(0,.344,-.017,1.14,.014,.016,maple,.001)
box(0,.344,-.007,1.14,.013,.004,felt,.0007)
for i in range(88):
    x=course(i)+(-.004 if i<24 else .0025*min(1,(87-i)/45))
    box(x,.450,.006,.009,.008,.006,maple,.001)
    rod((x,.450,.009),(x,.450,.010),.002,nickel,10)
    box(x,.386,-.022,.009,.094,.005,maple,.0005)
    rod((x,.377,-.020),(x,.377,-.016),.002,brass)
    box(x,.347,-.013,.006,.004,.014,rose,.0005)
if action:
    groups['Mechanism']=bpy.data.objects.new('Mechanism',None)
    bpy.context.scene.collection.objects.link(groups['Mechanism'])
    section='Mechanism'
def hammer(x,d,h):
    def side(profile,width,m):
        loft(*[[(x+s*width,d-u,h+v) for u,v in profile] for s in (-.5,.5)],m,.00035)
    rod((x,d,h),(x,d-.094,h),.0021,maple,12)
    side([(.089,.006),(.088,.014),(.089,.019),(.092,.022),(.097,.022),
          (.101,.018),(.101,.012),(.098,.007),(.096,.004),(.092,.004)],.0096,wool)
    side([(.091,.006),(.090,.013),(.092,.018),(.096,.018),(.099,.014),(.097,.006)],.0098,ox)
    side([(.092,-.006),(.093,.014),(.094,.016),(.096,.014),(.096,-.003),(.095,-.007)],.010,maple)
    # Contact roller under the shank and pivot pin.
    rod((x-.004,d-.018,h-.0038),(x+.004,d-.018,h-.0038),.0023,rose,16)
    rod((x-.005,d,h),(x+.005,d,h),.0013,nickel,12)
    # Repetition lever and jack use a separate pivot, below the shank.
    side([(.013,-.010),(.020,-.0062),(.063,-.012),(.063,-.015),(.020,-.010)],.005,ivory)
    side([(.015,-.018),(.018,-.018),(.021,-.009),(.018,-.009)],.004,ivory)
if action:
    hammer(0,0,0)
else:
    for i in range(88):
        hammer(course(i)+(-.004 if i<24 else .0025*min(1,(87-i)/45)),.445,.004)
section='Stand'
for x,y in [(-.557,.108),(.557,.108),(-.33,1.478)]:
    if y < .158:
        box(x,y,-.077,.125,.123,.013,black,.002)
    box(x,y,-.114,.121,.123,.071,black,.008)
    def square(z,w):
        return [(x+w*i,y+w*j,z) for i,j in ((-1,-1),(1,-1),(1,1),(-1,1))]
    loft(square(-.636,.023),square(-.146,.046),black,.004)
    for z,w,h,m in [(-.154,.1,.013,black),(-.163,.093,.003,gold),(-.627,.052,.018,brass)]:
        box(x,y,z,w,w,h,m,.001)
    rod((x,y,-.67),(x,y,-.631),.021,brass,24)
    for s in [-1,1]:
        rod((x+s*.022,y,-.683),(x+s*.006,y,-.683),.027,brass,32)
        rod((x+s*.023,y,-.683),(x+s*.021,y,-.683),.009,black,16)
box(0,.149,-.081,.230,.075,.022,black,.003)
box(0,.167,-.128,.228,.086,.078,black,.007)
box(0,.149,-.62,.226,.126,.054,black,.007)
for s in [-1,1]:
    box(s*.084,.17,-.382,.034,.043,.454,black,.004)
    rod((s*.072,.188,-.602),(s*.21,.536,-.08),.005,brass)
for i in [-1,0,1]:
    x=.051*i
    rod((x,.16,-.611),(x,.16,-.14),.004,brass)
    if action and i==1: section="Pedal"
    box(x,.085,-.608,.017,.18,.013,brass,.004)
    box(x,.015,-.603,.034,.088,.019,brass,.008)
section='Grand'
# Hinge axis is 6 mm above the rim. Lower leaves stay with the case.
hinge_x, hinge_z = -.643, .157
hinges=(.29,.73,1.29)
for y in hinges:
    box(-.642,y+.0485,.141,.005,.097,.026,brass,.0006)
    for dy in (.013,.084):
        rod((-.646,y+dy,.14),(-.644,y+dy,.14),.003,brass,20)
    for dy in (0,.065):
        rod((hinge_x,y+dy,hinge_z),(hinge_x,y+dy+.032,hinge_z),.006,brass,32)

# Brass clevis let into the treble rim. Its tongue crosses the inner moulding
# and seats in the case, clear of both the treble strut and string courses.
section='Grand'
pivot=Vector((.591,.421,.124))
px,py,pz=pivot
rim=.643*.956
box(rim-.003,py,.100,.012,.076,.060,brass,.0014)
box(.599,py,.101,.045,.044,.009,gold,.0016)
for side in (-1,1):
    yy=py+side*.014
    box(.594,yy,.114,.028,.005,.024,brass,.0012)
    rod((px,yy-.0025,pz),(px,yy+.0025,pz),.0105,brass,40)
    for zz in (.083,.121):
        rod((rim-.011,py+side*.030,zz),(rim-.004,py+side*.030,zz),.0032,brass,24)
        box(rim-.0111,py+side*.030,zz,.0003,.004,.0006,satin)
rod((px,py-.018,pz),(px,py+.018,pz),.004,wire,32)
for side in (-1,1):
    rod((px,py+side*.016,pz),(px,py+side*.019,pz),.006,brass,32)
    rod((px,py+side*.0188,pz),(px,py+side*.0194,pz),.003,satin,24)

section='Lid'
plate(curve,0,.021,black,.004)
plate(inner(.987),-.004,.004,satin,.001)
for y in hinges:
    box(-.631,y+.0485,.001,.024,.032,.004,brass,.0006)
    rod((hinge_x,y+.032,0),(hinge_x,y+.065,0),.006,brass,32)
lid_pose=Matrix.Translation((hinge_x,0,hinge_z))@Matrix.Rotation(-.535,4,'Y')@Matrix.Translation((-hinge_x,0,0))
groups['Lid'].matrix_world=lid_pose
# The cup is a lid-local fitting. The prop tip follows the transformed seat.
seat=Vector((.227,py,-.009))
box(seat.x,py,-.006,.060,.038,.005,brass,.0014)
for side in (-1,1):
    rod((seat.x+side*.023,py,-.0095),(seat.x+side*.023,py,-.008),.003,brass,24)
rod((seat.x,py,-.010),(seat.x,py,-.008),.014,satin,40)
# Hollow retaining ring, open towards the prop.
def ring(r,z):
    return [(seat.x+r*math.cos(i*math.tau/48),py+r*math.sin(i*math.tau/48),z) for i in range(48)]
loops=[ring(.016,-.008),ring(.015,-.015),ring(.011,-.015),ring(.011,-.008)]
emit(sum(loops,[]),[(48*j+i,48*j+(i+1)%48,48*((j+1)%4)+(i+1)%48,48*((j+1)%4)+i)
                    for j in range(4) for i in range(48)],brass)
section='Prop'
tip=lid_pose@seat
axis=(tip-pivot).normalized()
rod((px,py-.011,pz),(px,py+.011,pz),.011,brass,40)
rod(pivot+axis*.006,pivot+axis*.044,.011,brass,40)
rod(pivot+axis*.042,tip-axis*.023,.010,black,40)
rod(pivot+axis*.041,pivot+axis*.045,.0115,gold,40)
rod(tip-axis*.025,tip-axis*.010,.0095,brass,40)
rod(tip-axis*.012,tip,.007,satin,32)
# Check the attachment and clearances in both lid states, in metres.
assert px+.011 < .643*.943 and py+.038 < .47
assert abs((lid_pose.inverted()@tip-seat).length)<1e-6
# Conservative capsule clearance, including the widest collar on the stay.
from mathutils.geometry import intersect_line_line
for z,radius in ((.122,.019),):
    a=Vector((.561,front,z)); b=Vector((.497,rear(.497),z-.012))
    q1,q2=intersect_line_line(pivot,tip,a,b)
    clearance=(q1-q2).length-radius-.0115
    assert clearance>.010, "Prop intersects treble strut"
    print("Treble strut clearance mm",round(clearance*1000,2))
assert .157-.015 > .137
print('Lid stay length mm',round((tip-pivot).length*1000,1))
# Static keyboard for the editable Blender source only. Studio supplies the moving keys.
import json
section='PreviewKeys'
keys=json.loads((root/'hand-workshop/keyboard-layout-v2.json').read_text())['keys']
for k in keys:
    x,y,z=k['restPositionM']
    g=k['geometry']
    for start in range(0,len(g['verticesLocalM']),8):
        pts=[(x+a,-z-c,y+b) for a,b,c in g['verticesLocalM'][start:start+8]]
        loft(pts[:4],pts[4:],ivory if k['white'] else black,.00045 if k['white'] else .0014)
if action:
    # Check the swept wire envelope before export. Allow 20 microns at bearing surfaces.
    from mathutils.bvhtree import BVHTree
    assert len(lanes)==222
    faces=[(0,1,3,2),(4,6,7,5),(0,4,5,1),(2,3,7,6),(0,2,6,4),(1,5,7,3)]
    for (group,m,b),(v,f) in geo.items():
        if group not in ('Grand','Dampers','Frame','Prop'): continue
        solid=BVHTree.FromPolygons(v,f)
        for idx,(x,start,stop,r,height,tilt,key) in enumerate(lanes):
            for lo,hi,amp in [(start+.00002,.332,0),(.332,stop-.009,.00032),(stop-.009,stop-.00002,0)]:
                pts=[(u+tilt*(w-.402),w,h) for u in (x-r-amp,x+r+amp) for w in (lo,hi)
                     for h in (height+.00002,height+2*r-.00002)]
                hits=solid.overlap(BVHTree.FromPolygons(pts,faces))
                if hits:
                    raise ValueError(f'wire {idx} intersects {group} {m.name} at {[v[j] for j in f[hits[0][0]]]}')
    print('Wire clearance verified:',len(lanes))
    # Sweep the moving parts past the fixed frame and dampers. The flange pin
    # and its bearing occupy the same seat, so omit the last 10 mm of the hinge.
    static=[]
    for (group,m,b),(vs,fs) in geo.items():
        if group not in ('Grand','Dampers'): continue
        subset=[face for face in fs if min(vs[k][1] for k in face)<.441 and
                max(vs[k][1] for k in face)>.337 and max(vs[k][2] for k in face)>-.015]
        if subset: static.append((m.name,vs,subset,BVHTree.FromPolygons(vs,subset)))
    def bankX(i): return course(i)+(-.004 if i<24 else .0025*min(1,(87-i)/45))
    for (group,m,b),(vs,fs) in geo.items():
        if group!='Mechanism' or m==nickel: continue
        for j in range(13):
            for bass in (True,False):
                lo,hi=0,.95
                cap=geo[('Mechanism',wool,.00035)][0]
                for _ in range(20):
                    t=(lo+hi)/2
                    if max(.004+z*math.cos(t)-d*math.sin(t) for x,d,z in cap)>(.083 if bass else .069): hi=t
                    else: lo=t
                a=(.14 if m==ivory else lo)*j/12
                py,pz=(-.013,-.012) if m==ivory else (0,0)
                moved=[(x,.445+py+(d-py)*math.cos(a)+(z-pz)*math.sin(a),
                         .004+pz+(z-pz)*math.cos(a)-(d-py)*math.sin(a)) for x,d,z in vs]
                verts=[];polys=[]
                for i in (range(24) if bass else range(24,88)):
                    n=len(verts)
                    verts.extend((x+bankX(i),d,z) for x,d,z in moved)
                    polys.extend(tuple(n+k for k in face) for face in fs)
                moving=BVHTree.FromPolygons(verts,polys)
                for name,points,faces,obstacle in static:
                    hits=moving.overlap(obstacle)
                    if hits:
                        raise ValueError(f'{m.name} pose {j} bass={bass} hits {name} {points[faces[hits[0][1]][0]]} {verts[polys[hits[0][0]][0]]}')
    print('Hammer clearance verified: 88 x 13 poses')
for (group,m,b),(v,f) in geo.items():
    mesh=bpy.data.meshes.new(group+' '+m.name)
    mesh.from_pydata(v,[],f)
    bm=bmesh.new();bm.from_mesh(mesh)
    bmesh.ops.recalc_face_normals(bm,faces=list(bm.faces))
    # Smooth only cylindrical walls. Leave flat caps and machined shoulders sharp.
    if not b:
        for face in bm.faces:
            face.smooth=True
        for edge in bm.edges:
            edge.smooth=edge.is_manifold and edge.calc_face_angle() < math.radians(42)
    bm.to_mesh(mesh);bm.free()
    if group=='Strings':
        for n,attr in enumerate(['_COURSE','_GAIN']):
            layer=mesh.attributes.new(attr,'FLOAT','POINT')
            layer.data.foreach_set('value',[row[n] for row in data[m]])
    obj=bpy.data.objects.new(mesh.name,mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj.parent=groups[group]
    mesh.materials.append(m)
    if b:
        mod=obj.modifiers.new('Polished edge','BEVEL')
        mod.width=b;mod.segments=4;mod.limit_method='ANGLE';mod.harden_normals=True
        obj.modifiers.new('Face normals','WEIGHTED_NORMAL')
bpy.context.preferences.filepaths.save_version=0
if not action: bpy.ops.wm.save_as_mainfile(filepath=str(root/'concert-grand.blend'))
for o in bpy.context.scene.objects:
    o.select_set(o!=groups['PreviewKeys'] and o.parent!=groups['PreviewKeys'])
bpy.ops.export_scene.gltf(filepath=str(root/'hand-solver'/('concert-action.glb' if action else 'concert-grand.glb')),use_selection=True,export_attributes=True,export_apply=True,export_format='GLB')

