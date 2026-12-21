/**
 * F501 references use the selected demonstration. Simulations provide each robot
 * and moving object pose directly, including the trigger joint when present.
 */
import * as T from './three.js'

const path = new URL('.', import.meta.url)
const vec = (x=0,y=0,z=0)=>new T.Vector3(x,y,z)
const clamp = T.MathUtils.clamp
const mix = T.MathUtils.lerp
const step = T.MathUtils.smoothstep
let bundle
function requireAsset(file, format) {
  return fetch(new URL(file,path)).then(r=>{
    if(!r.ok) throw new Error('无法加载 F501 场景 · '+file)
    return r[format]()
  })
}
async function load() {
  if (!bundle) {
    bundle = Promise.all([requireAsset('scene.json','json'),requireAsset('scene.bin','arrayBuffer')])
      .then(([model,bin])=>decodeScene(model,bin)).catch(err=>{bundle=null;throw err})
  }
  return bundle
}

function decodeScene(model,bin) {
  const meshes = new Map()
  for (const [k,d] of Object.entries(model.meshes)){
    const g = new T.BufferGeometry()
    g.setAttribute('position',new T.BufferAttribute(new Float32Array(bin,d.v,d.nv*3),3))
    g.setAttribute('normal',new T.BufferAttribute(new Int8Array(bin,d.vn,d.nv*3),3,true))
    const Index = d.nv >= 65536 ? Uint32Array : Uint16Array
    g.setIndex(new T.BufferAttribute(new Index(bin,d.i,d.ni),1))
    g.computeBoundingSphere()
    meshes.set(+k,g)
  }
  const n=model.last-model.first+1
  const tracks=Object.fromEntries(Object.entries(model.paths).map(([name,offset])=>
    [name,new Float32Array(bin,offset,n*(name==='seed'?81:name==='aim'?18:7))]))
  return {model, meshes, tracks}
}
function qFrom(array,i=0){return new T.Quaternion(array[i+1],array[i+2],array[i+3],array[i]).normalize()}
function rootTransform(body,q,i=0){
  body.position.fromArray(q,i)
  body.quaternion.set(q[i+4],q[i+5],q[i+6],q[i+3]).normalize()
}
// The exported model has one zero-pivot hinge per articulated link, with zero joint references.
// Matches mj_kinematics exactly, irrespective of whether a browser has WebGL.
function createRig(model,tracks){
  const nodes = model.bodies.map(b=>{
    const n=new T.Group()
    n.name=b.name
    n.position.fromArray(b.pos)
    n.quaternion.copy(qFrom(b.quat))
    return n
  })
  const joints = [], change=new T.Quaternion()
  model.bodies.forEach((b,i)=>{
    if(i!==0) nodes[b.parent].add(nodes[i])
    if(b.joint===3)joints.push({node:nodes[i],column:b.addr,base:qFrom(b.quat),axis:vec().fromArray(b.axis)})
  })
  function update(frame,qpos,source='world'){
    const i=clamp(Math.round(frame),model.first,model.last)-model.first
    const pose = qpos??tracks.seed.subarray(i*81,i*81+81)
    if(pose.length<81)throw new RangeError('需要完整的 81 维机器人姿态')
    rootTransform(nodes[1],pose)
    for(const j of joints)j.node.quaternion.copy(j.base).multiply(change.setFromAxisAngle(j.axis,pose[j.column]))
    // A short simulation owns exactly one moving prop. Never fill its pose from the demo.
    const chair=source==='chair',release=source==='release',press=source==='dynamics'
    const pickup=source==='pickup'
    const physical=chair||release||press||pickup
    for(let id=83;id<nodes.length;id++){
      nodes[id].visible=!physical||((press||release||pickup)&&(id===90||id===91))||
        (release&&model.bodies[id].name.startsWith('room_'))||(chair&&(id===92||id===106))
    }
    for(const piece of nodes[0].children)if(piece.isMesh)piece.visible=!physical||((press||pickup)&&piece.userData.inPressScene)
    const slider=model.bodies[91]
    nodes[91].position.fromArray(slider.pos)
    if(physical){
      if(!qpos||!(pickup?[88,89].includes(pose.length):pose.length===(chair?88:89)))throw new RangeError('缺少机器人与物体的仿真状态')
      rootTransform(nodes[chair?106:90],pose,81)
      if(!chair&&pose.length===89)nodes[91].position.addScaledVector(vec().fromArray(slider.axis),pose[88])
    }else for (const name of ['igniter','chair0']) {
      rootTransform(nodes[name==='igniter'?90:106],tracks[name+'_'+(source==='task'?'task':'world')],i*7)
    }
    nodes[0].updateMatrixWorld(true)
  }
  return {nodes,update}
}
function metal(color,roughness=.48,metalness=.22,extra={}){
  return new T.MeshStandardMaterial({color,roughness,metalness,...extra})
}
function finish(g) {
  const id=g.body
  if(id===0)return g.id===1?metal('#425e55',.65,0):g.id===2?metal('#344b4c',.78,0):metal('#9eaa9a',.63,.05)
  if(id<83) {
    if((id>=16&&id<=39)||(id>=46&&id<=69)){
      const i=id>=46?id-46:id-16
      if([7,11,15,19,23].includes(i))return metal('#62dab2',.36,.25,{emissive:0x083225,emissiveIntensity:.4})
      if([1,5,8,12,16,20].includes(i))return metal('#3b5754',.39,.28)
      return metal('#d3e8e4',.4,.3)
    }
    return g.rgba[0]>.6?metal('#e7f0ef',.38,.24):metal('#273339',.43,.46)
  }
  if(id>=84&&id<=86)return metal('#be8240',.38,.54)
  if(id>=87&&id<=89)return g.rgba[0]>.5?metal('#fff0cb',.75,.04):metal('#382c1f')
  if(id===90 && g.id===129)return metal('#f9ae37',.33,.14)
  if(id===90 && g.id===130)return metal('#d98d25',.36,.2)
  if(id===91 || g.id===140)return metal('#ff7849',.26,.07)
  if(id===92)return g.id===149?metal('#795c3d',.59,.15):metal('#b09a7a',.64,.04)
  if(id===106)return metal(['#d9d2ba','#976637','#e8ae60'][g.id-282]||'#ae8857',.53,.13)
  const c = new T.Color().fromArray(g.rgba).convertSRGBToLinear()
  if(g.rgba[3]<1)return metal(c,.14,.16,{transparent:true,opacity:g.rgba[3],depthWrite:false})
  return metal(c,.55,.16)
}
function addMeshes(group,assets,dispose){
  for(const g of assets.model.geoms){
    const [x,y,z]=g.size
    let geometry
    if(g.type===7)geometry=assets.meshes.get(g.mesh)
    else if(g.type===6)geometry=new T.BoxGeometry(2*x,2*y,2*z)
    else if(g.type===5)geometry=new T.CylinderGeometry(x,x,2*y,32).rotateX(Math.PI/2)
    else continue
    if(g.type!==7)dispose.push(geometry)
    const mat=finish(g)
    dispose.push(mat)
    const piece=new T.Mesh(geometry,mat)
    piece.userData.inPressScene=g.body===0&&(g.id===2||g.id===3)
    piece.castShadow=g.rgba[3]>.45
    piece.receiveShadow=true
    piece.position.fromArray(g.pos)
    piece.quaternion.copy(qFrom(g.quat))
    piece.updateMatrix()
    piece.matrixAutoUpdate=false
    group[g.body].add(piece)
  }
}
function laboratory(scene,renderer,dispose){
  const sun=new T.DirectionalLight(0xfff7e9,2.45)
  sun.position.set(2.5,2.3,5.5)
  sun.target.position.set(-.8,-1,1)
  sun.castShadow=true
  sun.shadow.mapSize.set(1024,1024)
  Object.assign(sun.shadow.camera,{near:.1,far:12,left:-2.6,right:2.6,top:2.6,bottom:-2.6})
  sun.shadow.bias=-.00022
  sun.shadow.normalBias=.003
  sun.shadow.radius=2.5
  dispose.push(sun.shadow)
  renderer.shadowMap.enabled=true
  renderer.shadowMap.type=T.PCFSoftShadowMap
  const sky=new T.HemisphereLight(0xffffff,0x7f9f99,1.34)
  sky.position.set(0,0,1)
  const rim=new T.DirectionalLight(0x76ffdc,1.85)
  rim.position.set(-3,2,1.9)
  const edge=new T.DirectionalLight(0xacc8ff,1.46)
  edge.position.set(.2,-4,2.3)
  scene.add(sun,sun.target,sky,rim,edge)
  scene.background=new T.Color(0x102325)
  scene.fog=new T.FogExp2(0x0b1c1d,.126)
  // A world-space, 25 cm grid keeps scale visible through a camera cut.
  const geom=new T.PlaneGeometry(70,70)
  const mat=metal('#18302e',.86,0)
  mat.onBeforeCompile=shader=>{
    shader.vertexShader='varying vec3 gridPoint;\n'+shader.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\ngridPoint=position;')
    shader.fragmentShader='varying vec3 gridPoint;\n'+shader.fragmentShader.replace('#include <color_fragment>', '#include <color_fragment>\n'+
      'vec2 gr=gridPoint.xy*4.0;vec2 d=abs(fract(gr-.5)-.5)/max(fwidth(gr),vec2(.0001));'+
      'float minor=1.-smoothstep(.0,.95,min(d.x,d.y));'+
      'float dots=1.-smoothstep(1.,1.7,length(d));'+
      'diffuseColor.rgb+=vec3(.028,.082,.061)*(.35*minor+.8*dots);')
  }
  const ground=new T.Mesh(geom,mat)
  ground.receiveShadow=true
  ground.position.z=-.001
  scene.add(ground)
  dispose.push(geom,mat)
  const shadows=[]
  for(const idx of [1,76,82,92,106]){
    const radius=(idx===1?.68:idx===92?.66:idx===106?.47:.21)
    const mesh=new T.Mesh(new T.PlaneGeometry(2*radius,2*radius),new T.ShaderMaterial({
      transparent:true,depthWrite:false,
      uniforms:{strength:{value:idx===1?.34:.68}},
      vertexShader:'varying vec2 point;void main(){point=uv*2.-1.;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}',
      fragmentShader:'uniform float strength;varying vec2 point;void main(){gl_FragColor=vec4(.003,.012,.012,strength*pow(max(0.,1.-dot(point,point)),2.));}'
    }))
    mesh.position.z=.002
    scene.add(mesh);shadows.push([idx,mesh]);dispose.push(mesh.geometry,mesh.material)
  }
  return nodes=>{
    for(const [idx,shadow] of shadows){
      shadow.visible=nodes[idx].visible
      const v=nodes[idx].matrixWorld.elements
      shadow.position.set(v[12],v[13],.002)
      if(idx===76||idx===82)shadow.material.uniforms.strength.value=clamp(.76-v[14]*3.3,.04,.7)
    }
  }
}


