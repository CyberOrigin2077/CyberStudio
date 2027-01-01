// 精装书: four small leather bindings in a pile. The spines face left, the tails right, as in the room.
// The upper one comes off by its spine, or by a corner of its cover, and then it opens.
//
// Leather, tooling and leaves are drawn from two coordinates in millimetres that the exporter lays over
// every surface: on the leather the way round the case and along the spine, on the leaves along a leaf
// and through them. Gold and blind tooling come from one drawing, made once when the books are loaded.
import * as T from '../../vendor/three/three.module.js';
import { pinchAt, pose } from '../grips.js';
import { FINGERS } from '../hand.js';
import { NOISE } from '../kit/noise.js';
import { hook } from '../studio.js';
import { BUMP, slipOut } from './walnut-table.js';

const BANDS = [-43, -21.5, 0, 21.5, 43], HIGH = 135, BEND = 40;      // raised bands, length and way round of a spine
const DOT = 12, WIDE = 1280;                                         // pixels per millimetre, width of the drawing

// ------------------------------------------------------------ tooling

/** What the finishing tools leave behind. Red is gold, green only pressed in. Two spines, then a corner and a centrepiece for the covers. */
function tooling() {
  const c = document.createElement('canvas'), g = c.getContext('2d');
  c.width = WIDE; c.height = HIGH * DOT;
  g.fillStyle = '#000'; g.fillRect(0, 0, c.width, c.height);
  g.lineCap = 'round';
  const at = (x, y, turn, draw, k = 1) => { g.save(); g.translate(x, y); g.rotate(turn); g.scale(k, k); draw(); g.restore(); };
  const line = (w, ...p) => { g.lineWidth = w; g.beginPath(); p.forEach(([x, y], i) => i ? g.lineTo(x, y) : g.moveTo(x, y)); g.stroke(); };
  const dot = (x, y, r) => { g.beginPath(); g.arc(x, y, r, 0, 7); g.fill(); };
  const leaf = (long, wide) => { g.beginPath(); g.moveTo(0, 0); g.quadraticCurveTo(long * .4, wide, long, 0); g.quadraticCurveTo(long * .4, -wide, 0, 0); g.fill(); };
  // A stem that rolls up, with leaves to either side.
  const spray = (size, side) => {
    g.lineWidth = .26; g.beginPath(); g.moveTo(0, 0);
    g.bezierCurveTo(size * .45, -side * size * .1, size * .95, side * size * .1, size * .9, side * size * .42);
    g.bezierCurveTo(size * .86, side * size * .7, size * .52, side * size * .62, size * .6, side * size * .4); g.stroke();
    dot(size * .62, side * size * .4, .42);
    [[.22, -.02, -.75], [.42, 0, .8], [.6, .02, -.6], [.84, .14, -.35]].forEach(([x, y, a]) => at(size * x, side * size * y, side * a, () => leaf(size * .27, size * .07)));
  };
  const flower = (r, n) => { for (let i = 0; i < n; i++) at(0, 0, i * 2 * Math.PI / n, () => { g.translate(r * .24, 0); leaf(r * .8, r * .3); }); g.save(); g.fillStyle = '#000'; dot(0, 0, r * .26); g.restore(); dot(0, 0, r * .17); };
  const mirrored = draw => { for (const [x, y] of [[1, 1], [-1, 1], [1, -1], [-1, -1]]) { g.save(); g.scale(x, y); draw(); g.restore(); } };
  const gold = () => { g.fillStyle = g.strokeStyle = '#f00'; }, blind = () => { g.fillStyle = g.strokeStyle = '#0f0'; };
  g.globalCompositeOperation = 'lighter';

  for (const second of [0, 1]) {
    g.save();
    g.scale(DOT, DOT); g.translate((second + .5) * BEND, HIGH / 2);
    gold();
    const edges = [-HIGH / 2 - .6, ...BANDS, HIGH / 2 + .6];
    for (const b of BANDS) {
      for (const s of [-1, 1]) { line(.55, [-19, b + s * 3.7], [19, b + s * 3.7]); line(.2, [-19, b + s * 4.75], [19, b + s * 4.75]); }
      for (let x = -17; x < 17; x += 1.15) line(.24, [x, b - .7], [x + .8, b + .7]);
    }
    for (const s of [-1, 1]) {
      line(.5, [-19, s * 64], [19, s * 64]); line(.2, [-19, s * 60.6], [19, s * 60.6]);
      for (let x = -18; x < 18; x += 1.5) line(.22, [x, s * 61.2], [x + .75, s * 63.3], [x + 1.5, s * 61.2]);
    }
    for (let i = 0; i < 6; i++) {
      const first = i === 0 || i === 5, lo = edges[i] + (i ? 5.5 : 7.8), hi = edges[i + 1] - (i < 5 ? 5.5 : 7.8), high = hi - lo;
      g.save(); g.translate(0, (lo + hi) / 2);
      g.lineWidth = .2; g.strokeRect(-13.6, -high / 2, 27.2, high);
      if (second && !first) {
        // A net of lozenges with a star in each.
        g.save(); g.beginPath(); g.rect(-13.6, -high / 2, 27.2, high); g.clip();
        for (let k = -6; k <= 6; k++) for (const s of [-1, 1]) line(.17, [k * 4.53 - 9, -9 * s], [k * 4.53 + 9, 9 * s]);
        for (let x = -3; x <= 3; x++) for (let y = -2; y <= 2; y++) { g.save(); g.translate((x + (y & 1 ? .5 : 0)) * 4.53, y * 2.265); if ((x + y) & 1 || y & 1) flower(.95, 4); else dot(0, 0, .42); g.restore(); }
        g.restore();
      } else {
        flower(first ? 1.9 : 2.3, 8);
        mirrored(() => { at(2.7, 0, -.12, () => spray(first ? 6.4 : 7.6, 1)); at(12.7, high / 2 - .9, Math.PI + .72, () => { leaf(2.8, .75); at(0, 0, .62, () => leaf(1.9, .5)); at(0, 0, -.62, () => leaf(1.9, .5)); }); });
        for (const s of [-1, 1]) { at(0, s * 2.7, s * Math.PI / 2, () => leaf(high * .24, .85)); dot(0, s * (high * .24 + 3.4), .36); }
      }
      g.restore();
    }
    g.restore();
  }
  // One quarter each; the cover mirrors it.
  g.save(); g.scale(DOT, DOT); g.translate(2 * BEND, 0); g.beginPath(); g.rect(0, 0, 26, 26); g.clip(); gold();
  at(2.6, 2.6, 0, () => flower(2.2, 8));
  at(5.2, 2.2, .05, () => spray(13, 1)); at(2.2, 5.2, Math.PI / 2 - .05, () => spray(13, -1));
  at(5, 5, Math.PI / 4, () => { leaf(7.5, 1.5); at(3, 0, .7, () => leaf(4, .8)); at(3, 0, -.7, () => leaf(4, .8)); dot(8.9, 0, .5); });
  g.restore();
  g.save(); g.scale(DOT, DOT); g.translate(2 * BEND, 26.5); g.beginPath(); g.rect(0, 0, 26, 34); g.clip(); blind();
  g.lineWidth = .5; g.beginPath(); g.moveTo(17, 0); g.quadraticCurveTo(15, 9, 8, 12); g.quadraticCurveTo(5, 20, 0, 25); g.stroke();
  g.lineWidth = .25; g.beginPath(); g.moveTo(15.4, 0); g.quadraticCurveTo(13.6, 8, 7, 11); g.quadraticCurveTo(4.2, 18.4, 0, 23); g.stroke();
  flower(3.4, 8);
  at(4.4, 0, .02, () => spray(9.5, 1)); at(0, 4.4, Math.PI / 2, () => spray(13, -1)); at(3, 3.4, .95, () => { leaf(6.5, 1.2); });
  at(17.6, 0, 0, () => leaf(4.6, 1)); at(0, 25.6, Math.PI / 2, () => leaf(5.4, 1));
  g.restore();
  const t = new T.CanvasTexture(c);
  t.flipY = false; t.anisotropy = 8;
  return t;
}

