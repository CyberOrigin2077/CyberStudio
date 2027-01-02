#include "proj.cpp"
extern "C" void score(int nf,int nv,int nt,Pt*points,Pt*centers,Pt*axes,Pt*offset,float*fld,Pt*start,Pt*shape,float scale,float*rad,float*sum){
 int Y=shape->y,Z=shape->z,X=shape->x;V s0=start->get();
 #pragma omp parallel for num_threads(6) schedule(dynamic,4)
 for(int i=0;i<nf;i++){
  V c=centers[i].get(),x=axes[3*i].get(),y=axes[3*i+1].get(),z=axes[3*i+2].get();
  vector<V> src(nv);
  for(int j=0;j<nv;j++){V v=points[i*nv+j].get()-c;src[j]=(V{dot(x,v),dot(y,v),dot(z,v)}-s0)*scale;}
  for(int t=0;t<nt;t++){
   V d=offset[i*nt+t].get();V dv=V{dot(x,d),dot(y,d),dot(z,d)}*scale;
   double cost=0,peak=0;
   for(int j=0;j<nv;j++){
    V a=src[j]+dv;
    if(a.x<0||a.x>=X-1||a.y<0||a.y>=Y-1||a.z<0||a.z>=Z-1)continue;
    int u=a.x,v=a.y,w=a.z;double r=a.x-u,g=a.y-v,b=a.z-w;auto p=fld+(u*Y+v)*Z+w;
    double val=0;
    for(int f=0;f<2;f++){auto q=p+f*Y*Z;val+=(f?r:1-r)*((1-g)*((1-b)*q[0]+b*q[1])+g*((1-b)*q[Z]+b*q[Z+1]));}
    double h=rad[i*nv+j]-val;
    if(h>0){cost+=h*h;peak=max(h,peak);}
   }
   sum[i*nt+t]+=cost+.82*peak*peak;
  }
 }
}

