// The camera: a close-up per object, user orbit and zoom on top, a pull-back while something
// is in the air, and a slide along big pieces when the pointer reaches the edge.
import * as T from '/assets/salon/three.js';

const { clamp, lerp } = T.MathUtils;
const CLOSE = .45, LAMP = .3;          // nearest zoom with an empty hand; strength of the lamp behind the hand
const v3 = (a = [0, 0, 0]) => new T.Vector3(...a);

export class Stage {
  constructor(studio, play) {
    Object.assign(this, { studio, play });
    this.now = { yaw: 0, pitch: 0, dist: 1, target: v3() };
    this.user = { yaw: 0, pitch: 0, zoom: 1, slide: v3() };
    this.air = 0;
    this.base = v3();                  // where the object last stood
  }

  /** Frame an object. Views are { yaw, pitch, dist, target } in radians and metres. */
  use(spec, cut = true) {
    this.spec = spec;
    this.user = { yaw: 0, pitch: 0, zoom: 1, slide: v3() };
    this.air = 0;
    this.raised = null;
    this.base.set(0, 0, 0);
    // Big enough for the object, its shadow and the paper's sweep in every view.
    this.studio.dress(Math.max(spec.scale, spec.view.dist * .42) * 2);
    this.studio.tall = spec.scale * 2.5;
    this.studio.setProduct?.(spec.url?.match(/\/(library|entries)\//) ? this.play.item : null);
    if (cut) this.#goal(this.now);
    this.show();
  }
  /** Draw a few times on the way to where the camera stands with the object in the air, so that nothing is new to the card by then. */
  rehearse(draw) {
    for (const air of [.35, .65, 1, 0]) { this.air = air; this.#goal(this.now); this.show(); draw(); }
  }
  reset() { this.user = { yaw: 0, pitch: 0, zoom: 1, slide: v3() }; }
  orbit(dx, dy) { this.user.yaw -= dx; this.user.pitch = clamp(this.user.pitch + dy, -1.2, 1.2); }
  // With something in the hand one can go right up to the fingers, however big it is.
  zoom(k) { this.user.zoom = clamp(this.user.zoom * k, this.play.state === 'hold' ? Math.min(CLOSE, .75 / this.#lifted().dist) : CLOSE, 2.2); }
  #lifted() { return this.raised ?? this.spec.lifted ?? this.spec.view; }

  #goal(out) {
    const a = this.spec.view, b = this.#lifted(), u = this.user, t = this.air * this.air * (3 - 2 * this.air), { aspect, fov } = this.studio.camera;
    // Step back on narrow screens; from something tall only as far as it and the arm beside it need.
    const wide = clamp(1.25 / aspect, 1, 2.1), need = (this.play.item.body.size.x / 2 + .45) / (b.dist * Math.tan(fov * Math.PI / 360) * aspect), tall = clamp(need, Math.min(wide, 1.25), wide);
    out.yaw = lerp(a.yaw, b.yaw, t) + u.yaw;
    out.pitch = clamp(lerp(a.pitch, b.pitch, t) + u.pitch, -.02, 1.35);
    // Distances blend geometrically so the pull-back feels even.
    out.dist = a.dist * (b.dist / a.dist) ** t * u.zoom * wide ** (1 - t) * tall ** t;
    out.target.set(...a.target).add(u.slide).lerp(v3(b.target), t).add(this.base);
    // Keep the point of impact in the frame while a held vessel is tipped.
    const liquid = this.play.item.liquid;
    if (liquid?.directed) {
      const factor = T.MathUtils.smoothstep(liquid.deg, 20, 85) * t;
      if(liquid.shape.wide){
        // During a pour keep the low rim and its landing point in view.
        // Preserve the user's orbit and the normal lift camera.
        const pour=T.MathUtils.smoothstep(liquid.deg,8,64)*t;
        out.yaw=lerp(out.yaw,.90+u.yaw,pour);
        out.pitch=clamp(lerp(out.pitch,.53+u.pitch,pour),-.02,1.35);
      }
      out.target.y *= 1 - .35 * factor;
      out.dist *= 1 + .17 * factor;
    }
    // Zooming in goes to the hand that holds on, not to the middle of the object.
    if (this.play.state === 'hold') out.target.lerp(this.play.pos, T.MathUtils.smoothstep(1 - u.zoom, .05, .7) * t);
    return out;
  }

  /** Advance; returns how far the view moved, relative to its distance. */
  update(dt) {
    const { play, spec } = this, n = this.now, was = { ...n, target: n.target.clone() };
    const up = play.state === 'hold' && play.held > .12, down = !up && play.item?.body.asleep !== false && !play.rising;
    if (up) this.raised = play.grip?.g.lifted;
    if (up) this.air = Math.min(1, this.air + dt / (spec.liftTime ?? 1.1));
    else if (down || this.air < 1) this.air = Math.max(0, this.air - dt / 1.2);
    if (play.state === 'free' && play.item?.body.asleep && !play.rising) this.base.set(play.world.elements[12], 0, play.world.elements[14]);
    if (play.state !== 'hold' && this.user.zoom < CLOSE - .001) this.user.zoom += (CLOSE - this.user.zoom) * (1 - Math.exp(-dt * 6));
    this.#slide(dt);
    const g = this.#goal({ target: v3() }), k = 1 - Math.exp(-dt * 9);
    n.yaw += (g.yaw - n.yaw) * k; n.pitch += (g.pitch - n.pitch) * k;
    n.dist *= (g.dist / n.dist) ** k;
    n.target.lerp(g.target, k);
    this.show(dt);
    return Math.max(Math.abs(n.yaw - was.yaw), Math.abs(n.pitch - was.pitch), Math.abs(n.dist / was.dist - 1), n.target.distanceTo(was.target) / n.dist);
  }

  // Near the screen edge the view glides along the object, within the box the spec allows.
  #slide(dt) {
    const box = this.spec.slide, { play } = this;
    if (!box || this.air > 0 || play.idle) return;
    const push = x => Math.sign(x) * Math.max(0, Math.abs(x) - .62) / .38;
    const x = push(play.pointer.x), y = push(play.pointer.y);
    if (!x && !y) return;
    const cam = this.studio.camera, right = v3().setFromMatrixColumn(cam.matrixWorld, 0), up = v3().setFromMatrixColumn(cam.matrixWorld, 1), s = this.user.slide;
    s.addScaledVector(right, x * dt * this.now.dist * .55).addScaledVector(up, y * dt * this.now.dist * .4);
    s.clamp(v3(box[0]), v3(box[1]));
  }

  show(dt = 1) {
    const { studio, now: n } = this, c = studio.camera, q = Math.cos(n.pitch);
    c.position.set(n.target.x + n.dist * Math.sin(n.yaw) * q, Math.max(.02, n.target.y + n.dist * Math.sin(n.pitch)), n.target.z + n.dist * Math.cos(n.yaw) * q);
    c.lookAt(n.target);
    c.updateMatrixWorld();
    studio.focus.copy(n.target);
    // The lamp behind the hand: aimed between wrist and forearm, as seen from here.
    const { halo, haloSize } = studio.paper, hand = this.play.pos, d = v3([-.1, 0, 0]).applyQuaternion(this.play.rot).add(hand).sub(c.position).normalize(), was = v3([halo.value.x, halo.value.y, halo.value.z]).lerp(d, 1 - Math.exp(-dt * 7)).normalize();
    halo.value.set(was.x, was.y, was.z, LAMP);
    haloSize.value = .8 * Math.tan(c.fov * Math.PI / 360);
    studio.place(this.base, dt);
    studio.reach = n.dist * .3 * Math.max(1, Math.min(1.7, c.aspect));
    studio.aoRadius = Math.min(.12, n.dist * .032);
    studio.aperture = n.dist * .0028;
    // Metres per pixel at the hand's distance decide how much of its mesh is worth drawing.
    const high = 2 * n.dist * Math.tan(c.fov * Math.PI / 360);
    this.play.hand.detail(high / Math.max(1, studio.renderer.domElement.clientHeight), high / studio.main.height);
  }
}
