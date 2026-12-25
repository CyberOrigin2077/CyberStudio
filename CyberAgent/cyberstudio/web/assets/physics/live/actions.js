/* Tabletop arrangements and guide trajectories. The guide drives a wrist target.
   Released parts are integrated by MuJoCo. All distances are in metres. */
window.DexTasks=(()=>{
  const T=THREE, V=(...a)=>new T.Vector3(...a), Q=()=>new T.Quaternion();
  const X=V(1,0,0),Y=V(0,1,0),Z=V(0,0,1),pi=Math.PI;
  const rot=(a,r)=>Q().setFromAxisAngle(a,r),tilt=r=>rot(Z,-r*pi/180);
  const up=rot(X,-pi/2),pet=rot(X,pi/2);
  const clamp=(a,l=0,h=1)=>Math.min(h,Math.max(l,a));
  // Title, name in the list, object the hand takes first, button, height of the view, title of the reference clip.
  const scenes={
    pour:['Water transfer','Dispenser','dispenser','Pour water',.49,'Water pouring'],
    scoop:['Scoop & return','Ladle','ladle','Scoop water',.51,'Water scooping'],
    onset:['Flow onset','Flask','flask','Open and pour',.62,'Pour onset'],
    bottle:['Bottle opening','Water bottle','bottle','Twist cap',.4,'Bottle cap twisting'],
    bread:['Bread folding','Bread','bread','Fold bread',.32,'Bread compression'],
    eggplant:['Eggplant slicing','Eggplant','eggplant','Slice',.43,'Eggplant slicing'],
    box:['Lid removal','Lunch box','lid','Open box',.415,'Lunch box opening'],
    spatula:['Spatula lift','Spatula','spatula','Lift box',.6,'Spatula lift'],
    plate:['Plate sliding','Plate','plate','Slide plate',.365,'Plate sliding'],
    key:['Key pickup','Keys','wire_ring','Pick up keys',.255,'Key selection'],
  };
  const names={container:'Lunch box',tray:'Water tray',dispenser:'Water dispenser',basin:'Wash basin',wire_ring:'Key ring',blade_a:'Key A',blade_b:'Key B',blade_c:'Key C',protector:'Flip cover',tube:'Straw',closure:'Flask lid',cap:'Bottle cap',bottle:'Water bottle'};
  const label=n=>names[n]||n.replace(/^./,a=>a.toUpperCase());
  const trans=(p,q,local)=>local.clone().applyQuaternion(q).add(p);
  function minY(o,q) {
    const m=new T.Matrix4().makeRotationFromQuaternion(q).elements;
    let low=Infinity;
    for(const child of o.children){
      const a=child.geometry?.attributes.position?.array;if(!a)continue;
      for(let j=0;j<a.length;j+=3)low=Math.min(low,m[1]*a[j]+m[5]*a[j+1]+m[9]*a[j+2]);
    }
    return low;
  }
  function arrange(id,b,model){
    function place(n,x,z,q=up,y=null){
      const o=b[n];o.quaternion.copy(q);o.position.set(x,y??.00035-minY(o,q),z);
    }
    if(id==='key'){
      const items=model.objects;
      const base=items.find(o=>o.id==='wire_ring');
      const toQ=o=>Q().setFromRotationMatrix(new T.Matrix4().set(...o.rotation.slice(0,3),0,...o.rotation.slice(3,6),0,...o.rotation.slice(6),0,0,0,0,1)).normalize();
      const fix=up.clone().multiply(toQ(base).invert());let low=1;
      for(const item of items){
        const o=b[item.id];o.quaternion.copy(fix).multiply(toQ(item));
        o.position.fromArray(item.position).sub(V(...base.position)).applyQuaternion(fix);
        low=Math.min(low,minY(o,o.quaternion)+o.position.y);
      }
      for(const o of Object.values(b))o.position.y+=.0003-low;
    }else if(id==='bottle'){
      place('bottle',0,0,pet);place('cap',0,0,pet,b.bottle.position.y+.00045);
    }else if(id==='box'||id==='spatula'){
      const x=id==='box'?0:-.115;
      place('container',x,0);place('lid',x,0,up,b.container.position.y+.00032);
      if(b.spatula)place('spatula',.043,0);
    }else if(id==='pour'){
      place('tray',.059,0);place('dispenser',-.118,0,rot(Y,pi).multiply(up));
    }else if(id==='scoop'){
      place('tray',-.065,0);place('ladle',.086,.006);
    }else if(id==='onset'){
      place('basin',.082,0);place('flask',-.161,0);
      for(const n of ['closure','tube','protector'])place(n,-.161,0,up,b.flask.position.y+(n==='protector'?.02512:.00052));
    }else place('plate',0,0);
  }
  function assembly(lab) {
    lab.mounts={};
    if(lab.soft)return;
    for(const [a,c] of [['container','lid'],['flask','closure'],['closure','tube'],['closure','protector'],['bottle','cap'],['wire_ring','blade_a'],['wire_ring','blade_b'],['wire_ring','blade_c']]){
      if(!lab.bodies[a])continue;
      lab.rigid.setMount(a,c,true);lab.mounts[c]=a;
    }
    lab.rigid.update(0);
  }
  function detach(lab,n){
    const a=lab.mounts[n];if(a){lab.rigid.setMount(a,n,false);delete lab.mounts[n];}
  }
  function grip(lab,n) {
    const tool=lab.soft?.toolGrip;if(tool)return tool;
    if(lab.id==='key')n='wire_ring';
    if(n==='tube'||n==='protector')n='closure';
    const o=lab.bodies[n];if(!o)return null;
    const g=(w,p=V(),q=Q())=>({point:trans(o.position,o.quaternion,p),quaternion:o.quaternion.clone().multiply(q),width:w});
    const top=(w,x,y,z,extra=Q())=>g(w,V(x,y,z),up.clone().invert().multiply(extra));
    if(n==='bread')return g(.113,V(0,.0005,0));
    if(lab.id==='eggplant'){
      // The curved centreline moves along local Z as transverse slices come off.
      // Measure the current grasp section from its deformed material rings.
      let lo=Infinity,hi=-Infinity;
      for(const section of o.children){
        const mesh=section.children[0],geo=mesh?.geometry;
        if(!geo?.boundingBox)continue;
        const x=section.position.x+mesh.position.x,b=geo.boundingBox;
        if(b.min.x+x>.003||b.max.x+x<-.003)continue;
        const a=geo.attributes.position.array;
        for(let j=0;j<a.length;j+=3)if(Math.abs(a[j]+x)<.003){
          const z=a[j+2]+section.position.z+mesh.position.z;
          lo=Math.min(lo,z);hi=Math.max(hi,z);
        }
      }
      return g(.058,V(0,.002,lo<=hi?(lo+hi)/2:0));
    }
    if(n==='wire_ring')return top(.013,.004343,-.005657,.007,rot(Y,pi/4));
    if(n==='bottle')return g(.061,V(0,0,.074),pet.clone().invert().multiply(rot(Z,pi/2)));
    if(n==='cap'){
      const grasp=g(.032,V(0,0,-.001),pet.clone().invert());
      // Regrasp between partial turns to keep the wrist within a natural arc.
      grasp.quaternion.copy(lab.bodies.bottle.quaternion).multiply(pet.clone().invert()).multiply(rot(Y,lab.wristYaw||0));
      grasp.open=lab.regrasp||0;return grasp;
    }
    if(n==='flask')return top(.068,0,0,-.043,rot(Z,pi/2));
    if(n==='dispenser')return top(.058,.018,.0005,-.069,rot(Z,-pi/2));
    if(n==='closure')return top(.067,0,0,.018);
    if(n==='spatula')return top(.026,.229,0,.117,rot(Z,.47));
    if(n==='ladle')return top(.022,.183,0,.112,rot(Z,.73));
    if(n==='plate')return top(.013,0,-.086,-.004);
    if(n==='basin')return top(.014,0,-.147,-.013);
    if(n==='tray')return top(.014,0,-.052,-.011);
    if(n==='container')return top(.122,0,0,-.016);
    if(n==='lid')return lab.id==='box'?top(.123,0,0,-.013):top(.122,0,0,-.002);
    return g(.035);
  }
  // A held assembly uses a common rigid transform, including the cap and straw.
  function hold(lab,name){
    if(lab.held)release(lab);
    const b=lab.bodies;
    if(lab.soft){
      const p=b[name].position.clone();if(!lab.soft.grab(name,p))return false;
      lab.held={name,start:p.clone(),target:p,q:Q(),startQ:Q(),time:0};return true;
    }
    if(['protector','tube'].includes(name))name='closure';
    if(['lid','closure'].includes(name))detach(lab,name);
    while(lab.mounts[name])name=lab.mounts[name];
    const o=b[name],p=o.position.clone(),q=o.quaternion.clone(),inv=q.clone().invert(),members=[];
    for(const [n,item] of Object.entries(b)){
      let k=n;while(lab.mounts[k])k=lab.mounts[k];if(k!==name)continue;
      members.push({n,offset:item.position.clone().sub(p).applyQuaternion(inv),rot:inv.clone().multiply(item.quaternion)});
    }
    lab.held={name,start:p.clone(),target:p,q,startQ:q.clone(),members,time:0};
    move(lab,p,q);return true;
  }
  function move(lab,p,q){
    const h=lab.held;if(!h)return;
    h.target.copy(p);h.q.copy(q);
    if(lab.soft){lab.soft.move(p);return;}
    const poses=h.members.map(m=>({n:m.n,p:trans(p,q,m.offset),q:q.clone().multiply(m.rot)}));
    const gap=Math.min(...poses.map(x=>x.p.y+minY(lab.bodies[x.n],x.q)));
    for(const x of poses){x.p.y+=Math.max(0,.00012-gap);lab.rigid.setTarget(x.n,x.p,x.q);}
  }
  function release(lab){
    if(lab.soft)lab.soft.release();
    else for(const n in lab.bodies)lab.rigid.release(n);
    lab.held=null;
  }
  function guide(lab,time){
    const {id,bodies:b,held:h}=lab;if(!h)return true;
    const easeAngle=a=>{const u=clamp((a-47)/49);return u*u*(3-2*u);};
    const ease=(a,z)=>{const f=clamp((time-a)/(z-a));return f*f*(3-2*f);};
    const p=h.start.clone(),q=h.startQ.clone();
    if(id==='bottle'){
      const u=clamp((time-.41)/1.24,0,3),k=Math.min(2,Math.floor(u)),r=u-k;
      const smooth=x=>{x=clamp(x);return x*x*(3-2*x);};
      const spin=smooth(r/.65),back=smooth((r-.73)/.19);
      const f=(k+spin)/3,a=2*pi*f;
      lab.wristYaw=2*pi/3*(spin-back)-.75;
      lab.regrasp=smooth((r-.65)/.09)*(1-smooth((r-.91)/.09));
      lab.rigid.setTarget('bottle',p,q);
      lab.rigid.setTarget('cap',trans(p,q,V(0,0,-.00045-.004*f)),q.clone().multiply(rot(Z,-a)));
      lab.twist=360*f;return time>4.15;
    }
    if(id==='onset'&&h.name==='closure'){
      p.y+=.166*ease(.32,1.12)-.320*ease(1.86,2.67);
      q.premultiply(tilt(90*ease(1.2,2.01)));
      p.z-=.165*ease(1.12,1.91);p.x-=.016*ease(1.12,1.91);
      move(lab,p,q);if(time>=2.7){
        release(lab);hold(lab,'flask');lab.active='flask';lab.auto=-.44;
      }return false;
    }
    if(id==='pour'||id==='onset'){
      const dest=b.tray||b.basin,delay=id==='onset'?1.3:0;
      const lift=ease(.28,1.06)-ease(4.9+delay,5.67+delay);
      const align=ease(.95,1.78)-ease(4.05+delay,4.91+delay);
      const angle=(id==='onset'?112:119)*(ease(1.66,2.55+delay)-ease(3.28+delay,4.13+delay));
      // Clear the receiver rim while upright, then lower the neck while tilting.
      const over=lab.start[dest.name].p,clearance=id==='onset'?.211:.19;
      p.y+=(over.y+clearance-p.y)*lift-(clearance-.129)*easeAngle(angle);
      p.x+=(over.x-.058-p.x)*align;
      q.premultiply(tilt(angle));lab.angle=angle;
      move(lab,p,q);return time>5.75+delay;
    }
    if(id==='scoop'){
      p.y+=.142*(ease(.26,1)-ease(4.9,5.55))-.118*(ease(1.65,2.24)-ease(2.62,3.31));
      p.x+=(b.tray.position.x-.026-p.x)*(ease(.93,1.68)-ease(4.22,4.98));
      const angle=16*(ease(1.4,2.1)-ease(2.43,2.97))+60*(ease(3.14,3.79)-ease(3.94,4.44));
      q.premultiply(tilt(-angle));lab.angle=-angle;move(lab,p,q);return time>5.6;
    }
    if(id==='spatula'){
      // Enter on the table, lever against the far base edge, then reverse.
      // Minimum box pitch in mrad at 2 mm blade stations (x = +18 to -46 mm).
      // The envelope uses both the visible triangles and the MJCF wall pieces.
      const pitch=[0,7.91,13.45,18.30,22.80,26.32,29.35,32.41,34.96,37.38,
        39.33,41.30,42.93,44.54,45.97,47.26,48.55,49.53,50.54,51.47,52.33,
        53.23,54.16,55.12,56.11,57.14,58.21,59.33,60.49,61.69,62.95,64.25,65.61];
      const slide=ease(.30,1.33)-ease(3.50,4.53);
      const lever=.335*(ease(1.33,2.17)-ease(2.66,3.50));
      const x=h.start.x-.089*slide, station=clamp((.018-x)/.002,0,pitch.length-1);
      const i=Math.min(pitch.length-2,Math.floor(station));
      const seat=(pitch[i]+(pitch[i+1]-pitch[i])*(station-i)+.65*Math.min(1,station))*.001;
      const box=lab.start.container, lid=lab.start.lid;
      const fulcrum=box.p.clone().add(V(-.07325,-.05150,0));
      const arc=rot(Z,lever), turn=rot(Z,seat+lever);
      const bq=turn.clone().multiply(box.q);
      const bp=box.p.clone().sub(fulcrum).applyQuaternion(turn).add(fulcrum);
      // When the base rolls onto a bevel, keep its lowest vertex on the bench.
      const clearance=.00035-.00020*ease(0,.22);
      const dy=clearance-bp.y-minY(b.container,bq);
      bp.y+=dy;
      p.x=x;p.sub(fulcrum).applyQuaternion(arc).add(fulcrum);p.y+=dy;
      q.premultiply(arc);move(lab,p,q);
      lab.rigid.setTarget('container',bp,bq);
      lab.rigid.setTarget('lid',lid.p.clone().sub(box.p).applyQuaternion(turn).add(bp),turn.clone().multiply(lid.q));
      return time>4.63;
    }
    if(id==='plate'){p.x+=.099*(ease(.29,1.41)-1.75*ease(1.57,2.77));p.z+=.035*ease(.29,2.77);}
    if(id==='box'){p.y+=.096*ease(.3,1.34);p.z-=.091*ease(1.21,2.22);q.premultiply(rot(X,-.35*ease(1.2,2.03)));}
    if(id==='key'){p.y+=.098*ease(.3,1.26);p.x+=.032*ease(1.3,2.21);lab.angle=46*ease(.79,1.68);q.premultiply(tilt(lab.angle));}
    move(lab,p,q);return time>(id==='plate'?2.93:2.42);
  }
  return {scenes,label,arrange,assembly,grip,hold,move,release,guide,tilt,clamp};
})();
