from tight import *
E=c.CDLL(str(root/'exact.so'));E.sweep.argtypes=[I,I,I,I,I,D,D,D,D,I,D,D,c.c_float,D,D,I];E.sweep.restype=None
def clearself(s,x,q,ids):
 good=np.where(q==0)[0];bad=np.flatnonzero(q)
 if not len(bad):return x
 idx=good[np.argmin(abs(bad[:,None]-good[None]),1)]
 dest=x[idx].copy();v=x[bad].copy()
 # Align the nearest untangled hand with the observed position and orientation.
 a=v[:,:778].mean(1);b=dest[:,:778].mean(1);R=(dest[:,:778]-b[:,None]).transpose(0,2,1)@(v[:,:778]-a[:,None]);U,_,V=np.linalg.svd(R)
 rot=U@V;dest=(dest-b[:,None])@rot+a[:,None]
 for frac in [.02,.05,.10,.18,.30,.48,.7,.90,1.]:
  t=(1.-frac)*v+frac*dest;ok=s.detect(t)[1]==0;x[bad[ok]]=t[ok]
  bad=bad[~ok];v=v[~ok];dest=dest[~ok]
  if not len(bad):break
 assert not len(bad),ids[bad]
 return x
def combined(surface):
 vertices=[];tri=[];n=0
 for j,v,f in surface:
  vertices.append(v);tri.append(f+n);n+=v.shape[1]
 return cont(np.concatenate(vertices,axis=1)),np.ascontiguousarray(np.concatenate(tri,axis=0),'i')
def sweep(w,v,t,b,f,dirs=None):
 if dirs is None:
  u=np.arange(32)+.5;y=u/len(u)*2-1;r=np.sqrt(1-y*y);a=u*2.39996323
  dirs=cont(np.vstack((w.n,np.eye(3),-np.eye(3),np.c_[r*np.cos(a),y,r*np.sin(a)])));mode=0;nd=len(dirs)
  res=np.empty((len(v),3),'f')
 else:
  dirs=cont(dirs);nd=dirs.shape[1];mode=1;res=np.empty_like(dirs)
 checks=np.zeros(len(v),'i');v=cont(v);b=cont(b)
 E.sweep(len(v),v.shape[1],b.shape[1],len(t),len(f),p(v),p(b),p(t),p(f),nd,p(dirs),p(w.n),w.base,p(res),p(checks),mode)
 return res,checks
def solvefull(k):
 w=World(k);c0=dict(np.load(k+'/camera.npz'));ids=c0['ids'];N=len(ids);st=time.time();details={'frame':ids};prev=None
 for h in range(2):
  s=Hand(k,h);z=np.load(k+'/aux/tight%d.npz'%h);x=clearself(s,z['x'],z['q'],ids);v=cont(mult(s.S,x)*.001)*1000;nom=raw(k,h)
  shifts=[];tot=[];allobs={}
  def patches():
   for j in range(0,N,140):
    sl=slice(j,min(j+140,N));sur=list(w.surfaces(np.arange(N)[sl]))
    if h==1:sur.append(('left_hand',prev[sl],tprev))
    b,f=combined(sur);yield sl,b,f
  for sl,b,f in patches():
   d,checks=sweep(w,v[sl],s.f,b,f);shifts.append(d);tot.append(checks)
  d=cont(np.vstack(shifts));print(k,h,'sweeps',np.sum(np.hstack(tot)),'moves',np.count_nonzero(np.linalg.norm(d,axis=-1)),np.round(np.percentile(np.linalg.norm(d,axis=-1),[90,98,100]),2),round(time.time()-st,2),flush=True);assert np.max(abs(d))<200
  g=gaussian_filter1d(d,.92,axis=0)
  R=np.stack([d,g,.6*g+.4*d,1.08*g,np.roll(d,1,0),np.roll(d,-1,0),d*1.05],1)
  for sl,b,f in patches():
   use=(np.linalg.norm(R[sl],axis=-1).max(1)>.001)
   if use.any():
    J=np.flatnonzero(use)+sl.start;alt,_=sweep(w,v[J],s.f,b[use],f,R[J]);err=((alt-g[J,None])**2).sum(-1)+.2*(alt*alt).sum(-1)
    d[J]=alt[np.arange(len(J)),err.argmin(1)]
  v=cont((v+d[:,None])*.001)*1000
  fail=np.zeros(N,bool)
  for sl,b,f in patches():fail[sl]=hits(v[sl],s.f,b,f)>0
  if fail.any():
   for sl,b,f in patches():
    sel=fail[sl];J=np.flatnonzero(sel)+sl.start
    if len(J):
     delta,_=sweep(w,v[J],s.f,b[sel],f);v[J]+=delta[:,None];d[J]+=delta
  # Audit the float32 coordinates exported to the portable animation.
  export=cont(v*.001);v=export*1000;res=np.zeros(N,'i')
  for sl,b,f in patches():res[sl]=hits(v[sl],s.f,b,f,32768)
  base=(v@w.n).min(1)-w.base
  selfhits=hits(v,s.f,lim=8192)
  shift=np.linalg.norm(x[:,:778]+d[:,None]-nom[:,:778],axis=-1);med=np.median(shift,1)
  def uv(x):
   a=(x-c0['C'][:,None])@c0['E'];return a[:,:,:2]/a[:,:,2:]*700.
  err=np.linalg.norm(uv(x[:,:778]+d[:,None])-uv(nom[:,:778]),axis=-1)
  print('verify',k,h,'cross/self',int(res.sum()),int(selfhits.sum()),ids[(res+selfhits)>0][:15],'plane_min',round(float(base.min()),4),'delta_mm',np.round(np.percentile(shift,[50,95,100]),1),'px',np.round(np.percentile(err,[50,95,100]),1),round(time.time()-st,1),flush=True)
  for name,val in [('crossing_pairs',res),('self_pairs',selfhits),('support_gap_mm',base),('correction_mm',med),('control_p95_mm',np.percentile(shift,95,1)),('control_max_mm',shift.max(1)),('projection_delta_median_px',np.median(err,1)),('projection_delta_p95_px',np.percentile(err,95,1)),('exact_projection_mm',np.linalg.norm(d,axis=1))]:details[('right_' if h else 'left_')+name]=val
  np.save(k+'/aux/surface%d.npy'%h,export);np.savez(k+'/aux/contact%d.npz'%h,control=x,offset=d)
  prev=v;tprev=s.f
 import csv
 with open(k+'/qa/surface_audit.csv','w') as ff:
  r=csv.writer(ff);r.writerow(details.keys());r.writerows(zip(*details.values()))
if __name__=='__main__':
 for k in sys.argv[1:]:solvefull(k)

