/*
  Offline contact correction for the 15 x 13 x 3 STRING replay solid.
  Millimetres throughout. Signed crossing tests use +X oriented rays.
  This stage does not use images or tactile amplitudes.
*/
#include <cmath>
#include <vector>
#include <algorithm>
#include <array>
#include <cstdio>
#include <limits>
#include <numeric>
using namespace std;
struct V {
 double x=0,y=0,z=0;
 double operator[](int i)const{return i==0?x:i==1?y:z;}
 V operator+(V b)const{return{x+b.x,y+b.y,z+b.z};}
 V operator-(V b)const{return{x-b.x,y-b.y,z-b.z};}
 V operator*(double t)const{return{x*t,y*t,z*t};}
 V operator/(double t)const{return *this*(1./t);}
 V& operator+=(V b){return *this=*this+b;}
 V& operator-=(V b){return *this=*this-b;}
};
inline double dot(V a,V b){return a.x*b.x+a.y*b.y+a.z*b.z;}
inline double sq(V a){return dot(a,a);}
inline V cross(V a,V b){return {a.y*b.z-a.z*b.y,a.z*b.x-a.x*b.z,a.x*b.y-a.y*b.x};}
inline V unit(V a){return a*(1./sqrt(sq(a)+1.e-20));}
inline V cap(V a,double d){return sq(a)<=d*d?a:unit(a)*d;}
inline V minimum(V a,V b){return {min(a.x,b.x),min(a.y,b.y),min(a.z,b.z)};}
inline V maximum(V a,V b){return {max(a.x,b.x),max(a.y,b.y),max(a.z,b.z)};}
struct Tri {int a,b,c;};
struct Face {
 Tri t;V a,e,f,n,lo,hi,mean;
 Face(const V* x,Tri T):t(T){
   a=x[t.a];V b=x[t.b],c=x[t.c];e=b-a;f=c-a;n=cross(e,f);lo=minimum(a,minimum(b,c));hi=maximum(a,maximum(b,c));mean=(a+b+c)/3.;
 }
 V weights(V p)const{
   V u=p-a;double d1=dot(e,u),d2=dot(f,u);
   if(d1<=0&&d2<=0)return{1.,0.,0.};
   V q=u-e;double d3=dot(e,q),d4=dot(f,q);
   if(d3>=0&&d4<=d3)return{0.,1.,0.};
   double vc=d1*d4-d3*d2;
   if(vc<=0&&d1>=0&&d3<=0){double t=d1/(d1-d3+1e-24);return{1.-t,t,0.};}
   V r=u-f;double d5=dot(e,r),d6=dot(f,r);
   if(d6>=0&&d5<=d6)return{0.,0.,1.};
   double vb=d5*d2-d1*d6;
   if(vb<=0&&d2>=0&&d6<=0){double t=d2/(d2-d6+1e-24);return{1.-t,0.,t};}
   double va=d3*d6-d5*d4;
   if(va<=0&&d4>=d3&&d5>=d6){double t=(d4-d3)/((d4-d3)+(d5-d6)+1e-24);return{0.,1.-t,t};}
   return V{va,vb,vc}/(va+vb+vc+1e-28);
 }
 bool hit(V p)const{
   V u=p-a;
   if(n.x*dot(n,u)>=0.)return false;
   double A=u.y*f.z-u.z*f.y, B=e.y*u.z-e.z*u.y;
   return n.x>0?(A>=0&&B>=0&&A+B<=n.x):(A<=0&&B<=0&&A+B>=n.x);
 }
};
struct Box {
 V lo{1e18,1e18,1e18},hi{-1e18,-1e18,-1e18};
 int l=0,r=0,st=0,en=0;
 void add(const Face &f){lo=minimum(lo,f.lo);hi=maximum(hi,f.hi);}
 double dist2(V p)const{return sq(maximum({},maximum(lo-p,p-hi)));}
 bool crossable(V p)const{return hi.x>p.x&&hi.y>=p.y&&hi.z>=p.z&&lo.y<=p.y&&lo.z<=p.z;}
};
struct Answer{
 int id=-1,inside=0;double d2;V bary,err;
 Answer(double r):d2(r*r){}
 double depth() const{return (inside>0?1:-1)*sqrt(d2);}
};
struct Tree{
 vector<Box> B;vector<Face> F;vector<int> ids;
 void build(const V*x,const Tri*tri,int nt){
   B.reserve(nt);F.reserve(nt);ids.resize(nt);F.clear();iota(ids.begin(),ids.end(),0);
   for(int i=0;i<nt;i++)F.emplace_back(x,tri[i]);
   B.clear();make(0,nt);
 }
 int make(int st,int en){
   int i=B.size();B.emplace_back();Box& b=B[i];b.st=st;b.en=en;
   for(int k=st;k<en;k++)b.add(F[ids[k]]);
   if(en-st<=7)return i;
   V d=b.hi-b.lo;int axis=d.x>=d.y?0:1;if(d.z>d[axis])axis=2;
   int mid=(st+en)/2;
   nth_element(ids.begin()+st,ids.begin()+mid,ids.begin()+en,[&](int a,int c){return F[a].mean[axis]<F[c].mean[axis];});
   b.l=make(st,mid);b.r=make(mid,en);return i;
 }
 void ray(int i,V p,V q,V c,double &hit,V&normal) const {
   auto &b=B[i];
   V d=q-p;
   double u=0,w=hit;
   for(int k=0;k<3;k++){
     double a=(b.lo[k]-p[k])*c[k],z=(b.hi[k]-p[k])*c[k];
     if(a>z)swap(a,z);
     u=max(u,a); w=min(w,z);
     if(u>w)return;
   }
   if(b.l){ray(b.l,p,q,c,hit,normal);ray(b.r,p,q,c,hit,normal);return;}
   for(int j=b.st;j<b.en;j++){
    auto &f=F[ids[j]];
    double den=dot(d,f.n);
    if(den>=-1.e-10)continue;
    V v=p-f.a;double t=-dot(v,f.n)/den;
    if(t<0||t>hit)continue;
    double x=dot(d,cross(v,f.f))/den;
    double y=dot(d,cross(f.e,v))/den;
    if(x<0||y<0||x+y>1)continue;
    hit=t;normal=unit(f.n);
   }
 }
 void refit(const V* x){
   for(auto &f:F)f=Face(x,f.t);
   for(int i=int(B.size())-1;i>=0;--i){
     auto& b=B[i];if(b.l){b.lo=minimum(B[b.l].lo,B[b.r].lo);b.hi=maximum(B[b.l].hi,B[b.r].hi);}
     else{b.lo={1e18,1e18,1e18};b.hi={-1e18,-1e18,-1e18};for(int j=b.st;j<b.en;j++)b.add(F[ids[j]]);}
   }
 }
 void query(int i,V p,Answer&ans)const{
   const Box& b=B[i];bool ray=b.crossable(p);if(!ray&&b.dist2(p)>ans.d2)return;
   if(b.l){
     int k=b.l,l=b.r;if(B[k].dist2(p)>B[l].dist2(p))swap(k,l);
     query(k,p,ans);query(l,p,ans);return;
   }
   for(int j=b.st;j<b.en;j++){
     int k=ids[j];const Face& f=F[k];
     if(ray&&f.hit(p))ans.inside+=f.n.x>0?1:-1;
     if(sq(maximum({},maximum(f.lo-p,p-f.hi)))>ans.d2)continue;
     V w=f.weights(p);V q=p-f.a-f.e*w.y-f.f*w.z;double d=sq(q);
     if(d<ans.d2){ans.d2=d;ans.id=k;ans.bary=w;ans.err=q;}
   }
 }
 Answer find(V p,double r=5.)const{
   Answer a(r);query(0,p,a);
   if(a.id<0&&a.inside>0){a=Answer(100.);query(0,p,a);}
   return a;
 }
};
constexpr int NN=585,NH=778;
struct Tet{int a,b,c,d;double vol;};
struct App{
 const V* init=nullptr;V* x=nullptr;const V *h=nullptr;
 Tree bread,man[2];vector<Tet> T;vector<Tri> bt;vector<int> border;
 vector<pair<int,int>> E;vector<array<int,4>> Q;
 void setup(const V*rest,const int*quads){
   auto tet=[&](int a,int b,int c,int d){
    double vol=dot(rest[b]-rest[a],cross(rest[c]-rest[a],rest[d]-rest[a]));
    T.push_back({a,b,c,d,vol});
   };
   for(int z=0;z<3;z++)for(int j=0;j<13;j++)for(int i=0;i<15;i++){
    int a=i+15*j+195*z,b=a+1,c=a+15,d=a+195,e=c+1,f=d+1,g=d+15,h=g+1;
    if(i==0||j==0||z==0||i==14||j==12||z==2)border.push_back(a);
    if(i<14)E.emplace_back(a,b);
    if(j<12)E.emplace_back(a,c);
    if(z<2)E.emplace_back(a,d);
    if(i<14&&j<12&&z<2){tet(a,b,e,h);tet(a,e,c,h);tet(a,c,g,h);tet(a,g,d,h);tet(a,d,f,h);tet(a,f,b,h);}
   }
   for(int i=0;i<440;i++){
    const int*q=quads+i*4;
    bt.push_back({q[0],q[1],q[2]});bt.push_back({q[0],q[2],q[3]});
    Q.push_back({q[0],q[1],q[2],q[3]});
   }
 }
 void preserve(int count,double limit=.281){
   for(int k=0;k<count;k++){
    int bad=0;
    for(auto t:T){
     V a=x[t.b]-x[t.a],b=x[t.c]-x[t.a],c=x[t.d]-x[t.a];
     V g1=cross(b,c);double v=dot(a,g1);
     if(v>=limit*t.vol)continue;
     V g2=cross(c,a),g3=cross(a,b),g0=(g1+g2+g3)*-1.;
     double l=((limit+.012)*t.vol-v)/(sq(g0)+sq(g1)+sq(g2)+sq(g3)+1e-14);
     x[t.a]+=g0*l;x[t.b]+=g1*l;x[t.c]+=g2*l;x[t.d]+=g3*l;bad++;
    }
    if(!bad)break;
   }
 }
 void init_frame(V*X,const V*original,const V*hands,const Tri*hf,int nhf){
   x=X;init=original;h=hands;
   bread.build(x,bt.data(),bt.size());
   for(int s=0;s<2;s++)man[s].build(h+NH*s,hf+s*nhf,nhf);
 }
 void stats(double* s){
   fill(s,s+12,0.);bread.refit(x);s[8]=1e9;
   for(int v=0;v<NH*2;v++){
    auto a=bread.find(h[v],4);
    if(a.id<0)continue;
    double dep=a.depth();
    s[0]+=dep>0;s[1]+=dep>2;s[2]+=max(0.,dep);s[3]=max(s[3],dep);
    s[10]+=dep>=-2&&dep<=2;
   }
   for(int v:border){
    double dep=max(man[0].find(x[v]).depth(),man[1].find(x[v]).depth());
    s[4]+=dep>0;s[5]+=dep>2;s[6]+=max(0.,dep);s[7]=max(s[7],dep);
   }
   double total=0.,vol=0.;
   for(Tet t:T){
    double v=dot(x[t.b]-x[t.a],cross(x[t.c]-x[t.a],x[t.d]-x[t.a]));
    s[8]=min(s[8],v/t.vol);vol+=v;total+=t.vol;
   }
   s[9]=vol/total;s[11]=border.size();
 }
 // Additional local inequality projection only on near-penetrating surface patches.
 void tighten(int rounds,double margin){
   for(int k=0;k<rounds;++k){
     bread.refit(x);
     V corr[NN]{}; double w[NN]{};
     auto add=[&](int i,V v,double z){corr[i]+=v*z;w[i]+=z;};
     for(int i=0;i<2*NH;i++){
       Answer a=bread.find(h[i],margin);
       if(a.id<0||a.depth()< -margin)continue;
       auto& face=bread.F[a.id];
       V g=a.inside>0?unit(a.err):unit(a.err)*-1.;
       double den=sq(a.bary)+.02;
       V push=g*(min(3.,a.depth()+margin)/den);
       for(int j=0;j<3;j++){
         double b=a.bary[j];int v=j==0?face.t.a:j==1?face.t.b:face.t.c;
         add(v,push*b,.3+b);
       }
     }
     for(int i:border){
       auto a=man[0].find(x[i],margin),b=man[1].find(x[i],margin);if(b.depth()>a.depth())a=b;
       if(a.id<0||a.depth() < -margin)continue;
       add(i,unit(a.err)*((a.inside>0?-1.:1.)*(a.depth()+margin)),2.);
     }
     for(int i=0;i<NN;i++)if(w[i]>0)x[i]+=cap(corr[i]*(.94/(.06+w[i])),1.35);
     preserve(k==rounds-1?185:9,.15);
   }
 }
 void sweep(int rounds,double offset){
   V corr[NN],u[NN],buf[NN];double w[NN];
   V ctr{};
   for(int i=0;i<NN;i++)ctr+=init[i]/NN;
   V plane[NN],normal[NN];bool seen[NN]={};
   for(int i=0;i<NN;i++){
     V a=ctr+V{0.,.28*(init[i].y-ctr.y),-.5}, b=init[i],d=b-a,c=V{1./(d.x+1e-25),1./(d.y+1e-25),1./(d.z+1e-25)};
     double t=1.01;V m{};
     for(int j=0;j<2;j++)man[j].ray(0,a,b,c,t,m);
     if(t>=1.01||t<.22)continue;
     normal[i]=unit(m*.82-unit(d)*.18);
     plane[i]=a+d*t+normal[i]*(offset+.2);
     seen[i]=true;
   }
   const int grow=rounds>4?9:0;
   if(grow>0)for(int i=0;i<NN;i++)x[i]=ctr+(init[i]-ctr)*.28;
   for(int k=-grow;k<rounds;k++){
    double t=1.-.72*max(0,-k-1)/max(grow,1);
    if(k<0)for(int i=0;i<NN;i++)x[i]+=(init[i]-ctr)*(.72/grow);
    auto ref=[&](int i){return ctr+(init[i]-ctr)*t;};
    fill(corr,corr+NN,V{});fill(w,w+NN,0.);
    bread.refit(x);
    auto add=[&](int i,V d,double q){corr[i]+=d*q;w[i]+=q;};
    if(k>=-3)for(int i=0;i<2*NH;i++){
     auto a=bread.find(h[i],offset);
     if(a.id<0)continue;
     double depth=a.depth();
     if(depth< -offset)continue;
     const auto &f=bread.F[a.id];
     V inward=sq(a.err)<1e-12?unit(f.n)*-1.:unit(a.err)*(a.inside>0?1.:-1.);
     V d=inward*min(7.,depth+offset);
     double q=.95;
     add(f.t.a,d,q*a.bary.x);add(f.t.b,d,q*a.bary.y);add(f.t.c,d,q*a.bary.z);
    }
    auto move=[&](V p){
     Answer a=man[0].find(p,offset);Answer b=man[1].find(p,offset);
     if(b.depth()>a.depth())a=b;
     if(a.id<0||a.depth()< -offset)return V{};
     return unit(a.err)*((a.inside>0?-1.:1.)*min(12.,a.depth()+offset));
    };
    for(int i=0;i<NN;i++){
     V c=move(x[i]);if(sq(c)>1.e-12)add(i,c,3.8);
    }
    for(auto q:Q){
     V c=move((x[q[0]]+x[q[1]]+x[q[2]]+x[q[3]])*.25);
     if(sq(c)>1.e-12)for(int i:q)add(i,c,.90);
    }
    for(int i=0;i<NN;i++)u[i]=x[i]-ref(i)+corr[i]*(.95/(.2+w[i]));
    // Diffuse a portion of the contact reaction across neighbouring material points.
    for(int pass=0;pass<2;pass++){
     copy(u,u+NN,buf);
     for(auto [i,j]:E){V t=(u[j]-u[i])*(pass==0?.11:.075);buf[i]+=t;buf[j]-=t;}
     for(int i=0;i<NN;i++)u[i]=buf[i];
    }
    for(int i=0;i<NN;i++){
     V v=x[i]-ref(i)+corr[i]*(1.15/(.2+w[i]));
     x[i]=ref(i)+cap((grow>0?v*.64+u[i]*.36:v*.86+u[i]*.14)*.995,42.);
    }
    // Penalize spiky second derivatives on the two in-plane grid axes.
    // Compare to an attenuated reference curvature so genuine folds survive.
    fill(buf,buf+NN,V{});
    auto fair=[&](int i,int stride){
      V dd=x[i-stride]+x[i+stride]-x[i]*2;
      V ref=init[i-stride]+init[i+stride]-init[i]*2;
      V dv=cap(dd-ref*.64,14.)*(grow>0?.017:.004);
      buf[i-stride]-=dv;buf[i]+=dv*2.;buf[i+stride]-=dv;
    };
    for(int i=0;i<NN;i++){
      if(i%15>0&&i%15<14)fair(i,1);
      if((i/15)%13>0&&(i/15)%13<12)fair(i,15);
    }
    for(int i=0;i<NN;i++)x[i]+=buf[i];
    if(grow>0)for(int i=0;i<NN;i++)if(seen[i]){
      double gap=dot(plane[i]-x[i],normal[i]);
      if(gap>0)x[i]+=normal[i]*min(10.,gap*.93);
    }
    preserve(k+1==rounds?160:15,.17*t*t*t);
   }
 }
};
extern "C" void contact(int n,const V*src,V*out,const V* hand,const Tri*hf,int ntri,const V*rest,const int*quads,
                       int it,double margin,double* stats,int nthreads){
 #pragma omp parallel num_threads(nthreads)
 {
  App a;a.setup(rest,quads);
  #pragma omp for schedule(dynamic,4)
  for(int k=0;k<n;k++){
   a.init_frame(out+NN*k,src+NN*k,hand+2*NH*k,hf,ntri);
   if(it>0)a.tighten(it,margin);else if(it<0)a.preserve(240,.17);
   if(stats)a.stats(stats+k*12);
  }
 }
}