/** A tile of leather: pebbles with creases between them. Red and green hold the slope, blue the height. */
function leather(size = 512, cells = 26) {
  const random = (x, y, k) => { const s = Math.sin(((x + cells * 9) % cells) * 127.1 + ((y + cells * 9) % cells) * 311.7 + k * 74.7) * 43758.5453; return s - Math.floor(s); };
  const high = new Float32Array(size * size), out = new Uint8Array(size * size * 4), turn = 2 * Math.PI / size;
  for (let j = 0; j < size; j++) for (let i = 0; i < size; i++) {
    const x = (i / size + .012 * Math.sin(3 * j * turn + 2 * Math.sin(2 * i * turn))) * cells, y = (j / size + .012 * Math.sin(2 * i * turn + 1.7 * Math.sin(3 * j * turn))) * cells, u = Math.floor(x), v = Math.floor(y);
    let a = 9, b = 9;
    for (let q = v - 1; q <= v + 1; q++) for (let p = u - 1; p <= u + 1; p++) {
      const d = (p + .08 + .84 * random(p, q, 1) - x) ** 2 + (q + .08 + .84 * random(p, q, 2) - y) ** 2;
      if (d < a) { b = a; a = d; } else if (d < b) b = d;
    }
    const gap = Math.min(1, (Math.sqrt(b) - Math.sqrt(a)) * 2.1);
    high[j * size + i] = gap * (2 - gap);
  }
  const h = (i, j) => high[((j + size) % size) * size + (i + size) % size];
  for (let j = 0, k = 0; j < size; j++) for (let i = 0; i < size; i++, k += 4) {
    out[k] = 127.5 + 220 * (h(i + 1, j) - h(i - 1, j)); out[k + 1] = 127.5 + 220 * (h(i, j + 1) - h(i, j - 1)); out[k + 2] = 255 * h(i, j); out[k + 3] = 255;
  }
  const t = new T.DataTexture(out, size, size, T.RGBAFormat);
  t.wrapS = t.wrapT = T.RepeatWrapping; t.generateMipmaps = true; t.minFilter = T.LinearMipmapLinearFilter; t.magFilter = T.LinearFilter; t.anisotropy = 8;
  t.needsUpdate = true;
  return t;
}

