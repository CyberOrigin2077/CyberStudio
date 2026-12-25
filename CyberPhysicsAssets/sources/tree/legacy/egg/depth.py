from verify import *
def sdfs(v):
 # broad bounds then a per-ring analytic tapered cylinder SDF approximation
 out=np.zeros((len(v),2)); nears=np.zeros((len(v),2)); nearest=np.zeros((len(v),2,3))
 cen=v.mean(2);g=np.zeros((len(v),2))
 for k,(sl,h) in enumerate(ids):
  for hand in range(2):
   ix=np.where(vis[:,k]&(np.linalg.norm(P[:,k]-cen[:,hand],axis=-1)<167))[0]
   if not len(ix):continue
   for st in range(0,len(ix),750):
    ii=ix[st:st+750]
    r=(v[ii,hand]-P[ii,k,None,:])@Q[ii,k]
    x,y,zr=r.transpose(2,0,1);a=x-zr*.075
    dist=np.minimum(widths[sl]/2-np.abs(a),rad(a+cent[sl])-np.sqrt(y*y+zr*zr))
    if h:dist=np.minimum(dist,zr*(1 if h==1 else -1))
    dep=dist.max(1);rep=dep>out[ii,hand]
    out[ii,hand]=np.maximum(dep,out[ii,hand]);nears[ii[rep],hand]=k
    nearest[ii[rep],hand]=v[ii[rep],hand,dist.argmax(1)[rep]]
 return out,nears,nearest
def knife_sdf(v):
 a=(v[:,1]-H[:,None,:])@F
 x,y,z=a.transpose(2,0,1)
 hand=np.maximum(0,np.minimum(np.minimum(x+62,52-x),9.2-np.hypot(y*.76,z))).max(1)
 edge=np.maximum(0,np.minimum(np.minimum(x-52,185-x),np.minimum(np.minimum(y+38,9-y),1.35-np.abs(z)))).max(1)
 return hand,edge
if __name__=='__main__':
 out,wh,closest=sdfs(V)
 for a,b in [(160,360),(360,950),(950,1600),(1600,2400),(2400,3893),(24,3893)]:
  print(a,b,'penetration',np.percentile(out[a:b],[50,75,90,95,99,100],axis=0).T.round(1),'frames>5',(out[a:b]>5).sum(0))
 print('worst',np.argmax(out,0),wh[out[:,0].argmax()],closest[out[:,0].argmax()])
 print('handle edge', [np.round(np.percentile(o[210:3840],[10,50,90,95,100]),2) for o in knife_sdf(V)])
 np.savez('depth.npz',depth=out,wh=wh,closest=closest)
