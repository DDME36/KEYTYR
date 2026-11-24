import * as THREE from 'three';

const v=(x,y,z)=>new THREE.Vector3(x,y,z);
const satin=(color,metalness,roughness)=>new THREE.MeshPhysicalMaterial({color,metalness,roughness,clearcoat:.55,side:THREE.DoubleSide});

// The soundbox, keyboard cheeks and underside share a single asymmetric grand outline.
export function buildLagoonGrand(layout) {
  const group=new THREE.Group();
  group.name='Lagoon grand';
  const enamel=satin(0x13545c,.29,.25), deep=satin(0x102d39,.27,.30);
  const pearl=satin(0x9cd8cd,.30,.28), brass=satin(0xe2bd7d,.62,.27);
  const outline=new THREE.Shape();
  outline.moveTo(-.651,.002);
  outline.bezierCurveTo(-.67,.044,-.62,.055,-.55,.046);
  outline.bezierCurveTo(-.18,.032,.35,.032,.58,.046);
  outline.bezierCurveTo(.64,.055,.676,.039,.659,-.022);
  outline.bezierCurveTo(.64,-.15,.64,-.25,.56,-.32);
  outline.bezierCurveTo(.47,-.415,.27,-.36,.14,-.51);
  outline.bezierCurveTo(-.03,-.70,-.07,-.92,-.32,-.95);
  outline.bezierCurveTo(-.61,-.985,-.666,-.82,-.662,-.62);
  outline.bezierCurveTo(-.659,-.40,-.646,-.17,-.651,.002);
  const ring=outline.getSpacedPoints(160).slice(0,-1);
  function mesh(g,m) { const o=new THREE.Mesh(g,m);o.castShadow=o.receiveShadow=true;group.add(o);return o; }
  function skin(rows,mat) {
    const pos=[],idx=[];
    for(const [scale,y] of rows) for(const p of ring)pos.push(p.x*scale,y,(p.y+.32)*scale-.32);
    for(let j=1;j<rows.length;j++)for(let i=0;i<ring.length;i++){
      const a=(j-1)*ring.length+i,b=(j-1)*ring.length+(i+1)%ring.length;
      idx.push(a,b,a+ring.length,b,b+ring.length,a+ring.length);
    }
    const g=new THREE.BufferGeometry();g.setAttribute('position',new THREE.Float32BufferAttribute(pos,3));g.setIndex(idx);g.computeVertexNormals();mesh(g,mat);
  }
  function rod(points,radius,mat,closed=false) {
    const c=new THREE.CatmullRomCurve3(points,closed);
    return mesh(new THREE.TubeGeometry(c,Math.max(12,points.length*2),radius,8,closed),mat);
  }
  function panel(shape,y,mat) {
    const g=new THREE.ShapeGeometry(shape,36);g.rotateX(Math.PI/2);g.translate(0,y,0);return mesh(g,mat);
  }
  skin([[.87,-.15],[.96,-.114],[1,-.063],[1,-.022],[.991,-.016]],enamel);
  skin([[.991,-.016],[.96,-.018],[.952,-.088]],pearl);
  for(const [s,y,r] of [[.982,-.089,.002],[.995,-.019,.0025]])rod(ring.map(p=>v(p.x*s,y,(p.y+.32)*s-.32)),r,brass,true);
  panel(outline,-.095,deep);
  // A raised shell grows out of the bass side, with ribs following its curved surface.
  const apex=v(-.54,.018,-.23);
  function sail(u,t){
    const angle=.12+1.74*u;
    const reach=.69-.12*u+.085*Math.sin(u*Math.PI);
    return v(apex.x+t*reach*Math.sin(angle),apex.y+t*(.07+.21*Math.sin(Math.PI*u))+.055*Math.sin(t*Math.PI),
      apex.z-t*reach*Math.cos(angle)-.045*t);
  }
  const pos=[],idx=[],colors=[],color=new THREE.Color(),a=new THREE.Color(0x21646e),b=new THREE.Color(0xabe1d3);
  for(let j=0;j<=24;j++)for(let i=0;i<=72;i++){
    const u=i/72,t=j/24,p=sail(u,t);
    const flute=(1+Math.cos(u*Math.PI*18))*.5;
    p.y+=.011*t*flute;
    pos.push(p.x,p.y,p.z);color.copy(a).lerp(b,.12+.55*t+.12*flute);colors.push(color.r,color.g,color.b);
    if(i<72&&j<24){const n=j*73+i;idx.push(n,n+73,n+1,n+1,n+73,n+74);}
  }
  const g=new THREE.BufferGeometry();g.setAttribute('position',new THREE.Float32BufferAttribute(pos,3));g.setAttribute('color',new THREE.Float32BufferAttribute(colors,3));g.setIndex(idx);g.computeVertexNormals();
  const nacre=satin(0xffffff,.30,.25);nacre.vertexColors=true;mesh(g,nacre);
  for(let i=0;i<=9;i++){const u=i/9;rod(Array.from({length:13},(_,j)=>{const p=sail(u,j/12);p.y+=.011*j/12+.001;return p;}),(i===0||i===9) ? .003 : .0015,brass);}
  rod(Array.from({length:73},(_,i)=>{const p=sail(i/72,1);p.y+=.0055*(1+Math.cos(i/72*Math.PI*18));return p;}),.004,pearl);
  // Fan of strings and two bridges above the resonating chamber.
  for(let i=0;i<47;i++){
    const u=i/46;rod([v(-.56+1.10*u,-.016,-.18),v(-.55+.69*u,-.023,-.78+.44*u)],.00078,brass);
  }
  rod([v(-.60,-.022,-.17),v(0,-.022,-.174),v(.59,-.022,-.17)],.006,pearl);
  rod([v(-.55,-.029,-.78),v(-.205,-.029,-.56),v(.14,-.029,-.34)],.007,enamel);
  rod([v(.13,-.06,-.39),sail(.72,.91)],.006,brass);
  for(const x of [-.631,.631]){
    rod([v(x,-.011,.017),v(x,.009,-.05),v(x,.015,-.145),v(x*.98,-.011,-.20)],.013,enamel);
  }
  // Three swept feet support the shell. The pedal lyre is tucked behind the front lip.
  for(const [x,z] of [[-.54,-.085],[.54,-.085],[-.32,-.80]]){
    rod([v(x,-.095,z),v(x*.98,-.21,z-.012),v(x*1.045,-.40,z+.045)],.019,enamel);
    const foot=mesh(new THREE.SphereGeometry(1,20,12),brass);foot.position.set(x*1.045,-.40,z+.045);foot.scale.set(.027,.012,.036);
  }
  for(const x of [-.035,.035])rod([v(x,-.10,-.09),v(x*.8,-.31,-.08)],.006,brass);
  for(const x of [-.025,0,.025])rod([v(x,-.31,-.09),v(x,-.32,-.06),v(x,-.32,-.023)],.007,brass);
  const first=layout.keys[0],last=layout.keys.at(-1);
  group.position.x=(first.restPositionM[0]+last.restPositionM[0])/2;
  return group;
}
