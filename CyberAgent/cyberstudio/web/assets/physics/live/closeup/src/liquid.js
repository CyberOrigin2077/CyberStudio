// Browser preview: inertial free surface + gravity discharge, using the stored
// inventory and outlet fit where available. SI inside the integrator. This is
// independent of the higher-resolution offline liquid solver in the download.
import * as T from '/assets/salon/three.js';
import { adopt, hook } from './studio.js';
import { FreeSurface } from './flowSurface.js';
import { RimFlow } from './rim18.js';
import { guardFilm, resetFilm } from './film18.js';
import { Slosh } from './slosh.js';
import { cavity17, prepareVessel } from './cavity17.js';

const V=(x=0,y=0,z=0)=>new T.Vector3(x,y,z);
const {clamp,degToRad,radToDeg,smoothstep}=T.MathUtils;
const Y=V(0,1,0), gravity=9.80665;
const mm=a=>V(...a).multiplyScalar(.001);
const direction=(v, fallback)=>v?.length===3?V(...v).normalize():fallback;
const mat=(color,opacity,roughness=.085)=>adopt(new T.MeshPhysicalMaterial({
  color, transparent:true, opacity, roughness, metalness:0, depthWrite:false,
  clearcoat:1, clearcoatRoughness:.055, ior:1.335, specularIntensity:1.3,
}));

// Internal rings traced from the GLB cross sections, Y-up, millimetres. The
// last ring is the opening. The dispenser also has an offset outlet channel.
const molds={
  plum:{profile:[[8.7,27.3],[10.2,32.3],[13,32.9],[80,33.1],[87,32.9],[94,31.6],[101,29.2],[106,25.6],[110,21.8],[115,13],[117,11.1],[120,10.2],[157,10.2],[159,9.7],[182.8,9.7]],radius_mm:9.7,color:'#b9662a'},
  cooking:{center:[-11.19,0],profile:[[6.4,22,22,4.3],[8,23.7,23.7,4.15],[143,23.9,23.9,4.05],[149,25.1,25.1,3.25],[154,24.7,24.7,2.48],[160,20.7,20.7,2.1],[167,17.4],[175,15.7],[186,13],[202,11.4],[214,10.4],[234,9.6],[236,5.1],[241,5.1]],radius_mm:5.1,color:'#a64f1d'},
  bottle:{center:[1.26,-.15],profile:[[7.6,27.9],[10,28.6],[190,28.6],[195,26.5],[199,25.7],[220,25.7]],sealed:true,inspect:/powder coat/i},
  'part-bottle':{profile:[[3.4,23],[6,27],[13,28.5],[25,29],[29,27.5],[32,28.9],[104,28.9],[107,27.3],[109,28.9],[116,28.6],[119,27.3],[122,28.7],[127,28.8],[132,28.2],[138,27],[143,25.2],[147,23.2],[155,19.2],[164,13.1],[171,11.6],[188.5,11.4]],sealed:true},
  'part-flask':{profile:[[6.5,25.3],[11.2,28.2],[153,28.2],[159,27.4],[164,24.2],[166,23.3],[189,23.3]],radius_mm:7.06,inspect:/chalk|steel/i},
  'part-dispenser':{center:[17.25,0],profile:[[3.5,24.6],[6,26.85],[91.8,26.85],[96.8,26],[100,26.4],[137,26.4],[140,21]],outlet:[17.25,169.5,0],direction:[0,1,0],radius_mm:4.707,tilt:[-1,0,0]},
};
molds.cooking16=molds.cooking;

