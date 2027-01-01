// The original room renderer, driven by the same capture clock as the video.
export async function mountRoom(stage, openObject) {
 const [room, buf]=await Promise.all([Flow.json('/assets/scene/f501-room.json'),fetch('/assets/scene/f501-room.bin').then(r=>r.arrayBuffer())]);
 const tracks = new Float32Array(buf, room.tracks.offset, room.frames * room.tracks.bodies * room.tracks.width);
 const joints = new Int16Array(buf, room.person.offset, room.frames * 192);
 let follow=true;
let renderer = null, salon = null;
try {
  renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: 'high-performance' });
  renderer.outputEncoding = THREE.sRGBEncoding;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.05;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  stage.insertBefore(renderer.domElement, stage.firstChild);
} catch {
  renderer = null;
  stage.classList.add('flat');
  throw new Error('WebGL unavailable');
}

const scene = new THREE.Scene();
scene.background = new THREE.Color(0x060b09);
scene.fog = new THREE.Fog(0x060b09, 9, 22);
const cam = new THREE.PerspectiveCamera(36, 1, 0.05, 60);
const controls = new THREE.OrbitControls(cam, renderer ? renderer.domElement : document.createElement('canvas'));
controls.enableDamping = true;
controls.maxPolarAngle = Math.PI * 0.495;
controls.minDistance = 0.6; controls.maxDistance = 12;
cam.position.set(2.5, 2.7, 2.2);
controls.target.set(-0.4, 0.9, 1.2);
const lin = hex => new THREE.Color(hex).convertSRGBToLinear();
const ambient = new THREE.HemisphereLight(0xdfeee6, 0x1a211d, 0.9);
scene.add(ambient);
const sun = new THREE.DirectionalLight(0xfff1dc, 1.5);
sun.position.set(2.2, 6, 3.5); sun.castShadow = true;
sun.shadow.mapSize.set(2048, 2048); sun.shadow.bias = -0.0004; sun.shadow.normalBias = 0.02;
Object.assign(sun.shadow.camera, { left: -5, right: 5, top: 5, bottom: -5, near: 0.5, far: 16 });
scene.add(sun, sun.target);
const floor = new THREE.Mesh(new THREE.CircleGeometry(9, 72), new THREE.MeshStandardMaterial({ color: lin(0x18211c), roughness: 0.92, metalness: 0 }));
floor.rotation.x = -Math.PI / 2; floor.receiveShadow = true; scene.add(floor);
const grid = new THREE.GridHelper(18, 36, 0x2c4a3a, 0x16241d);
grid.position.y = 0.002; grid.material.transparent = true; grid.material.opacity = 0.55; scene.add(grid);
// The recording has z up. Everything of it lives in this group, in its own coordinates.
const world = new THREE.Group(); world.rotation.x = -Math.PI / 2; scene.add(world);

function resize() {
  if (!renderer) return;
  const w = stage.clientWidth || 640, h = stage.clientHeight || 480;
  cam.aspect = w / h; cam.updateProjectionMatrix();
  renderer.setPixelRatio(Math.min(2, devicePixelRatio));
  renderer.setSize(w, h, false);
}
new ResizeObserver(resize).observe(stage);

