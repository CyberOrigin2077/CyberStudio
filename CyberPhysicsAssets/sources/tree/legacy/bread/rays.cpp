#include <cmath>
#include <algorithm>
#include <vector>
using namespace std;
struct V { double x,y,z;
 V operator-(const V&r)const{return{x-r.x,y-r.y,z-r.z};}
 V operator+(const V&r)const{return{x+r.x,y+r.y,z+r.z};}
 V operator*(double a)const{return{x*a,y*a,z*a};}
 double dot(V a)const{return x*a.x+y*a.y+z*a.z;}
 V cross(V a)const{return {y*a.z-z*a.y,z*a.x-x*a.z,x*a.y-y*a.x};}
};
extern "C" void intersect(int nt,int np,const V* X,const int* tri,const V* C,const V* P,double* res) {
 vector<V> d(np);V o=C[0];for(int k=0;k<np;k++){d[k]=P[k]-o;res[k*4]=1.e8;res[k*4+1]=-1;}
 for(int i=0;i<nt;i++){
  V a=X[tri[3*i]],e=X[tri[3*i+1]]-a,f=X[tri[3*i+2]]-a,n=e.cross(f);
  double top=n.dot(a-o);if(std::abs(top)<1.e-12)continue;
  V q=o-a,u=q.cross(f),v=e.cross(q);
  for(int k=0;k<np;k++){
   V D=d[k];double den=D.dot(n);
   if(den*top<=0)continue;
   double A=D.dot(u),B=D.dot(v);
   if(den>0 ? (A<0||B<0||A+B>den):(A>0||B>0||A+B<den))continue;
   double z=top/den;if(z<res[4*k]){double*p=res+4*k;p[0]=z;p[1]=i;p[2]=A/den;p[3]=B/den;}
  }
 }
}
