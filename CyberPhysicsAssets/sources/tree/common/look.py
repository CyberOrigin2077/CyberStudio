"""Stage lighting and procedural material layers for SI units, Y up.
No moving parts, physics or camera properties are changed here.
"""
import bpy
def shader_tools(m):
 tree=m.node_tree
 ns=tree.nodes
 bs=ns.get('Principled BSDF')
 def put(n,slot,value):
  if hasattr(value,'node'):tree.links.new(value,n.inputs[slot])
  else:n.inputs[slot].default_value=value
 def node(kind,*args):
  q=ns.new('ShaderNode'+kind)
  for i,x in enumerate(args):put(q,i,x)
  return q
 def vec(op,a,b):
  q=node('VectorMath');q.operation=op
  put(q,0,a);put(q,1,b)
  return q.outputs['Value' if op=='DISTANCE' else 'Vector']
 def calc(op,a,b):
  q=node('Math',a,b);q.operation=op
  return q.outputs[0]
 def noise(x,scale,det,rough=.5,dist=.0):
  q=node('TexNoise');q.noise_dimensions='3D'
  for k,v in [('Vector',x),('Scale',scale),('Detail',det),('Distortion',dist),('Roughness',rough)]:put(q,k,v)
  return q.outputs[0]
 def ramp(x,a,b,c=0,d=1):
  q=node('MapRange',x,a,b,c,d);q.clamp=True;q.interpolation_type='SMOOTHSTEP'
  return q.outputs[0]
 def mix(f,x,y):return node('MixRGB',f,x,y).outputs[0]
 def bump(height,distance,strength,normal=None):
  n=node('Bump')
  for k,v in [('Height',height),('Distance',distance),('Strength',strength)]:put(n,k,v)
  if normal is not None:put(n,'Normal',normal)
  return n.outputs[0]
 def arrange():
  used={};depth={}
  def walk(n,d):
   if depth.get(n,-1)>=d:return
   depth[n]=d
   for inp in n.inputs:
    for link in inp.links:walk(link.from_node,d+1)
  walk(ns.get('Material Output'),0)
  for n,d in sorted(depth.items(),key=lambda it:it[1]):
   n.location=(480-d*260,used.get(d,0))
   used[d]=n.location.y-(570 if n.type in ('TEX_NOISE','BSDF_PRINCIPLED') else 340)
 return put,node,vec,calc,noise,ramp,mix,bump,arrange,bs
