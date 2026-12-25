// Load the hand and the objects, and give every material the studio's lighting.
import * as T from '/assets/salon/three.js';
import { GLTFLoader } from '/assets/salon/GLTFLoader.js';
import { MeshoptDecoder } from './meshopt_decoder.js';
import { adopt } from './studio.js';
import { Hand } from './hand.js';
import { coarsen } from './coarse.js';

const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder), here = url => new URL('../' + url, import.meta.url).href;

export const loadHand = async on => new Hand(await loader.loadAsync(here('assets/hand.glb'), on));

/** Returns what Play.use() takes: { spec, root, extras }. */
export async function loadObject(spec, studio, on) {
  const { scene: root } = await loader.loadAsync(here(spec.url), on);
  const extras = await spec.build?.({ root, spec, studio, T }) ?? null, done = new Map();
  root.traverse(o => {
    if (!o.isMesh || o.userData.pile) return;
    o.castShadow = o.receiveShadow = true;
    const own = extras?.hooks?.get(o), key = own ? o : o.material;
    if (!done.has(key)) {
      const m = T.MeshStandardMaterial.prototype.copy.call(new T.MeshPhysicalMaterial(), o.material);
      spec.finish?.(m, o);
      done.set(key, adopt(m, ...[own].flat().filter(Boolean)));
    }
    o.material = done.get(key);
    coarsen(o, Math.max(.0015, spec.scale / 320));
  });
  if (spec.liquid?.volume_ml > 0) {
    const { Liquid } = await import('./liquid.js');
    const liquid = new Liquid(spec, root);
    return { spec, root, liquid, extras: { ...extras, loose: [...(extras?.loose ?? []), liquid.group] } };
  }
  return { spec, root, extras };
}

/** Meshes an object keeps outside its own transform, and fur that only shadows in stills. */
export function enter(item, studio) {
  for (const o of item.extras?.loose ?? []) { studio.scene.add(o); if (o.userData.glow) studio.glow.add(o); }
  for (const p of item.extras?.piles ?? []) studio.piles.add(p);
}
export function leave(item, studio) {
  item.root.removeFromParent();
  for (const o of item.extras?.loose ?? []) { o.removeFromParent(); studio.glow.delete(o); }
  for (const p of item.extras?.piles ?? []) studio.piles.delete(p);
  studio.practical.intensity = 0;
}
