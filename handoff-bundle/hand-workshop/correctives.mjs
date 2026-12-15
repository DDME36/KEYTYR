// The manifest defines the same morph-before-skin contract for Blender, the viewer and collision sampling.
export function flexWeight(delta, axis, [minimum, maximum]) {
  const sign = delta.w < 0 ? -1 : 1;
  const dot = delta.x * axis[0] + delta.y * axis[1] + delta.z * axis[2];
  const degrees = 2 * Math.atan2(dot * sign, delta.w * sign) * 180 / Math.PI;
  const t = Math.min(1, Math.max(0, (degrees - minimum) / (maximum - minimum)));
  return t * t * (3 - 2 * t);
}

function spreadReader(THREE, hand, bones) {
  const [index, little] = [2, 5].map(id => bones[hand.fingers[id].jointNames[0]]);
  const lateral = index.position.clone().sub(little.position).normalize();
  const directions = [index, little].map(bone => bone.children[0].position.clone().normalize());
  const planeNormal = directions[0].clone().applyQuaternion(index.quaternion)
    .add(directions[1].clone().applyQuaternion(little.quaternion)).cross(lateral).normalize();
  const a = new THREE.Vector3(), b = new THREE.Vector3();
  return () => {
    a.copy(directions[0]).applyQuaternion(index.quaternion).projectOnPlane(planeNormal);
    b.copy(directions[1]).applyQuaternion(little.quaternion).projectOnPlane(planeNormal);
    const extension = Math.min(a.length(), b.length());
    const span = a.normalize().sub(b.normalize()).dot(lateral);
    return THREE.MathUtils.smoothstep(span,.55,.80) * THREE.MathUtils.smoothstep(extension,.6,.88);
  };
}

// Distances in wrist space work for both hands, at any wrist rotation. Read
// local pose before skinning so a seek or a paused frame never lags the keys.
function palmResponse(THREE, hand, bones, mesh) {
  const chains = [1, 2, 5].map(id => hand.fingers[id].jointNames.map(name => bones[name]));
  const [thumb, index, little] = chains;
  const palm = mesh.morphTargetDictionary.PalmFan, web = mesh.morphTargetDictionary.ThumbFan;
  if (palm === undefined || web === undefined) throw Error('Missing Natural 6 palm shapes');
  const at = (into, chain) => into.copy(chain[1].position).applyQuaternion(chain[0].quaternion).add(chain[0].position);
  const ip = new THREE.Vector3(), a = new THREE.Vector3(), b = new THREE.Vector3();
  const weights = mesh.morphTargetInfluences;
  return () => {
    at(a, index);
    at(b, little);
    ip.copy(thumb[2].position).applyQuaternion(thumb[1].quaternion).add(thumb[1].position)
      .applyQuaternion(thumb[0].quaternion).add(thumb[0].position);
    weights[palm] = THREE.MathUtils.smoothstep(a.distanceTo(b), .062, .089);
    weights[web] = THREE.MathUtils.smoothstep(ip.distanceTo(a), .033, .078);
  };
}

