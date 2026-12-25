"""Calibrated, equally weighted inner-workflow outline diagnostic for two or more meshes.
Only the fixed score > 0.15 points of rect_edges.npz are considered. Left calibrated pixel units.
"""
from pathlib import Path
import numpy as np
import argparse,csv,json
def eval_one(d,rows,cam,ids,faces=None):
    f=d['faces'] if 'faces' in d else faces
    x=d['sim'];assert np.array_equal(d['ids'],ids)
    E=np.unique(np.sort(np.concatenate([f[:,[0,1]],f[:,[1,2]],f[:,[2,3]],f[:,[3,0]],f[:,[0,2]]]),1),axis=0)
    R=cam['R'];center=cam['center'];K=cam['K']
    q=(x-center[:,None])@R;assert np.all(q[:,:,2]>0.)
    z=K[:2,2]+q[:,:,:2]/q[:,:,2:]*K[0,0]
    res=np.full(rows.shape[:2],np.nan)
    for k,row in enumerate(rows):
        use=row[:,2]>.15
        if not use.any():continue
        xx,yy,conf,side=row[use].T
        a,b=z[k,E].transpose(1,0,2)
        # Gather only crossing edges for each requested scanline.
        idx,ie=np.where((a[None,:,0]-xx[:,None])*(b[None,:,0]-xx[:,None])<=0)
        ii=abs(a[ie,0]-b[ie,0])>1e-7
        idx=idx[ii];ie=ie[ii]
        y=a[ie,1]+(b[ie,1]-a[ie,1])*(xx[idx]-a[ie,0])/(b[ie,0]-a[ie,0])
        val=np.full_like(yy,np.inf)
        np.minimum.at(val,idx,y*side[idx])
        res[k,use]=(val*side)-yy
    return res

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('replays',nargs='+')
    ap.add_argument('--out',type=Path,default=Path('.'))
    ap.add_argument('--camera',type=Path,default=Path('camera_paths.npz'))
    ap.add_argument('--edges',type=Path,default=Path('rect_edges.npz'))
    args=ap.parse_args()
    cam=np.load(args.camera)
    dd=np.load(args.edges)
    ids=dd['ids'];rows=dd['rows']
    assert np.array_equal(cam['frame'],ids)
    hit=rows[:,:,2]>.15
    total=hit.sum(1)
    valid=total>0
    results=dict(frame=ids,points=total)
    summary={}
    faces=None
    for item in args.replays:
        tag,fn=item.split('=',1)
        d=np.load(fn)
        if 'faces' in d:faces=d['faces']
        raw=eval_one(d,rows,cam,ids,faces)
        absent=np.isinf(raw)
        c=np.clip(np.abs(raw),0,25)
        mass=np.nansum(c,1)
        mean=np.divide(mass,total,out=np.full_like(mass,np.nan),where=valid)
        results[tag+'_miss_count']=absent.sum(1)
        results[tag+'_frame_capped25_px']=mean
        summary[tag]=dict(usable_frames=int(valid.sum()),endpoints=int(hit.sum()),
            missed_endpoints=int(absent.sum()),mean_frame_capped25_px=float(np.nanmean(mean)),
            mean_endpoint_capped25_px=float(np.nanmean(c)),
            median_hit_px=float(np.median(np.abs(raw[np.isfinite(raw)]))),
            hit_mae_px=float(np.mean(np.abs(raw[np.isfinite(raw)]))),
            good_endpoint_fraction_10px=float(np.sum(np.abs(raw)<10)/hit.sum()))
        print(tag,summary[tag])
    args.out.mkdir(exist_ok=True,parents=True)
    (args.out/'outline_summary.json').write_text(json.dumps(summary,indent=2))
    with (args.out/'outline_scores.csv').open('w',newline='',encoding='utf-8-sig') as h:
        w=csv.writer(h);w.writerow(results)
        for i in range(len(ids)):w.writerow([round(v[i],6) if np.isfinite(v[i]) else '' for v in results.values()])
if __name__=='__main__':main()