from mathutils import Vector
def shade_material(m,label,has_rest):
 glove=label=='knitted motion glove'
 if glove and m.get('studio_glove_v2'):return
 if not glove:
  m.use_nodes=True;nt=m.node_tree;nt.nodes.clear()
  out=nt.nodes.new('ShaderNodeOutputMaterial');bs=nt.nodes.new('ShaderNodeBsdfPrincipled');nt.links.new(bs.outputs[0],out.inputs[0])
 put,node,vec,calc,noise,ramp,mix,bump,arrange,bs=shader_tools(m)
 def vec0(op,a):
  n=node('VectorMath');n.operation=op;put(n,0,a);return n.outputs[1]
 def mixc(f,a,b):return mix(f,(*a,1) if isinstance(a,tuple) else a,(*b,1) if isinstance(b,tuple) else b)
 def warp(a,c):return vec('MULTIPLY',a,c)
 def mul(x,y):return calc('MULTIPLY',x,y)
 def add(x,y):return calc('ADD',x,y)
 def un(op,x):return calc(op,x,0.)
 def attr(nm):
  n=node('Attribute');n.attribute_name=nm;return n.outputs['Vector']
 def voro(q,scale,edge=False):
  n=node('TexVoronoi');n.voronoi_dimensions='3D';n.feature='DISTANCE_TO_EDGE' if edge else 'F1'
  put(n,'Scale',scale);put(n,'Vector',q);return n.outputs[0]
 def finish(col,r,normal=None,props={}):
  put(bs,'Base Color',(*col,1.) if isinstance(col,tuple) else col);put(bs,'Roughness',r)
  if normal is not None:put(bs,'Normal',normal)
  for k,v in props.items():
   if k in bs.inputs:put(bs,k,v)
  arrange()
 p=node('TexCoord').outputs['Object']
 if has_rest and label in ('Aubergine','Fresh face','Stem','Rim'):p=attr('fruit_rest')
 if label=='Walnut':
  x,y,z=node('SeparateXYZ',p).outputs
  n=node('TexNoise');put(n,'Vector',warp(p,(3.7,5.3,7.8)));put(n,'Detail',2.6);put(n,'Scale',1.);put(n,'Roughness',.45)
  bend=vec('SUBTRACT',n.outputs['Color'],(.5,.5,.5));q=vec('ADD',p,warp(bend,(.04,.02,.021)))
  drift=noise(warp(q,(3.,18.,19.)),1,3.2,.56,.19)
  whirl=noise(warp(q,(10.,16.,95.)),1,3.4,.48,.08)
  fibre=noise(warp(q,(18.,65.,348.)),1,2.7,.53,.06)
  pore=noise(warp(q,(67.,228.,1024.)),1,1.7,.45)
  value=add(mul(drift,.41),add(mul(whirl,.34),mul(fibre,.25)))
  col=mixc(ramp(value,.26,.73),(.046,.012,.006),(.175,.065,.031))
  col=mixc(mul(.32,ramp(pore,.34,.77)),col,(.052,.012,.007))
  fine=voro(warp(p,(1.2,1.5,.73)),22.,True)
  score=mul(ramp(fine,0.,.009,1.,0.),ramp(noise(p,35.,2.6,.62),.40,.74))
  col=mixc(mul(.18,score),col,(.24,.135,.061))
  # Shallow near-edge grip observed in the rectified reference. Relief only.
  a=un('ABSOLUTE',add(x,-.004));b=un('ABSOLUTE',add(z,.217))
  rd=calc('MAXIMUM',add(a,-.123),add(b,-.010));edge=mul(ramp(rd,-.0011,-.0002),ramp(rd,.0001,.0013,1.,0.))
  center=ramp(rd,-.0022,-.0005,1.,0.);col=mixc(mul(.50,center),col,(.013,.003,.002));col=mixc(mul(.71,edge),col,(.01,.002,.001))
  # Recess with narrow reflected interior bevel
  lip=mul(mul(ramp(rd,-.0045,-.003),ramp(rd,-.002,-.0003,1.,0.)),ramp(z,-.221,-.211))
  col=mixc(mul(.48,lip),col,(.37,.187,.077))
  rough=add(ramp(drift,.23,.75,.32,.47),mul(.065,pore))
  grain=bump(add(mul(fibre,.66),mul(.29,pore)),.00037,.36)
  scratches=bump(mul(score,-1.),.00012,.20,grain)
  relief=bump(add(mul(center,-.83),mul(edge,-.40)),.0021,.85,scratches)
  finish(col,rough,relief,{'Specular IOR Level':.35,'Coat Weight':.09,'Coat Roughness':.31})
 elif label=='Aubergine':
  bands=noise(warp(p,(11.,82.,82.)),1.,3.3,.59,.11)
  low=noise(p,13.8,3.2,.48,.07);pores=noise(p,677.,1.8,.55)
  variation=add(mul(bands,.38),mul(.62,low))
  col=mixc(ramp(variation,.31,.71),(.0082,.0012,.015),(.070,.0043,.064))
  bloom=ramp(noise(p,185.,1.2),.57,.76,0.,.047);col=mixc(bloom,col,(.162,.072,.122))
  ridges=bump(bands,.00175,.55,bump(pores,.00014,.31))
  finish(col,ramp(variation,.26,.69,.147,.233),ridges,{'Coat Weight':.26,'Coat Roughness':.16,'IOR':1.437,'Specular IOR Level':.41})
 elif label=='Fresh face':
  # Seed clusters are procedural shading only. No anatomical measurement is implied.
  x,y,z=node('SeparateXYZ',p).outputs;r=vec0('LENGTH',warp(p,(0.,1.,1.)))
  phi=calc('ARCTAN2',z,y);osc=un('COSINE',add(mul(3.,phi),mul(x,65.)))
  cluster=add(r,mul(.0035,osc));band=mul(ramp(cluster,.003,.009),ramp(cluster,.015,.020,1.,0.))
  seed=voro(warp(p,(.53,.87,1.27)),222.)
  seed=mul(ramp(seed,.136,.298,1.,0.),band)
  cell=noise(p,305.,2.4,.55,.1);coarse=noise(p,53.,3.1,.57)
  f=add(mul(cell,.22),mul(coarse,.78));pure=mixc(ramp(f,.21,.78),(.56,.474,.278),(.89,.825,.59))
  olive=mul(.44,ramp(r,.018,.026));col=mixc(olive,pure,(.43,.48,.181));col=mixc(mul(seed,.84),col,(.30,.13,.045))
  b=bump(cell,.00029,.38);b=bump(mul(seed,-1.),.00047,.55,b)
  finish(col,ramp(cell,.31,.74,.39,.54),b,{'Subsurface Weight':.055,'Subsurface Scale':.00075,'Coat Weight':.055,'Coat Roughness':.33,'Specular IOR Level':.33})
 elif label in ('Rim','Stem'):
  rim=label=='Rim';n=noise(p,95. if rim else 120.,2.2,.55)
  g=mixc(ramp(n,.22,.75),(.17,.18,.05),(.49,.48,.171)) if rim else mixc(ramp(n,.24,.71),(.032,.031,.004),(.175,.156,.034))
  finish(g,.46 if rim else .66,bump(n,.0008,.58))
 elif label in ('Steel','Honed edge','Brushed steel'):
  x,y,z=node('SeparateXYZ',p).outputs;grain=noise(warp(p,(31.,1730.,1004.)),1,1.6,.52)
  patch=noise(warp(p,(15.,145.,95.)),1,1.8)
  b=bump(grain,.000017,.055)
  if label=='Steel':
   
   g=mixc(ramp(patch,.2,.86),(.482,.53,.572),(.546,.57,.601))
   # Unsigned distance proxy to blade profile in knife-local coordinates.
   d=add(y,.038)
   for (u,v),(u2,v2) in zip([(115,-38),(145,-37.7),(173,-35),(191,-30),(207,-23),(217,-16)],[(145,-37.7),(173,-35),(191,-30),(207,-23),(217,-16),(225,-6)]):
    k=(v2-v)/(u2-u);d=calc('MINIMUM',d,mul(add(y,add(mul(-k,x),.001*(k*u-v))),1./(1+k*k)**.5))
   edge=ramp(d,.00095,.0033,1.,0.)
   g=mixc(edge,g,(.77,.81,.84));rough=add(ramp(grain,.22,.81,.262,.316),mul(-.08,edge));metal=.75
  elif label=='Honed edge':g=(.82,.86,.91);rough=.20;metal=.81
  else:
   g=mixc(grain,(.235,.25,.268),(.355,.371,.392));rough=ramp(patch,.32,.76,.30,.40);metal=.77
  finish(g,rough,b,{'Metallic':metal,'Anisotropic':.32,'Anisotropic IOR Level':.28,'Coat Weight':.027,'Coat Roughness':.225})
 elif label=='Soft charcoal weave':
  flow=noise(warp(p,(147.,10.,12.)),1.,3.5,.63,.22)
  mid=noise(warp(p,(41.,19.,5.)),1.,2.6,.57);binder=noise(p,830.,1.4)
  dye=mixc(add(mul(flow,.63),mul(mid,.37)),(.064,.072,.082),(.193,.205,.213))
  # Front track of the observed work bench. Shading only, outside physics space.
  x,y,z=node('SeparateXYZ',p).outputs
  def track(u,w):
   d=un('ABSOLUTE',add(y,-u))
   return ramp(d,w-.0007,w+.0007,1.,0.)
  rail=add(track(.172,.015),track(.244,.013));flat=add(track(.172,.0125),track(.244,.0105))
  gouge=add(track(.172,.0036),track(.244,.0033))
  dye=mixc(rail,dye,(.026,.032,.039));dye=mixc(flat,dye,(.076,.082,.090));dye=mixc(gouge,dye,(.006,.008,.011))
  normal=bump(add(mul(binder,.59),mul(flow,.41)),.0007,.63)
  normal=bump(add(mul(rail,.72),mul(gouge,-.93)),.00188,.74,normal)
  finish(dye,add(.655,mul(rail,-.29)),normal,{'Metallic':mul(rail,.62)})
 elif label=='Wrist sleeve | graphite':
  p=attr('knit');coarse=noise(p,3.95,2.6,.635,.19);mid=noise(p,14.,1.9,.54,.12);fine=noise(p,84.,1.7,.51,.03)
  camo=add(mul(coarse,.56),mul(mid,.44));col=mixc(ramp(camo,.31,.54),(.009,.011,.014),(.027,.032,.043))
  col=mixc(ramp(camo,.538,.64),col,(.078,.092,.126));col=mixc(mul(.17,fine),col,(.045,.047,.048))
  x,y,z=node('SeparateXYZ',p).outputs
  twill=ramp(un('SINE',add(mul(x,251.),mul(z,184.))),-.90,.90)
  col=mixc(mul(twill,.23),col,(.009,.01,.015))
  finish(col,.79,bump(add(mul(.41,twill),mul(.59,fine)),.00076,.67),{'Sheen Weight':.13,'Sheen Roughness':.57})
 elif glove:
  old=bs.inputs['Base Color'].links[0].from_socket;p=attr('knit')
  patch=noise(p,9.3,2.2,.55)
  tone=mixc(ramp(patch,.27,.72),(.826,.84,.82),(.98,.98,.957))
  a=node('MixRGB',1.,old,tone);a.blend_type='MULTIPLY';put(bs,'Base Color',a.outputs[0]);put(bs,'Sheen Weight',.17);arrange();m['studio_glove_v2']=True
