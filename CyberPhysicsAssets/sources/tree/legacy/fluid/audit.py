import numpy as np, json, ast, csv
from pathlib import Path
from multiprocessing import Pool
from forcing import sdf
p=Path(__file__).resolve().parent
d=json.load(open(p/'config.json'));w=np.loadtxt(p/'surface.csv',skiprows=1,delimiter=',')
samples=json.load(open(p/'evidence/water_observation.json'))['samples']
ref=np.array([s['axis_mm'] for s in samples])
fr=[s['front_frame'] for s in samples];curves=[]
for k in [895,915,930,940]:
 sel=np.loadtxt(p/f'sim{k}/surface.csv',delimiter=',',skiprows=1);z=np.array([sel[sel[:,0]==f,8][0] for f in fr]);curves.append([k/1000,round(k*d['estimated_envelope_ml']/1000.,3),*np.round(z,4),round(np.abs(z-ref).mean(),4)])
with open(p/'fit.csv','w') as ff:
 wr=csv.writer(ff);wr.writerow(['fraction','ml','F132_axis_mm','F140_axis_mm','F205_axis_mm','MAE_mm']);wr.writerows(curves)
# Compare liquid triangles against the original PET envelope, including the indented bottom.
s=open(p.parent/'cap/model.py').read();rz=np.array(ast.literal_eval(s.split(' zz=')[1].split('\n')[0]))
i=rz[:,1].argmax()+1;rt=rz[:i];rb=rz[i-1:][::-1]
def test(f):
 a=np.load(p/'mesh'/('%04d.npz'%f));v=a['v'].astype('d')*1000;tri=a['f'];edges=np.stack([tri.ravel(),tri[:,[1,2,0]].ravel()],axis=1);edges.sort(axis=1)
 code=edges[:,0].astype('i8')*len(v)+edges[:,1];occ=np.unique(code,return_counts=True)[1]
 t=v[tri];q=np.r_[v,t.mean(1),.5*(v[edges[:,0]]+v[edges[:,1]])]
 r=np.linalg.norm(q[:,:2],axis=1);z=q[:,2]
 return int((occ!=2).sum()),float((r-np.interp(z,rt[:,1],rt[:,0])).max()),float((z-np.interp(r,*rb.T)).max()),float(sdf(*q.T).max())
if __name__=='__main__':
 with Pool(4) as pp:tests=np.array(pp.map(test,range(116,1096),chunksize=10))
 report={'reference_frames':fr,'manual_axis_mm':ref.tolist(),'fit':curves,'evaluated':len(w),'volume_range_ml':[float(w[:,1].min()),float(w[:,1].max())],'largest_absolute_error_ml':float(np.max(np.abs(w[:,1]-d['water_ml']))),'maximum_particle_to_cavity_signed_mm':float(w[:,12].max()),'maximum_interface_mesh_to_cavity_sample_signed_mm':float(tests[:,3].max()),'maximum_interface_mesh_to_outer_shell_radial_sample_signed_mm':float(tests[:,1].max()),'maximum_interface_mesh_to_outer_shell_base_sample_signed_mm':float(tests[:,2].max()),'nonmanifold_edge_count':int(tests[:,0].sum()),'different_from_single_sphere_Euler_frames':w[w[:,10]==0,0].astype(int).tolist(),'holdout_MAE_mm':json.load(open(p/'evidence/check/check_result.json'))['mean_abs_mm']}
 json.dump(report,open(p/'audit.json','w'),indent=2);print(report)

