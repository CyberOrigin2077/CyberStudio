"""Build portable native Blender animation. Use: blender -b -t 5 -P build.py -- plate."""
import bpy,numpy as np,sys,os,json,struct,time
from pathlib import Path
from mathutils import Vector,Matrix
args=sys.argv[sys.argv.index('--')+1:];k=args[0];root=Path(__file__).resolve().parent.parent
p=root/k;out=p/('test_project' if '--draft' in args else 'project');out.mkdir(exist_ok=True);os.chdir(p)
sys.path[:0]=[str(root/'common'),str(p)]
from cloth import material,glove,shader_tools

bpy.ops.wm.read_factory_settings(use_empty=True)
s=bpy.context.scene;s.name='Physical Parameter Identification | '+k.title();s.unit_settings.system='METRIC';s.unit_settings.length_unit='MILLIMETERS'
d=dict(np.load('camera.npz'));ids=d['ids'];N=len(ids);W=int(d['W']);H=int(d['H'])
s.render.engine='CYCLES';s.render.image_settings.file_format='PNG';s.render.image_settings.color_mode='RGB';s.render.image_settings.compression=5
s.render.resolution_x=W;s.render.resolution_y=H;s.render.resolution_percentage=100
s.render.fps=30;s.render.fps_base=30*519/15625;s.render.use_persistent_data=True;s.frame_start=int(ids[0]);s.frame_end=int(ids[-1]);s.frame_set(int(ids[0]));s.cycles.device='GPU'
s.cycles.samples=6;s.cycles.max_bounces=4;s.cycles.diffuse_bounces=2;s.cycles.glossy_bounces=2;s.cycles.transparent_max_bounces=5;s.cycles.transmission_bounces=3;s.cycles.use_denoising=True;s.cycles.denoiser='OPENIMAGEDENOISE';s.cycles.use_adaptive_sampling=True;s.cycles.adaptive_threshold=.075;s.cycles.use_animated_seed=False
s.view_settings.view_transform='AgX';s.view_settings.look='AgX - Medium High Contrast';s.view_settings.exposure=-.26
s.world=bpy.data.worlds.new('Lightbox');s.world.use_nodes=True
env=s.world.node_tree.nodes['Background'];env.inputs[0].default_value=(.80,.87,1.,1);env.inputs[1].default_value=.26
def place(o):s.collection.objects.link(o);return o
def curve(obj,data):
 ac=None
 for prop,values in data.items():
  arr=np.asarray(values)
  if arr.ndim==1:arr=arr[:,None]
  if prop=='rotation_quaternion':
   arr=arr.copy();arr[1:]*=np.cumprod(np.where(np.einsum('ij,ij->i',arr[:-1],arr[1:])<0,-1,1))[:,None]
  for j,col in enumerate(arr.T):
   if np.all(col==col[0]):continue
   if ac is None:
    ac=bpy.data.actions.new(obj.name+' | measured clock');obj.animation_data_create();obj.animation_data.action=ac
   fc=ac.fcurves.new(data_path=prop,index=j)
   ix=np.arange(N)
   if 'hide' in prop:ix=np.r_[0,np.flatnonzero(col[1:]!=col[:-1])+1]
   fc.keyframe_points.add(len(ix));fc.keyframe_points.foreach_set('co',np.column_stack((ids[ix],col[ix])).astype('f').ravel())
   typ=bpy.types.Keyframe.bl_rna.properties['interpolation'].enum_items['CONSTANT' if 'hide' in prop else 'LINEAR'].value
   fc.keyframe_points.foreach_set('interpolation',np.full(len(ix),typ,'i'));fc.update()
 if ac is not None and len(ac.slots):obj.animation_data.action_slot=ac.slots[0]
