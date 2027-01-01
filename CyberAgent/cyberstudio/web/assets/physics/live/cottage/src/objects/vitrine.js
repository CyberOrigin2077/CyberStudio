// 玻璃展柜: a painted French display cabinet, 1.84 m tall, with a door of glass and whatever stands
// behind it. +Z is its front. The mesh carries what the paint needs to know (see
// tools/export/vitrine.py): vertex colour R = dust in a hollow, G = a rubbed edge; UV in metres with
// U along the brush.
import * as T from '../../vendor/three/three.module.js';
import { pinchAt, wrapAt } from '../grips.js';
import { clear, crystal, indoors, lamp, pane, room, within } from '../kit/glass.js';
import { NOISE } from '../kit/noise.js';
import { hook } from '../studio.js';

const colour = a => ({ value: new T.Color(...a) });
const PALE = 'vec3(.70, .66, .60)';                  // the paint as its neighbours see it
// A corner of the noise lattice whose hash lands right at the wrap comes out as 0 in one cell and as 1 in the
// next, and that draws a straight break through a streak of wear. Folded over, both are the same.
const FOLDED = NOISE.replace('return fract((i.x + i.y) * i.z);', 'return abs(fract((i.x + i.y) * i.z) * 2. - 1.);');

// While things move, twelve samples look for what stands in the light and twelve make the shadow, and on pale paint their
// grain shows. Here it is 48 and 64, more than the studio has points for: they are worked out on the spot.
const calm = s => {
  const shadows = T.ShaderChunk.shadowmap_pars_fragment.replaceAll('SPIRAL[ i ]', 'golden( i )')
    .replace('const vec2 SPIRAL', 'vec2 golden( int i ) { float a = 2.39996323 * float( i ); return vec2( cos( a ), sin( a ) ); }\n  const vec2 SPIRAL')
    .replace(/i < SHADOW_TAPS; i\+\+\) \{\s*vec2 o = vogel[^]+?float\(SHADOW_TAPS\)/, m => m.replaceAll('SHADOW_TAPS', '64'));
  s.fragmentShader = '#define SHADOW_TAPS 48\n' + s.fragmentShader.replace('#include <shadowmap_pars_fragment>', shadows);
};

/** Where on the object a pixel is, in mm, and the marks of the exporter, which run past 0 and 1 at the edge of thin triangles. */
const surface = (s, head, uniforms = {}) => {
  Object.assign(s.uniforms, uniforms);
  s.vertexShader = 'varying vec3 vCast; varying vec2 vBrush; varying float vUp;\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvCast = position * 1000.; vBrush = uv * 1000.; vUp = normal.y;');
  s.fragmentShader = `varying vec3 vCast; varying vec2 vBrush; varying float vUp;\n${FOLDED}${head}\n`
    + s.fragmentShader.replace('#include <color_fragment>', 'vec3 marks = clamp(vColor.rgb, 0., 1.);\n#include <color_fragment>');
  within(s);
};

