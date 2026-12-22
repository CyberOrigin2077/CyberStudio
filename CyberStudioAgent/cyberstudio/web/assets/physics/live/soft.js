/* CyberStudio | Real-time material interaction. Units: metres, kilograms and seconds.
 * Uses the fitted bread rest mesh, tetrahedra and XPBD coefficients and the
 * registered eggplant sections. A live grip takes the place of recorded controls.
 * Masses are a bread model setting and an eggplant volume estimate respectively.
 */
(function () {
  'use strict';
  const T = window.THREE;
  const V = (x = 0, y = 0, z = 0) => new T.Vector3(x, y, z);
  const clamp = (x, l = 0, h = 1) => Math.max(l, Math.min(h, x));
  const ease = x => (x = clamp(x), x * x * (3 - 2 * x));
  const decay = (dt, tau) => -Math.expm1(-dt / tau);
  const g = 9.81;
  const metric = (label, value) => ({label, value});
  const attr = (a, n) => new T.BufferAttribute(new Float32Array(a), n);
  function setup(parent, base) {
    const root = new T.Group(), resources = new Set(), bodies = Object.create(null);
    root.name = 'Soft body interaction'; parent.add(root);
    function hold(res) { resources.add(res); return res; }
    function map(name, color = true) {
      const t = hold(new T.TextureLoader().load(base + name + '.jpg'));
      if (color) t.encoding = T.sRGBEncoding;
      t.anisotropy = 4;
      return t;
    }
    function mat(options) { return hold(new T.MeshStandardMaterial(options)); }
    function mesh(p, geo, material, name) {
      const m = new T.Mesh(hold(geo), material);
      m.name = name; p.add(m); m.castShadow = true; m.receiveShadow = true;
      return m;
    }
    function body(name, label, mass) {
      const o = bodies[name] = new T.Group();
      o.name = name; o.userData = {massKg: mass, label: label};
      root.add(o); return o;
    }
    function dispose() {
      root.removeFromParent ? root.removeFromParent() : parent.remove(root);
      resources.forEach(a => a.dispose()); resources.clear();
    }
    return {root, resources, bodies, map, mat, mesh, body, dispose};
  }
  // A finite-strength hand servo. Only relative speed is damped by the hand.
  // A released body has a ballistic centre of mass, with Coulomb slip at the board.
  function carry(a, dt, goal, floor, mu) {
    const p = a.o.position, v = a.v;
    if (goal) {
      const k = Math.min(2500, 520 / Math.max(.06, a.mass));
      const d = 2 * Math.sqrt(k);
      for (const key of ['x','y','z']) {
        const acc = k * (goal[key] - p[key]) - d * v[key];
        v[key] += clamp(acc, -85, 85) * dt;
      }
      v.clampLength(0, 1.55);
    }
    v.y -= g * dt;
    p.addScaledVector(v, dt);
    if (p.y < floor) {
      a.impact = Math.max(a.impact || 0, -v.y - .15);
      p.y = floor;
      const impulse = Math.max(-v.y, 0);
      v.y = 0;
      const slip = Math.max(0, 1 - mu * impulse / Math.max(1e-9, Math.hypot(v.x, v.z)));
      v.x *= slip; v.z *= slip;
    }
  }
  function ticking(h, step, refresh) {
    let acc = 0;
    return dt => {
      if (!(Number.isFinite(dt) && dt > 0)) return;
      acc += Math.min(dt, .080);
      let changed = false;
      while (acc + 1e-12 >= h) {step(h); acc -= h; changed = true;}
      if (changed) refresh();
    };
  }
  // One Catmull-Clark pass expressed as sparse stencils over the simulation nodes.
  // The rest chart and the deformed display use the same material coordinates.
  function breadSkin(s, data) {
    const q = data.quads, nodes = data.rest.length / 3;
    const neighbours = Array.from({length:nodes}, () => new Set());
    const incident = Array.from({length:nodes}, () => []);
    const edges = new Map(), pts = Array.from({length:nodes}, () => new Map());
    function add(a, i, w) {a.set(i, (a.get(i)||0)+w);}
    function face(a, f, w) {for (let j=0; j<4; j++) add(a,q[4*f+j],w/4);}
    const edgeID = (a,b) => Math.min(a,b)*nodes+Math.max(a,b);
    const nF = q.length/4;
    for (let f=0; f<nF; f++) {
      const m = new Map(); face(m,f,1); pts.push(m);
      for (let j=0;j<4;j++) {
        const a=q[4*f+j], b=q[4*f+(j+1)%4], key=edgeID(a,b);
        if (!edges.has(key)) edges.set(key,{a,b,faces:[]});
        edges.get(key).faces.push(f); neighbours[a].add(b); neighbours[b].add(a); incident[a].push(f);
      }
    }
    edges.forEach(e=>{
      e.idx=pts.length;const m = new Map();add(m,e.a,.25);add(m,e.b,.25);
      e.faces.forEach(f=>face(m,f,.25));pts.push(m);
    });
    for (let i=0;i<nodes;i++) {
      const n=neighbours[i].size;
      if (!n) {add(pts[i],i,1); continue;}
      add(pts[i],i,(n-2)/n); neighbours[i].forEach(j=>add(pts[i],j,1/(n*n)));
      incident[i].forEach(f=>face(pts[i],f,1/(n*n)));
    }
    const splits=[[],[]], uv=[], colors=[], own=[], vertexMap=new Map();
    function vid(i,side) {
      const hash=4*i+side;
      if (vertexMap.has(hash)) return vertexMap.get(hash);
      const n=own.length;own.push(i);vertexMap.set(hash,n);
      let x=0,y=0,z=0;
      pts[i].forEach((w,j)=>{x+=data.rest[3*j]*w;y+=data.rest[3*j+1]*w;z+=data.rest[3*j+2]*w;});
      if(!side) {
        uv.push(.5+x/.145,.5+z/.123);
        const rim = ease((Math.max(Math.abs(x)/.069, Math.abs(z)/.056)-.905)/.09);
        colors.push(1-.16*rim,1-.46*rim,1-.65*rim);
      } else {
        uv.push(side===1?.5+x/.145:.5+z/.123,.5+y/.017);
        const light=1.1-.38*Math.abs(y)/.0075;
        colors.push(light,light,light);
      }
      return n;
    }
    for (let f=0;f<nF;f++) {
      const mat=data.material[f], a=q[4*f],b=q[4*f+1];
      const side=mat?(Math.abs(data.rest[3*b]-data.rest[3*a])>.004?1:2):0;
      for(let j=0;j<4;j++){
        const x=q[4*f+j], y=q[4*f+(j+1)%4], z=q[4*f+(j+3)%4];
        const ia=vid(x,side),ib=vid(edges.get(edgeID(x,y)).idx,side);
        const ic=vid(nodes+f,side),id=vid(edges.get(edgeID(x,z)).idx,side);
        splits[mat].push(ia,ib,ic,ia,ic,id);
      }
    }
    const geo = new T.BufferGeometry();
    geo.setAttribute('position',attr(3*own.length,3));geo.setAttribute('uv',attr(uv,2));
    geo.setAttribute('color',attr(colors,3));geo.setIndex(splits[0].concat(splits[1]));
    geo.addGroup(0,splits[0].length,0);geo.addGroup(splits[0].length,splits[1].length,1);
    const weights=[],refs=[],off=[0];
    own.forEach(i=>{pts[i].forEach((w,j)=>{refs.push(3*j);weights.push(w);});off.push(refs.length);});
    const crumb=s.mat({map:s.map('crumb'),bumpMap:s.map('crumb-height',false),bumpScale:.00065,roughness:.91,vertexColors:true});
    const crust=s.mat({map:s.map('crust'),bumpMap:s.map('crust-height',false),bumpScale:.00052,roughness:.76,vertexColors:true});
    const mesh=s.mesh(s.bodies.bread,geo,[crumb,crust],'Bread • crumb and crust');
    const p=geo.attributes.position;p.setUsage(T.DynamicDrawUsage);
    return x=>{
      const a=p.array;
      for(let i=0;i<own.length;i++){
        let xx=0,yy=0,zz=0;
        for(let j=off[i];j<off[i+1];j++){
          const k=refs[j],w=weights[j];xx+=x[k]*w;yy+=x[k+1]*w;zz+=x[k+2]*w;
        }
        a[3*i]=xx;a[3*i+1]=yy;a[3*i+2]=zz;
      }
      p.needsUpdate=true;geo.computeVertexNormals();geo.computeBoundingSphere();geo.computeBoundingBox();
      mesh.updateMatrixWorld(true);
    };
  }
  // Full edge network and signed tetrahedra of the 15 x 13 x 3 porous solid.
  function breadProjector(d,x,limits) {
    const rest=d.rest, n=rest.length/3, inv=n/d.mass_kg;
    const E=[], C=[], R=[], tet=Int32Array.from(d.tetrahedra,j=>3*j);
    const v0=new Float64Array(tet.length/4), lambdaV=new Float64Array(v0.length);
    function edge(i,j,c=1) {
      i*=3;j*=3; E.push(i,j); C.push(d.edge_compliance_m_N*c);
      R.push(Math.hypot(rest[i]-rest[j],rest[i+1]-rest[j+1],rest[i+2]-rest[j+2]));
    }
    for(let z=0;z<3;z++)for(let y=0;y<13;y++)for(let i=0;i<15;i++){
      const a=i+15*y+195*z,b=a+1,c=a+15,u=a+195;
      if(i<14)edge(a,b);if(y<12)edge(a,c);if(z<2)edge(a,u);
      if(i<13)edge(a,a+2,7);if(y<11)edge(a,a+30,7);
      if(y<12&&z<2){edge(a,u+15,2);edge(c,u,2);}
      if(i<14&&y<12){edge(a,c+1,2);edge(b,c,2);}
      if(i<14&&z<2){edge(a,u+1,2);edge(b,u,2);}
      if(i<14&&y<12&&z<2)edge(a,u+16,3);
    }
    const lambdaE=new Float64Array(C.length);
    function projectEdges(scale){
      for(let l=0;l<C.length;l++){
        const i=E[2*l],j=E[2*l+1],ax=x[i]-x[j],ay=x[i+1]-x[j+1],az=x[i+2]-x[j+2];
        const r=Math.sqrt(ax*ax+ay*ay+az*az)+1e-18, alpha=C[l]*scale;
        const dl=(R[l]-r-alpha*lambdaE[l])/(2+alpha);lambdaE[l]+=dl;
        const z=dl/r;
        x[i]+=ax*z;x[i+1]+=ay*z;x[i+2]+=az*z;
        x[j]-=ax*z;x[j+1]-=ay*z;x[j+2]-=az*z;
      }
    }
    let minJ=1,ratio=1;
    function projectVolume(scale,mode) {
      let vSum=0,restSum=0,min=1e9;
      for(let l=0;l<v0.length;l++){
        const i=tet[4*l],j=tet[4*l+1],k=tet[4*l+2],m=tet[4*l+3];
        const ax=x[j]-x[i],ay=x[j+1]-x[i+1],az=x[j+2]-x[i+2];
        const bx=x[k]-x[i],by=x[k+1]-x[i+1],bz=x[k+2]-x[i+2];
        const cx=x[m]-x[i],cy=x[m+1]-x[i+1],cz=x[m+2]-x[i+2];
        const ux=(by*cz-bz*cy)/6,uy=(bz*cx-bx*cz)/6,uz=(bx*cy-by*cx)/6;
        const vol=ax*ux+ay*uy+az*uz;
        if(!mode){v0[l]=vol;continue;}
        const ref=v0[l], J=vol/ref;
        if(mode===3){min=Math.min(min,J);vSum+=vol;restSum+=ref;continue;}
        if(mode===2&&J>=.28)continue;
        const vx=(cy*az-cz*ay)/6,vy=(cz*ax-cx*az)/6,vz=(cx*ay-cy*ax)/6;
        const wx=(ay*bz-az*by)/6,wy=(az*bx-ax*bz)/6,wz=(ax*by-ay*bx)/6;
        const dx=ux+vx+wx,dy=uy+vy+wy,dz=uz+vz+wz;
        const alpha=mode===2?0:scale*Math.abs(ref)/600;
        const dl=((mode===2?.305:1)*ref-vol-alpha*lambdaV[l])/
          (ux*ux+uy*uy+uz*uz+vx*vx+vy*vy+vz*vz+wx*wx+wy*wy+wz*wz+dx*dx+dy*dy+dz*dz+alpha+1e-30);
        if(mode!==2)lambdaV[l]+=dl;
        x[i]-=dx*dl;x[i+1]-=dy*dl;x[i+2]-=dz*dl;
        x[j]+=ux*dl;x[j+1]+=uy*dl;x[j+2]+=uz*dl;
        x[k]+=vx*dl;x[k+1]+=vy*dl;x[k+2]+=vz*dl;
        x[m]+=wx*dl;x[m+1]+=wy*dl;x[m+2]+=wz*dl;
      }
      if(mode===3){minJ=min;ratio=vSum/restSum;}
    }
    projectVolume(0,0);
    return {
      get minJ(){return minJ;}, get ratio(){return ratio;},
      advance(dt) {
        const scale=1/(dt*dt*inv);lambdaE.fill(0);lambdaV.fill(0);
        for(let r=0;r<d.passes;r++){
          projectEdges(scale);projectVolume(scale,1);
          // Unilateral opposed finger pads over 195 columns, preserving the local
          // normal even as the slice folds through an arbitrary angle.
          for(let col=0;col<195;col++){
            const i=3*col,j=i+1170,ax=x[j]-x[i],ay=x[j+1]-x[i+1],az=x[j+2]-x[i+2];
            const distance=Math.sqrt(ax*ax+ay*ay+az*az);
            if(distance<=limits[col])continue;
            const shift=.44*(1-limits[col]/distance);
            x[i]+=shift*ax;x[i+1]+=shift*ay;x[i+2]+=shift*az;
            x[j]-=shift*ax;x[j+1]-=shift*ay;x[j+2]-=shift*az;
          }
        }
        projectVolume(0,2);projectVolume(0,3);
      }
    };
  }
  function makeBread(s,d) {
    const o=s.body('bread','Bread',d.mass_kg), carrier={o:o,mass:d.mass_kg,v:V(),impact:0};
    const x=new Float64Array(d.rest), old=x.slice(), vel=new Float64Array(x.length);
    const limits=new Float64Array(195).fill(Infinity);
    const p=breadProjector(d,x,limits), skin=breadSkin(s,d), local=V(), target=V(), goal=V(), control=V();
    const rest=d.rest, floor=.00009, dt=.033216/d.substeps;
    let held=false, pressure=0, grasp=0, bend=0, timer=0, dent=0, sleep=0;
    function refresh(){skin(x);o.updateMatrixWorld(true);}
    function reset(){
      held=false;pressure=grasp=bend=timer=dent=0;sleep=80;
      x.set(rest);vel.fill(0);limits.fill(Infinity);carrier.v.set(0,0,0);carrier.impact=0;
      o.position.set(0,.0075+floor,0);local.set(0,0,0);control.set(0,0,0);p.advance(dt);refresh();
    }
    function grab(name,pt){
      if(name!=='bread'||!pt)return false;
      target.copy(pt);local.copy(pt).sub(o.position);control.copy(local);
      held=true;sleep=0;return true;
    }
    function move(pt){if(held&&pt)target.copy(pt);}
    function release(){held=false;pressure=0;sleep=0;}
    function squeeze(v){pressure=clamp(+v||0);if(pressure>.001)sleep=0;}
    // A finite-curvature grasp guide preserves mid-surface arc length. Pressure
    // targets the material point under the pointer, not the screen-space outline.
    function step(h) {
      if(sleep>55&&!held&&!timer&&!pressure)return;
      const cycle=timer>0?1-timer/1.85:0;
      const fold=ease(cycle/.32)*ease((1-cycle)/.34);
      timer=Math.max(0,timer-h);
      grasp+=((held?.20:0)+.8*pressure-grasp)*decay(h,.058);
      bend+=(fold*1.32+grasp*.33-bend)*decay(h,.080);
      const k=bend/.069;
      const damping=Math.exp(-d.velocity_decay_s_inv*h);
      const coupling=d.observation_coupling;
      let ax=local.x,ay=local.y,az=local.z;
      if(k>1e-4){
        ax=Math.sin(k*local.x)*(1/k-local.y);
        ay=(1-Math.cos(k*local.x))/k+Math.cos(k*local.x)*local.y;
      }
      control.set(ax,ay,az);
      goal.copy(target).sub(control);
      if(held)goal.y+=g/Math.min(2500,520/carrier.mass);
      const impact=clamp(carrier.impact*.13,0,.28);
      carrier.impact*=Math.exp(-h/.05);
      old.set(x);
      let low=Infinity;
      const cx=held?local.x:0,cz=held?local.z:0;
      for(let i=0;i<x.length;i+=3){
        const a=rest[i],b=rest[i+1],c=rest[i+2];
        const dx=a-cx,dz=c-cz;
        const w=Math.exp(-.5*((dx/.021)**2+(dz/.023)**2));
        const strain=.34*grasp*w+impact;
        if(i<585)limits[i/3]=strain>.002?(rest[i+1171]-b)*(1-strain):Infinity;
        const uu=a-.11*grasp*dx*w, vv=b*(1-strain), ww=c-.24*grasp*dz*w;
        const theta=k*uu, co=Math.cos(theta);
        const guideX=k>1e-4?Math.sin(theta)*(1/k-vv):uu;
        // Gravity produces a slight cantilever droop outside an engaged grip.
        const droop=held?Math.min(.009,.46*(dx*dx+dz*dz)):0;
        const guideY=(k>1e-4?(1-co)/k+co*vv:vv)-droop;
        const guides=clamp(coupling+grasp*w*.25);
        x[i]+=(vel[i]*h*damping+(guideX-x[i])*guides);
        x[i+1]+=(vel[i+1]*h*damping+(guideY-x[i+1])*guides);
        x[i+2]+=(vel[i+2]*h*damping+(ww-x[i+2])*guides);
      }
      p.advance(h);
      for(let i=0;i<x.length;i+=3){
        low=Math.min(low,x[i+1]);
        for(let j=i;j<i+3;j++)vel[j]=(x[j]-old[j])/h;
      }
      carry(carrier,h,held?goal:null,floor-low,.45);
      // Settling on the table should not turn a changing internal shape into a bounce.
      if(!held&&o.position.y+low<floor+1e-5&&!timer&&grasp<.0001&&bend<.0001&&carrier.v.lengthSq()<1e-9) sleep++;
      else sleep=0;
      dent=0;
      for(let i=0;i<195;i++){
        const a=i*3,b=a+1170;
        dent=Math.max(dent,rest[b+1]-rest[a+1]-Math.hypot(x[b]-x[a],x[b+1]-x[a+1],x[b+2]-x[a+2]));
      }
    }
    reset();
    const tick=ticking(dt,step,refresh);
    return {bodies:s.bodies,update(dt){if(sleep<=55||held||timer||pressure)tick(dt);},
      reset,dispose:s.dispose,grab,move,release,squeeze,action(){timer=1.85;sleep=0;},actionLabel:'Fold bread',
      get center(){return o.position.clone();},get massKg(){return d.mass_kg;},
      get diagnostics(){return {minJacobian:p.minJ,volumeRatio:p.ratio,compression:dent,foldRad:bend};},
      metrics(){return [metric('Model mass',(1000*d.mass_kg).toFixed(0)+' g'),metric('Compression',(dent*1000).toFixed(1)+' mm'),metric('Volume',(100*p.ratio).toFixed(1)+' %')];}};
  }
  // The eleven measured sections share their exterior ring at every intact
  // interface. Exposed caps and a blade front are generated in material space.
  function makeEggplant(s,d) {
    const width=d.widths, count=width.length, L=d.length, S=[0], volumes=[];
    const N=40, M=14, radial=8, gap=d.board_margin;
    for(let i=0;i<count;i++){
      S.push(S[i]+width[i]);
      let area=0;
      for(let j=0;j<M;j++) area+=d.radius[i][j]*d.radius_z[i][j]*((j===0||j===M-1)?.5:1);
      volumes.push(area*width[i]/(M-1));
    }
    const totalVol=volumes.reduce((v,a)=>v+a,0), masses=volumes.map(v=>v/totalVol*d.mass_kg);
    const bend=st=>-.022*(st/L)**4+.007*Math.sin(Math.PI*st/L)+.004;
    const skin=s.mat({map:s.map('skin'),bumpMap:s.map('skin-height',false),bumpScale:.00010,roughness:.32,metalness:.015,vertexColors:true});
    const flesh=s.mat({map:s.map('flesh'),roughness:.78});
    const end=s.mat({color:0x361448,roughness:.38});
    const calyx=s.mat({color:0x506532,roughness:.63});
    const steel=s.mat({color:0xc1ccd5,metalness:.65,roughness:.27,side:T.DoubleSide});
    const handle=s.mat({color:0x272a32,roughness:.5,metalness:.04,side:T.DoubleSide});
    const knife=new T.Group();knife.name='Cutting tool';s.root.add(knife);
    ['blade','handle'].forEach((name,i)=>{
      let geo=new T.BufferGeometry();geo.setAttribute('position',attr(d.knife,3));geo.setIndex(d[name]);
      const flat=geo.toNonIndexed();geo.dispose();flat.computeVertexNormals();
      s.mesh(knife,flat,i?handle:steel,i?'Grip':'Steel');
    });
    const parts=[], chunks=[], history=new Float64Array(count-1);
    let remaining,selected=null, pressure=0, grip=0, cut=null, released=0, peak=0, idle=0, exposure=0;
    const target=V(),local=V(),goal=V();
    const axis=['x','y','z'];
    const stepTime=1/120;
    function section(i) {
      const o=new T.Group();o.name='Section '+(i+1);
      const mid=.5*(S[i]+S[i+1]);
      const index=[],uv=[],colors=[],u=[],v=[],w=[], axial=[], side=[], capIDs=[];
      // Per-ring displacement with two-sided screened diffusion along the axis.
      const load=new Float64Array(M),disp=new Float64Array(M),temp=new Float64Array(M);
      function point(j,k,frac,cap) {
        const t=j/(M-1),theta=Math.PI+2*Math.PI*k/N,st=S[i]+t*width[i];
        const ny=Math.cos(theta),nz=Math.sin(theta);
        u.push(st-mid);v.push(d.radius[i][j]*ny*frac);w.push(d.radius_z[i][j]*nz*frac);
        axial.push(j);side.push(cap);
        if(cap)uv.push(.5+.495*ny*frac,.5+.495*nz*frac);
        else uv.push(st/L,k/N);
        const sheen=.82+.17*ny+.09*Math.cos(3*theta+st*22);
        const purple=.83+.16*Math.sin(st*11);
        colors.push(sheen*purple,sheen*.91,sheen*1.04);
        return u.length-1;
      }
      for(let j=0;j<M;j++)for(let k=0;k<=N;k++){
        const a=point(j,k,1,0),b=a+N+1;
        if(k<N&&j<M-1)index.push(a,a+1,b,a+1,b+1,b);
      }
      const nSkin=index.length;
      for(const dir of [-1,1]){
        const start=index.length,j=dir===-1?0:M-1;
        const c=point(j,0,0,dir);
        const tri=(a,b,d0)=>dir>0?index.push(a,b,d0):index.push(a,d0,b);
        for(let r=1;r<=radial;r++)for(let k=0;k<N;k++){
          const a=point(j,k,r/radial,dir),b=k<N-1?a+1:a-N+1;
          if(r===1)tri(c,a,b);else{tri(a-N,a,b);tri(a-N,b,b-N);}
        }
        capIDs.push({start,count:index.length-start});
      }
      const geo=new T.BufferGeometry();
      geo.setAttribute('position',attr(u.length*3,3));geo.setAttribute('uv',attr(uv,2));
      geo.setAttribute('color',attr(colors,3));geo.setIndex(index);
      const pos=geo.attributes.position;pos.setUsage(T.DynamicDrawUsage);
      s.mesh(o,geo,[skin,flesh,end,calyx],'Aubergine '+(i+1));
      let lastState=-1;

      if(!i){
        // Organic calyx and stem are attached at the fitted small-radius end.
        const stem=s.mesh(o,new T.CylinderGeometry(.0034,.0059,.014,12),calyx,'Stem');
        stem.rotation.z=Math.PI*.5-.15;stem.position.set(-width[0]*.5-.004,.001,bend(0));
        const base=s.mesh(o,new T.SphereGeometry(1,22,14),calyx,'Calyx');
        base.scale.set(.005,.0107,.0107);base.position.set(-width[0]*.5,0,bend(0));
        for(let n=0;n<7;n++){
          const a=n*2*Math.PI/7,verts=[],ids=[];
          for(let j=0;j<=6;j++)for(let k=0;k<3;k++){
            const r=j/6, t=(.35+.14*Math.sin(n*4))*r*(M-1),lo=Math.floor(t),q=t-lo;
            const radius=(1-q)*d.radius[0][lo]+q*d.radius[0][lo+1]+.0005;
            const ang=a+(k-1)*.50*(1-r*.97)+r*.06;
            verts.push(-width[0]*.5+t*width[0]/(M-1),radius*Math.cos(ang),bend(t*width[0]/(M-1))+radius*Math.sin(ang));
            const m=3*j+k;if(k<2&&j<6)ids.push(m,m+1,m+3,m+3,m+1,m+4);
          }
          const g0=new T.BufferGeometry();g0.setAttribute('position',attr(verts,3));g0.setIndex(ids);g0.computeVertexNormals();
          s.mesh(o,g0,calyx,'Sepal');
        }
      }
      function deform(h,a) {
        const active=!!cut,front=active?cut.index:-1,seam=active?S[front+1]:0;
        const current=active&&(i===front||i===front+1);
        const left=i===0||i<=released||i===front+1;
        const right=i===count-1||i<released||i===front;
        const state=Number(left)+2*Number(right);
        if(state!==lastState){
          geo.clearGroups();geo.addGroup(0,nSkin,0);
          if(left)geo.addGroup(capIDs[0].start,capIDs[0].count,i===0?3:1);
          if(right)geo.addGroup(capIDs[1].start,capIDs[1].count,i===count-1?2:1);
          lastState=state;
        }
        const pressed=selected?selected===a:a===remaining;
        const picked=selected?a.mid+local.x:a.mid;
        const engaged=pressed&&grip>.0001;
        const stationDist=width[i]/(M-1);
        const tau=d.elastic_relaxation_time,alpha=decay(h,tau);
        // A normalized symmetric stencil approximates the 1-D screened elastic
        // inverse on the section centreline. Material time is integrated implicitly.
        for(let j=0;j<M;j++){
          const st=S[i]+j*stationDist;
          const drive=engaged?d.finger_compression_limit*grip*Math.exp(-.5*((st-picked)/(d.finger_contact_band+.006))**2):0;
          const blade=current?d.blade_crush_limit*Math.exp(-.5*((st-seam)/d.blade_influence_radius)**2)*cut.load:0;
          load[j]=Math.min(d.finger_compression_limit,drive+blade);
        }
        const scale=d.elastic_screening_length;
        for(let j=0;j<M;j++){
          let val=0,weight=0;
          for(let k=0;k<M;k++){
            const c=Math.exp(-Math.abs(j-k)*stationDist/scale);weight+=c;val+=c*load[k];
          }
          temp[j]=val/weight;
        }
        for(let j=0;j<M;j++){
          disp[j]+=(temp[j]-disp[j])*alpha;
          if(disp[j]<1e-8)disp[j]=0;
          peak=Math.max(peak,disp[j]);
        }
      }
      function draw(a) {
        const f=cut?cut.index:-3,live=(i===f||i===f+1);
        const A=pos.array;

        for(let k=0;k<u.length;k++){
          const j=axial[k],st=mid+u[k];
          // Radial compression is bounded by the local flesh radius. A common
          // value at an intact interface keeps neighbouring rings welded.
          let dr=disp[j];
          if(j===0&&i>released&&i!==f+1)dr=.5*(dr+parts[i-1].disp[M-1]);
          if(j===M-1&&i>=released&&i<count-1&&i!==f)dr=.5*(dr+parts[i+1].disp[0]);
          const h=Math.min(.22,dr/Math.max(.001,d.radius[i][j]));
          let x=u[k],y=v[k]*(1-h),z=w[k]*(1-h)+bend(st);
          if(selected===a){
            // Smooth cantilever response under the unsupported length.
            const deflect=Math.min(.007,.18*(st-(a.mid+local.x))**2);
            y-=deflect*grip;
          }
          const t=j/(M-1);
          if(i>0&&i<=released)x+=d.residual_half_gap*(1-t)**2;
          if(i<released)x-=d.residual_half_gap*t*t;
          if(live) {
            const sign=i===f?-1:1, q=i===f?t:1-t;
            const ahead=ease((y-cut.edge+.007)/d.cohesive_process_zone);
            const depth=ease((y-cut.deepest+.002)/d.cohesive_process_zone);
            const widthNow=Math.max(d.residual_half_gap*depth,.00184*ahead*cut.load);
            x+=sign*widthNow*q**1.65;
            if(i===f)x-=Math.max(0,y+d.radius[i][M-1])*.158*cut.peel;
          }
          A[3*k]=x;A[3*k+1]=y;A[3*k+2]=z;

        }
        pos.needsUpdate=true;geo.computeVertexNormals();geo.computeBoundingBox();geo.computeBoundingSphere();
        const n=geo.attributes.normal;
        // Match normals across the texture wrap.
        for(let j=0;j<M;j++){
          const l=j*(N+1),r=l+N;
          for(let k=0;k<3;k++){const a0=3*l+k,b0=3*r+k;n.array[a0]=n.array[b0]=.5*(n.array[a0]+n.array[b0]);}
        }
        n.needsUpdate=true;
      }
      return {o,mid,geo,disp,draw,deform};
    }
    for(let i=0;i<count;i++)parts.push(section(i));
    function chunk(o,first,last) {
      const a={o,v:V(),first,last,mass:0,mid:0,min:V(),max:V(),impact:0};
      chunks.push(a);return assign(a,first,last);
    }
    function assign(a,first,last){
      a.first=first;a.last=last;a.mid=.5*(S[first]+S[last+1]);
      a.mass=masses.slice(first,last+1).reduce((v,b)=>v+b,0);a.o.userData.massKg=a.mass;
      for(let i=first;i<=last;i++){
        const part=parts[i];if(part.o.parent!==a.o)a.o.add(part.o);
        part.o.position.set(part.mid-a.mid,0,0);
      }
      return a;
    }
    function bounds(a) {
      a.min.set(Infinity,Infinity,Infinity);a.max.set(-Infinity,-Infinity,-Infinity);
      for(let j=a.first;j<=a.last;j++){
        const b=parts[j].geo.boundingBox,dx=parts[j].mid-a.mid;
        a.min.x=Math.min(a.min.x,b.min.x+dx);a.max.x=Math.max(a.max.x,b.max.x+dx);
        a.min.y=Math.min(a.min.y,b.min.y);a.max.y=Math.max(a.max.y,b.max.y);
        a.min.z=Math.min(a.min.z,b.min.z);a.max.z=Math.max(a.max.z,b.max.z);
      }
      if(!a.first)a.min.x-=.012;
    }
    function clearSupport(a){
      const y=gap-a.min.y;
      if(a.o.position.y<y){a.o.position.y=y;a.v.y=Math.max(0,a.v.y);}
    }
    // Conservative interval contacts, solved with inverse-mass positional and
    // normal-impulse corrections. They also support stacking detached sections.
    function contacts(){
      for(let iter=0;iter<12;iter++){
        let touched=false;
        for(let i=0;i<chunks.length;i++){
          const a=chunks[i],p=a.o.position;
          for(let j=i+1;j<chunks.length;j++){
            const b=chunks[j],q=b.o.position;
            let amount=Infinity,dir=1,k=null;
            for(const ax of axis){
              const da=p[ax]+a.max[ax]-q[ax]-b.min[ax]+d.separation_margin;
              const db=q[ax]+b.max[ax]-p[ax]-a.min[ax]+d.separation_margin;
              if(da<=0||db<=0){amount=0;break;}
              if(Math.min(da,db)<amount){amount=Math.min(da,db);dir=da<db?-1:1;k=ax;}
            }
            if(amount<1e-8)continue;
            const wa=(selected===a?.10:1)/a.mass,wb=(selected===b?.10:1)/b.mass;
            const fa=wa/(wa+wb),fb=1-fa;
            p[k]+=dir*amount*fa;q[k]-=dir*amount*fb;
            const rel=Math.min(0,(a.v[k]-b.v[k])*dir);
            a.v[k]-=dir*rel*fa;b.v[k]+=dir*rel*fb;touched=true;
          }
          clearSupport(a);
        }
        if(!touched)break;
      }
    }
    function split() {
      const k=released,oldMid=remaining.mid,previous=remaining.o.position.clone();
      const nm='slice'+String(k+1).padStart(2,'0');
      const body=s.body(nm,'Slice '+(k+1),masses[k]);
      const piece=chunk(body,k,k);
      assign(remaining,k+1,count-1);
      body.position.copy(previous);body.position.x+=piece.mid-oldMid;
      remaining.o.position.x+=remaining.mid-oldMid;
      // Short wedge impulse separates the newly exposed face from the blade.
      // The opposing body receives the same impulse with the opposite sign.
      piece.v.copy(remaining.v);piece.v.x-=.227;piece.v.z+=.232;
      remaining.v.x+=.227*piece.mass/remaining.mass;
      remaining.v.z-=.232*piece.mass/remaining.mass;
      history[released]=1;released++;knife.visible=false;cut=null;
      bounds(piece);bounds(remaining);clearSupport(piece);clearSupport(remaining);
    }
    function advanceKnife(h) {
      if(!cut)return;
      const a=remaining,k=cut.index,r=d.radius[k][M-1];
      const center=a.o.position;
      const t=cut.t+=h;
      const advance=ease((t-.06)/.72),lift=ease((t-.84)/.42);
      const edge=Math.max(d.blade_contact_margin-center.y,.088-(.088+center.y-d.blade_contact_margin)*advance+.122*lift);
      cut.edge=edge;cut.deepest=Math.min(cut.deepest,edge);
      cut.load=ease((r+.014-edge)/.008);
      // Irreversible damage tracks the removed area of the registered section.
      const q=clamp(cut.deepest/r,-1,1);
      history[k]=Math.max(history[k],(Math.acos(q)-q*Math.sqrt(1-q*q))/Math.PI);
      exposure=history[k];cut.peel=ease((exposure-.43)/.57)*(1-.8*lift);
      knife.visible=true;
      knife.position.set(center.x+S[k+1]-a.mid,center.y+edge,center.z+bend(S[k+1]));
      if(t>=1.26)split();
    }
    function grab(name,point) {
      if(cut||!point||!s.bodies[name])return false;
      selected=chunks.find(a=>a.o===s.bodies[name]);if(!selected)return false;
      target.copy(point);local.copy(point).sub(selected.o.position);idle=0;return true;
    }
    function move(p){if(selected&&p)target.copy(p);}
    function release(){selected=null;pressure=0;idle=0;}
    function squeeze(t){pressure=clamp(+t||0);if(pressure)idle=0;}
    function action(){
      if(cut||released>=count-1)return false;
      release();exposure=0;idle=0;
      cut={index:released,t:0,edge:.1,deepest:.1,load:0,peel:0};
      return true;
    }
    function step(h){
      if(idle>26&&!cut&&!selected&&!pressure)return;
      grip+=((selected?.24:0)+.76*pressure-grip)*decay(h,.045);
      advanceKnife(h);peak=0;
      let moving=false;
      for(const a of chunks){
        if(selected===a)goal.copy(target).sub(local);
        carry(a,h,a===selected?goal:null,gap-a.min.y,d.friction);
        for(let k=a.first;k<=a.last;k++)parts[k].deform(h,a);
        if(a.v.lengthSq()>1e-9)moving=true;
      }
      if(chunks.length>1)contacts();
      if(!moving&&!selected&&!pressure&&!cut&&grip<.0001&&peak<.000001)idle++;else idle=0;
    }
    function refresh(){
      for(const a of chunks){
        for(let k=a.first;k<=a.last;k++)parts[k].draw(a);
        bounds(a);clearSupport(a);
      }
      if(chunks.length>1)contacts();
      // Average skin normals across welded rings. Exposed cross-sections keep
      // a hard boundary so that their cut surface does not inherit the skin.
      for(let i=released;i<count-1;i++){
        if(cut&&cut.index===i)continue;
        const a=parts[i].geo.attributes.normal,b=parts[i+1].geo.attributes.normal;
        for(let j=0;j<=N;j++){
          const u=3*((M-1)*(N+1)+j),v=3*j;
          const nx=a.array[u]+b.array[v],ny=a.array[u+1]+b.array[v+1],nz=a.array[u+2]+b.array[v+2];
          const r=Math.sqrt(nx*nx+ny*ny+nz*nz)||1;
          a.array[u]=b.array[v]=nx/r;a.array[u+1]=b.array[v+1]=ny/r;a.array[u+2]=b.array[v+2]=nz/r;
        }
        a.needsUpdate=b.needsUpdate=true;
      }
      s.root.updateMatrixWorld(true);
    }
    function reset(){
      for(const name of Object.keys(s.bodies))if(name!=='eggplant'){s.root.remove(s.bodies[name]);delete s.bodies[name];}
      chunks.length=0;selected=cut=null;pressure=grip=released=peak=exposure=idle=0;knife.visible=false;
      history.fill(0);for(const p of parts)p.disp.fill(0);
      const o=s.bodies.eggplant||s.body('eggplant','Eggplant',d.mass_kg);
      remaining=chunk(o,0,count-1);o.position.set(0,0,0);for(const p of parts)p.deform(0,remaining);refresh();idle=40;
    }
    reset();
    const tick=ticking(stepTime,step,refresh);
    return {bodies:s.bodies,update(dt){if(idle<=26||selected||cut||pressure)tick(dt);},reset,dispose:s.dispose,
      grab,move,release,squeeze,action,get actionLabel(){return released===count-1?'Sliced':'Slice';},
      get toolGrip(){return knife.visible?{point:knife.localToWorld(V(0,.036,.099)),quaternion:new T.Quaternion().setFromAxisAngle(V(0,1,0),-Math.PI/2),width:.020}:null;},
      get center(){return remaining.o.position.clone();},get massKg(){return d.mass_kg;},
      get diagnostics(){return {compression:peak,cuts:released,damage:exposure,active:!!cut};},
      metrics(){const curr=selected||remaining;
        return [metric('Est. mass',(curr.mass*1000).toFixed(0)+' g'),
          metric('Compression',(1000*peak).toFixed(1)+' mm'),
          cut?metric('Cut area',(100*exposure).toFixed(0)+' %'):metric('Pieces',String(chunks.length))];}};
  }
  window.makeSoft=async function({id,group,root='/assets/physics/live/'}) {
    if(id!=='bread'&&id!=='eggplant')throw new Error('Unknown material: '+id);
    const base=root.replace(/\/?$/,'/')+'soft/';
    const response=await fetch(base+id+'.json');
    if(!response.ok)throw new Error('Material configuration unavailable: '+response.status);
    const data=await response.json();
    const s=setup(group,base);
    try {return id==='bread'?makeBread(s,data):makeEggplant(s,data);}
    catch(error){s.dispose();throw error;}
  };
})();
