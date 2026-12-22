"""Add the fluid as a time-varying Alembic mesh and an analytical side camera."""
import bpy,numpy as np,json
from pathlib import Path
from mathutils import Vector,Matrix
def material_mix(mat,side_amount,view_amount=0.):
 if mat.get('flow_view'):return
 mat.use_nodes=True;n=mat.node_tree.nodes;ln=mat.node_tree.links
 out=next(a for a in n if a.type=='OUTPUT_MATERIAL' and a.is_active_output)
 if not out.inputs['Surface'].is_linked:return
 shader=out.inputs['Surface'].links[0].from_socket
 cam=n.new('ShaderNodeCameraData');far=n.new('ShaderNodeMath');far.operation='GREATER_THAN';far.inputs[1].default_value=1.6;ln.new(cam.outputs['View Distance'],far.inputs[0])
 fac=n.new('ShaderNodeMath');fac.operation='MULTIPLY_ADD';ln.new(far.outputs[0],fac.inputs[0]);fac.inputs[1].default_value=side_amount-view_amount;fac.inputs[2].default_value=view_amount
 mix=n.new('ShaderNodeMixShader');glass=n.new('ShaderNodeBsdfTransparent');ln.new(fac.outputs[0],mix.inputs[0]);ln.new(shader,mix.inputs[1]);ln.new(glass.outputs[0],mix.inputs[2]);ln.new(mix.outputs[0],out.inputs['Surface'])
 for node,co in [(cam,(-340,690)),(far,(-120,690)),(fac,(95,690)),(mix,(525,450)),(glass,(220,480)),(out,(760,430))]:node.location=co
 mat['flow_view']=True
def water():
 mat=bpy.data.materials.new('Water | IOR 1.333');mat.use_nodes=True;n=mat.node_tree.nodes;ln=mat.node_tree.links
 a=n.get('Principled BSDF');out=n.get('Material Output')
 for key,v in [('Base Color',(.939,.983,1.,1)),('Roughness',.045),('Transmission Weight',.978),('IOR',1.333),('Coat Weight',.09),('Coat Roughness',.038),('Specular IOR Level',.55)]:a.inputs[key].default_value=v
 cam=n.new('ShaderNodeCameraData');far=n.new('ShaderNodeMath');far.operation='GREATER_THAN';far.inputs[1].default_value=1.6;ln.new(cam.outputs['View Distance'],far.inputs[0])
 b=n.new('ShaderNodeBsdfPrincipled')
 for key,v in [('Base Color',(.58,.866,.96,1)),('Roughness',.088),('Transmission Weight',.89),('IOR',1.333),('Coat Weight',.37),('Coat Roughness',.055),('Emission Color',(.075,.28,.425,1)),('Emission Strength',.09)]:b.inputs[key].default_value=v
 mix=n.new('ShaderNodeMixShader');ln.new(far.outputs[0],mix.inputs[0]);ln.new(a.outputs[0],mix.inputs[1]);ln.new(b.outputs[0],mix.inputs[2]);ln.new(mix.outputs[0],out.inputs['Surface'])
 for node,co in [(cam,(-360,520)),(far,(-130,520)),(a,(-160,260)),(b,(-160,-455)),(mix,(245,180)),(out,(450,180))]:node.location=co
 trans=n.new('ShaderNodeBsdfTransparent');trans.inputs[0].default_value=(.989,.998,1.,1.);trans.location=(260,-60)
 select=n.new('ShaderNodeMath');select.operation='MULTIPLY_ADD';select.inputs[1].default_value=-.20;select.inputs[2].default_value=.556;ln.new(far.outputs[0],select.inputs[0]);select.location=(120,530)
 rays=n.new('ShaderNodeLightPath');rays.location=(260,-280)
 fac=n.new('ShaderNodeMath');fac.operation='MAXIMUM';ln.new(select.outputs[0],fac.inputs[0]);ln.new(rays.outputs['Is Shadow Ray'],fac.inputs[1]);fac.location=(470,480)
 blend=n.new('ShaderNodeMixShader');blend.location=(660,210);ln.new(fac.outputs[0],blend.inputs[0]);ln.new(mix.outputs[0],blend.inputs[1]);ln.new(trans.outputs[0],blend.inputs[2]);out.location=(880,220);ln.new(blend.outputs[0],out.inputs[0])
 mat.diffuse_color=(.54,.815,.94,.68);return mat