// Old cream paint. The brush left grooves, edges are rubbed down to the primer and the wood, and
// what collects in the corners was never quite washed out.
const paint = (() => {
  const own = { primer: colour([.60, .50, .385]), wood: colour([.23, .135, .07]), grime: colour([.50, .40, .27]) };
  return hook('vitrine-paint', s => {
    surface(s, `
      uniform vec3 primer, wood, grime; uniform mat3 normalMatrix;
      float vRub = 0.;
      float plain(vec2 p) {
        vec2 i = floor(p), f = p - i; f = f * f * (3. - 2. * f);
        return mix(mix(grain(vec3(i, 3.)), grain(vec3(i + vec2(1., 0.), 3.)), f.x), mix(grain(vec3(i + vec2(0., 1.), 3.)), grain(vec3(i + 1., 3.)), f.x), f.y);
      }
      // Height of the paint, 0..1, at two widths: single bristles and the tufts between them.
      vec2 stroke(vec2 q) { return vec2(plain(q * vec2(.011, 1.55)), plain(q * vec2(.0052, .36) + 40.)); }`, own);
    calm(s);
    s.fragmentShader = s.fragmentShader
      .replace('#include <color_fragment>', `
        vec2 q = vBrush, dx = dFdx(q), dy = dFdy(q);
        float px = max(length(dx), length(dy)), hollow = marks.r, edge = marks.g;
        q.y += 1.6 * sin(q.x * .011) + 7. * plain(q * .003);
        float near = 1. - smoothstep(.22, .75, px), middle = 1. - smoothstep(.9, 3.2, px);
        vec2 line = stroke(q);
        float broad = cloud((vCast + 130. * cloud(vCast * .011 + 5.)) * .0062 + 3.), patch_ = cloud(vCast * .043), rough_ = cloud(vCast * .55 + 9.), lap = plain(q * vec2(.0016, .022) + 7.);
        vec3 c = diffuseColor.rgb;
        c *= mix(vec3(1.03, 1.025, 1.015), vec3(.985, .96, .91), smoothstep(.15, .9, broad * .8 + lap * .2));     // it has yellowed here more than there
        c *= 1. + .035 * (line.x - .5) * near + .04 * (line.y - .5) * middle + .03 * (lap - .5);
        float dirt = smoothstep(.10, .85, hollow + .22 * (patch_ - .5) + .10 * (rough_ - .5) * near);
        c = mix(c, c * grime * 1.25, .78 * dirt);
        // Nobody dusts the top of a cabinet. It lies in an even film there, deeper where the crown dips.
        float lying = smoothstep(.45, .92, vUp) * smoothstep(1650., 1720., vCast.y);
        c = mix(c, vec3(.33, .305, .262), lying * (.60 + .18 * smoothstep(1835., 1735., vCast.y) + .20 * (lap - .5) + .20 * (broad - .5) + .06 * (patch_ - .5)));
        dirt = max(dirt, lying);
        // Rubbed: first the coat, then the primer, in streaks along the edge.
        float rub = edge + .62 * (patch_ - .62) + .34 * (plain(q * vec2(.045, .9) + 21.) - .5) * middle + .12 * (rough_ - .5) * near + .45 * (cloud(vCast * .011 + 60.) - .62);
        vRub = smoothstep(.60, .78, rub);
        c = mix(c, primer * (.9 + .2 * rough_), vRub);
        c = mix(c, wood * (.7 + .6 * line.x), smoothstep(.84, .97, rub));
        diffuseColor.rgb = c;
        // Moving pictures know no shadow as fine as the gap round a door, which lies deeper than its face.
        float shut = .9 * (1. - still) * smoothstep(.6, 1., hollow) * smoothstep(186.2, 184.6, vCast.z);
        diffuseColor.rgb *= 1. - shut;`)
      .replace('#include <roughnessmap_fragment>', '#include <roughnessmap_fragment>\nroughnessFactor = clamp(roughnessFactor + .10 * (lap - .5) + .07 * (line.y - .5) + .22 * dirt + .2 * vRub, .2, 1.);')
      .replace('#include <clearcoat_normal_fragment_begin>', `#include <clearcoat_normal_fragment_begin>
        {
          // Across the brush, in view space.
          vec3 px3 = dFdx(-vViewPosition), py3 = dFdy(-vViewPosition); float d = dx.x * dy.y - dy.x * dx.y;
          vec3 across = (dy.x * -px3 + dx.x * py3) * sign(d), lean = vec3(0.);
          across = normalize(across + 1e-9);
          vec2 rise = stroke(q + vec2(0., .32)) - stroke(q - vec2(0., .32));
          lean += across * (.075 * rise.x * near + .055 * rise.y * middle);
          lean += normalMatrix * (.0050 * swell(vCast, .031) + .05 * vRub * near * (vec3(rough_, cloud(vCast * .55 + 31.), cloud(vCast * .55 + 57.)) - .5));
          normal = normalize(normal - lean + normal * dot(lean, normal));
        }`)
      // Cream walls that face each other hand the light on.
      .replace('#include <lights_fragment_maps>', '#include <lights_fragment_maps>\niblIrradiance += (iblIrradiance + .35) * diffuseColor.rgb * hollow * .7;\nradiance *= 1. - shut;');
  });
})();

