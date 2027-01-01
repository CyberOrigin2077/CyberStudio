import * as THREE from './salon/three.js'
import {fetchAsset,handRig,libraryObject,orbit,makeSurface,disposeTree} from './grasp-replay.js'

const v=(...p)=>new THREE.Vector3(...p)
let hardware
function modelData(){
  const read=(path,bytes=false)=>fetchAsset(path).then(r=>bytes?r.arrayBuffer():r.json())
  if(!hardware)hardware=Promise.all([read('attributes/matrix-view-hand.json'),read('scribe/scribe-twin.json'),read('scribe/scribe-twin.bin',true)]).catch(e=>{hardware=null;throw e})
  return hardware
}
const mat=(color,metalness=.15,roughness=.4)=>new THREE.MeshStandardMaterial({color,roughness,metalness})
function add(group,g,m,pos,rot){
  const mesh=new THREE.Mesh(g,m)
  mesh.position.set(...pos)
  if(rot)mesh.rotation.set(...rot)
  mesh.castShadow=true;mesh.receiveShadow=true
  group.add(mesh);return mesh
}
async function objectPart(spec,signal){
  const part=new THREE.Group()
  if(spec.kind==='ball'){
    add(part,new THREE.SphereGeometry(spec.radius,16,10),mat(0x3ab6ff,.21,.19),[0,0,0])
    return part
  }
  const model=await libraryObject(spec,signal)
  if(spec.asset_id==='flask')model.traverse(m=>{
    if(m.isMesh){
      m.material.transparent=true;m.material.opacity=.33;m.material.depthWrite=false
    }
  })
  part.add(model)
  if(spec.asset_id==='chopstick16'){
    for(const end of [-1,1]){
      const finish=new THREE.MeshBasicMaterial({color:end<0?0xff8137:0x64ffc8,toneMapped:false})
      add(part,new THREE.BoxGeometry(.021,.0083,.0083),finish,[end*.0835,0,0])
      add(part,new THREE.BoxGeometry(.003,.00825,.00825),finish,[end*.067,0,0])
    }
    add(part,new THREE.BoxGeometry(.13,.00762,.00762),mat(0xf6d896,.25,.35),[0,0,0])
  }
  if(spec.asset_id==='cookie16'){
    const ic=mat(0xffe3a2,.05,.56)
    for(let i=0;i<5;i++){
      const a=2*Math.PI*i/5
      add(part,new THREE.SphereGeometry(.00155,10,6),ic,[.0075*Math.cos(a),.0055,.0075*Math.sin(a)]).scale.y=.44
    }
    add(part,new THREE.CylinderGeometry(.003,.003,.00038,18),ic,[0,.00562,0])
  }
  return part
}

