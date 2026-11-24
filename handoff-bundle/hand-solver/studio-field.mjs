export const fieldShader=`
vec3 hashGradient(vec3 q){
 return normalize(fract(sin(vec3(dot(q,vec3(17.1,113.5,27.3)),dot(q,vec3(91.7,43.2,12.8)),dot(q,vec3(53.1,17.8,95.4))))*43758.5453)-.5+vec3(.0001));
}
vec3 simplexCorner(vec3 p,vec3 i){
 float h=max(.6-dot(p,p),0.);vec3 g=hashGradient(i);
 return h*h*h*(h*g-8.*dot(g,p)*p);
}
vec3 SimplexNoiseGradientCs(vec3 p){
 vec3 i=floor(p+dot(p,vec3(1./3.)));vec3 x=p-i+dot(i,vec3(1./6.));
 vec3 g=step(x.yzx,x.xyz),l=1.-g;
 vec3 a=min(g,l.zxy),b=max(g,l.zxy);
 return 32.*(simplexCorner(x,i)+simplexCorner(x-a+1./6.,i+a)+simplexCorner(x-b+1./3.,i+b)+simplexCorner(x-.5,i+1.));
}
float GenCausticsCShader(vec2 p,float t){
 vec3 n=SimplexNoiseGradientCs(vec3(p*.7,t*.22));
 float lines=abs(sin(p.x*2.+n.y*.7)+cos(p.y*2.3+n.x*.6));
 return exp(-lines*12.)+.24*exp(-lines*3.);
}
`;