// Leaf gold on a red ground, laid long ago: thin on what stands out, dull and brown in the depths.
const gold = (() => hook('vitrine-gold', s => {
  surface(s, 'uniform mat3 normalMatrix; float vWorn = 0., vDull = 0.;');
  s.fragmentShader = s.fragmentShader
    .replace('#include <color_fragment>', `
      float hollow = marks.r, ridge = marks.g, a = cloud(vCast * .23), b = cloud(vCast * 1.7 + 5.);
      vDull = smoothstep(.30, .90, hollow + .30 * (a - .5) + .12 * (b - .5));
      vWorn = smoothstep(.66, .82, ridge + .55 * (a - .5) + .42 * (b - .5));
      diffuseColor.rgb = mix(diffuseColor.rgb * (.84 + .28 * a), vec3(.98, .77, .47), .45 * ridge);
      diffuseColor.rgb = mix(diffuseColor.rgb, vec3(.21, .132, .062), .9 * vDull);
      diffuseColor.rgb = mix(diffuseColor.rgb, vec3(.30, .078, .034), vWorn * .85);`)
    .replace('#include <roughnessmap_fragment>', '#include <roughnessmap_fragment>\nroughnessFactor = mix(clamp(roughnessFactor + .22 * (b - .5) + .12 * (a - .5) - .06 * ridge, .2, 1.), .82, max(vDull, vWorn));')
    .replace('#include <metalnessmap_fragment>', '#include <metalnessmap_fragment>\nmetalnessFactor *= 1. - .85 * max(vDull, vWorn);')
    // It lies on pale wood and shows it wherever it does not face the studio.
    .replace('#include <lights_fragment_maps>', `#include <lights_fragment_maps>
      {
        vec3 front = normalize(normalMatrix * vec3(0., 0., 1.));
        radiance = mix(radiance, ${PALE} * RECIPROCAL_PI * (getIBLIrradiance(front) + 1.47 * keyTint), smoothstep(.55, -.35, dot(reflect(-geometryViewDir, normal), front)) * (1. - .6 * hollow));
      }`);
}))();

// Bronze gone nearly black, bright again where hands have been.
const bronze = (() => hook('vitrine-bronze', s => {
  surface(s, 'float vBare = 0.;');
  s.fragmentShader = s.fragmentShader
    .replace('#include <color_fragment>', `
      float hollow = marks.r, edge = marks.g, a = cloud(vCast * .31), b = cloud(vCast * 2.3 + 5.);
      vBare = smoothstep(.50, 1.05, edge + .5 * (a - .5) + .25 * (b - .5));
      diffuseColor.rgb = mix(diffuseColor.rgb * (1.3 + 1.1 * a), vec3(.52, .33, .17), vBare * .8) * marks.b;
      diffuseColor.rgb = mix(diffuseColor.rgb, vec3(.030, .026, .018), smoothstep(.2, .8, hollow));`)
    .replace('#include <roughnessmap_fragment>', '#include <roughnessmap_fragment>\nroughnessFactor = clamp(roughnessFactor + .16 * (a - .5) + .14 * (b - .5) - .10 * vBare + .3 * hollow, .16, 1.);')
    .replace('#include <metalnessmap_fragment>', '#include <metalnessmap_fragment>\nmetalnessFactor *= 1. - .7 * smoothstep(.3, .8, hollow);');
}))();

