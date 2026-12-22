/* CyberStudio bench dynamics. SI, +Y up. Real MuJoCo WASM, with the
   captured hand motion replaced by independent kinematic targets. */
(function(){
'use strict';
const route=new URL('.',document.currentScript?.src || new URL('/assets/physics/live/',location.href));
const path=file=>new URL(file,route).href;
let modulePromise;
function engine(){
  return modulePromise ||= import(path('vendor/mujoco.js')).then(m=>m.default());
}
const H=.002;
const xmlVec=a=>a.join(' ');
const qarr=q=>[q.w,q.x,q.y,q.z];
const pose=b=>({p:b.position.clone(),q:b.quaternion.clone().normalize()});
function localPose(a,b){
  const inv=a.q.clone().invert();
  return {p:b.p.clone().sub(a.p).applyQuaternion(inv),q:inv.multiply(b.q).normalize()};
}
function combine(a,l){
  return {p:l.p.clone().applyQuaternion(a.q).add(a.p),q:a.q.clone().multiply(l.q).normalize()};
}
function inversePose(a){
  const q=a.q.clone().invert();
  return {p:a.p.clone().negate().applyQuaternion(q),q};
}
function setBody(body,a){body.position.copy(a.p);body.quaternion.copy(a.q);}
function vecIn(a,i,v){a[i]=v.x;a[i+1]=v.y;a[i+2]=v.z;}
function quatIn(a,i,q){a[i]=q.w;a[i+1]=q.x;a[i+2]=q.y;a[i+3]=q.z;}
function putPose(qpos,i,a){vecIn(qpos,i,a.p);quatIn(qpos,i+3,a.q);}
function readPose(qpos,i,b){
  b.position.fromArray(qpos,i); b.quaternion.set(qpos[i+4],qpos[i+5],qpos[i+6],qpos[i+3]).normalize();
}
function limit(v,i,bound){
  const len=Math.hypot(v[i],v[i+1],v[i+2]);
  if(len>bound){const f=bound/len;v[i]*=f;v[i+1]*=f;v[i+2]*=f;}
}
window.makeRigid=async function makeRigid({id,group,bodies,model,root}){
  const [mj,source]=await Promise.all([engine(),fetch(path('data/'+encodeURIComponent(id)+'.mj.json')).then(r=>{
    if(!r.ok)throw Error('Missing collision model for '+id);
    return r.json();
  })]);
  const names=Object.keys(source.bodies).filter(n=>bodies[n]);
  if(!names.length)throw Error('The scene has no matching physical bodies');
  let m,d,roots=[],tree=[],time=0,carry=0,disposed=false,dirty=true,changedMass=false,stabilizations=0;
  const initial={},links={},targets=new Map(),mass={},index={};
  const known=n=>Object.prototype.hasOwnProperty.call(initial,n);
  for(const n of names){initial[n]=pose(bodies[n]);mass[n]=source.bodies[n].mass;}

  // Only pointer or slider drags enable this. Keep a separate collision state:
  // testing a rejected target must never inject velocities into the real solve.
  let guarded=false,probe=null,blocked=false,checks=0,stops=0;
  const radius={};
  for(const o of model.objects){
    const lo=o.bounds[0],hi=o.bounds[1];
    radius[o.id]=Math.hypot(...lo.map((v,i)=>Math.max(Math.abs(v),Math.abs(hi[i]))));
  }
  function setGuard(on){
    on=!!on;
    if(disposed||guarded===on)return;
    // On release discard any unreachable part of the last drag. A subsequent
    // release() may run before or after this call without committing that pose.
    if(!on)for(const n of targets.keys())targets.set(n,pose(bodies[n]));
    guarded=on;blocked=false;
  }
  function guardedMove(held,dt){
    blocked=false;
    if(!guarded||!held.size)return held;
    let travel=0;
    const plans=[],out=new Map(),active=new Set();
    for(const r of roots){
      const goal=held.get(r.name);if(!goal)continue;
      const start=pose(bodies[r.name]),next=pose(bodies[r.name]);
      const radiusBound=tree.reduce((a,b)=>b.root===r.name?
        Math.max(a,bodies[b.name].position.distanceTo(start.p)+radius[b.name]):a,0);
      travel=Math.max(travel,start.p.distanceTo(goal.p)+radiusBound*start.q.angleTo(goal.q));
      plans.push({r,start,next,goal});out.set(r.name,next);active.add(index[r.name]);
    }
    if(travel<1e-9)return out;
    const maxPath=Math.min(.036,1.65*Math.max(H,dt||0));
    const fraction=Math.min(1,maxPath/travel);
    const count=Math.max(1,Math.ceil(fraction*travel/.00075));
    if(!probe)probe=new mj.MjData(m);
    probe.qpos.set(d.qpos);
    const geomBody=m.geom_bodyid,weld=m.body_weldid;
    function at(t){
      for(const a of plans){
        const {r,start,goal,next}=a;
        next.p.copy(start.p).lerp(goal.p,t);
        next.q.copy(start.q).slerp(goal.q,t);
        putPose(probe.qpos,r.pos,next);
      }
    }
    let normalX=0,normalZ=0;
    function depth(){
      mj.mj_fwdPosition(m,probe);checks++;
      let worst=0;
      if(!probe.ncon)return worst;
      const cs=probe.contact;
      try{
        for(let i=0;i<probe.ncon;i++){
          const c=cs.get(i),a=weld[geomBody[c.geom1]],b=weld[geomBody[c.geom2]];
          if(a!==b&&(active.has(a)||active.has(b))){
            const allowed=(a===0||b===0) ? .000085 : -.00065;
            if(-c.dist-allowed>worst){
              worst=-c.dist-allowed;
              const sign=active.has(a)?-1:1;
              normalX=sign*c.frame[0];normalZ=sign*c.frame[2];
            }
          }
          c.delete();
        }
      }finally{cs.delete();}
      return worst;
    }
    let safe=0;
    // A previously resting contact may already compress the solver's skin.
    // Motions may relieve that pressure, never deepen it.
    const margin=m.geom_margin,types=m.geom_contype;
    // Probe slightly outside the wall pieces to cover the visual bevels.
    // The live model keeps its original zero contact margins during stepping.
    const keep=margin.slice();
    try{
      for(let j=0;j<types.length;j++)if(types[j]===2)margin[j]=.0008;
      let previous=depth();
      for(let i=1;i<=count;i++){
        const t=fraction*i/count;
        at(t);
        const overlap=depth();
        if(overlap>previous+1e-9){
          blocked=true;stops++;
          let hi=t;
          for(let j=0;j<5;j++){
            const mid=(safe+hi)*.5;at(mid);
            if(depth()>previous+1e-9)hi=mid;else safe=mid;
          }
          at(safe);
          // A diagonal drag can still rise along a wall. For a flared rim,
          // direct the remaining travel along its outward tangent.
          if(plans.length===1&&plans[0].goal.p.y>plans[0].start.p.y+.00005){
            const {goal,next}=plans[0],p=next.p;
            let left=Math.min(maxPath-safe*travel,goal.p.y-p.y);
            previous=depth();
            for(let j=0;j<56&&left>1e-7;j++){
              const anchor=p.clone(),step=Math.min(left,.00065,goal.p.y-p.y);
              if(step<1e-7)break;
              p.y+=step;putPose(probe.qpos,plans[0].r.pos,next);
              let distance=depth();
              if(distance>previous+1e-9){
                const h=Math.hypot(normalX,normalZ);
                if(h<.15||left<.0001){p.copy(anchor);break;}
                const slope=Math.sqrt(Math.max(0,1-h*h))/h+.15;
                p.copy(anchor).addScaledVector(new THREE.Vector3(normalX*slope/h,1,normalZ*slope/h).normalize(),step);
                putPose(probe.qpos,plans[0].r.pos,next);distance=depth();
                if(distance>previous+1e-9){p.copy(anchor);break;}
              }
              previous=distance;left-=step;
            }
          }
          break;
        }
        safe=t;previous=overlap;
      }
    }finally{m.geom_margin.set(keep);}
    return out;
  }
  function setMount(parent,child,on=true){
    if(disposed || !known(parent)||!known(child)||child===parent)return false;
    if(!on){
      if(links[child]?.parent===parent){delete links[child];dirty=true;}
      return true;
    }
    for(let a=parent;a;a=links[a]?.parent)if(a===child)return false;
    if(links[child]?.parent===parent)return true;
    const a=targets.get(parent)||pose(bodies[parent]),b=targets.get(child)||pose(bodies[child]);
    links[child]={parent,local:localPose(a,b)};dirty=true;
    return true;
  }
  function setMass(name,kg){
    if(disposed||!known(name)||!Number.isFinite(kg)||kg<=0)return false;
    if(Math.abs(kg-mass[name])>1e-8){mass[name]=kg;changedMass=true;}
    return true;
  }
  function setTarget(n,p,q){
    if(disposed||!known(n)||!p||!q||!Number.isFinite(p.x+p.y+p.z+q.x+q.y+q.z+q.w))return false;
    let a=targets.get(n);
    if(!a){a={p:p.clone(),q:q.clone()};targets.set(n,a);}
    a.p.copy(p);a.q.copy(q).normalize();
    if(!guarded)setBody(bodies[n],a);
    return true;
  }
  function release(n){
    if(!targets.has(n))return false;
    // Commit the latest pose even if the pointer was released before a paint.
    if(!guarded&&!dirty&&d){
      const r=roots.find(x=>x.name===n);
      if(r){putPose(d.qpos,r.pos,targets.get(n));d.qvel.fill(0,r.vel,r.vel+6);}
    }
    targets.delete(n);return true;
  }
  function destroyModel(){
    if(probe){probe.delete();probe=null;}
    if(d){d.delete();d=null;}
    if(m){m.delete();m=null;}
  }
  function compile(){
    const velocity={};
    if(d)for(const r of roots)velocity[r.name]=d.qvel.slice(r.vel,r.vel+6);
    const order=[],newRoots=[],nodes=[];
    function body(n,local,rootName){
      const s=source.bodies[n],p=local||pose(bodies[n]);
      order.push(n);nodes.push({name:n,root:rootName,parent:links[n]?.parent});
      if(!local)newRoots.push({name:n,pos:newRoots.length*7,vel:newRoots.length*6});
      const f=mass[n]/s.mass;
      return '<body name="'+n+'" pos="'+xmlVec(p.p.toArray())+'" quat="'+xmlVec(qarr(p.q))+'">'+
        (local?'':'<freejoint/>')+
        '<inertial pos="'+xmlVec(s.com)+'" quat="'+xmlVec(s.quat)+'" mass="'+mass[n]+'" diaginertia="'+xmlVec(s.inertia.map(v=>v*f))+'"/>'+
        s.geom.replaceAll('<geom ','<geom friction="'+s.friction+'" ')+
        names.filter(c=>links[c]?.parent===n).map(c=>body(c,links[c].local,rootName)).join('')+'</body>';
    }
    const xml='<mujoco model="workbench"><compiler usethread="false" angle="radian" inertiafromgeom="false" fusestatic="false" alignfree="false"/>'+
      '<option gravity="0 -9.81 0" timestep="'+H+'" iterations="16" tolerance="1e-8" solver="Newton" integrator="implicitfast" cone="elliptic" impratio="3"/>'+
      '<size memory="8M"/><default><geom contype="2" conaffinity="2" condim="4" solref=".005 1" solimp=".95 .995 .0006" priority="1"/></default>'+
      '<asset>'+source.assets+'</asset><worldbody>'+
      '<geom name="bench" type="plane" zaxis="0 1 0" size="0 0 .04" priority="0" friction="'+source.floor+'" contype="1" conaffinity="0"/>'+
      names.filter(n=>!links[n]).map(n=>body(n,null,n)).join('')+'</worldbody></mujoco>';
    // A mounted part becomes a fixed child in the rigid tree. Internal contacts
    // are excluded by MuJoCo itself, without a stiff weld fighting the contact.
    const next=mj.MjModel.from_xml_string(xml);
    let state;
    try{state=new mj.MjData(next);}catch(e){next.delete();throw e;}
    destroyModel();m=next;d=state;tree=nodes;roots=newRoots;
    order.forEach((n,i)=>index[n]=i+1);
    for(const r of roots)if(velocity[r.name]&&!targets.has(r.name))d.qvel.set(velocity[r.name],r.vel);
    d.time=time;mj.mj_forward(m,d);
    dirty=false;changedMass=false;
  }
  function refreshMass(){
    const state=d.qpos.slice(),vel=d.qvel.slice();
    for(const n of names){
      const s=source.bodies[n],i=index[n],ratio=mass[n]/s.mass;
      m.body_mass[i]=mass[n];
      for(let j=0;j<3;j++)m.body_inertia[3*i+j]=s.inertia[j]*ratio;
    }
    mj.mj_setConst(m,d);
    d.qpos.set(state);d.qvel.set(vel);d.time=time;d.qacc_warmstart.fill(0);
    mj.mj_forward(m,d);changedMass=false;
  }
  function commands(){
    const result=new Map();
    for(const r of roots){if(targets.has(r.name))result.set(r.name,targets.get(r.name));}
    for(const a of tree){
      if(!a.parent)continue;
      const x=targets.get(a.name),y=targets.get(a.parent);
      if(!guarded&&x&&y){
        const loc=localPose(y,x),i=index[a.name];
        if(loc.p.distanceToSquared(links[a.name].local.p)>1e-16 || 1-Math.abs(loc.q.dot(links[a.name].local.q))>1e-12){
          links[a.name].local=loc;
          vecIn(m.body_pos,3*i,loc.p);quatIn(m.body_quat,4*i,loc.q);
        }
      }
      if(!x||result.has(a.root))continue;
      let z=x;
      for(let n=a.name;links[n];n=links[n].parent)z=combine(z,inversePose(links[n].local));
      result.set(a.root,z);
    }
    return result;
  }
  function sync(held){
    const q=d.qpos,v=d.qvel;
    for(const r of roots){
      const t=held.get(r.name);
      if(t){putPose(q,r.pos,t);v.fill(0,r.vel,r.vel+6);}
      else{
        const p=r.pos;
        if(!Number.isFinite(q[p]+q[p+1]+q[p+2]+q[p+3]+q[p+4]+q[p+5]+q[p+6])||q[p+1]<-1.0){
          putPose(q,p,initial[r.name]);v.fill(0,r.vel,r.vel+6);stabilizations++;
        }
        // Limit impulses caused by externally teleporting a grab through a neighbour.
        limit(v,r.vel,3.5);limit(v,r.vel+3,38);
      }
    }
  }
  function update(dt=0){
    if(disposed)return;
    if(dirty)compile();
    if(changedMass)refreshMass();
    const held=guardedMove(commands(),dt);
    carry+=Number.isFinite(dt)?Math.min(.05,Math.max(dt,0)):0;
    sync(held);
    const steps=Math.floor((carry+1e-10)/H);
    for(let j=0;j<steps;j++){
      mj.mj_step(m,d);sync(held);
    }
    carry-=steps*H;time=d.time;
    for(const r of roots)readPose(d.qpos,r.pos,bodies[r.name]);
    for(const a of tree)if(a.parent){
      const u=(!guarded&&targets.get(a.name))||combine(pose(bodies[a.parent]),links[a.name].local);
      setBody(bodies[a.name],u);
    }
  }
  function reset(){
    if(disposed)return;
    guarded=false;blocked=false;checks=0;stops=0;
    time=0;carry=0;stabilizations=0;targets.clear();
    for(const n of names){
      delete links[n];setBody(bodies[n],initial[n]);mass[n]=source.bodies[n].mass;
    }
    if(id==='key')for(const n of names)if(n!=='wire_ring')setMount('wire_ring',n,true);
    if(d)d.qvel.fill(0);
    dirty=true;update(0);
  }
  function dispose(){if(!disposed){disposed=true;targets.clear();destroyModel();}}
  reset();
  return {update,reset,dispose,setTarget,release,setMass,setMount,setGuard,
    get diagnostics(){return {simTime:time,guarded,blocked,guardChecks:checks,guardStops:stops,contacts:d?.ncon??0,assemblies:roots.length,stabilizations,step:H,engine:'MuJoCo WASM'};}};
};
})();
