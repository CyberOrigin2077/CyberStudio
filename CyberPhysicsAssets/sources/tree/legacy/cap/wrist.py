from base import *
from mcap.reader import make_reader
import glob
from google.protobuf.internal.decoder import _DecodeVarint
import av,os
os.makedirs('wr',exist_ok=True)
for side in ['cwl','cwr']:
 with open(glob.glob('data/02_raw/'+side.upper()+'*.cczip')[0],'rb') as f,open(side+'.h265','wb') as out:
  for schema,channel,msg in make_reader(f).iter_messages(topics=['/camera/'+side+'/image_raw/compressed']):
   x=msg.data;p=0
   while p<len(x):
    tag,p=_DecodeVarint(x,p);n,p=_DecodeVarint(x,p);q=x[p:p+n];p+=n
    if tag==26:out.write(q)
 tt=np.genfromtxt('data/03_processed/sensors/video_'+side+'.csv',delimiter=',',skip_header=1)[:,1]
 ui=np.argmin(abs(tt[:,None]-g['timestamp_ns'][None,:]),axis=0)
 np.save(side+'.npy',ui)
 ct=av.open(side+'.h265');s=ct.streams.video[0];s.thread_count=2
 print(side,len(tt),s.width,s.height)
 for k,x in enumerate(ct.decode(s)):
  for i in np.flatnonzero(ui==k):
   im=cv2.resize(x.to_ndarray(format='bgr24'),(480,300));cv2.imwrite(f'wr/{side}{ids[i]}.jpg',im,[cv2.IMWRITE_JPEG_QUALITY,91])
 print('last',k)
a=[]
for f in [120,160,220,270,330,375,425,520,580,630,690,730,790,870,980,1030]:
 t=np.hstack([cv2.imread(f'wr/{s}{f}.jpg') for s in ['cwl','cwr']]);t=cv2.resize(t,(512,160));cv2.putText(t,str(f),(10,24),0,.7,(0,230,255),2);a.append(t)
cv2.imwrite('wrist.jpg',np.vstack([np.hstack(a[i:i+2]) for i in range(0,len(a),2)]))

