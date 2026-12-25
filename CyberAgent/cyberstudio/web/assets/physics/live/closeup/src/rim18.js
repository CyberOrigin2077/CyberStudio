// The rounded lip peaks at 48.3694 mm in the bowl GLB. Every point on the
// opening ring is above that peak and inside the bore. Join only its wet arc
// to the actual leading vertices of the moving jet, in the same world frame.
import * as T from '/assets/salon/three.js';

const V=()=>new T.Vector3();
const rows=6;
export class RimFlow {
  constructor(group,material,segments){
    this.segments=segments;
    this.axis=V();this.side=V();this.up=V();
    this.wet=[];this.active=false;
    const g=new T.BufferGeometry(),idx=[];
    g.setAttribute('position',new T.BufferAttribute(new Float32Array(rows*segments*3),3).setUsage(T.DynamicDrawUsage));
    for(let i=1;i<rows;i++)for(let j=0;j<segments;j++){
      const a=(i-1)*segments+j,b=(i-1)*segments+(j+1)%segments;
      idx.push(a,b,a+segments,b,b+segments,a+segments);
    }
    g.setIndex(idx);
    this.mesh=new T.Mesh(g,material);
    this.mesh.name='Water over rim';this.mesh.frustumCulled=false;
    this.mesh.visible=false;this.mesh.renderOrder=4;
    group.add(this.mesh);
  }

  // Find the low point on the same polygon used for the free surface. A
  // superellipse support point can lie outside the triangulated opening.
  lowest(surface) {
    const {opening,plane}=surface;
    let lo=Infinity;
    for (let i=0;i<opening.length;i++){
      const h=opening[i].dot(plane);
      if(h<lo){lo=h;this.low=i;}
    }
    return lo;
  }

  // Walk from the high side so a wet arc crossing vertex zero remains a
  // single interval. Integrate discharge along the wetted edge. This keeps
  // a shallow sheet centred while the lowest corner switches under slosh.
  attach(surface,flow,downhill,lip,world){
    const {opening:ring,level,plane}=surface;
    const n=ring.length, wet=this.wet;
    this.active=false;this.mesh.visible=false;
    let len=0,weight=0,moment=0;
    wet.length=0;
    if(flow<=0)return;
    for(let j=0;j<n;j++){
      const i=(this.low+n/2+j)%n,a=ring[i],b=ring[(i+1)%n];
      const ha=level-plane.dot(a),hb=level-plane.dot(b);
      if(ha<=0&&hb<=0)continue;
      const start=ha<0?ha/(ha-hb):0,end=hb<0?ha/(ha-hb):1;
      const length=a.distanceTo(b)*(end-start);
      if(length<1e-10)continue;
      wet.push({a,b,start,end,len,length});
      for(let k=0;k<4;k++){
        const u=(k+.5)/4, h=ha+(hb-ha)*(start+(end-start)*u);
        const w=length*Math.max(0,h)**1.5;
        weight+=w;moment+=w*(len+u*length);
      }
      len+=length;
    }
    if(weight<=0){lip.copy(ring[this.low]);return;}
    this.mid=moment/weight;
    this.radius=Math.min(.009,Math.sqrt(flow*1e-6/(Math.PI*.25)));
    this.width=Math.min(this.mid,len-this.mid,this.radius*1.92);
    this.at(this.mid,lip);
    // Guide the film across the roll, then release it along the tangent.
    // The clearance above the lip bounds all connecting faces, not just
    // their centres. The free jet may bend away after its first section.
    lip.addScaledVector(downhill,.00765);
    lip.y+=this.radius+.00006;
    this.axis.copy(downhill).transformDirection(world);
    this.up.set(0,1,0).transformDirection(world);
    this.side.crossVectors(this.axis,this.up).normalize();
    this.active=true;
  }

  at(distance,out){
    for(const q of this.wet){
      if(distance<=q.len+q.length){
        const t=T.MathUtils.clamp((distance-q.len)/q.length,0,1);
        return out.lerpVectors(q.a,q.b,q.start+t*(q.end-q.start));
      }
    }
    const q=this.wet.at(-1);
    return out.lerpVectors(q.a,q.b,q.end);
  }

  draw(jet,world){
    const mesh=this.mesh;
    mesh.visible=false;
    if(!this.active||!jet.visible||jet.geometry.index.getX(0)!==0)return;
    const g=mesh.geometry,p=g.attributes.position,edge=jet.geometry.attributes.position;
    const a=V(),b=V(),v=V();
    for(let j=0;j<this.segments;j++){
      const phi=2*Math.PI*j/this.segments;
      this.at(this.mid+Math.sin(phi)*this.width,a).applyMatrix4(world);
      b.fromBufferAttribute(edge,j);
      for(let i=0;i<rows;i++){
        const t=i/(rows-1);
        v.lerpVectors(a,b,t);
        v.addScaledVector(this.up,this.radius*.33*(1+Math.cos(phi))*t*(1-t));
        v.y=Math.max(.00065,v.y);
        p.setXYZ(i*this.segments+j,v.x,v.y,v.z);
      }
    }
    p.needsUpdate=true;g.computeVertexNormals();mesh.visible=true;
  }
}
