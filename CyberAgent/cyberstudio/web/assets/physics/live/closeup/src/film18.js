// A thin floor film can be squeezed sideways by the bowl even after the last
// drop has landed. All coordinates below are metres in the tabletop frame.
const cache = new WeakMap();
const axes = Array.from({length:16}, (_,i) => [Math.cos(i*Math.PI/8),Math.sin(i*Math.PI/8)]);
const bottom = .000005, top = .00175, pressure = .009;
const smooth = v => {v = Math.max(0,Math.min(1,v)); return v*v*(3-2*v);};

function setup(mesh) {
  const g=mesh.geometry, p=g.attributes.position.array.slice(), f=g.index.array;
  const weights=new Float64Array(p.length/3), head=new Float64Array(weights.length);
  let edge=0;
  // Projected triangle area gives a linear volume weight for each height.
  // The displaced volume determines how far the wetting front travels.
  for(let j=0;j<f.length;j+=3){
    const a=f[j]*3,b=f[j+1]*3,c=f[j+2]*3;
    const area=Math.abs((p[b]-p[a])*(p[c+2]-p[a+2])-(p[c]-p[a])*(p[b+2]-p[a+2]));
    for(let k=0;k<3;k++){
      const u=3*f[j+k],v=3*f[j+(k+1)%3];
      weights[u/3]+=area*Math.abs(p[u+1]);
      edge=Math.max(edge,Math.hypot(p[u]-p[v],p[u+2]-p[v+2]));
    }
  }
  return {p,weights,head,edge,total:weights.reduce((a,b)=>a+b,0),extent:new Float64Array(axes.length),radius:0,elapsed:-1};
}

// Project the complete low triangles onto the table. The convex bound is
// conservative even where a sloping side passes between mesh vertices.
function footprint(bvh,m,dist) {
  dist.fill(-Infinity);
  const tri=bvh.tri;
  let low=Infinity;
  for(let i=0;i<tri.length;i+=9){
    let h=Infinity;
    for(let j=i;j<i+9;j+=3)h=Math.min(h,m[1]*tri[j]+m[5]*tri[j+1]+m[9]*tri[j+2]+m[13]);
    if(h>=pressure)continue;
    low=Math.min(low,h);
    for(let j=i;j<i+9;j+=3){
      const x=m[0]*tri[j]+m[4]*tri[j+1]+m[8]*tri[j+2]+m[12];
      const z=m[2]*tri[j]+m[6]*tri[j+1]+m[10]*tri[j+2]+m[14];
      for(let k=0;k<axes.length;k++)dist[k]=Math.max(dist[k],axes[k][0]*x+axes[k][1]*z);
    }
  }
  return low;
}
function outside(x,z,extent) {
  let gap=-Infinity;
  for(let k=0;k<axes.length;k++)gap=Math.max(gap,axes[k][0]*x+axes[k][1]*z-extent[k]);
  return gap;
}

export function resetFilm(stream){
  const state=cache.get(stream);
  if(!state)return;
  state.radius=state.spreadTo=state.amount=0;state.elapsed=-1;
}

export function guardFilm(stream,play) {
  const {pool,ripple,deposited,elapsed}=stream;
  if(!pool.visible||!(deposited>0)||play.item.spec.key!=='kitchen-waterbowl16')return false;
  if(!cache.has(stream))cache.set(stream,setup(pool));
  const state=cache.get(stream), {p,weights,head,total,edge,extent}=state;
  if(elapsed<state.elapsed||deposited<state.amount)state.radius=state.spreadTo=0;
  const dt=Math.min(.05,Math.max(0,elapsed-state.elapsed));
  state.elapsed=elapsed;state.amount=deposited;
  const low=footprint(play.item.bvh,play.world.elements,extent);
  const need=Math.sqrt(deposited*1e-6/(Math.PI*.0026)), x=pool.position.x,z=pool.position.z;
  // Start displacement as the vessel approaches, before the support bottoms
  // out. The thin residual layer fits below the rigid floor clearance.
  const squeeze=.009+.991*smooth((low-.00004)/(pressure-.00004));
  const cap=Math.max(.001,Math.min(squeeze,(low-.000012-bottom)/(top-bottom),1));
  const ratio=r=>{
    let volume=0;
    const pad=edge*r*1.09+.00015;
    for(let j=0;j<head.length;j++){
      const d=outside(x+1.09*r*p[3*j],z+.92*r*p[3*j+2],extent);
      // The extra edge length protects triangle interiors as well as vertices.
      head[j]=cap+(1-cap)*smooth((d-pad)/.006);
      volume+=weights[j]*head[j];
    }
    return volume/total*r*r;
  };
  let r=Math.max(need,state.spreadTo||0), target=need*need;
  const near=low<pressure && outside(x,z,extent)<1.6*r+.006;
  if(near && ratio(r)<target*.99999){
    let lo=r,hi=r;
    while(ratio(hi)<target)hi*=1.35;
    for(let j=0;j<11;j++){
      const mid=(lo+hi)*.5;
      if(ratio(mid)<target)lo=mid;else hi=mid;
    }
    r=hi;
  }
  // An impact can displace the entire pool in one frame. Keep its inventory
  // in stream.deposited while the displaced water travels to the perimeter.
  // Cap the rendered front speed, never the accumulated volume or discharge.
  state.spreadTo=r;
  r=Math.min(r,Math.max(need,state.radius+.34*dt));
  const spreading=r<state.spreadTo-1e-7;
  state.radius=r;
  const weight=near?ratio(r):r*r, height=Math.min(1,target/weight);
  const g=pool.geometry,pos=g.attributes.position;
  let changed=false;
  for(let j=0;j<head.length;j++){
    const y=bottom+(.0009+.00085*p[j*3+1]-bottom)*height*(near?head[j]:1);
    const local=(y-pool.position.y)/pool.scale.y;
    if(Math.abs(pos.getY(j)-local)>1e-6){pos.setY(j,local);changed=true;}
  }
  if(changed){pos.needsUpdate=true;g.computeVertexNormals();}
  pool.scale.x=1.09*r;pool.scale.z=.92*r;
  if(ripple.visible){
    // Fade the optical ring when its footprint reaches the solid.
    const hit=Math.hypot(ripple.position.x-x,ripple.position.z-z);
    const room=.835*r-hit;
    if(room<.001)ripple.visible=false;
    else ripple.scale.setScalar(Math.min(room,ripple.scale.x));
    const gap=outside(ripple.position.x,ripple.position.z,extent)-ripple.scale.x*1.02;
    const opacity=smooth(gap/.006);
    ripple.material.opacity*=opacity;
    if(opacity===0)ripple.visible=false;
  }
  return changed||spreading;
}