// ------------------------------------------------------------ surfaces

const LAY = s => { s.vertexShader = 'varying vec2 vLay;\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvLay = vec2(uv.x, 1. - uv.y) * 100.;'); };      // the file counts v downwards

const cover = own => hook('book-leather', s => {
  Object.assign(s.uniforms, own);
  LAY(s);
  s.fragmentShader = `varying vec2 vLay; uniform sampler2D tooled, pebbles;
    ${NOISE}
    const vec2 SHEET = vec2(1280., 1620.);
    float gilt, crease, worn, dullness; vec2 slope;
    float ruled(float d, float half_) { float w = max(fwidth(d), .02); return (1. - smoothstep(half_ - w * .5, half_ + w * .5, abs(d))) * min(1., 3. * half_ / w); }
    ` + s.fragmentShader
    .replace('#include <color_fragment>', `
      {
        float book = floor(vColor.b * 4.), brown = mod(book, 2.), y = vLay.y, way = abs(vLay.x);
        float x = way - 25.06 + 15.5, fore = 165. - 4. * book - x, hinge = x - 14.5, end = 67.5 - abs(y), on = step(0., end) * step(0., fore);
        // The spine: one drawing for the brown books, another for the black ones.
        vec2 q = vec2((clamp(vLay.x, -19.5, 19.5) / 40. + 1.5 - brown) * 480. / 1280., y / 135. + .5);
        vec2 tool = texture2D(tooled, q).rg * step(way, 18.) * on;
        vec2 gx = 12. * dFdx(vLay) / SHEET, gy = 12. * dFdy(vLay) / SHEET;
        // The covers: a double fillet, a spray in every corner, a centrepiece without gold.
        float a = min(fore, hinge) - 5., b = end - 5., d = min(a, b), flat_ = step(16., x) * on;
        tool.r += flat_ * (ruled(d, .26) + .8 * ruled(d - 1.35, .09));
        vec2 k = vec2(a, b) - 2.1, m = abs(vec2(hinge - (fore + hinge) * .5, y));
        if (k.x > 0. && k.y > 0. && max(k.x, k.y) < 25.5) tool += flat_ * textureGrad(tooled, vec2(960. + 12. * k.x, 12. * k.y) / SHEET, gx, gy).rg;
        if (m.x < 25.5 && m.y < 33.5) tool += flat_ * textureGrad(tooled, vec2(960. + 12. * m.x, 318. + 12. * m.y) / SHEET, gx, gy).rg;

        float broad = cloud(vec3(vLay * .045, book * 7.)), mid = cloud(vec3(vLay * .19, book * 5. + 3.)), fine = cloud(vec3(vLay * 1.1, book + 9.));
        vec4 skin = texture2D(pebbles, vLay * mix(.052, .083, brown) + book * .37);
        crease = 1. - skin.b;
        // Hands polish and rub away what stands out.
        float rub = .5 * mid + .3 * fine + .2 * skin.b;
        worn = vColor.g * (.65 + .35 * smoothstep(.3, .7, rub));
        // Down to the bare hide on the corners and, in long streaks, on the sharpest line of an edge.
        vec2 run = fore < end ? vLay.yx : vLay;
        float bare = smoothstep(.0, .3, vColor.g - 1.12 + .5 * cloud(vec3(run * vec2(.05, .5), book + 31.)) + .16 * (fine - .5));
        gilt = clamp(tool.r, 0., 1.) * (1. - .85 * smoothstep(.5, .72, .4 * mid + .35 * fine + .25 * broad + .35 * worn)) * (.75 + .25 * smoothstep(.1, .5, skin.b));
        vec3 dye = diffuse * (.5 + .65 * broad) * (.8 + .2 * mid + .2 * fine);
        dye *= mix(1., .55, crease * .8) * (1. - .55 * vColor.r) * (1. - .45 * clamp(tool.g + tool.r, 0., 1.));
        dye = mix(dye, mix(vec3(.034, .022, .015), vec3(.15, .062, .028), brown), worn * .5);
        dye = mix(dye, mix(vec3(.085, .053, .033), vec3(.23, .125, .065), brown) * (.7 + .5 * fine), bare * .6);
        diffuseColor.rgb = mix(dye, vec3(.86, .56, .2), gilt);
        slope = (skin.rg - .5) * mix(1.15, .62, brown) * (1. - .75 * gilt) * (1. - .5 * worn);
        vec2 e = vec2(1.2 / 1280., 0.);
        if (way < 18.) slope += 1.1 * vec2(texture2D(tooled, q + e).r - texture2D(tooled, q - e).r, texture2D(tooled, q + e.yx).r - texture2D(tooled, q - e.yx).r) * on;
        dullness = .04 * (mid - .5) + .2 * crease + .22 * vColor.r - .1 * worn + .25 * bare;
      }`)
    .replace('#include <roughnessmap_fragment>', 'float roughnessFactor = clamp(mix(roughness + dullness, .3 + .3 * crease, gilt), .08, 1.);')
    .replace('#include <metalnessmap_fragment>', 'float metalnessFactor = gilt;')
    .replace('#include <normal_fragment_maps>', `
      {
        vec3 px = dFdx(-vViewPosition), py = dFdy(-vViewPosition), a = cross(py, normal), b = cross(normal, px);
        vec2 ux = dFdx(vLay), uy = dFdy(vLay);
        vec3 t = a * ux.x + b * uy.x, u = a * ux.y + b * uy.y;
        float big = max(dot(t, t), dot(u, u));
        normal = normalize(normal - (t * slope.x + u * slope.y) * inversesqrt(max(big, 1e-20)) * faceDirection);
      }`);
});

