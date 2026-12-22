from fit import *
# Tool head centre and supporting hand observations, in the same stabilized crop.
M=np.array([[157,174,169,12],[169,164,152,12],[181,150,151,10],[193,139,148,10],[205,146,145,9],[217,150,139,7],[229,143,136,8],[241,139,137,9],[253,139,137,10],[265,128,139,21],[277,118,146,40],[289,123,150,42],[301,133,141,12],[313,133,140,36],[325,150,116,81],[331,145,94,115],[337,146,85,155],[349,151,80,151],[361,180,142,92],[373,176,131,125],[380,138,151,82],[385,144,185,93],[391,147,154,104],[397,155,148,93],[403,158,124,121],[409,139,117,139],[421,134,101,148],[433,137,91,124],[445,147,116,138],[457,179,124,136],[469,185,159,22],[481,175,155,17],[493,164,153,15],[505,137,145,14],[517,128,143,34],[529,135,141,46],[541,149,119,105],[553,153,115,126],[565,141,153,49],[577,163,145,12],[583,178,123,91],[589,186,74,163],[601,155,98,171],[613,153,103,147],[625,145,103,179],[631,138,143,120],[637,131,178,85],[643,132,158,77],[649,161,136,111],[655,157,112,148],[661,134,104,147],[667,137,89,168],[673,155,77,192],[679,142,81,180],[685,143,106,148],[691,143,109,152],[697,139,100,166],[703,139,128,136],[709,131,152,94],[715,131,145,110],[721,141,126,136],[730,152,118,144]],float)
wrist=s.jt[:,1];grip=wrist[:,[4,8,12]].mean(1)
if __name__=="__main__" and len(sys.argv)==1:
 for frame,x,y,z in M.astype(int):
  i=frame-s.first
  if not (s.ps/f'{frame}.npz').exists():continue
  d=np.load(s.ps/f'{frame}.npz');q=s.loc(d['xyz']);uv=(d['uv']-[60,80])*.345
  good=(norm(uv-[x,y])<11)&(abs(q[:,2]-z)<100);pv=s.un(i,np.array([x,y])/.345+[60,80],z)
  a=(s.uv(i,grip[i])-[60,80])*.345
  print(frame,'z',z,'st',np.round(np.percentile(q[good,2],[10,50,90])).astype(int)if good.sum()else '-', 'L',round(norm(pv-grip[i])), 'P',pv.round().astype(int),'G',grip[i].round().astype(int),'delta',np.round(a-[x,y]).astype(int))

def spatula():
 # Continuous curved sheet, neck, thin shaft and molded handle. The leading edge is rounded in plan.
 t=np.arange(40)*np.pi/20.;u=np.cos(t);v=np.sin(t)
 out=[]
 for x,w,base,h,taper in [(-52.,9,.6,0.,.85),(-51.,24,.52,1.9,.85),(-48.,39,.55,4.4,.85),(-43.,47,.3,6.3,.9),(-35,50.5,.0,7.3,.93),(-23,51.5,.0,8.5,.94),(-7,50.8,1.35,8.7,.98),(8,47.,3.15,8.4,1.0),(20.,41.4,6.4,7.65,1.2),(31.,33.,10.75,6.75,1.3),(39.,21.,15.,3.8,1.8),(43,12,17.7,2.4,2.8),(47,6.55,20.3,0.,3.6),(51,4.9,22.8,0.,3.9)]:
  out.append(np.c_[x+u*0,w*u,base+h*u*u+taper*np.sign(v)*np.abs(v)**.28])
 for x,w,r in [(57,4.15,4.0),(70,4.1,4.0),(100,4.15,4.05),(134,4.25,4.2),(164,4.38,4.25),(174,4.5,4.35),(175.4,9.2,8.6),(177,12.3,10.65),(181,13.0,11.9),(195,13.,12.0),(210,12.8,11.8),(224,12.4,11.55),(236,12.,11.3),(257,11.2,10.95),(273,11,10.85),(289,11.,10.85),(296,10.8,10.65),(299,9.6,8.95),(301,6.4,6.2),(302,3.,3.)]:
  z=22.8+.53*(x-51)
  out.append(np.c_[x+u*0,w*u,z+r*v])
 m=loft(out);z=m[0][m[1]].mean(1);ma=np.array(z[:,0]>175,'i')
 button=((z[:,0]-202)/14.)**2+(z[:,1]/8.5)**2<1.
 hole=((z[:,0]-285)/10.)**2+(z[:,1]/6.8)**2<1.
 ma[button|hole]=2
 assert len(Tree(*m[:2]).hits(n=1))==0
 return m[0],m[1],ma
