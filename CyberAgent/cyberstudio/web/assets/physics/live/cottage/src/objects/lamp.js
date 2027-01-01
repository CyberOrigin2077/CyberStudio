// 球形落地灯: a turned post in matt black lacquer, 1.49 m tall, under a ball of opal glass, with its
// flex trailing behind. Pressing on the glass switches it on and off.
//
// The glass is shown at the exposure of the picture, so that it keeps its shape and its
// reflections; the light it sheds is stronger than that. It reaches things in three ways:
//   the hand       the studio's practical lamp
//   the lamp       its own shader, with the shade the lamp throws on itself baked into the mesh
//   the paper      a pool of light laid on top, with the soft shadows of the lamp and the hand
import * as T from '../../vendor/three/three.module.js';
import { WRAP, palmBasis, pose, wrapAt } from '../grips.js';
import { NOISE } from '../kit/noise.js';
import { HAND_IN, mirror } from '../mirror.js';
import { adopt, hook } from '../studio.js';

const HIGH = 1.285, R = .2;                      // the globe: height of its middle, radius
const { clamp, damp, smoothstep } = T.MathUtils;
const v3 = (...a) => new T.Vector3(...a);

// The globe as a source of light, and the hand in its way.
const BALL = `
  uniform vec3 globeAt, shed;
  // Share of the sky above a surface that a ball fills, weighted by cosine, also when it is half below the horizon.
  // c: cosine to its middle, s2: squared sine of its half angle.
  float ballOver(float c, float s2) {
    if (c * c > s2) return s2 * max(c, 0.);
    float s = sqrt(1. - c * c), x = sqrt(1. / s2 - 1.), y = clamp(-x * c / s, -1., 1.), z = s * sqrt(1. - y * y);
    return max(0., (c * acos(y) - x * z) * s2 + atan(z / x)) * .3183;
  }
  ${HAND_IN}
  // Share of a wide cone that the hand takes up. handIn() is made for sharp reflections: it stops
  // dead at the ball round the hand, and does not grow fainter with distance.
  vec4 handOver(vec3 o, vec3 d, float blur) {
    vec4 h = handIn(o, d, blur);
    vec3 m = handBall.xyz - o; float t = max(dot(m, d), 0.);
    h.x *= smoothstep(1., .5, sqrt(max(dot(m, m) - t * t, 0.)) / max(handBall.w, .001)) * min(1., .08 / (t * blur + .001));
    return h;
  }`;

