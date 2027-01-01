// 奶油小沙发: a low lounge chair without a frame, foam under cream suede, a pumpkin cushion leaning in
// its crook. +Z is the front.
//
// Both are soft all the way through. Where fingers, or the two of them, press into each other the cloth
// takes on the other's shape, and it remembers: how far each vertex has given way is kept on the card
// and fills out again over a second. On top of that the cloth can be drawn out by the fingertips, and
// whatever hangs from the hand, or stands on the floor, lags behind on a spring.
//
// The mesh carries what the suede needs to know, see tools/export/low-chair.py.
import * as T from '../../vendor/three/three.module.js';
import { pinchAt, WRAP, wrapAt } from '../grips.js';
import { CAPS } from '../fur.js';
import { NOISE } from '../kit/noise.js';
import { hook, KEY } from '../studio.js';

const { clamp, smoothstep } = T.MathUtils;
const v3 = (x = 0, y = 0, z = 0) => new T.Vector3(x, y, z);

// ---------------------------------------------------------------- how the cloth moves

const ROW = 256;                                  // vertices per row of the maps that remember
// One vertex's entry in such a map. Before it is first written a map may hold anything, which then counts as no dent.
const GIVEN = map => `vec4 given() { vec4 g = texelFetch(${map}, ivec2(gl_VertexID % ${ROW}, gl_VertexID / ${ROW}), 0); return g.w < .05 ? g : vec4(0.); }`;
// The cushion's lobes, as the exporter sews them: seams (radians), radius, half height, middle of the ring.
const SEAMS = [0, .74, .64, .78, .66, .72, .60, .76, .68, .70].reduce((a, x, i) => (a.push(i ? a[i - 1] + x : 0), a), []).map((x, i, a) => x / a[9] * 2 * Math.PI);

/** Vertex code shared by the picture, the shadows and the maps. */
const SHAPE = `
  attribute vec2 uv1;
  uniform vec3 pullAt, pullUp, pullAxis, pullTo; uniform vec4 pullShape;
  uniform vec3 sway, swayFrom, turnAt, turnBy, carry; uniform vec4 turnOver; uniform vec2 swayOver;
  // The way out of the stuffing, folds and seams left aside: whatever gives way, gives way along this.
  vec3 wayOut() {
    vec2 o = vec2(uv1.x, 1. - uv1.y) * 2. - 1.;
    vec3 m = vec3(o, 1. - abs(o.x) - abs(o.y));
    float t = max(-m.z, 0.);
    m.xy += vec2(m.x < 0. ? t : -t, m.y < 0. ? t : -t);
    return normalize(m);
  }
  // Cloth between two fingertips: a fold stands up out of the surface, as much as it takes from around it,
  // and the load draws everything near towards the hand, with tension folds running out from there.
  float loose;                                      // 1 where the cloth has left the stuffing
  vec3 drawn(vec3 p, vec3 n) {
    vec3 r = p - pullAt, out_ = vec3(0.);
    loose = 0.;
    float load = length(pullTo), far = length(r) / pullShape.w;
    if (load > 1e-5) {
      float a = atan(dot(r, pullAxis), dot(r, cross(wayOut(), pullAxis))), ray = sin(a * 4. + .9 * sin(a * 2. + .5) + .6);
      float below = .55 - .45 * dot(r, pullTo) / (length(r) * load + 1e-6);                       // where the weight hangs
      // A fold comes to a point; under a whole hand the cloth goes with all the fingers.
      out_ += pullTo * exp(-pow(far, pullShape.x > 1e-5 ? 1.35 : 4.)) + n * load * .55 * (.62 - sqrt(ray * ray + .03)) * below * smoothstep(.25, .75, far) * exp(-.8 * far) * smoothstep(4., 3., far);
    }
    if (pullShape.x > 1e-5) {
      float a = dot(r, pullAxis), b = dot(r, cross(pullAxis, pullUp)), high = pullShape.x * exp(-pow(abs(b) / pullShape.z, 2.6)), deep = dot(r, pullUp);
      high *= smoothstep(-.15, .3, dot(n, pullUp));              // the near layer only, where the top edge has two
      if (high > 1e-4 && deep > -.03) {
        float t = min(pullShape.y, high * .5), f = min(.010, high * .45), u = abs(a), c1 = 1.5708 * t, wall = high - t - f, c2 = c1 + wall, c3 = c2 + 1.5708 * f, x, h;
        if (u < c1) { x = t * sin(u / t); h = high - t * (1. - cos(u / t)); }
        else if (u < c2) { x = t; h = high - t - (u - c1); }
        else if (u < c3) { float s = (u - c2) / f; x = t + f * (1. - cos(s)); h = f * (1. - sin(s)); }
        else { x = u - (c3 - t - f) * exp(-(u - c3) / .045); h = 0.; }
        out_ += (pullAxis * sign(a) * (x - u) + pullUp * h) * smoothstep(-.03, -.012, deep);
        loose = smoothstep(.0005, .004, h);
      }
    }
    return out_;
  }
  vec3 draw(vec3 p, inout vec3 n) {
    loose = 0.;
    if ((pullShape.x < 1e-5 && dot(pullTo, pullTo) < 1e-10) || distance(p, pullAt) > 4. * pullShape.w) return p;
    vec3 a = normalize(cross(n, abs(n.y) > .9 ? vec3(1., 0., 0.) : vec3(0., 1., 0.))), b = cross(n, a);
    const float e = .0007;
    vec3 da = drawn(p + a * e, n), db = drawn(p + b * e, n), d = drawn(p, n);
    n = normalize(cross(a + (da - d) / e, b + (db - d) / e));
    return p + d;
  }
  // The whole piece on its spring: held still at one point, or on the floor, and freer the further from there.
  vec3 swing(vec3 p, inout vec3 n) {
    float a = length(turnBy);
    if (a > 1e-5) {
      vec3 k = turnBy / a, r = p - turnAt;
      a *= mix(1., smoothstep(-.06, .12, dot(r, turnOver.xyz)), turnOver.w);           // the whole piece, or only beyond a crease
      float c = cos(a), s = sin(a);
      p = turnAt + r * c + cross(k, r) * s + k * dot(k, r) * (1. - c);
      n = n * c + cross(k, n) * s + k * dot(k, n) * (1. - c);
    }
    vec3 r = (p - swayFrom) * vec3(swayOver.x, 1., swayOver.x);
    float w = dot(r, r) * swayOver.y * swayOver.y, over = 1. / (1. + .35 * w);
    vec3 g = 2. * r * swayOver.y * swayOver.y * over * over;
    n = normalize(n - dot(sway, n) * (g - n * dot(g, n)));
    return p + sway * w * over + carry;
  }`;

