"""Construct physically contained free surfaces and a volume-matched airborne filament in mm."""
from rigids import *
import time
from scipy.optimize import brentq
import manifold3d as m
sys.path.insert(0,'common')
from collide import Tree
def M(part):
 v,f=part[:2];obj=m.Manifold(m.Mesh64(np.require(v,'d','C'),np.array(f,dtype=np.uint64,order='C')))
 if obj.status()!=m.Error.NoError:raise ValueError(obj.status())
 return obj
def unpack(o):
 a=o.to_mesh64();v=np.asarray(a.vert_properties)[:,:3].copy();f=np.asarray(a.tri_verts,dtype='i').copy()
 return v,f,np.zeros(len(f),'i')
def free_surface(base,n,vol):
 if vol<.015:return None
 n=unit(n);lo,hi=base.bounding_box()[:3],base.bounding_box()[3:]
 pts=np.array(np.meshgrid(*zip(lo,hi))).reshape(3,-1).T@n
 cache=[None]
 def frac(h):
  q=base.trim_by_plane(-n,-h);vv=q.volume();cache[0]=q;return vv-vol
 if base.volume()<vol-.05:raise ValueError(('Capacity exceeded',vol,base.volume()))
 h=brentq(frac,pts.min()-.1,pts.max()+.1,xtol=1.e-5,maxiter=30)
 frac(h);return unpack(cache[0])
def level_geometry(k):
 if k=='pour':return lathe([(24.6,-163.45),(26.85,-160.9),(26.85,-75.2),(26.1,-70.2),(26.42,-67),(26.42,-29.6),(5.6,-27.5)],40)
 if k=='onset':return lathe([(25.3,-182.45),(28.2,-177.85),(28.2,-36.5),(27.35,-30.4),(24.1,-25.3),(23.3,-22.9),(23.3,-.55)],40)
 a=np.linspace(.11,1.49,11);return lathe([(32.48*np.sin(t),-22.97*np.cos(t)-.9) for t in a]+[(32.48,-.54)],36)
def packet(j,k,u,v0,sink,vol,axis):
 # Integrate gravity along the jet and normalize the cross-sections to the in-flight inventory.
 if vol<.7:return None
 dv=unit(v0);z0=u[1];drop=max(.15,z0-sink)
 if drop<3.:return None
 t=(v0[1]+np.sqrt(v0[1]**2+2*9806.65*drop))/9806.65
 dt=np.linspace(0.,t,17)
 path=u+dt[:,None]*v0-.5*9806.65*dt[:,None]**2*U
 vec=v0-9806.65*dt[:,None]*U
 # Keep both ends outside the solids and received pool. The projected mouth velocity defines the launch.
 if min(np.diff(path[:,1]))>0: return None
 path+=np.sin(np.linspace(0.,np.pi,len(path)))[:,None]*(.22*np.cos(j*.39))*unit(np.cross(axis,U))
 d=np.broadcast_to(unit(path[-1]-path[0]),vec.shape);a=unit(np.cross(unit(v0),U));a=np.array([1.,0.,0.]) if norm(a)<.05 else a;Y=unit(np.cross(d,a));X=unit(np.cross(Y,d))
 radius=(norm(vec).clip(80))**-.5;radius/=np.mean(radius)
 radius*=1.+.07*np.sin(np.linspace(0,8,len(path))-j*.39)
 phi=np.arange(12)/12.*(2*np.pi)
 dxy=radius[:,None,None]*(np.cos(phi)[None,:,None]*X[:,None,:]+np.sin(phi)[None,:,None]*Y[:,None,:])
 raw=rings(path[:,None,:]+dxy);r=np.sqrt(vol/max(.01,distmesh(*raw[:2])))
 if r>15:return None
 return rings(path[:,None,:]+dxy*r)