def apply(target):
 sc=bpy.context.scene
 rest=any(o.type=='MESH' and o.data.attributes.get('fruit_rest') is not None for o in sc.objects)
 for m in list(bpy.data.materials):
  label=m.name.split(' • ')[-1].split('.')[0]
  if label not in ('Walnut','Aubergine','Fresh face','Rim','Stem','Steel','Honed edge','Brushed steel','Soft charcoal weave','Wrist sleeve | graphite','knitted motion glove'):continue
  shade_material(m,label,rest)
 sc.view_settings.view_transform='AgX';sc.view_settings.look='AgX - Medium High Contrast';sc.view_settings.exposure=-.285
 sc.world.use_nodes=True;env=sc.world.node_tree.nodes.get('Background');env.inputs['Color'].default_value=(.70,.78,.92,1);env.inputs['Strength'].default_value=.14
 for ob in list(sc.objects):
  if ob.type=='LIGHT' and (ob.name in ['Key','Fill','Rim'] or ob.name.startswith('Studio | ')):bpy.data.objects.remove(ob,do_unlink=True)
 pivot=Vector(target)
 def area(name,rel,sz,power,c,roll=0):
  light=bpy.data.lights.new('Studio | '+name,'AREA');light.energy=power;light.color=c;light.shape='RECTANGLE';light.size=sz[0];light.size_y=sz[1]
  o=bpy.data.objects.new('Studio | '+name,light);sc.collection.objects.link(o)
  o.location=pivot+Vector(rel);o.rotation_euler=(pivot-o.location).to_track_quat('-Z','Y').to_euler();o.rotation_euler.rotate_axis('Z',roll)
  return o
 area('Overhead silk',(.34,.66,.37),(.50,.25),10.9,(1.,.936,.87),-.31)
 area('Blue bounce',(-.59,.40,-.30),(.72,.59),1.65,(.735,.846,1.),.27)
 area('Cross strip',(-.12,.38,.595),(.67,.082),3.15,(.88,.94,1.),.12)
 area('Blade ribbon',(.46,.22,-.25),(.31,.065),1.36,(1.,.93,.81),.75)
 sc.cycles.sample_clamp_indirect=2.6
 print('Studio materials installed. Rest attribute:',rest,flush=True)
if __name__=='__main__':apply()