function vessel(spec,o){
  const id=spec.key.replace(/^(capture|kitchen)-/,'');
  const [x,y,z]=o.dimensions_mm;
  const r=.43*Math.min(x,z);
  const fallback={profile:[[y*.04,r*.95],[y*.08,r],[y*.71,r],[y*.85,r*.45],[y*.99,r*.4]],radius_mm:Math.min(r*.36,11)};
  const config={...(molds[id]??molds[o.key]??molds[o.id]??fallback),...o.vessel};
  if(id==='cooking16'){
    // The archived glass has a narrower shoulder and outlet than the collision proxy.
    Object.assign(config,molds.cooking);
    delete config.outlet;
  }
  Object.assign(config,cavity17[id]);
  if(config.wide){
    // The hand holds the negative-X rim. Pour over the opposite side.
    config.outlet=[config.profile.at(-1)[1]+(config.center?.[0]??0),config.profile.at(-1)[0],config.center?.[1]??0];
    config.tilt=[1,0,0];
  }
  if(id==='soy16')config.inspect=/paper sleeve/i;
  const cfg=o.fluid?.settings??{}, ports=cfg.ports??{};
  config.port=ports.outlet??ports.neck??{};
  config.sealed=Boolean(o.fluid?.sealed??cfg.sealed??config.sealed);
  config.spray=Boolean(config.spray||o.id==='sprayer16');
  if(config.spray)config.tilt=[-1,0,0];
  config.color=config.color??'#72bbd3';
  return config;
}

