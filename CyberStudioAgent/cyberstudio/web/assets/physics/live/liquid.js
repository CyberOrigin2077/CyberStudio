/* CyberStudio | SI reduced free surface. No motion or frame caches.
   Independent source, receiver, advected-jet and escaped-volume inventories. */
(function(host){
'use strict';
const PI=Math.PI,TAU=2*PI,ml=1e-6,clamp=(x,a=0,b=1)=>Math.min(b,Math.max(a,x)),mix=(x,y,w)=>x+(y-x)*w;
function makeLiquid(options){
 const {id,group,bodies,params:cfg={}}=options,T=host.THREE,V=T.Vector3,Q=T.Quaternion,UP=new V(0,1,0),Z=new V(0,0,1);
 const sealed=id==='bottle',scoop=id==='scoop',onset=id==='onset';
 const src=bodies[cfg.source||(sealed?'bottle':scoop?'ladle':onset?'flask':'dispenser')],dst=sealed?null:bodies[cfg.receiver||(onset?'basin':'tray')];
 if(!src||(!sealed&&!dst))throw Error('Missing liquid body for '+id);
 const g=cfg.gravity_mps2||cfg.gravity_m_s2||9.80665,floorY=options.floorY??cfg.floorY??0;
 const total=sealed?(cfg.initial_m3??(cfg.water_ml??363.608083988)*ml):cfg.initial_m3;
 const frame=new T.Group();frame.name='Water | '+id;group.add(frame);
 const axis=b=>Z.clone().applyQuaternion(b.quaternion),inv=b=>b.quaternion.clone().conjugate();
 const toLocal=(b,p)=>p.clone().sub(b.position).applyQuaternion(inv(b)),toWorld=(b,p)=>p.clone().applyQuaternion(b.quaternion).add(b.position);
 const bodyAxis=(b,u)=>u.clone().applyQuaternion(inv(b)),worldSide=d=>UP.clone().negate().addScaledVector(d,d.y).normalize();
 const resources=[],track=x=>{resources.push(x);return x};
 let A,B,lost,air,time,jetRate,relaxedQ,head,mode,dropCount,disposed=false,stepNo=0;
 const packets=[],puddles=[];
 // Millimetre cavity profiles from the fitted rigid shells. PET has +Z towards
 // the base, whereas all other tools have their openings towards local +Z.
 const pet=[[-4,10.7],[0,10.9],[13,11.1],[18,12.4],[20,13.1],[24,15.6],[29,19.1],[33,21.2],[37,23.2],[41,25.2],[46,27],[52,28.2],[57,28.8],[62,28.7],[65,27.3],[66,27.4],[68,28.6],[71,29],[75,28.9],[77,27.3],[78.5,27.5],[80,28.9],[149,28.9],[152,29],[154,27.7],[156,27.6],[159,29],[166,28.8],[171,28.5],[176,27.8],[178,27],[180,25.8],[181.45,23.6],[181.4,22],[181.25,19],[179.25,15],[177.3,6]];
 const flask=[[-182.45,25.3],[-177.85,28.2],[-36.5,28.2],[-30.4,27.35],[-25.3,24.1],[-22.9,23.3],[-.4,23.3]];
 const dispenser=[[-163.45,24.6],[-160.9,26.85],[-75.2,26.85],[-70.2,26.1],[-67,26.42],[-29.6,26.42],[-27.5,5.6],[-20.3,5.6],[-16.6,10.9],[-6.25,26.1],[-3.5,29],[-.4,29]];
 const ladle=Array.from({length:14},(_,j)=>{const a=.045+(PI/2-.045)*j/13;return [-.67-((cfg.cup_depth_m||.0232)*1000-.32)*Math.cos(a),((cfg.cup_radius_m||.0326)*1000-.22)*Math.sin(a)]});
 const receiver=onset?[[-103.8,124,123,11],[-101.5,128.1,127.1,15.1],[-97.8,130.6,129.6,17.6],[-.7,148.1,147.1,35.1]]:[[-68.25,82.6,40.6,16.6],[-66,85.9,43.9,19.9],[-62.2,87.65,45.65,21.65],[-.6,94.0,52.0,28.0]];
 function ring(profile,n,j){
  const [z,w,h,r]=profile,k=n/4,q=Math.floor(j/k),a=r?(q+(j%k)/(k-1))*PI/2:TAU*j/n;
  const x=r?Math.cos(a)*r+(q===0||q===3?1:-1)*(w-r):Math.cos(a)*w;
  const y=r?Math.sin(a)*r+(q<2?1:-1)*(h-r):Math.sin(a)*w;
  return new V(x*.001,y*.001,z*.001);
 }
 // Integrate signed pyramids from the clipping plane. The closing polygon has
 // zero contribution and each wet triangle fraction is piecewise quadratic.
 class Cavity {
  constructor(profile,n) {
   this.n=n;this.profile=profile;this.xyz=[];this.f=[];this.d=[];this.k=[];this.w=[];
   const xyz=this.xyz,tri=(a,b,c)=>this.f.push(a,b,c);
   for(const p of profile)for(let j=0;j<n;j++)xyz.push(ring(p,n,j));
   for(let i=0;i<profile.length-1;i++)for(let j=0;j<n;j++){const a=i*n+j,b=i*n+(j+1)%n;tri(a,b,b+n);tri(a,b+n,a+n)}
   const last=xyz.length-n;this.last=last;
   for(let j=1;j<n-1;j++){tri(0,j+1,j);tri(last,last+j,last+j+1)}
   const ab=new V(),ac=new V();this.cross=[];
   for(let j=0;j<this.f.length;j+=3){
    const a=xyz[this.f[j]],b=xyz[this.f[j+1]],c=xyz[this.f[j+2]];
    const cross=ab.subVectors(b,a).cross(ac.subVectors(c,a)).clone().multiplyScalar(1/6);
    this.k.push(a.dot(cross));this.cross.push(cross);
   }
   this.capacity=this.k.reduce((a,b)=>a+b,0);this.normal=new V(0,0,1);this.offset=0;this.setNormal(this.normal);
  }
  setNormal(u){
   this.normal.copy(u);let lo=Infinity,hi=-Infinity;
   for(let i=0;i<this.xyz.length;i++){const d=this.xyz[i].dot(u);this.d[i]=d;lo=Math.min(lo,d);hi=Math.max(hi,d)}
   this.lo=lo;this.hi=hi;
   for(let i=0;i<this.k.length;i++)this.w[i]=this.cross[i].dot(u);
   let idx=this.last;for(let i=this.last;i<this.xyz.length;i++)if(this.d[i]<this.d[idx])idx=i;
   this.lip=this.xyz[idx];this.lipHeight=this.d[idx];
  }
  volume(h){
   if(h<=this.lo)return 0;if(h>=this.hi)return this.capacity;
   let sum=0;const f=this.f,d=this.d,K=this.k,W=this.w;
   for(let j=0,i=0;j<f.length;j+=3,i++){
    const x=d[f[j]],y=d[f[j+1]],z=d[f[j+2]],low=Math.min(x,y,z),high=Math.max(x,y,z);
    if(h<=low)continue;
    let part=1;
    if(h<high){
     const mid=x+y+z-low-high;
     if(h<=mid)part=(h-low)*(h-low)/Math.max(1e-30,(mid-low)*(high-low));
     else part=1-(high-h)*(high-h)/Math.max(1e-30,(high-low)*(high-mid));
    }
    sum+=(K[i]-h*W[i])*part;
   }
   return clamp(sum,0,this.capacity);
  }
  solve(volume){
   if(volume<1e-13)return this.offset=this.lo;
   if(volume>=this.capacity-1e-13)return this.offset=this.hi;
   let lo=this.lo,hi=this.hi;
   for(let i=0;i<21;i++){const h=(lo+hi)*.5;if(this.volume(h)<volume)lo=h;else hi=h}
   return this.offset=(lo+hi)*.5;
  }
 }
 const source=new Cavity(sealed?pet:scoop?ladle:onset?flask:dispenser,sealed?40:48),bath=sealed?null:new Cavity(receiver,40);
 class Motion {
  constructor(body,shape,center,omega){this.body=body;this.shape=shape;this.center=center;this.omega=omega;
   this.vel=new V();this.tilt=new V();this.omegaTilt=new V();this.up=UP.clone();this.prev=new V();this.oldQ=new Q();
   this.energy=0;this.impact=new V();this.age=9;this.reset()}
  centerWorld(){return toWorld(this.body,new V(0,0,this.center))}
  reset(){
   this.prev.copy(this.centerWorld());this.oldQ.copy(this.body.quaternion);this.vel.set(0,0,0);this.tilt.set(0,0,0);this.omegaTilt.set(0,0,0);this.up.copy(UP);this.energy=0;this.age=9;
   this.shape.setNormal(bodyAxis(this.body,this.up));this.shape.solve(0);
  }
  update(h) {
   const p=this.centerWorld(),dv=p.clone().sub(this.prev).divideScalar(h).clampLength(0,2.5).sub(this.vel);
   const rot=this.oldQ.angleTo(this.body.quaternion);this.oldQ.copy(this.body.quaternion);this.prev.copy(p);
   const rate=1-Math.exp(-h/.075);this.vel.addScaledVector(dv,rate);
   dv.y=0;dv.multiplyScalar(.60*rate/(h*g)).clampLength(0,.56);
   const n=Math.max(1,Math.ceil(h/.011)),sub=h/n,w=this.omega;
   for(let j=0;j<n;j++){this.omegaTilt.addScaledVector(dv,w*w*sub).addScaledVector(this.tilt,-w*w*sub).multiplyScalar(Math.exp(-.58*w*sub));this.tilt.addScaledVector(this.omegaTilt,sub).clampLength(0,.54)}
   this.up.copy(UP).add(this.tilt).normalize();this.shape.setNormal(bodyAxis(this.body,this.up));
   this.energy=Math.max(this.energy*Math.exp(-h*3.6),clamp(this.omegaTilt.length()*.12+rot*.75/h*.1+this.tilt.length()*.8));this.age+=h;
  }
  excite(p,amount){this.impact.copy(toLocal(this.body,p));this.age=0;this.energy=Math.max(this.energy,amount)}
 }
 const mA=new Motion(src,source,sealed?.09:scoop?-.012:onset?-.09:-.085,scoop?21:14);
 const mB=sealed?null:new Motion(dst,bath,onset?-.080:-.048,onset?8.4:11.7);
 // Analytic studio strip reflections keep the water readable under a neutral
 // environment. Surface waves are optical perturbations about the volume plane.
 const outputChunk=T.ShaderChunk.colorspace_fragment?'colorspace_fragment':'encodings_fragment';
 function material(kind){
  const uniforms={clock:{value:0},energy:{value:0},impact:{value:new V()},mask:{value:0},inverseTool:{value:new T.Matrix4()},kind:{value:kind}};
  return track(new T.ShaderMaterial({
   uniforms,side:T.DoubleSide,transparent:true,depthWrite:false,depthTest:true,
   vertexShader:'attribute float edge; varying vec3 N,P,L; varying float rim; void main(){vec4 w=modelMatrix*vec4(position,1.0); P=w.xyz; L=position; N=mat3(modelMatrix)*normal; rim=edge; gl_Position=projectionMatrix*viewMatrix*w;}',
   fragmentShader:[
    'varying vec3 N,P,L; varying float rim; uniform float clock,energy,kind,mask; uniform vec3 impact; uniform mat4 inverseTool;',
    'void main(){',
    'if(mask>0.5){vec3 b=(inverseTool*vec4(L,1.0)).xyz;',
    'if(mask<1.5 && b.z<.0003 && length(vec3(b.xy/.03485,(b.z+.00075)/.02565))<1.0)discard;',
    'if(mask>1.5 && b.z<0.0 && b.z>-.145 && length(b.xy)<.00364)discard;}',
    'vec3 n=normalize(N), v=normalize(cameraPosition-P); if(dot(n,v)<0.)n=-n;',
    'float surf=step(.5,kind);vec3 d=L-impact;float r=length(d);',
    'float w=sin(342.*r-clock*18.0)*exp(-r*15.0);',
    'vec3 disturb=vec3(sin(P.x*114.+P.y*54.+clock*3.1),cos(P.y*123.+clock*2.8),sin(P.z*125.-P.x*78.-clock*4.3));',
    'n=normalize(n+disturb*(.006+energy*.054)*surf+energy*w*normalize(d+vec3(.00001))*.18*surf);',
    'float f=pow(1.-clamp(dot(n,v),0.,1.),4.0);vec3 q=reflect(-v,n);',
    'float strip=exp(-pow(abs(q.x+.28*q.z-.16)*15.,2.))*smoothstep(-.55,.42,q.y);',
    'float hair=exp(-pow(abs(q.y+.14*q.x-.52)*36.,2.));',
    'float key=pow(max(0.,dot(q,normalize(vec3(-.48,.83,.31)))),55.);',
    'float soft=smoothstep(-.85,.88,q.y);float sheen=strip*.95+hair*.46+key*1.05;',
    'float edgeLight=surf*smoothstep(.80,1.,rim)*.20;',
    'vec3 c=mix(vec3(.022,.205,.305),vec3(.28,.72,.85),soft*.60+surf*.22);',
    'c+=vec3(.011,.063,.069)*sin(P.x*90.+P.z*55.+P.y*32.+w*.8);',
    'c=mix(c,vec3(.70,.89,.98),f*.79)+vec3(.89,.97,1.)*(sheen+edgeLight);',
    'float a=min(.96,.32+.18*surf+.30*f+sheen*.34+edgeLight+.15*step(1.5,kind));',
    'gl_FragColor=vec4(c,a);',
    '#include <tonemapping_fragment>',
    '#include <'+outputChunk+'>',
    '}'].join('\n')
  }));
 }
 // Reusable non-indexed buffers for clipped walls, menisci and jet tubes.
 class Output{
  constructor(limit,kind,name,parent){
   this.geometry=track(new T.BufferGeometry());this.mat=material(kind);
   this.pos=new T.BufferAttribute(new Float32Array(limit*3),3);this.nor=new T.BufferAttribute(new Float32Array(limit*3),3);this.edge=new T.BufferAttribute(new Float32Array(limit),1);
   for(const [key,value] of [['position',this.pos],['normal',this.nor],['edge',this.edge]]){
    value.setUsage(T.DynamicDrawUsage);this.geometry.setAttribute(key,value);
   }
   this.object=new T.Mesh(this.geometry,this.mat);this.object.name=name;this.object.frustumCulled=false;this.object.renderOrder=kind+1;this.object.raycast=function(){};
   parent.add(this.object);this.count=0;
  }
  add(p,n,edge=0){const j=this.count++;this.pos.setXYZ(j,p.x,p.y,p.z);this.nor.setXYZ(j,n.x,n.y,n.z);this.edge.setX(j,edge)}
  tri(a,b,c,n){this.add(a,n);this.add(b,n);this.add(c,n)}
  flush(m,mask){
   if(this.count>this.pos.count)throw Error('Liquid geometry budget exceeded');
   this.object.visible=this.count>0;this.geometry.setDrawRange(0,this.count);
   for(const x of [this.pos,this.nor,this.edge]){if(x.updateRange){x.updateRange.offset=0;x.updateRange.count=this.count*x.itemSize}x.needsUpdate=true}
   const U=this.mat.uniforms;U.clock.value=time;U.energy.value=m?m.energy:1;
   if(m)U.impact.value.copy(m.impact);
   if(mask){U.mask.value=mask[0];U.inverseTool.value.copy(mask[1])}else U.mask.value=0;
   this.count=0;
  }
 }
 function maskFor(body,other,kind){if(!other)return null;
  const one=new V(1,1,1),a=new T.Matrix4().compose(other.position,other.quaternion,one).invert();
  return [kind,a.multiply(new T.Matrix4().compose(body.position,body.quaternion,one))];
 }
 class VolumeView{
  constructor(m,name){
   this.m=m;const c=m.shape;
   this.root=new T.Group();this.root.name='Water / '+name;frame.add(this.root);
   this.wall=new Output(c.f.length*2+600,0,name+' | volume',this.root);
   this.face=new Output(c.f.length+600,1,name+' | meniscus',this.root);
   this.nodes=c.xyz.map(()=>new V());this.cuts=new Map();
   // Smooth around and along the wall. The two end caps retain their planar normal.
   for(let i=0;i<c.f.length;i++)this.nodes[c.f[i]].add(c.cross[Math.floor(i/3)]);
   this.nodes.forEach(n=>n.normalize());
  }
  draw(volume,mask){
   const m=this.m,c=m.shape,b=m.body,h=c.offset,xyz=c.xyz,d=c.d,f=c.f,wall=this.wall,face=this.face;
   this.root.position.copy(b.position);this.root.quaternion.copy(b.quaternion);
   this.cuts.clear();const clips=[],segments=[];let ox=0,oy=0,oz=0,count=0;
   const cut=(a,b)=>{
    const key=Math.min(a,b)*xyz.length+Math.max(a,b);let p=this.cuts.get(key);
    if(!p){
     const t=(h-d[a])/(d[b]-d[a]);p={v:xyz[a].clone().lerp(xyz[b],t),n:this.nodes[a].clone().lerp(this.nodes[b],t).normalize()};
     this.cuts.set(key,p);ox+=p.v.x;oy+=p.v.y;oz+=p.v.z;count++;
    }
    return p;
   };
   const initialPool=(m===mB&&!scoop&&m.shape.normal.z>.997&&volume<(onset?160:31)*ml);
   if(volume>1e-12&&initialPool)this.wettingPatch(volume);
   else if(volume>1e-12){
    const endStart=f.length-6*(c.n-2);
    for(let j=0;j<f.length;j+=3){
     const a=f[j],b=f[j+1],v=f[j+2],za=d[a]<=h,zb=d[b]<=h,zv=d[v]<=h;
     if(!za&&!zb&&!zv)continue;
     const flat=j>=endStart?(a===0?negZ:Z):null;
     if(za&&zb&&zv){
      wall.add(xyz[a],flat||this.nodes[a]);wall.add(xyz[b],flat||this.nodes[b]);wall.add(xyz[v],flat||this.nodes[v]);continue;
     }
     clips.length=0;let first=null,last=null;
     for(let k=0;k<3;k++){
      const start=f[j+k],end=f[j+(k+1)%3],inside=d[start]<=h;
      if(inside)clips.push({v:xyz[start],n:flat||this.nodes[start]});
      if(inside!==(d[end]<=h)){
       const p=cut(start,end);clips.push(p);if(inside)first=p.v;else last=p.v;
      }
     }
     if(first&&last)segments.push(first,last);
     for(let i=2;i<clips.length;i++)for(const u of [clips[0],clips[i-1],clips[i]])wall.add(u.v,flat||u.n);
    }
    if(count>2){
     const center=new V(ox/count,oy/count,oz/count);
     for(let i=0;i<segments.length;i+=2){face.add(center,c.normal,0);face.add(segments[i+1],c.normal,1);face.add(segments[i],c.normal,1)}
    }
   }
   wall.flush(m,mask);face.flush(m,mask);
  }
  wettingPatch(volume){
   // Finite, rounded wetting front, constrained to the curved floor. The final
   // height follows from the polygon area, so the thin film retains its volume.
   const c=this.m.shape,wall=this.wall,face=this.face,n=64,base=c.profile[0],wx=base[1]*.001,wy=base[2]*.001;
   const R=Math.sqrt(volume/(PI*(onset?.00248:.00215))),s=clamp(R/(Math.min(wx,wy)*1.40));
   const center=this.m.impact.clone();center.x=clamp(center.x,-.70*wx,.70*wx)*(1-s)**2;center.y=clamp(center.y,-.70*wy,.70*wy)*(1-s)**2;center.z=base[0]*.001;
   const bounds=[],dirs=[];let area=0;
   for(let i=0;i<n;i++){
    const a=TAU*i/n,x=Math.cos(a),y=Math.sin(a);
    const w=wx-Math.abs(center.x),u=wy-Math.abs(center.y);
    const d=(Math.abs(x/w)**7+Math.abs(y/u)**7)**(-1/7);
    const wet=R*(1+(.075*Math.sin(3*a+.6)+.046*Math.cos(5*a-.9)+.024*Math.sin(8*a))*(1-s));
    const r=(wet**-10+d**-10)**(-.1);bounds.push(new V(x*r,y*r,0));dirs.push(new V(x,y,0));
   }
   for(let i=0;i<n;i++){const a=bounds[i],b=bounds[(i+1)%n];area+=.5*(a.x*b.y-a.y*b.x)}
   const H=volume/area,top=center.clone();top.z+=H;
   for(let i=0;i<n;i++){
    const j=(i+1)%n,x=bounds[i].clone().add(center),y=bounds[j].clone().add(center),a=x.clone(),b=y.clone();
    a.z+=H;b.z+=H;
    wall.tri(center,y,x,negZ);wall.tri(x,y,b,dirs[i]);wall.tri(x,b,a,dirs[i]);
    face.add(top,Z);face.add(a,Z,1);face.add(b,Z,1);
   }
  }
 }
 const negZ=new V(0,0,-1),va=new VolumeView(mA,sealed?'PET':scoop?'Ladle':'Reservoir'),vb=sealed?null:new VolumeView(mB,onset?'Basin':'Tray');
 // Each ballistic parcel owns the amount emitted over one substep. Adjacent
 // parcels are rendered as a single tube during continuous pouring.
 let emitAnchor=null,emitVelocity=null,emitRate=0,wet=false,submerged=0;
 function inside(x,y,z=0){
  const t=clamp((z-bath.profile[0][0]*.001)/(-bath.profile[0][0]*.001));
  const w=mix(onset?.124:.0826,onset?.1481:.094,t),h=mix(onset?.123:.0406,onset?.1471:.052,t),r=mix(onset?.011:.0166,onset?.0351:.028,t);
  return Math.hypot(Math.max(0,Math.abs(x)-w+r),Math.max(0,Math.abs(y)-h+r))<=r;
 }
 function emit(pos,v,volume,h,spill=false){
  if(volume<=1e-14)return;
  const rate=volume/h;
  if(!spill){emitAnchor=pos.clone();emitVelocity=v.clone();emitRate=rate}
  air+=volume;packets.push({p:pos.clone(),v:v.clone(),volume,rate,t:0,id:stepNo,spill,inside:false});
 }
 function escape(p,dv){
  lost+=dv;let mark=puddles.find(a=>(a.x-p.x)**2+(a.z-p.z)**2<.035**2);
  if(!mark&&puddles.length<14){mark={x:p.x,z:p.z,v:0};puddles.push(mark)}
  if(mark){const w=dv/(mark.v+dv);mark.x=mix(mark.x,p.x,w);mark.z=mix(mark.z,p.z,w);mark.v+=dv}
 }
 function advect(h){
  const qi=inv(dst),base=bath.profile[0][0]*.001;
  for(let i=packets.length-1;i>=0;i--){
   const a=packets[i],p=a.p,vel=a.v;
   const prev=p.clone().sub(dst.position).applyQuaternion(qi);
   p.addScaledVector(vel,h);p.y-=.5*g*h*h;vel.y-=g*h;a.t+=h;
   const node=p.clone().sub(dst.position).applyQuaternion(qi);
   if(!a.spill&&prev.z>=-.0002&&node.z<=0&&prev.z>node.z){
    const t=clamp(prev.z/(prev.z-node.z));a.inside=inside(mix(prev.x,node.x,t),mix(prev.y,node.y,t));
   }
   // An emitter may be below the receiving lip during a ladle return.
   if(!a.spill&&!a.inside&&a.t<=h*1.1&&prev.z<0&&prev.z>base&&inside(prev.x,prev.y,prev.z))a.inside=true;
   if(a.inside&&node.z>.0005)a.inside=false;
   if(a.inside&&(node.z<=base||node.dot(bath.normal)<=bath.offset||!inside(node.x,node.y,node.z))){
    B+=a.volume;air-=a.volume;mB.excite(p,clamp(.50+2e4*a.rate));packets.splice(i,1);
   }else if(p.y<=floorY+.0004||a.t>2){
    air-=a.volume;escape(p,a.volume);packets.splice(i,1);
   }
  }
 }
 function updateSource(h){
  const z=axis(src),angle=Math.acos(clamp(z.y,-1,1)),down=worldSide(z);
  emitAnchor=null;emitRate=0;stepNo++;
  let e=src.position.clone(),v=new V(),q=0;
  if(scoop){
   const rim=e.clone().addScaledVector(down,cfg.cup_radius_m),r=toLocal(dst,rim),center=toLocal(dst,e);
   const surface=bath.offset-r.dot(bath.normal);
   wet=B>1e-10&&surface>0&&inside(r.x,r.y,r.z)&&r.z>-.069&&Math.abs(center.x)<.094&&Math.abs(center.y)<.052;
   mode=wet?'immersion':'return';
   if(wet){
    const fill=source.capacity*clamp(surface/(.010+cfg.cup_radius_m*Math.sin(angle)));
    const dv=clamp((fill-A)*(1-Math.exp(-h/cfg.fill_time_s)),-A,B);
    A+=dv;B-=dv;if(Math.abs(dv)>1e-9)mB.excite(rim,.50);
   }else{
    const cap=source.volume(source.lipHeight);
    q=Math.max(0,A-cap)*(1-Math.exp(-h/cfg.drain_time_s))/h;
   }
   e.addScaledVector(down,cfg.cup_outer_radius_m).addScaledVector(z,.0014);
   v.copy(down).multiplyScalar(.265).addScaledVector(z,.105).addScaledVector(UP,-.08);
  }else{
   let next='outlet';
   if(onset){
    const lid=bodies.closure,flip=bodies.protector;
    const coupled=lid&&lid.position.distanceTo(src.position)<.012&&axis(lid).dot(z)>.83;
    const shut=coupled&&flip&&axis(lid).dot(axis(flip))>.86&&toWorld(lid,new V(0,0,.0246)).distanceTo(flip.position)<.017;
    next=coupled?(shut?'sealed':'nozzle'):'neck';
    if(coupled)e.copy(lid.position).addScaledVector(axis(lid),.0405);
    else e.addScaledVector(down,.016).addScaledVector(z,.0035);
   }else e.addScaledVector(z,.0025);
   if(mode!==next){jetRate=relaxedQ=0;head=0;mode=next}
   const spec=cfg.ports[mode],a0=spec.critical_angle_rad+spec.level_gain_rad*(1-A/total);
   const drive=spec.head_length_m*Math.sin(clamp(angle-a0,0,PI/2)),gain=1-Math.exp(-h/cfg.response_s);
   head=mix(head,drive,gain);
   const speed=Math.sqrt(2*g*Math.max(0,head));
   relaxedQ=mode==='sealed'?0:mix(relaxedQ,spec.Cd*PI*spec.radius_m**2*speed,gain);q=relaxedQ;
   v.copy(z).multiplyScalar(Math.min(spec.max_speed_mps,Math.max(.115,speed*.77))).addScaledVector(UP,-.045);
  }
  if(q<(cfg.min_flow_m3s||0))q=0;
  if(scoop&&A<1e-8&&!wet)q=A/h;
  q=clamp(q,0,A/h);jetRate=q;
  if(q>0){
   const dv=Math.min(A,q*h);A-=dv;
   v.addScaledVector(mA.vel.clone().clampLength(0,.65),.48);emit(e,v,dv,h);mA.energy=Math.max(.19,mA.energy);
  }
  // Transfer excess above the lowest wet rim, with a finite drain time.
  const capacity=bath.volume(bath.lipHeight);
  if(B>capacity+1e-11){
   const dv=(B-capacity)*(1-Math.exp(-h/.134));B-=dv;
   const p=toWorld(dst,bath.lip),away=worldSide(axis(dst));
   emit(p.addScaledVector(away,.003),away.multiplyScalar(.18).addScaledVector(UP,-.04),dv,h,true);
  }
 }
 function levels(){
  source.solve(A);submerged=0;
  if(!bath)return;
  bath.solve(B);
  if(scoop&&B>1e-11){
   const pt=toLocal(dst,src.position);
   if(pt.z<.028&&pt.z>-.069&&inside(pt.x,pt.y,pt.z)){
    // Estimate displaced volume in the immersed convex bowl. The ladle liquid
    // inventory was already removed from the bath by the exchange equation.
    const n=bodyAxis(src,mB.up),saved=source.normal.clone();source.setNormal(n);
    for(let j=0;j<2;j++){
     submerged=source.volume(bath.offset-bath.normal.dot(pt))*1.14;
     bath.solve(B+submerged);
    }
    source.setNormal(saved);
   }
  }
 }
 const stream=sealed?null:new Output(64000,2,'Water | free jets',frame),spilled=sealed?null:new Output(6400,1,'Water | escaped',frame);
 const droplet=sealed?null:new T.InstancedMesh(track(new T.SphereGeometry(1,10,7)),track(new T.MeshPhongMaterial({color:0x63bddc,shininess:115,specular:0xffffff,transparent:true,opacity:.78,depthWrite:false})),512);
 if(droplet){droplet.name='Water | drops';droplet.count=0;droplet.renderOrder=4;droplet.frustumCulled=false;droplet.raycast=function(){};frame.add(droplet)}
 function drawJets(){
  if(!stream)return;
  const list=[[],[]];dropCount=0;
  if(emitAnchor)list[0].push({p:emitAnchor,v:emitVelocity,rate:emitRate,id:stepNo+1,t:0});
  for(let i=packets.length-1;i>=0;i--)list[packets[i].spill?1:0].push(packets[i]);
  const drop=(a)=>{
   if(dropCount>=512||!a.volume)return;
   const r=clamp(Math.cbrt(a.volume*.75/PI),.00055,.005);
   droplet.setMatrixAt(dropCount++,new T.Matrix4().makeScale(r*.87,r*1.28,r*.87).setPosition(a.p));
  };
  const ringAt=(a,tangent,x)=>{
   const y=new V().crossVectors(tangent,x).normalize(),r=clamp(Math.sqrt(a.rate/(PI*Math.max(.09,a.v.length()))),.00047,.0135)*(1+.052*Math.sin(87*a.t+time*16));
   const arr=[];for(let j=0;j<10;j++){const ang=TAU*j/10,n=x.clone().multiplyScalar(Math.cos(ang)).addScaledVector(y,Math.sin(ang));arr.push({p:a.p.clone().addScaledVector(n,r),n})}return arr;
  };
  for(const line of list){
   let prev=null,oldRing=null,oldX=null;
   for(let i=0;i<line.length;i++){
    const a=line[i],b=line[i+1];
    const joinPrev=prev&&prev.id-a.id===1&&prev.p.distanceToSquared(a.p)<.0064;
    const joinNext=b&&a.id-b.id===1&&b.p.distanceToSquared(a.p)<.0064;
    if(!joinPrev&&!joinNext){drop(a);prev=null;oldRing=null;continue}
    const tangent=(joinNext?b:a).p.clone().sub((joinPrev?prev:a).p).normalize();
    if(tangent.lengthSq()<1e-9)tangent.copy(a.v).normalize();
    const x=joinPrev&&oldX?oldX.clone():Math.abs(tangent.x)<.8?new V(1,0,0):new V(0,0,1);
    x.addScaledVector(tangent,-tangent.dot(x)).normalize();
    const now=ringAt(a,tangent,x);
    if(joinPrev&&oldRing)for(let j=0;j<10;j++){
     const k=(j+1)%10;
     for(const pt of [oldRing[j],oldRing[k],now[k],oldRing[j],now[k],now[j]])stream.add(pt.p,pt.n);
    }
    if(!joinNext&&a.volume)drop(a);
    oldRing=now;prev=a;oldX=x;
   }
  }
  droplet.count=dropCount;droplet.instanceMatrix.needsUpdate=true;stream.flush();
  for(const a of puddles){
   const r=Math.min(.22,Math.sqrt(a.v/(PI*.0017))),C=new V(a.x,floorY+.00065,a.z);
   const point=j=>{const ang=j*TAU/42,d=r*(1+.11*Math.cos(3*ang)+.057*Math.sin(5*ang+.13)+.039*Math.sin(8*ang));return new V(C.x+Math.cos(ang)*d,C.y,C.z+Math.sin(ang)*d*.93)};
   for(let j=0;j<42;j++){spilled.add(C,UP);spilled.add(point(j+1),UP,1);spilled.add(point(j),UP,1)}
  }
  spilled.flush();
 }
 function draw(){
  levels();
  va.draw(A,onset&&bodies.tube?maskFor(src,bodies.tube,2):null);
  if(vb)vb.draw(B,scoop?maskFor(dst,src,1):null);
  drawJets();
 }
 function update(dt){
  if(disposed)return;
  if(!(dt>0)){mA.shape.setNormal(bodyAxis(src,mA.up));if(mB)mB.shape.setNormal(bodyAxis(dst,mB.up));draw();return}
  const elapsed=clamp(dt,1e-5,.15);time+=elapsed;mA.update(elapsed);
  if(!sealed){
   mB.update(elapsed);const n=Math.max(1,Math.ceil(elapsed*120)),h=elapsed/n;
   for(let i=0;i<n;i++){advect(h);updateSource(h)}
  }
  draw();
 }
 function reset(){
  A=sealed?total:cfg.source_initial_m3;B=total-A;lost=air=time=jetRate=relaxedQ=head=stepNo=0;
  mode=sealed?'sealed':scoop?'return':onset?'sealed':'outlet';wet=false;
  emitAnchor=null;emitVelocity=null;emitRate=0;packets.length=0;puddles.length=0;
  mA.reset();if(mB)mB.reset();draw();
 }
 function metrics(){
  const vol=x=>(Math.max(0,x)/ml).toFixed(1)+' mL';
  if(sealed)return [{label:'Estimated water',value:vol(A)},{label:'Fill estimate',value:(100*A/(cfg.capacity_m3||cfg.estimated_envelope_ml*ml||source.capacity)).toFixed(1)+'%'},{label:'Surface tilt',value:(Math.acos(clamp(mA.up.y,-1,1))*180/PI).toFixed(1)+' deg'}];
  return [{label:scoop?'Ladle estimate':'Source estimate',value:vol(A)},{label:scoop?'Tray estimate':'Caught estimate',value:vol(B)},lost>1e-8?{label:'Spilled estimate',value:vol(lost)}:{label:'Flow estimate',value:(jetRate/ml).toFixed(1)+' mL/s'}];
 }
 function inspect(){return {id,mode,source:A,receiver:B,airborne:air,escaped:lost,flow:jetRate,total,sourceCapacity:source.capacity,receiverCapacity:bath?bath.capacity:0,sourceNormal:mA.up.toArray(),sourceLevel:source.offset,receiverLevel:bath?bath.offset:null,activePackets:packets.length,immersed:wet,displacement:submerged,balance:A+B+air+lost-total}}
 function dispose(){if(disposed)return;disposed=true;group.remove(frame);resources.forEach(r=>r.dispose());packets.length=0;puddles.length=0}
 reset();
 return {update,reset,dispose,metrics,inspect};
}
host.makeLiquid=makeLiquid;
})(window);
