// Materials and textile motion adapted from the CyberOrigin website's hand viewer
// (dex-finish.js / hero-dex-rig.js), tuned for this studio's exposure.
import * as T from '../vendor/three/three.module.js';

export function dexFinish(original) {
  const knit = original.name === 'Stretch knit';
  if (knit || original.name === 'Twill') {
    const mat = T.MeshStandardMaterial.prototype.copy.call(new T.MeshPhysicalMaterial(), original);
    if (knit) mat.color.setRGB(1.8, 1.81, 1.84);
    else mat.color.setRGB(3.0, 3.05, 3.12);
    mat.roughness = knit ? .9 : .65;
    mat.metalness = 0;
    mat.sheen = knit ? .6 : .32;
    mat.sheenColor.setHex(knit ? 0x696d74 : 0x5e6268);
    mat.sheenRoughness = knit ? .83 : .65;
    mat.map.anisotropy = mat.normalMap.anisotropy = 8;
    mat.envMapIntensity = .6;
    return mat;
  }
  const mat = original.clone();
  if (mat.name === 'Gunmetal') { mat.color.setRGB(.061, .067, .074); mat.roughness = .34; mat.metalness = .68; }
  if (mat.name === 'Silver') { mat.color.setRGB(.43, .44, .47); mat.roughness = .27; mat.metalness = .81; }
  mat.envMapIntensity = 1.1;
  return mat;
}

/** Drive the knit folds from the finger and wrist angles (degrees). */
export function curlStrain(a, grip, strain) {
  const r = Math.PI / 180;
  grip.value = Math.min(1, (Math.abs(a[9]) + Math.abs(a[13]) + Math.abs(a[17]) + Math.abs(a[21])) / 180);
  strain.value.set(4 * a[1] * r, 5 * a[0] * r);
}

// The knit is skinned in metres. Fold it in bind space so the creases travel with the
// yarn; use the same displacement for the light and camera passes.
export function textileMotion(mesh, grip, strain) {
  if (mesh.material.name !== 'Stretch knit') return;
  const uniforms = { flex: grip, strain };
  const code = `
    float cuff = smoothstep(-.033,-.018,position.y) * (1.-smoothstep(.014,.047,position.y));
    float web = smoothstep(.034,.069,position.y) * (1.-smoothstep(.072,.097,position.y));
    float tension = clamp(dot(position.xz, strain)*19.,-.72,.72);
    float pinch = cuff * (.32 + .48*flex + tension) + web * flex * .52;
    float line = dot(position,vec3(54.,637.,88.)) + 1.55*sin(position.x*97.+position.z*60.) + .92*tension + flex;
    float wave = sin(line) + .22*sin(2.*line+.48);
    vec3 delta = normal * (.00057 * pinch * wave);
    vec3 slope = vec3(.055,.35,.048) * pinch * (cos(line)+.44*cos(2.*line+.48));`;
  function deform(shader, depth = false) {
    Object.assign(shader.uniforms, uniforms);
    shader.vertexShader = 'uniform float flex; uniform vec2 strain;\n' + shader.vertexShader
      .replace('#include <uv_vertex>', `#include <uv_vertex>\n${code}`)
      // Cast from slightly inside: where the thumb folds the cloth, it would black itself out.
      .replace('#include <begin_vertex>', `#include <begin_vertex>\ntransformed += delta${depth ? ' - normal * .0022' : ''};`);
    if (depth) return;
    shader.vertexShader = shader.vertexShader.replace('#include <beginnormal_vertex>', `#include <beginnormal_vertex>
      objectNormal = normalize(objectNormal - slope + normal * dot(normal, slope));
      vec2 warp = vec2(.00038*tension, .00094*wave) * pinch;
      vMapUv += warp; vNormalMapUv += warp;`);
  }
  const depth = new T.MeshDepthMaterial({ depthPacking: T.RGBADepthPacking });
  depth.customProgramCacheKey = () => 'knit-folds';
  depth.onBeforeCompile = shader => deform(shader, true);
  mesh.customDepthMaterial = depth;
  return shader => deform(shader);
}

