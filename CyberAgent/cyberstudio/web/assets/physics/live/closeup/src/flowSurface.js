// Closed, piecewise-convex cavity in the GLB frame. At every step we solve for
// the plane which encloses the requested liquid volume. Both the volume integral
// and the rendered surface use the same clipped triangles, including the neck.
import * as T from '/assets/salon/three.js';

const sides = 48;
const superPower = (v, e) => Math.sign(v) * Math.pow(Math.abs(v), 2 / e);
const V = () => new T.Vector3();

export class FreeSurface {
  constructor({ profile, center = [0, 0], wide = false }, material) {
    const [x, z] = center.map(v => v * .001), vertices = [], tris = [];
    const face = (a, b, c, strip) => {
      const p = vertices[a], normal = V().subVectors(vertices[b],p).cross(V().subVectors(vertices[c],p)).multiplyScalar(1/6);
      tris.push({a,b,c,strip,normal,base:normal.dot(p),slope:0});
    };
    const ring = (i, j) => i * sides + (j + sides) % sides;
    for (let i=0; i<profile.length; ++i) {
      const [h, rx, rz=rx, e=2] = profile[i];
      for (let j=0; j<sides; ++j) {
        const a = j * Math.PI * 2 / sides;
        vertices.push(new T.Vector3(x+rx*.001*superPower(Math.cos(a),e), h*.001, z+rz*.001*superPower(Math.sin(a),e)));
      }
    }
    const last = profile.length-1, base = vertices.length;
    for (const i of [0,last]) vertices.push(new T.Vector3(x,profile[i][0]*.001,z));
    const normals = vertices.map(V);
    for (let i=0; i<=last; ++i) for (let j=0;j<sides;++j) {
      const id = ring(i,j), b = ring(i,j+1);
      const vertical = V().subVectors(vertices[ring(Math.min(i+1,last),j)],vertices[ring(Math.max(0,i-1),j)]);
      const tangent = V().subVectors(vertices[b],vertices[ring(i,j-1)]);
      normals[id].crossVectors(vertical,tangent).normalize();
      if (i===0) face(base,id,b,0);
      if (i===last) face(base+1,b,id,last-1);
      else {
        const next = ring(i+1,j), far = ring(i+1,j+1);
        face(id,next,b,i); face(next,far,b,i);
      }
    }
    normals[base].set(0,-1,0);normals[base+1].set(0,1,0);
    this.capacity = tris.reduce((a,t)=>a+t.base,0);
    this.vertices=vertices;this.normals=normals;this.tris=tris;
    this.opening=vertices.slice(last*sides,(last+1)*sides);
    this.openingIndex=wide ? base+1 : -1;
    this.projection=new Float64Array(vertices.length);
    this.plane=V();this.level=0;
    // The free face may cross a neck and shoulder at a grazing angle. Use a
    // separate fan per convex stratum, never a single fan through the wall.
    this.patches=Array.from({length:last},()=>({count:0,points:Array.from({length:(sides*4+8)*2},V),mid:V()}));
    this.bands=profile.map(row=>row[0]*.001);
    for(const patch of this.patches)patch.faces=[];
    for(const t of tris){
      t.length=t.normal.length();
      this.patches[t.strip].faces.push(t);
    }
    this.cache=Array.from({length:5},()=>({pos:V(),normal:V()}));
    const geometry=new T.BufferGeometry();
    for (const k of ['position','normal']) geometry.setAttribute(k,new T.BufferAttribute(new Float32Array(tris.length*54+last*72),3).setUsage(T.DynamicDrawUsage));
    this.mesh = new T.Mesh(geometry,material);
    this.mesh.frustumCulled=false;
    this.mesh.name='Free liquid surface';
    this.mesh.renderOrder=1;
    geometry.setDrawRange(0,0);
  }

