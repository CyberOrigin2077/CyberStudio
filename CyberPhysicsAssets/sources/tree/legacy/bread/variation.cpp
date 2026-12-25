#include "gap/contact.cpp"
static thread_local App app;
extern "C" double penalty(V* x,V* g,const V* r,const int* q,double floor,double weight){
 if(app.T.empty())app.setup(r,q);
 double val=0;
 for(auto t:app.T) {
  auto a=x[t.b]-x[t.a],b=x[t.c]-x[t.a],c=x[t.d]-x[t.a],g1=cross(b,c);
  double below=dot(a,g1)/t.vol-floor;
  if(below>=0)continue;
  double lambda=below*weight/t.vol;
  auto g2=cross(c,a),g3=cross(a,b);
  g[t.b]+=g1*lambda;g[t.c]+=g2*lambda;g[t.d]+=g3*lambda;g[t.a]-=(g1+g2+g3)*lambda;
  val+=.5*weight*below*below;
 }
 return val;
}

extern "C" double rigidity(V* x,V* g,const V* base,double edge_k,double accel_k){
 double val=0;
 for(auto [a,b]:app.E){
  V d=x[b]-x[a],e=base[b]-base[a];double length=sqrt(sq(d)+1.e-12);
  double err=length-sqrt(sq(e)+1.e-12);
  double k=(a>=195&&a<390&&b>=195&&b<390)?edge_k*3:edge_k;
  val+=.5*k*err*err;
  V force=d*(k*err/length);
  g[b]+=force;g[a]-=force;
 }
 for(int i=0;i<585;i++){
  V d=x[i]-base[i];double z=max(sq(d)-6.25,0.);
  val+=.25*accel_k*z*z;
  g[i]+=d*(accel_k*z);
 }
 return val;
}
