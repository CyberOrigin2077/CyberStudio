import * as T from '../salon/three.js'
import {RoomEnvironment} from '../salon/RoomEnvironment.js'
import {decode} from './objects.js'

const {locale:L,control}=CottagePlayer
const $=id=>document.getElementById(id)
// Seconds on the original simulation clock, then viewing azimuth / elevation.
const cuts={
 igniter:[[7.65,11.12,-1.1,.94],[10.96,15.14,-1.26,.42],[15.76,23.98,-2.51,.93],[38.16,41.28,1.05,.91]],
 glue:[[.1,3.25,-1.12,.75],[1.58,6.54,-1.48,.54],[6.34,22.3,-.78,.33],[25.45,29.3,-1.25,.84]]
}
const V=(...args)=>new T.Vector3(...args)
const cache=new Map()
function load(key){
 if(!cache.has(key))cache.set(key,(async()=>{
  const parts=await Promise.all(['.json','.bin','-mesh.bin'].map(async ext=>{
   const r=await fetch(new URL('./motions/'+key+ext,import.meta.url))
   if(!r.ok)throw Error('Could not load motion')
   return ext==='.json'?r.json():r.arrayBuffer()
  }))
  const [meta,bytes,geometry]=parts
  const data=new Float32Array(bytes)
  if(meta.frames*meta.parts.length*7!==data.length)throw Error('Bad motion length')
  const base=new T.Group()
  const white=new T.MeshStandardMaterial({vertexColors:true,roughness:.41,metalness:.36})
  const cuff=new T.MeshStandardMaterial({color:0x637c84,roughness:.35,metalness:.64})
  const tool=new T.MeshStandardMaterial({vertexColors:true,roughness:.46,metalness:.09})
  const trigger=new T.MeshStandardMaterial({color:0xff7f32,roughness:.45})
  const bodies=meta.parts.map((parts,i)=>{
    const b=new T.Group()
    for(const p of parts){
      const mesh=new T.Mesh(decode(p,geometry),i===0?cuff:i<24?white:i===24?tool:trigger)
      mesh.castShadow=true;mesh.receiveShadow=true;b.add(mesh)
    }
    base.add(b);return b
  })
  return {base,bodies,meta,data}
 })().catch(err=>{cache.delete(key);throw err}))
 return cache.get(key)
}
function candles(){
 const set=new T.Group(),lights=[]
 const mat=new T.MeshStandardMaterial({color:0xf1cfad,roughness:.73})
 const wax=new T.CylinderGeometry(.023,.023,.036,36).rotateX(Math.PI/2)
 const brass=new T.MeshStandardMaterial({color:0xb98f55,metalness:.58,roughness:.32})
 const holder=new T.CylinderGeometry(.021,.021,1,40).rotateX(Math.PI/2)
 const foot=new T.CylinderGeometry(.054,.054,.024,48).rotateX(Math.PI/2)
 const spriteCanvas=document.createElement('canvas')
 spriteCanvas.width=spriteCanvas.height=96
 const brush=spriteCanvas.getContext('2d'),glow=brush.createRadialGradient(48,48,0,48,48,48)
 glow.addColorStop(0,'#fff0b5b0');glow.addColorStop(.25,'#ff9d4355');glow.addColorStop(1,'#ff7e1800')
 brush.fillStyle=glow;brush.fillRect(0,0,96,96)
 const flameMat=new T.SpriteMaterial({map:new T.CanvasTexture(spriteCanvas),blending:T.AdditiveBlending,transparent:true,depthWrite:false})
 const wick=new T.CylinderGeometry(.0014,.0014,.009,10).rotateX(Math.PI/2)
 const drop=new T.LatheGeometry([new T.Vector2(0,0),new T.Vector2(.003,.002),new T.Vector2(.004,.006),new T.Vector2(.003,.012),new T.Vector2(0,.021)],14).rotateX(Math.PI/2)
 for(let i=0;i<3;i++){
   const g=new T.Group(),body=new T.Mesh(wax,mat),tip=new T.Mesh(wick,new T.MeshBasicMaterial({color:0x332113}))
   body.position.z=-.028;tip.position.z=-.006
   const stem=new T.Mesh(holder,brass),disk=new T.Mesh(foot,brass)
   const height=[.3167,.26264,.15976][i]
   stem.scale.z=height;stem.position.z=-.046-height/2;disk.position.z=-.046-height
   g.add(stem,disk)
   const lit=new T.Mesh(drop,new T.MeshBasicMaterial({color:0xffc26c,toneMapped:false}))
   const halo=new T.Sprite(flameMat);halo.position.z=.01;halo.scale.set(.075,.085,1)
   lit.add(halo,new T.PointLight(0xffad50,.006,.12));g.add(body,tip,lit);set.add(g);lights.push(lit)
 }
 return {set,lights}
}
export function createSkillMotion(move){
 const root=$('op-player'),host=$('tool-model')
 const renderer=new T.WebGLRenderer({alpha:true,antialias:true,powerPreference:'low-power'})
 renderer.setPixelRatio(Math.min(2,devicePixelRatio));renderer.toneMapping=T.ACESFilmicToneMapping
 renderer.toneMappingExposure=.97
 renderer.shadowMap.enabled=true;renderer.shadowMap.type=T.PCFSoftShadowMap
 const scene=new T.Scene(),camera=new T.OrthographicCamera(-1,1,1,-1,.001,5)
 camera.up.set(0,0,1)
 const canvas=renderer.domElement;host.append(canvas)
 const env=new RoomEnvironment(),pm=new T.PMREMGenerator(renderer)
 scene.environment=pm.fromScene(env,.04).texture;scene.environmentIntensity=.43
 env.dispose();pm.dispose()
 const sun=new T.DirectionalLight(0xffeee2,2.35)
 sun.castShadow=true
 Object.assign(sun.shadow.camera,{left:-.35,right:.35,top:.35,bottom:-.35,near:.08,far:3})
 sun.shadow.mapSize.set(1024,1024);sun.shadow.bias=-.0003;sun.shadow.normalBias=.00015
 const rim=new T.DirectionalLight(0xabffea,1.25);rim.position.set(1,2,2)
 scene.add(sun,sun.target,rim,new T.HemisphereLight(0xf5ffff,0x7a8c95,.88))
 const table=new T.Mesh(new T.PlaneGeometry(6,6),new T.MeshStandardMaterial({color:0x1c2e2d,roughness:.92}))
 table.receiveShadow=true
 const grid=new T.GridHelper(6,160,0x70958e,0x68837c);grid.rotation.x=Math.PI/2;grid.material.transparent=true;grid.material.opacity=.14
 const {set,lights}=candles();scene.add(table,grid,set)
 let current,key,which=0,beg=0,end=1,at=0,rate=1,playing=false,rev=0,raf,prev=0,drag=null,yaw,pitch,zoom,focus=false,hold=0
 const target=V(),view=V(),qa=new T.Quaternion(),marker=V(),q=V(),axisX=V(),axisY=V(),center=V()
 function pose(sec){
  const {meta,bodies,data}=current
  const f=Math.min(meta.frames-1,sec*meta.hz),j=Math.floor(f),a=f-j
  const row=7*bodies.length,start=j*row,next=Math.min(j+1,meta.frames-1)*row
  bodies.forEach((b,i)=>{
    const k=start+7*i,z=next+7*i
    b.position.fromArray(data,k).lerp(q.fromArray(data,z),a)
    b.quaternion.set(data[k+4],data[k+5],data[k+6],data[k+3]).normalize()
    qa.set(data[z+4],data[z+5],data[z+6],data[z+3]).normalize()
    b.quaternion.slerp(qa,a)
  })
  lights.forEach((m,i)=>{m.visible=sec>=[17.8,20.1,22.4][i]})
  if(which===2){
    const val=Math.max(0,meta.trigger[j])
    $('motion-metric').textContent=L('扳机','Trigger')+'  '+val.toFixed(1)+(key==='glue'?'°':' mm')
    $('motion-metric').classList.toggle('active',val>(key==='glue'?8:2))
  }
 }
 function render(){
  const w=host.clientWidth,h=host.clientHeight
  if(!current||!w||!h)return
  const sec=beg+at
  pose(sec)
  const {bodies:b}=current,tool=b[24],ign=key==='igniter'
  view.set(Math.cos(yaw)*Math.cos(pitch),Math.sin(yaw)*Math.cos(pitch),Math.sin(pitch))
  axisX.crossVectors(camera.up,view).normalize();axisY.crossVectors(view,axisX)
  // Frame the grip and the actual tool endpoints. Only the camera follows the motion.
  let x0=Infinity,x1=-Infinity,y0=Infinity,y1=-Infinity
  function include(p,r){
    const x=p.dot(axisX),y=p.dot(axisY)
    x0=Math.min(x0,x-r);x1=Math.max(x1,x+r);y0=Math.min(y0,y-r);y1=Math.max(y1,y+r)
  }
  for(let i=0;i<24;i++)include(b[i].position,i===0?.046:.026)
  function local(x,y,z,r){include(q.set(x,y,z).applyQuaternion(tool.quaternion).add(tool.position),r)}
  if(ign){local(.136,0,0,.014);local(-.125,0,0,.02)}
  else{local(.081,0,.1085,.01);local(-.038,0,.11,.025);local(0,0,0,.024)}
  marker.set(ign?-.035:.014,ign?-.013:0,ign?0:-.012).applyQuaternion(b[25].quaternion).add(b[25].position)
  if(ign&&which===2){
    const tween=(start,stop)=>T.MathUtils.smoothstep(sec,start,stop)
    const pt=q.copy(set.children[0].position).lerp(set.children[1].position,tween(18.33,19.37)).lerp(set.children[2].position,tween(20.58,21.74))
    include(pt,.032)
  }
  center.copy(tool.position)
  center.addScaledVector(axisX,(x0+x1)/2-center.dot(axisX))
  center.addScaledVector(axisY,(y0+y1)/2-center.dot(axisY))
  target.copy(center)
  if(focus)target.lerp(marker,.87)
  const half=focus?.075:Math.max(ign?.143:.128,(y1-y0)*.61,(x1-x0)*.58*h/w)
  const height=half/zoom
  camera.left=-height*w/h;camera.right=-camera.left;camera.top=height;camera.bottom=-height;camera.updateProjectionMatrix()
  camera.position.copy(view).multiplyScalar(1.1).add(target);camera.lookAt(target)
  sun.target.position.copy(target);sun.position.copy(target).add(q.set(-.36,-.52,.95))
  renderer.render(scene,camera)
  transport.update(at,end-beg)
 }
 function resize(){
  if(!host.clientWidth||!host.clientHeight)return
  renderer.setSize(host.clientWidth,host.clientHeight,false);render()
 }
 function reset(){
  if(!current)return
  const cut=cuts[key][which];yaw=cut[2];pitch=cut[3];zoom=1;focus=false
  $('op-focus').setAttribute('aria-pressed','false');render()
 }
 function frame(now){
  if(!playing)return
  const elapsed=Math.max(0,Math.min(.1,(now-prev)*.001));prev=now
  if(!document.hidden){
   if(hold){hold-=elapsed;if(hold<=0){at=0;hold=0}}
   else{at=Math.min(end-beg,at+elapsed*rate);if(at>=end-beg)hold=.8}
   render()
  }
  raf=requestAnimationFrame(frame)
 }
 function play(on){
  cancelAnimationFrame(raf);playing=on&&!!current
  if(playing){if(at>=end-beg){at=0;hold=0}prev=performance.now();raf=requestAnimationFrame(frame)}
  transport.translate()
 }
 const transport=CottagePlayer.create(root,{playing:()=>playing,play,step:dir=>move((which+dir+4)%4),
  seek:f=>{hold=0;at=f*(end-beg);render()},rate:r=>{rate=r}})
 canvas.onpointerdown=e=>{drag=[e.clientX,e.clientY];canvas.setPointerCapture(e.pointerId)}
 canvas.onpointermove=e=>{if(!drag||!current)return;yaw+=(drag[0]-e.clientX)*.009;pitch=T.MathUtils.clamp(pitch+(e.clientY-drag[1])*.009,-1.5,1.5);drag=[e.clientX,e.clientY];render()}
 canvas.onlostpointercapture=()=>{drag=null}
 canvas.onwheel=e=>{e.preventDefault();zoom=T.MathUtils.clamp(zoom*Math.exp(-e.deltaY*.002),.55,3);render()}
 canvas.ondblclick=reset
 $('op-reset').onclick=reset
 const events={
  igniter:[[10.32,'离开桌面','Liftoff'],[14.05,'食指进入护圈','Finger in guard'],[17.92,'点亮第一根蜡烛','First candle lit'],[40.84,'松手','Release']],
  glue:[[2.36,'离开桌面','Liftoff'],[4.18,'转腕调整','Wrist turn'],[8.5,'扣住扳机','Trigger press'],[28.18,'松手','Release']]
 }
 function focusTime(sec){
  if(!current)return
  play(false);hold=0;at=sec-beg;render();transport.show()
 }
 $('op-keyframe').onclick=()=>focusTime(events[key][which][0])
 $('op-release').onclick=()=>{if(!current)return;focusTime(key==='glue'?20.7:22.68);play(true)}
 document.addEventListener('visibilitychange',()=>{prev=performance.now()})

 $('op-focus').onclick=()=>{focus=!focus;zoom=1;$('op-focus').setAttribute('aria-pressed',String(focus));render()}
 new ResizeObserver(resize).observe(host)
 function translate(){
  control($('op-reset'),'resize','复位视角','Reset view')
  $('op-release').hidden=which!==2
  $('op-release').textContent=L('看松开扳机 →','Watch release →')
  $('op-model-tip').hidden=which===2
  $('op-keyframe').textContent=L('关键帧 · ','Keyframe · ')+L(...events[key][which].slice(1))
  $('op-focus').textContent=L('扳机特写','Trigger view')
  $('motion-kind').textContent=(key==='igniter'?L('点火枪','Lighter'):L('胶枪','Glue gun'))+' · '+[L('拿起','Pick up'),key==='glue'?L('握持调整','Grip adjustment'):L('换握','Regrasp'),key==='glue'?L('打胶','Apply glue'):L('点火','Ignite'),L('放下','Put down')][which]
  $('op-player').ariaLabel=$('motion-kind').textContent
  $('demo-origin').textContent=key==='igniter'?L('CyberHand-Bench A1 · 仿真示范','CyberHand-Bench A1 · Simulated demo'):L('F501 · 仿真参考动作','F501 · Reference motion')
  $('op-model-tip').textContent=L('拖动旋转','Drag to orbit')
  if(current)render()
 }
 async function show(tool,index){
  const seq=++rev;play(false);canvas.style.visibility='hidden'
  current=null;key=tool;which=index;at=0;hold=0
  ;[beg,end]=cuts[key][which]
  $('motion-metric').hidden=index!==2;$('motion-metric').textContent=''
  $('motion-message').hidden=false;$('motion-message').textContent=L('正在载入动作…','Loading motion…')
  translate()
  try{
   const demo=await load(tool)
   if(rev!==seq)return
   for(const child of [...scene.children])if(child.userData.hand)scene.remove(child)
   current=demo;demo.base.userData.hand=true;scene.add(demo.base)
   set.visible=tool==='igniter'&&index===2
   if(set.visible)set.children.forEach((g,i)=>g.position.fromArray(demo.meta.wicks[i]))
   table.visible=grid.visible=index===0||index===3
   table.position.z=tool==='glue'?.736:index===0?1.181:.736
   grid.position.z=table.position.z+.00025
   $('motion-message').hidden=true;canvas.style.visibility='visible';reset();resize();play(true);transport.show()
  }catch(e){
   if(seq===rev){$('motion-message').textContent=L('动作加载失败，点击步骤重试。','Select the step to reload the motion.');console.error(e)}
  }
 }
 return {show,translate}
}
