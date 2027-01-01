// Recorded MuJoCo poses in metres, Z up. The controller and judge never run here.
import * as THREE from './salon/three.js'
import { GLTFLoader } from './salon/GLTFLoader.js'
import { RoomEnvironment } from './salon/RoomEnvironment.js'

const asset = path => new URL(path, import.meta.url).href
const FRAMES = 101, NQ = 33, FPS = 25, TRIALS = 20
const vector = (...args) => new THREE.Vector3(...args)
const quaternion = (q, k = 0) => new THREE.Quaternion(q[k + 1], q[k + 2], q[k + 3], q[k]).normalize()

async function fetchAsset(path, signal) {
  const response = await fetch(asset(path), { signal })
  if (!response.ok) throw Error('Replay asset unavailable')
  return response
}

function disposeTree(root) {
  const materials = new Set(), textures = new Set()
  root.traverse(o => {
    o.geometry?.dispose()
    if (o.material) for (const m of [].concat(o.material)) materials.add(m)
  })
  for (const m of materials) {
    for (const t of Object.values(m)) if (t?.isTexture) textures.add(t)
    m.dispose()
  }
  for (const t of textures) {
    t.dispose()
    t.image?.close?.()
  }
}

function handRig(skeleton, robot, buf) {
  if (skeleton.model !== 'wuji22-left' || robot.model !== skeleton.model ||
      robot.model_sha256 !== skeleton.model_sha256 || robot.bodies.length !== skeleton.bodies.length)
    throw Error('Incompatible Wuji geometry')
  const groups = robot.bodies.map(() => new THREE.Group())
  const rig = skeleton.bodies.map(({ name, pos, quat, joints }, i) => {
    const group = groups[i]
    if (robot.bodies[i].name !== name) throw Error('Unexpected Wuji link')
    group.name = name
    if (i) groups[robot.bodies[i].parent].add(group)
    return { group, pos: vector(...pos), quat: quaternion(quat),
      joints: joints.map(([address, ...axis]) => [address, vector(...axis)]) }
  })
  const view = (Type, d) => new Type(buf, d.offset, d.shape.reduce((a,b) => a*b, 1))
  const finish = (color, metalness, roughness) =>
    new THREE.MeshStandardMaterial({ color, metalness, roughness, envMapIntensity: .52 })
  const white = finish(0xbccad3, .38, .37), dark = finish(0x46566a, .32, .48), pad = finish(0x25323b, .05, .73)
  for (const m of robot.meshes) {
    const g = new THREE.BufferGeometry()
    const xyz = Float32Array.from(view(Uint16Array, m.positions), (n,i) => m.origin[i % 3] + n*m.scale)
    g.setAttribute('position', new THREE.BufferAttribute(xyz, 3))
    g.setAttribute('normal', new THREE.BufferAttribute(view(Int8Array, m.normals), 3, true))
    g.setIndex(new THREE.BufferAttribute(view(Uint16Array, m.indices), 1))
    const part = new THREE.Mesh(g, robot.bodies[m.body].pad ? pad : m.light ? white : dark)
    part.castShadow = part.receiveShadow = true
    groups[m.body].add(part)
  }
  const rotation = new THREE.Quaternion(), shift = vector()
  function pose(base, q) {
    for (const bone of rig) {
      const p = bone.group.position, r = bone.group.quaternion
      if (bone === rig[0]) {
        p.fromArray(base)
        r.set(base[4],base[5],base[6],base[3]).normalize()
      } else {
        p.copy(bone.pos)
        r.copy(bone.quat)
      }
      // Ordered local slides then hinges, all centred at their link origins.
      for (const [address, axis] of bone.joints) {
        if (address < 3) p.addScaledVector(shift.copy(axis).applyQuaternion(r), q[address])
        else r.multiply(rotation.setFromAxisAngle(axis, q[address]))
      }
    }
  }
  return { root: groups[0], pose, groups }
}

