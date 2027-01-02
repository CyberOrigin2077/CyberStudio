"""Material-coordinate diagnostics for the 3×13×15 bread mesh, independent of the camera.

    python3 stability.py --out out v2=baseline.npz v3=rollout.npz

Only NumPy is needed. Coordinates must be in mm. No simulation input is modified.
"""
from pathlib import Path
import csv,json,argparse,hashlib
import numpy as np

def nrm(x):
    return np.linalg.norm(x,axis=-1)

def rms(x):
    return np.sqrt(np.mean(np.sum(x*x,axis=-1),axis=-1))

def proper_rot(x,y):
    # Match corresponding material points by rotation ONLY. No scale fit.
    u,_,vt=np.linalg.svd(x.swapaxes(-1,-2)@y)
    u[:,:,-1]*=np.linalg.det(u@vt)[:,None]
    return u@vt

def summary(x,ids):
    keep=np.isfinite(x);x=x[keep];ids=ids[keep]
    assert len(x)
    d=dict(zip(('min','p05','median','p95','p99','max'),[float(q) for q in np.percentile(x,[0,5,50,95,99,100])]))
    d.update(mean=float(x.mean()),std=float(x.std()),n=len(x),min_at=int(ids[x.argmin()]),max_at=int(ids[x.argmax()]))
    return d

def edge_turn(e):
    x=e[...,:-1,:];y=e[...,1:,:]
    return np.degrees(np.arctan2(nrm(np.cross(x,y)),np.sum(x*y,axis=-1)))

def sizes(x):
    m=x[:,1]
    ex=np.diff(m,axis=2);ey=np.diff(m,axis=1).swapaxes(1,2)
    lx=nrm(ex);ly=nrm(ey);lt=nrm(np.diff(x,axis=1))
    edges=np.hstack((lx.reshape(len(x),-1),ly.reshape(len(x),-1)))
    turn=np.hstack((edge_turn(ex).reshape(len(x),-1),edge_turn(ey).reshape(len(x),-1)))
    return lx.sum(2).mean(1),ly.sum(2).mean(1),lt.sum(1).mean((1,2)),edges,turn

def tet_volume(x,rest):
    # Recompute all 2,016 tetrahedra, using the same orientation as the simulator.
    ix=np.arange(585).reshape(3,13,15)[:-1,:-1,:-1].ravel()
    t=np.array([[0,1,16,211],[0,16,15,211],[0,15,210,211],[0,210,195,211],[0,195,196,211],[0,196,1,211]])
    ii=(ix[:,None,None]+t[None]).reshape(-1,4).T
    def value(p):
        a,b,c,d=[p[:,i] for i in ii]
        return np.sum((b-a)*np.cross(c-a,d-a),axis=-1)/6.
    base=value(rest[None])
    assert base.min()>0
    v=np.concatenate([value(x[i:i+64]) for i in range(0,len(x),64)])
    return v.sum(1)/base.sum(),(v/base).min(1),base.sum()