def puddle(k,V,j,impact,activity):
 # Radial spreading with a finite wetting front and a volume-corrected meniscus.
 if V<.3:return None
 wide=k=='onset';bottom=-103.82 if wide else -68.26
 width,height=(123.5,122.5) if wide else (81.7,39.5)
 hfilm=2.48 if wide else 2.15
 n=56 if wide else 48;alpha=np.arange(n)*np.pi*2/n
 dxy=np.stack([np.cos(alpha),np.sin(alpha)],1);R=np.sqrt(V/(np.pi*hfilm))
 wet=np.clip(R/(min(width,height)*1.37),0.,1.)
 center=(np.array([11.,-16.]) if wide else np.array([7.,-3.]))*(1.-wet)**1.6
 rough=(.067*np.sin(3*alpha+.6)+.042*np.sin(5*alpha-1.58)+.022*np.cos(8*alpha+.4)+.018*np.sin(11*alpha+.6))
 ray=R*(1+rough*(1.-wet*.76))
 # Intersect each ray with the rounded floor. Keep the contact line off the actual side wall.
 bd=np.array([width,height])-np.abs(center)
 cap=(np.sum(np.abs(dxy/bd)**8.5,axis=1))**(-1./8.5)
 radius=(np.maximum(ray,1.e-4)**-12.+cap**-12.)**(-1/12.)
 r=np.r_[.025,.62,.994,1.,.998,.989,np.linspace(.966,.033,22 if wide else 16)]
 x=center+(r[:,None]*radius)[:,:,None]*dxy[None,:,:]
 rim=np.ones(len(r));rim[:6]=[0.,0.,0.,.23,.58,.91]
 # Waves are strongest near the current impact site and decay as they spread.
 d=norm(x-impact);ex=np.exp(-d/(87. if wide else 51.))
 wave=ex*(.63*np.sin(.226*d-j*.58)+.24*np.sin(.359*d-j*.91))+.09*np.cos(.076*x[:,:,0]+.16*j)*np.cos(.061*x[:,:,1]-.1*j)
 wave+=ex*(-.55*np.exp(-(d/8.5)**2)+.39*np.exp(-((d-12)/4.5)**2))
 wave*=min(.94,.33+R*.018)*activity
 wave[:5]=0;wave[5]*=.4
 wave+=.095*np.clip(1.-r[:,None],0,1)
 wave[:3]=0.
 z=bottom+wave+rim[:,None]
 q=rings(np.concatenate([x,z[:,:,None]],2));v,f,mat=q
 base=len(v);v=np.vstack([v,v[:n].mean(0),v[-n:].mean(0)]);a=np.arange(n);b=(a+1)%n
 f=np.vstack([f[:-2*(n-2)],np.c_[a*0+base,b,a],np.c_[a*0+base+1,base-n+a,base-n+b]]).astype('i')
 q=v,f,np.zeros(len(f),'i')
 z0=distmesh(v,f);scale=np.r_[np.repeat(rim,n),0.,1.];v[:,2]+=scale;delta=distmesh(v,f)-z0
 v[:,2]+=scale*((V-z0)/delta-1.)
 assert v[:,2].min()>=bottom-1.e-7,(k,V,j,v[:,2].min())
 return q

def watertray(k,sink,P,R,air,j,impact,activity,block=None):
 # A rounded and tapered receiving basin. A damped concentric wave redistributes water on the free surface.
 if k!='scoop':return puddle(k,sink,j,impact,activity)
 if sink<.3:return None
 onset=k=='onset';W,H,radius,bot=(306,304,40,-103.25) if onset else (196,112,32,-67.75)
 maxin=28.5 if onset else 16.;edge=rr(W-2*maxin,H-2*maxin,radius-maxin,bot,9)
 # Use a rounded spreading patch for the first incoming water.
 area=(W-2*maxin)*(H-2*maxin)-(4-np.pi)*(radius-maxin)**2
 span=min(1.,np.sqrt(sink/(area*(1.32 if onset else 1.55))))
 rad=np.arange(len(edge))*np.pi*2/len(edge)
 center=np.clip(impact,[-21,-11],[21,11])*(1.-span)
 rawxy=edge[:,:2]*span+center
 xs=np.linspace(1,0.058,14)
 xy=(rawxy[None,:,:]-center)*xs[:,None,None]+center
 d=norm(xy-impact);x,y=xy.transpose(2,0,1)
 wave=(.78*np.sin(.235*d-j*.75)+.31*np.cos(.46*d-j*1.18))*np.exp(-d/94.)
 wave+=.20*np.sin(.052*x+.079*y+j*.16)+.12*np.sin(.07*x-.05*y-j*.21)
 amp=min(1.65,sink/max(1.,area*span**2)*.4)*activity
 wave=(wave-wave.mean())*amp
 vv=np.r_[np.c_[rawxy,np.full(len(rawxy),bot)],np.c_[xy.reshape(-1,2),wave.ravel()+bot]]
 shell=rings(vv.reshape(-1,len(edge),3));tri=shell[1]
 def surface(dz):
  v=vv.copy();v[len(edge):,2]+=dz
  return (v,tri,shell[2])
 # For a fixed footprint the plane offset is linear in volume. Iterate for a submerged ladle.
 
 A=distmesh(surface(1.)[0],tri)-distmesh(surface(0.)[0],tri)
 h=(sink-distmesh(surface(0.)[0],tri))/A
 if block is None:return surface(h)
 for it in range(16):
  cut=(M(surface(h))-block).simplify(.0025);v=cut.volume();diff=sink-v
  if abs(diff)<.28:return unpack(cut)
  h+=diff/(.85*A)
 return unpack(cut)
