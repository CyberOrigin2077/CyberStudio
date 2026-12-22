#include "collide.cpp"
#include <omp.h>
inline double d2(V v){return dot(v,v);}
inline V norm(V v){return v*(1./sqrt(max(1.e-24,d2(v))));}
inline double distbox(V p,Box b){
 double sum=0;for(int i=0;i<3;i++){double a=max(b.lo[i]-p[i],p[i]-b.hi[i]);if(a>0)sum+=a*a;}return sum;
}
inline V nearest(V p,V a,V b,V c){
 V ab=b-a,ac=c-a,ap=p-a;
 double d1=dot(ab,ap),d2=dot(ac,ap);
 if(d1<=0&&d2<=0)return a;
 V bp=p-b;double d3=dot(ab,bp),d4=dot(ac,bp);
 if(d3>=0&&d4<=d3)return b;
 double vc=d1*d4-d3*d2;
 if(vc<=0&&d1>=0&&d3<=0)return a+ab*(d1/(d1-d3));
 V cp=p-c;double d5=dot(ab,cp),d6=dot(ac,cp);
 if(d6>=0&&d5<=d6)return c;
 double vb=d5*d2-d1*d6;
 if(vb<=0&&d2>=0&&d6<=0)return a+ac*(d2/(d2-d6));
 double va=d3*d6-d5*d4;
 if(va<=0&&(d4-d3)>=0&&(d5-d6)>=0)return b+(c-b)*((d4-d3)/((d4-d3)+(d5-d6)));
 double f=1./(va+vb+vc);return a+ab*(vb*f)+ac*(vc*f);
}
struct Near{V x;int i;double d;};
void findp(Tree &t,int id,V p,Near &q){
 auto &n=t.tree[id];
 if(n.left<0){
  for(int k=n.start;k<n.end;k++){
   int i=t.idx[k];if(distbox(p,t.box[i])>q.d)continue;
   Tri a=t.tri[i];V x=nearest(p,t.v[a.i],t.v[a.j],t.v[a.k]);double d=d2(x-p);
   if(d<q.d)q={x,i,d};
  }
  return;
 }
 double a=distbox(p,t.tree[n.left].box),b=distbox(p,t.tree[n.right].box);
 if(a<=b){if(a<q.d)findp(t,n.left,p,q);if(b<q.d)findp(t,n.right,p,q);}
 else {if(b<q.d)findp(t,n.right,p,q);if(a<q.d)findp(t,n.left,p,q);}
}
int inside(Tree &t,int id,V p){
 auto &n=t.tree[id];auto &b=n.box;
 if(p.x>b.hi.x||p.y<b.lo.y||p.y>b.hi.y||p.z<b.lo.z||p.z>b.hi.z)return 0;
 if(n.left>=0)return inside(t,n.left,p)+inside(t,n.right,p);
 int count=0;
 for(int k=n.start;k<n.end;k++){
  int i=t.idx[k];Tri a=t.tri[i];V x=t.v[a.i],u=t.v[a.j]-x,v=t.v[a.k]-x,d=p-x;
  double det=u.y*v.z-u.z*v.y;if(fabs(det)<1.e-13)continue;
  double s=(d.y*v.z-d.z*v.y)/det;if(s<0||s>1)continue;
  double r=(d.z*u.y-d.y*u.z)/det;if(r<0||s+r>1)continue;
  if(u.x*s+v.x*r>d.x)count++;
 }
 return count;
}
struct Pt{float x,y,z;V get()const{return {x,y,z};}void set(V p){x=p.x;y=p.y;z=p.z;}};
extern "C" void project(Tree*tt,int nf,int nv,Pt* points,Pt*centers,Pt*axes,float gap,Pt*disps,float*depths){
 auto&t=*tt;Box box=t.tree[0].box;
 #pragma omp parallel for num_threads(6) schedule(dynamic,8)
 for(int i=0;i<nf;i++){
  V c=centers[i].get(),x=axes[3*i].get(),y=axes[3*i+1].get(),z=axes[3*i+2].get();
  for(int j=i*nv;j<(i+1)*nv;j++){
   V v=points[j].get()-c,p{dot(x,v),dot(y,v),dot(z,v)};
   if(distbox(p,box)>gap*gap)continue;
   bool inn=inside(t,0,p)%2;
   if(!inn&&gap<=0)continue;
   Near near={{},-1,inn?1e30:double(gap*gap)};findp(t,0,p,near);
   if(near.i<0)continue;
   double len=sqrt(near.d);double pen=gap+(inn?len:-len);
   if(pen<=depths[j])continue;
   V n=norm(inn?near.x-p:p-near.x);
   if(len<1e-7){Tri a=t.tri[near.i];n=norm(cross(t.v[a.j]-t.v[a.i],t.v[a.k]-t.v[a.i]));}
   disps[j].set((x*n.x+y*n.y+z*n.z)*pen);depths[j]=pen;
  }
 }
}
extern "C" void batchhit(int nf,int na,int nb,int fa,int fb,Pt* va,Pt* vb,Tri*ta,Tri*tb,int limit,int *res){
 #pragma omp parallel num_threads(6)
 {
  Tree a(na,fa), b(nb,fb);vector<Pair> out(limit);
  #pragma omp for schedule(dynamic,8)
  for(int i=0;i<nf;i++){
   a.update((float*)(va+i*na),ta);
   if(vb)b.update((float*)(vb+i*nb),tb);
   res[i]=walk(a,vb?b:a,0,0,limit,out.data());
  }
 }
}

