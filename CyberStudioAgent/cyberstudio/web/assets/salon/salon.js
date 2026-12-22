/* The furnished room of recording F501 in 3D, with a run in it: two hands for a step (CyberMimic B, Eval) or the whole robot
   for a task (CyberMimic C). Room, lights and materials come from the Christmas Salon demo; the people who made it exported
   it from christmas_salon_scene.blend. Only what a run touches comes from the simulation. The room itself is scenery.

     Room(host, 'steps' | 'tasks')   show(key), pose(0..1), reset(). Dragging turns the view, the wheel moves closer,
                                     a double click goes back.

   Data: f501/room.json (tools/pipeline/hands.py), f501/body.json (tools/pipeline/body.py), salon.glb (tools/pipeline/salon.py). */
import * as THREE from './three.js';
import { GLTFLoader } from './GLTFLoader.js';
import { RoomEnvironment } from './RoomEnvironment.js';

const DATA = '/assets/f501/', UP = new THREE.Vector3(0, 0, 1), YAW = 2 * Math.atan2(.145667, .989334);
const vec = (...p) => new THREE.Vector3(...p), mix = (a, b, t) => a + (b - a) * t, two = n => String(n).padStart(2, '0');
const srgb = (...c) => c.length === 1 ? new THREE.Color(c[0]) : new THREE.Color().setRGB(...c, THREE.SRGBColorSpace);
const once = {}, get = (url, how) => once[url] = once[url] || fetch(url).then(r => { if (!r.ok) throw new Error(url); return r[how](); }).catch(e => { delete once[url]; throw e; });

/* The room, on the axes of the whole-body runs. `hands` turns it onto the axes of the hand steps, where the mantel is lower
   and deeper and where a few pieces would stand in the way of the hands. */
