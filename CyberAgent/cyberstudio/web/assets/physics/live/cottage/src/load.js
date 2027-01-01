// Load the hand and the objects, and give every material the studio's lighting.
import * as T from '../vendor/three/three.module.js';
import { GLTFLoader } from '../vendor/three/addons/loaders/GLTFLoader.js';
import { MeshoptDecoder } from '../vendor/three/addons/libs/meshopt_decoder.module.js';
import { adopt } from './studio.js';
import { Hand } from './hand.js';
import { coarsen } from './coarse.js';
import { mirrorHook } from './mirror.js';

const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder);

export const loadHand = async on => new Hand(await loader.loadAsync(new URL('../assets/hand.glb',import.meta.url).href, on));

// Unlike three's own loader this one can be called off.
async function fetchModel(url, signal, on) {
  const r = await fetch(url, { signal });
  if (!r.ok) throw new Error(`${r.status} ${url}`);
  const total = +r.headers.get('content-length'), parts = [];
  let loaded = 0;
  for (const from = r.body.getReader(); ;) {
    const { done, value } = await from.read();
    if (done) break;
    parts.push(value);
    on?.({ loaded: loaded += value.length, total });
  }
  return loader.parseAsync(await new Blob(parts).arrayBuffer(), '');
}

/** Returns what Play.use() takes: { spec, root, extras }. */
export async function loadObject(spec, studio, signal, on) {
  const { scene: root } = await fetchModel(spec.url, signal, on), pictures = new Set(), done = new Map();
  root.traverse(o => { for (const v of Object.values(o.material ?? {})) if (v?.isTexture) pictures.add(v); });
  const extras = await spec.build?.({ root, spec, studio, T }) ?? null;
  root.traverse(o => {
    if (!o.isMesh || o.userData.pile) return;
    o.castShadow = o.receiveShadow = true;
    const own = extras?.hooks?.get(o), key = own ? o : o.material;
    if (!done.has(key)) {
      const m = T.MeshStandardMaterial.prototype.copy.call(new T.MeshPhysicalMaterial(), o.material);
      spec.finish?.(m, o);
      const { mirror } = m.userData;             // set by `finish`: the hand shows in this surface
      done.set(key, adopt(m, ...[own].flat().filter(Boolean), ...(mirror ? [mirrorHook(mirror === true ? .06 : mirror)] : [])));
    }
    o.material = done.get(key);
    if (o.material.transparent || o.material.transmission > 0) o.castShadow = false;   // glass lets the light through
    coarsen(o, Math.max(.0015, spec.scale / 320));
  });
  return { spec, root, extras, pictures };
}

/** Meshes an object keeps outside its own transform, and fur that only shadows in stills. */
export function enter(item, studio) {
  for (const o of item.extras?.loose ?? []) { studio.scene.add(o); if (o.userData.glow) studio.glow.add(o); }
  for (const p of item.extras?.piles ?? []) studio.piles.add(p);
}
/** Give back the graphics memory of an object that is not on set. */
export function discard(item) {
  const drop = x => x?.dispose?.(), clear = root => root.traverse(o => {
    if (!o.geometry) return;
    drop(o.geometry);
    for (const m of [o.material, o.customDepthMaterial].flat().filter(Boolean)) {
      for (const v of [...Object.values(m), ...Object.values(m.uniforms ?? {}).map(u => u?.value)]) if (v?.isTexture && !v.isRenderTargetTexture) drop(v);
      drop(m);
    }
    if (o.isInstancedMesh) drop(o);
  });
  for (const o of [item.root, ...(item.extras?.loose ?? [])]) clear(o);
  for (const p of item.extras?.piles ?? []) drop(p);
  item.extras?.dispose?.();
  // The renderer's own shadow material still names the last picture it used and would send it to the
  // card again; version 0 means there is nothing to send.
  for (const t of item.pictures) { drop(t); t.version = 0; t.source.data?.close?.(); }
}
export function leave(item, studio) {
  item.root.removeFromParent();
  for (const o of item.extras?.loose ?? []) { o.removeFromParent(); studio.glow.delete(o); }
  for (const p of item.extras?.piles ?? []) studio.piles.delete(p);
  const { practical } = studio;
  practical.intensity = practical.distance = 0; practical.color.set(0xffffff); delete practical.userData.steady;
}
