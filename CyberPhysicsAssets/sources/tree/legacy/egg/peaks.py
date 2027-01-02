import numpy as np,cv2
from scipy.ndimage import gaussian_filter1d as gf
from scipy.signal import find_peaks
from ortho import *
def grip(j):return np.mean(j[:,1,[4,5,8,9,12,13,16,17,20]],1)
G=grip(j)
def cuts():
 z=gf(G[:,1],2.0)
 p,l=find_peaks(-z,prominence=23,distance=30)
 rows=[]
 for k,i in enumerate(p):
  if i<200 or i>3830: continue
  a=i
  while a>=1 and z[a-1]-z[i]<14:a-=1
  b=i
  while b<len(z)-2 and z[b+1]-z[i]<14:b+=1
  rows.append((i,a,b,round(z[i]),round(l["prominences"][k]),*np.round(G[i,[0,2]]).astype(int),*np.round(j[i,0,[5,9,13,17]].mean(0)[[0,2]]).astype(int)))
 return rows
if __name__=='__main__':
 print('  idx down  up |  y amp   x    z  Left.X Left.Z')
 for r in cuts():print(' '.join('%4d'%q for q in r))
 print("N",len(cuts()))
 s=np.load('data/03_processed/stereo_world_mm.npz');u=s['points_world_mm']
 from scipy.optimize import least_squares
 u=u[(u[:,1]>690)&(u[:,1]<729)][::10]
 for i in range(3):
  r=least_squares(lambda x:x[0]*(u[:,0]+700)+x[1]*(u[:,2]+570)+x[2]-u[:,1],np.array([.0,.0,708.0]),loss='cauchy',f_scale=3,diff_step=1e-3)
  print(r.x);u=u[np.abs(r.fun)<6]