// Between open leaves light comes in over their edges only and dies away inwards, the sooner the closer they lie. A live frame is
// dimmed by as much. A still has its shadows, but not the light that goes to and fro between the pages, so that is added.
const INSIDE = `
    vec3 between;
    vec3 inside(vec3 page, float angle, float still) {
      float deep = max(min(149.8 - vLay.x, 64.3 - abs(vLay.y)), 0.), light = 1. - deep / length(vec2(deep, angle * max(vLay.x, 1.) + .01));
      between = page * light * .3 * still;
      return page * mix(light, 1., still);
    }`;
const BETWEEN = '#include <emissivemap_fragment>\ntotalEmissiveRadiance += between;';

/** `parted` holds the fingertips, in the frame of the mesh, and in w how far each of them pushes the leaves apart; millimetres. */
const leaves = parted => hook('book-leaves', s => {
  s.uniforms.parted = parted;
  LAY(s);
  s.vertexShader = 'varying vec3 vSpot;\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvSpot = position * 1000.;');
  s.fragmentShader = `varying vec2 vLay; varying vec3 vSpot; uniform vec4 parted[5];
    ${NOISE}${BUMP}${INSIDE}
    float stack_;
    // One leaf, or farther off a pack of them: a tone of its own, which changes a little along its edge.
    float leaf(float i, float along, float many, float seed) {
      float own = grain(vec3(i, many, seed));
      return .6 * own + .4 * cloud(vec3(along * .021 + 9. * own, i, seed));
    }
    float edges(float deep, float along, float many, float px, float seed) {
      float u = deep / (.13 * many), i = floor(u);
      return mix(leaf(i, along, many, seed), leaf(i + 1., along, many, seed), smoothstep(1. - min(1., px / (.13 * many)), 1., u - i));
    }
    ` + s.fragmentShader
    .replace('#include <color_fragment>', `
      {
        float seed = 10. * floor(vColor.b * 4.), along = vLay.x, deep = vLay.y, dark = 0.;
        // A fingertip slips in between two leaves, and from there on they stand apart to either side.
        for (int i = 0; i < 5; i++) {
          vec3 to = vSpot - parted[i].xyz;
          float wide = parted[i].w * exp(-dot(to.xz, to.xz) / 500.), off = to.y;
          deep -= sign(off) * wide * exp(-abs(off) / 2.6);
          dark = max(dark, (1. - smoothstep(wide * .5, wide * 1.05 + .05, abs(off))) * smoothstep(.02, .2, wide));
        }
        // Leaves lie in gatherings of about a millimetre; each of them wanders a little and stands out or back by a hair.
        deep += .22 * (cloud(vec3(along * .02, deep * .3, seed)) - .5) + .08 * (cloud(vec3(along * .09, deep * .8, seed + 5.)) - .5);
        float px = max(fwidth(deep), .001), quire = deep / 1.25 + .7 * cloud(vec3(1., deep * .55, seed + 1.)), id = floor(quire), split = 1. - 2. * abs(fract(quire) - .5);
        // Single leaves from close by, small packs of them from farther off: always the finest that a pixel can hold.
        float level = max(0., log2(px / .075)), whole = floor(level);
        stack_ = .5 + (mix(edges(deep, along, exp2(whole), px, seed), edges(deep, along, exp2(whole + 1.), px, seed), level - whole) - .5) * max(.5, exp2(-.3 * level)) + .08 * (grain(vec3(id, seed, 3.)) - .5);
        float dirt = cloud(vec3(along * .05, deep * .3, seed + 2.));
        float gap = (1. - smoothstep(.0, .1 + 1.3 * px, split)) * smoothstep(.35, .7, cloud(vec3(along * .02, id * 3.7, seed + 6.))) * (1. - smoothstep(.3, .9, px));
        vec3 paper = mix(vec3(.41, .22, .083), vec3(.69, .435, .19), smoothstep(.1, .9, stack_));
        paper *= mix(vec3(1.), vec3(.6, .48, .36), .7 * gap) * mix(vec3(.96, .93, .89), vec3(1.02), smoothstep(.2, .7, dirt));
        paper *= mix(.55, 1., smoothstep(10.45, 9.2, abs(vLay.y))) * (1. - .8 * dark);
        // The face of a leaf has browned from its edges inwards.
        float rim = min(min(149.8 - vLay.x, 64.3 - abs(vLay.y)), 30.), blot = cloud(vec3(vLay * .06, seed)), fibre = cloud(vec3(vLay * vec2(.5, 1.6), seed + 3.));
        vec3 page = mix(vec3(.45, .275, .125), vec3(.62, .47, .29), smoothstep(-3., 16., rim + 4. * (blot - .5))) * (.94 + .06 * blot + .08 * fibre);
        page = mix(page, vec3(.4, .23, .1), .3 * smoothstep(.7, .95, cloud(vec3(vLay * .7, seed + 7.))));
        diffuseColor.rgb = mix(paper, inside(page, .09, still), step(.5, vColor.r));
        between *= step(.5, vColor.r);
        stack_ *= step(vColor.r, .5);
      }`)
    .replace('#include <emissivemap_fragment>', BETWEEN)
    .replace('#include <normal_fragment_maps>', 'normal = raised(-vViewPosition, normal, stack_ * .0002);');
});