export async function createStage(host,software=false){
  const ctrl=new AbortController(),signal=ctrl.signal
  const [bones,twin,bytes]=await modelData()
  const hand=handRig(bones,twin.robot,bytes)
  const scene=new THREE.Scene()
  const camera=new THREE.PerspectiveCamera(31,1,.003,15)
  camera.up.set(0,0,1)
  const {renderer,releaseStudio}=await makeSurface(host,scene,signal,software,false)
  const canvas=renderer.domElement
  const ink=document.createElement('canvas')
  ink.style.cssText='position:absolute;inset:0;width:100%;height:100%;pointer-events:none'
  host.append(ink)
  const pen=ink.getContext('2d'),endpoint=v()
  let trails=true
  function paint(){
    const {width,height}=ink
    pen.clearRect(0,0,width,height)
    if(kind!=='spin'||!trails)return
    const time=Math.floor(t*hz)
    for(const sign of [-1,1]){
      pen.lineCap='round'
      pen.strokeStyle=sign<0?'#ff884f':'#52ffcd'
      let last=null
      for(let j=Math.max(0,time-Math.floor(hz*.52));j<=time;j++){
        const n=j*33+26
        quat.set(data[n+4],data[n+5],data[n+6],data[n+3]).normalize()
        endpoint.set(sign*.0938,0,0).applyQuaternion(quat)
        endpoint.x+=data[n];endpoint.y+=data[n+1];endpoint.z+=data[n+2]
        endpoint.project(camera)
        const x=(endpoint.x+1)*width/2,y=(1-endpoint.y)*height/2
        if(last){
          const r=1-(time-j)/(hz*.52)
          pen.globalAlpha=.92*r;pen.shadowBlur=7;pen.shadowColor=pen.strokeStyle
          pen.lineWidth=1+3.4*r
          pen.beginPath();pen.moveTo(...last);pen.lineTo(x,y);pen.stroke()
        }
        last=[x,y]
      }
      if(last){
        pen.fillStyle=pen.strokeStyle;pen.globalAlpha=.94
        pen.beginPath();pen.arc(...last,4,0,Math.PI*2);pen.fill()
      }
    }
  }
  scene.background=null
  const key=new THREE.DirectionalLight(0xc5eaff,1.3)
  key.position.set(.17,-.3,.6)
  scene.add(key)
  const accent=new THREE.DirectionalLight(0x5effdb,2.3)
  accent.position.set(.4,.3,.1);scene.add(accent)
  scene.add(hand.root)
  let hz=50
  let loadNo=0,disposed=false,parts=[],data,base,columns,kind='',zoom=1,frame=0,yaw=0,elevation=0,distance=.6,aim=v(),t=0
  const wrist=new Float64Array(26),quat=new THREE.Quaternion()
  const resetPose=()=>{
    if(kind==='spin') {yaw=.65;elevation=.91;aim.set(.001,-.104,.184);distance=.465}
    else if(kind==='catch'){yaw=2.1;elevation=.72;aim.set(0,.009,.275);distance=.55}
    else if(kind==='flip'){yaw=2.18;elevation=.95;aim.set(0,.007,.255);distance=.493}
    else if(kind==='tool'){yaw=-1.08;elevation=.73;aim.set(.133,0,.087);distance=.95}
    else if(kind==='pour'){yaw=-1.18;elevation=.55;aim.set(-.103,0,.127);distance=.86}
    else {yaw=2.82;elevation=.46;aim.set(0,.04,.144);distance=.85}
    zoom=1
  }
  function render(){
    frame=0
    if(!data||disposed||!host.clientWidth||!host.clientHeight)return
    const dist=distance/zoom*Math.max(1,(kind==='tool'?1.52:kind==='pour'?1.22:1.05)/camera.aspect)*(host.clientWidth<600?1.08:1)
    camera.position.set(Math.cos(yaw)*Math.cos(elevation),Math.sin(yaw)*Math.cos(elevation),Math.sin(elevation))
    camera.position.multiplyScalar(dist).add(aim)
    camera.lookAt(aim)
    renderer.render(scene,camera)
    paint()
  }
  function dirty(){if(!disposed&&!frame)frame=requestAnimationFrame(render)}
  function resize(){
    if(!host.clientWidth||!host.clientHeight||disposed)return
    renderer.setSize(host.clientWidth,host.clientHeight,false)
    ink.width=host.clientWidth*1.5;ink.height=host.clientHeight*1.5
    camera.aspect=host.clientWidth/host.clientHeight;camera.updateProjectionMatrix();dirty()
  }
  function seek(time){
    if(!data||disposed)return
    t=Math.min(4,Math.max(0,time))
    const f=t*hz,k=f-Math.floor(f),a=Math.floor(f)*columns,b=Math.min(hz*4,Math.floor(f)+1)*columns
    for(let i=0;i<26;i++)wrist[i]=data[a+i]*(1-k)+data[b+i]*k
    hand.pose(base,wrist)
    for(let i=0;i<parts.length;i++){
      const n=a+26+7*i,m=b+26+7*i,part=parts[i]
      part.position.set(...[0,1,2].map(j=>data[n+j]*(1-k)+data[m+j]*k))
      part.quaternion.set(data[n+4],data[n+5],data[n+6],data[n+3]).normalize()
      quat.set(data[m+4],data[m+5],data[m+6],data[m+3]).normalize()
      part.quaternion.slerp(quat,k)
    }
    dirty()
  }
  let models=''
  async function load(next,description,buf){
    const rev=++loadNo
    const sig=JSON.stringify(description.objects)
    const stride=26+7*description.objects.length
    const array=new Float32Array(buf)
    hz=(array.length/stride-1)/4; if(![25,50].includes(hz)||!array.every(Number.isFinite))throw Error('Bad motion')
    if(sig!==models){
      const objects=await Promise.all(description.objects.map(o=>objectPart(o,signal)))
      if(disposed||rev!==loadNo){objects.forEach(disposeTree);return}
      for(const o of parts){scene.remove(o);disposeTree(o)}
      parts=objects;models=sig;parts.forEach(o=>scene.add(o))
    }
    if(rev!==loadNo||disposed)return
    const change=kind!==next||sig!==previous
    previous=sig;kind=next;data=array;columns=stride;base=description.base
    if(change)resetPose()
    resize();seek(0)
  }
  let previous=''
  function reset(){resetPose();dirty()}
  orbit(canvas,signal,(x,y)=>{yaw+=x;elevation=THREE.MathUtils.clamp(elevation+y,.06,1.54);dirty()},by=>{zoom=THREE.MathUtils.clamp(zoom*by,.48,5);dirty()})
  canvas.addEventListener('dblclick',reset,{signal})
  const observer=new ResizeObserver(resize)
  observer.observe(host)
  function dispose(){
    if(disposed)return
    disposed=true;ctrl.abort();observer.disconnect();cancelAnimationFrame(frame)
    disposeTree(scene);releaseStudio();renderer.dispose();canvas.remove();ink.remove()
  }
  function capture(time){seek(time);cancelAnimationFrame(frame);render();return canvas.toDataURL('image/webp',.88)}
  return {load,seek,dispose,reset,capture,top(){resetPose();elevation=1.55;yaw=1.57;dirty()},trace(on){trails=on;dirty()}}
}
