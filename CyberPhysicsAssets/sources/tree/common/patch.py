from final import *
import csv
def patch(k):
 w=World(k);ids=np.load(k+'/camera.npz')['ids'];qa=Path(k+'/qa/surface_audit.csv');rows=list(csv.DictReader(qa.open()))
 for h,sn in enumerate(['left','right']):
  bad=[i for i,r in enumerate(rows) if int(r[sn+'_self_pairs'])+int(r[sn+'_crossing_pairs'])]
  if not bad:continue
  s=Hand(k,h);other=Hand(k,1-h);vs=np.load(k+'/aux/surface%d.npy'%h);osurf=np.load(k+'/aux/surface%d.npy'%(1-h),mmap_mode='r')
  for i in bad:
   v=vs[i]*1000;orig=v.copy();S=Tree(v,s.f);O=Tree(osurf[i]*1000,other.f);tr=[Tree(vv[0],f) for _,vv,f in w.surfaces(np.array([i]))]
   q=S.hits();hood=np.unique(s.f[q.ravel()]);print("before",q[:4],hood,flush=True)
   for _ in range(5):hood=np.unique(s.f[np.isin(s.f,hood).any(1)])
   solved=False
   for fraction in [.01,.04,.10,.20,.35,.5,.7,.85,1.]:
    for j in [i-1,i+1,i-3,i+3,i-5,i+5]:
     v=orig.copy();d=vs[j,hood]*1000.-v[hood];v[hood]+=fraction*(d-d.mean(0));vv=cont(v*.001);v=vv*1000;S.set(v)
     if not len(S.hits()) and not len(S.hits(O)) and not any(len(S.hits(t)) for t in tr):solved=True;break
    if solved:break
   for rep in range(30):
    q=S.hits()
    if not len(q):break
    hit=np.unique(s.f[q.ravel()]);patch=s.f[np.isin(s.f,hit).any(1)]
    hood=np.unique(patch)
    for a in hood:
     near=np.unique(s.f[(s.f==a).any(1)])
     v[a]+=(v[near].mean(0)-v[a])*(.43 if a in hit else .11)
    vv=cont(v*.001);v=vv*1000;S.set(v)
   print(ids[i],len(S.hits()),len(S.hits(O)),[len(S.hits(t)) for t in tr],flush=True)
   assert not len(S.hits()) and not len(S.hits(O)) and not any(len(S.hits(t)) for t in tr)
   rows[i][sn+'_self_pairs']=0;rows[i][sn+'_crossing_pairs']=0;vs[i]=vv
   print(k,ids[i],sn,'surface smoothing_mm',np.linalg.norm(v-orig,axis=1).max(),flush=True)
  np.save(k+'/aux/surface%d.npy'%h,vs)
 with qa.open('w') as out:
  wr=csv.DictWriter(out,fieldnames=list(rows[0]));wr.writeheader();wr.writerows(rows)
if __name__=='__main__':
 for k in sys.argv[1:]:patch(k)

