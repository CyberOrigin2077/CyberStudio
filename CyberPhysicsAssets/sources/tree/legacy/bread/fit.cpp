#include <cmath>
#include <algorithm>
#include <vector>
using namespace std;
struct V {
 double x,y,z;
 V operator-(V b) const{return {x-b.x,y-b.y,z-b.z};}
 V operator+(V b) const{return {x+b.x,y+b.y,z+b.z};}
 V operator*(double d) const{return {x*d,y*d,z*d};}
 double dot(V b)const{return x*b.x+y*b.y+z*b.z;}
};
const int W=125,H=100,N=W*H;
struct F{int i,j,k;};
struct Sample{int idx;double d;};
inline double sq(double z){return z*z;}
struct Test{
 V O,X,Y,Z;double f,hz[N],bz[N];int type[N];const V *hand;const double* field;vector<Sample>samples;vector<int> used;
 V project(V p){V q=p-O;double z=q.dot(Z);return {f*q.dot(X)/z+62.5,f*q.dot(Y)/z+50,z};}
 void raster(V a,V b,V c,double*z,int tag){
   V e=b-a,d=c-a;double det=e.x*d.y-d.x*e.y;
   if(abs(det)<1.e-9)return;
   int x0=max(0,int(ceil(min({a.x,b.x,c.x})-.5))),y0=max(0,int(ceil(min({a.y,b.y,c.y})-.5)));
   int x1=min(W-1,int(floor(max({a.x,b.x,c.x})-.5))),y1=min(H-1,int(floor(max({a.y,b.y,c.y})-.5)));
   for(int y=y0;y<=y1;y++)for(int x=x0;x<=x1;x++){double h=x+.5-a.x,t=y+.5-a.y;
    double s=(h*d.y-d.x*t)/det,r=(e.x*t-h*e.y)/det;
    if(s<0||r<0||s+r>1.)continue;
    double depth=a.z+s*e.z+r*d.z;int idx=y*W+x;
    if(z[idx]>depth){if(tag&&z[idx]>1.e4)used.push_back(idx);z[idx]=depth;if(tag)type[idx]=tag;}
   }
 }
 void setup(const V* cam,double lens,const V*h,const F*hf,const V*p,int np,const double*g){
  hand=h;field=g;O=cam[0];X=cam[1];Y=cam[2];Z=cam[3];f=lens;
  fill(hz,hz+N,1e6);fill(bz,bz+N,1e6);
  for(int side=0;side<2;side++){
   V q[778];for(int i=0;i<778;i++)q[i]=project(h[side*778+i]);
   for(int i=0;i<1538;i++){auto t=hf[side*1538+i];raster(q[t.i],q[t.j],q[t.k],hz,0);}
  }
  for(int i=0;i<np;i++){V q=project(p[i]);if(q.y>=0&&q.y<H&&q.x>=0&&q.x<W)samples.push_back({int(q.y)*W+int(q.x),q.z});}
 }
 double score(const double *p,int axis){
  V C{p[0],p[1],p[2]};double r=p[3],b=p[4],a=p[5],k=p[6],tw=p[7];
  double ca=cos(a),sa=sin(a),cb=cos(b),sb=sin(b),cr=cos(r),sr=sin(r);V U{ca*cb,sa*cb,-sb},T{ca*sb*sr-sa*cr,sa*sb*sr+ca*cr,cb*sr},L{ca*sb*cr+sa*sr,sa*sb*cr-ca*sr,cb*cr};
  if(axis==0)swap(U,T);
  double A=axis?62:54,B=axis?54:62,D=7.9;
  auto sinc=[](double a){return abs(a)<.0001?1.:sin(a)/a;};
  double off= B*.5*k*(1./3.-k*k/60.+k*k*k*k/2520.);
  const int M=5,S=13;
  V q[2][M][S];
  for(int i=0;i<M;i++){
   double u=-1+2.*i/(M-1);double theta=tw*u,ct=cos(theta),st=sin(theta);
   for(int j=0;j<S;j++){
    double v=-1+2.*j/(S-1),x=u*(1.-.05*pow(v,6)),y=v*(1.-.05*pow(u,6));
    double ang=k*y,yy=B*y*sinc(ang),zz=B*.5*k*y*y*sq(sinc(.5*ang))-off;
    for(int m=0;m<2;m++){double thick=D*(2*m-1);double Y=yy-thick*sin(ang),Z=zz+thick*cos(ang);
     q[m][i][j]=project(C+U*(A*x)+T*(Y*ct-Z*st)+L*(Y*st+Z*ct));}
   }
  }
  auto quad=[&](V a,V b,V c,V d,int tag){raster(a,b,c,bz,tag);raster(a,c,d,bz,tag);};
  for(int m=0;m<2;m++)for(int i=0;i<M-1;i++)for(int j=0;j<S-1;j++)quad(q[m][i][j],q[m][i+1][j],q[m][i+1][j+1],q[m][i][j+1],1);
  for(int i:{0,M-1})for(int j=0;j<S-1;j++)quad(q[0][i][j],q[1][i][j],q[1][i][j+1],q[0][i][j+1],2);
  for(int j:{0,S-1})for(int i=0;i<M-1;i++)quad(q[0][i][j],q[1][i][j],q[1][i+1][j],q[0][i+1][j],2);
  double stereo=0,coverage=0,inter=0;
  for(auto &s:samples)stereo+=min(22.,abs(bz[s.idx]-s.d));
  for(int i:used){
   if(bz[i]<hz[i]){
    const double *pix=field+i*4;
    double gloves=pix[0],food=pix[1],bg=pix[2],crust=pix[3];
    coverage+=2.3*bg+.8*gloves-1.1*food+(type[i]==2?(1.-crust)*.28-crust*.8:0.);
   }
   bz[i]=1e6;
  }used.clear();
  for(int i=0;i<1556;i+=3){
    V Q=hand[i]-C;double x=Q.dot(U);if(abs(x)>A)continue;
    double y=Q.dot(T),z=Q.dot(L);if(abs(y)>B+9||abs(z)>45)continue;
    double t=tw*x/A,c=cos(t),s=sin(t);double y0=y*c+z*s,z0=z*c-y*s+off;
    double gd=0;if(abs(k)<.005){gd=min(B-abs(y0),D-abs(z0));}
    else{double rad=B/k,phi=atan2(y0/rad,1-z0/rad);gd=min((abs(k)-abs(phi))*abs(rad),D-abs(sqrt(sq(y0)+sq(z0-rad))-abs(rad)));}
    if(gd>0)inter+=min(gd,A-abs(x));
  }
  return stereo/max(105.,double(samples.size()))+coverage*.005+inter*.037;
 }
};
extern "C" void batch(const V*cam,double lens,const V*h,const F*hf,const V*p,int np,const double*g,const double*poses,int n,int axis,double*out){
 Test s;s.setup(cam,lens,h,hf,p,np,g);for(int i=0;i<n;i++)out[i]=s.score(poses+8*i,axis);
}
extern "C" void draw(const V*cam,double lens,const V*h,const F*hf,const V*b,const F*bf,int nb,unsigned char*out){
 Test s;s.setup(cam,lens,h,hf,h,0,nullptr);
 for(int j=0;j<nb;j++){
  auto f=bf[j];s.raster(s.project(b[f.i]),s.project(b[f.j]),s.project(b[f.k]),s.bz,j<672?1:2);
 }
 for(int i=0;i<N;i++)out[i]=s.bz[i]<s.hz[i]?s.type[i]:s.hz[i]<1.e5?3:0;
}
extern "C" void scoreworld(const V*cam,double lens,const V*h,const F*hf,const V*p,int np,const double*g,const V*verts,const F*bf,int nb,int nv,int nf,int edge,int ns,int*idx,double*out){
 Test s;s.setup(cam,lens,h,hf,p,np,g);vector<V>x(nv);
 for(int k=0;k<nf;k++){
  const V* b=verts+k*nv;for(int i=0;i<nv;i++)x[i]=s.project(b[i]);
  for(int j=0;j<nb;j++){auto t=bf[j];s.raster(x[t.i],x[t.j],x[t.k],s.bz,j<edge?1:2);}
  double err=0,cover=0,crust=0,good=0,bad=0,bag=0;
  for(auto &a:s.samples)err+=min(22.,abs(s.bz[a.idx]-a.d));
  for(int i:s.used){
   if(s.bz[i]<s.hz[i]){
    const double *pix=g+i*6;
    double gloves=pix[0],food=pix[1],bg=pix[2],gold=pix[3],loose=pix[4],dist=pix[5];
    cover+=1.65*bg+.70*gloves-.63*food;
    if(s.type[i]==2){crust+=.82*gold+.18*loose;bad+=dist;bag++;}
   }
   s.bz[i]=1e6;
  }
  s.used.clear();
  out[4*k]=err/max(100.,double(s.samples.size()));out[4*k+1]=cover*.005;out[4*k+2]=crust;out[4*k+3]=bad;
 }
}
