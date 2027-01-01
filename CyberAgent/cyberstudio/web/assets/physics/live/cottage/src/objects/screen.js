// 铁艺屏风: two old door leaves, 1.64 m tall, with ironwork above and panels below. A pine garland hangs
// on two brass hooks; the wreath hangs on a hook by its own cord, swings with the door and can be taken off.
import * as T from '../../vendor/three/three.module.js';
import { bvhOf } from '../bvh.js';
import { Pile } from '../fur.js';
import { pinchAt, wrapAt } from '../grips.js';
import { Pine, satin } from '../kit/needles.js';
import { NOISE } from '../kit/noise.js';
import { hook } from '../studio.js';

const v3 = (...a) => new T.Vector3(...a), { smoothstep } = T.MathUtils;

// Where things are, in metres, as tools/export/screen.py prints them.
const HOOK = v3(.2362, 1.5398, .0385), KNOT = v3(.2373, 1.4720, .0454), RING = v3(.2314, 1.215, .0569);
const ALONG = v3(.98724, 0, -.15926), AWAY = v3(.15926, 0, .98724);       // the right leaf's own axes: sideways, and out of its face
const LEFT = v3(-.15926, 0, .98724);                                       // out of the left leaf's face

// ---------------------------------------------------------------- surfaces

// A height in metres shows as a slope of the surface. `at` and `n` are in view space.
const BUMP = `
  vec3 raised(vec3 at, vec3 n, float h) {
    vec3 x = dFdx(at), y = dFdy(at), a = cross(y, n), b = cross(n, x);
    float d = dot(x, a);
    return normalize(abs(d) * n - sign(d) * (dFdx(h) * a + dFdy(h) * b));
  }`;

// The cells of the noise would line up with boards and bars: here they stand askew and are bent.
const BENT = `
  vec3 bent(vec3 p) {
    p = mat3(.36, .48, -.80, -.80, .60, 0., .48, .64, .60) * p;
    return p + 2.4 * vec3(cloud(p * .21), cloud(p * .21 + 17.), cloud(p * .21 + 31.));
  }
  // 1 where \`x\` is above \`limit\`, with an edge as wide as a pixel.
  float above(float limit, float x) { return clamp((x - limit) / max(fwidth(x), .004) + .5, 0., 1.); }`;

// While things move, a soft shadow is made of twelve samples, and on pale paint their grain shows. Here there are
// thirty-two, more than the studio has points for: they are worked out on the spot.
const CALM = T.ShaderChunk.shadowmap_pars_fragment.replaceAll('SPIRAL[ i ]', 'vec2(cos(2.39996323 * float(i)), sin(2.39996323 * float(i)))');

