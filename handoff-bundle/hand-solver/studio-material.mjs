export const studioUniforms = `
uniform int finish, surfaceId;
uniform float outlineMix,textureMix,textureSpeed,notePitch;
uniform bool showLabel;
uniform sampler2D videoSurface,letterMap;
float grain(vec2 p){return fract(sin(dot(floor(p),vec2(127.1,311.7)))*43758.545);}
float weave(vec2 p){return sin(p.x+sin(p.y*.73))+cos(p.y+sin(p.x*.61));}
float surfaceHeight(vec2 p){
 if(surfaceId==1)return sin(p.y*13.+2.*weave(p*2.));
 if(surfaceId==2)return abs(sin(p.y*8.+floor(weave(p)*4.)*.5));
 if(surfaceId==3)return abs(fract((p.x+p.y)*2.)-.5)*2.;
 if(surfaceId==4)return cos(9.*length(fract(p*vec2(2.6,1.8))-.5));
 if(surfaceId==5)return pow(.5+.5*sin(22.*p.x+sin(p.y*2.2)),5.);
 if(surfaceId==6)return sin(14.*p.x)*cos(13.*p.y)+.25*grain(p*32.);
 if(surfaceId==7)return .45*grain(p*42.)+.65*sin(46.*p.y+2.5*sin(p.x*12.));
 if(surfaceId==8)return step(.4,fract(p.x+floor(p.y*2.)*.5));
 if(surfaceId==9)return weave(p*4.+weave(p*2.))*.5;
 if(surfaceId==10)return sin(weave(p*4.)*4.);
 if(surfaceId==11){vec2 q=fract(p)-.5;return cos(22.*length(q)-2.*cos(5.*atan(q.y,q.x)));}
 if(surfaceId==12)return sin(18.*p.x+weave(vec2(p.x*3.,p.y*.7))*3.);
 if(surfaceId==13)return .6*grain(p*80.)+.4*sin(14.*p.y+weave(p));
 if(surfaceId==14)return pow(1.-abs(sin(weave(p*3.2)*2.4)),2.2)*2.-1.;
 if(surfaceId==18)return sin(p.x*45.)*.45+cos(p.y*52.)*.35+.2*grain(p*60.);
 if(surfaceId==19){vec2 q=p*4.5;return mix(sin(q.x*6.28),sin(q.y*6.28),mod(floor(q.x)+floor(q.y),2.));}
 if(surfaceId>=15)return sin((7.+float(surfaceId-15)*3.)*p.y+2.*sin(p.x*4.+p.y));
 return 0.;
}
vec3 CrystalCompute(vec2 p,vec3 hue,float edge,int variant){
 vec2 cell=fract(p*vec2(2.,1.4))-.5;
 float facet=abs(cell.x)+abs(cell.y);
 float bevel=clamp(1.-facet,0.,1.);
 vec3 prism=.5+.5*cos(vec3(0.,2.,4.)+facet*9.+p.y*.7);
 float spec=pow(max(0.,1.-abs(cell.x*.8+cell.y*.35)*4.),8.);
 float diag=pow(max(0.,1.-abs(fract(p.x+p.y*.28)-.30)*3.2),3.5);
 if(variant==7)return hue*.58+edge*.72+spec*.42;
 if(variant==10)return hue*(.52+.68*bevel+step(cell.x,-cell.y)*.28)+prism*(.18+spec*.72)+edge*.48;
 if(variant==11)return hue*(.68+.52*bevel)+vec3(.90,.96,1.)*(.20+.42*spec+.36*diag)+edge*.72;
 if(variant==12)return hue*(.22+bevel*.55)+vec3(spec+edge*.95);
 if(variant==13)return hue*.68+(.5+.5*cos(p.x*52.+sin(p.y*2.)))*vec3(.24,.34,.44)+edge*.52;
 return hue*(.52+.62*bevel)+prism*(.22+.34*spec)+edge*.68;
}
`;
export const studioFinish = `
 vec2 uv=point/max(size,vec2(.00001))+.5;
 vec2 tile=vec2(uv.x,point.y/max(size.x,.001));
 float border=exp(-abs(distanceToBar)/(.0003+.0018*outlineMix));
 if(finish>=0){
   if(finish==0 || finish==2)core=tint*(finish==2?1.15:.85);
   if(finish==1)core=tint*(.45+.54*sqrt(max(0.,1.-across*across)))+border*.20;
   if(finish==3 || finish==4 || finish==5 || finish==9){float ob=max(1.-smoothstep(.0004,.0019,abs(distanceToBar)),exp(-abs(distanceToBar)/(.0008+.0022*outlineMix)));alpha=max(bloom*.4,body*(.20+.80*ob));core=mix(tint*1.25,vec3(1.),ob*.38);}
   if(finish>=7 && finish<=13){core=CrystalCompute(tile,tint,border,finish);if(finish!=9)alpha=max(bloom,body*(.82+.18*border));}
   if(finish>=14 && finish<=17){
     vec3 metal=finish==14?mix(vec3(.65,.33,.11),tint,.72):finish==15?mix(vec3(.95,.40,.21),tint,.72):finish==16?mix(vec3(.06,.07,.11),tint*.8,.65):mix(tint,vec3(.72,.47,.22),.35);
     float ridge=sin(weave(tile*5.)*4.);
     float spec=pow(.5+.5*cos(uv.x*9.+.5*sin(tile.y)),9.);
     core=metal*(.68+.3*uv.x)+spec*(finish==16?.28:.58)+tint*border*.65;
     if(finish==17)core+=.22*ridge+.18*max(0.,cos(weave(tile*5.)*4.));
   }
   if(finish==22){float satin=pow(.5+.5*cos(uv.x*5.-.7*sin(tile.y*.6)),2.6);core=tint*(.46+.68*satin)+vec3(.24,.21,.18)*satin;}
   if(finish>=18 && finish<=21){float flow=weave(vec2(tile.x*5.,tile.y*2.-clock*.8));
     core=tint*(.45+.5*spine)+vec3(.9,.97,1.)*spine*coreGain;
     if(finish==18)core+=tint*exp(-abs(flow)*3.);
     if(finish==19)core+=.36*(.5+.5*cos(flow*3.+vec3(1.,3.,5.)));
     if(finish==20)core+=pow(.5+.5*cos(tile.x*47.+sin(tile.y-clock)),7.)*tint;
   }
   core+=tint*outlineMix*border*.55;
 }
 if(surfaceId>0 && textureMix>0.){
   vec2 p=tile+vec2(0.,clock*textureSpeed);
   if(surfaceId==20){vec3 v=texture2D(videoSurface,fract(p)).rgb;core=mix(core,core*.45+v*.8,textureMix);}
   else {float h=surfaceHeight(p);
     vec2 grad=vec2(surfaceHeight(p+vec2(.012,0))-h,surfaceHeight(p+vec2(0,.012))-h);
     vec3 normal=normalize(vec3(-grad*3.8,1.));
     float rough=clamp(.48+.34*h,.10,.92);
     float shine=pow(max(0.,dot(normal,normalize(vec3(-.5,.45,1.)))),mix(36.,3.,rough));
     float band=clamp(.5+.5*h,0.,1.);
     vec3 dye=surfaceId==15?mix(vec3(.16,.72,.48),vec3(.61,.24,.84),band):surfaceId==17?mix(vec3(.05),vec3(.86,.12,.12),band):core;
     core=mix(core,dye*(.44+.74*band)+mix(tint,vec3(1.),.72)*.48*shine,textureMix);
   }
 }
 if(showLabel && size.y>.009 && notePitch>=21. && notePitch<=108.){
   float idx=notePitch-21.;
   float bandH=min(size.y,max(size.x*1.12,.012));
   float padY=min(size.y*.15,.0035);
   float glyphY=rising?(1.-(size.y*.5-point.y-padY)/max(bandH-padY,.006)):((point.y+size.y*.5-padY)/max(bandH-padY,.006));
   vec2 glyph=vec2(uv.x,glyphY);
   if(all(greaterThanEqual(glyph,vec2(0)))&&all(lessThanEqual(glyph,vec2(1)))){
     vec2 atlas=vec2((mod(idx,8.)+glyph.x)/8.,1.-(floor(idx/8.)+1.-glyph.y)*90./1024.);
     vec4 lbl=texture2D(letterMap,atlas);
     core=mix(core,lbl.rgb,lbl.a*.96);
     alpha=max(alpha,lbl.a);
   }
 }
`;
