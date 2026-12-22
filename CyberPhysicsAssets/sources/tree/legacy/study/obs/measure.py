from pathlib import Path
import cv2,numpy as np,csv
cv2.setNumThreads(1)
R=Path('../..');m=dict(np.load(R/'veg/guard/model.npz'));c=dict(np.load(R/'egg/camera.npz'))
d=np.genfromtxt(R/'egg/events.csv',delimiter=',',names=True,dtype=None,encoding='utf8')
old=np.loadtxt(R/'veg/slot.csv',delimiter=',',skiprows=1);cut=m['cut'];H=m['H'];F=m['F'];P=m['P'];Q=m['Q']
def qv(k,f):
 i=k if k<10 else m['ids'][11+(k-10)*2,0]
 verts=m['r_%d'%i]
 pt=verts[-1].mean(0) if k<10 else verts.mean((0,1));f1=min(f,cut[k]-1)
 T=Q[f1,i];u=T[:,0 if k<10 else 2];v=T[:,2 if k<10 else 1]
 cent=P[f1,i]+T@pt
 # z up in metres? Coordinates y up in mm
 return cent,u,v
def crop(k,f,size=224):
 f=int(f);cent,u,v=qv(k,f)
 # top of the intact sample. z offsets align with the local in-plane longitudinal direction
 cent[1]+=float(np.linalg.norm(m['r_%d'%k][-1,0,1:]))*.85 if k<10 else 13.
 off=np.linspace(-56.,56.,size,dtype='f')
 pts=cent+u*off[:,None]+v*off[:,None,None]
 i=f-24
 p=(pts-c['C'][i])@c['E'][i]
 xy=(p[:,:,:2]/p[:,:,2:]*c['F']+[423.5,339.5]).astype('f')
 img=cv2.imread(str(R/'egg/rgb'/('%04d.jpg'%f)))
 return cv2.remap(img,xy,None,cv2.INTER_LINEAR)
def tag(a,f):
 a=a.copy();cv2.rectangle(a,(0,0),(68,21),(16,12,7),-1);cv2.putText(a,'F%04d'%f,(4,16),0,.48,(251,247,245),1,cv2.LINE_AA);return a
def tab():
 for s in [0,5,10,15]:
  rows=[]
  for k in range(s,min(len(cut),s+5)):
   ev=d[k];a=ev['start_frame']-(90 if k==3 else 0);t=int(cut[k]);f=ev['near_grip_min'];r=ev['rgb_release'];e=ev['visible_clear']
   seq=[a,round(.6*a+.4*f),f,round(.5*(f+t)),t-5,t-1,r+2,e]
   row=np.hstack([tag(crop(k,f,178),f) for f in seq]);cv2.putText(row,'#'+str(k+1),(3,165),0,.55,(76,245,250),1,cv2.LINE_AA);rows.append(row)
  cv2.imwrite('cuts%d.jpg'%s,np.vstack(rows),[1,94])
if __name__=='__main__':tab()