/** Endpapers: colours floated on size, drawn out with a comb and lifted off. */
const marbled = hook('book-marbled', s => {
  LAY(s);
  s.fragmentShader = `varying vec2 vLay;
    ${NOISE}${INSIDE}
    ` + s.fragmentShader.replace('#include <emissivemap_fragment>', BETWEEN).replace('#include <color_fragment>', `
      {
        vec2 q = vLay + 5. * (vec2(cloud(vec3(vLay * .05, 1.)), cloud(vec3(vLay * .05, 5.))) - .5);
        float tooth = q.y / 5.2, row = floor(tooth), at = abs(fract(tooth) - .5) * 2.;
        float t = (q.x + 11. * at * at * (1. - .4 * at) + 3. * sin(q.y * .14) + 2.2 * (cloud(vec3(q * .2, 9.)) - .5) + 2. * fract(sin(row * 12.9898) * 43758.5)) / 13.;
        float w = clamp(fwidth(t), .004, .5), band = floor(t), f = fract(t);
        vec3 c = vec3(.3, .024, .016);
        #define INTO(edge, colour) c = mix(c, colour, smoothstep(edge - w, edge + w, f));
        INTO(.2, vec3(.66, .53, .35)) INTO(.31, vec3(.028, .058, .13)) INTO(.48, vec3(.66, .53, .35)) INTO(.57, vec3(.52, .25, .06)) INTO(.72, vec3(.05, .085, .06)) INTO(.87, vec3(.66, .53, .35)) INTO(.97, vec3(.3, .024, .016))
        // Seen along the paper a pixel spans several teeth of the comb: only their mean colour is left.
        float span = max(length(dFdx(vLay)), length(dFdy(vLay)));
        diffuseColor.rgb = mix(c, vec3(.36, .22, .14), max(smoothstep(.16, .5, w), smoothstep(.5, 1.8, span))) * (.8 + .4 * cloud(vec3(vLay * .11, 3.)));
        diffuseColor.rgb = inside(diffuseColor.rgb, .35, still);
      }`);
});

