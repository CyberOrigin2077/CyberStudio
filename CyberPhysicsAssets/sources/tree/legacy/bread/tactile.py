"""Framewise bilateral ADC activity, no physical force calibration.
Run: python tactile.py [path/to/03_processed] [path/to/tactile.npz]. NumPy only.
The supplied nearest-channel samples are already mapped to the front clock.
"""
from pathlib import Path
import sys
import numpy as np


def runs(mask):
    return np.flatnonzero(np.diff(np.r_[0, mask.astype(np.int8), 0])).reshape(-1, 2)


def filtered(sig, valid):
    # Centred filter within each contiguous segment. Invalid spans are never bridged.
    out = np.full_like(sig, np.nan)
    kernel = np.exp(-0.5 * (np.arange(-4, 5) / 1.1)**2)
    kernel /= kernel.sum()
    for start, stop in runs(valid):
        x = np.pad(sig[start:stop], 1, mode='edge')
        m = np.median([x[:-2], x[1:-1], x[2:]], axis=0)
        out[start:stop] = np.convolve(np.pad(m, 4, mode='edge'), kernel, mode='valid')
    return out


def phases(x, ok, on=.23, off=.13):
    # -1 missing, 0 low/unknown, 1 increasing, 2 elevated steady, 3 decreasing.
    active = np.zeros(len(x), bool)
    for a,b in runs(ok):
        started = False
        for k in range(a,b):
            started = x[k] >= (off if started else on)
            active[k] = started
    for a,b in runs(active):
        if b-a < 3:
            active[a:b] = False
    phase = np.where(ok, 0, -1).astype(np.int8)
    for a,b in runs(active):
        slope = np.gradient(x[a:b])
        phase[a:b] = np.where(slope>.015, 1, np.where(slope<-.015, 3, 2))
    return active,phase