/** What presses into the cloth, for the pass that remembers it: xyz the slope of the dent, w its depth. */
const PRESS = cushion => `
  uniform vec4 capA[${CAPS}], capB[${CAPS}], handBall, basin; uniform vec3 basinUp; uniform mat4 other; uniform float seams[10];
  // Around a dent the filling gives way steeply at first and then a little for some way, less steeply round the tip of
  // a finger than along its side. A finger whose middle lies further than FAR below the cloth is on the other side.
  const float NEAR = ${cushion ? '.0055' : '.006'}, WIDE = ${cushion ? '.030' : '.045'}, FAR = ${cushion ? '.0225' : '.0195'};
  ${cushion ? `
  // The chair as the cushion meets it: seat and back, with a round crook between them.
  float facing(vec3 p) {
    float back = dot(p - vec3(0., .3609, -.1687), vec3(0., .4852, .8744)), seat = p.y - .2335, h = max(.02 - abs(back - seat), 0.) / .02;
    return min(back, seat) - h * h * .005;
  }` : `
  float facing(vec3 p) {
    float r = length(p.xy), a = atan(p.y, p.x), near = 9., wide = .7;
    if (a < 0.) a += 6.28318531;
    for (int i = 0; i < 9; i++) if (a >= seams[i] && a <= seams[i + 1]) { wide = seams[i + 1] - seams[i]; near = min(a - seams[i], seams[i + 1] - a); }
    float t = clamp(1. - 2. * (length(vec2(near * r, .0035)) - .0021) / max(wide * r, .012), 0., 1.);
    return (length(vec2((r - .078) / .090, p.z / .067)) - 1.) * .067 + min(.021, .24 * wide * r) * (.55 * t * t + .45 * (1. - sqrt(1. - .97 * t * t)));
  }`}
  // Leaning on the fingertips makes one broad hollow around them, and the cloth folds towards it.
  float hollowed(vec3 p, vec3 n) {
    vec3 v = basin.xyz - p; float h = dot(v, n);
    vec3 side = v - n * h, e = normalize(cross(basinUp, vec3(.31, .17, .93))); float far = length(side);
    float a = atan(dot(side, e), dot(side, cross(basinUp, e))), ray = sin(a * 4. + .9 * sin(a * 2. + .5) + .6);
    float fold = .8 * (.62 - sqrt(ray * ray + .03)) * smoothstep(.02, .055, far) * exp(-far / .06);
    return basin.w * (exp(-far * far / .0032) - fold) * smoothstep(.07, .035, h) * smoothstep(0., .5, dot(n, basinUp));
  }
  vec4 pressed(vec3 p, vec3 n) {
    float sum = 0., low = 0.; vec3 tilt = vec3(0.), bank = vec3(0.);
    vec3 q = (other * vec4(p, 1.)).xyz;
    float gap = facing(q);
    if (gap < .02) {
      const vec2 e = vec2(.0015, 0.);
      vec3 g = mat3(transpose(other)) * vec3(facing(q + e.xyy) - gap, facing(q + e.yxy) - gap, facing(q + e.yyx) - gap) / e.x;
      float x = .3 - gap / .0035, s = .0035 * log(1. + exp(min(x, 20.))) * .55, k = pow(s * 100., 7.);
      sum += k * s * 100.; tilt -= k * .55 / (1. + exp(-x)) * (g - n * dot(g, n));
    }
    if (distance(p, handBall.xyz) < handBall.w + .10) {
      if (basin.w > 1e-5) {
        const float e = .001;
        vec3 u = normalize(cross(n, abs(n.y) > .9 ? vec3(1., 0., 0.) : vec3(0., 1., 0.))), w = cross(n, u);
        low = hollowed(p, n);
        bank = (u * (hollowed(p + u * e, n) - low) + w * (hollowed(p + w * e, n) - low)) / e;
        p -= n * low;                                            // each finger then presses into its floor
      }
      for (int i = 0; i < ${CAPS}; i++) {
        float r = capA[i].w; if (r <= 0.) continue;
        // The part of the finger that reaches deepest here, whether it lies flat or stands on its tip.
        vec3 v = capA[i].xyz - p, d = capB[i].xyz - capA[i].xyz, flat_ = d - n * dot(d, n);
        v += d * clamp(-(r * dot(d, n) + dot(v, flat_)) / max(dot(flat_, flat_), 1e-7), 0., 1.);
        float h = dot(v, n), sink = r + .0014 - h;
        if (sink <= 0. || h < -FAR) continue;
        vec3 side = v - n * h; float l = length(side);
        float tip = dot(d, n) * dot(d, n) / max(dot(d, d), 1e-8), near = mix(NEAR, .015, tip), share = mix(.76, .60, tip), foam = 1. / (share / near + (1. - share) / WIDE);
        float edge = sqrt(foam * foam + 2. * sink * r) - foam, s, slope;
        if (l < edge) { s = sink - l * l / (2. * r); slope = l / r; }
        else {
          vec2 fall = (sink - edge * edge / (2. * r)) * vec2(share, 1. - share) * exp((edge - l) / vec2(near, WIDE));
          s = fall.x + fall.y; slope = fall.x / near + fall.y / WIDE;
        }
        s *= 100. * smoothstep(-FAR, -.88 * FAR, h);
        float k = s * s * s; k *= k * s;
        sum += k * s; tilt += k * slope * side / max(l, 1e-5);
      }
    }
    if (sum < 1e-14) return vec4(bank, low);
    float s = pow(sum, .125);                      // a smooth maximum over everything that presses
    return vec4(tilt / pow(s, 7.) + bank, s * .01 + low);
  }`;