// A time history of continuous cross sections, advected ballistically. Flow
// divided by speed fixes stream area. Ending a pour leaves the tail in flight.
class Stream {
  constructor(profile, group){
    this.spray=profile.spray;
    this.rings=128;
    this.segments=14;
    const g=new T.BufferGeometry(), count=this.rings*this.segments;
    for(const k of ['position','normal'])g.setAttribute(k,new T.BufferAttribute(new Float32Array(count*3),3).setUsage(T.DynamicDrawUsage));
    const idx=[];
    for(let j=1;j<this.rings;j++)for(let i=0;i<this.segments;i++){
      const a=(j-1)*this.segments+i,b=(j-1)*this.segments+(i+1)%this.segments;
      idx.push(a,b,a+this.segments,b,b+this.segments,a+this.segments);
    }
    g.setIndex(idx);
    this.strips=g.index.array.slice();g.index.setUsage(T.DynamicDrawUsage);
    // A pump emits a widening translucent mist. Its projected density falls
    // off at the edge and with distance from the nozzle.
    if(this.spray)g.setAttribute('age',new T.BufferAttribute(new Float32Array(count),1).setUsage(T.DynamicDrawUsage));
    const jetMaterial=this.spray?new T.ShaderMaterial({
      transparent:true, depthWrite:false,
      uniforms:{tint:{value:new T.Color(profile.color).lerp(new T.Color('#f5cca1'),.48)}},
      vertexShader:`attribute float age;
        varying vec3 n; varying vec3 viewDir; varying float life;
        void main(){
          vec4 mv=modelViewMatrix*vec4(position,1.);
          n=normalMatrix*normal; viewDir=-mv.xyz;life=age;
          gl_Position=projectionMatrix*mv;
        }`,
      fragmentShader:`uniform vec3 tint; varying vec3 n; varying vec3 viewDir; varying float life;
        void main(){
          float radial=max(0.,dot(normalize(n),normalize(viewDir)));
          float grain=fract(sin(dot(floor(gl_FragCoord.xy),vec2(12.9898,78.233)))*4375.5453);
          float mist=(.44+.56*grain)*pow(radial,1.6)*(1.-smoothstep(.025,.28,life));
          gl_FragColor=vec4(tint, mist*.85);
        }`
    }):mat(profile.color,.72);
    this.jet=new T.Mesh(g,jetMaterial);
    this.jet.name=this.spray?'Atomized spray plume':'Continuous discharge';
    this.jet.frustumCulled=false;this.jet.renderOrder=4;
    this.jet.material.side=T.DoubleSide;this.jet.material.forceSinglePass=true;
    this.rim=profile.wide?new RimFlow(group,jetMaterial,this.segments):null;
    const poolGeometry=new T.SphereGeometry(1,72,16);
    const pos=poolGeometry.attributes.position;
    for(let i=0;i<pos.count;++i) {
      const phi=Math.atan2(pos.getZ(i),pos.getX(i));
      const scale=1+.043*Math.sin(3*phi+.24)+.026*Math.cos(5*phi-.17)+.017*Math.sin(8*phi+.4);
      pos.setXYZ(i,pos.getX(i)*scale,pos.getY(i),pos.getZ(i)*scale);
    }
    poolGeometry.computeVertexNormals();
    const film=adopt(mat(profile.color,.47,.14),hook(profile.wide?'shallow-film':'wet-film',shader=>{
      if(profile.wide){
        // A trace of water under a resting bowl has negligible optical
        // thickness. Fade it before its depth rounds to the tabletop's.
        shader.vertexShader='varying float filmY;\n'+shader.vertexShader.replace('#include <project_vertex>',
          '#include <project_vertex>\n filmY=(modelMatrix*vec4(transformed,1.)).y;');
        shader.fragmentShader='varying float filmY;\n'+shader.fragmentShader.replace('#include <opaque_fragment>',
          'diffuseColor.a *= smoothstep(.000028,.00013,filmY);\n #include <opaque_fragment>');
      }
      shader.fragmentShader=shader.fragmentShader.replace('#include <opaque_fragment>',`
        outgoingLight = totalDiffuse * .78 + min(totalSpecular, vec3(.18));
        #include <opaque_fragment>`);
    }));
    this.pool=new T.Mesh(poolGeometry,film);
    this.pool.name='Collected film';this.pool.renderOrder=1;
    this.ripple=new T.Mesh(new T.TorusGeometry(1,.019,6,56),mat('#effcff',.65));
    this.ripple.rotation.x=-Math.PI*.5;this.ripple.renderOrder=2;
    group.add(this.jet,this.pool,this.ripple);this.reset();
  }
  reset(){
    resetFilm(this);
    if(this.rim)this.rim.active=this.rim.mesh.visible=false;
    this.samples=[];this.deposited=0;this.elapsed=0;
    this.jet.visible=this.pool.visible=this.ripple.visible=false;
    this.origin=null;this.vel=null;this.lastFlow=0;this.lastHit=-1;
  }
  step(dt,origin,velocity,flow,play){
    const prev=this.samples.length, n=Math.max(1,Math.ceil(dt/.007));
    this.elapsed+=dt;
    for(const s of this.samples)s.age+=dt;
    if(flow>0){
      for(let j=1;j<=n;++j){
        const k=j/n, pos=(this.lastFlow?this.origin:origin).clone().lerp(origin,k);
        const vel=(this.vel??velocity).clone().lerp(velocity,k);
        this.samples.unshift({pos,vel,amount:flow*dt/n,flow,age:dt*(1-k)});
      }
    }
    this.origin=origin;this.vel=velocity;this.lastFlow=flow;
    const {world,item:{body,bvh}}=play,inv=world.clone().invert();
    const localMouth=origin.clone().applyMatrix4(inv);
    const delta=V(),normal=V(),point=V(),speedAtWall=V();
    if(!this.samples.length && !prev && this.elapsed-this.lastHit>.46)return guardFilm(this,play);
    let left=0,impact=null;
    for(const s of this.samples){
      const {age:t,pos,vel}=s;
      let step=s.at?dt:t;
      const a=s.at??=pos.clone();
      if(this.rim && a.y>.0007 && a.y+vel.y*step-.5*gravity*step*step<.0007){
        // Stop at the first impact, even when the next step would overshoot
        // the table by several mm.
        step=(vel.y+Math.sqrt(vel.y*vel.y+2*gravity*(a.y-.0007)))/gravity;
      }
      a.addScaledVector(vel,step);a.y-=.5*gravity*step*step;vel.y-=gravity*step;
      const speed=Math.max(.065,vel.length());
      s.radius=this.spray ? .0008+.145*speed*t : Math.sqrt(s.flow*1e-6/(Math.PI*speed));
      const before=s.local??localMouth;
      point.copy(a).applyMatrix4(inv);
      delta.subVectors(point,before);
      const travel=delta.length();
      let struck=false;
      // Test the motion in the moving vessel frame. Crossing a narrow neck
      // between frames must register even if the end point is in open air.
      if(travel>.00001 && travel>=(s.clearance??0)-s.radius){
        delta.divideScalar(travel);
        const hit=bvh.ray(before.x,before.y,before.z,delta.x,delta.y,delta.z,travel);
        if(hit<travel){
          normal.set(bvh.nx,bvh.ny,bvh.nz);
          if(normal.dot(delta)>0)normal.negate();
          point.copy(before).addScaledVector(delta,hit).addScaledVector(normal,.00024);
          struck=true;
        }
      }
      // Resolve contact, then remove the incoming normal velocity relative
      // to the wall. Keep the tangential component so liquid runs down it.
      const margin=Math.min(.0013,s.radius*.32)+.00016;
      let gap;
      for(let j=0;j<4;j++){
        gap=bvh.distance(point.x,point.y,point.z,.055);
        if(gap>=margin)break;
        normal.set(bvh.nx,bvh.ny,bvh.nz);
        point.addScaledVector(normal,margin-gap+.00002);struck=true;
      }
      if(struck){
        a.copy(point).applyMatrix4(world);
        normal.transformDirection(world);
        speedAtWall.subVectors(a,body.x).cross(body.w).negate().add(body.v);
        const inward=delta.subVectors(vel,speedAtWall).dot(normal);
        if(inward<0)vel.addScaledVector(normal,-inward);
        gap=bvh.distance(point.x,point.y,point.z,.055);
      }
      s.local??=V();s.local.copy(point);s.clearance=gap;
      s.radius=Math.min(s.radius,Math.max(0,gap-.0001)*.90);
      if(a.y<.000700001){
        a.y=.0007;
        if(this.rim && left && !impact){
          s.local.copy(a).applyMatrix4(inv);
          s.clearance=bvh.distance(s.local.x,s.local.y,s.local.z,.055);
          impact=s;
        }
        this.deposited+=s.amount;
        this.pool.position.lerp(a,s.amount/this.deposited);
        this.lastHit=this.elapsed;this.ripple.position.copy(a);
      }else{
        this.samples[left++]=s;
      }
    }
    this.samples.length=left;
    if (this.deposited>0){
      const r=Math.sqrt(this.deposited*1e-6/(Math.PI*(this.spray ? .00015 : .0026)));
      this.pool.visible=true;this.pool.position.y=.0009;this.pool.scale.set(1.09*r,.00085,.92*r);
      const age=this.elapsed-this.lastHit, phase=((this.lastHit+.33*age)*3.6)%1;
      this.ripple.visible=age<.35&&r>.006&&!this.spray;
      this.ripple.scale.setScalar(Math.min(r,.005+.025*phase));
      this.ripple.position.y=.00162;
      this.ripple.material.opacity=.54*(1-phase)*(1-smoothstep(age,0,.35));
    }
    // Retain the last cross-section for rendering this frame only. Its
    // water is already in the film and must never be integrated twice.
    if(impact && impact.age>this.samples[left-1].age)this.samples.push(impact);
    this.draw(bvh);
    this.samples.length=left;
    this.rim?.draw(this.jet,world);
    return guardFilm(this,play)||left>0||prev>0||this.ripple.visible;
  }
  draw(bvh){
    const count=Math.min(this.samples.length,this.rings);
    this.jet.visible=count>=2;if(count<2)return;
    const g=this.jet.geometry,p=g.attributes.position,n=g.attributes.normal;
    const tangent=V(),a=V(),b=V(0,0,1),radial=V(),point=V();
    // A strip spans two cross sections. Bound the width of the whole
    // connection using the 1-Lipschitz distance to the triangle mesh. Split
    // away from the nozzle if a fast turn puts the shell between samples.
    const safe=(x,y,dx,dy,r,depth)=>{
      const d=x.distanceTo(y), lower=(dx+dy-d)*.5;
      if(lower>=r||depth===0)return lower;
      const mid=x.clone().lerp(y,.5);
      const dm=bvh.distance(mid.x,mid.y,mid.z,.055);
      if(dm<=.00008)return 0;
      return Math.min(safe(x,mid,dx,dm,r,depth-1),safe(mid,y,dm,dy,r,depth-1));
    };
    let end=0;
    const width=this.segments*6;
    for(let i=1;i<count;i++){
      const x=this.samples[i-1],y=this.samples[i];
      if(y.age-x.age>.012||x.clearance<.00008||y.clearance<.00008)continue;
      const radius=safe(x.local,y.local,x.clearance,y.clearance,Math.max(x.radius,y.radius)*1.06+.00008,4);
      if(radius<=.00008)continue;
      const bound=(radius-.00006)/1.05;
      x.radius=Math.min(x.radius,bound);y.radius=Math.min(y.radius,bound);
      g.index.array.set(this.strips.subarray((i-1)*width,i*width),end);end+=width;
    }
    g.index.clearUpdateRanges();g.index.addUpdateRange(0,end);g.index.needsUpdate=true;
    let at=0;
    for(let i=0;i<count;++i){
      const s=this.samples[i];
      tangent.subVectors(this.samples[Math.min(count-1,i+1)].at,this.samples[Math.max(0,i-1)].at).normalize();
      if(i===0&&this.rim?.active){
        tangent.copy(this.rim.axis);b.copy(this.rim.side);
      }else if(Math.abs(b.dot(tangent))>.97)b.set(1,0,0);
      a.crossVectors(b,tangent).normalize();b.crossVectors(tangent,a).normalize();
      const wave=this.spray?1:.99+.042*Math.sin((this.elapsed-s.age)*44);
      const r=i===0&&this.rim?.active ? Math.min(this.rim.radius,s.radius) :
        wave*s.radius*(i===0&&!this.lastFlow ? .08 : 1);
      for(let j=0;j<this.segments;++j){
        const phi=j*2*Math.PI/this.segments;
        radial.copy(a).multiplyScalar(Math.cos(phi)).addScaledVector(b,Math.sin(phi));
        point.copy(s.at).addScaledVector(radial,r);
        // Terminate on the support instead of extending the jet below the table.
        point.y=Math.max(.00065,point.y);
        if (this.spray)g.attributes.age.array[at/3]=s.age;
        point.toArray(p.array,at);radial.toArray(n.array,at);at+=3;
      }
    }
    if (this.spray)g.attributes.age.needsUpdate=true;
    g.setDrawRange(0,end);this.jet.visible=end>0;
    for(const attr of [p,n]){attr.clearUpdateRanges();attr.addUpdateRange(0,at);attr.needsUpdate=true;}
  }
}