def initialize(k):
 cfg=json.loads((Path(k)/'flow/fluid.json').read_text());a=dict(np.load(Path(k)/'objects.npz'));st=dict(np.load(Path(k)/'flow/state.npz'));p=Path(k)/'flow';(p/'mesh').mkdir(exist_ok=True)
 names=[q['id'] for q in json.loads((Path(k)/'scene.json').read_text())['objects']]
 src=cfg['source'];rec=cfg['receiver'];V=M(level_geometry(k));levels=st['source_m3']*1.e9
 # Effective gravity from measured motion. Bound translational excitation to the range of the reduced model.
 P=a[src+'_P'];acc=np.gradient(np.gradient(flt(P,4.5),axis=0),axis=0)/(cfg['dt_s']**2)
 normal=unit(U+np.clip(flt(acc,3.5)/9806.65,-.18,.18)*.54)
 fluid=st['flow_m3s']*1.e6;pick=np.abs(st['intake_m3s'])*1.e6
 from scipy.ndimage import maximum_filter1d
 act=flt(np.minimum(1.,(fluid+pick)/12.),2)
 for i in range(1,len(act)):act[i]=max(act[i],act[i-1]*.935)
 out=np.stack([st['outlet_'+q+'_m'] for q in 'xyz'],-1)*1000;v0=np.stack([st['v'+q+'_mps'] for q in 'xyz'],-1)*1000
 imp=out+v0*st['flight_s'][:,None]
 imp=mvt(a[rec+'_R'],imp-a[rec+'_P'])[:,:2];imp=flt(imp,2.5)
 tags=[(n,Tree(a[n+'_v'],a[n+'_f'])) for n in names]
 if k=='scoop':
  shell=np.linspace(.085,np.pi*.5,13);outer=lathe([(35.18*np.sin(t),-25.75*np.cos(t)-.9) for t in shell]+[(35.1,.68)],44);B=M(outer)
  # The handle is outside the bowl; expand its steel envelope by a small clearance.
  vv=a['ladle_v'][48*31:];ff=a['ladle_f'];ff=ff[ff.min(1)>=48*31]-48*31
  vv=vv.reshape(-1,16,3);mid=vv.mean(1,keepdims=True);vv=mid+(vv-mid)*1.34;vv[0]-=np.array([.9,0,.6]);vv[-1]+=np.array([.9,0,.8]);vv=vv.reshape(-1,3);H=M((vv,ff));B=B+H
 elif k=='onset':B=M(lathe([(4.15,-144.65),(4.15,.12)],24))
 else:B=None
 return locals()