scene_meta=json.load(open('scene.json'))
raw=dict(np.load('objects.npz'));objects={};mode='rotation_quaternion'
d['F']={'key':850.,'onset':505.,'pour':645.,'scoop':600.,'plate':645.,'spatula':600.,'box':680.}[k]
for rec in scene_meta['objects']:
 j=rec['id'];verts=raw[j+'_v']*.001;tri=raw[j+'_f'];loc=raw[j+'_P']*.001;rot=raw[j+'_R']
 mesh=bpy.data.meshes.new(j+' | physical surface');mesh.from_pydata(verts.tolist(),[],tri.tolist());mesh.update()
 ob=place(bpy.data.objects.new(j,mesh));objects[j]=ob
 for qa in rec['materials']:
  m=material(qa['name'],qa['color'][:3],qa.get('roughness',.35));mesh.materials.append(m)
  put,node,vec,calc,noise,ramp,mix,bump,arrange,bs=shader_tools(m)
  put(bs,'Metallic',float(qa.get('metallic',0.)))
  put(bs,'Transmission Weight',qa.get('transmission',0.));put(bs,'IOR',qa.get('ior',1.47));put(bs,'Coat Weight',qa.get('coat',.08))
  coord=node('TexCoord').outputs['Object'];z=noise(coord,1350.,2.4,.48)
  rough=qa.get('roughness',.35)
  put(bs,'Roughness',ramp(z,.22,.82,max(.03,rough-.035),rough+.035))
  if not qa.get('transmission',0.):put(bs,'Normal',bump(z,.000055 if qa.get('metallic',0.)<.5 else .000011,.24))
  arrange()
 mesh.polygons.foreach_set('material_index',np.asarray(raw.get(j+'_mat',np.zeros(len(tri))),'i').ravel());mesh.polygons.foreach_set('use_smooth',np.ones(len(tri),bool))
 mesh.set_sharp_from_angle(angle=np.deg2rad(32.))
 ob.rotation_mode='QUATERNION';ob.location=loc[0];ob.rotation_quaternion=Matrix(rot[0].tolist()).to_quaternion()
 curve(ob,{'location':loc,mode:[tuple(Matrix(m.tolist()).to_quaternion()) for m in rot]})
 ob['physics_body']=j;ob['length_unit']='m';ob['pose_source']='calibrated, constrained rigid motion'

cam=place(bpy.data.objects.new('Front left | fixed focal length',bpy.data.cameras.new('Calibrated virtual view')));s.camera=cam;cam.rotation_mode='QUATERNION';cam.data.lens=36*float(d['F'])/W;cam.data.sensor_width=36;cam.data.sensor_fit='HORIZONTAL';cam.data.clip_start=.005;cam.data.clip_end=40.
cams=d['M'];cam.location=cams[0,:3,3];cam.rotation_quaternion=Matrix(cams[0].tolist()).to_quaternion()
curve(cam,{'location':cams[:,:3,3],mode:[tuple(Matrix(m.tolist()).to_quaternion()) for m in cams]})
sleeve=material('Wrist sleeve | graphite',(.019,.022,.029),.78)
put,node,vec,calc,noise,ramp,mix,bump,arrange,bs=shader_tools(sleeve)
put(bs,'Normal',bump(noise(node('TexCoord').outputs['Generated'],134.,2.1),.00032,.51));put(bs,'Sheen Weight',.10);arrange()
gold=material('Cuff | seam',(.076,.080,.087),.60)
top=json.load(open('topology.json'));hands=[]
for h in range(2):
 a=np.load('aux/surface%d.npy'%h,mmap_mode='r');assert len(a)==N;fpath=out/('hand%d.mdd'%h)
 with fpath.open('wb') as f:
  f.write(struct.pack('>ii',N,a.shape[1]));f.write((np.arange(N)*519/15625).astype('>f4').tobytes())
  for i in range(0,N,160):f.write(a[i:i+160].astype('>f4').tobytes())
 ref=int(N*.25);mesh=bpy.data.meshes.new('Measured MANO and sleeve')
 mesh.from_pydata(a[ref].tolist(),[],np.load('aux/top%d.npz'%h)['fine'].tolist());mesh.update()
 ob=place(bpy.data.objects.new(['Left hand | 778 + wrist','Right hand | 778 + wrist'][h],mesh));hands.append(ob)
 for mat in (glove(ob,h),sleeve,gold):mesh.materials.append(mat)
 mesh.polygons.foreach_set('material_index',np.asarray(np.load('aux/top%d.npz'%h)['mat'],'i'));mesh.polygons.foreach_set('use_smooth',np.ones(len(mesh.polygons),bool))
 mod=ob.modifiers.new('Measured hand motion','MESH_CACHE');mod.cache_format='MDD';mod.filepath=str(fpath)
 mod.time_mode='FRAME';mod.play_mode='SCENE';mod.frame_start=int(ids[0]);mod.frame_scale=1.;mod.forward_axis='POS_Y';mod.up_axis='POS_Z';mod.interpolation='LINEAR'
