from audit import *
import time
def verify(k):
 path=Path(k);root=path/'flow';a=dict(np.load(path/'objects.npz'));cfg=json.loads((root/'fluid.json').read_text());state=dict(np.load(root/'state.npz'));ids=state['frame']
 scene=json.loads((path/'scene.json').read_text());names=[x['id'] for x in scene['objects']];obj={n:Tree(a[n+'_v'],a[n+'_f']) for n in names}
 hands={n:(np.load(path/f'aux/surface{n}.npy',mmap_mode='r'),np.load(path/f'aux/top{n}.npz')['fine']) for n in [0,1] if (path/f'aux/surface{n}.npy').is_file()}
 tr={n:Tree(v[0],f) for n,(v,f) in hands.items()}
 t0=time.time();rows=[]
 with (root/'verified_mesh.csv').open('w',buffering=1) as fp:
  wr=csv.writer(fp);cols=['frame','volume_ml','mesh_error_ml','support_mm','self_world_m','self_world_mm','open_edges',*names,*['hand'+str(n) for n in hands]];wr.writerow(cols)
  for i,fi in enumerate(ids):
   with np.load(root/'mesh'/f'{fi:04d}.npz') as d:v=d['v'];f=d['f']
   vol=distmesh(v.astype('d')*1000.,f)*.001;w=Tree(v,f);mm=Tree(v*1000.,f)
   edge=np.sort(f[:,[0,1,1,2,2,0]].reshape(-1,2),axis=1);c=np.unique(edge[:,0].astype('int64')*len(v)+edge[:,1],return_counts=True)[1]
   row=[int(fi),vol,vol-cfg['initial_m3']*1e6,float(np.min(v[:,1])*1000-scene['support']['point'][1]),len(w.hits()),len(mm.hits()),int((c!=2).sum())]
   for n in names:obj[n].set((a[n+'_v']@a[n+'_R'][i].T+a[n+'_P'][i])*.001);row.append(len(w.hits(obj[n])))
   for n,(x,_) in hands.items():tr[n].set(x[i]);row.append(len(w.hits(tr[n])))
   wr.writerow(row);rows.append(row)
   if max(row[4:])>0 or i%400==0:print(k,fi,row[4:],round(time.time()-t0,2),flush=True)
 q=np.array(rows);z={'frames':len(rows),'first':int(ids[0]),'last':int(ids[-1]),'source_frames_only':True,'volume_range_ml':[q[:,1].min(),q[:,1].max()],'mesh_max_absolute_error_ml':float(abs(q[:,2]).max()),'balance_max_error_ml':float(np.max(abs(state['balance_m3']))*1e6),'minimum_table_clearance_mm':float(np.min(q[:,3])),'frames_violating_by_test':{key:int(np.sum(q[:,i]>0)) for i,key in enumerate(cols) if i>=4}}
 (root/'verified_mesh.json').write_text(json.dumps(z,indent=2));print(k,z,flush=True)
if __name__=='__main__':
 from concurrent.futures import ProcessPoolExecutor
 with ProcessPoolExecutor(max_workers=3) as ex:list(ex.map(verify,sys.argv[1:]))

