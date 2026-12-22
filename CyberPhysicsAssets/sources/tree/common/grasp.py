from final import *
import csv
from scipy.ndimage import maximum_filter1d
def fix(k):
 w=World(k);h=0;s=Hand(k,h);other=Hand(k,1);cam=dict(np.load(k+'/camera.npz'));ids=cam['ids'];N=len(ids)
 f=Path(k+'/qa/surface_audit.csv');rows=list(csv.DictReader(f.open()));r=np.load(k+'/aux/aligned0.npz');x=r['x']-r['d'][:,None]
 x,q=selfclear(s,x,ids);x=clearself(s,x,q,ids)
 v=mult(s.S,x);P=cont(w.d['tray_P']);R=cont(w.d['tray_R']);t=cont((v-P[:,None])@R)
 b=cont(w.d['tray_guard_v']);F=np.ascontiguousarray(w.d['tray_guard_f'],'i')
 direction=unit(cont([[-1.,0.,-.56] if k=='pour' else [0,0,-1.]]))
 normal=cont([0,1,0]);res=np.zeros((N,3),'f');checks=np.zeros(N,'i')
 tpl=cont(np.broadcast_to(b,(N,*b.shape)))
 E.sweep(N,t.shape[1],len(b),len(s.f),len(F),p(t),p(tpl),p(s.f),p(F),1,p(direction),p(normal),-10000,p(res),p(checks),0)
 depth=np.linalg.norm(res,axis=1)
 if depth.max()>200:raise ValueError(ids[depth>200])
 depth=np.maximum(depth,gaussian_filter1d(depth,1.2))
 d=(depth[:,None,None]*direction@R.transpose(0,2,1))[:,0];v=cont(v+d[:,None]);extra=np.zeros_like(d)
 print(k,'support projection mm',np.percentile(depth,[1,10,50,95,100]),flush=True)
 right=np.load(k+'/aux/surface1.npy')*1000
 def parts(sl):
  sur=list(w.surfaces(np.arange(N)[sl]));sur+=[('hand',right[sl],other.f),('tray_guard',cont(b@R[sl].transpose(0,2,1)+P[sl,None]),F)]
  return combined(sur)
 for i in range(0,N,160):
  sl=slice(i,min(N,i+160));vv,ff=parts(sl);extra[sl]=sweep(w,v[sl],s.f,vv,ff)[0]
 print(k,'extra',np.count_nonzero(np.linalg.norm(extra,axis=1)),np.percentile(np.linalg.norm(extra,axis=1),[80,95,100]),flush=True)
 v=cont((v+extra[:,None])*.001);out=np.zeros(N,'i')
 for i in range(0,N,160):
  sl=slice(i,min(N,i+160));vv,ff=parts(sl);out[sl]=hits(v[sl]*1000,s.f,vv,ff,32000)
 ss=hits(v*1000,s.f,lim=32000);print('intersections',ids[out>0],ids[ss>0],flush=True);base=(v*1000@w.n).min(1)-w.base
 assert out.sum()==0 and base.min()>0
 nom=raw(k,h);d+=extra;shift=np.linalg.norm(x[:,:778]+d[:,None]-nom[:,:778],axis=-1)
 def uv(x):
  a=(x-cam['C'][:,None])@cam['E'];return a[:,:,:2]/a[:,:,2:]*700.
 err=np.linalg.norm(uv(x[:,:778]+d[:,None])-uv(nom[:,:778]),axis=-1)
 print('projection delta px',np.round(np.percentile(err,[50,90,100]),1),'min_y gap',base.min(),flush=True)
 for name,val in [('crossing_pairs',out),('self_pairs',ss),('support_gap_mm',base),('correction_mm',np.median(shift,1)),('control_p95_mm',np.percentile(shift,95,1)),('control_max_mm',shift.max(1)),('projection_delta_median_px',np.median(err,1)),('projection_delta_p95_px',np.percentile(err,95,1)),('exact_projection_mm',np.linalg.norm(d,axis=1))]:
  for i,r in enumerate(rows):r['left_'+name]=val[i]
 with f.open('w') as hnd:
  wr=csv.DictWriter(hnd,fieldnames=list(rows[0]));wr.writeheader();wr.writerows(rows)
 np.save(k+'/aux/surface0.npy',v);np.savez(k+'/aux/contact0.npz',control=x,offset=d)
if __name__=='__main__':
 for k in sys.argv[1:]:fix(k)

