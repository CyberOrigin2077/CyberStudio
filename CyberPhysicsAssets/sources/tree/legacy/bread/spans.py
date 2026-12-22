"""A sparse check of visible bread size and offset on selected RGB images at fixed pixel columns.

    python3 spans.py --out out v2=baseline.npz v3=rollout.npz

Uses only numpy and the frozen calibrations/clicks. With --calibration-from . one may regenerate
the 30 calibrated extrinsics and image crop origins from the recording (requires its camera_bread.py,
observations.py, plus data or BREAD_DATA).
"""
import argparse,json,csv
from pathlib import Path
import numpy as np
PATH=Path(__file__).resolve().parent
def prepare(root,ids):
    import sys
    sys.path.insert(0,str(Path(root).resolve()))
    from observations import cam,M,O,C
    mats=cam.T[ids,0]
    np.savez(PATH/'left_camera30.npz',ids=ids,K=cam.INTRINSICS[0],D=cam.D[0],
             A=M@mats[:,:3,:3].swapaxes(1,2),B=np.einsum('nij,j->ni',mats[:,:3,:3],O)+mats[:,:3,3],
             origin=C[ids]-np.array([250.,200.]))
def project(x,cal):
    A,B,K,D,origin=[cal[k] for k in ['A','B','K','D','origin']]
    m=x@A+B[:,None];assert (m[:,:,2]>0).all()
    r=np.linalg.norm(m[:,:,:2],axis=-1)
    th=np.arctan2(r,m[:,:,2])
    z=th*th
    theta=(1+z*(D[0]+z*(D[1]+z*(D[2]+z*D[3]))))*th
    return m[:,:,:2]*(theta/np.maximum(r,1.e-12))[:,:,None]*K[:2]+K[2:]-origin[:,None]

def projected_limits(p,q,cols):
    # Piecewise-linear interpolation over the two rendered triangles of each
    # coarse quad, before subdivision. Ignore the glove for these unoccluded end points.
    edges=np.unique(np.sort(np.concatenate([q[:,[0,1]],q[:,[1,2]],q[:,[2,3]],q[:,[3,0]],q[:,[0,2]]]),1),axis=0)
    a=p[:,edges[:,0]];b=p[:,edges[:,1]]
    x=cols[:,None]
    t=np.divide(x-a[:,:,0],b[:,:,0]-a[:,:,0],out=np.full(a.shape[:2],np.inf),where=(a[:,:,0]!=b[:,:,0]))
    keep=(t>=0)&(t<=1)
    y=np.where(keep,a[:,:,1]+(b[:,:,1]-a[:,:,1])*np.where(keep,t,0.),np.nan)
    assert np.isfinite(y).any(1).all()
    return np.stack([np.nanmin(y,1),np.nanmax(y,1)],1)
def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('replays',nargs='+');ap.add_argument('--out',default='.')
    ap.add_argument('--calibration-from')
    args=ap.parse_args()
    data=np.loadtxt(PATH/'visible_spans.csv',delimiter=',',skiprows=1,dtype=int)
    ids=data[:,0];cols=data[:,1];real=data[:,2:]
    if args.calibration_from:prepare(args.calibration_from,ids)
    cal=np.load(PATH/'left_camera30.npz');assert np.array_equal(cal['ids'],ids)
    out=Path(args.out);out.mkdir(exist_ok=True,parents=True)
    rows=dict(frame=ids,scan_x_px=cols,real_top_px=real[:,0],real_bottom_px=real[:,1],real_span_px=real[:,1]-real[:,0])
    results={}
    for item in args.replays:
        name,fn=item.split('=',1);d=np.load(fn);ix=np.searchsorted(d['ids'],ids)
        assert np.array_equal(d['ids'][ix],ids)
        uv=project(d['sim'][ix].astype(float),cal)
        pred=projected_limits(uv,d['faces'],cols)
        span=pred[:,1]-pred[:,0];delta=span-rows['real_span_px']
        offset=(pred-real).mean(1)
        new=dict(top_px=pred[:,0],bottom_px=pred[:,1],span_px=span,
                 span_abs_error_px=abs(delta),center_abs_error_px=abs(offset),
                 endpoint_abs_error_px=abs(pred-real).mean(1))
        rows.update({name+'_'+k:v for k,v in new.items()})
        results[name]=metrics=dict(samples=len(delta),mean_signed_span_bias_px=float(delta.mean()),
            span_mae_px=float(np.abs(delta).mean()),span_median_abs_error_px=float(np.median(abs(delta))),
            center_mae_px=float(abs(offset).mean()),endpoint_mae_px=float(abs(pred-real).mean()),
            span_mape_pct=float(np.mean(abs(delta)/rows['real_span_px'])*100))
        print(name,json.dumps(metrics,indent=2))
    (out/'span_summary.json').write_text(json.dumps(results,indent=2))
    with (out/'span_check.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.writer(f);writer.writerow(rows)
        for i in range(len(ids)):writer.writerow([round(x[i],5) for x in rows.values()])
if __name__=='__main__':main()