function paint(renderer, target, scene, camera) {
  const was = renderer.getRenderTarget(), auto = renderer.autoClear;
  renderer.setRenderTarget(target);
  renderer.autoClear = true;
  renderer.render(scene, camera);
  renderer.setRenderTarget(was);
  renderer.autoClear = auto;
}

/** One of the two pieces: its shape uniforms, the map of how far each vertex has given way, and its materials. */
class Cloth {
  constructor(mesh, cushion) {
    const n = mesh.geometry.attributes.position.count, size = [ROW, Math.ceil(n / ROW)];
    const make = () => new T.WebGLRenderTarget(...size, { type: T.HalfFloatType, depthBuffer: false, minFilter: T.NearestFilter, magFilter: T.NearestFilter });
    const u = v => ({ value: v }), away = () => new T.Vector4(9, 9, 9, 0), each = make => Array.from({ length: CAPS }, make);
    this.mesh = mesh; this.maps = [make(), make()]; this.awake = 1.4;
    // The hand: where its capsules were in the last frame, where they are now, and how far they go in one step.
    this.hand = each(() => [away(), away(), away(), away()]); this.slide = each(() => v3());
    mesh.geometry.computeBoundingBox();
    this.room = mesh.geometry.boundingBox.clone().expandByScalar(.04);
    this.shape = {
      give: u(this.maps[0].texture), pullAt: u(v3()), pullUp: u(v3(0, 1, 0)), pullAxis: u(v3(1, 0, 0)), pullTo: u(v3()), pullShape: u(new T.Vector4(0, .0045, .03, .1)),
      sway: u(v3()), swayFrom: u(v3()), swayOver: u(new T.Vector2(1, 1.7)), turnAt: u(v3()), turnBy: u(v3()), turnOver: u(new T.Vector4()), carry: u(v3()),
    };
    this.press = { capA: u(each(away)), capB: u(each(away)), handBall: u(away()), other: u(new T.Matrix4()), seams: u(SEAMS), basin: u(new T.Vector4()), basinUp: u(v3(0, 1, 0)), keep: u(1), less: u(0), size: u(new T.Vector2(...size)) };
    const g = new T.BufferGeometry();
    for (const k of ['position', 'normal', 'uv1']) g.setAttribute(k, mesh.geometry.attributes[k]);
    this.pass = new T.ShaderMaterial({
      depthTest: false, depthWrite: false, uniforms: { ...this.shape, ...this.press, was: u(null) },
      vertexShader: `${SHAPE}${PRESS(cushion)}
        uniform sampler2D was; uniform float keep, less; uniform vec2 size; varying vec4 state;
        ${GIVEN('was')}
        void main() {
          vec4 old = given();
          vec3 n = normal, p = draw(position, n);
          vec4 now = pressed(p, wayOut()) * (1. - loose);        // there is nothing behind a fold to press into
          float left = max(0., old.w * keep - less);
          old = left > 0. ? vec4(old.xyz * left / old.w, left) : vec4(0.);
          state = mix(old, now, smoothstep(-.0004, .0004, now.w - left));
          gl_Position = vec4((vec2(gl_VertexID % ${ROW}, gl_VertexID / ${ROW}) + .5) / size * 2. - 1., 0., 1.); gl_PointSize = 1.;
        }`,
      fragmentShader: 'varying vec4 state; void main() { gl_FragColor = state; }',
    });
    const dots = new T.Points(g, this.pass);
    dots.frustumCulled = false;
    this.scene = new T.Scene().add(dots);
    this.cam = new T.OrthographicCamera();

    const code = `uniform highp sampler2D give; varying vec2 vGive; ${SHAPE}
      ${GIVEN('give')}
      vec3 cloth(vec3 p, inout vec3 n) {
        p = draw(p, n);
        vec3 out_ = wayOut(); vec4 g = given();
        p -= out_ * g.w; n = normalize(n + max(dot(n, out_), 0.) * g.xyz);
        vGive = vec2(g.w * 1000., length(g.xyz));
        return swing(p, n);
      }
      `;
    this.bend = hook('chair-cloth', s => {
      Object.assign(s.uniforms, this.shape);
      s.vertexShader = code + s.vertexShader
        .replace('#include <beginnormal_vertex>', 'vec3 clothN = normal, clothP = cloth(position, clothN); vec3 objectNormal = clothN;')
        .replace('#include <begin_vertex>', 'vec3 transformed = clothP;');
    });
    const d = mesh.customDepthMaterial = new T.MeshDepthMaterial({ depthPacking: T.RGBADepthPacking });
    d.customProgramCacheKey = () => 'chair-depth';
    d.onBeforeCompile = s => {
      Object.assign(s.uniforms, this.shape);
      s.vertexShader = code + s.vertexShader.replace('#include <begin_vertex>', 'vec3 clothN = normal, transformed = cloth(position, clothN); transformed -= clothN * .002;');        // a little slimmer, or it shades itself in dots
    };
  }

