// A small gas or candle flame: a billboard that always burns upwards, trails behind when
// its source moves, and lights the set through the studio's practical light.
import * as T from '../vendor/three/three.module.js';

const quad = new T.PlaneGeometry(1, 1, 1, 12).translate(0, .5, 0);

export class Flame {
  /** height and width in metres; gas flames have a blue foot. `lamp: false` leaves the practical light to someone else, as with several flames. */
  constructor({ height = .03, width = .012, gas = true, power = .05, lamp = true } = {}) {
    this.height = height; this.power = power; this.lamp = lamp;
    this.lit = 0; this.time = 0;
    this.lag = new T.Vector3(); this.last = null;
    this.uniforms = { time: { value: 0 }, lit: { value: 0 }, bend: { value: new T.Vector3() }, size: { value: new T.Vector2(width * 2.4, height * 1.25) }, gas: { value: gas ? 1 : 0 }, foot: { value: new T.Vector3() } };
    this.mesh = new T.Mesh(quad, new T.ShaderMaterial({
      uniforms: this.uniforms, transparent: true, depthWrite: false, blending: T.AdditiveBlending, side: T.DoubleSide, toneMapped: false,
      vertexShader: `uniform vec2 size; uniform vec3 bend, foot; uniform float lit; varying vec2 q;
        void main() {
          q = vec2(position.x * 2., position.y);
          vec3 eye = cameraPosition - foot, side = normalize(cross(vec3(0., 1., 0.), eye) + 1e-6);
          float y = position.y * size.y * lit;
          vec3 p = foot + side * position.x * size.x + vec3(0., y, 0.) + bend * position.y * position.y;
          gl_Position = projectionMatrix * viewMatrix * vec4(p, 1.);
        }`,
      fragmentShader: `uniform float time, lit, gas; varying vec2 q;
        float h(vec2 p) { return fract(sin(dot(p, vec2(41.3, 289.1))) * 43758.5); }
        float n(vec2 p) { vec2 i = floor(p), f = fract(p); f = f * f * (3. - 2. * f);
          return mix(mix(h(i), h(i + vec2(1, 0)), f.x), mix(h(i + vec2(0, 1)), h(i + vec2(1, 1)), f.x), f.y); }
        void main() {
          float y = q.y;
          float sway = (n(vec2(time * 2.1, y * 1.7 - time * 3.4)) - .5) * .42 * y;
          float x = q.x * 1.2 + sway;
          float tip = .8 + .16 * n(vec2(time * 5.2, 3.7));
          float v = y / tip;
          float w = .36 * pow(max(v + .02, 0.), .42) * pow(max(1. - v, 0.), .62) * 1.55;
          float body = smoothstep(w, w * .35, abs(x)) * step(v, 1.);
          float core = smoothstep(w * .7, 0., abs(x)) * smoothstep(.02, .3, v) * smoothstep(1.02, .45, v);
          vec3 c = mix(vec3(9., 2.5, .35), vec3(17., 9.5, 3.6), core) * body * smoothstep(.0, .24, v) * mix(1., .62, v);
          float blue = smoothstep(.3, 0., v) * smoothstep(w + .1, w * .4, abs(x));
          c += gas * vec3(.35, .95, 3.4) * blue;
          gl_FragColor = vec4(c * lit * smoothstep(0., .03, y), 1.);
        }`,
    }));
    this.mesh.frustumCulled = false;
    this.mesh.visible = false;
    this.mesh.renderOrder = 5;
    this.mesh.userData.glow = true;
  }

  /** `at` is the burner in world space. Returns true while it lights up or dies down, 'glow' while it just burns. */
  update(dt, at, on, studio) {
    this.time += dt;
    this.lit = T.MathUtils.damp(this.lit, on ? 1 : 0, on ? 16 : 22, dt);
    const u = this.uniforms, burning = this.lit > .01;
    this.mesh.visible = burning;
    if (this.last && dt > 0) {
      const v = at.clone().sub(this.last).divideScalar(dt).multiplyScalar(-.05);
      v.y *= .4;
      if (v.length() > this.height * .8) v.setLength(this.height * .8);
      this.lag.lerp(v, 1 - Math.exp(-dt * 11));
    }
    (this.last ??= new T.Vector3()).copy(at);
    u.foot.value.copy(at); u.bend.value.copy(this.lag); u.time.value = this.time; u.lit.value = this.lit;
    if (!this.lamp) return burning && (on && this.lit > .98 ? 'glow' : true);
    const l = studio.practical, flicker = .88 + .16 * Math.sin(this.time * 23) * Math.sin(this.time * 9.7);
    l.position.copy(at); l.position.y += this.height * .55;
    l.color.setRGB(1, .58, .22);
    l.intensity = burning ? this.power * this.lit * flicker : 0;
    l.userData.steady = burning ? this.power * this.lit * .9 : 0;
    return burning && (on && this.lit > .98 ? 'glow' : true);
  }
}
