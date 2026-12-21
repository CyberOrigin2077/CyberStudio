import * as T from 'three'
import {OrbitControls} from './OrbitControls.js'
export async function create(host) {
 let full=localStorage.getItem('csQuality')==='full'
 const quality=document.querySelector('#quality')
 quality.value=full?'full':'fast'
 quality.onchange=()=>{full=quality.value==='full';localStorage.setItem('csQuality',quality.value);draw()}
 const renderer=new T.WebGLRenderer({alpha:true,antialias:true,powerPreference:'high-performance'})
 renderer.setPixelRatio(1);host.append(renderer.domElement)
 const scene=new T.Scene(), camera=new T.PerspectiveCamera(36,1,.025,40)
 camera.up.set(0,0,1)
 const orbit=new OrbitControls(camera,renderer.domElement)
 orbit.minDistance=.28;orbit.maxDistance=7;orbit.maxPolarAngle=1.58
 let queued=false,lastDraw=0,slow=0,restore,high=1,low=false
 function render(now){
  queued=false
  const dt=now-lastDraw;lastDraw=now
  {
   slow=dt>56&&dt<250?slow+1:Math.max(0,slow-1)
   if(slow>=5&&!low&&high>1){
    low=true;renderer.setPixelRatio(Math.max(1,high*.8))
   }
   if(low){
    clearTimeout(restore)
    restore=setTimeout(()=>{low=false;slow=0;renderer.setPixelRatio(high);draw()},260)
   }
  }
  renderer.render(scene,camera)
 }
 let pendingFine,version=0,currentLOD=null
 function toggleLOD(lod,on){
  if(!lod||lod.on===on)return
  for(const [obj,normal,fine] of lod.pairs)obj.geometry=on?fine:normal
  lod.on=on
 }
 async function refine(lod,rev){
  if(!lod||lod.dead||rev!==version||!full||!host.clientHeight||document.body.classList.contains('choosing'))return
  try{
   if(!lod.job)lod.job=(async()=>{
    const [a,b]=await Promise.all(['scene.json','mesh.bin'].map(async f=>{
      const r=await fetch(lod.path+f);if(!r.ok)throw Error(f)
      return f.endsWith('json')?r.json():r.arrayBuffer()
    }))
    const made=new Map()
    for(const [obj,id] of lod.items){
     if(lod.dead)return
     if(!made.has(id)){
      const [o,n,k]=a.meshes[id],g=new T.BufferGeometry()
      g.setAttribute('position',new T.BufferAttribute(new Float32Array(b,o,n*3),3))
      g.setIndex(new T.BufferAttribute(new Uint32Array(b,o+n*12,k*3),1));g.computeVertexNormals()
      made.set(id,g)
      if(k>20000)await new Promise(done=>setTimeout(done,0))
     }
     lod.pairs.push([obj,obj.geometry,made.get(id)])
    }
   })()
   await lod.job
   if(!lod.dead&&rev===version&&full&&lod===currentLOD){
    toggleLOD(lod,true);renderer.render(scene,camera);quality.options[1].textContent='精细已就绪'
   }
  }catch(e){lod.job=null;console.warn(e)}
 }
 function draw(){
  clearTimeout(pendingFine);version++
  if(currentLOD){
   toggleLOD(currentLOD,false)
   if(full){quality.options[1].textContent='静止精细';pendingFine=setTimeout(()=>refine(currentLOD,version),520)}
  }
  if(queued)return;queued=true;requestAnimationFrame(render)}
 let tex,lock=false
 function fit(){
  const a=camera.aspect/1.6
  camera.fov=lock?T.MathUtils.radToDeg(2*Math.atan(Math.tan(Math.PI/10)/Math.max(1,a))):36
  camera.updateProjectionMatrix()
  if(lock&&tex){tex.repeat.set(Math.min(1,a),Math.min(1,1/a));tex.offset.set((1-tex.repeat.x)/2,(1-tex.repeat.y)/2)}
 }
 function backdrop(on){
  lock=on
  if(on){
   orbit.target.set(-.91,.48,.9);camera.position.copy(orbit.target).add(new T.Vector3(-2.18,-2.12,1.02));orbit.update()
   if(!tex){tex=new T.TextureLoader().load('./environment.jpg',draw,undefined,()=>backdrop(false));tex.colorSpace=T.SRGBColorSpace}
  }
  scene.background=on?tex:null;grid.visible=!on;fit();draw()
  document.querySelector('#env').setAttribute('aria-pressed',String(on))
 }
 document.querySelector('#env').onclick=()=>backdrop(!lock)
 orbit.addEventListener('start',()=>{if(lock)backdrop(false)})
 function cameraView(close=false){
  if(lock)backdrop(false)
  const t=close?new T.Vector3(-.72,.42,.73):new T.Vector3(-1.02,.56,.89)
  camera.position.copy(t).add(close?new T.Vector3(-.65,-.93,.75):new T.Vector3(-2.18,-2.12,1.02))
  orbit.target.copy(t);orbit.update();draw()
 }
 orbit.addEventListener('change',draw)
 new ResizeObserver(()=>{if(!host.clientHeight)return;camera.aspect=host.clientWidth/host.clientHeight;fit();renderer.setPixelRatio(high=Math.min(1.55,Math.max(devicePixelRatio,1.25),(1800)/host.clientWidth,(1160)/host.clientHeight));renderer.setSize(host.clientWidth,host.clientHeight);draw()}).observe(host)
 scene.add(new T.HemisphereLight(0xffffff,0xc8d3ed,1.44))
 const key=new T.DirectionalLight(0xffffff,1.82);key.position.set(-1,-3,5);scene.add(key)
 const grid=new T.GridHelper(16,80,0xc6cfdf,0xc6cfdf);grid.rotation.x=Math.PI/2;grid.material.transparent=true;grid.material.opacity=.55;scene.add(grid)
 const [info,data,ref]=await Promise.all(['detail.json','detail.bin','reference.bin'].map(async k=>{let res=await fetch('./'+k);if(!res.ok)throw Error(k);return k.endsWith('json')?res.json():res.arrayBuffer()}))
 const frames=new Float32Array(ref),groups=Array.from({length:info.bodies},()=>new T.Group());scene.add(...groups)
 function build(info,data,groups,human=false,path="./"){
 const lod={items:[],pairs:[],on:false,path}
 const geoms={}
 for(const [b,name,type,id,p,q,s,c] of info.items){
  if(human&&((b===0&&p[1]<-3)||b>25))continue
  let geo
  if(type===7){
   if(!geoms[id]){
    let [offset,n,f]=info.meshes[id];geo=new T.BufferGeometry()
    geo.setAttribute('position',new T.BufferAttribute(new Float32Array(data,offset,n*3),3))
    geo.setIndex(new T.BufferAttribute(new Uint32Array(data,offset+n*12,f*3),1));geo.computeVertexNormals();geoms[id]=geo
   }geo=geoms[id]
  }else if(type===6)geo=new T.BoxGeometry(...s.map(x=>2*x))
  else if(type===5){geo=new T.CylinderGeometry(s[0],s[0],2*s[1],36);geo.rotateX(Math.PI/2)}
  else if(type===3){geo=new T.CapsuleGeometry(s[0],2*s[1],6,16);geo.rotateX(Math.PI/2)}
  else {geo=new T.SphereGeometry(1);geo.scale(s[0],s[1]||s[0],s[2]||s[0])}
  const color=new T.Color().setRGB(...c.slice(0,3),T.SRGBColorSpace)
  const obj=new T.Mesh(geo,new T.MeshPhongMaterial({color,shininess:23,specular:0x171717,side:T.DoubleSide,opacity:c[3],transparent:c[3]<.99}))
  obj.position.fromArray(p);obj.quaternion.set(q[1],q[2],q[3],q[0]);groups[b].add(obj);if(type===7)lod.items.push([obj,id])
 }
 return lod
 }
 const baseLOD=build(info,data,groups);currentLOD=baseLOD
 const update=i=>{
  const arr=frames.subarray(i*7*info.bodies,(i+1)*7*info.bodies)
  for(let j=0;j<groups.length;j++){
    const p=j*7;groups[j].position.fromArray(arr,p);groups[j].quaternion.set(arr[p+4],arr[p+5],arr[p+6],arr[p+3])
  }
  draw()
 }
 update(0);cameraView()
 let active=null,ticket=0
 function useBase(){
  ticket++;currentLOD=baseLOD
  if(active?.root.visible){
   active.root.visible=false
   groups.forEach(g=>g.visible=true)
   cameraView()
  }
 }
 function free(root){
  scene.remove(root);root.traverse(o=>{if(o.isMesh){o.geometry.dispose();o.material.dispose()}})
 }
 async function loadClip(id){
  const token=++ticket
  if(active?.id!==id){
   const modelRoot=["cyberdex-flow","cyberdex-chain"].includes(id)?"./":"./library/"+id+"/"
   const human=id==='human'
   async function readFile(f){
    const r=await fetch((/^(detail|mesh|scene)\./.test(f)?modelRoot:'./library/'+id+'/')+f)
    if(!r.ok)throw Error(f)
    return f.endsWith('json')?r.json():r.arrayBuffer()
   }
   const [meta,model,mesh,binary,person]=await Promise.all(['meta.json','detail.json','detail.bin','motion.bin',...(human?['person.bin']:[])].map(readFile))
   if(token!==ticket)return
   const poses=new Float32Array(binary),joints=person&&new Float32Array(person)
   if(poses.length!==meta.count*model.bodies*7)throw Error('motion count')
   const root=new T.Group(),parts=Array.from({length:model.bodies},()=>new T.Group())
   root.add(...parts)
   const lod=build(model,mesh,parts,human,modelRoot)
   const names=new Map(model.items.map(([b,name])=>[name,b]))
   const points=Array.from({length:64},()=>new T.Vector3()),links=[]
   if(human){
    const parent=[-1,0,0,0,1,2,3,4,5,6,7,8,9,9,9,12,13,14,16,17,18,19]
    for(let b of [22,43])for(let j=0;j<21;j++)parent.push(j===0?(b===22?20:21):j%4===1?b:b+j-1)
    const ball=new T.SphereGeometry(1,12,8),cyl=new T.CylinderGeometry(1,1,1,10)
    const mats=[0x365477,0x07877b,0xc5572e,0xe8b99a].map(color=>new T.MeshStandardMaterial({color,roughness:.65}))
    for(let i=0;i<64;i++){
     const mat=mats[i===15?3:i>=43?2:i>=22?1:0],radius=i>=22?.009:i===15?.103:i<4?.067:.041
     const joint=new T.Mesh(ball,mat);joint.scale.setScalar(radius);root.add(joint)
     const bone=new T.Mesh(cyl,mat);if(i)root.add(bone)
     links.push({joint,bone,parent:parent[i],radius:i>=22?.006:i===15?.038:radius*.89})
    }
   }
   const flame=new T.Mesh(new T.SphereGeometry(1,14,10),new T.MeshBasicMaterial({color:0xffa221}))
   flame.visible=false;root.add(flame)
   const lights=meta.fire,fire=new Map(lights.map(([i,...p])=>[i,p]))
   if(active){
    active.lod.dead=true;toggleLOD(active.lod,false)
    for(const [,normal,fine] of active.lod.pairs)fine.dispose()
    free(active.root)
   }
   scene.add(root)
   const candles=(meta.candles||[]).map(([start,x,y,z])=>{
    const light=flame.clone();light.position.set(x,y,z+.017);light.scale.set(.008,.008,.018);root.add(light)
    return {light,start}
   })
   active={root,id,lod,candles,parts,poses,meta,joints,names,points,links,fire,flame,index:0}
  }
  if(lock)backdrop(false)
  groups.forEach(g=>g.visible=false);active.root.visible=true;currentLOD=active.lod
  return active.meta
 }
 const dir=new T.Vector3(),up=new T.Vector3(0,1,0)
 function pose(i){
  if(!active?.root.visible)return
  const {parts,poses,meta,joints,points,links,fire,flame}=active
  i=Math.max(0,Math.min(i,meta.count-1));active.index=i
  let p=i*parts.length*7
  for(const g of parts){
   g.position.fromArray(poses,p);g.quaternion.set(poses[p+4],poses[p+5],poses[p+6],poses[p+3]);p+=7
  }
  if(joints){
   for(let j=0;j<64;j++)points[j].fromArray(joints,(i*64+j)*3)
   links.forEach(({joint,bone,parent,radius},j)=>{
    joint.position.copy(points[j])
    if(!j)return
    dir.subVectors(points[j],points[parent])
    bone.position.lerpVectors(points[j],points[parent],.5)
    bone.scale.set(radius,dir.length(),radius)
    bone.quaternion.setFromUnitVectors(up,dir.normalize())
   })
  }
  for(const {light,start} of active.candles)light.visible=i>=start
  const tip=fire.get(i);flame.visible=!!tip
  if(tip){flame.position.fromArray(tip);flame.position.z+=.018;flame.scale.set(.009,.009,.02+.003*Math.sin(i*2))}
  if(active.anchor){
   const next=targetAt(active.near),shift=next.clone().sub(active.anchor)
   camera.position.add(shift);orbit.target.add(shift);active.anchor=next
  }
  draw()
 }
 function targetAt(close){
  const {parts,names,joints,index,meta,poses}=active
  const mid=new T.Vector3(),q=new T.Vector3()
  const left=names.get('L_P2')??names.get('l_wrist')??1,right=names.get('R_P2')??names.get('r_wrist')??1
  for(let j=-6;j<=6;j++){
   const i=Math.max(0,Math.min(meta.count-1,index+j*(close?1:3)))
   const pt=(b,k,w)=>mid.addScaledVector(joints?q.fromArray(joints,(i*64+k)*3):q.fromArray(poses,(i*parts.length+b)*7),w*(7-Math.abs(j))/49)
   pt(1,0,close?0:.64);pt(left,22,close?.5:.18);pt(right,43,close?.5:.18)
  }
  if(!close)mid.z=.95
  return mid
 }
 function focus(close){
  if(!active?.root.visible)return cameraView(close)
  const t=targetAt(close)
  active.anchor=t.clone();active.near=close
  const near=t.y< -1.28
  const offset=near?new T.Vector3(2.65,1.23,1.34):t.x>-.35?new T.Vector3(-2.05,1.85,1.33):new T.Vector3(-2.18,-2.12,1.02)
  if(close)offset.multiplyScalar(.46)
  orbit.target.copy(t);camera.position.copy(t).add(offset);orbit.update();draw()
 }
 return {baseCount:frames.length/(7*info.bodies),update,cameraView:focus,backdrop,loadClip,pose,useBase}
}
