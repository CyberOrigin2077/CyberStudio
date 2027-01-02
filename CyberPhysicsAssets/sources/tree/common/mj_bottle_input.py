"""Normalize the approved earlier bottle surfaces. No image data or hand trajectories are copied."""
from pathlib import Path
import hashlib,json,os
import numpy as np
BASE=Path(__file__).resolve().parents[1]
SOURCE=Path(os.environ.get('OLD',BASE/'legacy'))
def prepare(out):
 out.mkdir(exist_ok=True,parents=True)
 inputs={}
 def path(p):
  src=SOURCE/p;inputs[p]=hashlib.sha256(src.read_bytes()).hexdigest();return src
 d=np.load(path('fluid/drive.npz'));cd=np.load(path('cap/camera.npz'))
 assert np.array_equal(cd['ids'],d['ids']) and np.max(abs((cd['ns']-cd['ns'][0])*1e-9-d['t']))<1e-7
 np.savez(out/'camera.npz',ids=cd['ids'],ns=cd['ns'])
 geom={}
 for n in ['body','label','cap']:
  x=np.load(path('study/bottle/release_'+n+'.npz'));v=x['v'];f=x['f'];j=np.arange(len(f))
  assert len(f)==dict(body=11196,label=2068,cap=3236)[n]
  if n=='body':mat=np.select([j<7680,j<10620],[0,1],2)
  elif n=='label':mat=np.select([j<576,((j>=576)&(j<580))|((j>=986)&(j<990))|(j>=2008),(j>=1432)&(j<2008)],[3,4,6],5)
  else:mat=np.select([j<3168,j<3218],[0,1],2)
  # Remove zero-area triangles from the repeated lathe poles and invisible text caps.
  u=v[f];keep=np.linalg.norm(np.cross(u[:,1]-u[:,0],u[:,2]-u[:,0]),axis=1)>1.e-6
  geom[n]=(v,f[keep],mat[keep])
 v1,f1,m1=geom['body'];v2,f2,m2=geom['label'];v3,f3,m3=geom['cap']
 geom['bottle']=np.vstack((v1,v2)),np.vstack((f1,f2+len(v1))),np.r_[m1,m2]
 def mat(name,color,roughness=.3,metallic=0.,transmission=0.):
  return dict(name=name,color=color,roughness=roughness,metallic=metallic,transmission=transmission)
 mats=dict(bottle=[mat('PET',[.82,.92,.99],.095,.055,.78),mat('Mould ridges',[.88,.95,.98],.14,.12,.58),mat('Tamper ring',[.94,.955,.94],.37),mat('Green label',[.008,.145,.075],.28,.05),mat('Fine line',[.07,.40,.23],.39),mat('Lettering',[.93,.98,.92]),mat('Barcode',[.025,.085,.081],.4)],cap=[mat('Ribbed HDPE',[.94,.955,.94],.37),mat('Print',[.015,.37,.15],.38),mat('Ink',[.025,.085,.081],.4)])
 params=json.loads(path('study/parameters/physics_parameters/run/bottle.json').read_text())['records']
 floor=next(a['value'] for a in params if a['asset']=='environment' and a['name']=='studio_floor_y')
 desc=dict(objects=[dict(id=n,materials=mats[n]) for n in ('bottle','cap')],support=dict(point=[100.,floor*1000,800.],normal=[0.,1.,0.],size=[1450.,1200.]))
 obj={}
 for n,p,r in [('bottle','C','R'),('cap','cap_center','cap_rotation')]:
  V,F,A=geom[n];obj[n+'_v']=V;obj[n+'_f']=F;obj[n+'_mat']=A
  U,S,Q=np.linalg.svd(d[r]);obj[n+'_R']=U@Q
  obj[n+'_P']=d[p].astype(float)
  assert np.max(abs(obj[n+'_R']-d[r]))<2.e-7
 obj['thread_theta']=-np.deg2rad(d['opening_deg']);obj['thread_axial']=-d['lift_prior_mm']*.001
 np.savez_compressed(out/'objects.npz',**obj)
 for k,data in [('scene',desc),('params',params),('data_sha256',inputs)]:
  (out/(k+'.json')).write_text(json.dumps(data,indent=2)+'\n')
if __name__=='__main__':prepare(BASE/'common/mj_inputs/bottle')