const FINISH = {
  paint: `
      // Whatever brushes past burnishes the ridges, in strokes along them. The wide discs stick out
      // furthest: here and there their edge has lost its lacquer.
      float strokes = .6 * cloud(vec3(way * 5., q.y * .02 + 3.)) + .4 * cloud(vec3(way * 26., q.y * .3));
      rub = smoothstep(.4, .95, ridge * (.65 + .6 * strokes));
      float bare = smoothstep(80., 88., wide) * smoothstep(0., .12, ridge * (.5 + .85 * strokes) - .99 + .16 * (fine - .5));
      diffuseColor.rgb *= .8 + .4 * broad;
      diffuseColor.rgb = mix(diffuseColor.rgb, vec3(.024, .023, .022), .7 * rub);
      diffuseColor.rgb = mix(diffuseColor.rgb, vec3(.095, .061, .039) * (.7 + .6 * fine), bare);
      rub -= bare;`,
  metal: `
      rub = .5 * ridge;`,
  felt: `
      diffuseColor.rgb *= .7 + .6 * cloud(q * .9);`,
};
/** Lacquer, blackened metal and felt, in the light of the studio and of the globe. */
const coat = (kind, light) => hook('lamp-' + kind, s => {
  Object.assign(s.uniforms, light, mirror);
  s.vertexShader = 'varying vec3 vOwn, vPlace;\n' + s.vertexShader.replace('#include <begin_vertex>', `#include <begin_vertex>
    vOwn = position * 1000.; vPlace = (modelMatrix * vec4(position, 1.)).xyz;`);
  s.fragmentShader = `varying vec3 vOwn, vPlace;
    uniform mat3 normalMatrix;
    ${NOISE}${BALL}
    ` + s.fragmentShader
    .replace('#include <color_fragment>', `
      float ridge = vColor.r, sky = vColor.g, seen = vColor.b, nook = vColor.a;
      vec3 q = vOwn, foot = fwidth(q); float px = max(foot.x, max(foot.y, foot.z)), wide = length(q.xz);
      vec2 way = q.xz / max(wide, 1.);
      // Marks left by the turning: long streaks round the axis.
      float turned = mix(cloud(vec3(q.y * 1.9, wide * 1.9, way.x * 4. + way.y * 2.7)), .5, smoothstep(.25, .9, px));
      float broad = cloud(q * .021), fine = mix(cloud(q * 1.3 + 9.), .5, smoothstep(.3, 1.2, px)), rub = 0.;
      ${FINISH[kind]}`)
    .replace('#include <roughnessmap_fragment>', `#include <roughnessmap_fragment>
      roughnessFactor = clamp(roughnessFactor + .12 * (broad - .5) + .10 * (turned - .5) + .08 * (fine - .5) - .12 * rub + .12 * nook, .2, 1.);`)
    .replace('#include <clearcoat_normal_fragment_begin>', `#include <clearcoat_normal_fragment_begin>
      {
        vec3 lean = normalMatrix * (.006 * swell(q, .14) + .010 * swell(q + 40., 2.1) * (1. - smoothstep(.3, 1.2, px)));
        lean += .035 * (turned - .5) * cross(normal, normalMatrix * vec3(-way.y, 0., way.x));
        normal = normalize(normal - lean + normal * dot(lean, normal));
      }`)
    // The practical lamp has no shadow and stands inside the glass; its light is worked out below instead.
    .replace('#include <lights_fragment_begin>', T.ShaderChunk.lights_fragment_begin.replace('getPointLightInfo( pointLight, geometryPosition, directLight );', 'getPointLightInfo( pointLight, geometryPosition, directLight ); directLight.color *= 0.;'))
    .replace('#include <lights_fragment_maps>', `#include <lights_fragment_maps>
      {
        // The marks of the turning fan the highlights out along the outline, as on anything from a lathe.
        vec3 along = cross(normal, normalize(normalMatrix * vec3(-way.y, 0., way.x))), fan = vec3(0.);
        for (int i = 0; i < 4; i++) fan += softboxes(geometryViewDir, normalize(normal + along * vec4(-.45, -.22, .22, .45)[i]), .7 * material.roughness, lit[0], lit[1]);
        radiance = (radiance + .10 * fan) * mix(.25, 1., smoothstep(.05, .85, sky));
        vec3 up = inverseTransformDirection(normal, viewMatrix), away = inverseTransformDirection(reflect(-geometryViewDir, normal), viewMatrix);
        vec4 h = handOver(vPlace, away, material.roughness);
        radiance = mix(radiance, h.yzw, h.x);
        vec3 to = globeAt - vPlace; float far = length(to), s = min(.999, ${R} / far); to /= far;
        // Right under the glass its light is what one sees of it; the exposure only parts from that further off.
        vec3 got = shed * seen * (1. - handOver(vPlace, to, s).x) * mix(1., .07, smoothstep(.35, .95, s));
        irradiance += PI * got * ballOver(dot(up, to), s * s);
        // Its reflection: towards the point of the ball nearest to the mirrored line of sight.
        vec3 c = dot(to, away) * away - to, l = normalize(to + c * min(1., s / max(length(c), 1e-4)));
        float a = material.roughness * material.roughness, blur = min(1., a + .5 * s);
        vec3 lv = normalize((viewMatrix * vec4(l, 0.)).xyz);
        vec3 shine = got * PI * s * s * (a * a / (blur * blur)) * saturate(dot(normal, lv)) * BRDF_GGX(lv, geometryViewDir, normal, material);
        reflectedLight.directSpecular += shine / (1. + shine.r);
      }`);
});

