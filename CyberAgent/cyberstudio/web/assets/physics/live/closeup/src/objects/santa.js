// Santa jar: a slip-cast, hand-painted cookie jar. +Z faces the viewer; the hat falls to the
// viewer's left. The mesh carries what the glaze needs to know (see tools/export/santa.py):
// vertex colour R = glaze pooled in a groove, G = open to the sky, B = distance to the next
// colour, A = how convex the clay is there.
import * as T from '/assets/salon/three.js';
import { clawAt, pinchAt, pose } from '../grips.js';
import { hook } from '../studio.js';

const CAPS = 18;                                 // links of the hand, for its reflection in the glaze
const mirror = {
  handA: { value: Array.from({ length: CAPS }, () => new T.Vector4(9, 9, 9, 0)) },
  handB: { value: Array.from({ length: CAPS }, () => new T.Vector3(9, 9, 9)) },
  handBall: { value: new T.Vector4() },          // round all of them, to skip most pixels
};

// Per glaze: where it pools, where it thins, and how much the brush shows.
const GLAZE = {
  White: { deep: [.52, .53, .49], thin: [.86, .82, .75], brush: .035 },
  Red: { deep: [.24, .0015, .002], thin: [.62, .035, .016], brush: .16 },
  Green: { deep: [.0015, .024, .006], thin: [.02, .15, .035], brush: .2 },
  Peach: { deep: [.60, .185, .115], thin: [.87, .47, .35], brush: .05 },
  Brown: { deep: [.006, .003, .0025], thin: [.055, .022, .013], brush: .2 },
  Gold: { deep: [.42, .2, .035], thin: [.86, .6, .21], brush: .08 },
  Black: { deep: [.002, .002, .002], thin: [.01, .01, .01], brush: .1 },
};

const NOISE = `
  float grain(vec3 i) { i = fract(i * .1031); i += dot(i, i.zyx + 31.32); return fract((i.x + i.y) * i.z); }
  float cloud(vec3 p) {
    vec3 i = floor(p), f = p - i; f = f * f * (3. - 2. * f);
    vec4 a = vec4(grain(i), grain(i + vec3(1, 0, 0)), grain(i + vec3(0, 1, 0)), grain(i + vec3(1, 1, 0)));
    i.z += 1.;
    vec4 b = vec4(grain(i), grain(i + vec3(1, 0, 0)), grain(i + vec3(0, 1, 0)), grain(i + vec3(1, 1, 0)));
    a = mix(a, b, f.z); a.xy = mix(a.xz, a.yw, f.x);
    return mix(a.x, a.y, f.y);
  }
  // Slope of a surface built from a few waves about \`k\` per millimetre.
  vec3 swell(vec3 p, float k) {
    vec3 a = vec3(.62, .55, -.56), b = vec3(-.71, .38, .59), c = vec3(.17, -.93, .33), d = vec3(-.35, -.27, -.9), e = vec3(.88, -.2, .43);
    p += 1.7 / k * sin(p.zxy * k * .37 + 1.1);
    return (a * cos(dot(a, p) * k) + b * cos(dot(b, p) * k * 1.27 + 2.) + c * cos(dot(c, p) * k * .83 + 4.1) + d * cos(dot(d, p) * k * 1.61 + .6) + e * cos(dot(e, p) * k * 1.09 + 3.3)) * .45;
  }`;