// Old white paint. On wood: brush marks along each board, the grain showing through, cracks that follow it,
// dirt in the grooves, edges rubbed bare. On iron (vColor.a): hammer marks under a thicker coat, chips that rust.
const paint = hook('screen-paint', s => {
  s.vertexShader = 'varying vec2 vBrush; varying vec3 vAt;\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvBrush = uv * 1000.; vAt = position * 1000.;');
  s.fragmentShader = `#define SHADOW_TAPS 32
    varying vec2 vBrush; varying vec3 vAt;
    ${NOISE}${BUMP}${BENT}
    float high, bare, grime;
    ` + s.fragmentShader
    .replace('#include <shadowmap_pars_fragment>', CALM)
    .replace('#include <color_fragment>', `
      {
        float px = max(length(fwidth(vAt)), .001), piece = vColor.b * 90., edge = vColor.g;
        float broad = cloud(vAt * .017 + piece), patchy = cloud(vAt * .06 + 3.), near = 1. - smoothstep(.25, .7, px);
        vec3 tone = diffuseColor.rgb, at = bent(vAt);
        float chip = .47 * cloud(at * (vColor.a > .5 ? .13 : .062) + piece) + .31 * cloud(at * (vColor.a > .5 ? .44 : .21) + 11.) + .22 * mix(.5, .68 * cloud(at * .71 + 5.) + .32 * cloud(at * 2.3 + 2.), 1. - smoothstep(.5, 1.4, px));
        float fine = cloud(at * .55 + 5.);
        grime = vColor.r;
        if (vColor.a > .5) {
          float lumps = cloud(vAt * .16 + piece) - .5, run = cloud(vec3(vAt.xz * .7, vAt.y * .12) + piece) - .5;
          high = (lumps * .30 + run * .10) * near;
          tone *= 1. + .07 * run + .05 * (patchy - .5);
          chip += .06 * grime;
          bare = above(.71, chip);
          tone = mix(tone, vec3(.47, .30, .15), .5 * smoothstep(.665, .715, chip) * (1. - bare));      // rust creeps out from under the edge
          tone = mix(tone, mix(vec3(.050, .036, .029), vec3(.17, .066, .024), smoothstep(.35, .7, fine)), bare);
          high -= min(.16, .35 * px) * bare;       // no steeper than a pixel can show
        } else {
          vec2 b = vBrush;
          float bend = 9. * (cloud(vec3(b.x * .02, b.y * .004, piece)) - .5);
          float marks = (cloud(vec3(b * vec2(.34, .011), piece)) - .5) + .7 * (cloud(vec3(b * vec2(1.2, .03), piece + 9.)) - .5) * (1. - smoothstep(.5, 1.2, px))
            + .5 * (cloud(vec3(b * vec2(3.4, .07), piece + 21.)) - .5) * (1. - smoothstep(.15, .4, px));
          float growth = cloud(vec3((b.x + bend) * .16, b.y * .0022, piece + 40.));
          // Hairline cracks along the grain, most of them where two boards meet.
          float lane = (b.x + bend) * .21, crack = 1. - smoothstep(.035, .05 + .5 * px, abs(fract(lane) - .5) / .21 * (.5 + 2. * cloud(vec3(floor(lane), b.y * .05, piece))));
          crack *= smoothstep(.66 - .16 * grime, .74, cloud(vec3(floor(lane) * 7.3, b.y * .013, piece + 5.))) * min(1., .25 / px);
          high = marks * .055 + (growth - .5) * .10 * near - crack * .10;
          tone *= 1. + .04 * marks + .04 * (patchy - .5) + .04 * (fract(piece * 7.31) - .5);
          tone *= mix(vec3(1.), vec3(1., .955, .86), .45 * smoothstep(.4, .85, broad) + .22 * growth);
          tone = mix(tone, vec3(.20, .15, .10), .7 * crack);
          // Knocked off along the edges: first the ground coat shows, then the wood. Feet and hands do the most of it.
          chip += .10 * (1. - smoothstep(0., 90., vAt.y)) + .05 * smoothstep(120., 0., abs(vAt.y - 1000.)) + .30 * (min(edge, .8) - .8);
          bare = above(.625, chip) * step(.12, edge);
          tone = mix(tone, vec3(.60, .53, .43), .7 * above(.603, chip) * step(.12, edge));
          tone = mix(tone, mix(vec3(.15, .082, .040), vec3(.34, .215, .120), smoothstep(.25, .75, .6 * cloud(vec3(b * vec2(.9, .02), piece)) + .4 * fine)), bare);
          high -= min(.22, .4 * px) * bare;
        }
        float settled = clamp(grime * (.55 + .6 * patchy), 0., 1.);
        tone = mix(tone, tone * vec3(.52, .43, .32), settled);
        diffuseColor.rgb = tone;
      }`)
    .replace('#include <roughnessmap_fragment>', 'float roughnessFactor = clamp(roughness + .12 * (cloud(vAt * .035 + 8.) - .5) + .25 * grime + .3 * bare, .05, 1.);')
    .replace('#include <normal_fragment_maps>', '#include <normal_fragment_maps>\nnormal = raised(-vViewPosition, normal, high * .001);');
});