  /**
   * Find the hand and the other piece in this piece's own frame. `press` is how firmly the hand leans on it, `up`
   * the way out of the cloth there (world). Returns how far anything near has moved since the last frame.
   */
  look(play, other, press, up) {
    const { handBall, basin, basinUp } = this.press, inv = play.worldOf(this.mesh).clone().invert(), p = v3(), tips = v3(), box = new T.Box3();
    let moved = 0;
    this.hand.forEach((ends, i) => {
      const c = play.capsules[i];
      if (!c) return;
      for (const [k, at] of [[0, c.A], [2, c.B]]) {
        const [was, now] = [ends[k], ends[k + 1]];
        p.copy(at).applyMatrix4(inv);
        was.copy(now); now.set(p.x, p.y, p.z, c.r);
        if (!was.w) was.copy(now);
        moved = Math.max(moved, p.distanceTo(was));
        box.expandByPoint(p);
      }
      if (c.tip && c.finger !== 'thumb') tips.addScaledVector(p, .25);
    });
    // A hand that is nowhere near may move as it likes.
    const near = box.intersectsBox(this.room);
    if (!near && !this.near) moved = 0;
    this.near = near;
    box.getCenter(p); handBall.value.set(p.x, p.y, p.z, box.getSize(v3()).length() / 2 + .012);
    basin.value.set(tips.x, tips.y, tips.z, .018 * press); basinUp.value.copy(up).transformDirection(inv);
    const o = this.press.other.value.elements;
    for (let i = 0; i < 16; i++) moved = Math.max(moved, Math.abs(o[i] - other.elements[i]));
    this.press.other.value.copy(other);
    return moved;
  }

  /** Put the hand where it was after step `k` of the `n` steps of this frame. */
  pose(k, n) {
    const { capA, capB } = this.press;
    this.hand.forEach(([a0, a1, b0, b1], i) => {
      capA.value[i].lerpVectors(a0, a1, k / n); capB.value[i].lerpVectors(b0, b1, k / n);
      this.slide[i].set(a1.x - a0.x, a1.y - a0.y, a1.z - a0.z).divideScalar(n);
    });
  }

  /** Take over what presses now, and let the rest fill out again, over a good second. */
  remember(renderer, dt) {
    this.press.keep.value = Math.exp(-dt / .8); this.press.less.value = dt * .009;
    this.pass.uniforms.was.value = this.maps[0].texture;
    paint(renderer, this.maps[1], this.scene, this.cam);
    this.maps.reverse();
    this.shape.give.value = this.maps[0].texture;
  }

  dispose() { for (const x of [...this.maps, this.pass, this.scene.children[0].geometry]) x.dispose(); }
}

/** A vector on a damped spring, in fixed small steps. */
class Spring {
  constructor(hz, damp) { this.w = 2 * Math.PI * hz; this.damp = damp; this.x = v3(); this.v = v3(); }
  /** `kick` is added to the speed at once. Returns whether it still moves. */
  step(dt, to, kick, small) {
    this.v.add(kick);
    if (this.v.length() < small * this.w && this.x.distanceTo(to) < small) { this.x.copy(to); this.v.set(0, 0, 0); return false; }
    const n = Math.max(1, Math.ceil(dt * 240)), h = dt / n, fade = Math.exp(-2 * this.damp * this.w * h);
    for (let i = 0; i < n; i++) {
      this.v.addScaledVector(this.x, -this.w * this.w * h).addScaledVector(to, this.w * this.w * h).multiplyScalar(fade);
      this.x.addScaledVector(this.v, h);
    }
    return true;
  }
}

// ---------------------------------------------------------------- suede

// The belt of cloth that runs round the side view of the chair, in mm, with both flanges laid flat: how long
// it is, where it is cut open underneath, how far from there its near half ends, and where its seams are.
const TOP = 851, CROSS = [315, 452, 535, 625, 715, 793], ROUND = 2062.6, CUT = 1751.5, NEARLY = 1212.6;

/**
 * A short nap that takes the light by the way it lies: darker where it leans towards the eye or the lamp.
 * The chair is cut with it running across, neither light nor dark from the front, so that a stroke shows whichever
 * way it goes; on the cushion it runs out from the middle. Hands have since swept it over here and there in long
 * strokes, and this one leaves its track too. Cloth that folds in is darker, seams carry thread.
 */