async function salon(renderer, kind) {
  const hands = kind === 'steps', set = new THREE.Group(), room = (await new GLTFLoader().loadAsync('/assets/salon/salon.glb')).scene;
  room.rotation.z = YAW - Math.PI / 2;
  room.position.copy(vec(-.911233, -2.84769, 0).sub(vec(5.165, 2.18, 0).applyAxisAngle(UP, room.rotation.z)));
  set.add(room);
  const at = (x, y, z) => vec(x, y, z).applyAxisAngle(UP, room.rotation.z).add(room.position), part = name => room.getObjectByName(name) || new THREE.Object3D();
  // The wall the model leaves open, panelled like the others.
  const panel = new THREE.MeshStandardMaterial({ color: 0x2d4840 }), brass = new THREE.MeshStandardMaterial({ color: 0x9e875a, roughness: .48, metalness: .35 });
  const box = (mat, w, d, h, x, y, z) => { const m = new THREE.Mesh(new THREE.BoxGeometry(w, d, h), mat); m.position.set(x, y, z); m.receiveShadow = true; room.add(m); };
  box(panel, 5.7, .08, 3, 2.7, -.08, 1.42);
  for (let x = .55; x < 5.45; x += 1.05) for (const [low, high] of [[.12, .68], [.83, 2.69]]) {
    for (const s of [-1, 1]) box(brass, .015, .02, high - low, x + s * .46, -.031, (low + high) / 2);
    for (const z of [low, high]) box(brass, .94, .02, .015, x, -.031, z);
  }
  const fire = part('East_Classical_Fireplace'), top = hands ? .852 : 1.1375;
  fire.scale.z = top / 1.12;
  if (hands) { fire.scale.x = 1.75; fire.position.x = 5.18 * (1 - 1.75); }
  for (const name of ['Prop_ClassicalBust', 'Prop_MiniAngel']) part(name).position.z += (hands ? .92 : 1.182) - 1.12;
  for (const name of hands ? ['White_Folding_Screen', 'NW_Mini_Snow_Tree', 'NW_Potted_Plant'] : ['NW_Rug_White_Gifts']) part(name).visible = false;
  room.traverse(o => {
    if (!o.isMesh) return;
    o.receiveShadow = true;
    const m = o.material;
    if (m.map) m.map.anisotropy = 4;
    if (m.name.startsWith('Mat_SnowFlockedPine') || m.name === 'Mat_SnowWhiteFur') { m.map = null; m.color.set(0x174133); m.roughness = .85; }
    if (m.name === 'Mat_EastWallPaint') { m.map = null; m.color.set(0x345950); }
    if (m.name === 'Mat_BoiserieWhite') m.color.set(0xb1ae93);
    if (/FairyLight|Glow/.test(m.name)) { m.emissive.set('#ffbb65'); m.emissiveIntensity = 3; }
  });
  const fill = new THREE.HemisphereLight(0xc5ecff, 0x6c6274, .61); fill.position.set(0, 0, 5); set.add(fill);
  const rim = new THREE.DirectionalLight(0xaddfff, .83); rim.position.set(1, -3, 2); set.add(rim, rim.target);
  const lamp = (p, color, power, range) => { const l = new THREE.PointLight(color, power, range, 2); l.position.copy(p); set.add(l); };
  lamp(at(4.05, 3.4, 1.6), 0xffad4c, 1.12, 2.9); lamp(at(2.75, 3.42, 2.08), 0xffc280, 3.15, 4.3); lamp(vec(-1.1, -2.4, 2.18), 0xffcb86, 1.15, 2.4);
  lamp(vec(-1.74, -1.62, 1.86), 0xb0e9ff, 1.3, 2.3); lamp(at(4.85, 2.81, 1.91), 0xffb662, .52, 1.4); lamp(vec(-.86, .86, 2.1), 0xa3dbff, 1.34, 2.5); lamp(vec(-1.25, -.4, 1.9), 0xffd6a1, 1.33, 2.5);
  // Tree lights: a soft disc for each bulb.
  const disc = document.createElement('canvas'), g = disc.getContext('2d'); disc.width = disc.height = 96;
  const shade = g.createRadialGradient(48, 48, 0, 48, 48, 48);
  for (const [s, c] of [[0, '#fff'], [.08, '#ffebbd'], [.22, '#ffb44a66'], [.6, '#ff92291a'], [1, '#fb751000']]) shade.addColorStop(s, c);
  g.fillStyle = shade; g.fillRect(0, 0, 96, 96);
  const map = new THREE.CanvasTexture(disc), glow = size => { const s = new THREE.Sprite(new THREE.SpriteMaterial({ map, blending: THREE.AdditiveBlending, transparent: true, depthWrite: false, toneMapped: false })); s.scale.setScalar(size); return s; };
  for (let i = 0; i < 140; i++) {
    const h = .22 + 2.04 * i / 140, r = .74 * (1 - (h - .25) / 2.58), s = glow(.08 + .058 * (i % 4) / 4);
    s.position.copy(at(4.715 + Math.cos(i * 2.4) * r, 3.63 + Math.sin(i * 2.4) * r, h)); set.add(s);
  }
  if (hands) { set.rotation.z = -YAW; set.position.set(3, 1.36, 0); }
  set.updateMatrixWorld(true);
  const pm = new THREE.PMREMGenerator(renderer), studio = new RoomEnvironment(), environment = pm.fromScene(studio, .035).texture;
  studio.dispose(); pm.dispose();
  const shell = []; room.traverse(o => { if (o.isMesh && o.visible && o.parent.visible && /^Wall|Curtain|Fireplace|Window_Mantel|Folding_Screen|Snowman|NW_.*(Plant|Tree|Cabinet)/.test(o.name)) shell.push(o); });
  // From the world to the plan of the room, where the walls are straight. The shell is what the camera may not go behind.
  return { set, environment, glow, shell, plan: room.matrixWorld.clone().invert(), world: room.matrixWorld.clone() };
}