  // Tetrahedra whose shared apex lies on the cutting plane have no contribution
  // from the cap. Clipping one corner scales its determinant by two edge ratios.
  volume(h) {
    const d=this.projection;
    let sum=0;
    for (const t of this.tris) {
      const a=h-d[t.a], b=h-d[t.b], c=h-d[t.c];
      if (a<=0 && b<=0 && c<=0) continue;
      const whole=t.base-h*t.slope;
      if (a>=0 && b>=0 && c>=0) {sum+=whole;continue;}
      const x=Math.min(a,b,c), z=Math.max(a,b,c), y=a+b+c-x-z;
      sum+=whole*(y<0 ? z*z/((z-x)*(z-y)) : 1-x*x/((x-y)*(x-z)));
    }
    return sum;
  }
  solve(normal, fraction) {
    this.plane.copy(normal);
    let lo=Infinity, hi=-Infinity;
    for (let i=0; i<this.vertices.length; ++i) {
      const d=this.projection[i]=this.vertices[i].dot(normal);
      lo=Math.min(lo,d);hi=Math.max(hi,d);
    }
    for (const t of this.tris)t.slope=t.normal.dot(normal);
    const target=fraction*this.capacity;
    for (let i=0;i<18;++i) {
      const h=(lo+hi)*.5;
      if(this.volume(h)<target)lo=h;else hi=h;
    }
    this.level=.5*(lo+hi);
    return this.level;
  }
  draw(bend=V(),radial=0) {
    const g=this.mesh.geometry,p=g.attributes.position,n=g.attributes.normal;
    const {vertices:v,normals:u,projection:d,level:h,plane:up,cache:buf}=this;
    let at=0;this.maxWaveHeight=0;
    // The closure of an open bowl is a liquid meniscus, not the vertical
    // wall of the vessel. Shade it continuously into the outgoing sheet.
    const meniscus=this.openingIndex<0?null:up.clone().lerp(u[this.openingIndex],.24).normalize();
    const append=(point,normal)=>{point.toArray(p.array,at);normal.toArray(n.array,at);at+=3;};
    for (const patch of this.patches){patch.count=0;patch.mid.set(0,0,0);}
    for (const t of this.tris) {
      const a=t.a,b=t.b,c=t.c,cap=a===this.openingIndex?meniscus:null;
      if (d[a]>=h && d[b]>=h && d[c]>=h)continue;
      if (d[a]<=h && d[b]<=h && d[c]<=h) {
        append(v[a],cap??u[a]);append(v[b],cap??u[b]);append(v[c],cap??u[c]);continue;
      }
      const patch=this.patches[t.strip];
      let count=0;
      // Clipping preserves the original winding. Each cut segment must run in
      // the opposite direction when it becomes the free face's boundary.
      for (let j=0, i=c; j<3; ++j) {
        const k=j===0?a:j===1?b:c;
        if ((d[i]<h)!==(d[k]<h)) {
          const ratio=(h-d[i])/(d[k]-d[i]), r=buf[count++];
          r.pos.lerpVectors(v[i],v[k],ratio);
          if(cap)r.normal.copy(cap);else r.normal.lerpVectors(u[i],u[k],ratio).normalize();
          patch.points[patch.count+(d[i]<h?1:0)].copy(r.pos);
          patch.mid.add(r.pos);
        }
        if (d[k]<h) {
          const r=buf[count++];
          r.pos.copy(v[k]);r.normal.copy(cap??u[k]);
        }
        i=k;
      }
      patch.count+=2;
      for(let j=2;j<count;j++) {
        append(buf[0].pos,buf[0].normal);
        append(buf[j-1].pos,buf[j-1].normal);
        append(buf[j].pos,buf[j].normal);
      }
    }
    // Each stratum also has a straight edge at its interface with the next one.
    // Stitch matching endpoints there. They exist only on intersected rings.
    for (let i=1;i<this.patches.length;++i) {
      let a=null,b=null;
      for (let j=0;j<sides;++j) {
        const k=i*sides+j,l=i*sides+(j+1)%sides;
        if ((d[k]<h)===(d[l]<h))continue;
        const q=V().lerpVectors(v[k],v[l],(h-d[k])/(d[l]-d[k]));
        if(d[k]<h)a=q;else b=q;
      }
      if(!a||!b)continue;
      const below=this.patches[i-1],above=this.patches[i];
      below.points[below.count++].copy(a);below.points[below.count++].copy(b);
      above.points[above.count++].copy(b);above.points[above.count++].copy(a);
      for(const patch of [below,above])patch.mid.add(a).add(b);
    }
    // Keep every boundary vertex on the same clipped shell. Each fan is
    // subdivided into four equal projected areas. Their volume increments
    // cancel analytically. Only the interior of a section can rise or dip.
    const a=V(),b=V(),weighted=V(),edgeMid=V(),innerA=V(),innerB=V(),crest=V();
    const na=V(),nb=V(),nc=V(),nf=V(),across=V(),scratch=V();
    for(let band=0;band<this.patches.length;++band){
      const {mid,points,count,faces}=this.patches[band];
      if(!count)continue;
      mid.multiplyScalar(1/count);
      let gap=Math.min(mid.y-this.bands[band],this.bands[band+1]-mid.y);
      for(const t of faces)if(t.length>0)gap=Math.min(gap,(t.base-t.normal.dot(mid))/t.length);
      let maxR=0,total=0;
      weighted.setScalar(0);
      for(let j=0;j<count;j+=2){
        a.subVectors(points[j],mid);b.subVectors(points[j+1],mid);
        const area=Math.abs(scratch.crossVectors(a,b).dot(up));
        weighted.addScaledVector(points[j],area).addScaledVector(points[j+1],area);
        total+=2*area;maxR=Math.max(maxR,a.lengthSq(),b.lengthSq());
      }
      if(total<1e-14||gap<1e-6||maxR<1e-10){
        for(let j=0;j<count;j+=2){append(mid,up);append(points[j],up);append(points[j+1],up);}
        continue;
      }
      weighted.divideScalar(total);maxR=Math.sqrt(maxR);
      const span=Math.min(gap,maxR),centerHeight=span*radial;
      across.copy(bend).clampLength(0,.8).multiplyScalar(.205*span/maxR);
      crest.copy(mid).addScaledVector(up,centerHeight);
      nc.copy(up).addScaledVector(across,-2).normalize();
      const inner=(o,x,l)=>{
        const dh=across.dot(scratch.subVectors(x,weighted))-centerHeight/6;
        this.maxWaveHeight=Math.max(this.maxWaveHeight,Math.abs(dh),Math.abs(centerHeight));
        // A midpoint can move by at most half the centre's wall clearance.
        o.lerpVectors(mid,x,.5).addScaledVector(up,dh);
        l.copy(nc).addScaledVector(scratch.subVectors(x,mid),2.3*centerHeight/(maxR*maxR)).normalize();
      };
      for(let j=0;j<count;j+=2){
        const x=points[j],y=points[j+1];
        inner(innerA,x,na);inner(innerB,y,nb);edgeMid.lerpVectors(x,y,.5);
        nf.copy(up).addScaledVector(across,1.45).normalize();
        append(crest,nc);append(innerA,na);append(innerB,nb);
        append(innerA,na);append(x,nf);append(edgeMid,nf);
        append(innerA,na);append(edgeMid,nf);append(innerB,nb);
        append(innerB,nb);append(edgeMid,nf);append(y,nf);
      }
    }
    g.setDrawRange(0,at/3);
    for(const a of [p,n]){
      a.clearUpdateRanges();a.addUpdateRange(0,at);a.needsUpdate=true;
    }
  }
}
