"""Summarize the cache and every independently decoded triangle audit."""
from pathlib import Path
import json,numpy as np,hashlib
P=Path(__file__).resolve().parent;O=P/'joint'
def digest(path):
 h=hashlib.sha256()
 with path.open('rb') as stream:
  for data in iter(lambda:stream.read(1024*1024),b''):h.update(data)
 return h.hexdigest()
def pct(x):
 return {k:round(float(v),5) for k,v in zip(('p50','p90','p95','p99','p99_9','max'),np.percentile(x,[50,90,95,99,99.9,100]))}
def vec(x):return np.linalg.norm(x,axis=-1)
def M(path):return np.memmap(path,mode='r',dtype='>f4',offset=8+4*3870,shape=(3870,1034,3))
result={'source_scene':'study/project/base.blend','source_scene_sha256':digest(P.parent/'project/base.blend'),
 'frames':[24,3893],'frame_count':3870,'fps':'15625/519','subdivision':2,
 'geometry':'World-space millimeters, float32. Row is source frame minus 24. Fixed quad topology with a packed, per-frame Blender diagonal bit for each quad. A zero bit denotes corners 0-2, and a one bit denotes 1-3.',
 'contact_method':'Checks use the evaluated tessellation of the read-back Blender point caches. Nonadjacent triangles within each hand (excluding triangle pairs sharing a mesh vertex) and cross-object intersections are checked at every recorded frame. The blade and handle are partitioned by material, and the evaluated cutting board includes its bevel.',
 'corrections':'Position projection on the original glove cage through the measured subdivision stencil. Local smoothing of folds and neighborhoods, plus local reference patches drawn from the same recording for unresolved folds. For a few contact frames, adjacent registered poses provide local clearance candidates. The left sleeve alone is raised where it previously intersected the board or a slice. No material parameters were inferred by this contact projection.',
 'scope':'Discrete frames only. No guarantee for interpolated subframes or tangential contact. Full hand-to-fruit interaction belongs to the separate fruit audit. Sleeve-to-fruit checks here use study/cache/pre.npy.',
 'hands':{},'cross':{}}
for h in (0,1):
 a=np.loadtxt(O/f'check{h}.csv',skiprows=1,delimiter=',').astype(int)
 assert a.shape==(3870,5) and np.array_equal(a[:,0],np.arange(24,3894))
 pre=np.loadtxt(P/f'self{h}.csv',skiprows=1,delimiter=',').astype(int)
 orig=M(P.parent.parent/f'veg/guard/project/hand{h}.mdd');new=M(O/f'hand{h}.mdd')
 v0=np.load(P/f'hand{h}_mm.npy',mmap_mode='r');v1=np.load(O/f'hand{h}_mm.npy',mmap_mode='r')
 q=np.load(O/f'hand{h}_quads.npy')
 idx=np.unique(q[:1538*12]);sl=np.unique(q[1538*12:])
 control=vec((orig-new)*1000)
 surface=np.zeros((3870,2),'f')
 for j in range(0,len(a),24):
  r=slice(j,j+24);dx=vec(v1[r]-v0[r]);surface[r,0]=dx[:,idx].max(1);surface[r,1]=dx[:,sl].max(1)
 result['hands'][('left','right')[h]]={'cache_name':f'hand{h}.mdd','cache_sha256':digest(O/f'hand{h}.mdd'),
  'input_self_intersection_frames':int(np.count_nonzero(pre[:,1])),
  'corrected_frames_with_intersections':{v:int(np.count_nonzero(a[:,j])) for j,v in enumerate(('frame','self','blade','handle','board')) if j},
  'all_hand_control_point_change_mm':pct(control[:,:778]),'per_frame_peak_hand_surface_change_mm':pct(surface[:,0]),
  'per_frame_peak_sleeve_surface_change_mm':pct(surface[:,1]),'peak_hand_change_frame':int(surface[:,0].argmax()+24),
  'peak_sleeve_change_frame':int(surface[:,1].argmax()+24),
  'last_refinement_frames':(np.load(O/f'patch{h}.npy')+24).tolist()}
 print(h,result['hands'][('left','right')[h]],flush=True)
if (O/'cross.csv').is_file():
 a=np.loadtxt(O/'cross.csv',skiprows=1,delimiter=',').astype(int)
 result['cross']={'left_right_intersection_frames':int(np.count_nonzero(a[:,1])),'left_sleeve_vs_source_slices_frames':int(np.count_nonzero(a[:,2]))}
 print(result['cross'])
(O/'audit.json').write_text(json.dumps(result,indent=2)+'\n')