/* Wine: the drops of a frame, and the glasses filled to what has landed in them. Both are estimates made by body.py. */
function wine(run, buf, bodies, scene) {
  const n = run.frames, p = run.pour, ml = new Float32Array(buf, p.at, n * 2), drops = new Float32Array(buf, p.at + n * 8, p.drops * 5), sizes = new Uint16Array(buf, p.at + n * 8 + p.drops * 20, n);
  const first = new Uint32Array(n + 1); for (let i = 0; i < n; i++) first[i + 1] = first[i] + sizes[i];
  const red = new THREE.MeshPhongMaterial({ color: 0x9a0b2a, specular: 0xffbbb0, shininess: 54, side: THREE.DoubleSide }), most = Math.max(1, ...sizes);
  const stream = new THREE.InstancedMesh(new THREE.SphereGeometry(1, 10, 8), red, most), one = new THREE.Matrix4(), group = new THREE.Group(); stream.frustumCulled = false; group.add(stream); scene.add(group);
  const cups = p.glasses.map((b, k) => { const body = new THREE.Mesh(new THREE.BufferGeometry(), red); body.rotation.x = Math.PI / 2; bodies[b].add(body); return { body, wall: p.inside_mm[k], ml: -1, level: 0 }; });
  return {
    pose(i) {
      cups.forEach((c, k) => {
        const want = Math.round(ml[i * 2 + k] * 10) / 10; if (want === c.ml) return;
        c.ml = want; c.body.visible = want > 0; if (!want) return;
        const line = [new THREE.Vector2(0, c.wall[0][0] / 1000)]; let held = 0, r = 0, h = 0;
        for (let j = 1; j < c.wall.length && held < want; j++) for (let z = c.wall[j - 1][0]; z < c.wall[j][0] && held < want; z++) {
          r = mix(c.wall[j - 1][1], c.wall[j][1], (z - c.wall[j - 1][0]) / (c.wall[j][0] - c.wall[j - 1][0])) / 1000; h = z / 1000; line.push(new THREE.Vector2(r, h)); held += Math.PI * r * r * 1000;
        }
        line.push(new THREE.Vector2(0, h)); c.level = h;
        c.body.geometry.dispose(); c.body.geometry = new THREE.LatheGeometry(line, 40);
      });
      stream.count = 0;
      for (let k = first[i]; k < first[i + 1]; k++) {
        const [x, y, z, r, glass] = drops.subarray(k * 5, k * 5 + 5);
        if (glass >= 0 && z < bodies[p.glasses[glass]].position.z + cups[glass].level - .0015) continue;
        stream.setMatrixAt(stream.count++, one.makeScale(r, r, r).setPosition(x, y, z));
      }
      stream.instanceMatrix.needsUpdate = true;
    },
    free() { scene.remove(group); stream.dispose(); stream.geometry.dispose(); cups.forEach(c => { c.body.removeFromParent(); c.body.geometry.dispose(); }); red.dispose(); },
  };
}