/** Opal glass: a milky layer under clear glass, with a lamp inside. */
const opal = light => hook('lamp-opal', s => {
  Object.assign(s.uniforms, light, mirror);
  s.vertexShader = 'varying vec3 vOwn, vPlace;\n' + s.vertexShader.replace('#include <begin_vertex>', `#include <begin_vertex>
    vOwn = position; vPlace = (modelMatrix * vec4(position, 1.)).xyz;`);
  s.fragmentShader = `varying vec3 vOwn, vPlace;
    uniform mat3 normalMatrix;
    uniform float lit; uniform vec3 glass;
    ${NOISE}${BALL}
    ` + s.fragmentShader
    .replace('#include <color_fragment>', `
      vec3 q = vOwn * 1000.;
      float sky = vColor.g, milk = cloud(q * .013 + 3.), low = smoothstep(-.199, -.105, vOwn.y - ${HIGH});
      diffuseColor.rgb *= mix(.97, 1.03, milk) * mix(.74, .16, lit);`)
    .replace('#include <clearcoat_normal_fragment_begin>', `#include <clearcoat_normal_fragment_begin>
      {
        // Blown glass is never quite true.
        vec3 lean = normalMatrix * (.0045 * swell(q, .031) + .0016 * swell(q + 70., .11));
        clearcoatNormal = normalize(clearcoatNormal - lean + clearcoatNormal * dot(lean, clearcoatNormal));
      }`)
    .replace('#include <emissivemap_fragment>', `
      {
        vec3 V = normalize(cameraPosition - vPlace), e = vPlace - globeAt; float mu = saturate(dot(normal, normalize(vViewPosition)));
        // How far the line of sight passes from the bulb, and how much milky glass it crosses on the way in.
        float miss = length(e - V * dot(e, V)) / ${R}, path = 1. / sqrt(1. - (1. - mu * mu) / 2.25) - 1.;
        // The longer its way through the milk, the warmer the light that is left: it reddens towards the rim
        // and down where the neck shades it, but it never turns grey, or the glass would look like china.
        float core = exp(-miss * miss * 2.8), body = .92 + .72 * core;
        vec3 through = exp(-path * vec3(.16, .62, 1.35)) * mix(vec3(.90, .74, .54), vec3(1.), low);
        // Fingers on the glass keep the room's light from it.
        float shut = handOver(vPlace, inverseTransformDirection(normal, viewMatrix), .7).x;
        totalEmissiveRadiance = mix(glass, vec3(1., .95, .87), .6 * core * lit) * lit * body * (1. - .25 * shut) * through * mix(.985, 1.015, milk);
        // Daylight that got in through the glass comes out again on every side.
        totalEmissiveRadiance += vec3(.105, .107, .104) * (1. - lit) * mix(.5, 1., low);
      }`)
    // What it mirrors from below is matt paper: blurred.
    .replace('#include <lights_physical_fragment>', `#include <lights_physical_fragment>
      vec3 away = inverseTransformDirection(reflect(-normalize(vViewPosition), clearcoatNormal), viewMatrix);
      material.clearcoatRoughness = mix(material.clearcoatRoughness, .42, smoothstep(.12, -.3, away.y));
      material.clearcoatF90 = .6;`)
    .replace('#include <lights_fragment_maps>', `#include <lights_fragment_maps>
      {
        vec4 h = handOver(vPlace, away, .06);
        clearcoatRadiance = mix(clearcoatRadiance, h.yzw, h.x) * mix(.3, 1., smoothstep(.2, .9, sky));
      }`);
});

// A glow in the air behind the lit globe.
function halo(light) {
  const m = new T.Mesh(new T.PlaneGeometry(1, 1), new T.ShaderMaterial({
    uniforms: light, transparent: true, depthWrite: false, blending: T.AdditiveBlending, toneMapped: false,
    vertexShader: `uniform vec3 globeAt; varying vec2 p;
      void main() {
        p = position.xy * 10.;
        vec3 z = normalize(cameraPosition - globeAt), x = normalize(cross(vec3(0., 1., 0.), z)), y = cross(z, x);
        gl_Position = projectionMatrix * viewMatrix * vec4(globeAt + (x * p.x + y * p.y - z) * ${R}, 1.);
      }`,
    fragmentShader: `uniform float lit; uniform vec3 glass; varying vec2 p;
      void main() {
        float d = max(length(p) - 1., 0.);
        gl_FragColor = vec4(glass * lit * (.075 * exp(-d * 3.2) + .034 * exp(-d * .8)) * smoothstep(4., 2., d), 1.);
      }`,
  }));
  m.frustumCulled = false;
  m.renderOrder = 20;
  return m;
}

