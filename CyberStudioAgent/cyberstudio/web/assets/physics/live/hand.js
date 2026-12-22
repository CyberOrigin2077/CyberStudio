/* CyberDex v1, right hand, with the thumb mounted as on the real hand. Grasp
   poses use the joint order and local axes of the Diag probe. grips.json holds
   joint-limited fits of the thumb pad against the index and middle pads.
   The interpolated wrist frame is driven by a grasp constraint, not a policy. */
window.loadDexHand = async function loadDexHand(scene, root) {
  const T=THREE, v=(...a)=>new T.Vector3(...a), q=()=>new T.Quaternion();
  const [head,buf,poses]=await Promise.all([fetch('/assets/physics/hand_right.json').then(r=>r.json()),
    fetch('/assets/physics/hand_right.bin').then(r=>r.arrayBuffer()),fetch(root+'grips.json').then(r=>r.json())]);
  // Match adjacent quaternion hemispheres before interpolating the wrist.
  for(let i=1;i<poses.length;i++){
    const a=poses[i-1].frame,b=poses[i].frame;
    if(a.slice(3,7).reduce((s,x,k)=>s+x*b[3+k],0)<0)for(let k=3;k<7;k++)b[k]*=-1;
  }
  const grip=new T.Group(),frame=new T.Group(),links=head.bodies.map(()=>new T.Group()),rest=[];
  grip.name='CyberDex v1'; scene.add(grip);grip.add(frame);frame.rotation.x=-Math.PI/2;
  function setQ(o,a,i=0){o.quaternion.set(a[i+1],a[i+2],a[i+3],a[i]).normalize();}
  head.bodies.forEach((b,i)=>{
    const link=links[i];link.name=b.name;
    (b.parent<0?frame:links[b.parent]).add(link);link.position.fromArray(b.pos);setQ(link,b.quat);rest.push(link.quaternion.clone());
  });
  const materials=[0x616974,0xa6aeb7].map(c=>new T.MeshStandardMaterial({
    color:new T.Color(c).convertSRGBToLinear(),metalness:.42,roughness:.43,envMapIntensity:.56}));
  const meshes=[];
  for(const m of head.meshes){
    const count=m.count*3,u=new Uint16Array(buf,m.offset,count),n=new Int8Array(buf,m.offset+count*2,count);
    const geo=new T.BufferGeometry();
    geo.setAttribute('position',new T.BufferAttribute(Float32Array.from(u,(x,i)=>m.origin[i%3]+x*m.scale),3));
    geo.setAttribute('normal',new T.BufferAttribute(Float32Array.from(n,x=>x/127),3));geo.computeBoundingBox();
    const mesh=new T.Mesh(geo,materials[+(m.color[0]>.8)]);mesh.castShadow=mesh.receiveShadow=true;
    links[m.body].add(mesh);meshes.push(mesh);
  }
  const rot=q(),axis=v();
  let syncGlove;
  function fk(f) {
    links[0].position.fromArray(f);setQ(links[0],f,3);
    head.bodies.forEach((b,i)=>{if(b.joint) links[i].quaternion.copy(rest[i]).multiply(rot.setFromAxisAngle(axis.fromArray(b.joint.axis),f[7+b.joint.q]));});
    grip.updateMatrixWorld(true);syncGlove?.();
  }
  fk(head.fk_check.frame);
  const error=Math.max(...head.fk_check.tips.map(t=>frame.worldToLocal(links[t.body].localToWorld(v(...t.pos))).distanceTo(v(...t.world))));
  if(error>.0005)throw Error('CyberDex fingertip calibration failed');
  document.body.dataset.fkErrorMm=(1000*error).toFixed(4);
  syncGlove=await window.mountGlove({grip,links,frame,head});
  document.body.dataset.hand='CyberDex';
  let close=0,last=null;
  const box=new T.Box3(),up=v(0,1,0);
  function move(target,held,dt,snap=false) {
    if(!target){grip.visible=false;last=null;return;}
    grip.visible=true;
    const goal=held?1-(target.open||0):0;
    close=snap?goal:close+Math.max(-dt*5.2,Math.min(dt*5.2,goal-close));
    if(target.open!==undefined && held && target.open>0)close=goal;
    const width=Math.min(.14,Math.max(.013,target.width+.037*(1-close)));
    let b=1;while(b<poses.length-1&&poses[b].width<width)b++;
    const a=poses[b-1],c=poses[b],s=(width-a.width)/(c.width-a.width);
    const lift=(target.open?.019:.046)*(1-close)**2;
    grip.quaternion.copy(target.quaternion);
    grip.position.copy(target.point).addScaledVector(axis.copy(up).applyQuaternion(grip.quaternion),lift);
    if(!held)grip.position.y+=.015*(1-close);
    fk(a.frame.map((x,i)=>x+(c.frame[i]-x)*s));
    // Resolve the lowest transformed link against the same bench used by the simulation.
    let low=0;
    for(const mesh of meshes){
      if(box.copy(mesh.geometry.boundingBox).applyMatrix4(mesh.matrixWorld).min.y>=low)continue;
      const a=mesh.geometry.attributes.position.array,e=mesh.matrixWorld.elements;
      for(let i=0;i<a.length;i+=3)low=Math.min(low,e[1]*a[i]+e[5]*a[i+1]+e[9]*a[i+2]+e[13]);
    }
    if(low<0)grip.position.y-=low;
    last=target;
  }
  return {move,grip,links, get closure(){return close;}, get target(){return last;}};
};
