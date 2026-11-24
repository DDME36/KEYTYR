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

export async function setupCorrectives(THREE, model, manifest, bones, rest, assetUrl, photoSurface = false) {
  const specs = manifest.surfaceCorrectives?.hands;
  if (!specs) return () => {};
  const textureLoader = new THREE.TextureLoader();
  const setups = [];
  for (const [side, spec] of Object.entries(specs)) {
    const mesh = model.getObjectByName(spec.meshName);
    if (!mesh?.isSkinnedMesh || !mesh.morphTargetDictionary) throw Error('Missing corrective mesh ' + spec.meshName);
    const wrinkle = spec.wrinkle;
    const detailed = photoSurface && manifest.revision === 'blender-hands-v8';
    const surface = 'skin-' + side.toLowerCase() + '-dorsal-';
    const files = [detailed ? surface+'flex.png' : wrinkle.flexedNormal, ...wrinkle.maskTextures];
    if (detailed) files.push(surface+'rest.png',surface+'color.png');
    const textures = await Promise.all(files.map(async file => {
      const url = new URL(file, assetUrl);
      if (detailed && file.startsWith(surface)) url.search = 'v=photo1';
      const texture = await textureLoader.loadAsync(url.href);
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
                      texture2D(flexedNormal,vNormalMapUv).xyz,wrinkleWeight)*2.0-1.0;`);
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
    };
    material.customProgramCacheKey = () => 'piano-wrinkles-' + count + (spread ? '-photo' : '');
    material.needsUpdate = true;
    // Register extra textures so the inspector's existing model disposal releases them.
    textures.forEach((texture, i) => material['jointDetailTexture' + i] = texture);
    setups.push({mesh, spec, weightVectors, uniforms, spread});
  }
  const delta = new THREE.Quaternion();
  return () => {
    for (const {mesh, spec, weightVectors, uniforms, spread} of setups) {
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