function glaze(name) {
  const { deep, thin, brush } = GLAZE[name], own = {
    deep: { value: new T.Color(...deep) }, thinned: { value: new T.Color(...thin) }, brush: { value: brush }, speckled: { value: name === 'White' ? 1 : 0 },
    kind: { value: { Green: 1, Peach: 2, Gold: 3 }[name] ?? 0 },
  };
  return hook('santa-glaze', s => {
    Object.assign(s.uniforms, own, mirror);
    // Slow variation is worked out per vertex: they are less than a millimetre apart.
    s.vertexShader = `varying vec3 vCast, vPlace; varying vec4 vSlow;${NOISE}\n` + s.vertexShader.replace('#include <begin_vertex>', `#include <begin_vertex>
      vCast = position * 1000.; vPlace = (modelMatrix * vec4(position, 1.)).xyz;
      vSlow = vec4(.016 * swell(vCast, .55), cloud(vCast * .085 + 7.));`);
    s.fragmentShader = `varying vec3 vCast, vPlace; varying vec4 vSlow;
      uniform vec3 deep, thinned; uniform float brush, speckled; uniform int kind;
      uniform mat3 normalMatrix;
      uniform vec4 handA[${CAPS}], handBall; uniform vec3 handB[${CAPS}];
      float bare = 0.;
      ${NOISE}
      // What the hand hides of a reflection: x = how much, yzw = its own light.
      vec4 handIn(vec3 o, vec3 d, float blur) {
        vec3 m = handBall.xyz - o; float near = dot(m, d);
        if (near < -handBall.w || dot(m, m) - near * near > handBall.w * handBall.w) return vec4(0.);
        float cover = 0.; vec3 n = vec3(0.);
        for (int i = 0; i < ${CAPS}; i++) {
          vec3 a = handA[i].xyz - o, b = handB[i] - handA[i].xyz;
          float dd = dot(b, b), db = dot(d, b), da = dot(d, a), q = max(dd - db * db, 1e-9);
          float u = clamp((da * db - dot(a, b)) / q, 0., 1.), t = max(da + u * db, 0.);
          vec3 g = o + d * t - handA[i].xyz - b * u;
          float w = t * blur + .0006, c = (1. - smoothstep(handA[i].w - w, handA[i].w + w, length(g))) * smoothstep(0., .0015, t);
          if (c > cover) { cover = c; n = g; }
        }
        n = normalize(n + 1e-6);
        return vec4(cover, vec3(.075, .078, .083) * (.35 + .4 * max(0., n.y) + 1.1 * max(0., dot(n, vec3(-.46, .74, .49)))));
      }
      ` + s.fragmentShader
      .replace('#include <color_fragment>', `
        float pool = vColor.r, sky = vColor.g, edge = vColor.b * 4., ridge = vColor.a;
        vec3 q = vCast, foot = fwidth(vCast); float px = max(foot.x, max(foot.y, foot.z));
        float broad = vSlow.w, fine = cloud(q * vec3(.31, .9, .31) + 3.);
        vec3 tone = diffuseColor.rgb;
        if (kind == 2) {            // a breath of blush on the cheeks and nose
          vec3 c = vec3(abs(q.x), q.y, q.z) - vec3(23., 113.5, 52.);
          tone = mix(tone, vec3(.78, .215, .15), .42 * exp(-dot(c, c) / 95.) + .3 * smoothstep(7., 0., length(q - vec3(0., 116., 69.))));
        }
        float thick = clamp(pool * (kind == 2 ? .72 : 1.05) + (broad - .5) * brush * 1.6 + (fine - .5) * brush - ridge * .35, -1., 1.);
        diffuseColor.rgb = thick > 0. ? mix(tone, deep, thick) : mix(tone, thinned, -thick);
        if (kind == 1 && q.y < 9.) { // the foot ring is wiped clean of glaze before firing, the hollow inside it is glazed white
          float r = length(q.xz), wobble = cloud(q * .16) - .5, tooth = cloud(q * .8) - .5;
          float line = 2.6 + 1.1 * wobble + .25 * tooth, inner = 1. - smoothstep(36.2 - px, 36.9 + px, r + .5 * tooth);
          float wiped = 1. - smoothstep(line - .15 - px, line + .15 + px, q.y), outer = smoothstep(45. - px, 45.6 + px, r + 1.4 * wobble + .4 * tooth);
          bare = wiped * (1. - inner) * (1. - outer);
          diffuseColor.rgb = mix(diffuseColor.rgb, mix(vec3(.80, .775, .725), vec3(.50, .49, .43), smoothstep(30., 36.5, r) * .8), inner);
          float roll = smoothstep(line + 1.3, line, q.y) * (1. - bare) * (1. - inner);
          diffuseColor.rgb = mix(diffuseColor.rgb, deep, roll * .7);
          vec3 clay = vec3(.70, .635, .54) * (.84 + .16 * cloud(q * .5) + .16 * cloud(q * 2.3));
          diffuseColor.rgb = mix(diffuseColor.rgb, clay, bare);
        }
        if (kind == 0 && speckled > .5 && px < .5) { // a few specks of iron from the clay
          vec3 cell = floor(q / 3.), at = vec3(grain(cell + 3.), grain(cell + 11.), grain(cell + 23.));
          float size = .1 + .16 * at.y;
          diffuseColor.rgb = mix(diffuseColor.rgb, vec3(.24, .17, .11), step(.86, grain(cell + 41.)) * .75 * (1. - smoothstep(size - px * .5, size + px, length(q - (cell + .2 + .6 * at) * 3.))) * min(1., .22 / px));
        }`)
      .replace('#include <roughnessmap_fragment>', `#include <roughnessmap_fragment>
        roughnessFactor = mix(roughnessFactor + (broad - .5) * .1, .93, bare);
        if (kind == 3) roughnessFactor += .16 * smoothstep(.45, .9, fine) + .1 * pool;`)
      .replace('#include <clearcoat_normal_fragment_begin>', `#include <clearcoat_normal_fragment_begin>
        {
          vec3 lean = vSlow.xyz + .010 * swell(q + 20., 1.5) * (1. - smoothstep(.5, 2., px));
          if (px < .6) lean += .006 * swell(q + 50., 5.2) * (1. - smoothstep(.15, .6, px));
          if (bare > 0. && px < .5) lean += bare * .22 * (vec3(cloud(q * 2.6), cloud(q * 2.6 + 9.), cloud(q * 2.6 + 17.)) - .5) * (1. - smoothstep(.1, .5, px));
          lean = normalMatrix * lean;
          normal = normalize(normal - lean + normal * dot(lean, normal));
          #ifdef USE_CLEARCOAT
            clearcoatNormal = normal;
          #endif
        }`)
      .replace('#include <lights_physical_fragment>', `#include <lights_physical_fragment>
        #ifdef USE_CLEARCOAT
          material.clearcoat *= 1. - bare;
          material.clearcoatRoughness = clamp(material.clearcoatRoughness + .03 * (broad - .4) + .05 * pool, .02, 1.);
        #endif`)
      .replace('#include <lights_fragment_maps>', `#include <lights_fragment_maps>
        {
          float shut = mix(.3, 1., smoothstep(.05, .8, sky));
          vec3 away = inverseTransformDirection(reflect(-geometryViewDir, normal), viewMatrix);
          radiance *= shut;
          #ifdef USE_CLEARCOAT
            vec4 h = handIn(vPlace, away, .06);
            clearcoatRadiance = mix(clearcoatRadiance, h.yzw, h.x) * shut;
          #else
            vec4 h = handIn(vPlace, away, .2);
            radiance = mix(radiance, h.yzw, h.x);
          #endif
        }`);
  });
}

