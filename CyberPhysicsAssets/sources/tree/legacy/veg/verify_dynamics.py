"""Independent geometry audit for both versions. Uses original (not re-associated)
piece IDs for the original scene. Reconstructs the rendered continuous body.
"""
import numpy as np, json,csv
from scipy.ndimage import maximum_filter1d
from scipy.optimize import linear_sum_assignment
import hashlib
f=np.arange(3979);valid=(f>=24)&(f<=3893)
n=len(f);b=29;N=np.array([.0083,1.,.0267]);N/=np.linalg.norm(N)
origin=np.array([-671.,693.1,-450.])
a=np.arange(144)*np.pi/144;directions=np.c_[np.cos(a),np.sin(a)]
# Actual basis of Blender's rotation_difference from +Y to normal.
v=np.cross([0,1,0],N);U=np.array([[0,-v[2],v[1]],[v[2],0,-v[0]],[-v[1],v[0],0]])
boardR=np.eye(3)+U+U@U/(1.+N[1])
V=np.load('../egg/hands.npz')['V'].reshape(n,1556,3)
out={}
def run(path):
 m=dict(np.load(path));p=m['P'].astype(float);q=m['Q'].astype(float);H=m['H'].astype(float);F=m['F'].astype(float)
 vis=m['vis'];ids=m['ids'];wd=m['widths'];cut=m['cut'];dt=519./15625
 c=np.cumsum(wd)-wd*.5;L=wd.sum();ost=np.c_[c,c*0,-22*(c/L)**4+7*np.sin(np.pi*c/L)]
 rem=np.searchsorted(cut[:10],f,side='right');own=np.broadcast_to(np.arange(b),(n,b)).copy()
 for i in range(10):
  ix=np.where(rem==i)[0]
  own[ix,i:11]=i
  p[ix,i:11]=p[ix,i,None,:]+(ost[i:11]-ost[i])@q[ix,i].transpose(0,2,1)
  q[ix,i:11]=q[ix,i,None]
 # Full mesh bounds (faces interpolate linearly inside each surface polygon).
 ext=np.empty((n,b,2,len(a)),dtype='f');low=np.ones_like(vis,float)*1e3;high=low.copy();foot=np.zeros((n,b,2));cen=p.copy()
 for k in range(b):
  rv=m['r_%d'%k].reshape(-1,3).astype(float)
  uq,rev=np.unique(q[:,k].reshape(-1,9),axis=0,return_inverse=True);uq=uq.reshape(-1,3,3)
  count=len(uq);bounds=np.empty((count,2,len(a)));height=np.empty(count);roof=np.empty(count);bmin=np.empty((count,2,2))
  for start in range(0,count,64):
   seg=slice(start,start+64);vv=rv@uq[seg].transpose(0,2,1);uv=vv[:,:,[0,2]]@directions.T
   bounds[seg,0]=uv.min(1);bounds[seg,1]=uv.max(1);height[seg]=(vv@N).min(1);roof[seg]=(vv@N).max(1)
   h=(vv@boardR)[:,:,[0,2]];bmin[seg,0]=h.min(1);bmin[seg,1]=h.max(1)
  ext[:,k]=bounds[rev]
  low[:,k]=(p[:,k]-origin)@N-13.5+height[rev];high[:,k]=(p[:,k]-origin)@N-13.5+roof[rev]
  ctr=((p[:,k]-origin)@boardR)[:,[0,2]]
  foot[:,k]=np.array([401,251.5])-9.-np.abs(ctr[:,None]+bmin[rev]).max(1)
  if k>10:cen[:,k]+=q[:,k]@(rv.mean(0)*(2./3))
 visible=vis&valid[:,None];stand=visible&(own==np.arange(b))
 frame_min=np.where(visible,low,1e6).min(1)
 y=cen[:,:,[0,2]]
 speed=np.linalg.norm(np.diff(y,axis=0,prepend=y[:1]),axis=-1)
 crit=np.zeros((n,b));near=np.full((n,b),1e4)
 for i in range(b):
  for j in range(i+1,b):
   rel=p[:,j,[0,2]]-p[:,i,[0,2]]
   ij=visible[:,i]&visible[:,j]&(own[:,i]!=own[:,j])
   ix=np.flatnonzero(ij&(np.sum(rel*rel,axis=1)<85**2))
   if len(ix):
    d=rel[ix]@directions.T
    pen=np.minimum(ext[ix,i,1]-ext[ix,j,0]-d,ext[ix,j,1]-ext[ix,i,0]+d).min(1)
    pen=np.minimum(pen,np.minimum(high[ix,i]-low[ix,j],high[ix,j]-low[ix,i]))
    crit[ix,i]=np.maximum(crit[ix,i],pen);crit[ix,j]=np.maximum(crit[ix,j],pen)
   distance=np.linalg.norm(y[ij,i]-y[ij,j],axis=1)
   near[ij,i]=np.minimum(near[ij,i],distance);near[ij,j]=np.minimum(near[ij,j],distance)
 # Objective no-manipulation gate. No use of simulated speed or control state.
 # Apply same gate definition to the same slot/frame in the two versions.
 loose=stand&(f[:,None]>=np.r_[cut[:10],cut[9],np.repeat(cut[10:],2)][None]+35)
 hand=np.full_like(near,1e4)
 for k in range(b):
  ix=np.flatnonzero(loose[:,k])
  for j in range(0,len(ix),128):
   t=ix[j:j+128];u=V[t]-cen[t,k,None]
   hand[t,k]=np.sqrt(np.einsum('fvi,fvi->fv',u,u).min(1))
 r=(cen-H[:,None,:])@F
 knife=np.linalg.norm(r-np.clip(r,[51,-38,-1.35],[226,10,1.35]),axis=-1)
 direct=(np.minimum(knife,hand)>65)&loose
 quiet=(maximum_filter1d((~direct).astype('i'),11,axis=0)==0)&(near>68)
 # Remove ambiguous before/after identity links in a matched-cell comparison.
 quiet[1794:,[0,4,5,6,7]]=False
 show=lambda x: np.round(np.asarray(x),6).tolist()
 peak=crit.max(1)
 stats=dict(visible_frame_count=int(valid.sum()),minimum_support_gap_mm=float(low[visible].min()),board_piercing_frame_count=int((frame_min<-.005).sum()),worst_board_frame=int(frame_min.argmin()),minimum_inset_from_flat_board_boundary_mm=float(foot[visible].min()),max_overlap_proxy_mm=float(crit.max()),worst_overlap_proxy_frame=int(peak.argmax()) if peak.max()>.001 else None,overlap_proxy_frames_gt1mm=int((peak>1.).sum()),overlap_proxy_frames_gt0mm=int((peak>.001).sum()),settled_piece_peak_step_mm=float(speed[loose].max()),settled_piece_step_p50_p95_p99_mm=show(np.percentile(speed[loose],[50,95,99])),all_settled_piece_path_mm=float(speed[loose].sum()),all_settled_piece_cell_count=int(loose.sum()),untouched_aggregate_median_p95_p99_step_mm=show(np.percentile(speed[direct],[50,95,99])),untouched_aggregate_path_mm=float(speed[direct].sum()),untouched_aggregate_count=int(direct.sum()),untouched_aggregate_steps_gt0p05mm=int((speed[direct]>.05).sum()),sha256=hashlib.sha256(open(path,'rb').read()).hexdigest())
 return stats,quiet,speed,y,stand,frame_min,peak,loose