async function libraryObject(row, signal, closeup = false) {
  const {category, asset_id: id} = row
  if (!['kitchen', 'entries', 'library'].includes(category) || !/^[a-zA-Z0-9_-]+$/.test(id))
    throw Error('Invalid replay object')
  const path = 'physics/live/' + category + '/'
  const [manifest, bytes] = await Promise.all([
    fetchAsset(path + 'manifest.json', signal).then(r => r.json()),
    fetchAsset(path + 'models/' + id + '.glb', signal).then(r => r.arrayBuffer())
  ])
  const metadata = manifest.objects.find(item => item.id === id)
  if (!closeup && !metadata?.source_local_to_glb) throw Error('Missing rigid body transform')
  const {scene} = await new GLTFLoader().parseAsync(bytes, asset(path + 'models/'))
  // Product thumbnails have centred, upright axes. Recover the source body
  // frame before applying the recorded free joint's position and quaternion.
  if (closeup) scene.rotateX(Math.PI/2)
  else scene.applyMatrix4(new THREE.Matrix4().set(...metadata.source_local_to_glb.flat()).invert())
  scene.traverse(m => {
    // Standalone 'entries' are the dry shells, independent of the fluid replay.
    if (category === 'entries' && m.userData.role === 'liquid') m.visible = false
    if (m.isMesh) {
      m.castShadow = m.receiveShadow = true
      for (const mat of [].concat(m.material)) {
        mat.envMapIntensity = .7
        if (mat.transparent) mat.depthWrite = false
      }
    }
  })
  return scene
}

function studio(scene, renderer, floorVisible) {
  scene.background = new THREE.Color(0x0a1414)
  scene.fog = new THREE.FogExp2(0x0a1414, .48)
  const room = new RoomEnvironment()
  const pmrem = new THREE.PMREMGenerator(renderer)
  const env = pmrem.fromScene(room, .035)
  scene.environment = env.texture
  room.dispose()
  pmrem.dispose()
  const sun = new THREE.DirectionalLight(0xfff2df, 2.6)
  sun.position.set(-.54,-.72,1.6)
  sun.castShadow = true
  Object.assign(sun.shadow.camera, {left:-.42,right:.42,top:.42,bottom:-.42,near:.2,far:3.2})
  sun.shadow.mapSize.set(1024,1024)
  sun.shadow.bias = -.00012
  sun.shadow.normalBias = .00045
  sun.shadow.radius = 2
  const rim = new THREE.DirectionalLight(0x9cdeff, 2.05)
  rim.position.set(.8,.9,.65)
  scene.add(sun, rim, new THREE.HemisphereLight(0xeaffff,0x647786,1.18))
  const release = () => { env.dispose(); sun.shadow.dispose() }
  if (!floorVisible) return release
  const canvas = document.createElement('canvas')
  canvas.width = canvas.height = 1024
  const c = canvas.getContext('2d'), gr = c.createRadialGradient(512,512,30,512,512,500)
  gr.addColorStop(0,'#3b514d'); gr.addColorStop(.45,'#223634'); gr.addColorStop(1,'#0a1414')
  c.fillStyle = gr
  c.fillRect(0,0,1024,1024)
  for (let i=0;i<1024;i+=32) {
    c.fillStyle = i%128 ? '#b0d5c40c' : '#b0d5c417'
    c.fillRect(i,0,1,1024); c.fillRect(0,i,1024,1)
  }
  // Fade the grid into the background rather than showing a plane edge.
  const fade = c.createRadialGradient(512,512,100,512,512,490)
  fade.addColorStop(0,'#fff')
  fade.addColorStop(1,'#0000')
  c.globalCompositeOperation='destination-in'
  c.fillStyle=fade
  c.fillRect(0,0,1024,1024)
  const map = new THREE.CanvasTexture(canvas)
  map.colorSpace = THREE.SRGBColorSpace
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(1.6,1.6),
    new THREE.MeshStandardMaterial({map, color:0xb6c1c1, transparent:true, roughness:.95, envMapIntensity:.18}))
  floor.receiveShadow = true
  scene.add(floor)
  return release
}

