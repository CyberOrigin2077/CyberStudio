"""Check the two scene-space glove caches independently at each capture time."""
import bpy,numpy as np,json,struct,os,time
from pathlib import Path
P=Path(bpy.data.filepath).parent;O=Path(__file__).resolve().parent;s=bpy.context.scene
hands=[s.objects[n+' hand | 778 + wrist'] for n in ('Left','Right')];X=[];meta=[]
for h,o in enumerate(hands):
 m=o.modifiers[0];assert m.type=='MESH_CACHE' and m.filepath==f'//hand{h}.mdd'
 filename=P/f'hand{h}.mdd'
 with filename.open('rb') as f:nt,nv=struct.unpack('>ii',f.read(8))
 print(h,nt,nv,m.frame_start,m.frame_scale,[(a.type,a.show_viewport,a.show_render) for a in o.modifiers],flush=True)
 info={'name':o.name,'path':m.filepath,'frame_count':nt,'vertices':nv,'start':m.frame_start,'scale':m.frame_scale}
 assert nt==3870 and nv==len(o.data.vertices) and abs(m.frame_start-24)<.0001 and m.frame_scale==1.
 assert o.modifiers[-1].type=='SUBSURF' and o.modifiers[-1].levels==o.modifiers[-1].render_levels==2
 o.modifiers[-1].show_viewport=False
 meta.append(info);X.append(np.memmap(filename,dtype='>f4',mode='r',offset=8+4*nt,shape=(nt,nv,3)))
for o in list(s.objects):
 if o not in hands:bpy.data.objects.remove(o,do_unlink=True)
a=[];t0=time.time()
for i in range(3870):
 s.frame_set(i+24);dg=bpy.context.evaluated_depsgraph_get();row=[]
 for h,o in enumerate(hands):
  v=np.empty_like(X[h][i],dtype=np.float32);o.evaluated_get(dg).data.vertices.foreach_get('co',v.ravel());row.append(float(np.max(abs(v-X[h][i]))*1000.))
 a.append(row)
 if not i%1000:print(i+24,row,time.time()-t0,flush=True)
 assert max(row)<.0001,(i+24,row)
d={'frames':len(a),'first':24,'last':3893,'hand_control_max_error_mm':np.max(a,axis=0).tolist(),'subdivision_levels':2,'caches':meta}
print(d,flush=True);(O/'production_gloves.json').write_text(json.dumps(d,indent=2))