// Thumb at the left temple, four fingers over the brim on the right, palm on the crown. The
// face stays free, and the open hand clears the brim all the way down.
const CROWN = {
  start: pose({ wrist: [21, 19], thumb: [-66, -46, 0, -10, -25], index: [2, 9.4, 26, -28], middle: [5, 2, 28, -36], ring: [13, -6, 26, -12], little: [15, -13.5, 14, -6] }),
  goal: pose({ wrist: [21, 19], thumb: [-76, -40, 50, -10, -60], index: [-59, 9, 92, -60], middle: [-59, 2, 92, -60], ring: [-59, -5, 92, -60], little: [-59, -11, 92, -60] }),
};
const curl = k => [-80 * k, 0, 100 * k, -60 * k];
const unit = (...a) => a.map(x => x / Math.hypot(...a));       // a hinge axis must be exactly one long, or the hand never counts as still

export default {
  key: 'santa', name: 'Santa jar', url: 'assets/objects/santa.glb',
  tips: {
    hold: 'Five fingers close over the hat and lift the whole jar.',
    pinch: 'Pinch the tip of the hat and the jar sways. Pinch his fist and he hangs sideways.',
    touch: 'The fingertips glide over the glaze, rise at the brim and follow the beard.',
  },
  mass: 1.1, scale: .13, snap: .035,
  view: { yaw: .06, pitch: .16, dist: .84, target: [0, .126, 0] },
  lifted: { yaw: .1, pitch: .1, dist: .92, target: [0, .162, 0] },
  body: { com: [0, .072, 0], bounce: .12, upright: 7 },
  grips: [
    clawAt({ at: [.0035, .1609, .0089], palm: [-.5334, -.8455, .0233], fingers: [.8455, -.5322, .0429], radius: .025, ...CROWN, approach: [0, -1, 0], seat: .014, hover: .03, lift: .055 }),
    // By the fold of the hat, to one side of the centre of gravity, so it leans and sways. It turns
    // on the line between the two fingertips, which therefore stay in touch.
    pinchAt({
      at: [-.0405, .1772, -.0084], axis: [.1, -.19, .977], dir: [.403, -.89, -.214], width: .0383, wrist: [31, 0], others: { middle: curl(.78), ring: curl(.88), little: curl(.92) },
      hz: 1.6, damp: .3, pivot: [-.0402, .172, -.0015], hinge: { axis: unit(-.206, -.123, .971), free: 1, drag: 1.7 },
      lift: .07, lifted: { yaw: .1, pitch: .1, dist: .94, target: [-.005, .176, 0] },
    }),
    // By the fist he holds out: the weight swings right round about the forearm. The index
    // finger starts on his thumb and closes the last two millimetres once that has turned away.
    pinchAt({
      at: [.0733, .0945, .0533], axis: [-.755, -.181, .63], dir: [.2025, -.9785, -.0385], width: .0291, tripod: true, wrist: [46, 0], others: { ring: curl(.32), little: curl(.32) },
      hz: 1.6, damp: .3, pivot: [.0651, .088, .053], hinge: { axis: unit(.081, .151, .985), free: 1, drag: 1.8 }, squeeze: { finger: 'index', depth: .0021, after: .25, time: .3 },
      lift: .085, lifted: { yaw: .1, pitch: .1, dist: .88, target: [.04, .142, 0] },
    }),
  ],
  stroke: { smooth: .01, tilt: 22 },
  finish(m) {
    // Colour under glass: the clear coat does the shining, the coloured layer below hardly any.
    if (m.name !== 'Gold') { m.clearcoat = 1; m.clearcoatRoughness = .045; m.specularIntensity = .12; }
    else m.envMapIntensity = 1.3;
  },
  build({ root }) {
    const hooks = new Map(), ball = new T.Box3(), mid = new T.Vector3();
    root.traverse(o => {
      if (!o.isMesh) return;
      hooks.set(o, glaze(o.material.name));
      // Shadows need the real mesh: a simplified one pokes out of the narrow grooves.
      o.geometry.userData.coarse = { start: o.geometry.index.count, count: 0 };
    });
    return {
      hooks,
      update(dt, play) {
        const seen = play.hand.root.visible;
        ball.makeEmpty();
        play.capsules.forEach((c, i) => {
          mirror.handA.value[i].set(c.A.x, c.A.y, c.A.z, c.r); mirror.handB.value[i].copy(c.B);
          ball.expandByPoint(c.A); ball.expandByPoint(c.B);
        });
        ball.getCenter(mid);
        mirror.handBall.value.set(mid.x, mid.y, mid.z, seen ? ball.min.distanceTo(ball.max) / 2 + .02 : 0);
        return false;
      },
    };
  },
};