// The surrounding page owns the clock, playback buttons and language.
export async function createReplay(host, software = false) {
  const controller = new AbortController()
  const [skeleton, twin, buf] = await Promise.all([
    fetchAsset('attributes/matrix-view-hand.json', controller.signal).then(r => r.json()),
    fetchAsset('scribe/scribe-twin.json', controller.signal).then(r => r.json()),
    fetchAsset('scribe/scribe-twin.bin', controller.signal).then(r => r.arrayBuffer())
  ])
  const rig = handRig(skeleton, twin.robot, buf)
  const scene = new THREE.Scene(), camera = new THREE.PerspectiveCamera(32,1,.008,8)
  camera.up.set(0,0,1)
  const {renderer, releaseStudio} = await makeSurface(host, scene, controller.signal, software, true)
  const canvas = renderer.domElement
  const object = new THREE.Group()
  scene.add(rig.root,object)
  let selected = '', load, disposed = false, qpos = null, wrist = null
  const q = new Float64Array(NQ), next = new THREE.Quaternion()
  let yaw=0,elevation=.45,zoom=1,distance=.45,frame=0
  const aim = vector()
  function draw() {
    frame = 0
    if (!qpos || disposed || !host.clientWidth || !host.clientHeight) return
    const r = distance / zoom
    camera.position.set(Math.cos(yaw)*Math.cos(elevation),Math.sin(yaw)*Math.cos(elevation),Math.sin(elevation)).multiplyScalar(r).add(aim)
    camera.lookAt(aim)
    renderer.render(scene,camera)
  }
  function invalidate() { if (!frame && !disposed) frame=requestAnimationFrame(draw) }
  function resize() {
    const w=host.clientWidth,h=host.clientHeight
    if (!w || !h || disposed) return
    renderer.setSize(w,h,false)
    camera.aspect=w/h
    camera.updateProjectionMatrix()
    if (qpos) fit()
    invalidate()
  }
  function pose(t) {
    const p=THREE.MathUtils.clamp(t*FPS,0,FRAMES-1)
    const a=Math.floor(p)*NQ, b=Math.min(a+NQ,(FRAMES-1)*NQ), k=p-Math.floor(p)
    for (let i=0;i<29;i++) q[i]=qpos[a+i]*(1-k)+qpos[b+i]*k
    rig.pose(wrist,q)
    object.position.fromArray(q,26)
    object.quaternion.set(qpos[a+30],qpos[a+31],qpos[a+32],qpos[a+29]).normalize()
    next.set(qpos[b+30],qpos[b+31],qpos[b+32],qpos[b+29]).normalize()
    object.quaternion.slerp(next,k)
  }
  function seek(t) {
    if (!qpos || disposed || !Number.isFinite(t)) return
    pose(t)
    invalidate()
  }
  const bounds = new THREE.Box3(), samples = []
  function sample(part) {
    if (!part.isMesh) return
    const xyz = part.geometry.attributes.position
    const step = Math.max(1, Math.floor(xyz.count / 48))
    for (let i=0; i<xyz.count; i+=step) {
      const point = vector().fromBufferAttribute(xyz,i).applyMatrix4(part.matrixWorld)
      samples.push(point)
      bounds.expandByPoint(point)
    }
  }
  function fit() {
    // Fit both the open hand and the lifted object in a single stationary
    // perspective view. Account for depth, particularly the long pan handle.
    const view = vector(Math.cos(yaw)*Math.cos(elevation), Math.sin(yaw)*Math.cos(elevation), Math.sin(elevation))
    const right = vector().crossVectors(camera.up,view).normalize()
    const up = vector().crossVectors(view,right)
    const tan = Math.tan(camera.fov * Math.PI / 360) * .89
    const d = vector()
    bounds.getCenter(aim)
    for (let pass=0; pass<3; pass++) {
      distance=.15
      for (const p of samples) {
        d.subVectors(p, aim)
        const half = Math.max(Math.abs(d.dot(up)), Math.abs(d.dot(right)) / camera.aspect)
        distance = Math.max(distance, d.dot(view) + half / tan)
      }
      if (pass === 2) break
      let x0=Infinity,x1=-Infinity,y0=Infinity,y1=-Infinity
      for (const p of samples) {
        d.subVectors(p, aim)
        const depth = Math.max(.001, distance-d.dot(view))
        const x=d.dot(right)/depth, y=d.dot(up)/depth
        x0=Math.min(x0,x); x1=Math.max(x1,x)
        y0=Math.min(y0,y); y1=Math.max(y1,y)
      }
      aim.addScaledVector(right,(x0+x1)*distance/2).addScaledVector(up,(y0+y1)*distance/2)
    }
  }
  async function setTrial(row,cell,index,buffer) {
    if (disposed) return
    if (!Number.isInteger(index) || index<0 || index>=TRIALS || buffer?.byteLength!==TRIALS*FRAMES*NQ*4 ||
        cell.base?.length!==7 || !cell.base.every(Number.isFinite)) throw Error('Unexpected trial layout')
    const track=new Float32Array(buffer,index*FRAMES*NQ*4,FRAMES*NQ)
    if (!track.every(Number.isFinite)) throw Error('Invalid replay coordinates')
    load?.abort()
    const active=load=new AbortController()
    if (selected !== row.slug) {
      let mesh
      try { mesh=await libraryObject(row,active.signal) }
      catch (error) {
        if (active.signal.aborted) return
        throw error
      }
      if (active.signal.aborted || disposed) { disposeTree(mesh); return }
      disposeTree(object)
      object.clear()
      object.add(mesh)
      selected=row.slug
    }
    qpos=track
    wrist=cell.base
    bounds.makeEmpty()
    samples.length=0
    // If a trial leaves the table, frame the initial object and the hand's
    // workspace. Never clip or recentre its measured coordinates in pose().
    const start=vector().fromArray(track,26), current=vector()
    let offTable=false
    for (let frame=1;frame<FRAMES;frame++) {
      if (current.fromArray(track,frame*NQ+26).distanceTo(start)>1) {offTable=true; break}
    }
    for (const t of [0,1,2,2.5,3,4]) {
      pose(t)
      if (!offTable || t===0) {
        object.updateMatrixWorld()
        object.traverseVisible(sample)
      }
      rig.root.updateMatrixWorld()
      rig.root.traverseVisible(sample)
    }
    bounds.getCenter(aim)
    const axis=cell.axis
    yaw=Math.atan2(axis[1],axis[0])+1.05
    if (Math.cos(yaw)*(wrist[0]-aim.x)+Math.sin(yaw)*(wrist[1]-aim.y)>0) yaw+=Math.PI
    elevation=.56
    fit()
    zoom=1
    seek(0)
  }
  orbit(canvas, controller.signal,
    (x,y)=>{yaw+=x;elevation=THREE.MathUtils.clamp(elevation+y,.07,1.54);invalidate()},
    by=>{zoom=THREE.MathUtils.clamp(zoom*by,.6,5);invalidate()})
  const observer=new ResizeObserver(resize)
  observer.observe(host)
  resize()
  function dispose() {
    if (disposed) return
    disposed=true
    controller.abort()
    load?.abort()
    cancelAnimationFrame(frame)
    observer.disconnect()
    disposeTree(scene)
    releaseStudio()
    renderer.dispose()
    canvas.remove()
    qpos=null
  }
  return {setTrial,seek,dispose}
}

