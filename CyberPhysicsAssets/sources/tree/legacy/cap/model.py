"""Rigid PET bottle and threaded cap. xyz is Y-up, units m."""
from pathlib import Path
import bpy,numpy as np
from mathutils import Matrix
from math import pi,cos,sin
def mat(name,base,rough=.36,metal=.0,alpha=1,trans=0):
 m=bpy.data.materials.new(name);m.diffuse_color=(*base,alpha);m.use_nodes=True
 p=m.node_tree.nodes.get('Principled BSDF')
 for n,x in [('Base Color',(*base,1)),('Roughness',rough),('Metallic',metal),('Alpha',alpha),('IOR',1.47),('Transmission Weight',trans),('Coat Weight',.18)]:
  if n in p.inputs:p.inputs[n].default_value=x
 return m
def mesh(name,v,faces,m,parent,smooth=False):
 a=bpy.data.meshes.new(name);a.from_pydata(np.array(v,dtype=np.float64)*.001,[],faces);a.update()
 if smooth:a.polygons.foreach_set('use_smooth',np.ones(len(a.polygons),bool))
 obj=bpy.data.objects.new(name,a);bpy.context.collection.objects.link(obj);obj.parent=parent;obj.data.materials.append(m);return obj
def lathe(name,rz,m,parent,N=96,rib=0):
 v=[];faces=[]
 for r,z in rz:
  for k in range(N):
   a=2*pi*k/N;rad=r+(rib if k%2 and r>=15.3 else 0)
   v.append([rad*cos(a),rad*sin(a),z])
 for i in range(len(rz)-1):
  for k in range(N):
   j=i*N+k;z=i*N+(k+1)%N;faces.append([j,z,z+N,j+N])
 return mesh(name,v,faces,m,parent,True)
def stripe(name,r,u,v,b,t,m,p,n=18):
 x=[]
 for a in np.linspace(u,v,n+1):x.extend([[r*cos(a),r*sin(a),b],[r*cos(a),r*sin(a),t]])
 return mesh(name,x,[[2*i,2*i+2,2*i+3,2*i+1] for i in range(n)],m,p)
def txt(s,size,a,height,r,m,p):
 curve=bpy.data.curves.new('Label lettering','FONT');curve.body=s;curve.align_x='CENTER';curve.align_y='CENTER';curve.size=size*.001;curve.shear=.13;curve.resolution_u=4
 obj=bpy.data.objects.new('Print '+s,curve);bpy.context.collection.objects.link(obj);obj.parent=p;obj.data.materials.append(m)
 obj.location=(r*.001*cos(a),r*.001*sin(a),height*.001);obj.rotation_euler=Matrix(((0.,-sin(a),cos(a)),(0.,cos(a),sin(a)),(-1.,0.,0.))).to_euler()
def build():
 global data,body,cap
 data=dict(np.load(Path(__file__).resolve().parent/'model.npz'))
 body=bpy.data.objects.new('PET | rigid body',None);cap=bpy.data.objects.new('Cap | constrained relative joint',None)
 for o in (body,cap):bpy.context.collection.objects.link(o);o.rotation_mode='QUATERNION'
 clear=mat('PET / cool translucent',(.82,.92,.99),.095,.055,.47,.78)
 rib=mat('Mould ridges',(.88,.95,.98),.14,.12,.52,.58)
 green=mat('Green label',(.008,.145,.075),.28,.05)
 mark=mat('Cap seal green',(.015,.37,.15),.38)
 stripe_g=mat('Bottle label green detail',(.07,.40,.23),.39)
 white=mat('Ivory HDPE',(.94,.955,.94),.37)
 paper=mat('Label white',(.93,.98,.92),.3)
 ink=mat('Label ink',(.025,.085,.081),.4)
 zz=[(12,-5),(12.6,0),(12.6,13),(14,15),(14,17),(13.3,18),(14,20),(16.6,24),(20,29),(22,33),(24,37),(26,41),(27.8,46),(29,52),(29.65,57),(29.6,62),(29.4,63.4),(28.1,65),(28.2,66),(29.5,68),(29.8,71),(29.7,75),(28.1,77),(28.4,78.5),(29.7,80),(29.7,149),(29.9,152),(28.5,154),(28.4,156),(29.8,159),(29.6,166),(29.3,171),(28.7,176),(27.8,179),(26.8,181),(25.1,183),(22.2,184),(19.4,183.8),(15,181),(6,179),(0,179)]
 lathe('Bottle / pressure-formed shell',zz,clear,body)
 for z0,r in [(17,15),(62,29.6),(68.5,29.8),(74.5,29.75),(152.6,29.85),(158.8,29.8),(165,29.5)]:
  lathe('Mould detail',[(r-.45,z0-.9),(r+.12,z0-.35),(r+.15,z0+.15),(r-.45,z0+.8)],rib,body,70)
 lathe('Tamper ring',[(13.2,8.4),(15.1,8.5),(15.15,11.9),(14.1,12.4)],white,body)
 lathe('Thin shrink label',[(29.68,81.5),(29.91,81.8),(29.91,150.2),(29.68,150.5)],green,body)
 for a in [0,pi]:
  stripe('Label fine line',30,a-.50,a-.47,82,150,stripe_g,body,2)
  stripe('Label fine line',30,a+.36,a+.41,82,150,paper,body,2)
  txt('Cestbon',11.8,a,115,30.49,paper,body)
  txt('PURE WATER',3.9,a-.28,115,30.24,paper,body)
 stripe('Barcode panel',30,1.18,1.83,101,140,paper,body)
 for k in range(24):
  s=102+k*1.54;stripe('Bar',30.07,1.29,1.79,s,s+[.4,1,.76,.43,.99][k%5],ink,body,12)
 for k in range(15):
  a=-1.91+.059*k;stripe('Back print',30,a,a+.025,87,145-(k%5)*2,stripe_g,body,2)
 lathe('Ribbed screw cap',[(0,-8.3),(13.9,-8.3),(14.9,-8.05),(15.55,-7.4),(15.62,-6.2),(15.62,6.5),(15.5,7.3),(14.9,7.65),(13.4,7.65),(13.4,-6)],white,cap,176,.19)
 v=[[0,2,-8.40]]+[[11.55*cos(a),1.5+10.1*sin(a),-8.40] for a in np.linspace(0,pi,51)]
 mesh('Printed green semicircle',v,[[0,k+2,k+1] for k in range(50)],mark,cap)
 mesh('Cap print baseline',[[-9,-.3,-8.40],[9,-.3,-8.40],[8,-1.1,-8.40],[-8,-1.1,-8.4]],[[0,1,2,3]],ink,cap)
 for k in range(8):
  q=-8+.04+k*2;mesh('Cap imprint',[[q,-2,-8.42],[q+1.48,-2,-8.42],[q+1.68,-4.6,-8.42],[q+.3,-4.6,-8.42]],[[0,1,2,3]],ink,cap)
 update(int(data['ids'][0]))
def update(frame):
 i=int(np.clip(frame-int(data['ids'][0]),0,len(data['ids'])-1))
 for obj,p,r in ((body,'C','R'),(cap,'cap_center','cap_rotation')):
  obj.location=data[p][i]*.001;obj.rotation_quaternion=Matrix(data[r][i].tolist()).to_quaternion()