import look
point=np.asarray(scene_meta['support']['point'])*.001;up=Vector(scene_meta['support']['normal']).normalized()
bpy.ops.mesh.primitive_plane_add(size=14,location=point)
floor=bpy.context.object;floor.name='Workspace | support plane';floor.rotation_mode='QUATERNION';floor.rotation_quaternion=up.to_track_quat('Z','Y')
m=material('Walnut study | oiled wood',(.18,.063,.023),.44);floor.data.materials.append(m)
put,node,vec,calc,noise,ramp,mix,bump,arrange,bs=shader_tools(m)
p0=node('TexCoord').outputs['Object'];coord=vec('MULTIPLY',p0,(2.4,29.,1.));q=noise(coord,3.4,3.6,.58,.25);p1=noise(coord,38.,2.,.56,.10)
broad=mix(ramp(q,.26,.70),(.060,.025,.016,1),(.123,.056,.030,1));dye=mix(calc('MULTIPLY',p1,.39),broad,(.051,.022,.011,1))
put(bs,'Base Color',dye);put(bs,'Normal',bump(p1,.00027,.4));put(bs,'Roughness',ramp(q,.17,.76,.36,.45));arrange()
pivot=np.median(np.concatenate([raw[o['id']+'_P'] for o in scene_meta['objects']],0),axis=0)*.001;look.apply(pivot);s.view_settings.exposure=-.055
s.cycles.max_bounces=7;s.cycles.transmission_bounces=6;s.cycles.transparent_max_bounces=9;s.cycles.glossy_bounces=3;s.cycles.samples=10
if (p/'scene_build.py').exists() and '--draft' not in args:
 import scene_build
 scene_build.apply(s,objects);s.camera=cam

from bpy_extras.object_utils import world_to_camera_view
audit={}
for i in np.linspace(0,N-1,9).astype(int):
 s.frame_set(int(ids[i]));bpy.context.view_layer.update();dg=bpy.context.evaluated_depsgraph_get()
 er=[];pp=[]
 for h,ob in enumerate(hands):
  val=ob.evaluated_get(dg);v=np.empty(len(val.data.vertices)*3,'f');val.data.vertices.foreach_get('co',v)
  true=np.load('aux/surface%d.npy'%h,mmap_mode='r')[i];er.append(float(abs(v-true.ravel()).max())*1000)
  for a in true[::19]:
   x,y,z=world_to_camera_view(s,cam,Vector(a));b=(d['E'][i].T@(a*1000-d['C'][i]));u,v=b[:2]/b[2]*d['F']
   if abs(u)<W and abs(v)<H and z>.05:pp.append(float(np.hypot((x-.5)*W-u,(.5-y)*H-v)))
 audit[str(ids[i])]=[max(er),max(pp)]
 assert max(er)<.01 and max(pp)<.1,audit
for ob in hands:ob.modifiers[-1].show_viewport=True
json.dump(audit,open('blender_audit.json','w'),indent=2);print('AUDITED',audit)
for screen in bpy.data.screens:
 for area0 in screen.areas:
  if area0.type=='VIEW_3D':
   v=area0.spaces.active;v.region_3d.view_perspective='CAMERA';v.overlay.show_overlays=False;v.shading.color_type='MATERIAL'
s.frame_set(int(ids[N//2]))
s.render.filepath='//renders/';bpy.context.preferences.filepaths.save_version=0
bpy.ops.wm.save_as_mainfile(filepath=str(out/'scene.blend'),relative_remap=False,compress=True)
for a in bpy.data.cache_files:a.filepath="//liquid.abc"
for h,o in enumerate(hands):o.modifiers[0].filepath='//hand%d.mdd'%h
bpy.ops.wm.save_as_mainfile(filepath=str(out/'scene.blend'),compress=True)


if bpy.data.objects.get('Side') is not None:
 s.camera=bpy.data.objects['Side'];s.render.resolution_x=460;s.render.resolution_y=522
 bpy.ops.wm.save_as_mainfile(filepath=str(out/'side.blend'),compress=True)
