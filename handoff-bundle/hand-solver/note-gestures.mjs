// All paths use the existing batched stroke mesh, with song time as the only clock.
const TAU = 2 * Math.PI;
const ease = t => t*t*(3-2*t);
const unit = t => Math.max(0, Math.min(1,t));
const taper = u => Math.sin(Math.PI*u);
const fadeIn = (t, duration) => ease(unit(t/duration));

export function drawGestures(strokes, line, time, trails, recent, options, gain, width) {
  const depth = options.upright ? 0 : .018;
  if (options.wings) {
    // Short staggered wing beats. Louder notes open a wider pair.
    for (const n of recent.slice(-10)) {
      const t = n.age, open = fadeIn(t,.18);
      const beat = t * TAU * (options.wingsSpeed ?? 2.4) + n.x*7;
      const crowded = recent.some(m => m !== n && Math.abs(m.on-n.on)<.08 && Math.abs(m.x-n.x)<.057);
      const radius = (.021+.025*n.velocity)*(options.wingsSize ?? 1)*(crowded ? .72 : 1);
      const cx = n.x + Math.sin(beat*.48)*t*.024;
      const lift = .009 + t*(.105+.064*n.velocity)*(options.wingsLift ?? 1);
      const opacity = gain('wings')*(crowded ? 1 : 1.28)*fadeIn(t,.055)*(1-t*t)**2;
      const span = (.16+.84*open)*(.76+.24*Math.cos(beat));
      strokes.glow(8,n.color,(u,i,x,z,a,w,y) => {
        x[i]=cx;
        z[i]=line-lift-radius*(u-.45)*.48;
        y[i]=0;
        a[i]=opacity*taper(u);
        w[i]=.003*width('wings')*(.4+taper(u));
      },2,.2);
      for (const side of [-1,1]) for (const upper of [true,false]) {
        strokes.glow(26,n.color,(u,i,x,z,a,w,y) => {
          const edge = .5-.5*Math.cos(TAU*u), bend = Math.sin(TAU*u);
          const chord = upper ? 1 : .69;
          x[i] = cx + side*radius*span*chord*edge*(1-.15*bend);
          z[i] = line-lift-radius*((upper ? .67 : -.50)*edge + (upper ? .44 : .32)*bend*Math.sqrt(edge));
          y[i] = depth*.55*edge*(1-.7*Math.cos(beat));
          a[i] = opacity*(upper?1:.74)*(.28+.72*edge);
          w[i] = .0033*width('wings')*(.32+.55*edge);
        },2.6,.24);
      }
    }
  }

  if (options.orbit) {
    // Ellipses bank in opposite directions for the two hands. A bright
    // leading point and tapered wake share the same geometry.
    let count = 0;
    for (let k=trails.length-1;k>=0 && count<14;k--) {
      const n=trails[k], release=Math.max(0,time-n.holdEnd);
      if (release>.46) continue;
      count++;
      const t=n.age, side=n.handIndex===0?-1:1;
      const size=(options.orbitSize??1)*(.026+.024*n.velocity)*(.42+.58*fadeIn(t,.17));
      const opacity=1.6*gain('orbit')*fadeIn(t,.08)*(1-release/.46)**2;
      const lift=size*1.13+release*.14;
      const theta=side*t*TAU*(options.orbitSpeed??.85)+n.x*19;
      for (const tilt of [-1,1]) {
        strokes.glow(72,n.color,(u,i,x,z,a,w,y)=>{
          const angle=theta+tilt*side*u*TAU;
          const dx=Math.cos(angle), dz=Math.sin(angle);
          x[i]=n.x+size*(dx*.81-tilt*dz*.23);
          z[i]=line-lift-size*(tilt*dx*.51+dz*.33);
          y[i]=depth*(1+dz);
          const head=Math.exp(-(((u-.95)/.037)**2));
          a[i]=opacity*(.15+.68*u*u+head)*fadeIn(1-u,.05);
          w[i]=.0034*width('orbit')*(.74+head*.76);
        },2.35,.25);
      }
    }
  }

  if (options.brush) {
    // Keep the outside voice of each hand in a chord. Never link across
    // hands or a long rest. Played phrases float away like ink strokes.
    const life=options.brushLife??1.65;
    const voices=[[],[]];
    for(const n of trails) if(n.age<=life+.65) voices[n.handIndex===0?0:1].push(n);
    voices.forEach((notes,hand)=>{
      notes.sort((a,b)=>a.on-b.on || a.x-b.x);
      const voice=[];
      for (const n of notes) {
        const prev=voice.at(-1);
        if (!prev || n.on-prev.on>.045) voice.push(n);
        else if (hand ? n.x>prev.x : n.x<prev.x) voice[voice.length-1]=n;
      }
      for(let k=Math.max(1,voice.length-12);k<voice.length;k++){
        const from=voice[k-1],to=voice[k],dx=to.x-from.x;
        if(to.age>=life || to.on-from.on>.65 || Math.abs(dx)>.46) continue;
        const progress=fadeIn(to.age,.16);
        // Keep the sweep monotone across keys. Near repeats use a side
        // flourish instead of doubling back at the apex of a narrow arch.
        const repeat=Math.abs(dx)<.018;
        const lift=(repeat ? .028 : Math.min(.105,Math.abs(dx)*.58))*(options.brushHeight??1);
        const opacity=gain('brush')*1.65*(1-to.age/life)**1.3;
        strokes.glow(56,(u,c)=>c.copy(from.color).lerp(to.color,u),(u,i,x,z,a,w,y)=>{
          const v=u*progress, arc=taper(v);
          x[i]=from.x+dx*v+(repeat ? (hand?1:-1)*lift*arc : 0);
          z[i]=line-.006-(repeat ? 0 : lift*arc)-(from.age*(1-v)+to.age*v)*.12;
          y[i]=depth*arc;
          a[i]=opacity*taper(u)**.4;
          w[i]=width('brush')*Math.min(.006,Math.hypot(dx,(to.on-from.on)*.12)*.12)*(.11+.96*taper(u)**2)*(.6+to.velocity*.6);
        },1.85,.22);
      }
    });
  }
}
