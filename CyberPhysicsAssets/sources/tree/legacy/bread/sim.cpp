#include "kernel.hpp"
using namespace rt;
extern "C" void evolve(int nx,int ny,int nz,int F,int S,int passes,int sub,const V* rest,const V* ctrl,const double* weight,const V* bones,
 const double* radii,double compliance,double mass,double damping,double coupled,V* out,double* checks){
  Body obj(nx,ny,nz,rest,compliance,mass);
  obj.run(F,S,passes,sub,ctrl,weight,bones,radii,damping,coupled,out,checks);
}
// First hit of a ray from the calibrated left camera on deformed bread triangles.
// Points, camera origin and grid are in the same millimetre frame.
extern "C" void raydepth(int nt,int np,const V* X,const int* tri,const V* C,const V* P,double* res) {
  vector<double> z(np,1.e9); V o=C[0];vector<V> d(np);
  for(int k=0;k<np;k++)d[k]=P[k]-o;
  for(int i=0;i<nt;i++){
    V a=X[tri[3*i]],e=X[tri[3*i+1]]-a,f=X[tri[3*i+2]]-a;
    V n=cross(e,f);double top=dot(n,a-o);if(std::abs(top)<1.e-12)continue;
    V q=o-a,u=cross(q,f),v=cross(e,q);
    for(int k=0;k<np;k++){
        V D=d[k];double den=dot(D,n);
        if(den*top<=0)continue;
        double A=dot(D,u),B=dot(D,v);
        if(den>0 ? (A<0||B<0||A+B>den):(A>0||B>0||A+B<den))continue;
        z[k]=min(z[k],top/den);
    }
  }
  for(int k=0;k<np;k++)res[k]=z[k]>1.e5?1.e9:(z[k]-1.)*len(d[k]);
}