def smooth_fluid(w):
 ng=bpy.data.node_groups.new('Water | normal interpolation','GeometryNodeTree')
 ng.interface.new_socket(name='Geometry',in_out='INPUT',socket_type='NodeSocketGeometry');ng.interface.new_socket(name='Geometry',in_out='OUTPUT',socket_type='NodeSocketGeometry')
 a=ng.nodes.new('NodeGroupInput');b=ng.nodes.new('NodeGroupOutput');n=ng.nodes.new('GeometryNodeSetShadeSmooth');n.domain='FACE';n.inputs['Shade Smooth'].default_value=True
 a.location=(-230,50);n.location=(0,50);b.location=(230,50);ng.links.new(a.outputs[0],n.inputs['Geometry']);ng.links.new(n.outputs[0],b.inputs[0])
 mod=w.modifiers.new('Smooth normals | no position edits','NODES');mod.node_group=ng
def apply(scene,objects):
 p=Path(__file__).resolve().parent;abc=p/'project/liquid.abc'
 assert abc.exists(),abc
 k='onset' if 'flask' in objects else 'scoop' if 'ladle' in objects else 'pour'
 desc=json.loads((p/'scene.json').read_text());a=dict(np.load(p/'objects.npz'));ids=np.load(p/'camera.npz')['ids']
 for ob in desc['objects']:
  label=ob['id'];obj=objects[label]
  for i,m in enumerate(obj.data.materials):
   if not m:continue
   spec=ob['materials'][min(i,len(ob['materials'])-1)];trans=spec.get('transmission',0.)
   amount={'flask':.86,'closure':.64,'protector':.7,'basin':.77,'tray':.72,'ladle':.18,'tube':.1,'dispenser':.79}.get(label,.0)
   if trans:
    m.use_nodes=True;bs=next((n for n in m.node_tree.nodes if n.type=='BSDF_PRINCIPLED'),None)
    if bs:
     bs.inputs['Transmission Weight'].default_value=trans;bs.inputs['IOR'].default_value=1.46
   material_mix(m,amount,trans*.23)
 saved=scene.frame_current;scene.frame_set(int(ids[0]));bpy.context.view_layer.update()
 bpy.ops.wm.alembic_import(filepath=str(abc),set_frame_range=False,as_background_job=False,always_add_cache_reader=True)
 w=bpy.context.object;w.name='Liquid | mass-conserving transfer';w.data.name='Liquid surface | dynamic topology'
 mod=w.modifiers[0];mod.read_data={'VERT','POLY'};mod.cache_file.filepath=str(abc) if not bpy.data.filepath else '//liquid.abc'
 if hasattr(mod,'use_vertex_interpolation'):mod.use_vertex_interpolation=False
 w.data.materials.clear();w.data.materials.append(water());smooth_fluid(w)
 data=bpy.data.cameras.new('Side | orthographic');data.type='ORTHO';data.clip_start=.04;data.clip_end=6.;cam=bpy.data.objects.new('Side',data);scene.collection.objects.link(cam)
 right=Vector((-.55,0.,-.835)).normalized();up=Vector((0,1,0));back=(right.cross(up)+up*.43).normalized();y=back.cross(right).normalized()
 cam.rotation_mode='QUATERNION';cam.rotation_quaternion=Matrix([right,y,back]).transposed().to_quaternion()
 # Smoothed center and invariant field of view from the range of all solid bounds.
 basis=np.array([list(right),list(y),list(back)])
 mins=[];maxs=[]
 for key in objects:
  if key+'_P' not in a:continue
  v=a[key+'_v'];sel=np.unique(np.r_[v.argmin(0),v.argmax(0),np.arange(0,len(v),max(1,len(v)//76))])
  path=(a[key+'_P'][:,None,:]+v[sel]@a[key+'_R'].transpose(0,2,1))@basis.T
  mins.append(path.min(1));maxs.append(path.max(1))
 lo=np.min(mins,axis=0);hi=np.max(maxs,axis=0);center=.5*(lo+hi)
 for i in range(3):center[:,i]=np.convolve(np.pad(center[:,i],(7,7),mode='edge'),np.ones(15)/15,mode='valid')
 extent=2*np.maximum(center-lo,hi-center);data.ortho_scale=.001*1.115*max(float(np.max(extent[:,0]))*522/460,float(np.max(extent[:,1])))
 location=center@basis*.001+np.array(back)*2.52
 for i,fi in enumerate(ids):
  cam.location=location[i];cam.keyframe_insert(data_path='location',frame=int(fi))
 scene.cycles.transparent_max_bounces=max(12,scene.cycles.transparent_max_bounces)
 scene.cycles.transmission_bounces=max(6,scene.cycles.transmission_bounces)
 scene.frame_set(saved);bpy.context.view_layer.update();print('Fluid cache',k,len(ids),'camera field',data.ortho_scale)
 return w

