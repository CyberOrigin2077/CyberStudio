from knife_fit import *
from scipy.ndimage import median_filter
def edge_lines():
 lsd=cv2.createLineSegmentDetector(cv2.LSD_REFINE_STD,0.75)
 fs=[]
 for i in range(192,3855,3):
  x=cv2.imread('top/%04d.jpg'%i,0)
  try:l=lsd.detect(x)[0].reshape(-1,2,2)
  except:continue
  d=l[:,1]-l[:,0];m=l.mean(1);lenr=np.linalg.norm(d,axis=1)
  ok=(lenr>32)&(np.abs(d[:,1])>.4*lenr)&(m[:,1]>80)&(m[:,1]<575)
  for a,b in l[ok]:fs.append([i,*a,*b])
 np.save('lines.npy',np.array(fs))
if __name__=='__main__':edge_lines()
