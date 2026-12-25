// An inertial free surface, advanced from the velocity at the wet portion of
// the vessel. Units are metres, seconds, kg. No pointer or camera coordinates.
import * as T from '/assets/salon/three.js';
const V=(...p)=>new T.Vector3(...p), up=V(0,1,0), g=9.80665;
const {clamp}=T.MathUtils;
class Mode {
  constructor(){this.x=V();this.v=V();}
  reset(){this.x.setScalar(0);this.v.setScalar(0);}
  step(force,w,damping,dt,limit){
    // Exact underdamped response to constant forcing over the frame. This
    // avoids adding energy or changing damping with the display refresh rate.
    const a=w*damping,b=Math.sqrt(w*w-a*a),e=Math.exp(-a*dt);
    const c=e*Math.cos(b*dt),s=e*Math.sin(b*dt)/b;
    this.x.sub(force);
    const dx=this.x.clone().multiplyScalar(c+a*s).addScaledVector(this.v,s);
    this.v.multiplyScalar(c-a*s).addScaledVector(this.x,-w*w*s);
    this.x.copy(dx).add(force);
    if(this.x.lengthSq()>limit*limit){
      this.x.setLength(limit);
      this.v.addScaledVector(this.x,-Math.max(0,this.v.dot(this.x))/(limit*limit));
    }
    if(this.x.lengthSq()<1e-11 && this.v.lengthSq()<1e-9 && force.lengthSq()<1e-11)this.reset();
  }
}
export class Slosh {
  constructor({shape,rho,mu,sigma,capacity}){
    this.tilt=new Mode(); this.wave=new Mode();
    this.rho=rho;this.mu=mu;this.sigma=sigma;this.capacity=capacity;
    const profile=shape.profile;
    this.center=V((shape.center?.[0]??0)*.001,0,(shape.center?.[1]??0)*.001);
    this.base=profile[0][0]*.001;
    this.height=profile.at(-1)[0]*.001-this.base;
    this.wide=!!shape.wide;
    this.radius=Math.max(...profile.map(([,a,b=a])=>Math.sqrt(a*b)))*.001;
    this.lastV=V(); this.lastW=V(); this.bend=V(); this.normal=V();
    this.reset();
  }
  reset(){
    this.tilt.reset();this.wave.reset();this.lastV.setScalar(0);this.lastW.setScalar(0);
    this.bend.setScalar(0);this.radial=0;this.energy=0;this.normal.copy(up);
  }
  step(body,dt,volume){
    const fraction=clamp(volume/this.capacity,0,1);
    const depth=Math.min(this.height,volume*1e-6/(Math.PI*this.radius**2));
    const offset=this.center.clone();
    offset.y=this.base+.5*depth;
    offset.sub(body.com).applyQuaternion(body.q);
    const omega=body.w,alpha=omega.clone().sub(this.lastW).divideScalar(dt);
    const accel=body.v.clone().sub(this.lastV).divideScalar(dt)
      .add(alpha.cross(offset))
      .add(V().crossVectors(omega,V().crossVectors(omega,offset)));
    this.lastV.copy(body.v); this.lastW.copy(omega);
    // Finite-depth gravity / capillary dispersion. When tilted the wetted
    // length increases, and the first mode slows down along a long bottle.
    const axis=up.clone().applyQuaternion(body.q);
    const span=this.radius+Math.max(0,this.height*.48-this.radius)*(1-axis.y*axis.y);
    const k=(this.wide?Math.PI/2:1.841)/span;
    const effectiveDepth=Math.max(depth,Math.min(this.radius*.12,span*.10));
    const freq=clamp(Math.sqrt((g*k+this.sigma*k**3/this.rho)*Math.tanh(k*effectiveDepth)),5.6,26);
    const damping=clamp(.088+Math.sqrt(this.mu/this.rho)*23+(this.wide?.068:0),.10,.6);
    const weight=clamp(g+accel.y,2.4,24);
    const drive=accel.clone().setY(0).divideScalar(weight).clampLength(0,.62);
    // The upper mode accounts for the change of curvature during reversals.
    // Its symmetric component is excited by a lift or a landing.
    const kick=drive.clone();kick.y=clamp(accel.y/g,-.9,.9);
    this.tilt.step(drive,freq,damping,dt,this.wide?.38:.53);
    this.wave.step(kick,1.88*freq,damping*1.35,dt,.64);
    const inv=body.q.clone().invert();
    const normal=this.normal.copy(up).add(this.tilt.x).normalize().applyQuaternion(inv);
    this.bend.copy(this.wave.x).setY(0).sub(this.tilt.x).multiplyScalar(.72)
      .addScaledVector(this.tilt.v,.32/freq).applyQuaternion(inv).projectOnPlane(normal);
    this.radial=clamp(this.wave.x.y*.58,-.32,.32);
    this.energy=volume<.015?0:Math.max(this.tilt.x.length(),this.tilt.v.length()/freq,
      this.bend.length(),Math.abs(this.radial),this.wave.v.length()/(2*freq));
    if(!fraction)this.energy=0;
    return normal;
  }
}