// The walls inside have hardly been touched since: the same brush, a little dust in the corners.
const LINING = [.50, .445, .38];
const lining = hook('vitrine-lining', s => {
  surface(s, '');
  s.fragmentShader = s.fragmentShader.replace('#include <color_fragment>', `
      vec2 q = abs(vUp) > .5 ? vCast.xz : vec2(vCast.y, vCast.x + vCast.z);
      float px = max(length(dFdx(q)), length(dFdy(q)));
      diffuseColor.rgb *= (.96 + .08 * cloud(vCast * .009)) * (1. + .06 * (cloud(vec3(q.x * .008, q.y * .33, 2.)) - .5) * (1. - smoothstep(.6, 2., px))) * mix(vec3(1.), vec3(.62, .55, .46), smoothstep(.25, .9, marks.r));`);
});

// It hardly matters inside a keyhole what shines on it.
const dark = hook('vitrine-dark', s => { s.fragmentShader = s.fragmentShader.replace('#include <opaque_fragment>', 'outgoingLight *= .04;\n#include <opaque_fragment>'); });

const STRIP = { at: [.48, .85, 2.67], across: [.090, -.0078, 0], up: [.08, .92, 0] };
const GLASS = ['Pane', 'Shelves', 'Crystal'], SHELVES = [.7832, 1.1532];

/** What stands on a glass shelf shows in it upside down: the same mesh, turned over by the shader and seen only where the line of sight meets the shelf. */
function standing(mesh, y) {
  const { attributes, index } = mesh.geometry, g = new T.BufferGeometry(), on = [];
  for (const name in attributes) g.setAttribute(name, attributes[name]);
  for (let i = 0; i < index.count; i += 3) {
    const [a, b, c] = [0, 1, 2].map(k => index.getX(i + k)), high = attributes.position.getY(a) - y;
    if (high > -.001 && high < .3) on.push(a, c, b);
  }
  g.setIndex(on);
  const m = new T.Mesh(g, mesh.material);
  m.name = mesh.name;
  m.userData = { shelf: y };
  m.renderOrder = 1.5;
  return m;
}
const upsideDown = (y, inside) => hook('vitrine-standing', s => {
  Object.assign(s.uniforms, inside.uniforms, { shelf: { value: y } });
  s.vertexShader = 'uniform float shelf; varying vec3 vTurned;\n' + s.vertexShader
    .replace('#include <beginnormal_vertex>', '#include <beginnormal_vertex>\nobjectNormal.y = -objectNormal.y;')
    .replace('#include <begin_vertex>', '#include <begin_vertex>\ntransformed.y = 2. * shelf - transformed.y; vTurned = transformed;');
  s.fragmentShader = `uniform float shelf; uniform mat4 projectionMatrix, modelMatrix; varying vec3 vTurned;\n` + s.fragmentShader.replace('#include <tonemapping_fragment>', `
    {
      vec3 eye = (roomIn * vec4(cameraPosition, 1.)).xyz, way = vTurned - eye, at = eye - way * (eye.y - shelf) / way.y;
      if (eye.y < shelf || at.z > .141 || at.z < -.1715 || abs(at.x) > .3005) discard;
      float f = fresnel(-normalize(way).y);
      gl_FragColor *= 2. * f / (1. + f);
      vec4 p = projectionMatrix * viewMatrix * modelMatrix * vec4(at, 1.);
      gl_FragDepth = .5 * p.z / p.w + .49999;
    }`);
});

const PAPER = 3.6;                                  // size of the backdrop; its wall stands 6.5 times as far behind the cabinet, in metres
// The pointer's job decides where to look: at the crown with the glass below it, or down at the drawer.
const HIGH = { yaw: -.22, pitch: .12, dist: 4.6, target: [0, 1.11, 0] }, LOW = { yaw: -.24, pitch: .17, dist: 2.9, target: [0, .37, 0] };