function orbit(canvas, signal, turn, magnify) {
  const pointers = new Map()
  const listen=(event,fn)=>canvas.addEventListener(event,fn,{signal:signal,passive:false})
  listen('pointerdown',e=>{
    canvas.setPointerCapture(e.pointerId)
    pointers.set(e.pointerId,[e.clientX,e.clientY])
    canvas.style.cursor='grabbing'
  })
  listen('pointermove',e=>{
    const p=pointers.get(e.pointerId)
    if (!p) return
    if (pointers.size===1) {
      turn((p[0]-e.clientX)*.008,(e.clientY-p[1])*.007)
    } else {
      const other=[...pointers.values()].find(pair=>pair!==p)
      const before=Math.hypot(p[0]-other[0],p[1]-other[1])
      if (before>0) magnify(Math.hypot(e.clientX-other[0],e.clientY-other[1])/before)
    }
    pointers.set(e.pointerId,[e.clientX,e.clientY])
  })
  listen('lostpointercapture',e=>{
    pointers.delete(e.pointerId)
    if (!pointers.size) canvas.style.cursor='grab'
  })
  listen('wheel',e=>{
    e.preventDefault()
    magnify(Math.exp(-.002*e.deltaY))
  })
}

async function makeSurface(host, scene, signal, software, floorVisible) {
  let renderer, releaseStudio = () => {}
  if (!software) {
    const canvas = document.createElement('canvas')
    try {
      const context = canvas.getContext('webgl2', {antialias:true, powerPreference:'low-power'})
      if (context && !context.isContextLost()) {
        renderer = new THREE.WebGLRenderer({canvas, context, antialias:true})
        renderer.setPixelRatio(Math.min(1.65, window.devicePixelRatio || 1))
        renderer.toneMapping = THREE.ACESFilmicToneMapping
        renderer.toneMappingExposure = .95
        renderer.shadowMap.enabled = floorVisible
        renderer.shadowMap.type = THREE.PCFSoftShadowMap
        releaseStudio = studio(scene, renderer, floorVisible)
        canvas.addEventListener('webglcontextlost', () => host.dispatchEvent(new Event('lost-view')), { signal })
      }
    } catch {
      renderer?.dispose()
      renderer = null
      scene.clear()
    }
  }
  if (!renderer) {
    const {softwareRenderer} = await import('./grasp-software.js')
    renderer = softwareRenderer()
    host.dataset.render = 'canvas'
  } else host.dataset.render = 'webgl'
  const canvas = renderer.domElement
  Object.assign(canvas.style,{width:'100%',height:'100%',display:'block',touchAction:'none',cursor:'grab'})
  host.replaceChildren(canvas)
  return {renderer,releaseStudio}
}

