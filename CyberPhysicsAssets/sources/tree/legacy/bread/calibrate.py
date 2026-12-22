"""Fit one triplet of effective STRING XPBD settings for the whole sequence.
All lengths and masses are fixed before this search. The input pose observations are external supports.
"""
from base3 import *
from itertools import product
from time import perf_counter
from scipy.spatial.distance import cdist
D=np.load('guide3.npz');B=D['sim'];rest=D['rest']
# Each active region of the glove maintains a soft grip. The observed placement is also supported weakly throughout.
def weights():
 out=[]
 for k in range(len(B)):
  dd=cdist(B[k],anchors[k].reshape(-1,3))
  q=np.max(np.exp(-.5*(dd/21.)**2)*np.reshape(chn[k]*imrel[k,:,None],-1),1)
  out.append(.70+.79*q+.18*force[k]+.52*np.exp(-.5*(dd.min(1)/22.)**2))
 return np.array(out)
w=weights()
def runparam(X,param,idx):
 comp,dmp,coupling=param
 out=np.empty(X.shape,dtype='d');checks=np.zeros((len(X),4))
 arr=[np.ascontiguousarray(p,np.float64) for p in (rest*1e-3,X*1e-3,w[idx],sph[idx]*1e-3,rad*1e-3)]
 evolve(15,13,3,len(X),len(rad),6,3,*[a.ctypes.data for a in arr],comp,.065,dmp,coupling,out.ctypes.data,checks.ctypes.data)
 return out*1.e3,checks
def widths(Y):
 u=Y.reshape(-1,3,13,15,3)[:,1]
 return np.c_[norm(np.diff(u,axis=2)).sum(2).mean(1),norm(np.diff(u,axis=1)).sum(1).mean(1)]
nom=widths(rest[None])
windows=[139,175,232,311,366,401,486,553,624,747,785,861,899,966,1019,1060,1113,1179,1222,1277,1301,1350,1412,1468,1502,1526,1557,1575,1690,1723,1766]
def evaluate(param):
 a=[];err=[]
 for frame in windows:
  i=frame-128;idx=np.arange(i-6,i+3);x,check=runparam(B[idx],param,idx)
  for m in [-4,-3,-2,-1]:
   k=idx[m];pts=obs(k)
   if len(pts)<30:continue
   p=pts[np.linspace(0,len(pts)-1,min(165,len(pts))).astype(int)]
   err.append(np.nan_to_num(abs(ray_errors(x[m],k,p)),nan=25.).clip(0,25).mean())
  delta=widths(x[4:])-nom
  a.append([np.mean(abs(delta)),np.mean(abs(np.diff(delta,axis=0))),np.mean(abs(check[4:,1]-1)),np.mean(norm(np.diff(x[3:],2,axis=0)))])
 size,jump,vol,motion=np.mean(a,0)
 return dict(compliance=param[0],damping=param[1],coupling=param[2],loss=np.mean(err)+.37*size+.72*jump+4.*vol+.18*motion,ray_mm=np.mean(err),material_size_error=size,width_step=jump,volume_difference=vol,acceleration=motion)
if __name__=='__main__':
 t=perf_counter()
 trials=list(product([.0007,.003,.014,.07,.24],[12.,34.,66.],[.095,.225,.365]))
 with get_context('fork').Pool(5) as pool:results=pool.map(evaluate,trials,chunksize=1)
 best=sorted(results,key=lambda a:a['loss'])[0]
 print('selected',best,flush=True);print('worst',sorted(results,key=lambda a:a['loss'])[-1],flush=True)
 json.dump(dict(selected=best,trials=results,window_centers=windows,reference_xyz_mm=[W0,H0,T0],mass_kg=.065),open('selection.json','w'),indent=2)
 active=tuple(best[n] for n in ['compliance','damping','coupling'])
 x,check=runparam(B,active,slice(None))
 np.savez('forward.npz',sim=x,rest=rest,guide=D['guide'],ids=ids,faces=faces,checks=check,weights=w)
 quick(x,step=6)
 print('elapsed',perf_counter()-t,flush=True)
