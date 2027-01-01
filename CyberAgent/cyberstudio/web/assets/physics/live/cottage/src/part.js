// One piece of an object that a grip may take on its own, such as the fork from beside a plate.
// While it is away the rest stays where it stood; let go, it returns to its place.
import * as T from '../vendor/three/three.module.js';
import { Body } from './body.js';
import { bvhOf, pointsOf } from './bvh.js';
import { Contact } from './contact.js';

export class Part {
  /** `names` are nodes of the model; `mass` in kg. */
  constructor(root, names, hand, { mass = .1, collide = () => true, ...body } = {}) {
    this.nodes = names.map(n => {
      const node = root.getObjectByName(n);
      if (!node) throw new Error(`No node called ${n} in the model`);
      return node;
    });
    this.meshes = new Set();
    for (const n of this.nodes) n.traverse(o => { if (o.isMesh) this.meshes.add(o); });
    this.contact = new Contact(hand, bvhOf(root, m => this.meshes.has(m) && collide(m)));
    this.body = new Body(pointsOf(root, m => this.meshes.has(m)), mass, body);
    // Where each node belongs: its own matrix, and its parent's inside the object.
    const inv = root.matrixWorld.clone().invert();
    this.own = this.nodes.map(n => ({ rest: (n.matrixAutoUpdate && n.updateMatrix(), n.matrix.clone()), up: inv.clone().multiply(n.parent.matrixWorld), auto: n.matrixAutoUpdate }));
  }
  has(mesh) { return this.meshes.has(mesh); }

  /** `home` is where the object stands, `world` where the piece has been taken. */
  move(home, world) {
    const by = home.clone().invert().multiply(world);
    this.nodes.forEach((n, i) => {
      const { rest, up } = this.own[i];
      n.matrixAutoUpdate = false;
      n.matrix.copy(up).invert().multiply(by).multiply(up).multiply(rest);
    });
  }
  back() { this.nodes.forEach((n, i) => { n.matrix.copy(this.own[i].rest); n.matrixAutoUpdate = this.own[i].auto; }); }
}