const suede = (cushion, brushed) => hook('chair-suede-' + cushion, s => {
  s.uniforms.brushed = brushed;
  s.vertexShader = 'varying vec3 vRest;\n' + s.vertexShader.replace('#include <uv_vertex>', '#include <uv_vertex>\n vRest = position * 1000.;');
  s.fragmentShader = `varying vec3 vRest; varying vec2 vGive; uniform sampler2D brushed; vec4 relief; vec2 nap; float hollow, worn, px, blotch, fleck, high, deep, raised, swept; ${NOISE}
    float seen(float mm) { return 1. - smoothstep(mm * .3, mm, px); }          // detail of this size, unless a pixel is larger
    // Thread along a line: how far across it and along it, in mm. Returns thread, and the holes and shade beside it.
    vec2 stitches(float across, float along, float on) {
      float t = (fract(along / 5.4) - .5) * 5.4 + across * .16, w = max(px * .6, .1), gain = min(1., .9 / max(px, .01));
      float d = length(vec2(across, max(abs(t) - 1.75, 0.))), hole = length(vec2(across, abs(t) - 2.55));
      raised += .42 * sqrt(max(0., 1. - d * d / .36)) * seen(1.6) * on;
      return vec2(1. - smoothstep(.55 - w, .55 + w, d), .75 * exp(-hole * hole * 2.2) + .45 * exp(-d * d * .9)) * gain * on;
    }
    ` + s.fragmentShader
    .replace('#include <color_fragment>', `
      relief = texture2D(normalMap, vNormalMapUv); hollow = relief.b; raised = 0.;
      vec3 q = vRest, foot = fwidth(q); px = max(foot.x, max(foot.y, foot.z));
      float broad = cloud(q * .011 + 3.); blotch = cloud(q * .041);
      fleck = cloud(q * .62) * .55 + cloud(q * 1.35 + 5.) * .45;
      float fibre = cloud(q * vec3(3.3, 1.15, 1.15) + 1.8 * fleck);            // single hairs, a little longer than wide
      deep = smoothstep(.55, .96, hollow); high = smoothstep(.43, .1, hollow);
      vec2 at = vNormalMapUv * vec2(2048., 1368.);                               // mm on the panel
      vec3 tone = diffuseColor.rgb * (1. + .06 * (broad - .5) + .12 * (cloud(q * .19 + 9.) - .5));
      tone *= mix(vec3(1.), vec3(.66, .59, .50), deep * .5) * (1. + .05 * high);
      raised += .11 * fleck * seen(1.8) + .10 * fibre * seen(.6);
      tone *= 1. + .22 * (fleck - .5) * seen(2.2) + .26 * (fibre - .5) * seen(.5);
      tone *= 1. - .24 * smoothstep(.15, 1.2, vGive.y) - .13 * smoothstep(.5, 12., vGive.x);        // flattened nap, walled in by the dent
      vec2 thread = vec2(0.);
      ${cushion ? `
      // Out from the middle, over the rim and in again behind; strokes end before the rim, where the two sheets meet.
      worn = 0.; nap = normalize((at.y > 600. ? at - vec2(1815., 1133.) : vec2(1665., 258.) - at) + 1e-3); swept = smoothstep(3., 30., abs(q.z));
      float beside = (vColor.g - .5) * 120., line = exp(-beside * beside / 1.1) * min(1., 1.2 / px);
      tone *= 1. - .5 * line; raised -= .5 * line * seen(3.);
      tone *= 1. - .30 * exp(-pow((vColor.a * 80. - 14.5) / 2.4, 2.));
      ` : `
      // Where people sit and lean the nap is flattened, and a little greyer and smoother for it.
      vec2 sat = (q.xz + vec2(10., -70.)) / vec2(215., 150.), leant = (q.xy - vec2(0., 420.)) / vec2(200., 95.);
      worn = max(exp(-dot(sat, sat)) * smoothstep(190., 230., q.y), .7 * exp(-dot(leant, leant)) * smoothstep(-300., -270., q.z)) * smoothstep(.1, .8, .5 + (blotch - .5) * 1.6 - .5 * deep);
      tone *= 1. - worn * vec3(.10, .105, .12);
      // How far round the belt: straight off the sheet, where the plain stretches are at half the size.
      float u = at.x - 12., round_ = mod(u + 40. + min(u - 40., 0.) + max(u + 40. - ${NEARLY}, 0.) + ${CUT}, ${ROUND});
      float side = (vColor.g - .5) * 120., belt = step(0., side) * step(.5, vColor.r), near = 99.;
      nap = vec2(0., 1.);
      if (side > 0.) at.x = round_;
      swept = mix(.45, 1., belt * smoothstep(${TOP + 20}., ${TOP - 20}., round_));                  // few hands ever get to the sides and the back
      ${CROSS.map(k => `near = min(near, abs(round_ - ${k}.));`).join(' ')}
      thread = max(thread, stitches(near, q.x, belt * smoothstep(4., 9., side)));
      thread = max(thread, stitches(round_ - ${TOP + 4.2}, q.x + 2., belt * smoothstep(6., 12., side)));
      thread = max(thread, stitches(round_ - ${(ROUND - 3.2).toFixed(1)}, q.x + 1., belt * smoothstep(6., 12., side)));
      thread = max(thread, stitches(side - 5.2, round_, belt));
      float line = exp(-side * side / .9) * min(1., 1.2 / px);
      tone *= 1. - .5 * line; raised -= .5 * line * seen(3.);
      tone *= 1. - .20 * exp(-pow(vColor.a * 80. / 16., 2.)) - .30 * exp(-pow((vColor.a * 80. - 11.5) / 2.2, 2.));
      // Underneath, a dark dust cover is stitched on.
      vec2 flat_ = abs(vec2(round_ - 1743.5, q.x)) - vec2(76., 268.);
      float under = 1. - smoothstep(-px, px + .3, length(max(flat_ + 12., 0.)) + min(max(flat_.x, flat_.y) + 12., 0.) - 12.);
      vec2 weave = sin(q.xz * 3.9); tone = mix(tone, vec3(.055, .052, .05) * (1. + .3 * weave.x * weave.y * seen(1.6)), under * belt);`}
      at += 60. * vec2(broad, blotch);
      swept *= smoothstep(.46, .78, cloud(vec3(dot(at, vec2(.94, .34)) * .021, dot(at, vec2(-.34, .94)) * .0065, 3.)) + .22 * (blotch - .5) + .14 * (fleck - .5));
      tone = mix(tone * (1. - .55 * thread.y), vec3(.72, .60, .42) * (.8 + .3 * fibre), thread.x * .85);
      diffuseColor.rgb = tone;`)
    .replace('#include <roughnessmap_fragment>', `#include <roughnessmap_fragment>
      roughnessFactor = clamp(roughnessFactor + .12 * (blotch - .5) + .10 * (fleck - .5) - .12 * high + .06 * deep - .16 * worn, .3, 1.);`)
    .replace('#include <normal_fragment_maps>', `
      vec2 slope = (relief.xy * 2. - 1.) * normalScale${cushion ? ' * smoothstep(.4, 3., (vColor.g - .5) * 120.)' : ''};
      normal = normalize(tbn * vec3(slope, sqrt(max(.04, 1. - dot(slope, slope)))));
      {
        // Which way it lies: as the panel was cut, as it was swept since, or where this hand last pushed it.
        vec4 b = texture2D(brushed, vNormalMapUv);
        float a = 2.3 * swept + 1.1 * (blotch - .5), k = smoothstep(.05, .9, b.b * (.85 + .5 * blotch) + (.18 * (fleck - .5) + .14 * (fibre - .5)) * smoothstep(0., .3, b.b));
        vec2 lay = mix(mat2(cos(a), sin(a), -sin(a), cos(a)) * nap, b.rg, k);
        vec3 along = tbn[0] * lay.x + tbn[1] * lay.y;
        along /= max(length(along), .3);
        vec3 lamp = mat3(viewMatrix) * vec3(${KEY.dir.toArray().map(x => x.toFixed(3))});
        float shade = (.085 + .15 * k) * dot(along, normalize(vViewPosition)) + (.085 + .20 * k) * dot(along, lamp) * smoothstep(-.2, .3, dot(normal, lamp));
        // It piles up along the edges of the track, and the fingertip combs fine lines into it. Pale suede shows shade better than shine.
        diffuseColor.rgb *= 1. - shade - .2 * k * (1. - k) + .2 * k * (cloud(vec3(b.a * .28, blotch * 1.5, 7.)) - .5) * seen(4.);
        // Thread, grain and the seam itself, from the slope of their height across the screen.
        vec3 at = -vViewPosition * 1000., sx = dFdx(at), sy = dFdy(at), r1 = cross(sy, normal), r2 = cross(normal, sx);
        float det = dot(sx, r1);
        normal = normalize(abs(det) * normal - sign(det) * (dFdx(raised) * r1 + dFdy(raised) * r2));
        // Straight on one looks down into the nap, along the surface only at its bright tips.
        diffuseColor.rgb *= mix(.84, 1.17, smoothstep(0., 1., 1. - dot(normal, normalize(vViewPosition))));
      }`);
});

