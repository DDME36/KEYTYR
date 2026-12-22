import * as THREE from 'three';
import { drawGestures } from './note-gestures.mjs?v=fx4';
import { trailWindow, noteEnvelope } from './effect-motion.mjs';

const VERTEX_LIMIT = 65536;
const POINT_LIMIT = 161;
const SPECTRUM_SAMPLES = 121;
const CHORD_INTERVAL = .055;
export const TRAIL_RELEASE_SECONDS = 9;
export const IMPACT_SECONDS = 1.0;
const TAU = 2 * Math.PI;

function gradient(x, y, dx, dy) {
  const hash = Math.imul(x, 374761393) ^ Math.imul(y, 668265263);
  const angle = (Math.imul(hash ^ (hash >>> 13), 1274126177) >>> 0) / 4294967296 * TAU;
  return dx * Math.cos(angle) + dy * Math.sin(angle);
}

function perlin(x, y) {
  const ix = Math.floor(x), iy = Math.floor(y);
  const u = x - ix, v = y - iy;
  const smooth = t => t * t * t * (t * (t * 6 - 15) + 10);
  const lerp = THREE.MathUtils.lerp;
  return lerp(lerp(gradient(ix, iy, u, v), gradient(ix + 1, iy, u - 1, v), smooth(u)),
    lerp(gradient(ix, iy + 1, u, v - 1), gradient(ix + 1, iy + 1, u - 1, v - 1), smooth(u)), smooth(v));
}

function createStrokeBuffer(group, height) {
  const geo = new THREE.BufferGeometry();
  for (const [name, size] of [['position',3], ['tint',3], ['shape',2]]) {
    geo.setAttribute(name, new THREE.BufferAttribute(new Float32Array(VERTEX_LIMIT * size), size)
      .setUsage(THREE.DynamicDrawUsage));
  }
  const material = new THREE.ShaderMaterial({
    transparent:true, side:THREE.DoubleSide, forceSinglePass:true, blending:THREE.AdditiveBlending, depthWrite:false, toneMapped:false,
    vertexShader:`
      attribute vec3 tint;
      attribute vec2 shape;
      varying vec3 color;
      varying vec2 stroke;
      void main() {
        color = tint;
        stroke = shape;
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
      }`,
    fragmentShader:`
      varying vec3 color;
      varying vec2 stroke;
      void main() {
        float x = abs(stroke.x);
        float halo = (1.0 - smoothstep(0.05, 1.0, x)) * 0.49;
        float core = (1.0 - smoothstep(0.01, 0.26, x)) * 0.76;
        gl_FragColor = vec4(mix(color, vec3(1.0), core * 0.23), stroke.y * (halo * .52 + core * .62));
        #include <colorspace_fragment>
      }`,
  });
  const mesh = new THREE.Mesh(geo, material);
  mesh.renderOrder = 2;
  mesh.frustumCulled = false;
  group.add(mesh);

  const {position, tint, shape} = geo.attributes;
  const xs = new Float32Array(POINT_LIMIT), zs = new Float32Array(POINT_LIMIT);
  const ys = new Float32Array(POINT_LIMIT);
  const alphas = new Float32Array(POINT_LIMIT), widths = new Float32Array(POINT_LIMIT);
  const nx = new Float32Array(POINT_LIMIT), nz = new Float32Array(POINT_LIMIT);
  const cr = new Float32Array(POINT_LIMIT), cg = new Float32Array(POINT_LIMIT), cb = new Float32Array(POINT_LIMIT);
  const tmpCol = new THREE.Color();
  let cursor = 0;

  function vertex(i, side) {
    position.setXYZ(cursor, xs[i] + side * nx[i], height + ys[i], zs[i] + side * nz[i]);
    tint.setXYZ(cursor, cr[i], cg[i], cb[i]);
    shape.setXY(cursor, side, alphas[i]);
    cursor++;
  }

  const api = {
    reset() { cursor = 0; },
    // the same stroke twice: a wide faint halo under the line, then the line (thin strokes read as plain sticks)
    glow(steps, color, sample, spread = 2.8, strength = .34) {
      api.draw(steps, color, (u, i, x, z, a, w, y) => { sample(u, i, x, z, a, w, y); w[i] *= spread; a[i] *= strength; });
      api.draw(steps, color, sample);
    },
    draw(steps, color, sample) {
      if (cursor + steps * 6 > VERTEX_LIMIT) return;
      ys.fill(0, 0, steps + 1);
      const isFn = typeof color === 'function';
      for (let i = 0; i <= steps; i++) {
        const u = i / steps;
        sample(u, i, xs, zs, alphas, widths, ys);
        const c = isFn ? color(u, tmpCol) : color;
        cr[i] = c.r; cg[i] = c.g; cb[i] = c.b;
      }
      for (let i = 0; i <= steps; i++) {
        const before = Math.max(0, i - 1), after = Math.min(steps, i + 1);
        const dx = xs[after] - xs[before], dz = zs[after] - zs[before];
        const scale = widths[i] / Math.max(.000001, Math.hypot(dx, dz));
        nx[i] = -dz * scale;
        nz[i] = dx * scale;
      }
      for (let i = 0; i < steps; i++) {
        vertex(i, -1); vertex(i, 1); vertex(i + 1, 1);
        vertex(i, -1); vertex(i + 1, 1); vertex(i + 1, -1);
      }
    },
    flush() {
      geo.setDrawRange(0, cursor);
      for (const attr of [position, tint, shape]) {
        attr.clearUpdateRanges();
        if (cursor) { attr.addUpdateRange(0, cursor * attr.itemSize); attr.needsUpdate = true; }
      }
    },
  };
  return api;
}