// Natural 5 uses pairs (coverage, morph index) for a flexed knuckle and a loaded pad.
// Resolve at vertices before interpolation so neighbouring fingers never share a morph.
function skinResponse(shader, sculpted) {
  if (sculpted) shader.defines.NATURAL_SIX = 1;
  shader.vertexShader = `
    attribute vec4 _tissue;
    attribute vec4 _plate;
    attribute vec4 _crease;
    varying vec4 vCrease;
    varying vec4 vPlate;
    varying vec4 vTissue;
    varying vec3 vRestMM;
  ` + shader.vertexShader.replace('#include <begin_vertex>', `
    #include <begin_vertex>
    vRestMM = position * 1000.;
    vCrease = vec4((_crease.xy - .5)*36., _crease.zw);
    vPlate = vec4((_plate.xy - .5)*5., _plate.z, _plate.w*8.);
    #ifdef NATURAL_SIX
    // Empty vertices border the root. Interpolating toward (0,0) would
    // project a second, hairline nail across the distal joint.
    if (_plate.w == 0.) vPlate = vec4(0.,-2.5,0.,5.);
    #endif
    vTissue = vec4(_tissue.x, _tissue.x * morphTargetInfluences[int(_tissue.y * 255. + .5)],
                   _tissue.z, _tissue.z * morphTargetInfluences[int(_tissue.w * 255. + .5)]);
  `);
  shader.fragmentShader = `
    varying vec4 vCrease;
    varying vec4 vPlate;
    varying vec4 vTissue;
    varying vec3 vRestMM;
    // Stable, band-limited grain in the rest frame, with no UV seam or screen-space crawl.
    float skinGrain(vec2 p) {
      vec2 i = floor(p), u = fract(p);
      u = u*u*(3.-2.*u);
      vec4 x = fract((i.x + vec4(0,1,0,1))*.1031);
      vec4 y = fract((i.y + vec4(0,0,1,1))*.0973);
      vec4 h = fract((x*y+3.17*x+1.77*y)*33.33);
      h = fract(h*(h+17.7));
      return mix(mix(h.x,h.y,u.x), mix(h.z,h.w,u.x),u.y)-.5;
    }
  ` + shader.fragmentShader.replace('#include <lights_physical_pars_fragment>', `
    #include <lights_physical_pars_fragment>
    // Keep the engine's shadowed lights and GGX highlights. Soften the diffuse
    // terminator more in red than in blue, especially through the thinner tips.
    void skinLight(const in IncidentLight light, const in vec3 pos, const in vec3 N,
                   const in vec3 V, const in vec3 Nc, const in PhysicalMaterial mat,
                   inout ReflectedLight result) {
      RE_Direct_Physical(light, pos, N, V, Nc, mat, result);
      float cosine = dot(N, light.direction);
      #ifdef NATURAL_SIX
      vec3 width = vec3(.42,.30,.245) * (1. + .44*vTissue.z);
      #else
      vec3 width = vec3(.36, .232, .175) * (1. + .36*vTissue.z);
      #endif
      vec3 soft = .5 * (sqrt(vec3(cosine*cosine) + width*width) - abs(cosine));
      result.directDiffuse += light.color * soft * BRDF_Lambert(mat.diffuseColor);
    }
    #undef RE_Direct
    #define RE_Direct skinLight
  `).replace('#include <roughnessmap_fragment>', `
    #include <roughnessmap_fragment>
    vec2 xy = vPlate.xy;
    #ifdef NATURAL_SIX
    // Crown, oval root and a shallower free edge. The two sides taper
    // differently, keeping the plate continuous around the rounded tip.
    xy.x += .014*xy.y;
    vec2 edge = abs(xy * vec2(1. + .028*xy.y + .048*xy.y*xy.y, 1.));
    float exponent = mix(2.24,3.05,smoothstep(-.66,.64,xy.y));
    float radius = pow(dot(pow(edge,vec2(exponent)),vec2(1.)),1./exponent);
    #else
    vec2 edge = abs(xy * vec2(1.+.065*xy.y, 1.));
    float radius = pow(dot(edge*edge,edge),1./3.);
    #endif
    float sdf = (radius-1.)*vPlate.w;
    float aa = clamp(.87*fwidth(sdf), .13, .64);
    float dorsal = smoothstep(.34,.89,vPlate.z);
    float nail = (1.-smoothstep(-aa,aa,sdf))*dorsal;
    float cuticle = exp(-pow(abs(sdf+.035)/(.22+aa),2.))*dorsal;
    float rim = smoothstep(.72,.90,xy.y+.29*xy.x*xy.x);
    float moon = 1.-smoothstep(-.88,-.66,xy.y+.50*xy.x*xy.x);
    float taut = vTissue.y;
    float press = vTissue.w;
    #ifdef NATURAL_SIX
    vec2 st = vRestMM.xz + vRestMM.y*vec2(.43,.73);
    float footprint = max(length(dFdx(st)), length(dFdy(st)));
    float grain = (.7*skinGrain(st*1.88)+.3*skinGrain(st*3.87)) * (1.-smoothstep(.15,.60,footprint)) * (1.-nail);
    float warmth = skinGrain(st*.074)+.43*skinGrain(st*.228);
    diffuseColor.rgb *= vec3(1.072, 1.17, 1.155) + warmth*vec3(.027,.033,.022)
      + taut*vec3(.052,.13,.112) + vTissue.z*vec3(.105,.016,.051);
    diffuseColor.rgb *= 1.+.049*grain;
    // Replace the painted cuticle in the shared base map, including its old
    // highlight outside the new plate. Blend back into the real fingertip.
    float root = 1.-smoothstep(-1.,-.35,xy.y);
    float fold = dorsal*(1.-smoothstep(.4+.70*root,2.40+1.54*root,sdf));
    vec3 nailSkin = vec3(.724,.345,.237)+warmth*vec3(.04,.028,.016);
    diffuseColor.rgb = mix(diffuseColor.rgb,nailSkin,.96*fold);
    float line = xy.y+.22*xy.x*xy.x + .014*warmth;
    rim = smoothstep(.778-aa*.11,.876+aa*.11,line);
    moon = 1.-smoothstep(-.87,-.60,xy.y+.49*xy.x*xy.x);
    float side = smoothstep(.45,.97,abs(xy.x));
    vec3 bed = mix(vec3(.748,.325,.334),vec3(.96,.532,.48),.48+.28*xy.y);
    bed *= 1.-.14*side;
    bed = mix(bed,vec3(.99,.842,.748),.75*rim+.23*moon);
    bed = mix(bed,vec3(.97,.65,.55),press*(.07+.22*smoothstep(-.5,.6,xy.y)));
    float lip = cuticle*(1.-smoothstep(.5,.92,xy.y));
    diffuseColor.rgb = mix(diffuseColor.rgb,bed,.96*nail);
    diffuseColor.rgb *= 1.-.14*lip;
    roughnessFactor = mix(mix(clamp(roughnessFactor*.81-.045*taut+.094*grain,.45,.70),.54,fold), .274+.079*side, nail);
    #else
    diffuseColor.rgb *= vec3(1.025, 1.165, 1.236);
    diffuseColor.rgb *= vec3(1.) + vTissue.x * vec3(.035,.012,.004)
                        + taut * vec3(.024,.116,.098) + vTissue.z * vec3(.08,.005,.06);
    vec3 bed = mix(vec3(.79,.40,.416), vec3(.94,.72,.65), .83*rim+.34*moon);
    diffuseColor.rgb = mix(diffuseColor.rgb, bed, .89*nail);
    diffuseColor.rgb = mix(diffuseColor.rgb, vec3(.95,.67,.60), press*(.04+.31*nail));
    diffuseColor.rgb *= 1.-.065*cuticle;
    vec2 st = vRestMM.xz + vRestMM.y*vec2(.43,.73);
    float footprint = max(length(dFdx(st)), length(dFdy(st)));
    float grain = skinGrain(st*1.53) * (1.-smoothstep(.24,.80,footprint)) * (1.-nail);
    diffuseColor.rgb *= 1.+.056*grain;
    roughnessFactor = mix(clamp(roughnessFactor*.85 - .055*taut + .09*grain, .43, .72), .30, nail);
    #endif
  `).replace('#include <clearcoat_normal_fragment_begin>', `
    // Surface gradient from a rounded bed and shallow nail fold, in millimetres.
    #ifdef NATURAL_SIX
    float relief = nail*(.26-.21*xy.x*xy.x-.135*xy.y*xy.y)-lip*.052+grain*.023;
    relief += .056*exp(-pow(abs(sdf-.46)/(.41+aa),2.))*dorsal*(1.-rim);
    #else
    float relief = nail*(.16-.16*xy.x*xy.x)-cuticle*.054 + grain*.022;
    #endif
    // Small interrupted rolls across relaxed, dorsal skin. Stretch and flatten
    // each patch with its own joint. Suppress detail below screen resolution.
    vec2 crease = vCrease.xy;
    crease.y = (crease.y+.033*crease.x*crease.x+.38*skinGrain(crease*.37)) / (1.+.39*taut);
    vec2 foldUV = crease*vec2(.33,1.02)+vCrease.w*47.;
    float visible = 1.-smoothstep(.48,1.3,length(fwidth(foldUV)));
    float rolls = skinGrain(foldUV)+.39*skinGrain(foldUV*1.66+vec2(0.,.21*crease.x));
    relief += .084*rolls*visible*smoothstep(.14,.88,vCrease.z)*(1.-.87*taut);
    vec3 sx = dFdx(-vViewPosition)*1000., sy = dFdy(-vViewPosition)*1000.;
    vec3 r1 = cross(sy, normal), r2 = cross(normal, sx);
    float det = dot(sx, r1);
    vec3 gradient = (r1*dFdx(relief)+r2*dFdy(relief))*sign(det)/max(abs(det),.00001);
    normal = normalize(normal - gradient/max(1., length(gradient)*3.));
    #include <clearcoat_normal_fragment_begin>
  `).replace('#include <lights_fragment_end>', `
    #include <lights_fragment_end>
    #ifdef NATURAL_SIX
    // Broad studio strip reflected by the curved keratin. Drive the sheen
    // with the actual view/normal so it rolls away when the wrist turns.
    vec3 reflection = reflect(-normalize(vViewPosition),normal);
    float ribbon = exp(-pow(abs(reflection.x+.16*reflection.y-.16)/.115,2.)
                       -pow(abs(reflection.y-.57)/.53,2.));
    reflectedLight.indirectSpecular += .135*nail*ribbon*vec3(1.,.94,.91);
    #endif
  `);
}

