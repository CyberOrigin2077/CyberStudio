// The hand's reflection in glazed, lacquered and polished things. The studio's reflections come
// from a fixed picture of the softboxes, so the hand is added as a set of capsules, one per link.
import * as T from '../vendor/three/three.module.js';
import { hook } from './studio.js';

export const LINKS = 18;
/** Uniforms shared by everything that mirrors the hand; play.js keeps them up to date. */
export const mirror = {
  handA: { value: Array.from({ length: LINKS }, () => new T.Vector4(9, 9, 9, 0)) },
  handB: { value: Array.from({ length: LINKS }, () => new T.Vector3(9, 9, 9)) },
  handBall: { value: new T.Vector4() },          // round all of them, to skip most pixels
};
const ball = new T.Box3(), mid = new T.Vector3();
export function reflect(play) {
  ball.makeEmpty();
  play.capsules.forEach((c, i) => {
    mirror.handA.value[i].set(c.A.x, c.A.y, c.A.z, c.r); mirror.handB.value[i].copy(c.B);
    ball.expandByPoint(c.A); ball.expandByPoint(c.B);
  });
  ball.getCenter(mid);
  mirror.handBall.value.set(mid.x, mid.y, mid.z, play.hand.root.visible ? ball.min.distanceTo(ball.max) / 2 + .02 : 0);
}

/** GLSL: `handIn(origin, direction, blur)` in world space. x = how much the hand hides of a reflection, yzw = its own light. */
export const HAND_IN = `
      uniform vec4 handA[${LINKS}], handBall; uniform vec3 handB[${LINKS}];
      vec4 handIn(vec3 o, vec3 d, float blur) {
        vec3 m = handBall.xyz - o; float near = dot(m, d);
        if (near < -handBall.w || dot(m, m) - near * near > handBall.w * handBall.w) return vec4(0.);
        float cover = 0.; vec3 n = vec3(0.);
        for (int i = 0; i < ${LINKS}; i++) {
          vec3 a = handA[i].xyz - o, b = handB[i] - handA[i].xyz;
          float dd = dot(b, b), db = dot(d, b), da = dot(d, a), q = max(dd - db * db, 1e-9);
          float u = clamp((da * db - dot(a, b)) / q, 0., 1.), t = max(da + u * db, 0.);
          vec3 g = o + d * t - handA[i].xyz - b * u;
          float w = t * blur + .0006, c = (1. - smoothstep(handA[i].w - w, handA[i].w + w, length(g))) * smoothstep(0., .0015, t);
          if (c > cover) { cover = c; n = g; }
        }
        n = normalize(n + 1e-6);
        return vec4(cover, vec3(.075, .078, .083) * (.35 + .4 * max(0., n.y) + 1.1 * max(0., dot(n, vec3(-.46, .74, .49)))));
      }`;

/** For any material: the hand shows in its clear coat if it has one, else in the surface itself. `blur` grows with roughness. */
export const mirrorHook = (blur = .06) => {
  const own = { handBlur: { value: blur } };
  return hook('hand-mirror', s => {
    Object.assign(s.uniforms, mirror, own);
    s.vertexShader = 'varying vec3 vMirror;\n' + s.vertexShader.replace('#include <project_vertex>', '#include <project_vertex>\nvMirror = (modelMatrix * vec4(transformed, 1.)).xyz;');
    s.fragmentShader = `varying vec3 vMirror; uniform float handBlur;${HAND_IN}\n` + s.fragmentShader.replace('#include <lights_fragment_maps>', `#include <lights_fragment_maps>
        {
          vec4 h = handIn(vMirror, inverseTransformDirection(reflect(-geometryViewDir, normal), viewMatrix), handBlur);
          #ifdef USE_CLEARCOAT
            clearcoatRadiance = mix(clearcoatRadiance, h.yzw, h.x);
          #else
            radiance = mix(radiance, h.yzw, h.x);
          #endif
        }`);
  });
};
