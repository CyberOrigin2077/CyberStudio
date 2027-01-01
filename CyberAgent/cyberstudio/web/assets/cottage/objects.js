/* Render the same local geometry and relative transforms as the F501 replay.
   No substitute objects are taken from the general-purpose library. */
import * as T from '../salon/three.js'
const read=async (p,mode='arrayBuffer')=>{const r=await fetch('/assets/f501/'+p);if(!r.ok)throw Error(p);return r[mode]()}
let data
const geometry=new Map()
const mat=new T.MeshStandardMaterial({vertexColors:true,side:T.DoubleSide,roughness:.63})
export function decode(part,buf){
 if(geometry.has(part))return geometry.get(part)
 const g=new T.BufferGeometry(),n=part.vertices*3,raw=new Uint16Array(buf,part.position,n),rgb=new Uint8Array(buf,part.color,n),color=new Float32Array(n),c=new T.Color()
 const pos=Float32Array.from(raw,(v,i)=>v*part.scale+part.origin[i%3])
 for(let i=0;i<n;i+=3)c.setRGB(rgb[i]/255,rgb[i+1]/255,rgb[i+2]/255,T.SRGBColorSpace).toArray(color,i)
 g.setAttribute('position',new T.BufferAttribute(pos,3))
 g.setAttribute('color',new T.BufferAttribute(color,3))
 g.setAttribute('normal',new T.BufferAttribute(new Int8Array(buf,part.normal,n),3,true))
 g.setIndex(new T.BufferAttribute(new (part.vertices<65536?Uint16Array:Uint32Array)(buf,part.index,part.indices),1))
 geometry.set(part,g);return g
}
export function viewer(host){
 const renderer=new T.WebGLRenderer({alpha:true,antialias:true,preserveDrawingBuffer:true})
 renderer.setPixelRatio(Math.min(devicePixelRatio,2))
 const scene=new T.Scene(),camera=new T.PerspectiveCamera(35,1,.0001,20),group=new T.Group()
 camera.up.set(0,0,1)
 const sun=new T.DirectionalLight(0xfff6eb,2.3);sun.position.set(1,-2,4)
 const rim=new T.DirectionalLight(0xa2f2ff,1.7);rim.position.set(-2,2,.8)
 scene.add(group,sun,rim,new T.HemisphereLight(0xffffff,0xb1c7bf,1.85))
 const canvas=renderer.domElement;host.append(canvas)
 let yaw=-1.04,pitch=.42,zoom=1,radius=.2,token=0,drag,fit=0,lastW=0,lastH=0
 const bounds=new T.Box3(),point=new T.Vector3(),transform=new T.Matrix4()
 function draw(){
  const w=host.clientWidth,h=host.clientHeight
  if(!w||!h||!group.children.length)return
  // The backing store is in device pixels. CSS keeps it within the stage on Retina.
  const ratio=Math.min(devicePixelRatio,2)
  if(lastW!==w||lastH!==h||renderer.getPixelRatio()!==ratio){
   lastW=w;lastH=h;fit=0
   renderer.setPixelRatio(ratio);renderer.setSize(w,h,false)
  }
  camera.aspect=w/h;camera.zoom=1;camera.updateProjectionMatrix()
  const d=radius/Math.sin(Math.atan(Math.tan(camera.fov*Math.PI/360)*Math.min(1,w/h)))
  camera.position.set(Math.cos(yaw)*Math.cos(pitch),Math.sin(yaw)*Math.cos(pitch),Math.sin(pitch)).multiplyScalar(d)
  camera.lookAt(0,0,0);camera.updateMatrixWorld();group.updateMatrixWorld()
  // Center the projected silhouette, including the trigger and other moving parts.
  bounds.makeEmpty()
  group.traverse(mesh=>{
   if(!mesh.isMesh)return
   transform.multiplyMatrices(camera.projectionMatrix,camera.matrixWorldInverse).multiply(mesh.matrixWorld)
   const a=mesh.geometry.attributes.position
   for(let i=0;i<a.count;i++)bounds.expandByPoint(point.fromBufferAttribute(a,i).applyMatrix4(transform))
  })
  if(bounds.isEmpty())return
  const size=bounds.getSize(point),limit=1.57/Math.max(size.x,size.y,1e-6)
  if(!fit)fit=limit
  camera.zoom=Math.min(fit,limit)*zoom;camera.updateProjectionMatrix()
  const mid=bounds.getCenter(point)
  camera.projectionMatrix.elements[8]=mid.x*camera.zoom
  camera.projectionMatrix.elements[9]=mid.y*camera.zoom
  camera.projectionMatrixInverse.copy(camera.projectionMatrix).invert()
  renderer.render(scene,camera)
 }
 function reset(){yaw=-1.04;pitch=.42;zoom=1;fit=0;draw()}
 canvas.onpointerdown=e=>{drag=[e.clientX,e.clientY];canvas.setPointerCapture(e.pointerId)}
 canvas.onpointermove=e=>{if(!drag)return;yaw+=camera.up.z*(drag[0]-e.clientX)*.011;pitch=T.MathUtils.clamp(pitch+camera.up.z*(e.clientY-drag[1])*.01,-1.53,1.53);drag=[e.clientX,e.clientY];draw()}
 canvas.onlostpointercapture=()=>{drag=null}
 canvas.onwheel=e=>{e.preventDefault();zoom=T.MathUtils.clamp(zoom*Math.exp(-e.deltaY*.002),.55,3.5);draw()}
 canvas.ondblclick=reset
 new ResizeObserver(draw).observe(host)
 window.addEventListener("resize",draw)
 async function show(step,ids,fraction=.5,flipView=false){
  const serial=++token
  const [[doc,buf],motion]=await Promise.all([data??=Promise.all([read('room.json','json'),read('room.bin')]),read('motion-'+String(step).padStart(2,'0')+'.bin')])
  if(serial!==token)return false
  camera.up.set(0,0,flipView?-1:1)
  group.clear();group.position.set(0,0,0)
  const run=doc.steps[step-1],N=run.frames,M=run.move.length,k=Math.max(0,Math.min(N-1,Math.floor(fraction*N)))
  const track=new Int16Array(motion,N*24,N*M*7)
  for(const id of ids){
   const idx=doc.bodies.findIndex(b=>b.name===id),j=run.move.indexOf(idx)
   const body=new T.Group()
   if(j<0){
     const pose=run.still.find(v=>v[0]===idx);if(!pose)continue
     body.position.fromArray(pose,1);body.quaternion.set(pose[5],pose[6],pose[7],pose[4]).normalize()
   }else{
    const i=(k*M+j)*7
    body.position.fromArray(run.origin.map((v,m)=>v+(track[i+m]+32768)*run.scale))
    body.quaternion.set(track[i+4],track[i+5],track[i+6],track[i+3]).normalize()
   }
   for(const p of doc.parts)if(p.body===idx)body.add(new T.Mesh(decode(p,buf),mat))
   group.add(body)
  }
  const box=new T.Box3().setFromObject(group,true);if(box.isEmpty())throw Error('Missing model')
  const ctr=box.getCenter(new T.Vector3())
  group.position.copy(ctr).negate()
  radius=box.getBoundingSphere(new T.Sphere()).radius
  reset();return true
 }
 return {show,reset,canvas,draw}
}