export async function setupCorrectives(THREE, model, manifest, bones, rest, assetUrl, photoSurface = false, resolveURL = url => url) {
  const specs = manifest.surfaceCorrectives?.hands;
  if (!specs) return () => {};
  const textureLoader = new THREE.TextureLoader();
  const setups = [];
  for (const [side, spec] of Object.entries(specs)) {
    const mesh = model.getObjectByName(spec.meshName);
    if (!mesh?.isSkinnedMesh || !mesh.morphTargetDictionary) throw Error('Missing corrective mesh ' + spec.meshName);
    const wrinkle = spec.wrinkle;
    const sculpted = manifest.appearance === 'natural6';
    const responsive = sculpted || manifest.appearance === 'natural5';
    if (responsive && !['_tissue','_plate','_crease'].every(name => mesh.geometry.hasAttribute(name))) {
      throw Error('Skin attributes missing on ' + spec.meshName);
    }
    const detailed = photoSurface && manifest.revision === 'blender-hands-v8';
    const surface = 'skin-' + side.toLowerCase() + '-dorsal-';
    const files = [detailed ? surface+'flex.png' : wrinkle.flexedNormal, ...wrinkle.maskTextures];
    if (detailed) files.push(surface+'rest.png',surface+'color.png');
    const textures = await Promise.all(files.map(async file => {
      const url = new URL(file, assetUrl);
      if (detailed && file.startsWith(surface)) url.search = 'v=photo1';
      const texture = await textureLoader.loadAsync(resolveURL(url.href));
      texture.flipY = false;
      texture.colorSpace = THREE.NoColorSpace;
      return texture;
    }));
    const material = mesh.material;
    if (!material.normalMap) throw Error('Missing neutral joint normal map');
    const count = wrinkle.maskTextures.length;
    if (detailed) {
      const albedo = textures.pop();
      albedo.colorSpace = THREE.SRGBColorSpace;
      material.map.dispose();
      material.map = albedo;
      const neutral = textures.pop();
      material.normalMap.dispose();
      material.normalMap = neutral;
      material.color.setRGB(.84, .82, .84);
    }
    const weightVectors = Array.from({length: count}, () => new THREE.Vector3());
    const uniforms = {flexedNormal: {value: textures[0]}};
    const spread = detailed ? spreadReader(THREE, manifest.hands[side], bones) : null;
    for (let i = 0; i < count; i++) {
      uniforms['jointMask' + i] = {value: textures[i + 1]};
      uniforms['jointWeights' + i] = {value: weightVectors[i]};
    }
    const declarations = ['uniform sampler2D flexedNormal;'];
    if (spread) {
      uniforms.fingerSpread = {value:0};
      declarations.push('uniform float fingerSpread; varying float vHandBack;');
    }
    const terms = [];
    for (let i = 0; i < count; i++) {
      declarations.push(`uniform sampler2D jointMask${i}; uniform vec3 jointWeights${i};`);
      terms.push(`dot(texture2D(jointMask${i},vNormalMapUv).rgb,jointWeights${i})`);
    }
    const needle = 'vec3 mapN = texture2D( normalMap, vNormalMapUv ).xyz * 2.0 - 1.0;';
    if (!THREE.ShaderChunk.normal_fragment_maps.includes(needle)) throw Error('Unsupported normal map shader');
    const normalCode = THREE.ShaderChunk.normal_fragment_maps.replace(needle, `
      float wrinkleWeight = clamp(${terms.join('+')},0.0,1.0);
      ${spread ? 'wrinkleWeight = mix(wrinkleWeight, fingerSpread, vHandBack);' : ''}
      vec3 mapN = mix(texture2D(normalMap,vNormalMapUv).xyz,
                      texture2D(flexedNormal,vNormalMapUv).xyz,wrinkleWeight)*2.0-1.0;
      #ifdef NATURAL_SIX
      // Remove the baked plate's old ridge. Only the new bed supplies relief here.
      mapN = mix(mapN, vec3(0.,0.,1.), fold);
      #endif`);
    material.onBeforeCompile = shader => {
      Object.assign(shader.uniforms, uniforms);
      if (spread) {
        shader.vertexShader = 'varying float vHandBack;\n' + shader.vertexShader.replace('#include <begin_vertex>', `
          #include <begin_vertex>
          vHandBack = smoothstep(.006,.024,-position.z) * (1.0-smoothstep(.070,.085,-position.z))
                    * smoothstep(.12,.78,normal.y);`);
      }
      shader.fragmentShader = declarations.join('\n') + '\n' +
        shader.fragmentShader.replace('#include <normal_fragment_maps>', normalCode);
      if (responsive) skinResponse(shader, sculpted);
    };
    material.customProgramCacheKey = () => 'piano-wrinkles-' + count + (spread ? '-photo' : '') + (responsive ? '-' + manifest.appearance : '');
    material.needsUpdate = true;
    // Register extra textures so the inspector's existing model disposal releases them.
    textures.forEach((texture, i) => material['jointDetailTexture' + i] = texture);
    const palm = sculpted ? palmResponse(THREE, manifest.hands[side], bones, mesh) : null;
    setups.push({mesh, spec, weightVectors, uniforms, spread, palm});
  }
  const delta = new THREE.Quaternion();
  return () => {
    for (const {mesh, spec, weightVectors, uniforms, spread, palm} of setups) {
      palm?.();
      if (spread) uniforms.fingerSpread.value = spread();
      weightVectors.forEach(vector => vector.set(0, 0, 0));
      spec.targets.forEach((target, i) => {
        delta.copy(rest[target.jointName]).invert().multiply(bones[target.jointName].quaternion).normalize();
        const value = flexWeight(delta, target.axisLocal, target.angleRangeDeg);
        const index = mesh.morphTargetDictionary[target.name];
        if (index === undefined) throw Error('Missing morph target ' + target.name);
        mesh.morphTargetInfluences[index] = value;
        weightVectors[Math.floor(i / 3)].setComponent(i % 3, value);
      });
    }
  };
}
