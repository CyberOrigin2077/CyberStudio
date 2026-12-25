#include "proj.cpp"
inline Box shift(Box b,V s){return {b.lo+s,b.hi+s};}
bool contact(Tree&A,Tree&B,int i,int j,V s){
 auto&a=A.tree[i];auto&b=B.tree[j];if(!shift(a.box,s).hit(b.box))return false;
 if(a.left<0&&b.left<0){
  for(int k=a.start;k<a.end;k++)for(int l=b.start;l<b.end;l++){
   int x=A.idx[k],y=B.idx[l];if(!shift(A.box[x],s).hit(B.box[y]))continue;
   Tri t=A.tri[x];V a0=A.v[t.i],a1=A.v[t.j],a2=A.v[t.k];
   A.v[t.i]=a0+s;A.v[t.j]=a1+s;A.v[t.k]=a2+s;
   bool z=hit(A,x,B,y);A.v[t.i]=a0;A.v[t.j]=a1;A.v[t.k]=a2;
   if(z)return true;
  }
  return false;
 }
 if(a.left>=0&&(b.left<0||a.end-a.start>=b.end-b.start))
  return contact(A,B,a.left,j,s)||contact(A,B,a.right,j,s);
 return contact(A,B,i,b.left,s)||contact(A,B,i,b.right,s);
}
extern "C" void sweep(int nf,int na,int nb,int fa,int fb,Pt*va,Pt*vb,Tri*ta,Tri*tb,int nd,Pt*dirs,Pt*normal,float base,Pt*offsets,int*checks,int mode){
 #pragma omp parallel num_threads(6)
 {
  Tree a(na,fa),b(nb,fb);V up=normal->get();
  #pragma omp for schedule(dynamic,4)
  for(int i=0;i<nf;i++){
   a.update((float*)(va+i*na),ta);b.update((float*)(vb+i*nb),tb);double low=1e20;
   for(auto v:a.v)low=min(low,dot(v,up)-base);
   auto valid=[&](V step){checks[i]++;return low+dot(step,up)>.045&&!contact(a,b,0,0,step);};
   if(mode==1){
    for(int d=0;d<nd;d++){auto v=dirs[i*nd+d].get();offsets[i*nd+d].set(valid(v)?v:V{1e5,1e5,1e5});}continue;
   }
   V init=up*max(0.,.095-low);if(valid(init)){offsets[i].set(init);continue;}
   double best=1e9;V ans={1.e4,1.e4,1.e4};
   for(int k=0;k<nd;k++){
    V dir=dirs[k].get();double prev=0;
    for(double step=.195;step<min(160.,best+.001);step=min(best,step*1.55+.13)){
     if(valid(init+dir*step)){
      double end=step;
      for(int j=0;j<8&&end-prev>.045;j++){
       double mid=(prev+end)*.5;
       if(valid(init+dir*mid))end=mid;else prev=mid;
      }
      if(end<best){best=end;ans=init+dir*end;if(valid(init+dir*(end+.085)))ans=init+dir*(end+.085);}
      break;
     }
     if(step>=best)break;
     prev=step;
    }
   }
   offsets[i].set(ans);
  }
 }
}