// a per-effect width, falling back to the shared one so looks saved before 2026-11-22 keep their shape
const widthOf = (options, key) => options[key + 'Width'] ?? options.curveWidth ?? 1;

export function createCurveLayers(group, line, height, left, right) {
  const strokes = createStrokeBuffer(group, height + .004);
  const blend = new THREE.Color();
  const spectrum = new Float32Array(SPECTRUM_SAMPLES);
  const specR = new Float32Array(SPECTRUM_SAMPLES), specG = new Float32Array(SPECTRUM_SAMPLES), specB = new Float32Array(SPECTRUM_SAMPLES);

  // the note lane can run longer than 0.572 m (laneLength from the camera, 2026-11-24): trails and comets travel along it
  const laneK = options => Math.max(1, (options.laneLength ?? .572) / .572);
  function ribbon(note, time, gain, options, curtain = false) {
    const length = (options.trailLength ?? .58) * laneK(options);
    const lifetime = options.trailLife ?? 2.4;
    const {start, end, speed} = trailWindow(time, note.on, note.holdEnd, length, lifetime);
    if (end - start < .0001) return;
    const mode = options.ribbonStyle ?? 'silk';
    const strands = curtain ? 4 : mode === 'braid' ? 2 : mode === 'stream' ? 3 : 1;
    for (let strand = 0; strand < strands; strand++) {
      (curtain ? strokes.draw : strokes.glow)(64, note.color, (u, i, x, z, a, w) => {
        const distance = THREE.MathUtils.lerp(start, end, u);
        const p = distance / length;
        const emitted = time - distance / speed;
        const phase = emitted * (options.sway ?? 1) * .7;
        const sway = (options.swayAmount ?? 1) * (.010 + .11 * p);
        const noise = perlin(note.x * 13, phase + p * 1.2);
        const braid = mode === 'braid' && !curtain ? Math.sin(p * 7.5 - phase * 1.4 + strand * Math.PI) * .013 * Math.sin(Math.PI * p) : 0;
        x[i] = note.x + noise * sway + braid + (strand - (strands - 1) / 2) * (curtain ? .009 : .003) * Math.sin(Math.PI * p);
        z[i] = line - distance;
        const head = THREE.MathUtils.smoothstep(distance, 0, .009);
        const top = 1 - THREE.MathUtils.smoothstep(p, .78, 1);
        const leadingEdge = THREE.MathUtils.smoothstep(end-distance,0,.012);
        const cut = THREE.MathUtils.smoothstep(distance - start, 0, .012);
        a[i] = gain * head * top * cut * (.35 + .4 * note.velocity) * (curtain ? .24 : 1.1 / Math.sqrt(strands));
        // a silk ribbon turns as it rises: its seen width swells and pinches (2026-11-26: a fixed 5 mm line read as a stick)
        const turn = curtain ? 1 : .32 + .68 * Math.abs(Math.cos(p * 7.5 - phase * 1.3 + strand * 1.9));
        w[i] = widthOf(options, 'ribbons') * (curtain ? .020 : .0105 / Math.sqrt(strands)) * (1 - .6 * p) * turn
          * (.18+.82*leadingEdge) * (.4+.6*cut);
      });
    }
  }

  function halfRing(x, radius, color, opacity, width, zScale, drift = 0, useGlow = false) {
    (useGlow ? strokes.glow : strokes.draw)(32, color, (u, i, xs, zs, a, w) => {
      xs[i] = x - Math.cos(Math.PI * u) * radius;
      zs[i] = line - Math.sin(Math.PI * u) * radius * zScale - drift;
      a[i] = opacity * Math.sin(Math.PI * u) ** .45;
      w[i] = width;
    }, 2.4, .32);
  }

  function drawSpectrum(trails, gain, time, options, themeLeft, themeRight) {
    const end = spectrum.length - 1;
    const amplitude = options.waveHeight ?? 1;
    const mode = options.waveStyle ?? 'silk';
    const layers = mode === 'echo' ? 3 : 1;
    for (let layer = 0; layer < layers; layer++) {
      spectrum.fill(0); specR.fill(0); specG.fill(0); specB.fill(0);
      for (const note of trails) {
        const strength=note.velocity*noteEnvelope(time-.09*layer,note.on,note.holdEnd);
        if(strength<.001)continue;
        const sigma=.040+.009*layer;
        const center=(note.x-left)*end/(right-left||1);
        const range=4*sigma*end/(right-left||1);
        for(let i=Math.max(0,Math.ceil(center-range));i<=Math.min(end,Math.floor(center+range));i++){
          const dx=(THREE.MathUtils.lerp(left,right,i/end)-note.x)/sigma;
          const w = strength*Math.exp(-.5*dx*dx);
          spectrum[i]+=w;
          specR[i]+=note.color.r*w; specG[i]+=note.color.g*w; specB[i]+=note.color.b*w;
        }
      }
      const colorAt = (u, out) => {
        const idx = Math.min(end, Math.max(0, Math.round(u * end)));
        const wt = spectrum[idx];
        if (wt > 0.004) return out.setRGB(specR[idx] / wt, specG[idx] / wt, specB[idx] / wt);
        if (themeLeft && themeRight) return out.copy(themeLeft).lerp(themeRight, u);
        return out.copy(trails[0].color);
      };
      strokes.glow(160, colorAt, (u, i, x, z, a, w) => {
        const p = u * end, index = Math.floor(p), f = p - index;
        const p0 = spectrum[Math.max(0, index - 1)], p1 = spectrum[index];
        const p2 = spectrum[Math.min(end, index + 1)], p3 = spectrum[Math.min(end, index + 2)];
        const value = Math.max(0, p1 + .5 * f * (p2 - p0 + f * (2 * p0 - 5 * p1 + 4 * p2 - p3 + f * (3 * (p1 - p2) + p3 - p0))));
        const envelope = Math.tanh(value * 1.15);
        const oscillation = mode === 'pulse' ? .65 + .35 * Math.sin(u * 80 - time * 5) : 1;
        x[i] = THREE.MathUtils.lerp(left, right, u);
        z[i] = line - .008 - envelope * .062 * amplitude * oscillation * (1 + layer * .4);
        a[i] = gain * envelope * .98 * (1 - layer * .24);
        w[i] = (.0028 + .0034 * envelope) * widthOf(options, 'spectrum');   // thicker where the wave is high
      });
    }
  }

  // a comet: bright round-ish head, tail tapering to nothing along a path that bends to one side (2026-11-26: the old
  // 9 mm tapered line read as a thin stick)
  function comet(note, gain, upright = false, scale = 1, reach = 1, options = {}) {
    const progress = note.age / IMPACT_SECONDS;
    const length = (.085 + .115 * progress) * scale * reach;
    const exit = .68 * progress * (1.65-.65*progress) * reach;
    const side = (note.index % 2 ? -1 : 1) * (.75 + .5 * ((note.pitch ?? note.index ?? 0) % 3) / 2);
    const opacity = (1 - THREE.MathUtils.smoothstep(progress,.55,1)) * gain * 1.18;
    const head = .015 * (.8 + .4 * note.velocity) * (options.cometsWidth ?? 1);
    strokes.glow(30, note.color, (u, i, x, z, a, w, y) => {
      const s = Math.max(0, exit - length * u);
      x[i] = note.x + .16 * side * s ** 1.45 + .012*Math.sin(s*9.)*s;
      z[i] = line - s;
      y[i] = upright ? 0 : .08 * s;
      a[i] = opacity * (1 - u) ** 1.25;
      w[i] = head * (1 - u) ** 1.6 * (.45+.55*THREE.MathUtils.smoothstep(u,0,.05));
    }, 3.2, .38);
  }

  // chord shockwave: 3+ keys struck together send one wide double ring across the whole chord
  function shockwaves(recent, gain, options) {
    const min = Math.round(options.shockwaveMin ?? 3), size = options.shockwaveSize ?? 1;
    const hits = recent.filter(n => n.age < .9).sort((a, b) => a.on - b.on);
    for (let i = 0; i < hits.length;) {
      let end = i + 1;
      while (end < hits.length && hits[end].on - hits[i].on <= CHORD_INTERVAL) end++;
      if (end - i >= min) {
        const chord = hits.slice(i, end);
        let lo = Infinity, hi = -Infinity, vel = 0;
        for (const n of chord) { lo = Math.min(lo, n.x); hi = Math.max(hi, n.x); vel += n.velocity; }
        vel /= chord.length;
        const age = chord[0].age, progress = age / .9;
        const ease = 1 - (1 - progress) ** 3;
        const radius = ((hi - lo) * .5 + .03) + ease * (.16 + .14 * vel) * size;
        blend.copy(chord[0].color).lerp(chord[chord.length - 1].color, .5);
        const fade = Math.min(1, age * 30) * (1 - progress) ** 2;
        const width = widthOf(options, 'shockwave');
        halfRing((lo + hi) * .5, radius, blend, gain * 1.05 * fade * (.5 + .5 * vel), .0038 * width * (1 + progress), .42, 0, true);
        if (progress > .12) halfRing((lo + hi) * .5, radius * .78, blend, gain * .48 * fade, .0024 * width, .42, 0, true);
      }
      i = end;
    }
  }
  // constellation: each struck note becomes a small star, joined in playing order by fine lines while they last
  function constellation(trails, gain, options) {
    const reach = options.constellationReach ?? 1.4;
    const maxGap = Math.max(0.55, Math.min(1.6, reach * 0.78));
    const stars = trails.filter(n => n.age >= 0 && n.age < reach).sort((a, b) => a.on - b.on).slice(-48);
    const lift = n => line - .034 - .06 * n.velocity - .028 * Math.sin((n.pitch ?? n.index ?? 0) * 1.7);
    const fadeOf = n => Math.min(1, n.age * 20) * (1 - n.age / reach) ** 1.35;
    for (let k = 0; k < stars.length; k++) {
      const n = stars[k], fade = fadeOf(n);
      const r = .0095 * (options.constellationSize ?? 1) * (.7 + .6 * n.velocity);
      strokes.glow(20, n.color, (u, i, x, z, a, w) => {   // a four-point star
        const ang = u * Math.PI * 2, spike = r * (.35 + .65 * Math.abs(Math.cos(ang * 2)) ** 4);
        x[i] = n.x + Math.cos(ang) * spike; z[i] = lift(n) + Math.sin(ang) * spike; a[i] = gain * fade * 1.25; w[i] = .0028;
      });
      // join to the latest earlier star close by (each hand draws its own figure, no lines across the keyboard)
      let m = null;
      for (let j = k - 1; j >= 0 && n.on - stars[j].on <= maxGap; j--) if (Math.abs(stars[j].x - n.x) < .28 && stars[j].on < n.on) { m = stars[j]; break; }
      if (!m) continue;
      const fadeLine = Math.min(fade, fadeOf(m));
      blend.copy(n.color).lerp(m.color, .5);
      strokes.glow(12, blend, (u, i, x, z, a, w) => {
        x[i] = THREE.MathUtils.lerp(n.x, m.x, u); z[i] = THREE.MathUtils.lerp(lift(n), lift(m), u);
        a[i] = gain * .92 * fadeLine * Math.sin(Math.PI * u) ** .3; w[i] = .0025 * widthOf(options, 'constellation');
      }, 2.4, .28);
    }
  }

  return {
    update(time, active, trails, recent, options, themeLeft = null, themeRight = null) {
      strokes.reset();
      const base = options.intensity * (options.curveGain ?? .65);
      const g = key => base * (options[key + 'Gain'] ?? 1);   // each effect has its own strength on top of the shared one
      if (base > 0) {
        if (options.wings || options.orbit || options.brush) {
          drawGestures(strokes, line, time, trails, recent, options, g, key => widthOf(options,key));
        }
        if (options.ribbons) for (const note of trails) ribbon(note, time, g('ribbons'), options);

        if (options.arcs && trails.length > 1) {
          const gain = g('arcs'), lift = options.arcsHeight ?? 1;
          trails.sort((a, b) => a.on - b.on || a.x - b.x);
          let i = 0;
          while (i < trails.length) {
            let end = i + 1;
            while (end < trails.length && trails[end].on - trails[i].on <= CHORD_INTERVAL) end++;
            const chord = trails.slice(i, end).sort((a, b) => a.x - b.x);
            for (let n = 1; n < chord.length; n++) {
              const a = chord[n - 1], b = chord[n], radius = (b.x - a.x) * .5;
              if (radius < .004 || time > Math.min(a.holdEnd,b.holdEnd)+2.5) continue;
              const releaseAge = Math.max(0, time - Math.min(a.holdEnd, b.holdEnd));
              const opacity = noteEnvelope(time, Math.max(a.on,b.on), Math.min(a.holdEnd,b.holdEnd), .5);
              blend.copy(a.color).lerp(b.color, .5);
              const archHeight=Math.min(.085*lift,radius*.57*lift);
              halfRing((a.x + b.x) * .5, radius, blend, .78 * gain * opacity, .0034 * widthOf(options, 'arcs'), archHeight/radius, releaseAge * .20, true);
            }
            i = end;
          }
        }
        if (options.ripples) for (const note of recent) {
          const gain = g('ripples');
          const progress = note.age / .58;
          if (progress >= 1) continue;
          const reach=(.086+.12*note.velocity)*(options.ripplesReach??1);
          const width=.0032*widthOf(options, 'ripples');
          const radius=.014+progress*(2-progress)*reach;
          halfRing(note.x,radius,note.color,(1-progress)**2*.88*gain,width*(1+.4*progress),.73,0,true);
          if(progress>.14 && note.velocity>.45){
            const echo=(progress-.14)/.86;
            halfRing(note.x,.009+echo*(2-echo)*reach*.74,note.color,
              gain*.36*Math.min(echo*12,1)*(1-echo)**2,width*.78,.73,0,true);
          }
        }
        if (options.lotus) for (const note of recent) {
          const age = note.age;
          const open = 1 - (1 - age) ** 3;
          const gain = g('lotus');
          const radius = (.026 + .055 * open) * (.65 + .55 * note.velocity) * (options.lotusSize ?? 1);
          const petals = Math.round(THREE.MathUtils.clamp(options.lotusPetals ?? 5, 3, 9));
          strokes.glow(petals*14, note.color, (u, i, x, z, a, w, y) => {
            const angle = u * Math.PI;
            const tip = Math.sin(petals*angle)**2;
            const petal = radius * (.10+.90*tip) * (.62+.38*Math.sin(angle));
            x[i] = note.x + Math.cos(angle)*petal*(.33+.67*open);
            z[i] = line-.004-age*.028-Math.sin(angle)*petal;
            y[i] = options.upright ? 0 : .026*open*tip;
            a[i] = gain*1.6*Math.min(age*16,1)*(1-age*age)**2*(.36+.64*tip);
            w[i] = .0042*widthOf(options,'lotus')*(.65+.35*tip);
          }, 2.4, .28);
        }
        if (options.strings) for (const note of recent) {
          const age = note.age;
          const gain = g('strings');
          const length = (.12 + .08 * note.velocity) * (options.stringsLength ?? 1);
          const amplitude = .014 * note.velocity * Math.exp(-3 * age) * (options.stringsWobble ?? 1);
          strokes.glow(40, note.color, (u, i, x, z, a, w) => {
            const standing = Math.sin(Math.PI * u);
            x[i] = note.x + amplitude * standing * Math.sin(3 * Math.PI * u) * Math.cos(age * 31);
            z[i] = line - length * u;
            a[i] = gain * 1.2 * (1 - age) ** 2 * (.45 + .65 * standing);
            w[i] = .0048 * widthOf(options, 'strings');
          });
        }
        if (options.comets) for (const note of recent) comet(note, g('comets'), !!options.upright, options.cometsLength ?? 1, laneK(options), options);
        if (options.spectrum && trails.length) drawSpectrum(trails, g('spectrum'), time, options, themeLeft, themeRight);
        if (options.pillars) for (const note of recent) {
          const gain = g('pillars');
          // 52 catches normal expressive piano velocities (was 80, where typical notes of 55-78 never showed)
          if (Math.round(note.velocity * 127) <= (options.pillarsThreshold ?? 62) || note.age > .50) continue;
          const envelope = (1 - note.age / .50) ** 2;
          const length = (.13 + Math.min(.32, note.age * 1.75)) * (options.pillarsHeight ?? 1);
          strokes.glow(26, note.color, (u, i, x, z, a, w, y) => {
            x[i] = note.x;
            z[i] = line - length * u;
            y[i] = options.upright ? 0 : length * .48 * u;
            a[i] = gain * envelope * (1 - u) ** 2.2 * 1.05;
            w[i] = (.009 + .018*u) * (options.pillarsWidth ?? 1);
          }, 2.4, .32);
        }
        if (options.shockwave) shockwaves(recent, g('shockwave'), options);
        if (options.constellation) constellation(trails, g('constellation'), options);
      }
      strokes.flush();
    },
  };
}