const silk = hook('book-silk', s => {
  LAY(s);
  s.fragmentShader = 'varying vec2 vLay;\n' + s.fragmentShader.replace('#include <color_fragment>', `
      float turn = vLay.x / .95 + vLay.y * .1, thread = abs(fract(turn * 2.) - .5) * 2., two = step(.5, fract(turn));
      diffuseColor.rgb = mix(mix(vec3(.25, .02, .018), vec3(.02, .05, .035), step(.5, fract(vColor.b * 2.) )), vec3(.62, .47, .27), two) * (.45 + .55 * thread);`);
});

// ------------------------------------------------------------ a book that opens

const HINGED = .143, OPEN = .48;                 // metres from the hinge to the fore-edge, and radians an old binding gives

/** The upper book opens at its joint: the body drops away from the cover, and the loose leaves fan out between them. */
class Opening {
  constructor(root) {
    this.top = new T.Group(); this.top.name = 'Top';
    [this.cover, this.body, this.loose] = ['Cover', 'Body', 'Loose'].map(n => root.getObjectByName(n));
    this.rest = this.body.quaternion.clone();
    this.hinge = this.body.position.clone();
    root.add(this.top); this.top.add(this.cover, this.body);
    this.body.add(this.loose); this.loose.position.set(0, 0, 0); this.loose.quaternion.identity();
    this.leaves = [];
    this.loose.traverse(o => { if (o.isMesh) this.leaves.push({ g: o.geometry, at: o.geometry.attributes.position.clone(), out: o.geometry.attributes.normal.clone() }); });
    this.angle = this.speed = this.shown = 0;
  }
  /** Bend every leaf: flat where it is sewn in, then up to its share of the angle. */
  #fan(angle) {
    const from = -.0043, bend = .022;
    for (const { g, at, out } of this.leaves) {
      const { position: p, normal: n, color: c } = g.attributes;
      for (let i = 0; i < p.count; i++) {
        const x = at.getX(i) - from, z = at.getZ(i), end = angle * c.getY(i) * (1 + z * 2.2), a = end * (1 - Math.exp(-x / bend));
        // The way along the bent leaf, by Simpson's rule in four steps.
        let along = 0, up = 0;
        for (let k = 0; k <= 8; k++) { const b = end * (1 - Math.exp(-x * k / 8 / bend)), w = (k % 8 ? k % 2 ? 4 : 2 : 1) * x / 24; along += w * Math.cos(b); up += w * Math.sin(b); }
        p.setXYZ(i, from + along, at.getY(i) + up, z);
        n.setXYZ(i, out.getX(i) * Math.cos(a) - out.getY(i) * Math.sin(a), out.getX(i) * Math.sin(a) + out.getY(i) * Math.cos(a), out.getZ(i));
      }
      p.needsUpdate = n.needsUpdate = true;
    }
  }
  /** Returns whether anything still moves. */
  update(dt, play) {
    const taken = !!play.part, want = taken && play.state === 'hold' && play.grip.g.opens ? OPEN : 0;
    for (let i = 0; i < 4; i++) { this.speed += ((want - this.angle) * 95 - this.speed * 10) * dt / 4; this.angle += this.speed * dt / 4; }
    if (!want && this.angle < .002) this.angle = this.speed = 0;
    // The fore-edge of the body does not leave the pile, or go into it, before the hinge is high enough.
    const m = play.world.elements, high = taken ? this.hinge.clone().applyMatrix4(play.world).y - this.hinge.clone().applyMatrix4(play.stood).y : 0;
    const shown = Math.max(0, Math.min(this.angle, Math.asin(T.MathUtils.clamp(m[1], -1, 1)) + Math.asin(T.MathUtils.clamp(high / HINGED, 0, 1))));
    const moved = Math.abs(shown - this.shown);
    if (moved < 1e-5) return Math.abs(this.speed) > .002;
    this.shown = shown;
    this.body.quaternion.copy(this.rest).multiply(new T.Quaternion().setFromAxisAngle(new T.Vector3(0, 0, 1), -shown));
    this.#fan(shown);
    return true;
  }
}

// ------------------------------------------------------------ fingers on the edges of the leaves

