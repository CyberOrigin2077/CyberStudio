import numpy as np,cv2,sys,av,glob,json
from pathlib import Path
from mcap.reader import make_reader
from google.protobuf.internal.decoder import _DecodeVarint
from scipy.signal import butter,sosfilt
cv2.setNumThreads(1)
def fields(x):
 p=0
 while p<len(x):
  tag,p=_DecodeVarint(x,p)
  if tag&7==2:n,p=_DecodeVarint(x,p)
  elif tag&7==5:n=4
  else:raise ValueError(tag)
  yield tag>>3,x[p:p+n];p+=n
def stream(k,which):
 dst=Path(k)/'aux';dst.mkdir(exist_ok=True);p=Path(k)/'data'
 sf=p/'05_replay/tables';ts0=np.loadtxt(sf/'video_front.csv',delimiter=',',skiprows=1,usecols=1,dtype="int64")
 down=which=='down'
 topic=f'/camera/{which}/image_raw/compressed';vs=[];auds=[];ats=[];fmt=None
 name='CC3' if down else which.upper()
 with open(next((p/'02_raw').glob(name+'*.cczip')),'rb') as f, open(dst/(which+'.h265'),'wb') as of:
  for s,ch,m in make_reader(f).iter_messages(topics=[topic,'/audio/usb_mic/raw']):
   if ch.topic==topic:
    if k=='bread':continue
    a=dict(fields(m.data));of.write(a[3]);vs.append(m.publish_time)
   else:
    a=dict(fields(m.data));ats.append(m.publish_time)
    assert a[3]==b'pcm-s16' and int.from_bytes(a[4],'little')==48000 and int.from_bytes(a[5],'little')==2
    auds.append(np.frombuffer(a[2],'<i2').reshape(-1,2))
 if down:
  # Do not distribute microphone audio. Only non-invertible, 5ms energy & transient traces.
  sos=butter(3,[1150,11500],btype='bandpass',fs=48000,output='sos')
  a=np.concatenate(auds,0).astype(float)/32768.;ap=sosfilt(sos,a,axis=0)
  h=np.sqrt((ap.reshape(-1,240,2)**2).mean((1,2)));r=np.sqrt((a.reshape(-1,240,2)**2).mean((1,2)))
  times=(np.array(ats,dtype=np.int64)[:,None]+np.arange(10)*5000000+2500000).ravel()
  print(k,'audio',len(ats),len(h),np.round((times[[0,-1]]-ts0[[0,-1]])*1e-6,2),flush=True)
  np.savez(dst/'audio_energy.npz',ns=times.astype('int64'),high=h,rms=r)
 if k=='bread':return
 t=np.loadtxt(sf/('video_'+which+'.csv'),delimiter=',',skiprows=1,usecols=1,dtype="int64")
 v=av.open(str(dst/(which+'.h265')));s=v.streams.video[0];s.thread_count=3
 print(k,which,s.width,s.height,len(t),len(vs),flush=True)
 out=dst/which;out.mkdir(exist_ok=True);ims=[];xx=np.linspace(60,len(t)-55,6,dtype=int);a=[];prev=None
 for j,x in enumerate(v.decode(s)):
  rgb=x.reformat(width=640,height=240 if down else 400,format='bgr24').to_ndarray()
  cv2.imwrite(str(out/('%04d.jpg'%j)),rgb,[cv2.IMWRITE_JPEG_QUALITY,94])
  if j in xx:ims.append(rgb)
  gray=cv2.resize(cv2.cvtColor(rgb,cv2.COLOR_BGR2GRAY),(160,80));a.append((0 if prev is None else cv2.absdiff(prev,gray).mean(),(gray>=190).mean(),gray.std()));prev=gray
 assert len(a)==len(t),(len(a),len(t))
 np.savez(dst/(which+'.npz'),ns=t.astype('int64'),features=a,publish_ns=vs)
 cv2.imwrite('qa/'+k+which+'.jpg',cv2.resize(np.vstack([np.hstack(ims[i:i+2]) for i in range(0,6,2)]),(880,495 if down else 825)))
def work(q):
 k,which=q
 if (Path(k)/"aux"/(which+".npz")).is_file():return
 stream(k,which)
if __name__=="__main__":
 from concurrent.futures import ProcessPoolExecutor
 with ProcessPoolExecutor(max_workers=2) as ex:
  list(ex.map(work,[(k,"down") for k in sys.argv[1:]]+[(k,w) for k in sys.argv[1:] for w in ["cwl","cwr"]]))

