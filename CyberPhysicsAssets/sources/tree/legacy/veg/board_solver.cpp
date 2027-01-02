// Discrete inverse dynamics on a sloping support, units mm and original frame.
// Horizontal projections of all surface vertices. A separating axis gives a
// sufficient (conservative) non-intersection certificate in 3D.
#include <cmath>
#include <algorithm>
#include <vector>
#include <cstdio>
using namespace std;
struct v {
 double x,y;
 v operator+(v b)const{return {x+b.x,y+b.y};}
 v operator-(v b)const{return {x-b.x,y-b.y};}
 v operator*(double s)const{return {x*s,y*s};}
 double dot(v b)const{return x*b.x+y*b.y;}
 double len()const{return sqrt(dot(*this));}
 v clip(double h)const{return (*this)*min(1.,h/(len()+1e-12));}
};
struct hit{int a,b,i,j;};
extern "C" void solve(int n,int m,int nd,v* dir,double* ext,int* owner,int* src,int* act,
 v *guide,v *delta,double *invmass, double *lift, double *tall, double brake,v* pos,double *stats){
 vector<v> vel(m),candidate(m),cmd(m),orig(m);
 vector<double> alpha(m);
 vector<hit> cand;
 auto range=[&](int a,int b,v r,v &axis){
  double* A=ext+a*nd*2;double* B=ext+b*nd*2;
  double best=1e6;
  for(int d=0;d<nd;d++){
    double x=r.dot(dir[d]);double hi=A[nd+d]-B[d]-x,lo=B[nd+d]-A[d]+x;
    if(hi<best){axis=dir[d];best=hi;}
    if(lo<best){axis=dir[d]*(-1.);best=lo;}
    if(best<-.35)break;
  }
  return best;
 };
 for(int t=0;t<n;t++){
  int base=t*m;
  for(int k=0;k<m;k++){
   int a=base+k;
   if(owner[a]!=k)continue;
   int j=src[a];
   int prev=(t-1)*m+j;
   v start=t?pos[prev]:guide[a];
   v old=t?vel[j]:v{0,0}; // 2D linear velocity of material station
   if(!t || j!=k){old={0.,0.};}
   v u=guide[a]-start;
   int type=act[a];
   if(type==5){
     if(act[prev]!=5)cmd[k]={0,0};
     else cmd[k]=delta[a]+(u-delta[a]).clip(1.1);
   }else if(type==4){ // rigid remaining body, hand-constrained
     cmd[k]=u.clip(10.);
   }else if(type==3){ // held for the next slice
     auto goal=u.clip(10.);
     cmd[k]=old+(goal-old).clip(2.65);
   }else if(type==1 || type==2){ // contact/guide impulse
     v d=(u*.28+delta[a]*.76).clip(type==2?11.:9.);
     cmd[k]=old+(d-old).clip(type==2?2.46:1.85);
   }else{
     old=old.clip(1.65);double speed=old.len();
     cmd[k]=speed>brake?old*(1.-brake/speed):v{0.,0.};
   }
   if(t>0 && j!=k)cmd[k]={0,0};
   candidate[k]=start+cmd[k];orig[k]=candidate[k];
   alpha[k]=invmass[a]*(type==5?.78:type==4?.008:(type==3?.03:type==1?.42:1.));
  }
  // All potential neighbours with conservative broad-phase radius.
  cand.clear();
  for(int i=0;i<m;i++){
    int a=owner[base+i];if(a<0)continue;
    for(int j=i+1;j<m;j++){
      int b=owner[base+j];if(b<0||a==b)continue;
      if(lift[base+i]>lift[base+j]+tall[base+j]+.14||lift[base+j]>lift[base+i]+tall[base+i]+.14)continue;
      auto r=candidate[b]+delta[base+j+m*n]-candidate[a]-delta[base+i+m*n];
      if(r.dot(r)<115*115)cand.push_back({a,b,i,j});
    }
  }
  for(int iteration=0;iteration<90;iteration++){
   double mx=0;
   for(auto c:cand){
    int a=c.a,b=c.b,i=base+c.i,j=base+c.j;
    v r=candidate[b]+delta[j+m*n]-candidate[a]-delta[i+m*n];
    if(r.dot(r)>90*90)continue;
    v axis;double d=range(i,j,r,axis)+.085;
    if(d<=.0005)continue;
    mx=max(mx,d);
    double ai=alpha[a]/(alpha[a]+alpha[b]);
    candidate[a]=candidate[a]-axis*(d*ai);
    candidate[b]=candidate[b]+axis*(d*(1.-ai));
   }
   if(mx<.002)break;
  }
  for(int i=0;i<m;i++){
    int a=base+i,b=owner[a];
    if(b<0){pos[a]=guide[a];continue;}
    pos[a]=candidate[b]+delta[a+m*n];
    v d=candidate[b]-orig[b];
    stats[a]=d.len();
    if(b==i){
      // Plastic collision and no restitution. Projection is not injected as kinetic energy.
      auto u=cmd[i];double h=d.len();
      if(h>.0001&&u.dot(d)<0)u=u-d*(u.dot(d)/(h*h));
      vel[i]=(act[a]==5?v{0.,0.}:u);
    }
  }
 }
}