/** Tells the leaves where fingers press on them. A fingertip is broad enough to rest on the boards and still reach the leaves between. */
class Fingertips {
  constructor() { this.at = FINGERS.map(() => new T.Vector4()); this.seen = []; }
  /** The uniform for one mesh of leaves. */
  on(mesh) {
    const value = FINGERS.map(() => new T.Vector4());
    this.seen.push({ mesh, value });
    return { value };
  }
  update(dt, play) {
    let moved = false, touching = 0, on = 0;
    FINGERS.forEach((name, i) => {
      const a = this.at[i], was = a.clone(), hit = play.mode === 'touch' && play.contacts.findLast(c => c.finger === name && c.normal.y < .5 && c.normal.x > -.5);      // not on a cover, nor on a spine
      let near = 0;
      touching += play.contacts.some(c => c.finger === name);
      if (hit) {
        // Millimetres above the middle of the book it touches; the leaves end at 10.4. One leaf after the other gives way.
        const { x, y, z } = hit.point, mid = (Math.min(3, Math.floor(y / .02742)) + .5) * 27.42, off = y * 1000 - mid, in_ = T.MathUtils.clamp(off, -9.2, 9.2);
        near = 1 - T.MathUtils.smoothstep(Math.abs(off - in_), 1, 8);
        on += near;
        a.set(x * 1000, mid + (Math.floor(in_ / .7) + .5) * .7, z * 1000, a.w);
      }
      a.w = T.MathUtils.damp(a.w, near * (.35 + .55 * (play.push ?? 0)), near ? 14 : 8, dt);
      if (!near && a.w < .004) a.w = 0;
      moved ||= Math.abs(a.w - was.w) > .0005 || (a.w > .02 && Math.hypot(a.x - was.x, a.y - was.y, a.z - was.z) > .02);
    });
    // Leaves give way under a fingertip, boards do not.
    play.item.spec.soft.press = T.MathUtils.lerp(-.0005, -.0018, on / Math.max(1, touching));
    if (moved) for (const { mesh, value } of this.seen) {
      const into = mesh.matrixWorld.clone().invert().multiply(play.worldOf(mesh));
      value.forEach((v, i) => { const p = new T.Vector3().copy(this.at[i]).multiplyScalar(.001).applyMatrix4(into); v.set(p.x * 1000, p.y * 1000, p.z * 1000, this.at[i].w); });
    }
    return moved;
  }
}

// ------------------------------------------------------------ grips

// With one book off the pile both stay in the picture; the whole pile can come closer.
const ONE = { yaw: 0, pitch: .21, dist: .89, target: [-.01, .095, 0] }, OPENED = { yaw: .03, pitch: .2, dist: .95, target: [.01, .115, 0] }, ALL = { yaw: -.05, pitch: .26, dist: .66, target: [0, .125, 0] };
const LONG = ['index', 'middle', 'ring', 'little'], SPREAD = [3, 0, -2, -5];
const long = (mcp, pip, dip) => Object.fromEntries(LONG.map((k, i) => [k, [mcp, SPREAD[i], pip, dip]]));