// The inspection dialog uses the same unmodified gallery GLB with its upright product axes.
export async function createCloseup(host, row, signal, software = false) {
  const model = await libraryObject(row, signal, true)
  if (signal.aborted) { disposeTree(model);return }
  const scene = new THREE.Scene(), camera = new THREE.PerspectiveCamera(32,1,.001,20)
  camera.up.set(0,0,1)
  const {renderer, releaseStudio} = await makeSurface(host, scene, signal, software, false)
  const bounds = new THREE.Box3().setFromObject(model)
  const center = bounds.getCenter(vector())
  const radius = Math.max(.001,bounds.getSize(vector()).length() * .5)
  scene.add(model)
  let yaw, elevation, zoom, frame=0
  function draw() {
    frame=0
    if (!host.clientWidth || !host.clientHeight || signal.aborted) return
    const half=Math.atan(Math.tan(camera.fov*Math.PI/360)*Math.min(1,camera.aspect))
    const d=radius/(Math.sin(half)*zoom)
    camera.position.set(Math.cos(yaw)*Math.cos(elevation),Math.sin(yaw)*Math.cos(elevation),Math.sin(elevation)).multiplyScalar(d).add(center)
    camera.lookAt(center)
    renderer.render(scene,camera)
  }
  function invalidate(){if(!frame&&!signal.aborted)frame=requestAnimationFrame(draw)}
  function resize(){
    if(!host.clientWidth||!host.clientHeight)return
    renderer.setSize(host.clientWidth,host.clientHeight,false)
    camera.aspect=host.clientWidth/host.clientHeight
    camera.updateProjectionMatrix()
    invalidate()
  }
  function turn(dx,dy){
    yaw+=dx
    elevation=THREE.MathUtils.clamp(elevation+dy,-1.54,1.54)
    invalidate()
  }
  function magnify(by){zoom=THREE.MathUtils.clamp(zoom*by,.55,3.6);invalidate()}
  function reset(){yaw=-1.30;elevation=.51;zoom=1.04;invalidate()}
  orbit(renderer.domElement,signal,turn,magnify)
  const observer=new ResizeObserver(resize)
  function dispose(){
    observer.disconnect();cancelAnimationFrame(frame)
    disposeTree(scene);releaseStudio();renderer.dispose()
    renderer.domElement.remove()
  }
  if(signal.aborted){dispose();return}
  signal.addEventListener('abort',dispose,{once:true})
  renderer.domElement.addEventListener('dblclick',reset,{signal})
  observer.observe(host)
  reset();resize()
  return {turn,magnify,reset}
}