// The light on the paper. The lamp's own discs and the hand stand in its way.
const DISCS = [[1.085, .088], [.56, .125], [.49, .105], [.185, .19], [.03, .163]];
function pool(light, paper) {
  const m = new T.Mesh(new T.PlaneGeometry(1, 1).rotateX(-Math.PI / 2), new T.ShaderMaterial({
    uniforms: { ...light, ...mirror, tone: paper.tone, centre: paper.centre, spread: paper.spread }, transparent: true, depthWrite: false, blending: T.AdditiveBlending, toneMapped: false,
    vertexShader: `uniform vec3 globeAt; varying vec3 vAt;
      void main() { vAt = vec3(globeAt.x, .0004, globeAt.z) + position * 9.; gl_Position = projectionMatrix * viewMatrix * vec4(vAt, 1.); }`,
    fragmentShader: `varying vec3 vAt; uniform vec3 globeUp, tone, centre; uniform float spread;
      ${BALL}
      // Share of the globe behind a disc \`y\` above the foot of the lamp, seen from here.
      float behind(float y, float r, vec3 to, float far) {
        vec3 d = globeAt - globeUp * (${HIGH} - y) - vAt; float near = dot(d, to);
        if (near < .001) return 0.;
        float k = far / near, big = r * k;
        return smoothstep(${R} + big, abs(${R} - big), length(d * k - to * far)) * min(1., big * big / ${R * R});
      }
      void main() {
        vec3 to = globeAt - vAt; float far = length(to); to /= far;
        float s = ${R} / far, free = 1. - handOver(vAt, to, s).x;
        ${DISCS.map(([y, r]) => `free *= 1. - behind(${y.toFixed(3)}, ${r.toFixed(3)}, to, far);`).join('\n        ')}
        float fall = length((vAt - centre) * vec3(1., .8, 1.)) / spread;
        gl_FragColor = vec4(shed * 8. * tone * free * ballOver(to.y, s * s) * exp(-fall * fall * .5), 1.);
      }`,
  }));
  m.frustumCulled = false;
  m.renderOrder = 10;
  return m;
}

// The flex: a string of points inside a braided tube. It comes out at the back of the foot, drags over
// the paper and keeps the lazy curves it was laid in, off to the right and out of the picture. Its
// points lie further apart where the lamp never drags it.
const N = 102, THIN = .0033, SIDES = 10, H = 1 / 240;      // points, radius, sides, time step
const GAPS = Array.from({ length: N - 1 }, (_, i) => .04 * 1.042 ** Math.max(0, i - 62));
const FIRM = [1, .8, .5];                        // how firmly a point keeps its distance to the next, the one after and the third
class Flex {
  at = new Float64Array(N * 3);
  was = new Float64Array(N * 3);
  ends = [v3(.1, .018, -.12), v3(.126, .017, -.15)];  // the first two points sit in the foot
  world = new T.Matrix4();
  left = 0;
  calm = 0;