export default {
  key: 'books', name: '精装书', url: 'assets/objects/books.glb',
  tips: {
    hold: '抓住书脊，拿走最上面一本；扣住最底下，整叠都能端起来',
    pinch: '捏住封面的一角提起来，书会张开一点，露出里面的花纹纸',
    touch: '皮面滑，书口能摸到一层一层的纸',
  },
  mass: 1.8, scale: .2, hz: 5, damp: .6, body: { com: [0, .105, 0], steady: true, bounce: .1 },
  rest: { euler: [0, 35, 0] },
  soft: { touch: -.0002, press: -.0005 },
  view: { yaw: -.05, pitch: .36, dist: .66, target: [0, .038, 0] },
  lifted: ALL,
  grips: [
    {
      mode: 'hold', part: 'Top', mass: .45, hz: 30, lifted: ONE, tip: '抓住书脊，抽出最上面一本', at: [-.078, .096, -.02], approach: [1, 0, 0], hover: .05, draw: .058, high: .09, pull: 16, present: [0, 35, 0],
      palm: { pos: [-.15, .1665, -.0168], fingers: [.5, -.861, -.096], palm: [.866, .497, .055] },
      start: pose({ thumb: [-66, -10, -28, -7, -3], ...long(-3, 30, -26) }), goal: pose({ thumb: [-66, 2, 24, -9, -23], ...long(-19, 94, -45) }),
    },
    {
      mode: 'hold', tip: '四指扣到最底下一本的下面，整叠端起来', at: [-.082, .035, .01], approach: [.8, -.6, 0], hover: .07, lift: .1, present: [0, 35, 0],
      palm: { pos: [-.0892, .1318, -.0379], fingers: [-.438, -.897, -.055], palm: [.899, -.437, -.027] },
      start: pose({ thumb: [-38, -18, -21, -9, -6], ...long(-17, 28, -21) }), goal: pose({ thumb: [-38, -4, 41, 0, -13], ...long(-52, 85, -57) }),
      wait: pose({ index: [-11, 3, 82, -26], middle: [-12, 0, 91, -25], ring: [-5, -2, 84, -34], little: [-12, -5, 44, -24] }),
    },
    pinchAt({ at: [.0785, .1061, .0697], axis: [-.24, -1, .29], dir: [-.91, -.03, -.42], width: .021, hz: 30, part: 'Top', mass: .45, lifted: OPENED, opens: .28, tip: '捏住封面角往上提，书会自己张开', lift: .1, present: [0, 32, 0], others: { middle: [-41, 0, 75, -39], ring: [-41, 0, 73, -31], little: [-45, -4, 75, -33] } }),
    pinchAt({ at: [.0796, .0109, .073], axis: [.95, -1, -.12], dir: [-.59, -.46, -.81], width: .028, tripod: true, tip: '拇指伸进书页的凹口，捏住整叠', lift: .1, present: [0, 35, 0], others: { ring: [-51, 0, 60, -44], little: [-55, -4, 62, -46] },
      approach: [-.42, -.76, -.5], hover: .06, wait: pose({ index: [-21, 5.6, 85, -51], middle: [-28, -2.9, 78, -43], ring: [-51, 0, 60, -44], little: [-55, -4, 62, -46] }) }),
  ],
  finish(m) {
    if (m.name !== 'Brown' && m.name !== 'Black') return;
    m.specularIntensity = .5;                    // seen flat, dry leather does not turn into a mirror
    m.defines.PHYSICAL = '';                     // lost in the loader's copy; without it `specularIntensity` does nothing
  },
  build({ root }) {
    const own = { tooled: { value: tooling() }, pebbles: { value: leather() } }, hooks = new Map(), opening = new Opening(root), tips = new Fingertips(), letGo = slipOut();
    const way = new T.Vector3(), Z = new T.Vector3(0, 0, 1), slope = new T.Quaternion(), flat = [slope.clone(), slope.clone()];
    let drawn = 0;
    const looks = { Brown: cover(own), Black: cover(own), Silk: silk, Marbled: marbled };
    root.traverse(o => {
      if (!o.isMesh) return;
      hooks.set(o, looks[o.material.name] ?? leaves(tips.on(o)));
      o.geometry.userData.coarse = { start: o.geometry.index.count, count: 0 };      // a simplified mesh loses the bands and the leaves poke out
    });
    return {
      hooks,
      update(dt, play) {
        const { state, held, grip } = play, g = grip?.g, ease = (a, b) => T.MathUtils.smoothstep(held, a, b);
        // While the pile stands on the table the fingers wait, bent, in front of the lowest book and go
        // under it as it rises. The solver would straighten them to get them out of the way.
        if (state === 'reach') {
          drawn = 0;
          if (g.wait) for (const a of [grip.start, grip.low.angles]) a.set(g.wait.slice(7), 7);
        }
        // The upper book is drawn out over the edge of the pile first. There the fingers find room to bend under it, and only then it rises.
        if (state === 'hold' && g.draw) {
          const { x, x0 } = play.item.body, out = g.draw * ease(0, .28);
          play.aim.addScaledVector(way.setFromMatrixColumn(play.stood, 0), drawn - out);
          drawn = out;
          if (!held) play.aim.y += .0015;          // or its own weight would press it into the next book
          play.rise = Math.max(play.rise, T.MathUtils.smoothstep(Math.hypot(x.x - x0.x, x.z - x0.z), .03, .053), ease(.5, .8));
          g.lift = g.high * (.08 + .92 * play.rise);
        }
        if (g?.wait) letGo(dt, play);
        // The cover swings open first, with the spine still on the pile; from a certain slope on the whole book comes along.
        if (state === 'hold' && g.opens) {
          const { hold } = play.item.body, high = way.copy(hold.grip).applyMatrix4(play.world).y - play.ground, turns = [play.turn0, play.turn1];
          if (!held) turns.forEach((q, i) => flat[i].copy(q));
          slope.setFromAxisAngle(Z, Math.min(g.opens, Math.asin(T.MathUtils.clamp(high / .165, 0, 1))));
          turns.forEach((q, i) => q.copy(flat[i]).multiply(slope));
          // To keep the hand in the picture the page would press the book into the pile. It waits until the camera has stepped back.
          hold.pull = high < .001 && hold.goal.y < play.ground + .001 ? 0 : 11;      // 11 is what it is anyway
        }
        play.studio.reach = Math.max(play.studio.reach, .56);      // or the shadow of the forearm would end in a straight line
        const parting = tips.update(dt, play);
        return opening.update(dt, play) || parting;
      },
      dispose() { own.tooled.value.dispose(); own.pebbles.value.dispose(); },
    };
  },
};