/**
 * Remembers, over the sheet of both pieces, how the hand last brushed the nap: which way (rg), how firmly (b)
 * and how far off the middle of the finger (a, in mm).
 */
class Brush {
  constructor(cloths) {
    const make = () => new T.WebGLRenderTarget(1024, 684, { type: T.HalfFloatType, depthBuffer: false, minFilter: T.LinearFilter, magFilter: T.LinearFilter });
    this.maps = [make(), make()]; this.map = { value: this.maps[0].texture }; this.was = { value: null };
    this.scene = new T.Scene(); this.cam = new T.OrthographicCamera();
    this.passes = cloths.map(c => new T.ShaderMaterial({
      side: T.DoubleSide, depthTest: false, depthWrite: false, uniforms: { ...c.press, was: this.was, slide: { value: c.slide } },
      vertexShader: 'varying vec3 P, N; varying vec2 U; void main() { P = position; N = normal; U = uv; gl_Position = vec4(uv * 2. - 1., 0., 1.); }',
      fragmentShader: `varying vec3 P, N; varying vec2 U;
        uniform sampler2D was; uniform vec4 capA[${CAPS}], capB[${CAPS}]; uniform vec3 slide[${CAPS}];
        void main() {
          vec3 n = normalize(N), u = normalize(dFdx(P)), v = normalize(dFdy(P)), go = vec3(0.); float most = 0., firm = 0., across = 0.;
          for (int i = 0; i < ${CAPS}; i++) {
            float r = capA[i].w; if (r <= 0.) continue;
            // The nearest point of the finger, or of the way it has come in this step.
            vec3 a = capA[i].xyz, d = capB[i].xyz - a, by = slide[i], w = a + d * clamp(dot(P - a, d) / max(dot(d, d), 1e-8), 0., 1.) - P;
            w -= by * clamp(dot(w, by) / max(dot(by, by), 1e-10), 0., 1.);
            float h = dot(w, n); w -= n * h;
            float k = exp(-dot(w, w) / (r * r) * .3) * (1. - smoothstep(r + .004, r + .014, h)) * step(-.02, h);        // into the hollows too: the cloth gives way
            firm = max(firm, k);
            vec3 way = by - n * dot(by, n); float far = length(way);
            k *= 1. - exp(-far / .010);                                             // it takes a stroke of a cm or so
            go += way / max(far, 1e-7) * k;
            if (k > most) { most = k; across = abs(dot(w, cross(n, way))) / max(far, 1e-7) * 1000.; }
          }
          vec4 old = texture2D(was, U);
          vec2 way = vec2(dot(go, u), dot(go, v));
          float k = most * smoothstep(.05, .3, length(way));                         // and a light touch leaves a faint track
          vec2 lay = mix(old.rg, normalize(way + 1e-6), k);
          gl_FragColor = vec4(lay / max(length(lay), .2), old.b + max(firm - old.b, 0.) * k, mix(old.a, across, k));
        }`,
    }));
    cloths.forEach((c, i) => { const m = new T.Mesh(c.mesh.geometry, this.passes[i]); m.frustumCulled = false; this.scene.add(m); });
  }
  stroke(renderer) {
    this.was.value = this.maps[0].texture;
    paint(renderer, this.maps[1], this.scene, this.cam);
    this.map.value = this.maps.reverse()[0].texture;
  }
  dispose() { for (const x of [...this.maps, ...this.passes]) x.dispose(); }
}