/* ---------- the twin: the room, its furniture and the objects ---------- */
const bodies = [];   // one group per rigid body of the twin, placed by its pose
const GLOW = lin(0xffa53a);
function geometryOf(kind, mesh, size) {
  if (kind === 7) {
    const [po, nv, io, nt] = room.meshes[mesh], g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(new Float32Array(buf, po, nv * 3), 3));
    g.setIndex(new THREE.BufferAttribute(new Uint16Array(buf, io, nt * 3), 1));
    g.computeVertexNormals();
    return g;
  }
  if (kind === 6) return new THREE.BoxGeometry(2 * size[0], 2 * size[1], 2 * size[2]);
  if (kind === 5) return new THREE.CylinderGeometry(size[0], size[0], 2 * size[1], 28).rotateX(Math.PI / 2);
  if (kind === 3) {   // a capsule along z: a tube closed by two half spheres
    const g = new THREE.CylinderGeometry(size[0], size[0], 2 * size[1], 20).rotateX(Math.PI / 2);
    return g;
  }
  if (kind === 4) return new THREE.SphereGeometry(1, 24, 16).scale(size[0], size[1], size[2]);
  return new THREE.SphereGeometry(size[0], 20, 14);
}
function buildRoom() {
  for (const b of room.bodies) {
    const g = new THREE.Group(); g.userData.parts = [];
    if (b.pose) place(g, b.pose, 0);
    world.add(g); bodies[b.id] = g;
  }
  for (const [body, kind, mesh, pos, quat, size, rgba] of room.items) {
    const m = new THREE.Mesh(geometryOf(kind, mesh, size), new THREE.MeshStandardMaterial({
      color: new THREE.Color(rgba[0], rgba[1], rgba[2]).convertSRGBToLinear(), roughness: 0.78, metalness: 0,
      transparent: rgba[3] < 1, opacity: rgba[3], emissive: GLOW, emissiveIntensity: 0,
    }));
    m.position.fromArray(pos); m.quaternion.set(quat[1], quat[2], quat[3], quat[0]);
    m.castShadow = rgba[3] >= 1; m.receiveShadow = true;
    if (kind === 3) for (const s of [1, -1]) { const cap = new THREE.Mesh(new THREE.SphereGeometry(size[0], 20, 12), m.material); cap.position.z = s * size[1]; cap.castShadow = true; m.add(cap); }
    bodies[body].add(m); bodies[body].userData.parts.push(m);
  }
}
function place(g, a, o) { g.position.set(a[o], a[o + 1], a[o + 2]); g.quaternion.set(a[o + 4], a[o + 5], a[o + 6], a[o + 3]); }

/* ---------- the person: joints and the bones between them ---------- */
let bones = null, dots = null;
const jp = new Float32Array(64 * 3), M = new THREE.Matrix4(), Q = new THREE.Quaternion(), UP = new THREE.Vector3(0, 1, 0), A = new THREE.Vector3(), B = new THREE.Vector3(), D = new THREE.Vector3(), S = new THREE.Vector3();
function buildPerson() {
  const skin = new THREE.MeshStandardMaterial({ color: lin(0x69edac), roughness: 0.45, emissive: lin(0x1f8f5c), emissiveIntensity: 0.55 });
  bones = new THREE.InstancedMesh(new THREE.CylinderGeometry(1, 1, 1, 10), skin, 63);
  dots = new THREE.InstancedMesh(new THREE.SphereGeometry(1, 14, 10), skin, 64);
  bones.castShadow = dots.castShadow = true; bones.frustumCulled = dots.frustumCulled = false;
  world.add(bones, dots);
}
function drawPerson(f0, f1, a) {
  const o0 = f0 * 192, o1 = f1 * 192, k = room.person.unit_m, par = room.person.parents;
  for (let i = 0; i < 192; i++) jp[i] = k * (joints[o0 + i] + (joints[o1 + i] - joints[o0 + i]) * a);
  let n = 0;
  for (let j = 0; j < 64; j++) {
    const r = j < 22 ? 0.03 : 0.0075;
    A.fromArray(jp, 3 * j);
    M.compose(A, Q.identity(), S.setScalar(j === 15 ? 0.09 : r)); dots.setMatrixAt(j, M);   // joint 15 is the head
    if (par[j] < 0) continue;
    B.fromArray(jp, 3 * par[j]); D.subVectors(A, B);
    const len = D.length() || 1e-6;
    Q.setFromUnitVectors(UP, D.multiplyScalar(1 / len));
    M.compose(B.addScaledVector(D, len / 2), Q, S.set(j < 22 ? 0.022 : 0.0055, len, j < 22 ? 0.022 : 0.0055));
    bones.setMatrixAt(n++, M);
  }
  bones.instanceMatrix.needsUpdate = dots.instanceMatrix.needsUpdate = true;
}

