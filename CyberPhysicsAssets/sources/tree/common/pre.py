import sys,os,json,collections
import numpy as np
from scipy.sparse import coo_matrix,save_npz
from collide import Tree
from pathlib import Path
def topo(k,h):
 t=json.load(open(k+'/topology.json'))[str(h)]
 tri=[];mat=[]
 for f,m in zip(t['faces'],t['mats']):
  if len(f)==3:tri.append(f);mat.append(m)
  elif len(f)==4:tri.extend([[f[0],f[1],f[2]],[f[0],f[2],f[3]]]);mat.extend([m]*2)
  else:tri.extend([[i,j,1034] for i,j in zip(f,f[1:]+f[:1])]);mat.extend([m]*len(f))
 tri=np.asarray(tri,'i');mat=np.asarray(mat,'i');n=tri.max()+1
 hood=[set() for i in range(n)];edges=collections.defaultdict(list)
 for a,b,c in tri:
  for i,j,l in [(a,b,c),(b,c,a),(c,a,b)]:
   hood[i].add(j);hood[j].add(i);edges[tuple(sorted([i,j]))].append(l)
 rows=[];ff=[];idx={}
 for i,near in enumerate(hood):
  beta=3/16 if len(near)==3 else .375/len(near);rows.append((i,i,1-beta*len(near)))
  for j in near:rows.append((i,j,beta))
 for i,((a,b),(c,d)) in enumerate(edges.items(),n):
  idx[a,b]=idx[b,a]=i
  for j,w in zip((a,b,c,d),(.375,.375,.125,.125)):rows.append((i,j,w))
 for a,b,c in tri:
  x,y,z=idx[a,b],idx[b,c],idx[c,a];ff.extend(((a,x,z),(b,y,x),(c,z,y),(x,y,z)))
 i,j,w=zip(*rows);M=coo_matrix((w,(i,j)),dtype='f').tocsr()
 np.savez(k+'/aux/top%d.npz'%h,tri=tri,fine=np.array(ff,'i'),mat=mat.repeat(4),ptr=M.indptr,idx=M.indices,w=M.data)
 return tri,np.array(ff,'i'),M
def raw(k,h):
 a=np.load(k+'/hand%d.npy'%h)
 return np.ascontiguousarray(np.concatenate((a,a[:,-16:].mean(1,keepdims=True)),1)*1000,'f')
if __name__=='__main__':
 for k in sys.argv[1:]:
  tabs=[topo(k,h) for h in range(2)];v=[raw(k,h) for h in range(2)];stats=[]
  for i in range(0,len(v[0]),17):
   tr=[Tree(v[h][i],tabs[h][0]) for h in range(2)]
   rec=[]
   for h in range(2):
    d=tr[h].hits();s=d.max(1)>=1538
    rec+=[len(d)-s.sum(),s.sum()]
   rec.append(len(tr[0].hits(tr[1])));stats.append(rec)
  print(k,'frames | mean | max',np.count_nonzero(stats,axis=0),np.round(np.mean(stats,0),1),np.max(stats,0))
