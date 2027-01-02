from base import *
import av,os
os.makedirs('eye',exist_ok=True)
ct=av.open('data/03_processed/fisheye.mp4');st=ct.streams.video[0];st.thread_count=5
roots=np.zeros((N,2,2),int)
w,h=680,540
for f,x in enumerate(ct.decode(st)):
 if f<offset:continue
 i=f-offset
 im=x.to_ndarray(format='bgr24')
 for e in (0,1):
  ctr=project(j[i],i,e).reshape(-1,2).mean(0)
  a,b=roots[i,e]=np.clip(np.rint(ctr-[w/2,h/2]),[0,0],[1920-w,1200-h]).astype(int)
  cv2.imwrite(f'eye/{e}_{f}.jpg',im[b:b+h,a+1920*e:a+1920*e+w],[cv2.IMWRITE_JPEG_QUALITY,96])
np.save('roots.npy',roots)