// Brass that has hung in the open for years: brown in the corners, bright where it is touched.
const brass = hook('screen-brass', s => {
  s.vertexShader = 'varying vec3 vAt;\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvAt = position * 1000.;');
  s.fragmentShader = `varying vec3 vAt;
    ${NOISE}${BENT}
    float stain;
    ` + s.fragmentShader
    .replace('#include <color_fragment>', `
      vec3 at = bent(vAt);
      stain = clamp(.85 * vColor.r + .6 * smoothstep(.40, .75, .5 * cloud(at * .16) + .3 * cloud(at * .6 + 4.) + .2 * cloud(at * 2.1 + 9.)) - .5 * vColor.g, 0., 1.);
      diffuseColor.rgb = mix(diffuseColor.rgb, vec3(.10, .050, .018), .8 * stain);`)
    .replace('#include <roughnessmap_fragment>', 'float roughnessFactor = clamp(roughness + .3 * stain + .12 * (cloud(vAt * vec3(.4, 6., .4)) - .5), .05, 1.);');
});

// Metal is seen by what it mirrors. A still counts all of that as hidden if needles are near, and would turn it black.
const gleam = hook('screen-gleam', s => {
  const maps = T.ShaderChunk.lights_fragment_maps.replace(/float open = [^;]*;/, 'float open = mix(1., lit[ 2 ], .4 * still);');
  s.fragmentShader = s.fragmentShader.replace('#include <lights_fragment_maps>', maps);
});

// Satin ribbon, on top of the kit's: a woven edge, and threads that are not all alike. `wide` is its width in metres.
const ribbon = wide => hook('screen-ribbon', s => {
  s.uniforms.wide = { value: wide };
  s.fragmentShader = `uniform float wide;
    ${NOISE}
    ` + s.fragmentShader.replace('#include <color_fragment>', `#include <color_fragment>
      {
        float px = length(fwidth(vWeave)), hem = smoothstep(-.5, .5, (abs(vWeave.y - 1.) - .5 * wide + .0011) / max(px, .00012));     // the file turns V over
        float stitch = .5 + .5 * sin(vWeave.x * 7000.) * (1. - smoothstep(.0002, .0005, px));
        float thread = cloud(vec3(vWeave.x * 45., vWeave.y * 2400., 3.)) * (1. - smoothstep(.0003, .0009, px));
        diffuseColor.rgb *= (.93 + .14 * thread) * mix(1., .62 + .34 * stitch, hem);
      }`);
});

// Twisted cord: three strands that wind round each other, each of many threads. UV = (round it, metres along it).
const cord = hook('screen-cord', s => {
  s.vertexShader = 'varying vec2 vCord;\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvCord = uv;');
  s.fragmentShader = `varying vec2 vCord;
    ${NOISE}${BUMP}
    float strand, twine;
    ` + s.fragmentShader
    .replace('#include <color_fragment>', `
      {
        float lay = vCord.x * 3. - vCord.y * 340., fine = 1. - smoothstep(.25, .6, fwidth(lay));
        strand = fract(lay) * 2. - 1.;
        twine = sqrt(max(0., 1. - .92 * strand * strand)) * fine;
        float thread = cloud(vec3(strand * 5., (vCord.y + vCord.x * .002) * 900., floor(lay)));
        diffuseColor.rgb *= mix(1., .35 + .75 * twine, fine) * (.8 + .4 * thread);
        twine += .16 * thread * fine;
      }`)
    .replace('#include <normal_fragment_maps>', '#include <normal_fragment_maps>\nnormal = raised(-vViewPosition, normal, twine * .00042);');
});

// Woody scales: greyer where the weather got at them.
const cone = hook('screen-cone', s => {
  s.vertexShader = 'varying vec3 vAt;\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvAt = position * 1000.;');
  s.fragmentShader = `varying vec3 vAt;
    ${NOISE}
    ` + s.fragmentShader.replace('#include <color_fragment>', `#include <color_fragment>
      diffuseColor.rgb = mix(diffuseColor.rgb, dot(diffuseColor.rgb, vec3(.4)) * vec3(1.05, .97, .88), .55 * cloud(vAt * .23)) * (.62 + .76 * cloud(vAt * vec3(2.6, 1.1, 2.6)));`);
});