  constructor() {
    const { at } = this, index = [], uv = [];
    // It sets off the way it comes out of the foot; its heading, 0 to the right, sways less and less.
    for (let i = 0, along = 0, x = this.ends[0].x, z = this.ends[0].z; i < N; along += GAPS[i++]) {
      const way = .16 + .7 * Math.cos(along * 2.9) * Math.exp(-along * .55);
      at.set([x, i < 2 ? this.ends[i].y : THIN, z], i * 3);
      x += Math.cos(way) * GAPS[i]; z -= Math.sin(way) * GAPS[i];
    }
    this.was.set(at);
    this.apart = FIRM.map((_, j) => Array.from({ length: N - 1 - j }, (_, i) => Math.hypot(at[(i + j + 1) * 3] - at[i * 3], at[(i + j + 1) * 3 + 2] - at[i * 3 + 2])));
    // The tube follows a Catmull-Rom curve through the points, with its rings closest together near the
    // foot. A ring keeps the weights of the four points round it, for its place and for its direction.
    this.rings = [];
    let far = 0;                                   // along the flex, in metres
    for (let i = 0; i < N - 1; far += GAPS[i++]) for (let c = 0, count = clamp(Math.round(GAPS[i] / (.004 + .016 * far)), 1, 10); c < count; c++) {
      const u = c / count, r = this.rings.push({
        near: [i - 1, i, i + 1, i + 2].map(k => clamp(k, 0, N - 1) * 3),
        place: [-.5 * u + u * u - .5 * u ** 3, 1 - 2.5 * u * u + 1.5 * u ** 3, .5 * u + 2 * u * u - 1.5 * u ** 3, -.5 * u * u + .5 * u ** 3],
        way: [-.5 + 2 * u - 1.5 * u * u, -5 * u + 4.5 * u * u, .5 + 4 * u - 4.5 * u * u, -u + 1.5 * u * u],
      }) - 1;
      for (let j = 0; j <= SIDES; j++) {
        uv.push(j / SIDES, (far + u * GAPS[i]) * 1000);
        if (r && j) { const a = r * (SIDES + 1) + j, b = a - SIDES - 1; index.push(b - 1, b, a - 1, b, a, a - 1); }
      }
    }
    const g = new T.BufferGeometry();
    for (const k of ['position', 'normal']) g.setAttribute(k, new T.BufferAttribute(new Float32Array(uv.length / 2 * 3), 3));
    g.setAttribute('uv', new T.Float32BufferAttribute(uv, 2));
    g.setIndex(index);
    this.mesh = new T.Mesh(g, adopt(new T.MeshPhysicalMaterial({ color: new T.Color(.017, .0165, .016), roughness: .8 }), hook('lamp-flex', s => {
      s.vertexShader = 'varying vec2 vBraid;\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvBraid = uv;');
      s.fragmentShader = 'varying vec2 vBraid;\n' + s.fragmentShader.replace('#include <color_fragment>', `
        // Yarns winding round it both ways, crossing over and under.
        vec2 w = vec2(vBraid.y / 2.1 + vBraid.x * 10., vBraid.y / 2.1 - vBraid.x * 10.) * 3.1416;
        float yarn = mix(abs(sin(w.x)), abs(sin(w.y)), step(0., sin(w.x) * sin(w.y)));
        diffuseColor.rgb *= mix(.4 + .95 * yarn, 1., smoothstep(.25, 1., fwidth(vBraid.y)));`);
    })));
    this.mesh.castShadow = this.mesh.receiveShadow = true;
    // Hardly any light gets in beside it where it lies on the paper; shadow maps are too coarse for that.
    // A strip under it holds the share of the sky that a round bar hides, x and y in its radius.
    const strip = new T.BufferGeometry(), sides = [];
    strip.setAttribute('position', new T.BufferAttribute(new Float32Array(this.rings.length * 6), 3));
    for (let a = 2; a < this.rings.length * 2; a += 2) sides.push(a - 2, a - 1, a, a, a - 1, a + 1);
    strip.setIndex(sides);
    this.under = new T.Mesh(strip, new T.ShaderMaterial({
      transparent: true, depthWrite: false, toneMapped: false, side: T.DoubleSide, blending: T.CustomBlending, blendSrc: T.ZeroFactor, blendDst: T.SrcColorFactor,
      vertexShader: `varying vec2 at;
        void main() { at = vec2(float(gl_VertexID % 2) * 6. - 3., position.y / ${THIN}); gl_Position = projectionMatrix * viewMatrix * vec4(position.x, .0008, position.z, 1.); }`,
      fragmentShader: `varying vec2 at;
        void main() { gl_FragColor = vec4(vec3(1. - smoothstep(3., 1., abs(at.x)) * smoothstep(5., 1., at.y) / (1. + at.x * at.x)), 1.); }`,
    }));
    this.under.renderOrder = 11;
    this.mesh.frustumCulled = this.under.frustumCulled = false;
    for (let i = 0; i < 300; i++) this.#step();
    this.#draw();
  }

  /** Follow the lamp. Returns whether it is still moving. */
  update(dt, world) {
    const moved = world.elements.some((x, i) => Math.abs(x - this.world.elements[i]) > 1e-5);
    if (moved) { this.world.copy(world); this.calm = 0; }
    if (this.calm > .15) return false;
    this.left = Math.min(this.left + dt, .05);
    for (; this.left >= H; this.left -= H) this.calm = this.#step() < 1.2e-5 ? this.calm + H : 0;
    this.#draw();
    return true;
  }

  // One step of the string; returns how far the liveliest point went.
  #step() {
    const { at, was } = this, p = v3(), inv = this.world.clone().invert(), keep = Math.exp(-5 * H), fall = 9.81 * H * H;
    for (let k = 6; k < at.length; k++) { const v = (at[k] - was[k]) * keep; was[k] = at[k]; at[k] += v - (k % 3 === 1 ? fall : 0); }
    this.ends.forEach((e, i) => p.copy(e).applyMatrix4(this.world).toArray(at, i * 3));
    const pull = (a, b, want, how) => {
      const x = at[b] - at[a], y = at[b + 1] - at[a + 1], z = at[b + 2] - at[a + 2], d = Math.hypot(x, y, z) || 1e-9, k = how * (d - want) / d, u = a < 6 ? 0 : b < 6 ? 1 : .5;
      at[a] += x * k * u; at[a + 1] += y * k * u; at[a + 2] += z * k * u;
      if (b < 6) return;
      at[b] -= x * k * (1 - u); at[b + 1] -= y * k * (1 - u); at[b + 2] -= z * k * (1 - u);
    };
    for (let n = 0; n < 10; n++) this.apart.forEach((all, j) => all.forEach((want, i) => pull(i * 3, (i + j + 1) * 3, want, FIRM[j])));
    let most = 0;
    for (let k = 6; k < at.length; k += 3) {
      // The foot pushes it aside when it comes down on it.
      if (k < 90) {
        p.fromArray(at, k).applyMatrix4(inv);
        const r = Math.hypot(p.x, p.z), out = .165 + THIN;
        if (p.y > -THIN && p.y < .1 && r < out) { p.x *= out / r; p.z *= out / r; p.applyMatrix4(this.world).toArray(at, k); }
      }
      if (at[k + 1] < THIN) {
        at[k + 1] = THIN;
        const x = at[k] - was[k], z = at[k + 2] - was[k + 2], d = Math.hypot(x, z), slide = Math.max(0, 1 - .7 * fall / (d || 1));
        at[k] = was[k] + x * slide; at[k + 2] = was[k + 2] + z * slide;
      }
      most = Math.max(most, Math.abs(at[k] - was[k]), Math.abs(at[k + 1] - was[k + 1]), Math.abs(at[k + 2] - was[k + 2]));
    }
    return most;
  }

  #draw() {
    const { position, normal } = this.mesh.geometry.attributes, strip = this.under.geometry.attributes.position;
    const n = v3(0, 1, 0), t = v3(), b = v3(), c = v3(), o = v3();
    let k = 0, m = 0;
    for (const { near, place, way } of this.rings) {
      c.set(0, 0, 0); t.set(0, 0, 0);
      for (let j = 0; j < 4; j++) { o.fromArray(this.at, near[j]); c.addScaledVector(o, place[j]); t.addScaledVector(o, way[j]); }
      t.normalize();
      n.addScaledVector(t, -n.dot(t)).normalize();
      b.crossVectors(t, n);
      for (let j = 0; j <= SIDES; j++, k++) {
        const a = j / SIDES * 2 * Math.PI, x = Math.cos(a), y = Math.sin(a), nx = n.x * x + b.x * y, ny = n.y * x + b.y * y, nz = n.z * x + b.z * y;
        normal.setXYZ(k, nx, ny, nz);
        position.setXYZ(k, c.x + nx * THIN, c.y + ny * THIN, c.z + nz * THIN);
      }
      const wide = 3 * THIN / (Math.hypot(t.x, t.z) || 1);
      strip.setXYZ(m++, c.x - t.z * wide, c.y, c.z + t.x * wide);
      strip.setXYZ(m++, c.x + t.z * wide, c.y, c.z - t.x * wide);
    }
    position.needsUpdate = normal.needsUpdate = strip.needsUpdate = true;
  }
}