def compute(sim,rest,ids):
    assert sim.ndim==3 and sim.shape[1:]==(585,3) and rest.shape==(585,3)
    assert len(ids)==len(sim) and np.all(np.diff(ids)==1)
    assert np.isfinite(sim).all() and np.isfinite(rest).all()
    x=sim.reshape(-1,3,13,15,3)
    g=rest.reshape(1,3,13,15,3)
    w,l,t,E,K=sizes(x);w0,l0,t0,E0,K0=sizes(g)
    stretch=E/E0
    delta=lambda a:np.r_[np.nan,np.abs(np.diff(a))]
    # Align both neighbours to frame i. SVD constrains R to SO(3).
    z=sim-sim.mean(1,keepdims=True)
    R=proper_rot(z[:-1],z[1:])
    left=z[:-1]@R-z[1:]
    right=z[1:]@R.swapaxes(1,2)-z[:-1]
    dd=left[:-1]+right[1:]
    v,minvol,vol0=tet_volume(sim,rest)
    m=dict(material_x_mm=w,material_y_mm=l,thickness_mm=t,
           dx_mm=delta(w),dy_mm=delta(l),dt_mm=delta(t),
           max_abs_xy_change_mm=np.maximum(delta(w),delta(l)),
           widest_relative_change_pct=100*np.maximum(delta(w)/w0,delta(l)/l0),
           total_volume_ratio=v,min_tet_ratio=minvol,
           max_mid_edge_ratio=stretch.max(1),p95_mid_edge_ratio=np.percentile(stretch,95,axis=1),
           mid_edges_over120_pct=(stretch>1.2).mean(1)*100,
           mid_edges_under80_pct=(stretch<.8).mean(1)*100,
           mid_turn_p95_deg=np.percentile(K,95,axis=1),mid_turn_max_deg=K.max(1),
           mid_turn_jump_rms_deg=np.r_[np.nan,np.sqrt(np.mean(np.diff(K,axis=0)**2,axis=1))],
           shape_step_rms_mm=np.r_[np.nan,rms(left)],
           shape_step_max_mm=np.r_[np.nan,nrm(left).max(1)],
           shape_d2_rms_mm=np.r_[np.nan,rms(dd),np.nan],
           shape_d2_max_mm=np.r_[np.nan,nrm(dd).max(1),np.nan])
    J=m['max_abs_xy_change_mm'];M=m['shape_step_max_mm']
    extras=dict(reference_mean_arc_mm=[float(a[0]) for a in (w0,l0,t0)],reference_total_volume_mm3=float(vol0),
        transitions=len(J)-1,xy_jump_over_3mm=int((J>3.).sum()),xy_jump_over_5mm=int((J>5.).sum()),
        xy_jump_over_10mm=int((J>10.).sum()),max_step_over_15mm=int((M>15.).sum()),
        largest_xy_jumps_at=[int(i) for i in ids[1:][np.argsort(J[1:])[::-1][:12]]],
        largest_nonrigid_steps_at=[int(i) for i in ids[1:][np.argsort(M[1:])[::-1][:12]]])
    return m,{**extras,**{k:summary(a,ids) for k,a in m.items()}}

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('replays',nargs='+',help='name=path/to/rollout.npz')
    ap.add_argument('--out',default='.')
    args=ap.parse_args()
    out=Path(args.out);out.mkdir(exist_ok=True,parents=True)
    ids=None;rows={};reports={}
    for item in args.replays:
        name,fn=item.split('=',1)
        q=np.load(fn)
        f=q['ids'];X=q['sim'].astype(float);r=q['rest'].astype(float)
        if ids is None:ids=f
        assert np.array_equal(ids,f)
        m,stat=compute(X,r,ids)
        if 'volume_ratio' in q:
            stat['volume_check_max_diff']=float(np.max(np.abs(m['total_volume_ratio']-q['volume_ratio'])))
        stat['sha256']=hashlib.sha256(Path(fn).read_bytes()).hexdigest()
        rows.update({name+'_'+k:v for k,v in m.items()})
        reports[name]=stat
        print(name,len(f),'frames',int(f[0]),int(f[-1]),'material x/y/thickness baseline',np.round(stat['reference_mean_arc_mm'],3))
        for k in ['material_x_mm','material_y_mm','thickness_mm','dx_mm','dy_mm','max_abs_xy_change_mm','total_volume_ratio','mid_edges_over120_pct','mid_turn_jump_rms_deg','shape_step_rms_mm','shape_d2_rms_mm','shape_step_max_mm','shape_d2_max_mm']:
            s=stat[k];print(f' {k:28s}',np.round([s[p] for p in ('min','median','p95','max')],3),'peak at',s['max_at'])
        print(' >5 mm arc change',stat['xy_jump_over_5mm'],'of',stat['transitions'])
    (out/'stability.json').write_text(json.dumps(reports,indent=2,allow_nan=False))
    with (out/'stability.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f);w.writerow(['frame',*rows])
        for i,t in enumerate(ids):w.writerow([int(t)]+[round(float(v[i]),7) if np.isfinite(v[i]) else '' for v in rows.values()])
if __name__=='__main__':main()