export class Liquid {
  constructor(spec,root){
    this.data=spec.liquid;
    this.shape=vessel(spec,this.data);
    const s=this.shape, [x,z]=s.center??[0,0];
    const [top,lip]=s.profile.at(-1);
    this.group=new T.Group();
    this.inventory=this.data.volume_ml;
    const soy=this.data.id==='soy16';
    const fill=mat(soy?'#7b3213':s.wide?'#419fc7':s.color,soy?.90:s.wide?.62:s.sealed?.55:.70,soy?.18:.115);
    if(s.wide){fill.clearcoat=.22;fill.specularIntensity=.72;fill.roughness=.15;}
    if(soy){fill.clearcoat=.38;fill.specularIntensity=.65;}
    this.surface=new FreeSurface(s,fill);
    this.surface.mesh.matrixAutoUpdate=false;
    this.group.add(this.surface.mesh);
    this.stream=new Stream(s,this.group);
    prepareVessel(spec.key.replace(/^(capture|kitchen)-/,''),root);
    this.inspect=[];
    root.traverse(mesh=>{
      if(!mesh.isMesh)return;
      if(!spec.collide(mesh)){mesh.visible=false;return;}
      const m=mesh.material;
      if(s.inspect?.test?.(m.name)){
        m.transparent=true;m.depthWrite=false;mesh.renderOrder=3;
        this.inspect.push(m);
      }
    });
    this.outlet=mm(s.nozzle??s.outlet??[x,top,z]);
    this.fixed=!!(s.outlet||s.nozzle);
    this.axis=direction(s.direction,Y.clone());
    this.lip=lip*.001;
    this.radius=s.port.radius_m??(s.radius_mm??lip)*.001;
    this.capacity=this.surface.capacity*1e6;
    this.rho=this.data.density_kg_m3??998.2;
    this.mu=this.data.viscosity_pa_s??.001;
    this.sigma=this.data.surface_tension_n_m??.072;
    this.density=this.rho*1e-6; // kg per mL
    this.emptyMass=this.data.shell_mass_kg??spec.mass-this.inventory*this.density;
    this.waves=new Slosh(this);
    this.reset();
  }
  syncMass(body){
    const mass=this.emptyMass+this.volume*this.density;
    if(body&&mass>.001&&body.mass!==mass){
      body.inertia.multiplyScalar(mass/body.mass);
      body.mass=mass;
    }
  }
  reset(body){
    this.volume=this.inventory;this.syncMass(body);this.targetDeg=0;this.deg=0;this.actualDeg=0;
    this.sloshTime=null;this.flow=0;this.pulse=0;this.armed=false;this.directed=false;this.axisWorld=null;
    this.waves.reset();this.lastBend=V();this.lastRadial=0;
    this.lastNormal=null;this.prevVolume=null;this.stream.reset();
    this.surface.mesh.visible=true;this.shell=0;
    for(const m of this.inspect)m.opacity=1;
  }
  get state(){
    return {initialMl:this.inventory,volumeMl:this.volume,liquidMassKg:this.volume*this.density,spilledMl:this.inventory-this.volume,flowMlS:this.flow,sealed:this.shape.sealed,
      targetDeg:this.targetDeg,actualDeg:this.actualDeg,spray:this.shape.spray,sloshing:this.sloshTime!==null};
  }
  steer(play,dt,hold){
    const s=this.shape;
    if(!this.directed)return;
    if(!this.axisWorld){
      const right=s.tilt?V(...s.tilt).applyQuaternion(play.turn0):V().setFromMatrixColumn(play.studio.camera.matrixWorld,0);
      right.y=0;right.normalize();
      this.axisWorld=V().crossVectors(Y,right).normalize();
    }
    if(play.held>.35&&this.sloshTime!==null){
      this.sloshTime+=dt;
      // Three smooth wrist sweeps. The free surface keeps oscillating after
      // the wrist comes to rest, driven by acceleration rather than this angle.
      const u=Math.min(1,this.sloshTime/4.5);
      this.targetDeg=50*Math.sin(3*Math.PI*u)**2;
      if(u===1){this.targetDeg=0;this.sloshTime=null;}
    }
    if(play.held>.35){
      const t=this.targetDeg-this.deg;
      this.deg+=clamp(t*(1-Math.exp(-dt*6)),-109*dt,109*dt);
      if(Math.abs(this.deg-this.targetDeg)<.02)this.deg=this.targetDeg;
    }
    hold.turn.setFromAxisAngle(this.axisWorld,degToRad(this.deg)).multiply(play.turn0);
    // Keep the shell and the grasp clear of the support at extreme wrist angles.
    const body=play.item.body;
    let low=0;
    const floor=Y.clone().applyQuaternion(hold.turn.clone().invert());
    for(const h of body.hull)low=Math.min(low,h.dot(floor));
    const min=hold.grip.clone().sub(body.com).dot(floor)-low;
    const rise=smoothstep(this.deg,0,55);
    hold.goal.y=Math.max(hold.goal.y,min+rise*.06);
    if(this.armed&&play.held>.45){this.pulse=.42;this.armed=false;}
  }
  update(dt,play){
    const {world,item:{body}}=play, s=this.shape;
    const waves=this.waves, n=waves.step(body,dt,this.volume);
    const vertical=Y.clone().applyQuaternion(body.q);
    this.actualDeg=radToDeg(Math.acos(clamp(vertical.y,-1,1)));
    if (!play.pressed && !body.hold) {
      this.targetDeg=0; this.deg=0; this.axisWorld=null; this.directed=false;this.armed=false;this.sloshTime=null;
    }
    // Expose the fill through opaque sleeves while the vessel is in use,
    // including a plain grab. Restore the original finish once motion dies out.
    const reveal=Math.max(body.hold ? .94 : 0, smoothstep(waves.energy,.008,.10),
      this.directed ? smoothstep(this.actualDeg,2,30) : 0);
    const shell=this.shell;this.shell=T.MathUtils.damp(this.shell,reveal,10,dt);
    for(const m of this.inspect)m.opacity=1-.84*this.shell;
    const drawn=this.surface.mesh;
    drawn.matrix.copy(world);drawn.matrixWorldNeedsUpdate=true;
    const surface=this.surface, rim=this.stream.rim;
    const redraw=!this.lastNormal||n.distanceToSquared(this.lastNormal)>2e-9||this.volume!==this.prevVolume||
      waves.bend.distanceToSquared(this.lastBend)>1e-8||Math.abs(waves.radial-this.lastRadial)>.0001;
    if(redraw)surface.solve(n,clamp(this.volume/this.capacity,0,.9985));
    const lip=this.outlet.clone();
    const downhill=V(-n.x,0,-n.z).normalize();
    if(!this.fixed)lip.addScaledVector(downhill,Math.min(this.lip*.25,Math.max(0,this.lip-this.radius*.75)));
    const level=this.surface.level;
    const port=s.port,theta=degToRad(this.actualDeg);
    const minTilt=port.critical_angle_rad==null?0:port.critical_angle_rad+(port.level_gain_rad??0)*(1-this.volume/this.inventory);
    const sill=rim?.lowest(surface);
    const head=rim?level-sill:port.critical_angle_rad==null?
      level-lip.dot(n)+(s.wide?0:Math.hypot(n.x,n.z)*this.radius*.45):
      port.head_length_m*Math.max(0,Math.sin(theta-minTilt));
    const threshold=this.sigma/(this.rho*gravity*Math.max(.002,this.radius));
    const speed=Math.sqrt(2*gravity*Math.max(0,head-(port.critical_angle_rad==null?threshold:0)));
    const cd=port.Cd??clamp(.69/(1+6*this.mu),.36,.7);
    const area=Math.PI*this.radius*this.radius;
    let q=0;
    if(s.spray){
      q=this.pulse>0?(s.dose_ml??1.15)*Math.min(dt,this.pulse)/(.42*dt):0;
      this.pulse=Math.max(0,this.pulse-dt);
    }else if(!s.sealed&&theta>=minTilt&&head>(port.critical_angle_rad==null?threshold:0)){
      const wet=port.critical_angle_rad==null?smoothstep(head-threshold,0,Math.max(.003,this.radius*1.6)):1;
      q=cd*area*speed*1e6*wet;
    }
    this.flow=s.spray?q:T.MathUtils.damp(this.flow,q,1/(this.data.fluid?.settings?.response_s??.045),dt);
    if(this.flow<.045||s.sealed&&!s.spray||this.volume<=1e-7)this.flow=0;
    if(rim){
      // A receding liquid front cannot continue feeding a dry lip. Liquid
      // already in flight still follows its own path all the way to the table.
      if(head<=threshold)this.flow=0;
      if(this.flow>0){
        const retain=surface.volume(sill)*1e6;
        this.flow=Math.min(this.flow,Math.max(0,this.volume-retain)/dt);
      }
    }
    this.flow=Math.min(this.flow,this.volume/dt);
    this.volume=Math.max(0,this.volume-dt*this.flow);
    this.syncMass(body);
    // Render the post-discharge inventory used by the body and the inspector.
    if(this.flow>0)surface.solve(n,clamp(this.volume/this.capacity,0,.9985));
    if(redraw||this.flow>0){
      drawn.visible=this.volume>.0001;
      if(drawn.visible)surface.draw(waves.bend,waves.radial);
      this.lastNormal=n.clone();this.lastBend.copy(waves.bend);
      this.lastRadial=waves.radial;this.prevVolume=this.volume;
    }
    if(rim)rim.attach(surface,this.flow,downhill,lip,world);
    const origin=lip.applyMatrix4(world);
    const velocity=this.axis.clone().applyQuaternion(body.q).multiplyScalar(s.spray?s.speed_m_s??1.3:Math.min(port.max_speed_mps??1.35,Math.max(.115,speed*.77)));
    if(s.wide) velocity.copy(downhill).applyQuaternion(body.q).multiplyScalar(.25).addScaledVector(vertical,.10);
    if(!s.spray)velocity.addScaledVector(Y,-.048);
    const spin=V().crossVectors(body.w,origin.clone().sub(body.x));
    velocity.add(spin.add(body.v).clampLength(0,.38));
    const moving=this.stream.step(dt,origin,velocity,this.flow,play);
    return moving||redraw||waves.energy>.00025||Math.abs(shell-this.shell)>.0004||this.flow>0;
  }
}