export default {
  key: 'vitrine', name: '玻璃展柜', url: 'assets/objects/vitrine.glb',
  tips: {
    hold: '四根手指勾住檐口，一只手把整个展柜提离地面，杯盏跟着一起走',
    pinch: '两根手指捏住抽屉的小圆钮，照样能把整个展柜提起来',
    touch: '摸一摸玻璃和旧漆，转到侧面能看见手的倒影',
  },
  mass: 5, scale: .95, snap: .06, hz: .85, damp: .2, pull: 7, speed: 1.7, lift: .3, liftTime: 1.5,
  view: { ...HIGH }, lifted: { yaw: -.18, pitch: .1, dist: 6.4, target: [0, 1.1, 0] },
  thumb: { yaw: -.22, pitch: .1, room: 1.04 },
  body: { steady: true },
  collide: o => !o.userData.shelf,
  grips: [
    // Over the front of the crown from behind: the palm on top, four fingers hooked under the moulding.
    wrapAt({ at: [0, 1.805, .198], axis: [-.927, 0, -.375], palm: [.251, -.743, -.620], radius: .024 }),
    // Thumb above the knob, index below it, both behind its widest part; the wrist is bent to keep the forearm off the door.
    pinchAt({ at: [0, .207, .206], axis: [-.643, -.766, 0], dir: [-.287, .241, -.927], width: .012, wrist: [24, -8], others: { middle: .9, ring: .9, little: .9 } }),
  ],
  finish(m, o) {
    const { color } = o.material;
    if (GLASS.includes(o.name) || o.userData.shelf) clear(m);
    if (o.name === 'Bronze') m.userData.mirror = .12;
    if (o.name === 'Inside') m.color.setRGB(...LINING);
    if (o.name === 'Inside' || o.name === 'China') o.castShadow = o.receiveShadow = false;      // their light is worked out already
    if (o.name === 'China') { Object.assign(m, { clearcoat: 1, clearcoatRoughness: .04, specularIntensity: .1, roughness: .4 }); m.color.copy(color); }
  },
  build({ root, spec, studio }) {
    const part = name => root.getObjectByName(name);
    // In the cabinet's own frame: the inside, the oval in the door, and how light falls off from there.
    const inside = room({
      lo: [-.301, .322, -.1735], hi: [.301, 1.638, .1715], hole: [0, .99, .172, .482], tone: LINING,
      lit: '.45 + 1.55 * smoothstep(1.1, .9, length((h.xy - vec2(-.033, 1.000) - vec2(.192, -.056) * h.z) / vec2(.194, .55))) + 2.4 * smoothstep(.02, .30, h.x) * smoothstep(1.15, .55, h.y)',
    });
    const strip = lamp({ ...STRIP, light: [2.8, 2.9, 2.95] });
    // The exporter lets it shine on all this. On something small and round its mirror image has to be as bright to be seen.
    const spark = { room: inside, lamp: lamp({ ...STRIP, light: [12, 12.4, 12.6] }) }, light = { ...spark, gain: 7 }, dim = indoors(light), cut = crystal({ ...spark, spread: .7 });
    const hooks = new Map([
      [part('Paint'), paint], [part('Gold'), gold], [part('Bronze'), bronze], [part('Keyhole'), dark], [part('Inside'), [lining, indoors({ ...light, map: true })]], [part('China'), dim],
      [part('Shelves'), pane({ wave: 0, room: inside, lamp: strip })], [part('Crystal'), cut], [part('Pane'), pane({ wave: 1, lamp: strip })],
    ]);
    const order = { Shelves: 1, Crystal: 2, Pane: 3 };
    for (const [name, at] of Object.entries(order)) part(name).renderOrder = at;
    for (const y of SHELVES) for (const [name, lit] of [['China', dim], ['Crystal', cut]]) {
      const m = standing(part(name), y);
      hooks.set(m, [lit, upsideDown(y, inside)]);
      root.add(m);
    }
    root.traverse(o => { if (o.isMesh) o.geometry.userData.coarse = { start: o.geometry.index.count, count: 0 }; });
    return {
      hooks,
      update(dt, play) {
        Object.assign(spec.view, play.mode === 'pinch' ? LOW : HIGH);
        inside.follow(play.world);
        // For something as tall as this the studio hangs its paper farther away than the camera sees from close to the hand.
        if (studio.floor.scale.x > PAPER) studio.floor.scale.setScalar(PAPER);
        return false;
      },
    };
  },
};