// ---------------------------------------------------------------- the object

const EDGE = [-.148, .536, -.312];                // where the hand takes the top of the back
// The cushion: its middle, up along its face, and the way it faces.
const CUSHION = [.012, .371, -.104], CROWN = [0, .8387, -.5446], FACE = [0, .5446, .8387];
const ALONE = { yaw: -.3, pitch: .2, dist: 2.75, target: [.02, .33, 0] };       // room above the back to lift it into
// The hand comes in wide open, all four fingers bent back: held straight they would be deep in the cloth before they close.
const OPEN = WRAP.start.map((x, i) => [7, 11, 15, 19].includes(i) ? 22 : x);
const off = (p, ...steps) => p.map((x, i) => steps.reduce((s, [d, k]) => s + d[i] * k, x));

/** Thumb and index draw a fold `high` out of the cloth at `base`; it stands along `up`, and `across` runs from one of its sides to the other. */
function foldAt({ base, up, across, high, stretch, tent, ...grip }) {
  const at = off(base, [up, high * .74]), along = v3(...across).cross(v3(...up)).toArray();
  return pinchAt({ at, width: .009, bars: [[off(at, [along, -.03]), off(at, [along, .03]), .0045]], gather: { base, up, axis: across, height: high, stretch, width: tent }, ...grip });
}