// The page only makes way for small things: without this a hand that follows the pointer, or comes from
// there to its grip, would go through the globe. The hand is taken as balls (place in the palm's frame,
// radius), the lamp as a post, a ball and discs. `clear` is how far from the axis a ball has to stay.
const HAND = [[.16, -.005, 0, .066], [.13, .01, .035, .03], [.045, .058, .073, .045], ...[.08, 0, -.09, -.18, -.24].map(x => [x, 0, 0, .09])];
const clear = (y, r) => Math.max(y < HIGH ? .045 + r : 0, Math.sqrt(Math.max(0, (R + .01 + r) ** 2 - (y - HIGH) ** 2)),
  ...DISCS.map(([h, w]) => (w + r) * Math.sqrt(Math.max(0, 1 - ((y - h) / (r + .03)) ** 2))));
/** How much further back a hand has to go that is `off` its grip. */
function short({ palmM, approach }, off) {
  let far = 0;
  for (const [i, j, k, r] of HAND) {
    const { x, y, z } = v3(i, j, k).applyMatrix4(palmM).add(off), a = -x * approach.x - z * approach.z, room = a * a - x * x - z * z + clear(y, r) ** 2;
    if (room > 0) far = Math.max(far, Math.sqrt(room) - a);
  }
  return far;
}

