import * as THREE from 'three';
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
  let cursor = 0;

  function vertex(i, side, color) {
    position.setXYZ(cursor, xs[i] + side * nx[i], height + ys[i], zs[i] + side * nz[i]);
    tint.setXYZ(cursor, color.r, color.g, color.b);
    shape.setXY(cursor, side, alphas[i]);
    cursor++;
  }

  return {
    reset() { cursor = 0; },
    draw(steps, color, sample) {
      if (cursor + steps * 6 > VERTEX_LIMIT) return;
      ys.fill(0, 0, steps + 1);
      for (let i = 0; i <= steps; i++) sample(i / steps, i, xs, zs, alphas, widths, ys);
      for (let i = 0; i <= steps; i++) {
        const before = Math.max(0, i - 1), after = Math.min(steps, i + 1);
        const dx = xs[after] - xs[before], dz = zs[after] - zs[before];
        const scale = widths[i] / Math.max(.000001, Math.hypot(dx, dz));
        nx[i] = -dz * scale;
        nz[i] = dx * scale;
      }
      for (let i = 0; i < steps; i++) {
        vertex(i, -1, color); vertex(i, 1, color); vertex(i + 1, 1, color);
        vertex(i, -1, color); vertex(i + 1, 1, color); vertex(i + 1, -1, color);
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
}

// a per-effect width, falling back to the shared one so looks saved before 2026-11-22 keep their shape
const widthOf = (options, key) => options[key + 'Width'] ?? options.curveWidth ?? 1;

export function createCurveLayers(group, line, height, left, right) {
  const strokes = createStrokeBuffer(group, height + .004);
  const blend = new THREE.Color();
  const spectrum = new Float32Array(SPECTRUM_SAMPLES);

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
      strokes.draw(64, note.color, (u, i, x, z, a, w) => {
        const distance = THREE.MathUtils.lerp(start, end, u);
        const p = distance / length;
        const emitted = time - distance / speed;
        const phase = emitted * (options.sway ?? 1) * .7;
        const sway = (options.swayAmount ?? 1) * (.010 + .11 * p);
        const noise = perlin(note.x * 13, phase + p * 1.2);
        const braid = mode === 'braid' && !curtain ? Math.sin(p * 14 - phase * 2 + strand * Math.PI) * .010 * Math.sin(Math.PI * p) : 0;
        x[i] = note.x + noise * sway + braid + (strand - (strands - 1) / 2) * (curtain ? .009 : .003) * Math.sin(Math.PI * p);
        z[i] = line - distance;
        const head = THREE.MathUtils.smoothstep(distance, 0, .009);
        const top = 1 - THREE.MathUtils.smoothstep(p, .78, 1);
        const leadingEdge = THREE.MathUtils.smoothstep(end-distance,0,.012);
        const cut = THREE.MathUtils.smoothstep(distance - start, 0, .012);
        a[i] = gain * head * top * cut * (.35 + .4 * note.velocity) * (curtain ? .24 : 1.1 / Math.sqrt(strands));
        w[i] = widthOf(options, 'ribbons') * (curtain ? .020 : .005) * (1 - .7 * p)
          * (.18+.82*leadingEdge) * (.4+.6*cut);
      });
    }
  }

  function halfRing(x, radius, color, opacity, width, zScale, drift = 0) {
    strokes.draw(30, color, (u, i, xs, zs, a, w) => {
      xs[i] = x - Math.cos(Math.PI * u) * radius;
      zs[i] = line - Math.sin(Math.PI * u) * radius * zScale - drift;
      a[i] = opacity * Math.sin(Math.PI * u) ** .45;
      w[i] = width;
    });
  }

  function drawSpectrum(trails, gain, time, options) {
    const end = spectrum.length - 1;
    const amplitude = options.waveHeight ?? 1;
    blend.copy(trails[0].color).lerp(trails[trails.length - 1].color, .5);
    const mode = options.waveStyle ?? 'silk';
    const layers = mode === 'echo' ? 3 : 1;
    for (let layer = 0; layer < layers; layer++) {
      spectrum.fill(0);
      for (const note of trails) {
        const strength=note.velocity*noteEnvelope(time-.09*layer,note.on,note.holdEnd);
        if(strength<.001)continue;
        const sigma=.037+.008*layer;
        const center=(note.x-left)*end/(right-left||1);
        const range=4*sigma*end/(right-left||1);
        for(let i=Math.max(0,Math.ceil(center-range));i<=Math.min(end,Math.floor(center+range));i++){
          const dx=(THREE.MathUtils.lerp(left,right,i/end)-note.x)/sigma;
          spectrum[i]+=strength*Math.exp(-.5*dx*dx);
        }
      }
      strokes.draw(160, blend, (u, i, x, z, a, w) => {
        const p = u * end, index = Math.floor(p), f = p - index;
        const p0 = spectrum[Math.max(0, index - 1)], p1 = spectrum[index];
        const p2 = spectrum[Math.min(end, index + 1)], p3 = spectrum[Math.min(end, index + 2)];
        const value = Math.max(0, p1 + .5 * f * (p2 - p0 + f * (2 * p0 - 5 * p1 + 4 * p2 - p3 + f * (3 * (p1 - p2) + p3 - p0))));
        const envelope = Math.tanh(value);
        const oscillation = mode === 'pulse' ? .65 + .35 * Math.sin(u * 80 - time * 5) : 1;
        x[i] = THREE.MathUtils.lerp(left, right, u);
        z[i] = line - .008 - envelope * .045 * amplitude * oscillation * (1 + layer * .4);
        a[i] = gain * envelope * .65 * (1 - layer * .26);
        w[i] = .0022 * widthOf(options, 'spectrum');
      });
    }
  }

  function comet(note, gain, upright = false, scale = 1, reach = 1) {
    const progress = note.age / IMPACT_SECONDS;
    const length = (.075 + .105 * progress) * scale * reach;
    const exit = .68 * progress * (1.65-.65*progress) * reach;
    const spread = .12 * (note.index % 2 ? -1 : 1);
    const opacity = (1 - THREE.MathUtils.smoothstep(progress,.55,1)) * gain;
    strokes.draw(24, note.color, (u, i, x, z, a, w, y) => {
      const s = Math.max(0, exit - length * u);
      x[i] = note.x + spread * s ** 1.5 + .014*Math.sin(s*8.)*s;
      z[i] = line - s;
      y[i] = upright ? 0 : .08 * s;
      a[i] = opacity * (1 - u) ** 1.5;
      w[i] = .009 * (1 - .88 * u) * (.32+.68*THREE.MathUtils.smoothstep(u,0,.09));
    });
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
        halfRing((lo + hi) * .5, radius, blend, gain * .9 * fade * (.5 + .5 * vel), .0032 * width * (1 + progress), .42);
        if (progress > .12) halfRing((lo + hi) * .5, radius * .78, blend, gain * .35 * fade, .0018 * width, .42);
      }
      i = end;
    }
  }
  // constellation: each struck note becomes a small star, joined in playing order by fine lines while they last
  function constellation(recent, gain, options) {
    const reach = options.constellationReach ?? .9;
    const stars = recent.filter(n => n.age < reach).sort((a, b) => a.on - b.on);
    const lift = n => line - .03 - .05 * n.velocity - .025 * Math.sin((n.pitch ?? n.index ?? 0) * 1.7);
    const fadeOf = n => Math.min(1, n.age * 20) * (1 - n.age / reach) ** 1.4;
    for (let k = 0; k < stars.length; k++) {
      const n = stars[k], fade = fadeOf(n);
      const r = .0045 * (options.constellationSize ?? 1) * (.7 + .6 * n.velocity);
      strokes.draw(14, n.color, (u, i, x, z, a, w) => {   // a four-point star
        const ang = u * Math.PI * 2, spike = r * (.35 + .65 * Math.abs(Math.cos(ang * 2)) ** 4);
        x[i] = n.x + Math.cos(ang) * spike; z[i] = lift(n) + Math.sin(ang) * spike; a[i] = gain * fade; w[i] = .0016;
      });
      // join to the latest earlier star close by (each hand draws its own figure, no lines across the keyboard)
      let m = null;
      for (let j = k - 1; j >= 0 && n.on - stars[j].on <= .45; j--) if (Math.abs(stars[j].x - n.x) < .2 && stars[j].on < n.on) { m = stars[j]; break; }
      if (!m) continue;
      const fadeLine = Math.min(fade, fadeOf(m));
      blend.copy(n.color).lerp(m.color, .5);
      strokes.draw(12, blend, (u, i, x, z, a, w) => {
        x[i] = THREE.MathUtils.lerp(n.x, m.x, u); z[i] = THREE.MathUtils.lerp(lift(n), lift(m), u);
        a[i] = gain * .55 * fadeLine * Math.sin(Math.PI * u) ** .3; w[i] = .0011 * widthOf(options, 'constellation');
      });
    }
  }

  return {
    update(time, active, trails, recent, options) {
      strokes.reset();
      const base = options.intensity * (options.curveGain ?? .65);
      const g = key => base * (options[key + 'Gain'] ?? 1);   // each effect has its own strength on top of the shared one
      if (base > 0) {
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
              if (radius < .004) continue;
              const releaseAge = Math.max(0, time - Math.min(a.holdEnd, b.holdEnd));
              const opacity = noteEnvelope(time, Math.max(a.on,b.on), Math.min(a.holdEnd,b.holdEnd), .5);
              blend.copy(a.color).lerp(b.color, .5);
              const archHeight=Math.min(.085*lift,radius*.57*lift);
              halfRing((a.x + b.x) * .5, radius, blend, .48 * gain * opacity, .0025 * widthOf(options, 'arcs'), archHeight/radius, releaseAge * .20);
            }
            i = end;
          }
        }
        if (options.ripples) for (const note of recent) {
          const gain = g('ripples');
          const progress = note.age / .58;
          if (progress >= 1) continue;
          const reach=(.086+.12*note.velocity)*(options.ripplesReach??1);
          const width=.0025*widthOf(options, 'ripples');
          const radius=.013+progress*(2-progress)*reach;
          halfRing(note.x,radius,note.color,(1-progress)**2*.65*gain,width*(1+.4*progress),.73);
          if(progress>.14 && note.velocity>.55){
            const echo=(progress-.14)/.86;
            halfRing(note.x,.009+echo*(2-echo)*reach*.74,note.color,
              gain*.24*Math.min(echo*12,1)*(1-echo)**2,width*.73,.73);
          }
        }
        if (options.lotus) for (const note of recent) {
          const age = note.age;
          const open = 1 - (1 - age) ** 3;
          const gain = g('lotus');
          const radius = (.022 + .045 * open) * (.65 + .55 * note.velocity) * (options.lotusSize ?? 1);
          strokes.draw(60, note.color, (u, i, x, z, a, w) => {
            const angle = u * Math.PI;
            const petal = radius * (.20 + .80 * Math.sin(5 * angle) ** 2);
            x[i] = note.x + Math.cos(angle) * petal;
            z[i] = line - .004 - age * .046 - Math.sin(angle) * petal;
            a[i] = gain * Math.min(age * 24, 1) * (1 - age) ** 1.5;
            w[i] = .0028 * widthOf(options, 'lotus');
          });
        }
        if (options.strings) for (const note of recent) {
          const age = note.age;
          const gain = g('strings');
          const length = (.12 + .08 * note.velocity) * (options.stringsLength ?? 1);
          const amplitude = .014 * note.velocity * Math.exp(-3 * age) * (options.stringsWobble ?? 1);
          strokes.draw(40, note.color, (u, i, x, z, a, w) => {
            const standing = Math.sin(Math.PI * u);
            x[i] = note.x + amplitude * standing * Math.sin(3 * Math.PI * u) * Math.cos(age * 31);
            z[i] = line - length * u;
            a[i] = gain * (1 - age) ** 2 * (.35 + .65 * standing);
            w[i] = .0028 * widthOf(options, 'strings');
          });
        }
        if (options.comets) for (const note of recent) comet(note, g('comets'), !!options.upright, options.cometsLength ?? 1, laneK(options));
        if (options.spectrum && trails.length) drawSpectrum(trails, g('spectrum'), time, options);
        if (options.pillars) for (const note of recent) {
          const gain = g('pillars');
          if (Math.round(note.velocity * 127) <= (options.pillarsThreshold ?? 100) || note.age > .45) continue;
          const envelope = (1 - note.age / .45) ** 2;
          const length = (.11 + Math.min(.28, note.age * 1.75)) * (options.pillarsHeight ?? 1);
          strokes.draw(26, note.color, (u, i, x, z, a, w, y) => {
            x[i] = note.x;
            z[i] = line - length * u;
            y[i] = options.upright ? 0 : length * .48 * u;
            a[i] = gain * envelope * (1 - u) ** 2 * .88;
            w[i] = .009 + .012*u;
          });
        }
        if (options.shockwave) shockwaves(recent, g('shockwave'), options);
        if (options.constellation) constellation(recent, g('constellation'), options);
      }
      strokes.flush();
    },
  };
}