def make(env,i,save=True,retry=0):
 k=env['k'];A=env['a'];st=env['st'];src=env['src'];rec=env['rec'];V=env['V'];B=env['B'];f=int(st['frame'][i]);tags=env['tags']
 P=A[src+'_P'][i];R=A[src+'_R'][i];T=A[rec+'_P'][i];S=A[rec+'_R'][i]
 for name,t in tags:t.set(A[name+'_v']@A[name+'_R'][i].T+A[name+'_P'][i])
 ab=st['airborne_m3'][i]*1.e9;sv=st['source_m3'][i]*1.e9;rv=st['receiver_m3'][i]*1.e9
 def localshape(z,x,r,p,rr):return z.transform(np.c_[rr.T@r,rr.T@(x-p)])
 def collision(part):
  if part is None:return []
  tr=Tree(*part[:2]);return [name for name,t in tags if len(tr.hits(t,n=1))]
 if k=='onset':
  d=A['tube_P'][i];r=A['tube_R'][i]
  if norm(P-d)<165:V=V-localshape(B,d,r,P,R)
 block=None
 if k=='scoop' and (P[1]-T[1])<35. and norm(P-T)<143.:
  block=localshape(B,P,R,T,S)
 source=free_surface(V,R.T@env['normal'][i],sv)
 if source is not None:source=mov(source,P,R)
 # Airborne water follows the ballistic centerline, with radius fixed by its separate volume account.
 jet=None;status=0;imp=env['imp'][i];activity=env['act'][i]+retry*.008
 if ab>.7:
  u=env['out'][i].copy();vel=env['v0'][i].copy()
  if k=='onset' and st['mode'][i]=='neck':u+=R[:,2]*4.3
  if k=='scoop':u+=unit(vel)*1.75+R[:,2]*2.45
  if k=='pour':u+=R[:,2]*1.9
  if k=='onset' and st['mode'][i]=='nozzle':u+=R[:,2]*1.3
  bot,area=(-103.25,62400.) if k=='onset' else (-67.75,12850.)
  height=T[1]+bot+max(1.8,rv/area)+(3.9 if k=='scoop' else 2.8)+retry*1.05
  target=(u-T)@S;drift=vel@S;pred=target[:2]+drift[:2]*max(.01,st['flight_s'][i])
  limits=np.array([109,109]) if k=='onset' else np.array([70,31])
  excess=pred-np.clip(pred,-limits,limits)
  vel-=S[:,:2]@(excess/max(.05,st['flight_s'][i]))
  for extend in [0.,2.5,5.,8.,12.,17.]:
   jet=packet(i,k,u+extend*R[:,2],vel,height,ab,R[:,2])
   if jet is not None and not collision(jet):break
   jet=None
  if jet is None:status=1
 if jet is None:rv+=ab
 tray=watertray(k,rv,T,S,ab,i,imp,activity,block)
 if tray is not None:tray=mov(tray,T,S)
 parts=[z for z in (source,jet,tray) if z is not None]
 surface=cat(*parts);v,tri=surface[:2]
 xyz=np.asarray(v*.001,'f');x=xyz*1000.
 hits=collision((x,tri))
 q=Tree(x,tri);ii=q.hits(n=8);selfhits=len(ii)
 if selfhits and jet is not None and retry<6:return make(env,i,save,retry+1)
 if selfhits and jet is not None:
  # A reflected tip or the last droplet can meet the rolling surface. Merge its inventory with the pool.
  status=2;tray=watertray(k,rv+ab,T,S,ab,i,imp,activity,block)
  if tray is not None:tray=mov(tray,T,S)
  surface=cat(*[z for z in (source,tray) if z is not None])
  v,tri=surface[:2];xyz=np.asarray(v*.001,'f');x=xyz*1000.;hits=collision((x,tri));q=Tree(x,tri);ii=q.hits(n=8);selfhits=len(ii)
 if (selfhits or hits or len(Tree(xyz,tri).hits(n=1))) and retry<6:return make(env,i,save,retry+1)
 if (selfhits or hits or len(Tree(xyz,tri).hits(n=1))) and retry>=6 and retry<79:return make(env,i,save,retry+8)
 err=(distmesh(x.astype('d'),tri)-env['cfg']['initial_m3']*1.e9)*.001
 if save:np.savez(env['p']/'mesh'/f'{f:04d}.npz',v=xyz,f=tri)
 return [f,len(v),len(tri),sv*.001,rv*.001,ab*.001,err,selfhits,len(hits),status,'+'.join(hits)]
def task(par):
 k,start,end,tag=par;e=initialize(k);tm=time.time()
 with open(e['p']/f'surface_{tag}.csv','w',buffering=1) as fo:
  w=csv.writer(fo);w.writerow('frame vertices faces source_ml received_ml airborne_ml mesh_error_ml self_hits solid_hits transfer_to_pool solids'.split())
  for i in range(start,end):
   try:r=make(e,i)
   except Exception as ex:
    import traceback;traceback.print_exc();print(k,'fail',i,e['st']['frame'][i],ex,flush=True);continue
   w.writerow(r)
   if i%100==0 or r[7] or r[8] or abs(r[6])>.004:print(k,r,round(time.time()-tm,1),flush=True)
 print(k,'finished',start,end,time.time()-tm,flush=True)
if __name__=='__main__':
 from concurrent.futures import ProcessPoolExecutor
 tasks=[]
 for k in sys.argv[1:]:
  if os.getenv('SAMPLES'):
   e=initialize(k);t0=time.time()
   for i in range(0,len(e['st']['frame']),17):
    try:
     r=make(e,i,False)
     if i%170==0 or r[7] or r[8] or abs(r[6])>.005:print(k,r,flush=True)
    except Exception as ex:print(k,i,type(ex),ex,flush=True)
   print('Timing',k,time.time()-t0,flush=True)
  else:
   n=len(np.load(Path(k)/'flow/state.npz')['frame']);blocks=np.linspace(0,n,5,dtype=int)
   tasks.extend((k,l,h,j) for j,(l,h) in enumerate(zip(blocks[:-1],blocks[1:])))
 if tasks:
  with ProcessPoolExecutor(max_workers=4) as ex:list(ex.map(task,tasks))