A=run('../egg/model.npz');B=run('model.npz')
q=A[1]&B[1]
for side,z in [('before',A),('after',B)]:
 a=z[0];v=z[2][q];a.update(matched_isolated_count=int(q.sum()),matched_isolated_sum_mm=float(v.sum()),matched_isolated_count_over_0p05mm=int((v>.05).sum()),matched_isolated_p95_p99_max_mm=np.percentile(v,[95,99,100]).tolist());out[side]=a;print(side,a,flush=True)
# Spatial agreement with the old model independent of identity permutations.
dist=[]
for t in f[valid]:
 u,v=A[3][t,A[4][t]],B[3][t,B[4][t]]
 d=np.linalg.norm(u[:,None,:]-v[None,:,:],axis=2);ii,jj=linear_sum_assignment(d)
 dist.extend(d[ii,jj].tolist())
out['set_displacement_vs_previous_mm_p50_p90_p99_max']=np.percentile(dist,[50,90,99,100]).tolist()
print('set displacement',out['set_displacement_vs_previous_mm_p50_p90_p99_max'])
out['audit_separating_axis_count']=len(directions)
out['matched_isolated_rule']='Same frame and station in both scenes. Omit reassociated 0,4,5,6,7 after F1794, first 35 frames following each separation and samples nearer than 65 mm to hand vertices or blade bbox over an 11-frame window, or 68 mm to a neighbouring centre. Movement is not part of this mask.'
with open('dynamics_per_frame.csv','w') as file:
 w=csv.writer(file);w.writerow(['frame','old_min_board_gap_mm','new_min_board_gap_mm','old_max_overlap_proxy_mm','new_max_overlap_proxy_mm','matched_isolated_station_count','old_isolated_path_mm','new_isolated_path_mm'])
 for t in f[valid]:w.writerow([t,*[round(float(v),5) for v in [A[5][t],B[5][t],A[6][t],B[6][t]]],int(q[t].sum()),np.round(A[2][t,q[t]].sum(),5),np.round(B[2][t,q[t]].sum(),5)])
info=json.load(open('dynamics.json'));info.update(out);json.dump(info,open('dynamics.json','w'),indent=2)