def process(src, dst):
    src,dst=Path(src),Path(dst)
    t=np.load(src/'tactile_front.npz',allow_pickle=False)
    m=np.load(src/'dual_C_front.npz',allow_pickle=False)
    ts=t['timestamp_ns']; sec=(ts-ts[0])/1e9; n=len(ts)
    assert np.array_equal(ts,m['timestamp_ns']) and np.all(np.diff(ts)>0)
    assert t['hand_order'].tolist()==m['hand_order'].tolist()==['left','right']
    adc=t['adc']; vi=t['valid']; raw_dt=(t['sample_ns']-ts[:,None,None])
    show=m['show'].astype(bool)
    arrays=dict(timestamp_ns=ts,frame=m['frame'],time_s=sec,t=sec,
                hand_order=t['hand_order'],channel=t['channel'],raw_adc=adc,
                mano_valid=show,mano_observed=m['observed'],mano_filled=m['is_filled'],
                mano_low_confidence=m['low_confidence'])
    J=m['joints_world_mm'].astype(float);J[~show]=np.nan
    aperture=np.linalg.norm(J[:,:,4]-J[:,:,8],axis=-1)
    extension=np.linalg.norm(J[:,:,[8,12,16,20]]-J[:,:,0:1],axis=-1).mean(2)
    medlen=np.linalg.norm(J[:,:,12]-J[:,:,0],axis=-1)
    arrays.update(thumb_index_mm=aperture,mean_finger_reach_mm=extension,middle_reach_mm=medlen,
                  wrist_sep_mm=np.linalg.norm(J[:,0,0]-J[:,1,0],axis=-1))
    mask=vi.copy()
    result=np.full((n,2),np.nan)
    active=np.zeros_like(result,bool);phase=np.full(result.shape,-1,np.int8)
    all_ranges=[]; diagnostics=[]; useflags=[]; per_channel=[]; bases=[]; scales=[]
    partial=np.full((n,2),np.nan); rawscore=np.full((n,2),np.nan)
    windows=[]
    for h,side in enumerate(['cwl','cwr']):
        orig=np.loadtxt(src/'sensors'/('tactile_'+side+'.csv'),delimiter=',',skiprows=1,dtype=np.int64)
        bit=1<<np.arange(11)
        sat=(orig[:,5,None]&bit)!=0
        valid=((orig[:,4,None]&bit)!=0)&~sat
        rr=t['source_row'][:,h,:]
        ids,channels=np.nonzero(vi[:,h])
        sel=rr[ids,channels]
        assert (sel>=0).all() and (sel<len(orig)).all()
        assert np.array_equal(orig[sel,17+channels],adc[ids,h,channels])
        assert np.array_equal(orig[sel,6+channels],t['sample_ns'][ids,h,channels])
        mask[ids,h,channels] &= valid[sel,channels] & (np.abs(raw_dt[ids,h,channels])<=5000000)
        y=np.where(mask[:,h],adc[:,h],np.nan)
        # Lower decile approximates tonic offsets, not a measured unloaded zero.
        b,high=np.nanpercentile(y,[10,99],axis=0)
        dr=high-b; ref=np.nanmedian(dr)
        if not np.isfinite(ref) or ref<=0: raise ValueError('Insufficient ADC activity')
        use=(dr > .02*ref) & (np.sum(mask[:,h],axis=0)>.75*n)
        if use.sum()<3:raise ValueError('Too few responsive channels')
        scale=np.maximum(dr, .20*ref)
        z=np.clip((y-b)/scale,0,1)
        grouped=np.sqrt(np.mean(z[:,use]**2,axis=1))
        ok=np.isfinite(grouped)
        rawscore[:,h]=filtered(grouped,ok)
        lo,hi=np.percentile(rawscore[ok & show[:,h],h],[5,99])
        if hi<=lo:raise ValueError('Degenerate hand score')
        result[:,h]=np.clip((rawscore[:,h]-lo)/(hi-lo),0,1)
        active[:,h],phase[:,h]=phases(result[:,h],ok)
        per_channel.append(z); useflags.append(use); bases.append(b); scales.append(scale)
        all_ranges.append([lo,hi])
        for a,b2 in runs(active[:,h]):
            peak=a+np.argmax(rawscore[a:b2,h])
            windows.append([h,a,b2-1,peak])
        # Independent sensitivity check: modestly adapt a baseline estimate per 5-s block.
        # Increased floor values can also reflect persistent contact, so this is NOT the main estimate.
        byblock=np.array([np.nanpercentile(y[k:k+151],10,axis=0) for k in range(0,n,151)])
        floor=np.stack([np.interp(np.arange(n),np.arange(len(byblock))*151+75,row) for row in byblock.T],axis=-1)
        alt=np.clip((y-floor)/scale,0,1)
        partial[:,h]=np.clip((filtered(np.sqrt(np.mean(alt[:,use]**2,axis=1)),ok)-lo)/(hi-lo),0,1)
        overlap=show[:,h]&ok
        good=overlap & m['observed'][:,h] & ~m['low_confidence'][:,h]
        co=lambda mk: np.corrcoef(extension[mk,h],result[mk,h])[0,1]
        dt=np.abs(raw_dt[:,h][mask[:,h]])/1.e6
        diagnostics.append(dict(side=side,raw_rows=len(orig),neg=int((adc[:,h][mask[:,h]]<0).sum()),
            saturation=int(sat.sum()),valid_count=int(ok.sum()),start=int(np.flatnonzero(ok)[0]),
            ignore=(1+np.flatnonzero(~use)).tolist(), drift=np.round(np.ptp(byblock,axis=0)).astype(int).tolist(),
            median95max=np.round(np.percentile(dt,[50,95,100]),3).tolist(), r=float(co(overlap)),
            r_good=float(co(good)),n_good=int(good.sum()),n_intervals=len(runs(active[:,h])), 
            floor_sensitivity_p95=float(np.percentile(np.abs(partial[overlap,h]-result[overlap,h]),95))))
    grip_valid=np.isfinite(result)
    arrays.update(left=result[:,0],right=result[:,1],strength=result,valid=grip_valid,
        left_valid=grip_valid[:,0],right_valid=grip_valid[:,1],tactile_valid=grip_valid,
        channel_valid=mask,sample_offset_ms=np.where(mask,raw_dt/1.e6,np.nan),
        valid_joint=grip_valid & show,both_valid=(grip_valid & show).all(1),
        strict_valid=grip_valid & show & m['observed'] & ~m['low_confidence'],
        raw_score=rawscore,channel_response=np.stack(per_channel,axis=1),used=np.stack(useflags),
        baseline_adc=np.stack(bases),scale_adc=np.stack(scales),hand_quantiles=np.array(all_ranges),
        local_baseline_strength=partial,active=active,phase=phase,
        phase_name=np.array(['low_or_uncertain','rising','high_steady','falling']),
        events=np.array(windows,dtype=int).reshape(-1,4),event_fields=np.array(['hand','first_frame','last_frame','peak_frame']),
        both_active=active.all(1),any_active=active.any(1),unit=np.array('relative_ADC_0_1_NOT_NEWTON'))
    np.savez_compressed(dst,**arrays)
    print('Saved',dst)
    for d in diagnostics:print(d)
    print('Both hand elevated periods, start:end:peak (inclusive, 0-based):')
    for s,e in runs(active.all(1)&show.all(1)):
        if e-s<3:continue
        p=s+np.argmax(np.mean(rawscore[s:e],axis=1))
        print((s,e-1,p),np.round(sec[[s,e-1,p]],3),'scores',np.round(result[p],3),'reach/mm',np.round(extension[p],2))
    return arrays,diagnostics

if __name__=='__main__':
    here=Path(__file__).resolve().parent
    process(sys.argv[1] if len(sys.argv)>1 else here/'data/03_processed',
            sys.argv[2] if len(sys.argv)>2 else here/'tactile.npz')