MESH=spatula()
hp=MESH[0][:-2].reshape(-1,40,3)
profile=np.vstack([hp[:,0],hp[:,20],hp[0],hp[1],hp[3,:20:2],hp[5,:20:2],hp[6,:20:2],hp[17:20,::4].reshape(-1,3)])
def init():
 # Depth prior at each blade observation is replaced by support contact when the tool enters below the box.
 m=Pchip(M[:,0],M[:,1:])(f)
 G=np.load("spatula/aux/signals.npz");tact=G['cwr_relative'][f].max(1)
 h=gf(grip,.78,axis=0);sig=np.minimum(1.,G['cwr_gyr'][f]/180)
 weights=.24+.34*tact+.4*sig
 g=gf(grip,2.,axis=0)*(1-weights[:,None])+h*weights[:,None]
 target=np.array([s.un(i,np.asarray(pix)/.345+[60,80],z)for i,(*pix,z)in enumerate(m)])
 delta=g-target
 theta=np.arctan2(delta[:,1],delta[:,0])
 pitch=np.arctan2(75.,149.)-np.arctan2(delta[:,2],norm(delta[:,:2]))
 lean=np.array([[157,0],[185,0],[240,0],[300,0],[319,-5],[339,-25],[350,-20],[376,2],[385,8],[407,2],[423,31],[431,58],[441,34],[457,8],[469,28],[493,18],[506,1],[570,0],[587,-10],[604,37],[616,48],[628,7],[642,-4],[656,-2],[670,42],[680,30],[692,-8],[730,-3]])
 roll=np.deg2rad(Pchip(lean[:,0],lean[:,1])(f))
 R=Rotation.from_euler("ZYX",np.c_[theta,pitch,roll]).as_matrix()
 return target,R,g,m
if __name__!='__main__' or len(sys.argv)>1:target,R0s,grip0,m=init()
def calc(i):
 E=edges(s,i);P=target[i];R=R0s[i];obs=m[i];gg=grip0[i]
 def split(z):
  p=P+z[:3];r=Rotation.from_rotvec(z[3:6]/85.).as_matrix()@R
  return p,r
 def res(z,cap,reg):
  p,r=split(z);q=profile@r.T+p;g=[]
  for e in [0,1]:
   uv=s.uv(i,q,e);d=nd.map_coordinates(E[e],uv.T[::-1],order=1,mode='nearest',output='d')
   g.append(d/np.sqrt(1+(d/cap)**2))
  grip_local=(gg-p)@r;gr=grip_local-[149.,0.,74.74]
  c=.47*gr[0]+.883*gr[2]
  a=(gr[0]*.883+gr[2]*.47)
  b=(gr[2]*.883-gr[0]*.47)
  ww=np.array([a*.95,gr[1]*3.,b*3.]);pen=min(0.,float(q[:,2].min())-.1)
  return np.r_[g[0],g[1],z*reg*np.array([.76,.76,.85,.56,.56,.56]),ww,pen*4.5,(s.uv(i,p)-obs[:2]/.345-[60,80])*.74]
 z=np.zeros(6)
 for cap,reg in [(19.,1.45),(8.5,.96),(3.7,.61)]:z=least_squares(lambda zz:res(zz,cap,reg),z,max_nfev=14,diff_step=1.e-5).x
 p,r=split(z)
 return np.r_[p,r.ravel(),np.median(res(z,999,0)[:2*len(profile)])]
if __name__=='__main__' and len(sys.argv)>1:
 with mp.get_context('fork').Pool(5)as pool:result=np.array(pool.map(calc,range(s.n),chunksize=3))
 np.savez(s.p/'tool.npz',result=result,M=M,grip=grip0)