// RGB stores hemisphere occlusion at open, half and full grip in bind-vertex order.
export function shadeDex(shader, grip) {
  shader.uniforms.grip = grip;
  shader.vertexShader = `attribute vec3 _bentao;
    uniform float grip;
    varying float cavity;
    varying vec3 restPoint;
  ` + shader.vertexShader.replace('#include <begin_vertex>', `#include <begin_vertex>
    restPoint = position;
    cavity = mix(mix(_bentao.r, _bentao.g, min(2.*grip,1.)), _bentao.b, max(2.*grip-1.,0.));`);
  shader.fragmentShader = `varying float cavity;
    varying vec3 restPoint;
  ` + shader.fragmentShader
    .replace('#include <roughnessmap_fragment>', `#include <roughnessmap_fragment>
      #if defined(USE_MAP) && defined(USE_NORMALMAP)
        float yarn = smoothstep(.006, .029, sampledDiffuseColor.r);
        diffuseColor.rgb *= mix(.83, 1.18, yarn);
        roughnessFactor = clamp(roughnessFactor + .08 - .14 * yarn, .48, .99);
      #elif !defined(USE_MAP)
        vec2 metalUV = vec2(dot(restPoint,vec3(154.,297.,83.)), dot(restPoint,vec3(1850.,-641.,823.)));
        vec2 footprint = fwidth(metalUV);
        float row = floor(metalUV.y);
        float seed = fract(sin(row*37.71)*1045.19);
        float cut = abs(fract(metalUV.y)-.5);
        float scratch = smoothstep(.76,.94,seed) * (1.-smoothstep(.01,.08+footprint.y,cut))
          * smoothstep(.2,.85,sin(metalUV.x*5.+seed*42.)) * (1.-smoothstep(.23,.9,footprint.y));
        float brush = sin(6.283*metalUV.y+sin(metalUV.x)) * (1.-smoothstep(.18,.55,footprint.y));
        float satin = sin(13.7*metalUV.x)*sin(4.8*metalUV.y) * (1.-smoothstep(.13,.61,footprint.y));
        roughnessFactor = clamp(roughnessFactor + .035*brush + .025*satin + .14*scratch + .085*cavity,.19,1.);
        diffuseColor.rgb *= 1.+.14*scratch+.023*satin;
      #endif`)
    .replace('#include <aomap_fragment>', `#include <aomap_fragment>
      // The still render traces occlusion itself; keep only what its shadow maps are too coarse for.
      float access = 1. - mix(.86, .3, still) * smoothstep(.015, .86, cavity);
      reflectedLight.indirectDiffuse *= access;
      reflectedLight.indirectSpecular *= access;
      reflectedLight.directDiffuse *= mix(mix(.35, .8, still), 1., access);`);
}

/** Where the forearm is cut off, on the palm link's X axis (metres). A solid cap closes it there. */
export const CUT = -.155;
export function sleeve(mesh, toPalm) {
  const p = mesh.geometry.attributes.position, along = new Float32Array(p.count), v = new T.Vector3(), m = toPalm.clone().multiply(mesh.matrixWorld);
  for (let i = 0; i < p.count; i++) along[i] = v.fromBufferAttribute(p, i).applyMatrix4(m).x - CUT;
  mesh.geometry.setAttribute('along', new T.BufferAttribute(along, 1));
  const vary = s => { s.vertexShader = 'attribute float along; varying float vAlong;\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvAlong = along;'); };
  const depth = new T.MeshDepthMaterial({ depthPacking: T.RGBADepthPacking });
  depth.customProgramCacheKey = () => 'sleeve';
  depth.onBeforeCompile = s => {
    vary(s);
    s.fragmentShader = 'varying float vAlong;\n' + s.fragmentShader.replace('#include <map_fragment>', 'if (vAlong < 0.) discard;');
  };
  mesh.customDepthMaterial = depth;
  return s => {
    vary(s);
    s.fragmentShader = 'varying float vAlong;\n' + s.fragmentShader.replace('#include <color_fragment>', '#include <color_fragment>\nif (vAlong < 0.) discard;');
  };
}
