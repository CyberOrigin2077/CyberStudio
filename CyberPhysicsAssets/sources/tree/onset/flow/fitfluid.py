from rigids import *
from simulate import run,trajectory
import shutil
def intervals(mask,idx,minwidth=1):
 stops=np.diff(np.r_[0,mask.astype('i'),0]);return [(int(idx[a]),int(idx[b-1])) for a,b in zip(np.flatnonzero(stops==1),np.flatnonzero(stops==-1)) if b-a>=minwidth]
def setup(k):
 s=Scene(k);A=dict(np.load(s.k/'objects.npz'));root=s.p;dd={'frames':s.ids}
 for n,x in A.items():
  if n.endswith('_P'):dd[n]=x*.001
  if n.endswith('_R'):dd[n]=x
 np.savez(root/'motion.npz',**dd);ids,seq=trajectory(root)
 c=dict(task=k,dt_s=519/15625,gravity_mps2=9.80665,density_kgm3=998.2,min_flow_m3s=2.6e-7,response_s=.043,source={'pour':'dispenser','onset':'flask','scoop':'ladle'}[k],receiver='basin' if k=='onset' else 'tray',floor_local_m=-.1034 if k=='onset' else -.0677,wet_area_m2=.066 if k=='onset' else .0155)
 def port(angle,r,head,level,cd=.65,v=.45):
  return dict(critical_angle_rad=float(np.radians(angle)),radius_m=r*.001,head_length_m=head*.001,level_gain_rad=float(np.radians(level)),Cd=cd,max_speed_mps=v)
 if k=='onset':
  c.update(initial_m3=278.e-6,source_initial_m3=278.e-6,ports={'nozzle':port(102.5,2.1,12,0.,.6,.24),'sealed':port(180.,0.,0.,0.),'neck':port(89.,7.55,48,0.,.63,.39)})
 elif k=='pour':
  c.update(initial_m3=244.e-6,source_initial_m3=244.e-6,ports={'outlet':port(85.,4.75,16.,17.,.61,.32)})
 else:c.update(initial_m3=746.e-6,source_initial_m3=0.,cup_radius_m=.0326,cup_outer_radius_m=.0356,cup_depth_m=.0232,fill_time_s=.052,drain_time_s=.061)
 def simulate():
  rows=run(c,ids,seq);q=np.array([r['flow_m3s'] for r in rows])*1.e6;vol=np.array([r['source_m3'] for r in rows])*1.e6
  return rows,q,vol
 if k!='scoop':
  # Fit the rise threshold on the first visible stream and the discharge scale on the last visible run.
  phase='neck' if k=='onset' else 'outlet'
  goal=1068 if k=='onset' else 1490
  src=c['source'];angles=np.rad2deg(np.arccos(seq[src][1][:,1,2]))
  thresholds=[('nozzle',349),('neck',859)] if k=='onset' else [('outlet',305)]
  for portkey,on in thresholds:
   c['ports'][portkey]['critical_angle_rad']=float(np.deg2rad(angles[max(0,s.i(on)-2)]-.32))
  lo,hi=(.003,.014) if k=='onset' else (.002,.009)
  trials=[]
  for it in range(10):
   radius=.5*(lo+hi);c['ports'][phase]['radius_m']=radius
   rows,q,v=simulate();above=np.flatnonzero(q>.7)
   end=int(ids[above[-1]]) if len(above) else -1
   trials.append([radius,end])
   if end<goal:hi=radius
   else:lo=radius
  c['ports'][phase]['radius_m']=min(trials,key=lambda x:abs(goal-x[1]))[0]
  np.savetxt(root/'calibration.csv',trials,fmt=['%.9f','%.0f'],delimiter=',',header='effective_radius_m,last_visible_flow_frame',comments='')
 rows,q,v=simulate();print(k,'events',intervals(q>.7,ids,2),'V',v[[0,-1]],'Apeak',v.max(),'qpeak',q.max(),'fill',intervals(np.array([r['intake_m3s'] for r in rows])>1.e-6,ids,1),flush=True)
 (root/'fluid.json').write_text(json.dumps(c,indent=2));np.savez(root/'state.npz',**{kk:np.array([x[kk] for x in rows]) for kk in rows[0]})
 with (root/'states_si.csv').open('w') as fp:
  wr=csv.DictWriter(fp,fieldnames=list(rows[0]));wr.writeheader();wr.writerows(rows)
 with (s.k/'metrics.csv').open('w') as fp:
  wr=csv.writer(fp);wr.writerow(['frame','Tilt (deg)','Flow (mL/s)','Ladle (mL)' if k=='scoop' else 'Received (mL)'])
  for r in rows:wr.writerow([int(r['frame']),round(float(np.rad2deg(r['angle_rad'])),3),round((r['flow_m3s']-r['intake_m3s'])*1.e6,3),round(r['source_m3' if k=='scoop' else 'receiver_m3']*1.e6,3)])
if __name__=='__main__':
 for k in sys.argv[1:]:setup(k)