/* ---------- playback ---------- */
const P = new THREE.Vector3(), QA = new THREE.Quaternion(), QB = new THREE.Quaternion(), aim = new THREE.Vector3();
function apply(T, jump) {
  const f = Math.min(room.frames - 1, Math.max(0, T * room.fps)), f0 = Math.floor(f), f1 = Math.min(room.frames - 1, f0 + 1), a = f - f0;
  const w = room.tracks.width, nb = room.tracks.bodies;
  for (const b of room.bodies) {
    if (b.track == null) continue;
    const o0 = (f0 * nb + b.track) * w, o1 = (f1 * nb + b.track) * w, g = bodies[b.id];
    g.position.set(tracks[o0] + (tracks[o1] - tracks[o0]) * a, tracks[o0 + 1] + (tracks[o1 + 1] - tracks[o0 + 1]) * a, tracks[o0 + 2] + (tracks[o1 + 2] - tracks[o0 + 2]) * a);
    QA.set(tracks[o0 + 4], tracks[o0 + 5], tracks[o0 + 6], tracks[o0 + 3]); QB.set(tracks[o1 + 4], tracks[o1 + 5], tracks[o1 + 6], tracks[o1 + 3]);
    g.quaternion.copy(QA).slerp(QB, a);
  }
  drawPerson(f0, f1, a);
  if (follow) {   // the view travels with the pelvis and keeps its angle
    aim.set(jp[0], Math.max(0.85, jp[2]), -jp[1]);
    P.subVectors(aim, controls.target).multiplyScalar(jump ? 1 : .06);
    controls.target.add(P); cam.position.add(P);
  }
}
buildRoom();buildPerson();resize();
const keys={receiver:'receiver',lighter:'lighter',gluegun:'glue',box:'box',lid:'lid',chair:'chair',bottle:'wine'};
const mapped=new Map();
for(const obj of room.objects) for(const id of obj.bodies){
  const model=keys[obj.id];
  if(!model)continue;
  for(const mesh of bodies[id].userData.parts)mapped.set(mesh,model);
}
let lastFocus='',hover='',down=null,dirty=true,prev=-1,prevT=-1;
function focus(keys){
  const signature=keys.join(',')+'|'+hover;
  if(signature===lastFocus)return;
  for(const [mesh,key] of mapped) {
    mesh.material.emissive.setHex(key===hover?0x49ec98:0xe68c21).convertSRGBToLinear();
    mesh.material.emissiveIntensity=key===hover ? .56 : keys.includes(key) ? .28 : 0;
  }
  lastFocus=signature;dirty=true;
}
const ray=new THREE.Raycaster(), pointer=new THREE.Vector2();
function hit(e){
  const r=stage.getBoundingClientRect();
  pointer.set((e.clientX-r.left)*2/r.width-1,1-(e.clientY-r.top)*2/r.height);
  ray.setFromCamera(pointer,cam);
  const nearest=ray.intersectObjects([...mapped.keys()],false)[0];
  return nearest?mapped.get(nearest.object):null;
}
const canvas=renderer.domElement;
canvas.addEventListener('pointerdown',e=>{down=[e.clientX,e.clientY,e.button]});
canvas.addEventListener('pointermove',e=>{
  if(e.buttons || stage.classList.contains('mini'))return;
  const k=hit(e),name=k&&openObject(k,false);
  hover=name?k:'';
  canvas.style.cursor=name?'pointer':'grab';
  canvas.title=name ? name+' ↗' : stage.title;
});
canvas.addEventListener('pointerleave',()=>{hover=''});
canvas.addEventListener('pointerup',e=>{
  if(!down || down[2]!==0||stage.classList.contains('mini'))return;
  const moved=Math.hypot(e.clientX-down[0],e.clientY-down[1]);down=null;
  if(moved<5){const k=hit(e);if(k)openObject(k,true)}
});
controls.addEventListener('change',()=>dirty=true);
new ResizeObserver(()=>dirty=true).observe(stage);
function reset(){
  controls.enableDamping=false;controls.update();controls.enableDamping=true;
  controls.target.set(jp[0],Math.max(.85,jp[2]),-jp[1]);
  cam.position.copy(controls.target).add(new THREE.Vector3(-2.5,1.2,-.45));
  controls.update();dirty=true;
}
function draw(t,keys){
  const jump=prevT<0||Math.abs(t-prevT)>.4;
  prevT=t;
  if(prev!==t || dirty){apply(t,jump);dirty=true;prev=t}
  focus(keys);controls.update();
  if(dirty){salon?.update();renderer.render(scene,cam);dirty=false}
}
apply(0,true);reset();
DataRoom.load({THREE,scene,renderer,room,camera:cam,target:controls.target}).then(result=>{
  salon=result;bodies[0].visible=floor.visible=grid.visible=sun.visible=ambient.visible=false;
  cam.fov=40;cam.updateProjectionMatrix();dirty=true;
}).catch(()=>{dirty=true});
return {draw,reset,follow(on){follow=on;if(on){prevT=-1;prev=-1;}dirty=true},
  enable(on){controls.enabled=on;resize();dirty=true;hover=''}};
}