export function Room(host, kind) {
  const tasks = kind === 'tasks', canvas = document.createElement('canvas'); canvas.className = 'room'; canvas.setAttribute('aria-label', 'The simulated run in its room, in 3D. Drag to turn.');
  let renderer;
  try { renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: 'high-performance' }); } catch (e) { return null; }
  renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.toneMappingExposure = .95;
  renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  const scene = new THREE.Scene(), cam = new THREE.PerspectiveCamera(45, 1.6, .012, 32), reach = tasks ? 2 : 1.1;
  scene.background = new THREE.Color(0x18251f); cam.up.copy(UP);
  const sun = new THREE.DirectionalLight(0xffe5cb, 1); sun.castShadow = true; sun.shadow.mapSize.set(2048, 2048); sun.shadow.bias = -.00014; sun.shadow.normalBias = .0018;
  Object.assign(sun.shadow.camera, { left: -reach, right: reach, top: reach, bottom: -reach, near: .2, far: 12 }); scene.add(sun, sun.target);
  const std = o => new THREE.MeshStandardMaterial(Object.assign({ vertexColors: true, roughness: .59, metalness: .07 }, o));
  const MATERIAL = {
    solid: std(), robot: std({ roughness: .34, metalness: .34 }), clear: std({ transparent: true, opacity: .31, roughness: .12, depthWrite: false }), sleeve: std({ transparent: true, opacity: .07, depthWrite: false }),
    glow: new THREE.MeshBasicMaterial({ vertexColors: true, toneMapped: false }), lamp: new THREE.MeshBasicMaterial({ color: 0x213030 }),
  };
  const LAMP = [new THREE.Color(0x213030), new THREE.Color(0x2bff5a)];
  let doc = null, bodies = [], shell = [], flames = [], plan = null, world = null, run = null, view = null, track = null, power = null, poured = null, dirty = true, at = 0, asked = 0, lost = false;
  const turn = { az: 0, el: 0, zoom: 1 }, want = { az: 0, el: 0, zoom: 1 };

  function add(p, buf, parent, robot) {
    const g = new THREE.BufferGeometry(), n = p.vertices * 3, raw = new Uint16Array(buf, p.position, n), rgb = new Uint8Array(buf, p.color, n), pos = new Float32Array(n), col = new Float32Array(n), c = new THREE.Color();
    for (let i = 0; i < n; i++) pos[i] = p.origin[i % 3] + raw[i] * p.scale;
    for (let i = 0; i < n; i += 3) { c.setRGB(rgb[i] / 255, rgb[i + 1] / 255, rgb[i + 2] / 255, THREE.SRGBColorSpace); col[i] = c.r; col[i + 1] = c.g; col[i + 2] = c.b; }
    g.setAttribute('position', new THREE.BufferAttribute(pos, 3)); g.setAttribute('normal', new THREE.BufferAttribute(new Int8Array(buf, p.normal, n), 3, true)); g.setAttribute('color', new THREE.BufferAttribute(col, 3));
    g.setIndex(new THREE.BufferAttribute(new (p.vertices < 65536 ? Uint16Array : Uint32Array)(buf, p.index, p.indices), 1));
    const mesh = new THREE.Mesh(g, MATERIAL[robot && p.kind === 'solid' ? 'robot' : p.kind]);
    mesh.castShadow = mesh.receiveShadow = p.kind === 'solid'; parent.add(mesh);
  }
  const loaded = (async () => {
    const [room, shapes, own, robot, place] = await Promise.all([get(DATA + 'room.json', 'json'), get(DATA + 'room.bin', 'arrayBuffer'),
      ...(tasks ? [get(DATA + 'body.json', 'json'), get(DATA + 'body.bin', 'arrayBuffer')] : [null, null]), salon(renderer, kind)]);
    doc = own || room; plan = place.plan; world = place.world; shell = place.shell;
    scene.environment = place.environment; scene.environmentIntensity = .17; scene.add(place.set);
    bodies = doc.bodies.map(() => { const g = new THREE.Group(); g.visible = false; scene.add(g); return g; });
    const from = new Map(doc.bodies.map((b, i) => [tasks ? b.room : i, i]));
    for (const p of room.parts) if (p.body < 0 ? !tasks : from.has(p.body)) add(p, shapes, p.body < 0 ? scene : bodies[from.get(p.body)], !tasks && p.body >= 0 && room.bodies[p.body].hand);
    if (tasks) for (const p of own.parts) add(p, robot, bodies[p.body], own.bodies[p.body].robot);
    const drop = new THREE.LatheGeometry([[0, -1], [.76, -.82], [1, -.47], [.9, -.08], [.58, .34], [.25, .8], [0, 1.27]].map(p => new THREE.Vector2(...p)), 16).rotateX(Math.PI / 2), hot = new THREE.MeshBasicMaterial({ color: 0xfff2af, toneMapped: false });
    doc.bodies.forEach((b, i) => {
      if (!b.name.startsWith('burn')) return;
      const flame = new THREE.Mesh(drop, hot), halo = place.glow(.098), light = new THREE.PointLight(0xffa444, 0, .7, 2);   // the light stays in the scene: taking lights away would build every material again
      flame.position.z = halo.position.z = .015; bodies[i].add(flame, halo); scene.add(light); flames.push({ body: bodies[i], flame, light });
    });
    return true;
  })().catch(e => { console.warn('The 3D room is not available:', e); return false; });
  const motion = key => get(DATA + (tasks ? `body-${key}.bin` : `motion-${two(key)}.bin`), 'arrayBuffer').catch(() => null);

  const size = () => {
    const w = host.clientWidth, h = host.clientHeight; if (!w || !h) return;
    renderer.setPixelRatio(Math.min(1.5, devicePixelRatio || 1)); renderer.setSize(w, h, false);
    cam.aspect = w / h; cam.fov = 2 * Math.atan(Math.tan((doc ? doc.fov : 45) * Math.PI / 360) * Math.min(1, 1.6 / cam.aspect)) * 180 / Math.PI; cam.updateProjectionMatrix(); dirty = true;
    if (run) api.pose(at);   // a new size clears the canvas, and this comes after the frame was drawn
  };
  new ResizeObserver(size).observe(host);
  let from = null;
  canvas.addEventListener('pointerdown', e => { from = [e.clientX, e.clientY]; canvas.setPointerCapture(e.pointerId); canvas.classList.add('held'); });
  canvas.addEventListener('pointermove', e => { if (!from) return; want.az -= (e.clientX - from[0]) * .35; want.el -= (e.clientY - from[1]) * .3; from = [e.clientX, e.clientY]; dirty = true; api.turned = true; });
  for (const name of ['pointerup', 'pointercancel']) canvas.addEventListener(name, () => { from = null; canvas.classList.remove('held'); });
  canvas.addEventListener('wheel', e => { e.preventDefault(); want.zoom = Math.min(3.2, Math.max(.35, want.zoom * Math.exp(e.deltaY * .0012))); dirty = true; api.turned = true; }, { passive: false });
  canvas.addEventListener('dblclick', () => api.reset());
  canvas.addEventListener('webglcontextlost', e => { e.preventDefault(); lost = true; canvas.style.visibility = 'hidden'; });
  canvas.addEventListener('webglcontextrestored', () => { lost = false; canvas.style.visibility = ''; dirty = true; });

  const qa = new THREE.Quaternion(), qb = new THREE.Quaternion(), look = vec(), eye = vec(), a3 = vec(), b3 = vec(), ray = new THREE.Raycaster();
  // The camera stays in the room: on the plan it may not leave this box, stand in the Christmas tree or go behind a wall, so it comes closer instead.
  const LOW = [.25, .1, .06], HIGH = [5.05, 5.3, 2.55];
  function inside() {
    a3.copy(look).applyMatrix4(plan); b3.copy(eye).applyMatrix4(plan);
    let t = 1;
    for (const [i, k] of ['x', 'y', 'z'].entries()) { const d = b3[k] - a3[k]; if (b3[k] > HIGH[i]) t = Math.min(t, (HIGH[i] - a3[k]) / d); if (b3[k] < LOW[i]) t = Math.min(t, (LOW[i] - a3[k]) / d); }
    const tree = k => Math.hypot(mix(a3.x, b3.x, k) - 4.715, mix(a3.y, b3.y, k) - 3.63) < 1.05 * (1 - (mix(a3.z, b3.z, k) - .25) / 2.9);
    while (tasks && t > .05 && tree(t)) t -= .01;
    if (t < 1) eye.lerpVectors(look, eye, Math.max(.05, t));
    const far = ray.far = look.distanceTo(eye); ray.set(look, a3.copy(eye).sub(look).normalize());
    const hit = ray.intersectObjects(shell, false)[0]; if (hit) eye.lerpVectors(look, eye, Math.max(.05, (hit.distance - .08) / far));
  }
  function apply() {
    const N = run.frames, k = Math.min(N - 1, Math.max(0, at * N - .5)), a = Math.floor(k), b = Math.min(N - 1, a + 1), t = k - a, M = run.move.length, S = run.scale, O = run.origin;
    for (let j = 0; j < M; j++) {
      const g = bodies[run.move[j]], p = (a * M + j) * 7, q = (b * M + j) * 7, here = track[p + 3] || track[p + 4] || track[p + 5] || track[p + 6], next = track[q + 3] || track[q + 4] || track[q + 5] || track[q + 6];
      g.visible = !!here; if (!here) continue;
      const u = next ? t : 0;
      g.position.set(O[0] + (mix(track[p], track[q], u) + 32768) * S, O[1] + (mix(track[p + 1], track[q + 1], u) + 32768) * S, O[2] + (mix(track[p + 2], track[q + 2], u) + 32768) * S);
      qa.set(track[p + 4], track[p + 5], track[p + 6], track[p + 3]).normalize();
      if (u) { qb.set(track[q + 4], track[q + 5], track[q + 6], track[q + 3]).normalize(); qa.slerp(qb, u); }
      g.quaternion.copy(qa);
    }
    MATERIAL.lamp.color.copy(LAMP[power[a]]);
    flames.forEach((f, i) => { f.light.intensity = f.body.visible ? .022 : 0; f.light.position.copy(f.body.position); f.light.position.z += .02; f.flame.scale.set(.0048, .005, .015 + .002 * Math.sin(k * .6 + i)); });
    if (poured) poured.pose(a);
    const v = i => mix(view[a * 6 + i], view[b * 6 + i], t);
    for (const w of ['az', 'el', 'zoom']) turn[w] = Math.abs(want[w] - turn[w]) < .002 ? want[w] : mix(turn[w], want[w], .28);
    const el0 = v(5); want.el = Math.min(-4 - el0, Math.max(-88 - el0, want.el));
    const az = (v(4) + turn.az) * Math.PI / 180, tilt = Math.min(-3, Math.max(-88.5, el0 + turn.el)) * Math.PI / 180, dist = v(3) * turn.zoom;
    look.set(v(0), v(1), v(2)); eye.set(look.x - dist * Math.cos(tilt) * Math.cos(az), look.y - dist * Math.cos(tilt) * Math.sin(az), look.z - dist * Math.sin(tilt));
    inside(); cam.position.copy(eye); cam.lookAt(look);
    sun.target.position.copy(look); sun.position.set(-2.35, 2.8, 5.7).applyAxisAngle(UP, tasks ? 0 : -YAW).add(look);
  }
  const api = {
    canvas, turned: false, loaded,
    async show(key) {
      const mine = ++asked, [ok, buf] = await Promise.all([loaded, motion(key)]);
      if (mine !== asked) return false;
      if (!ok || !buf) { run = null; canvas.remove(); if (ok) host.dataset.wait = 'This run could not be loaded'; return false; }   // never the run before it under the new name
      delete host.dataset.wait;
      run = tasks ? doc.runs[key] : doc.steps[key - 1]; run.key = key; const N = run.frames, M = run.move.length;
      view = new Float32Array(buf, 0, N * 6); track = new Int16Array(buf, N * 24, N * M * 7); power = new Uint8Array(buf, N * 24 + N * M * 14, N);
      if (poured) poured.free(); poured = run.pour ? wine(run, buf, bodies, scene) : null;
      bodies.forEach(g => { g.visible = false; });
      for (const [i, ...p] of run.still) { const g = bodies[i]; g.visible = true; g.position.set(p[0], p[1], p[2]); g.quaternion.set(p[4], p[5], p[6], p[3]).normalize(); }
      at = 0; dirty = true; size();
      if (!canvas.isConnected) host.insertBefore(canvas, host.firstChild);
      return true;
    },
    prepare(key) { motion(key); },
    seconds: key => tasks && doc && doc.runs[key] ? doc.runs[key].frames / doc.fps : 0,
    pose(f) { if (f !== at) { at = f; dirty = true; } if (!run || !dirty || lost || !host.clientWidth) return; dirty = false; apply(); if (turn.az !== want.az || turn.el !== want.el || turn.zoom !== want.zoom) dirty = true; renderer.render(scene, cam); },
    reset() { Object.assign(want, { az: 0, el: 0, zoom: 1 }); turn.az = ((turn.az + 180) % 360 + 360) % 360 - 180; api.turned = false; dirty = true; },
    get step() { return run && run.key; }, get camera() { return cam; }, get info() { return renderer.info.render; },
  };
  return api;
}
