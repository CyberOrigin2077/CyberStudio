"""Assemble kinematic contact frames. Auxiliary geometry for the projected background gradient."""
from observations import *
from scipy.spatial.transform import Rotation
from scipy.ndimage import gaussian_filter1d as gf
from scipy.optimize import least_squares
import json
tact=np.load('tactile.npz')['strength'][F0:]
D=np.load('clean.npz');P=D['p'];OFS=D['o']
def obs(k):return P[OFS[k]:OFS[k+1]]
count=N-F0;ids=np.arange(F0,N)
# axis projection and gripper references
def norm(x):return np.linalg.norm(x,axis=-1)
def unit(x):return x/np.maximum(norm(x)[...,None],1e-8)
def dot(x,y):return (x*y).sum(-1)
def smooth(x,s=1.35):return gf(x,s,axis=0,mode='nearest')
J1=j[F0:]
gr=.48*J1[:,:,3]+.52*J1[:,:,[7,11,15]].mean(2)
mc=J1[:,:,[5,9,13]].mean(2)
wrist=J1[:,:,0]
center=gr.mean(1)*.77+mc.mean(1)*.23
force=tact.mean(1)
c0=center.copy();c0[:,1]-=9;c0[:,2]-=1
G=smooth(c0,1.05)
