import bpy, numpy as np
def material(name,col,rough=.64):
 m=bpy.data.materials.new(name);m.diffuse_color=(*col,1);m.use_nodes=True
 p=m.node_tree.nodes.get('Principled BSDF');p.inputs['Base Color'].default_value=(*col,1);p.inputs['Roughness'].default_value=rough
 return m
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
def glove(ob,h):
 # Fixed nearest MANO-vertex attachment indices derived as median-distance minimizers
 # for predicted finger and dorsal markers in the supplied synchronized recording.
 # Material details only. These circles do not contribute to the physics or the metrics.
 anchors=[[250,709,728,86,305,318,405,427,445,476,541,562,628,654,671,219,88,274,187,276,289,180,15],
          [253,709,720,212,316,318,364,422,445,475,533,554,633,650,671,218,88,260,270,292,593,181,83]][h]
 mesh=ob.data
 m=material(('Left' if h==0 else 'Right')+' • knitted motion glove',(.756,.685,.490),.69)
 put,node,vec,calc,noise,ramp,mix,bump,arrange,bs=shader_tools(m)
 rest=np.array([tuple(v.co) for v in mesh.vertices],dtype='f')*10.
 mref=mesh.attributes.new('knit','FLOAT_VECTOR','POINT');mref.data.foreach_set('vector',rest.ravel())
 atr=node('Attribute');atr.attribute_name='knit';xyz=atr.outputs['Vector']
 links={i:set() for i in range(len(rest))}
 for edge in mesh.edges:
  i,j=edge.vertices;links[i].add(j);links[j].add(i)
 # The subdivision limit pulls a vertex a little toward its one-ring centre.
 ds=[]
 for i in anchors:
  limit=.57*rest[i]+.43*rest[list(links[i])].mean(0)
  ds.append(vec('DISTANCE',xyz,tuple(limit)))
 while len(ds)>1:ds=[calc('MINIMUM',a,b) for a,b in zip(ds[0::2],ds[1::2])] + (ds[-1:] if len(ds)%2 else [])
 d=ds[0];dot=ramp(d,.015,.021,1,0);rim=ramp(d,.020,.026,1,0)
 # Geodesic distances place a few knitted folds at the finger joints and cuff.
 # The field is evaluated in the first-frame mesh and travels with the garment.
 import heapq
 def field(label,points):
  L=np.full(len(rest),1e8);heap=[(0.,int(i)) for i in points];heapq.heapify(heap)
  while heap:
   cost,i=heapq.heappop(heap)
   if cost>=L[i]:continue
   L[i]=cost
   for j in links[i]:
    nxt=cost+float(np.linalg.norm(rest[i]-rest[j]))
    if nxt<L[j]:heapq.heappush(heap,(nxt,j))
  if label=='hem_distance':L[794:]*=-1
  for _ in range(2):
   L=np.array([.65*val+.35*np.mean(L[list(links[i])]) for i,val in enumerate(L)])
  attr=mesh.attributes.new(label,'FLOAT','POINT')
  attr.data.foreach_set('value',L.astype('f'))
  n=node('Attribute');n.attribute_name=label
  return n.outputs['Fac']
 tip=field('tip_distance',anchors[2:15:3])
 wrist=field('hem_distance',list(range(778,794)))
 def add(a,b):return calc('ADD',a,b)
 def mul(a,b):return calc('MULTIPLY',a,b)
 def peak(x,k,s1,s2):
  return mul(ramp(x,k-s1,k),ramp(x,k,k+s2,1.,0.))
 tuft=noise(xyz,104,1.7,.59)
 folded=noise(xyz,10.4,1.6,.43,.08)
 fine=noise(xyz,47.,1.6,.48,.2)
 warp=add(mul(folded,.123),mul(fine,.020))
 flow=add(tip,warp)
 f0=peak(flow,.284,.026,.014);f1=peak(flow,.328,.013,.020)
 f2=peak(flow,.567,.040,.018);f3=peak(flow,.606,.02,.020)
 wr=mul(add(add(f0,mul(.66,f1)),add(f2,mul(.56,f3))),ramp(folded,.32,.72,.19,.96))
 seam=add(wrist,add(mul(folded,.021),mul(fine,.005)))
 rim0=peak(seam,.073,.017,.015);rim1=peak(seam,.116,.010,.013)
 band=ramp(seam,.068,.083,1.,0.)
 weave=add(mul(tuft,.63),mul(ramp(folded,.32,.67,.2,1.),.13))
 dye=mix(weave,(.625,.551,.372,1),(.958,.898,.741,1))
 dye=mix(band,dye,(.555,.465,.319,1))
 dye=mix(mul(wr,.30),dye,(.453,.362,.243,1))
 dye=mix(mul(add(rim0,rim1),.53),dye,(.357,.278,.163,1))
 lens=mix(rim,dye,(.174,.143,.102,1))
 lens=mix(dot,lens,(.371,.377,.357,1))
 put(bs,'Base Color',lens);put(bs,'Metallic',mul(dot,.66))
 put(bs,'Roughness',add(.72,mul(dot,-.37)))
 put(bs,'Sheen Weight',.135)
 base=bump(weave,.00085,.58)
 creases=bump(mul(wr,-1.),.0013,.77,base)
 cuffs=bump(add(rim0,mul(rim1,.67)),.0010,.89,creases)
 put(bs,'Normal',bump(ramp(d,.001,.022,1,0),.0019,.88,cuffs))
 arrange()
 return m
