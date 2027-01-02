#include <algorithm>
#include <vector>
#include <cmath>
#include <array>
#include <omp.h>
using namespace std;
struct V{
 float x,y,z;
 V operator+(V r)const{return{x+r.x,y+r.y,z+r.z};}
 V operator-(V r)const{return{x-r.x,y-r.y,z-r.z};}
 V operator*(float k)const{return{x*k,y*k,z*k};}
 float dot(V r)const{return x*r.x+y*r.y+z*r.z;}
 float sq()const{return dot(*this);}
 V cross(V r)const{return {y*r.z-z*r.y,z*r.x-x*r.z,x*r.y-y*r.x};}
 V unit()const{return (*this)*(1.f/sqrtf(max(1.e-20f,sq())));}
};
struct Box{
 V low,hi;
 void add(V y){
  low={min(low.x,y.x),min(low.y,y.y),min(low.z,y.z)};
  hi={max(hi.x,y.x),max(hi.y,y.y),max(hi.z,y.z)};
 }
 bool crosses(Box r)const{return (low.y<=r.hi.y&&r.low.y<=hi.y&&low.z<=r.hi.z&&r.low.z<=hi.z&&low.x<=r.hi.x&&r.low.x<=hi.x);}
};
struct Tri{int a,b,c;};
inline bool share(Tri a,Tri b){return a.a==b.a||a.a==b.b||a.a==b.c||a.b==b.a||a.b==b.b||a.b==b.c||a.c==b.a||a.c==b.b||a.c==b.c;}
struct Face{
 V a,b,c,n;
 inline bool hit(V p,V q,float dp,float dq)const{
  if((dp>0&&dq>0)||(dp<0&&dq<0)||fabs(dp-dq)<1.e-15f)return false;
  V x=p+(q-p)*(dp/(dp-dq));
  return (b-a).cross(x-a).dot(n)>=0 && (c-b).cross(x-b).dot(n)>=0 && (a-c).cross(x-c).dot(n)>=0;
 }
 inline bool overlaps(const Face &t)const{
  float x=n.dot(t.a-a),y=n.dot(t.b-a),z=n.dot(t.c-a);
  if((x>0&&y>0&&z>0)||(x<0&&y<0&&z<0))return false;
  float u=t.n.dot(a-t.a),v=t.n.dot(b-t.a),w=t.n.dot(c-t.a);
  if((u>0&&v>0&&w>0)||(u<0&&v<0&&w<0))return false;
  return hit(t.a,t.b,x,y)||hit(t.b,t.c,y,z)||hit(t.c,t.a,z,x)||t.hit(a,b,u,v)||t.hit(b,c,v,w)||t.hit(c,a,w,u);
 }
};
extern "C" void selfcheck(int F,int nv,int n,int npatch,const V*xs,const int*ptr,const int*ind,const float*val,const Tri*tt,const Tri*cg,float skin,V*ds,int*info,float *rec,float *prox,float*local,int mode){
 #pragma omp parallel num_threads(6)
 {
  int nt=npatch*4;
  vector<V>p(n),ns(n),z(nv);vector<Face>faces(nt);vector<Box>bounds(nt),bb(npatch);vector<int>order(npatch);
  vector<float>w(nv);
  #pragma omp for schedule(dynamic,4)
  for(int f=0;f<F;f++){
   const V*X=xs+f*nv;V*D=ds+f*nv;
   int pairs=0,rootpairs=0;
   for(int u=0;u<n;u++){
    V q={};for(int j=ptr[u];j<ptr[u+1];j++)q=q+X[ind[j]]*val[j];p[u]=q;
   }
   if(skin>0){
    fill(ns.begin(),ns.end(),V{});
    for(int j=0;j<nt;j++){auto [a,b,c]=tt[j];V q=(p[b]-p[a]).cross(p[c]-p[a]);ns[a]=ns[a]+q;ns[b]=ns[b]+q;ns[c]=ns[c]+q;}
    for(int i=0;i<n;i++)p[i]=p[i]+ns[i].unit()*skin;
   }
   for(int k=0;k<npatch;k++){
    auto v=p[tt[k*4].a];Box box{v,v};order[k]=k;
    for(int j=k*4;j<k*4+4;j++){
     auto [a,b,c]=tt[j];V x=p[a],y=p[b],z=p[c];Box h{x,x};h.add(y);h.add(z);bounds[j]=h;
     box.add(h.low);box.add(h.hi);
    }
    bb[k]=box;
   }
   sort(order.begin(),order.end(),[&](int i,int j){return bb[i].low.x<bb[j].low.x;});
   fill(z.begin(),z.end(),V{});fill(w.begin(),w.end(),0.f);
   for(int ii=0;ii<npatch;ii++){
    int i=order[ii];auto a=bb[i];
    for(int jj=ii+(mode==2?0:1);jj<npatch;jj++){
     int j=order[jj];auto b=bb[j];if(b.low.x>a.hi.x)break;
     if(!a.crosses(b)||(mode==0&&share(cg[i],cg[j])))continue;
     V delta={};int count=0;
     for(int u=i*4;u<i*4+4;u++){
      if(!bounds[u].crosses(b))continue;
      auto [a0,a1,a2]=tt[u];Face l={p[a0],p[a1],p[a2]};l.n=(l.b-l.a).cross(l.c-l.a);
      for(int v=j*4;v<j*4+4;v++){
       if((i==j&&v<=u)||!bounds[u].crosses(bounds[v])||share(tt[u],tt[v]))continue;
       auto [b0,b1,b2]=tt[v];Face r={p[b0],p[b1],p[b2]};r.n=(r.b-r.a).cross(r.c-r.a);
       if(!l.overlaps(r))continue;
       delta=delta+r.n.unit()-l.n.unit();count++;
      }
     }
     if(count>0){
      if(rec&&rootpairs<1600){
       auto m=rec+(f*1600+rootpairs)*6;
       m[0]=i;m[1]=j;m[2]=count;m[3]=delta.x;m[4]=delta.y;m[5]=delta.z;
      }
      pairs+=count;rootpairs++;
      float hops=1000.f;
      for(int ca:{cg[i].a,cg[i].b,cg[i].c})for(int cb:{cg[j].a,cg[j].b,cg[j].c})hops=min(hops,prox[ca*nv+cb]);
      if(hops<=6){for(int k:{cg[i].a,cg[i].b,cg[i].c,cg[j].a,cg[j].b,cg[j].c})local[f*nv+k]=1.f;continue;}
      V d=delta.unit();float s=sqrtf(float(count));
      for(int k:{cg[i].a,cg[i].b,cg[i].c}){z[k]=z[k]+d*s;w[k]+=s;}
      for(int k:{cg[j].a,cg[j].b,cg[j].c}){z[k]=z[k]-d*s;w[k]+=s;}
     }
    }
   }
   info[2*f]=pairs;info[2*f+1]=rootpairs;
   for(int i=0;i<nv;i++)if(w[i]>0)D[i]=z[i]*(1.f/w[i]);
  }
 }
}