function placeCamera(cam,state,assets,nodes){
  const {tracks,model}=assets
  const f=state.frame
  const o=(f-model.first)*18
  const [base,head,L,R,Ltip,Rtip]=Array.from({length:6},(_,i)=>vec().fromArray(tracks.aim,o+3*i))
  const left=L.lerp(Ltip,.56)
  const right=R.lerp(Rtip,.56)
  const chair=step(f,1100,1205), returnGun=step(f,910,1025)
  const hands=left.clone().lerp(right,chair*.5)
  const headLevel=step(f,918,962)*(1-step(f,1002,1048))
  const reach=step(f,220,278)*(1-step(f,885,955))
  const aim=base.clone().lerp(head,.41).lerp(hands,.42)
  aim.z=mix(1.22,1.04,returnGun)
  let angle=mix(.86,.49,chair)-.96*headLevel
  let elevation=.30+.13*returnGun+.07*chair
  let span=1.37-.18*reach+.78*headLevel+.42*chair+.61*(1-step(f,210,281))
  if(state.camera==='wide'){
    aim.copy(base).lerp(hands,.25)
    aim.z=.91
    span=2.17;angle=.77;elevation=.30
  }
  if(state.camera==='front'){
    aim.copy(base).lerp(head,.36).lerp(hands,.3)
    aim.z=1.13
    span=1.63;angle=mix(-.71,1.2,returnGun)-1.44*chair;elevation=.28
  }
  if(state.camera==='hand'){
    aim.copy(hands)
    span=.41+chair*.45
    angle=mix(.58,-.1,returnGun)+.86*chair
    elevation=.74+.22*chair
  }
  // Keep neighbouring checkpoints at a common scale. A newly initialised policy may stay
  // at the first table throughout the task. Pull back to show that failure, not an empty frame.
  const delta=nodes[1].position.clone().sub(base)
  const gap=delta.length()
  const widen=step(gap,.16,.58)
  if(state.camera==='hand'){
    const at=i=>vec().setFromMatrixPosition(nodes[i].matrixWorld)
    const estimated=at(16).lerp(at(27),.56).lerp(at(46).lerp(at(56),.56),chair*.5)
    const shift=estimated.sub(hands)
    const deviation=shift.length()
    const weight=step(deviation,.07,.29)
    aim.addScaledVector(shift,.5*weight)
    span+=weight*deviation*.96
  }else if(widen>0){
    aim.lerp(base.clone().addScaledVector(delta,.5),widen)
    aim.z=mix(aim.z,.97,widen)
    span=mix(span,2.12+.66*gap,widen)
    // A side view separates the robot and target when opposite ends of the room are in use.
    angle=mix(angle,.04,step(gap,.8,2.0))
  }
  if(state.source==='pickup'){
    // Follow actual guide frames, including the repeated frames during grasp.
    const tool=nodes[90].position, robot=nodes[1].position
    const hand=vec().setFromMatrixPosition(nodes[16].matrixWorld)
    aim.copy(robot).lerp(tool,.55);aim.z=1.17
    angle=.86;elevation=.31;span=1.56
    if(state.camera==='hand'){aim.copy(tool).lerp(hand,.25);span=.49;angle=.58;elevation=.74}
    if(state.camera==='front'){angle=-.72;span=1.68}
    if(state.camera==='wide'){aim.z=.91;span=2.26}
  }else if(state.source==='chair'){
    // A fixed target keeps chair travel visible in both halves of the comparison.
    const midpoint=vec().setFromMatrixPosition(nodes[16].matrixWorld)
      .lerp(vec().setFromMatrixPosition(nodes[46].matrixWorld),.5)
    aim.set(-.85,.5,.87)
    span=2.05;angle=.96;elevation=.28
    if(state.camera==='hand'){
      aim.copy(nodes[106].position).lerp(midpoint,.32);aim.z=.73
      span=1.03;angle=-.63;elevation=.64
    }
    if(state.camera==='front'){angle=-.85;span=2.12;elevation=.2}
    if(state.camera==='wide'){span=2.6;angle=1.26;elevation=.48}
  }else if(state.source==='release'){
    const tool=nodes[90].position
    aim.set(-.16,-.35,.81)
    angle=-.38;elevation=.57;span=.58
    if(state.camera==='hand'){aim.copy(tool);aim.z+=.04;span=.37;angle=-1.20;elevation=1.04}
    if(state.camera==='front'){angle=2.42;span=1.25;elevation=.35}
    if(state.camera==='wide'){aim.copy(nodes[1].position).lerp(tool,.4);aim.z=.96;span=2.12;angle=-.72;elevation=.30}
  }else if(state.source==='dynamics'){
    const palm=vec().setFromMatrixPosition(nodes[16].matrixWorld)
    const tool=vec().setFromMatrixPosition(nodes[91].matrixWorld)
    const robot=nodes[1].position
    aim.copy(tool).lerp(palm,.28)
    angle=1.42;elevation=.42;span=.34
    if(state.camera==='hand'){span=.21;angle=-2.3;elevation=.32}
    if(state.camera==='front'){span=.82;angle=-.36;elevation=.22}
    if(state.camera==='wide'){aim.copy(robot).lerp(tool,.32);aim.z=.96;span=2.12;elevation=.30}
  }
  const adj=clamp(1.14/Math.max(.12,cam.aspect),1,1.85)
  aim.z+=state.pan*span
  const distance=span*.50/Math.tan(cam.fov*Math.PI/360)*adj*state.zoom
  const azimuth=angle+state.yaw,el=clamp(elevation+state.tilt,-.15,1.48)
  cam.position.set(Math.cos(azimuth)*Math.cos(el),Math.sin(azimuth)*Math.cos(el),Math.sin(el)).multiplyScalar(distance).add(aim)
  cam.position.z=Math.max(cam.position.z,.05)
  cam.lookAt(aim);cam.updateMatrixWorld()
}
function sketch(canvas,cam,nodes){
  const ctx=canvas.getContext('2d')
  const w=canvas.width,h=canvas.height
  const project=n=>vec().setFromMatrixPosition(n.matrixWorld).project(cam)
  return ()=>{
    const w=canvas.width,h=canvas.height
    ctx.fillStyle='#102826';ctx.fillRect(0,0,w,h)
    const points=nodes.map(project)
    points.forEach((p,i)=>{
      const j=nodes.indexOf(nodes[i].parent)
      if(j<=0||i>82)return
      const parent=points[j]
      ctx.strokeStyle=i>15&&i<70?'#7ee9bd':'#dcece8'
      ctx.lineWidth=i>15&&i<70?2:5
      ctx.lineCap='round'
      ctx.beginPath();ctx.moveTo((1+p.x)*w*.5,(1-p.y)*h*.5)
      ctx.lineTo((1+parent.x)*w*.5,(1-parent.y)*h*.5);ctx.stroke()
    })
    for(const idx of [87,88,89,90,106]){
      if(!nodes[idx].visible)continue
      const p=points[idx]
      ctx.beginPath();ctx.arc((1+p.x)*w*.5,(1-p.y)*h*.5,6,0,Math.PI*2)
      ctx.fillStyle='#ffc173';ctx.fill()
    }
    ctx.font='14px sans-serif';ctx.fillStyle='#bfdfd1';ctx.fillText('骨架预览 · WebGL 不可用',14,h-12)
  }
}
/** @param {HTMLElement} el - Empty positioned container with an explicit height. */
export async function createViewer(el,options={}){
  const assets=await load()
  const scene=new T.Scene(),cam=new T.PerspectiveCamera(37,1,.012,42)
  cam.up.set(0,0,1)
  const rig=createRig(assets.model,assets.tracks)
  scene.add(rig.nodes[0])
  const disposable=[]
  const state={frame:210,camera:options.camera||'auto',yaw:0,tilt:0,zoom:1,pan:0}
  const canvas=document.createElement('canvas')
  Object.assign(canvas.style,{display:'block',width:'100%',height:'100%',touchAction:'none',cursor:'grab',userSelect:'none'})
  canvas.setAttribute('aria-label','Apollo 轨迹预览，可拖动旋转视角、滚轮缩放、双击还原。')
  el.appendChild(canvas)
  const gl=canvas.getContext('webgl2',{antialias:true,alpha:false,powerPreference:'high-performance'})
  let engine=null, fallback=()=>{}, shadow=()=>{}
  if(gl){
    engine=new T.WebGLRenderer({canvas,context:gl,antialias:true,alpha:false,powerPreference:'high-performance'})
    engine.outputColorSpace=T.SRGBColorSpace
    engine.toneMapping=T.ACESFilmicToneMapping
    engine.toneMappingExposure=1.12
    shadow=laboratory(scene,engine,disposable)
    addMeshes(rig.nodes,assets,disposable)
  }else{fallback=sketch(canvas,cam,rig.nodes)}
  let disposed=false,queued=0,pointer=null,lastWidth=0,lastHeight=0
  function draw(){
    queued=0
    if(disposed)return
    const w=el.clientWidth,h=el.clientHeight
    if(w<1||h<1)return
    if(w!==lastWidth||h!==lastHeight){
      lastWidth=w;lastHeight=h
      cam.aspect=w/h
      cam.updateProjectionMatrix()
      if(engine){
        const ratio=Math.min(devicePixelRatio||1,1.75,Math.sqrt(1050000/(w*h)))
        engine.setPixelRatio(ratio)
        engine.setSize(w,h,false)
      }else{canvas.width=w;canvas.height=h}
    }
    placeCamera(cam,state,assets,rig.nodes)
    if(engine){shadow(rig.nodes);engine.render(scene,cam)}
    else fallback()
  }
  const queue=()=>{if(!disposed&&!queued)queued=requestAnimationFrame(draw)}
  function setPose(frame,qpos=null,opts={}){
    if(disposed)return
    state.frame=clamp(Math.round(frame),assets.model.first,assets.model.last)
    state.source=opts.source||options.source||'world'
    rig.update(state.frame,qpos,state.source)
    queue()
  }
  function reset(){
    Object.assign(state,{yaw:0,tilt:0,pan:0,zoom:1})
    queue()
  }
  function setCamera(mode){
    state.camera=mode
    reset()
  }
  const resize=new ResizeObserver(queue)
  resize.observe(el)
  canvas.addEventListener('pointerdown',e=>{
    if(e.button!==0||pointer)return
    pointer=[e.clientX,e.clientY,state.yaw,state.tilt,state.pan,e.pointerId]
    canvas.setPointerCapture(e.pointerId);canvas.style.cursor='grabbing'
  })
  canvas.addEventListener('pointermove',e=>{
    if(!pointer||pointer[5]!==e.pointerId)return
    const [x,y,a,b,p]=pointer
    if(e.shiftKey)state.pan=clamp(p+(e.clientY-y)/lastHeight,-1,1)
    else{
      state.yaw=a-5.2*(e.clientX-x)/lastWidth
      state.tilt=b+2.2*(e.clientY-y)/lastHeight
    }
    queue()
  })
  canvas.addEventListener('lostpointercapture',()=>{canvas.style.cursor='grab';pointer=null})
  canvas.addEventListener('wheel',e=>{
    e.preventDefault()
    state.zoom=clamp(state.zoom*Math.exp(clamp(e.deltaY*.0018,-.2,.2)),.24,2.7)
    queue()
  },{passive:false})
  canvas.addEventListener('dblclick',reset)
  setPose(options.frame??210,options.qpos)
  function dispose(){
    disposed=true;resize.disconnect();cancelAnimationFrame(queued)
    disposable.forEach(r=>r.dispose())
    if(engine){engine.dispose();engine.forceContextLoss()}
    canvas.remove()
  }
  return {setPose,setCamera,reset,dispose,canvas}
}