// The post is thick: the thumb swings wide to get round it instead of lying along it.
const THUMB = [-70, -30, -46, -15, 18], round = WRAP.goal.slice();
round.splice(2, 5, -70, -30, 24, -15, -60);
const SPREAD = { middle: [8, -2, 8, -5], ring: [14, -5, 8, -5], little: [20, -10, 8, -5] };

export default {
  key: 'lamp', name: '球形落地灯', url: 'assets/objects/lamp.glb', thumb: { yaw: .3, pitch: .12, room: 1.1 },
  tips: {
    hold: '握住灯柱，单手把一米五的落地灯提起来，它会像钟摆一样晃',
    pinch: '两根手指捏住灯球底下最细的一圈，整盏灯挂在指尖上',
    touch: '按一下玻璃球，灯就灭了；再按一下又亮',
  },
  mass: 2.4, scale: .75, snap: .06, hz: .8, damp: .13, pull: 8, speed: 1.8, lift: .3, liftTime: 1.1,
  view: { yaw: -.12, pitch: .07, dist: 2.3, target: [0, 1.06, 0] },
  lifted: { yaw: -.12, pitch: .08, dist: 5.05, target: [0, .95, 0] },
  body: { com: [0, .62, 0], steady: true, upright: 6, bounce: .12 },
  grips: [
    wrapAt({ at: [.005, .838, -.003], axis: [.3, .94, -.17], palm: [-.5, 0, -.87], radius: .039, thumb: THUMB, goal: round }),
    {
      // The neck is wider than the ready-made pinch opens: thumb and index pad face each other across
      // it, the palm stays clear and the other fingers spread, so that one sees which two do the work.
      mode: 'pinch', at: [0, 1.044, 0], approach: [.2571, 0, -.9664], hover: .035,
      palmM: palmBasis({ pos: [.0545, .9855, .0942], fingers: [-.856, .452, -.253], palm: [.257, -.052, -.965] }),
      start: pose({ thumb: [-87, -16, -56, -17, -27], index: [-19, 14, 27, -17], ...SPREAD }),
      goal: pose({ thumb: [-87, -16, -18, -17, -19], index: [-57, 14, 35, -21], ...SPREAD }),
      hinge: { axis: [.9664, 0, .2571], free: 1, drag: 1.1 },
    },
  ],
  // The forearm comes from the lower right: clear of the globe when the hand is on the post, and seldom
  // pointing at the viewer.
  stroke: { smooth: .02, tilt: 14, lean: [-.75, .55, -.35] },
  finish(m) {
    if (m.name === 'Opal') { m.clearcoat = 1; m.clearcoatRoughness = .03; m.specularIntensity = .35; }
    if (m.name === 'Felt') { m.sheen = .5; m.sheenColor = new T.Color(.05, .055, .05); m.sheenRoughness = .7; }
  },
  build({ root, studio }) {
    const light = { globeAt: { value: v3(0, HIGH, 0) }, globeUp: { value: v3(0, 1, 0) }, shed: { value: new T.Color() }, glass: { value: new T.Color() }, lit: { value: 0 } };
    const hooks = new Map(), kinds = { Paint: 'paint', Fitter: 'metal', Felt: 'felt' };
    root.traverse(o => {
      if (!o.isMesh) return;
      hooks.set(o, o.material.name === 'Opal' ? opal(light) : coat(kinds[o.material.name], light));
      // The simplified mesh for shadows pokes out of the narrow grooves beside the beads.
      o.geometry.userData.coarse = { start: o.geometry.index.count, count: 0 };
    });
    const { globeAt, globeUp, shed, glass, lit } = light, { practical } = studio, middle = v3(0, HIGH, 0), at = v3(), flex = new Flex();
    let on = true, level = 1, armed = true, grasp = null, high = 0;

    function shine(world) {
      // A filament glows red before it glows white.
      const k = level * level * (3 - 2 * level);
      lit.value = k;
      glass.value.setRGB(1, .58 + .31 * k, .26 + .48 * k);
      shed.value.setRGB(1, .50 + .32 * k, .18 + .45 * k).multiplyScalar(7 * k);
      globeAt.value.copy(middle).applyMatrix4(world);
      globeUp.value.set(0, 1, 0).transformDirection(world);
      practical.position.copy(globeAt.value);
      practical.color.copy(shed.value);
      practical.intensity = .16; practical.distance = 1.4;
    }

    // It is tall. It goes up slowly enough for the camera to follow. Dropped, its globe would fall
    // through the hand, so that keeps its hold, steadies the lamp and sets it down where it is.
    function carry(dt, play) {
      const { aim, grip, ground, pointer, state, world } = play, { body, spec } = play.item;
      if (state === 'hold') {
        // Pressing again takes it up again, unless another grip is wanted by then.
        const lifting = play.pressed && grip.g.mode === play.mode, { x, y, z } = globeUp.value;
        high = clamp(high + (lifting ? dt / 1.05 : -dt / .7), 0, 1);
        grip.g.lift = spec.lift * high * high * (3 - 2 * high);
        grasp = Object.assign(body.hold, lifting ? { hz: spec.hz, damp: spec.damp } : { hz: 1.6, damp: .7 });
        if (grasp.hinge) grasp.hinge.free = lifting ? 1 : .1;
        play.seen = lifting ? pointer.clone() : pointer;       // one and the same: the pointer drags it no more
        if (lifting) { aim.y = Math.min(aim.y, ground + .25); return; }   // the globe stays in the picture
        // The edge of a leaning foot comes down first; then the hand moves to above the foot.
        aim.y = damp(aim.y, ground + .16 * Math.hypot(x, z), 7, dt);
        const down = body.lowest() < .004, speed = body.v.length() + body.w.length();
        if (down) {
          aim.x = damp(aim.x, world.elements[12], 10, dt);
          aim.z = damp(aim.z, world.elements[14], 10, dt);
        }
        // It lets go once the lamp stands straight, or when nothing moves any more.
        if (down && y > .99998 ? speed > .05 : high || speed > .004) return;
        const { pressed, wanted } = play;
        grasp = null;
        play.release();
        Object.assign(play, { pressed, wanted });
      } else if (state === 'open' && grasp) {
        body.hold = grasp;
        Object.assign(play, { state: 'hold', contacts: grip.lifted.contacts });
        aim.copy(grasp.grip).applyMatrix4(world).addScaledVector(grasp.vel, .1);
        aim.y -= grip.g.lift;
        play.palm.premultiply(flex.world.clone().invert()).premultiply(world).decompose(play.pos, play.rot, at);
        play.hand.place(play.palm);
      } else { grasp = null; high = 0; }
    }

    // On its way from the pointer to its grip and back the hand keeps clear of the lamp.
    function goRound({ grip, hand, item, mode, palm, pos, state, t, world }) {
      const g = grip?.g ?? item.grips.find(g => g.mode === mode), off = pos.clone().applyMatrix4(world.clone().invert()).sub(at.setFromMatrixPosition(g.palmM));
      if (state === 'free') g.reachTime = .3 + .6 * off.length();
      const k = state === 'free' ? 1 : state === 'open' ? smoothstep(t, .08, .36) : 1 - smoothstep(t, .55 * g.reachTime, g.reachTime);
      pos.addScaledVector(at.copy(g.approach).transformDirection(world), -k * short(g, off));
      hand.place(palm.setPosition(pos));
    }

    return {
      hooks, loose: [pool(light, studio.paper), halo(light), flex.mesh, flex.under],
      update(dt, play) {
        // One press on the glass, one click: it counts again once the finger has let go.
        const pushed = play.mode === 'touch' && play.push > .5 && play.contacts.some(c => c.point.distanceTo(middle) < R + .005), was = level;
        if (pushed && armed) { on = !on; armed = false; }
        if (play.push < .25) armed = true;
        level = clamp(level + (on ? dt : -dt) / .5, 0, 1);
        shine(play.world);
        carry(dt, play);
        // The page stops a stroking hand soon after the pointer rests. Turning over at the side of the globe
        // takes the wrist longer, and a hand that comes back to stroking has yet to set out.
        if (play.mode !== 'touch' || play.stroking > .5 && play.air > .03) play.resting = 0;
        if (play.state !== 'hold' && play.mode !== 'touch') goRound(play);
        return flex.update(dt, play.world) || level !== was;
      },
    };
  },
};