// The plaque: green lacquer, and letters laid on thick and gilded. The picture holds distances to their outline.
const REACH = 1.1127, SIZE = [189.9, 97.02];     // millimetres from grey to white, and across the picture
const plaque = hook('screen-plaque', s => {
  s.fragmentShader = `${NOISE}
    float gilt; vec2 slope;
    ` + s.fragmentShader
    .replace('#include <map_pars_fragment>', `#include <map_pars_fragment>
      float letter(vec2 at) { return (texture2D(map, at / vec2(${SIZE.map(x => x.toFixed(2)).join()}) + .5).r - .5) * ${(2 * REACH).toFixed(4)}; }
      // How steep an edge \`high\` is, \`d\` inwards from its foot, if it rises over \`wide\`.
      float steep(float d, float high, float wide) { float t = clamp(d / wide, 0., 1.); return high * 6. * t * (1. - t) / wide; }`)
    .replace('#include <map_fragment>', `
      {
        vec2 at = (vMapUv - .5) * vec2(${SIZE.map(x => x.toFixed(2)).join()});
        float d = letter(at), px = max(length(fwidth(at)) * .7, .01), e = max(.12, .5 * px);
        // A fine line follows the frame.
        vec2 q = at / vec2(82.4, 35.4), g = at / vec2(82.4 * 82.4, 35.4 * 35.4);
        float away = (length(q) - 1.) / length(g) * length(q), line = clamp((min(away + .5 * px, .30) - max(away - .5 * px, -.30)) / px, 0., 1.);
        float broad = cloud(vec3(at * .09, 1.)), leaf = cloud(vec3(at * .8, 2.)), worn = .6 * cloud(vec3(at * .45, 8.)) + .4 * cloud(vec3(at * 1.9, 5.));
        gilt = max(clamp(d / min(px, ${(2 * REACH).toFixed(4)}) + .5, 0., 1.), line);        // the picture knows no distance beyond its reach
        slope = vec2(letter(at + vec2(e, 0.)) - letter(at - vec2(e, 0.)), letter(at + vec2(0., e)) - letter(at - vec2(0., e))) / (2. * e) * steep(d + .05, .22, max(.55, 1.8 * px))
          - sign(away) * normalize(g) * steep(.35 - abs(away), .10, max(.3, 1.8 * px));
        vec3 gold = mix(vec3(.78, .55, .22), vec3(.90, .72, .39), .3 + .4 * broad + .4 * leaf);
        vec3 green = vec3(.0075, .0270, .0135) * (.8 + .4 * broad);
        green *= 1. - .5 * smoothstep(-.9, 0., d);                                       // a little shade round the letters
        gold = mix(gold, gold * vec3(.62, .42, .30), .4 * smoothstep(.66, .82, worn));    // the red ground shines through thin leaf
        diffuseColor.rgb = mix(green, gold, gilt);
      }`)
    .replace('#include <color_fragment>', '')
    .replace('#include <roughnessmap_fragment>', 'float roughnessFactor = mix(roughness, .33, gilt);')
    .replace('#include <metalnessmap_fragment>', 'float metalnessFactor = .2 * gilt;')
    .replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>
      {
        // The picture's own directions, in view space.
        vec3 x = dFdx(-vViewPosition), y = dFdy(-vViewPosition); vec2 a = dFdx(vMapUv), b = dFdy(vMapUv);
        float s = sign(a.x * b.y - b.x * a.y);
        normal = normalize(normal - slope.x * normalize(x * b.y - y * a.y) * s - slope.y * normalize(y * a.x - x * b.x) * s);
      }`)
    .replace('#include <clearcoat_normal_fragment_begin>', 'vec3 clearcoatNormal = normalize(mix(nonPerturbedNormal, normal, .6));');
});

// ---------------------------------------------------------------- the wreath on its hook

// All that hangs here is light, and a quick hand would whirl it about. It feels only this share of a jolt.
const GENTLE = .27;
const gently = body => ({
  com: body.com, get q() { return body.q; }, get asleep() { return body.asleep; },
  get v() { return body.v.clone().multiplyScalar(GENTLE); }, get w() { return body.w.clone().multiplyScalar(GENTLE); },
});

const LONG = .325, QUIET = .5;                    // from the hook to the middle of the wreath; seconds from standstill until it hangs still

/** The wreath as a pendulum, in the frame of the door it hangs on. */
class Swing {
  constructor() { this.turn = v3(); this.w = v3(); this.at = v3(); this.v = v3(); this.pull = v3(); this.last = new T.Matrix4(); this.rest = QUIET; this.matrix = new T.Matrix4(); }

  /** `world` is where the door is. While a hand has the wreath itself, `taken`, it hangs straight below it. */
  update(dt, world, taken) {
    const { turn, w, matrix } = this;
    if (!(dt > 0)) return false;
    const moved = Math.max(...world.elements.map((x, i) => Math.abs(x - this.last.elements[i]))), at = HOOK.clone().applyMatrix4(world);
    // One jump across the set is a change of scene, not a movement.
    const v = moved > .4 ? v3() : at.clone().sub(this.at).divideScalar(dt);
    this.last.copy(world);
    this.pull.lerp(this.v.clone().sub(v).multiplyScalar(GENTLE / dt).clampLength(0, 5), 1 - Math.exp(-dt * 30));
    this.at.copy(at); this.v.copy(v);
    this.rest = moved > 3e-5 || taken ? 0 : this.rest + dt;
    if (this.rest > QUIET) return false;
    const before = turn.clone();
    if (taken) { turn.multiplyScalar(Math.exp(-dt * 12)); w.set(0, 0, 0); }
    else {
      const f = this.pull.clone().add(v3(0, -9.81, 0)).applyQuaternion(new T.Quaternion().setFromRotationMatrix(world).invert()), down = v3(0, -1, 0), d = v3(), a = v3();
      // Once the door stands still the swing is braked, a little faster than air would do it.
      const calm = smoothstep(this.rest, .02, .25), n = Math.ceil(dt * 240), h = dt / n;
      for (let i = 0; i < n; i++) {
        d.crossVectors(turn, down).add(down).normalize();
        a.crossVectors(d, f).multiplyScalar((1 + 4.5 * calm) / LONG).addScaledVector(w, -.9 - 24 * calm);
        w.addScaledVector(a, h).setY(0); turn.addScaledVector(w, h);
        // It rests against the iron and knocks on it.
        const deep = turn.dot(ALONG) - .012;
        if (deep > 0) { turn.addScaledVector(ALONG, -deep); w.addScaledVector(ALONG, -1.3 * Math.max(0, w.dot(ALONG))); }
      }
      turn.clampLength(0, .9);
    }
    const q = new T.Quaternion().setFromAxisAngle(turn.clone().normalize(), turn.length());
    matrix.makeRotationFromQuaternion(q).setPosition(HOOK.clone().sub(HOOK.clone().applyQuaternion(q)));
    return before.distanceTo(turn) * LONG > 2e-5;
  }
}

/** How a thing moves that has no body of its own: what a Pine wants to know about the wood it grows on. */
class Carried {
  constructor(com) { this.com = com; this.at = null; this.q = new T.Quaternion(); this.v = v3(); this.w = v3(); this.asleep = false; }
  follow(dt, world) {
    if (!(dt > 0)) return;
    const at = this.com.clone().applyMatrix4(world), q = new T.Quaternion().setFromRotationMatrix(world), d = q.clone().multiply(this.q.conjugate());
    this.v.copy(at).sub(this.at ?? at).divideScalar(dt);
    this.w.set(d.x, d.y, d.z).multiplyScalar(2 * Math.sign(d.w) / dt);
    if (this.v.length() > 12) { this.v.set(0, 0, 0); this.w.set(0, 0, 0); }        // put somewhere else
    this.at = at; this.q.copy(q);
  }
}

/** The loop of the cord stands up while the hook carries it and flops over once it is off. */
class Loop {
  constructor(mesh) {
    const { position, normal } = mesh.geometry.attributes, up = HOOK.clone().sub(KNOT);
    Object.assign(this, { position, normal, p: position.array.slice(), n: normal.array.slice(), high: up.length(), k: 0, v: 0, was: 0 });
    this.up = up.normalize(); this.back = v3().crossVectors(up, ALONG);
    mesh.frustumCulled = false;
  }
  /** `off` is 1 when it hangs free. */
  update(dt, off) {
    const f = off ? 17 : 26, damp = off ? .24 : 1;
    for (let i = 0; i < 4; i++) { this.v += (f * f * (off - this.k) - 2 * damp * f * this.v) * dt / 4; this.k += this.v * dt / 4; }
    if (Math.abs(this.k - off) < 1e-3 && Math.abs(this.v) < .02) { this.k = off; this.v = 0; }
    if (Math.abs(this.k - this.was) < 5e-4 && this.k !== off || this.k === this.was) return false;
    this.was = this.k;
    const { up, back, p, n, high } = this, soft = .42 * high, bend = 2.5 * this.k / soft, c = v3(), m = v3();
    for (let i = 0; i < p.length; i += 3) {
      c.set(p[i], p[i + 1], p[i + 2]).sub(KNOT); m.set(n[i], n[i + 1], n[i + 2]);
      // It bends evenly just above the knot and is straight beyond.
      const h = Math.max(0, c.dot(up)), a = bend * Math.min(h, soft), s = Math.sin(a), q = Math.cos(a), far = h - Math.min(h, soft);
      const rise = Math.abs(bend) < 1e-3 ? h : s / bend + far * q, over = Math.abs(bend) < 1e-3 ? 0 : (1 - q) / bend + far * s;
      const x = c.dot(ALONG), z = c.dot(back), nx = m.dot(ALONG), ny = m.dot(up), nz = m.dot(back), low = Math.min(0, c.dot(up));
      c.copy(KNOT).addScaledVector(ALONG, x).addScaledVector(up, low + rise - z * s).addScaledVector(back, over + z * q).toArray(this.position.array, i);
      m.copy(ALONG).multiplyScalar(nx).addScaledVector(up, ny * q - nz * s).addScaledVector(back, ny * s + nz * q).toArray(this.normal.array, i);
    }
    this.position.needsUpdate = this.normal.needsUpdate = true;
    return true;
  }
}

// ---------------------------------------------------------------- putting it together

const HANGING = ['WreathBow', 'WreathCones', 'WreathBerries', 'Caps', 'RedBalls', 'Pearls', 'GoldBalls', 'Plaque', 'PlaqueRim', 'Cord', 'Loop', 'WreathTouch'];
const FIRM = ['Door', 'Iron', 'Brass', 'Cord', 'Loop'];                          // what a grip closes on
// What the hand strokes: foliage as a sleeve a little inside its tips, and a sheet across the openings, so that
// it glides over the bars and does not fall through between them.
const PROXIES = ['GarlandTouch', 'WreathTouch', 'Sheet'], STROKED = ['Door', 'Iron', 'Brass', ...PROXIES, 'GarlandBows', 'WreathBow', 'Plaque', 'PlaqueRim'];
const LOOK = { dark: [.0052, .0215, .0078], light: [.0170, .0600, .0165], tip: [.036, .092, .022], under: [.036, .072, .044], comb: [0, 6.2832, 1.02, .60], shine: .45, rise: .03, wood: [[.034, .028, .016], [.044, .040, .019]] };

export default {
  key: 'screen', name: '铁艺屏风', url: 'assets/objects/screen.glb',
  tips: {
    hold: '握住门框，一只手把两扇门的屏风提起来，花藤和花环跟着晃',
    pinch: '捏住挂绳把花环摘下来，或者捏住一根铁卷草，把整面屏风吊起来',
    touch: '手指滑过铁艺、线脚和松枝，针叶压弯了又弹回来',
  },
  mass: 4, scale: .9, hz: 1.4, damp: .25, pull: 7, speed: 1.6, lift: .3, liftTime: 1.6,
  view: { yaw: .26, pitch: .05, dist: 2, target: [.09, 1.235, 0] },
  lifted: { yaw: .3, pitch: .08, dist: 5.4, target: [.04, .9, 0] },
  thumb: { yaw: .26, pitch: .08, room: 1.04 },
  body: { com: [0, .76, 0], upright: 7, steady: true },
  collide: m => FIRM.includes(m.name),
  stroke: { smooth: .1 },                          // bows, balls and cones side by side: the palm follows them as a whole, or it would only turn and never come down
  grips: [
    // By the right edge, below the wreath: four fingers across the board, the thumb behind it.
    wrapAt({ at: [.4472, .965, -.0366], axis: [0, 1, 0], palm: AWAY.clone().negate().toArray(), radius: .012 }),
    // From the right, palm up, so that the cord is seen between thumb and forefinger. It comes in from the front,
    // because the bow of the wreath is right below.
    pinchAt({
      at: [.2373, 1.468, .0454], axis: [-.8549, -.2996, -.3759], dir: [-.1265, .9022, -.4148], width: .008,
      others: { middle: [-40, 0, 54, -28], ring: [-56, 0, 74, -38], little: [-68, -4, 88, -42] }, approach: [.392, .020, -.920], hover: .03,
      part: 'Wreath', mass: .3, body: { com: RING.toArray() }, hz: 1, damp: .3, hinge: { axis: AWAY.toArray(), free: 1, drag: 4 }, lift: .035,
      lifted: { yaw: .2, pitch: .05, dist: 1.7, target: [.12, 1.285, .06] }, tip: '捏住挂绳，把花环从铜钩上摘下来',
    }),
    // One arm of the scrollwork beside the oval. The rest hangs from it, askew, and swings a little.
    pinchAt({
      at: [-.1333, 1.1104, .0140], axis: [.506, .728, -.420], dir: [.122, -.565, -.818], width: .004,
      others: { middle: [-26, 0, 44, -24], ring: [-4, 0, 104, -70], little: [4, -4, 104, -70] }, approach: LEFT.clone().negate().toArray(),
      hinge: { axis: LEFT.toArray(), free: .72 }, lift: .36, lifted: { yaw: .3, pitch: .08, dist: 5.6, target: [.04, .97, 0] },
      tip: '捏住一根铁卷草，整面屏风就吊在指尖上',
    }),
  ],
  finish(m) {
    const { name } = m;
    if (name === 'Pearl') Object.assign(m, { clearcoat: .8, clearcoatRoughness: .08, iridescence: .5, iridescenceIOR: 1.5, iridescenceThicknessRange: [260, 380] });
    if (name === 'RedBall') Object.assign(m, { clearcoat: 1, clearcoatRoughness: .05 });
    if (name === 'Berry') Object.assign(m, { clearcoat: .6, clearcoatRoughness: .22 });
    if (name === 'Plaque') Object.assign(m, { clearcoat: .9, clearcoatRoughness: .13 });
    // Light goes through the threads before it comes back: satin shines in its own colour.
    if (name === 'Red' || name === 'Cream') m.defines.PHYSICAL = '';         // lost in the loader's copy; without it `ior` and `specularColor` do nothing
    if (name === 'Red') Object.assign(m, { ior: 2, sheen: .5, sheenRoughness: .35, specularColor: new T.Color(1, .36, .33) }).sheenColor.setRGB(.5, .03, .04);
    if (name === 'Cream') Object.assign(m, { ior: 2, sheen: .3, sheenRoughness: .4, specularColor: new T.Color(1, .95, .85) }).sheenColor.setRGB(.8, .72, .58);
    m.userData.mirror = ['Pearl', 'RedBall', 'GoldBall', 'Plaque'].includes(name);
  },
  build({ root, studio }) {
    const of = name => root.getObjectByName(name);
    for (const name of PROXIES) of(name).visible = false;
    of('Plaque').material.map.colorSpace = T.NoColorSpace;
    of('Plaque').material.map.anisotropy = 8;

    // The wreath is a group that a hand can take, and in it one that swings. Its needles have tables of their own.
    const wreath = new T.Group(), sway = new T.Group();
    wreath.name = 'Wreath';
    sway.matrixAutoUpdate = false;
    wreath.add(sway.add(...HANGING.map(of)));
    for (const name of ['Twigs', 'Shoots', 'Chunks']) {
      const table = of('Wreath' + name);
      table.name = name; table.userData = of(name).userData;
      sway.add(table);
    }
    const garland = new Pine({ root, studio }, LOOK), ring = new Pine({ root: sway, studio }, LOOK), pines = [garland, ring];
    garland.shape = ring.shape = {};             // what can be touched is settled here, for both and the doors
    const among = p => ({ Caps: [p.nestle, gleam], RedBalls: p.nestle, Pearls: p.nestle, GoldBalls: [p.nestle, gleam], GarlandBerries: p.nestle, WreathBerries: p.nestle, GarlandCones: cone, WreathCones: cone, GarlandBows: [p.nestle, satin, ribbon(.026)], WreathBow: [p.nestle, satin, ribbon(.030)] });
    const hooks = new Map([
      ...garland.hooks({ ...among(garland), Door: paint, Iron: paint, Brass: [brass, gleam], PomCords: cord }),
      ...ring.hooks({ ...among(ring), Plaque: plaque, PlaqueRim: gleam, Cord: cord, Loop: cord }),
    ]);
    root.add(wreath);

    const poms = ['Pompom1', 'Pompom2'].map((name, i) => {
      const mesh = of(name), [k, at] = garland.names['pom' + (i + 1)];
      mesh.matrixAutoUpdate = false;
      const wool = new Pile(mesh, { count: 14000, length: .0120, width: .0017, lean: .22, unruly: 2, root: [.68, .65, .59], tip: [.84, .81, .76], shade: .72, chunks: 1, map: 128 });
      return { mesh, k, at, wool, home: garland.limbs.still(k, at, v3()).clone() };
    });
    const swing = new Swing(), carried = new Carried(RING), loop = new Loop(of('Loop'));
    let shape, seen, out = 0, gone = false, limp = false;
    const p = v3(), there = v3(), q = new T.Quaternion();

    return {
      hooks, loose: pines.flatMap(x => x.extras.loose), piles: [...pines.flatMap(x => x.extras.piles), ...poms.map(x => x.wool)],
      update(dt, play) {
        const { item } = play, away = !!play.part;
        shape ??= { grip: item.contact.bvh, touch: bvhOf(root, m => STROKED.includes(m.name)) };
        item.bvh = shape.touch;
        item.contact.bvh = play.mode === 'touch' ? shape.touch : shape.grip;
        // Garland and wreath each get their own idea of where the thing is that they grow on.
        seen ??= [item.whole, carried].map(body => Object.create(play, { world: { value: new T.Matrix4() }, item: { value: { body: gently(body), contact: {} } } }));

        // Off the hook it comes out from between garland and bow, towards the viewer.
        const want = away && play.state === 'hold' ? .13 * smoothstep(play.held, .25, 1.1) : 0;
        if (want) play.aim.addScaledVector(p.copy(AWAY).transformDirection(play.stood), want - out);
        out = want;
        if (gone && !away) { swing.w.addScaledVector(ALONG, -.5); swing.rest = 0; }      // back on the hook with a little swing
        gone = away;

        const home = away ? play.stood : play.world;
        let busy = swing.update(dt, home, away);
        sway.matrix.copy(swing.matrix); sway.updateMatrixWorld(true);
        // The loop lies over until the wreath is all but back on the hook.
        const near = away && p.copy(KNOT).applyMatrix4(play.world).distanceTo(there.copy(KNOT).applyMatrix4(play.stood)) < .1;
        limp = away && (play.state === 'hold' ? play.held > .4 : limp && !near);
        busy = loop.update(dt, limp ? 1 : 0) || busy;
        seen[0].world.copy(home);
        seen[1].world.multiplyMatrices(play.world, swing.matrix);
        carried.follow(dt, seen[1].world);
        pines.forEach((pine, i) => {
          busy = pine.update(dt, seen[i]) || busy;
          // Among the needles is not round a trunk here but towards the door.
          pine.mirror.stemAt.value.copy(i ? RING : p.set(0, 1.4, 0)).addScaledVector(AWAY, -.8).applyMatrix4(seen[i].world);
        });
        for (const { mesh, k, at, home: rest } of poms) {
          garland.limbs.point(k, at, p, q);
          mesh.matrix.makeRotationFromQuaternion(q).setPosition(p.sub(rest.clone().applyQuaternion(q)));
          mesh.updateMatrixWorld(true);
        }
        return busy;
      },
    };
  },
};
