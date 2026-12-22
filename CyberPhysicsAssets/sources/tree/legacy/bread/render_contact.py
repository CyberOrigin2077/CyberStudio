"""Blender 4.5.16. Use MDD physical trajectory without render-time scaling."""
from pathlib import Path
import sys,os,bpy,numpy as np,json,time
s=bpy.context.scene
s.render.use_persistent_data=True
args=sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else []
p=Path.cwd();out=p/'render';out.mkdir(exist_ok=True)
if 'gpu' in args:
 prefs=bpy.context.preferences.addons['cycles'].preferences
 prefs.compute_device_type='OPTIX';prefs.refresh_devices()
 for d in prefs.devices:
  print(d.name,d.type,d.id,flush=True)
  d.use=(d.type=='OPTIX')
 assert len([d for d in prefs.devices if d.use])==1
 s.cycles.device='GPU';s.cycles.denoiser='OPTIX'
else:
 s.cycles.device='CPU';s.cycles.denoiser='OPENIMAGEDENOISE'
s.cycles.samples=6;s.cycles.use_denoising=True
assert s.render.resolution_x==960 and s.render.resolution_y==768 and s.render.resolution_percentage==100
assert s.camera.data.lens>34.55 and s.camera.data.lens<34.57
n=json.load(open('changed.json'))
if 'all' in args:n.extend(f for f in range(128,1776) if f not in n)
if 'test' in args:n=[1248,1657,1060]
for pos,frame in enumerate(n):
 dst=out/f'{frame:04d}.png'
 if dst.is_file() and dst.stat().st_size>500000:continue
 s.frame_set(frame);s.render.filepath=str(dst)
 t=time.perf_counter()
 bpy.ops.render.render(write_still=True)
 print('DONE',frame,round(time.perf_counter()-t,3),pos,'of',len(n),flush=True)

