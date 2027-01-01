import * as THREE from '../salon/three.js'
import { GLTFLoader } from '../salon/GLTFLoader.js'
import { RoomEnvironment } from '../salon/RoomEnvironment.js'

const by = id => document.getElementById(id)
StudioLocale.register({enToZh:{Hardware:'硬件库','Hands and humanoid bodies':'灵巧手与人形本体'}})
const t = (zh,en) => StudioLocale.lang==='zh' ? zh : en
const hardware = {
  wuji22: {
    title:'Wuji Hand 2.2', brand:'Wuji Technology', joints:20, kind:['当前抓取手 · 左手','Active grasp hand · Left'],
    pose:['左手 · 手指展开','Left hand · Open'], assets:['Wuji'],
    source:['左手模型来自 Wuji Technology 的 wuji-description（v2026.10.12）。','The left hand comes from Wuji Technology’s wuji-description (v2026.10.12).']
  },
  'unitree-h2': {
    title:'Unitree H2',brand:'Unitree Robotics', joints:27, kind:['人形本体','Humanoid body'],
    pose:['站立 · 不含手部','Standing · hands excluded'], assets:['Unitree'],
    source:['H2 本体来自宇树的 unitree_mujoco，包含头部、躯干和四肢，双臂延伸至手腕。','The H2 body comes from Unitree’s unitree_mujoco and includes the head, torso, legs and arms up to the wrists.']
  },
  apollo: {
    title:'Apptronik Apollo',brand:'Apptronik', joints:28, kind:['人形本体','Humanoid body'],
    pose:['站立 · 不含手部','Standing · hands excluded'], assets:['Apollo'],
    source:['Apptronik Apollo 本体来自 MuJoCo Menagerie，双臂保留腕部旋转关节。','The Apptronik Apollo body comes from MuJoCo Menagerie and retains both wrist roll joints.']
  },
  'apollo-wuji22': {
    title:'Apollo + Wuji 2.2',brand:'Apptronik × Wuji',joints:68,kind:['全身组合','Combined model'],
    pose:['站立 · 双手','Standing · both hands'], assets:['Apollo','Wuji'],
    source:['Apollo 本体来自 MuJoCo Menagerie，双手采用 Wuji Technology 的 Wuji Hand 2.2 Cover（2026.12.7）。左右手通过安装座分别固定在对应的腕部，随手腕转动。','The Apollo body comes from MuJoCo Menagerie. Each Wuji Hand 2.2 Cover from Wuji Technology (2026.12.7) attaches to its matching wrist via a fixed mount and rotates with the wrist.']
  }
}
const licenses={Wuji:'MIT',Unitree:'BSD-3-Clause',Apollo:'Apache-2.0'}
const file=(key,type)=>'/hardware-files/'+key+'.'+type
const source=()=>Object.hasOwn(hardware,new URLSearchParams(location.search).get('model')) ? new URLSearchParams(location.search).get('model') : 'wuji22'
let key=source(), sequence=0, mode='loading'
const el=(tag,text,cls)=>{const node=document.createElement(tag);if(text)node.textContent=text;if(cls)node.className=cls;return node}
const canvas=by('model'),surface=by('surface'),poster=by('poster')
const loader=new GLTFLoader(),scene=new THREE.Scene(),camera=new THREE.OrthographicCamera()
const holder=new THREE.Group()
scene.add(holder)
let renderer, frame=0, object=null, shadow, loading, yaw=0, pitch=0, zoom=1
const pointer=new Map()
const clamp=(x,min,max)=>Math.max(min,Math.min(max,x))
const buttons={}
for(const [id,model] of Object.entries(hardware)){
  const b=el('button')
  b.type='button';b.dataset.model=id
  const label=el('span'),thumb=el('span',null,'thumb')
  const img=el('img')
  img.alt='';img.decoding='async'
  img.onerror=()=>{thumb.textContent=id==='wuji22'?'W':id==='unitree-h2'?'H2':id==='apollo'?'A':'A+'}
  if(!document.documentElement.dataset.static)img.src=file(id,'webp')
  else img.onerror()
  thumb.append(img)
  label.append(el('b',model.title),el('small'))
  b.append(thumb,label)
  b.onclick=()=>{
    if(key===id)return
    const url=new URL(location.href);url.searchParams.set('model',id)
    history.replaceState(history.state,'',url)
    select(id)
  }
  by('catalog').append(b);buttons[id]=b
}
function status(){
  const interactive=mode==='model'
  surface.classList.toggle('preview-only',key!=='wuji22')
  surface.dataset.mode=mode
  by('status').hidden=interactive||mode==='poster'
  by('status').textContent=mode==='loading'?t('正在载入模型…','Loading model…'):t('本机尚未准备此模型。','This model has not been prepared on this machine.')
  by('views3d').hidden=by('controls').hidden=!interactive
  by('visual').textContent=mode==='poster'?t('静态预览','Still preview'):key==='wuji22'?t('当前抓取手','Active grasp hand'):t('仅供预览','Preview only')
  by('hint').textContent=interactive?t('拖动旋转 · 滚轮缩放 · 双击居中','Drag to rotate · Scroll to zoom · Double-click to center'):''
  if(mode!=='loading')document.body.dataset.ready='hardware'
}
function describe(){
  const m=hardware[key],combo=key==='apollo-wuji22'
  by('title').textContent=t('硬件库','Hardware')
  by('count').textContent=Object.keys(hardware).length+t(' 款模型',' models')
  by('info').textContent=t('模型信息','Model details')
  by('scope').textContent=m.brand
  by('selected').textContent=m.title
  document.title='CyberPhysics · '+m.title
  canvas.setAttribute('aria-label',m.title+t('，使用方向键旋转，加减键缩放，Home 键居中。',', arrows rotate, plus or minus zoom, Home centers.'))
  for(const [id,b] of Object.entries(buttons)){
    b.querySelector('small').textContent=t(...hardware[id].kind)
    b.setAttribute('aria-pressed',String(id===key))
  }
  const facts=[
    [t('构型','Configuration'),t(...m.pose)],
    [t('模型驱动数','Model actuators'),combo?t('68（本体 28 + 双手 40）','68 (28 body + 40 hands)'):String(m.joints)],
    [t('源格式','Source format'),'MuJoCo MJCF']
  ]
  by('facts').replaceChildren(...facts.map(([name,value])=>{const div=el('div');div.append(el('dt',name),el('dd',value));return div}))
  by('source-title').textContent=t('来源与许可','Sources and licenses')
  by('source').textContent=t(...m.source)
  by('licenses').replaceChildren(...m.assets.map(name=>{
    const a=el('a',name+' · '+licenses[name]+' ↓')
    a.href='/assets/hardware/'+name+'-LICENSE.txt';a.download=name+'-LICENSE.txt'
    return a
  }))
  const hand=key==='wuji22'
  by('front').textContent=hand?t('手背','Back'):t('正面','Front')
  by('side').textContent=t('侧面','Side')
  by('back').textContent=hand?t('掌心','Palm'):t('背面','Back')
  for(const [id,zh,en] of [['less','缩小','Zoom out'],['more','放大','Zoom in'],['resetView','居中','Center view'],['full','全屏','Full screen']]){
    const b=by(id);b.title=t(zh,en);b.setAttribute('aria-label',b.title)
  }
  status()
}
function draw(){
  frame=0
  if(!renderer||!object||mode!=='model')return
  const w=surface.clientWidth, h=surface.clientHeight
  if(!w||!h)return
  if(canvas.width!==Math.floor(w*renderer.getPixelRatio())||canvas.height!==Math.floor(h*renderer.getPixelRatio()))renderer.setSize(w,h,false)
  const hand=key==='wuji22', narrow=w<770
  const top=narrow?75:hand?53:26,bottom=70, available=Math.min((h-top-bottom)*.96,(w-30)/(hand?1:.72))
  const scale=Math.max(1,available)*zoom,nearX=w/(2*scale),nearY=h/(2*scale)
  const offset=(top-bottom)/(2*scale)
  Object.assign(camera,{left:-nearX,right:nearX,top:nearY+offset,bottom:-nearY+offset,near:.01,far:10})
  camera.position.set(3*Math.sin(yaw)*Math.cos(pitch),3*Math.sin(pitch),3*Math.cos(yaw)*Math.cos(pitch))
  camera.lookAt(0,0,0);camera.updateProjectionMatrix()
  renderer.render(scene,camera)
}
function requestDraw(){
  if(!frame)frame=requestAnimationFrame(draw)
}
function init(){
  const gl=canvas.getContext('webgl2',{antialias:true,alpha:true})
  if(!gl)return
  renderer=new THREE.WebGLRenderer({canvas,context:gl,antialias:true,alpha:true})
  renderer.setPixelRatio(Math.min(devicePixelRatio||1,1.8))
  renderer.toneMapping=THREE.ACESFilmicToneMapping
  renderer.toneMappingExposure=.82
  const pmrem=new THREE.PMREMGenerator(renderer), room=new RoomEnvironment()
  scene.environment=pmrem.fromScene(room,.035).texture
  scene.environmentIntensity=.48
  pmrem.dispose();room.dispose?.()
  scene.add(new THREE.HemisphereLight(0xeaffff,0x55605d,.84))
  const light=(x,y,z,color,intensity)=>{
    const l=new THREE.DirectionalLight(color,intensity);l.position.set(x,y,z);scene.add(l)
  }
  light(-3,5,4,0xfff6e9,1.85)
  light(3,1,-3,0xc0e5ff,2.5)
  light(-4,2,-4,0xb4f6dd,1.65)
  light(2,-1,4,0xeaefff,.72)
  shadow=new THREE.Mesh(new THREE.PlaneGeometry(1,1),new THREE.ShaderMaterial({
    transparent:true,depthWrite:false,side:THREE.DoubleSide,
    vertexShader:'varying vec2 v; void main(){ v=uv-.5;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); }',
    fragmentShader:'varying vec2 v; void main(){ float a=smoothstep(0.,.49,length(v));gl_FragColor=vec4(0.002,0.008,0.006,.74*(1.-a)); }'
  }))
  shadow.rotation.x=-Math.PI/2
  shadow.position.y=-.505
  scene.add(shadow)
}
function orient(which){
  for(const id of ['front','side','back'])by(id).setAttribute('aria-pressed',String(id===which))
}
function reset(){
  yaw=key==='wuji22' ? 2.74 : .34
  pitch=key==='wuji22' ? .14 : .065
  zoom=1; orient(null); requestDraw()
}
function resize(delta){zoom=clamp(zoom*delta,.65,4.5);requestDraw()}
function dispose(model){
  model?.traverse(m=>{if(m.isMesh){m.geometry.dispose();m.material.dispose()}})
}
function fallback(token){
  canvas.hidden=true
  poster.onload=()=>{if(token===sequence){mode='poster';poster.hidden=false;status()}}
  poster.onerror=()=>{if(token===sequence){mode='missing';status()}}
  poster.src=file(key,'webp')
}
async function select(id){
  const token=++sequence
  loading?.abort()
  loading=new AbortController()
  key=id;document.body.dataset.model=id
  mode='loading';by('credits').open=false
  canvas.hidden=poster.hidden=true
  poster.removeAttribute('src')
  if(object){holder.remove(object);dispose(object);object=null}
  describe()
  const nav=by('catalog'),b=buttons[id]
  if(nav.scrollWidth>nav.clientWidth)nav.scrollLeft+=b.getBoundingClientRect().left-nav.getBoundingClientRect().left+(b.clientWidth-nav.clientWidth)/2
  if(document.documentElement.dataset.static){mode='missing';status();return}
  if(!renderer){fallback(token);return}
  try{
    const resp=await fetch(file(key,'glb'),{signal:loading.signal})
    if(!resp.ok)throw Error('unavailable')
    const result=await loader.parseAsync(await resp.arrayBuffer(),'')
    if(token!==sequence){dispose(result.scene);return}
    object=result.scene
    const bbox=new THREE.Box3().setFromObject(object),center=bbox.getCenter(new THREE.Vector3())
    const factor=1/(bbox.max.y-bbox.min.y)
    object.scale.setScalar(factor)
    object.position.copy(center.multiplyScalar(-factor))
    holder.add(object)
    shadow.scale.set(key==='wuji22'?.86:.56,key==='wuji22'?.47:.42,1)
    canvas.hidden=false;mode='model'
    reset();status()
  }catch(e){if(token===sequence)fallback(token)}
}
for(const [id,value] of [['front',0],['side',Math.PI/2],['back',Math.PI]]){
  by(id).onclick=()=>{yaw=value;pitch=0;orient(id);requestDraw()}
}
by('resetView').onclick=reset
by('more').onclick=()=>resize(1.2)
by('less').onclick=()=>resize(1/1.2)
by('full').onclick=async()=>{
  try{if(document.fullscreenElement)await document.exitFullscreen()
    else await surface.requestFullscreen()}
  catch{by('stage').classList.toggle('expanded')}
}
canvas.addEventListener('dblclick',reset)
canvas.addEventListener('wheel',e=>{e.preventDefault();resize(Math.exp(-clamp(e.deltaY,-100,100)*.0025))},{passive:false})
canvas.addEventListener('keydown',e=>{
  const actions={ArrowUp:()=>pitch+=.10,ArrowDown:()=>pitch-=.10,ArrowLeft:()=>yaw-=.1,ArrowRight:()=>yaw+=.1,
    '+':()=>resize(1.15),'=':()=>resize(1.15),'-':()=>resize(1/1.15),Home:reset}
  if(!Object.hasOwn(actions,e.key))return
  e.preventDefault();actions[e.key]();pitch=clamp(pitch,-1.45,1.45);orient(null);requestDraw()
})
canvas.addEventListener('pointerdown',e=>{
  canvas.setPointerCapture(e.pointerId);pointer.set(e.pointerId,[e.clientX,e.clientY])
})
function gap(){
  const [a,b]=[...pointer.values()]
  return Math.hypot(a[0]-b[0],a[1]-b[1])
}
canvas.addEventListener('pointermove',e=>{
  const old=pointer.get(e.pointerId)
  if(!old)return
  const length=pointer.size===2?gap():0
  pointer.set(e.pointerId,[e.clientX,e.clientY])
  if(length>0){resize(gap()/length);return}
  yaw-=(e.clientX-old[0])*.008
  pitch=clamp(pitch+(e.clientY-old[1])*.008,-1.45,1.45)
  orient(null);requestDraw()
})
for(const event of ['pointerup','pointercancel','lostpointercapture'])canvas.addEventListener(event,e=>pointer.delete(e.pointerId))
try{init()}catch{renderer=null}
new ResizeObserver(requestDraw).observe(surface)
addEventListener('studio-language',describe)
addEventListener('popstate',()=>{if(source()!==key)select(source())})
select(key)
