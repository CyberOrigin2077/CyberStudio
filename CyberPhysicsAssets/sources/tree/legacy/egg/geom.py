from ortho import *
from scipy.spatial.transform import Rotation
from scipy.ndimage import gaussian_filter1d as gf
from scipy.optimize import least_squares
def rotbase(j):
 s=j[:,1,:]; P=s[:,[1,2,5,6,9,10,13,14,17,18,0]]
 D=P-P.mean(1,keepdims=True)
 # map reference to others
 U,v,VH=np.linalg.svd(np.einsum('nki,kj->nij',D,D[680]))
 U[:,:,2]*=np.linalg.det(U@VH)[:,None]
 R=U@VH
 return P.mean(1),R
O,R=rotbase(j)
def cam(i):
 t=T[i,0];return -t[:3,:3].T@t[:3,3]
C=np.array([cam(i) for i in range(len(j))])
def top(x):return np.stack([-x[...,0]-300,-x[...,2]-200],-1)
def world(uv,y):return np.stack([-uv[...,0]-300,y,-uv[...,1]-200],-1)
def projecttop(x,c):
 return top(c+(x-c)*((711.-c[...,1])/(x[...,1]-c[...,1]))[...,None])
def back(uv,y,c):
 s=world(np.asarray(uv),np.asarray(uv)[...,0]*0+711)
 return c+(s-c)*((y-c[...,1])/(711-c[...,1]))[...,None]
if __name__=='__main__':
 print('global',j[680,1].round().astype(int))
 print('Vmin',V[680,1].min(0),'Vmax',V[680,1].max(0))
 print('O',O[680],'camera',C[680])
 for i in [90,140,180,210,225,240,270,300,360,450,513,615,669,708,777,831,906,1080,1164,1215,1341,1578,1725,1941,2142,2355,2502,2601,2802,2970,3039,3252,3438,3597,3774,3816,3840,3870]:
  print(i,*top(O[i]).round().astype(int),round(O[i,1]),'proj',*projecttop(O[i],C[i]).round().astype(int),'ori',Rotation.from_matrix(R[i]).as_rotvec().round(2))