export default {
  key: 'low-chair', name: '奶油小沙发', url: 'assets/objects/low-chair.glb',
  tips: {
    hold: '抓住靠背顶边，手指陷进软垫，一只手把整张沙发提起来',
    pinch: '捏起靠背上的一道褶，整张沙发就挂在指尖上',
    touch: '顺着绒面摸，会留下深浅不同的手印；用力按会陷下去，松开慢慢弹回来',
  },
  mass: 1.6, scale: .42,
  view: { yaw: -.36, pitch: .27, dist: 2.45, target: [0, .235, 0] },
  lifted: { yaw: -.36, pitch: .16, dist: 2.9, target: [0, .36, 0] },
  body: { com: [0, .2, 0], bounce: .06 },
  soft: { touch: -.002, press: -.020, grip: -.0165 },
  stroke: { smooth: .06, tilt: 10, lean: [.9, -.4, -.15] },             // in from the left: from above it hides the cushion, from in front it points at the viewer
  hz: 1.25, damp: .3, pull: 7, lift: .16,
  grips: [
    wrapAt({ at: [-.148, .5424, -.3243], axis: [-.9903, -.118, .0738], palm: [0, -.53, -.848], radius: .012, approach: [0, -.874, .485], start: OPEN, gather: { base: EDGE, axis: [1, 0, 0], height: 0, stretch: .028, width: .125 } }),
    foldAt({ base: [-.17, .557, -.293], up: [0, .87, .49], across: [1, 0, 0], high: .034, stretch: .02, tent: .09, axis: [.92, -.36, .1], dir: [.12, -.86, -.5], lift: .18 }),
    // The cushion alone, by its crown: four fingers down over the front, the thumb behind.
    wrapAt({
      at: off(CUSHION, [CROWN, .138], [FACE, -.015]), axis: [-.969, -.125, -.211], palm: [.245, -.57, -.785], radius: .05, approach: CROWN.map(x => -x), start: OPEN,
      part: 'Pumpkin', mass: .5, body: { com: CUSHION },
      present: [12, -14, 0], lift: .21, hz: 1.7, damp: .3, lifted: ALONE, tip: '五指抓住南瓜抱枕的顶上，单独把它拎走，沙发留在原地',
    }),
    foldAt({
      base: [.054, .5134, -.1339], up: [.18, .874, .452], across: [.956, -.245, .159], high: .028, stretch: .024, tent: .06, axis: [.911, -.338, .229], dir: [-.05, -.74, -.67],
      part: 'Pumpkin', mass: .5, body: { com: CUSHION }, present: [12, -14, 0], lift: .17, hz: 1.5, damp: .25, lifted: ALONE, tip: '捏起南瓜的一瓣，抱枕被拽出一个尖，挂在指尖上晃',
    }),
  ],
  finish(m) {
    m.color.setRGB(.66, .62, .546); m.normalScale.multiplyScalar(1.2);
    m.sheen = .32; m.sheenColor = new T.Color(.72, .64, .50); m.sheenRoughness = .5;
    m.normalMap.anisotropy = 8;
    m.side = T.FrontSide; m.shadowSide = T.DoubleSide;             // with the back faces alone, light creeps in under it
  },

  build({ root }) {
    const [chair, pumpkin] = ['Chair', 'Pumpkin'].map(n => root.getObjectByName(n)), cloths = [new Cloth(chair, false), new Cloth(pumpkin, true)];
    const brush = new Brush(cloths), hooks = new Map(cloths.map((c, i) => [c.mesh, [c.bend, suede(!!i, brush.map)]]));
    const pose = new T.Matrix4().fromArray(pumpkin.userData.pose), home = pose.clone().invert();

    // How each hangs or stands: the far end sags and trails behind. The seat folds away from the back.
    const lag = cloths.map(() => new Spring(1.7, .16)), droop = new Spring(1.3, .2), still = v3();
    cloths[0].shape.turnAt.value.set(0, .245, -.095); cloths[0].shape.turnOver.value.set(0, -.469, .883, 1);
    cloths[1].shape.turnAt.value.set(0, .26, -.10);
    const speed = [v3(), v3()], kick = v3(), to = v3(), n = v3(), up = v3(0, 1, 0), back = new T.Quaternion(), m = new T.Matrix4();
    let fold = null, owner = null, grown = 0;

    function update(dt, play) {
      if (dt <= 0) return false;
      const { renderer } = play.studio, part = play.part, held = play.state === 'hold' ? play.grip.g : null, tug = play.tug, taken = part ? 1 : 0;
      let busy = false;

      // The cloth between the fingertips belongs to whatever they took, also while it springs back.
      if (tug !== fold) { fold = tug; owner = tug ? cloths[taken] : null; }
      let drawn = 0;
      for (const c of cloths) {
        const s = c.shape, on = c === owner;
        s.pullShape.value.x = on ? tug.height * tug.k : 0;
        if (!on) { s.pullTo.value.set(0, 0, 0); continue; }
        s.pullAt.value.copy(tug.base); s.pullUp.value.copy(tug.up); s.pullAxis.value.copy(tug.axis); s.pullShape.value.w = tug.width;
        to.copy(tug.to).addScaledVector(tug.up, -tug.height * tug.k);
        drawn = to.distanceTo(s.pullTo.value) + Math.abs(tug.k - grown); grown = tug.k;
        s.pullTo.value.copy(to);
      }

      // A hand that leans on it pushes the whole of it back a little.
      const lean = play.mode === 'touch' && play.state === 'free' ? play.push * play.stroking : 0;
      if (play.contacts.length) up.set(0, 0, 0);
      for (const c of play.contacts) up.add(c.normal.clone().transformDirection(play.world));
      n.copy(up.normalize()).multiplyScalar(-.012 * lean);

      cloths.forEach((c, i) => {
        const { shape: s } = c, body = play.item.body, mine = held && i === taken, moves = !(body.asleep && !body.hold) && (!part || i === 1);
        back.setFromRotationMatrix(play.worldOf(c.mesh)).conjugate();
        to.copy(moves ? body.v : still); kick.subVectors(speed[i], to).multiplyScalar(mine ? .7 : .3); speed[i].copy(to);
        lag[i].w = 2 * Math.PI * (mine ? 1.7 : 3.1);
        to.set(0, mine ? -.03 * smoothstep(play.raised(), .01, .12) : 0, 0).add(n);
        busy = lag[i].step(dt, to, kick, 1e-4) || busy;
        s.sway.value.copy(lag[i].x).clampLength(0, .06).applyQuaternion(back);
        if (mine) { s.swayFrom.value.copy(tug ? tug.base : held.at); s.swayOver.value.set(1, i ? 1 / .26 : 1 / .62); }
        else if (!held) { s.swayFrom.value.set(0, i ? .22 : 0, 0); s.swayOver.value.set(.25, i ? 1 / .3 : 1 / .58); }
      });

      // The seat drops open while the chair hangs by its back, as far as there is room below it. On the floor it soon lies still.
      droop.damp = held && !part ? .2 : .55;
      to.set(held && !part ? .17 * clamp((play.raised() - .015) / .09, 0, 1) : 0, 0, 0);
      busy = droop.step(dt, to, still, 2e-4) || busy;
      cloths[0].shape.turnBy.value.x = droop.x.x;
      cloths[1].shape.turnBy.value.x = droop.x.x * .35; cloths[1].shape.carry.value.set(0, -.05 * droop.x.x, .02 * droop.x.x);

      // What presses where, on the card. Nothing to do once it has settled.
      m.copy(play.worldOf(pumpkin)).invert().multiply(play.worldOf(chair));
      const relative = [home.clone().multiply(m), m.clone().invert()];
      const moved = cloths.map((c, i) => c.look(play, relative[i], lean, up));
      cloths.forEach((c, i) => { if (moved[i] > 2e-5 || c === owner && drawn > 2e-5) c.awake = 1.4; });
      const awake = cloths.filter(c => c.awake > 0);
      busy = awake.length > 0 || busy;
      // A quick hand goes further in a frame than a finger is thick; in one step it would leave a row of pits.
      const steps = clamp(Math.ceil(Math.max(...moved) / .007), 1, 4);
      for (let k = 1; k <= steps && busy; k++) {
        for (const c of cloths) c.pose(k, steps);
        for (const c of awake) { c.awake -= dt / steps; c.remember(renderer, dt / steps); }
        if (cloths.some(c => c.near)) brush.stroke(renderer);
      }
      return busy;
    }
    return { hooks, update, dispose() { for (const x of [...cloths, brush]) x.dispose(); } };
  },
};
