from rigids import *
def make(k):
 s=Scene(k);p=s.p;Q=json.load(open(p/'fluid.json'));rows=[];src=Q['source'];rec=Q['receiver']
 def add(obj,name,value,unit,kind,why,where='fluid.json',confidence='medium',used=True):
  rows.append(dict(asset=obj,name=name,value=float(value),unit=unit,kind=kind,used_in_run=used,evidence=why,source=(f'{k}/flow/'+where) if '/' not in where else where,confidence=confidence))
 add('solver','frame_interval',Q['dt_s'],'s','measured','Front video timestamp spacing and exported 15625/519 Hz clock.',f'{k}/data/03_processed/fisheye.json','high')
 add('water','density',Q['density_kgm3'],'kg/m^3','prior','Nominal freshwater density used only to convert volume to mass. No thermometer or balance was available.','fluid.json','medium',False)
 add('water','gravity',Q['gravity_mps2'],'m/s^2','prior','Standard gravity in the negative world Y direction.','fluid.json','high')
 add('water','initial_total_volume',Q['initial_m3'],'m^3','assumed','Plausible charge given inner geometry and the observed transfer or immersion. No scale, flow meter or independently calibrated fill mark.','fluid.json','low')
 add(src,'initial_source_volume',Q['source_initial_m3'],'m^3','assumed','The ladle starts empty in the scoop scene. For pouring, all modeled water begins in the source.','fluid.json','low')
 add(rec,'wet_area',Q['wet_area_m2'],'m^2','derived','Equivalent wetted base area for arrival-time and immersion dynamics, approximated from the inside footprint.','fluid.json','low')
 add(rec,'floor_level_local',Q['floor_local_m'],'m','derived','Cavity floor relative to the local rim plane in the reduced model.')
 add('solver','minimum_emission_rate',Q['min_flow_m3s'],'m^3/s','numerical','Cutoff for an unresolved trailing filament.')
 if k!='scoop':
  add('solver','effective_response_time',Q['response_s'],'s','numerical','First-order relaxation of metering head and discharge rate.')
  for label,port in Q['ports'].items():
   if label=='sealed':continue
   o='closure' if label=='nozzle' else src
   add(o,label+'_critical_tilt',port['critical_angle_rad'],'rad','fit','Crossing threshold from manual source RGB brackets. F346 to F350 for nozzle, F856 to F860 for open neck and F301 to F309 for metering outlet. Effective in the fitted body frame.','event_trace.csv')
   fitted=label!='nozzle'
   add(o,label+'_effective_radius',port['radius_m'],'m','fit' if fitted else 'assumed','Conditional discharge radius fitted to the apparent end of flow, with initial charge and discharge coefficient fixed.' if fitted else 'Approximate hydraulic scale of the narrow straw. The observed drizzle does not identify radius and charge separately.','calibration.csv' if fitted else 'fluid.json','low')
   for key,unit,note in [('Cd','1','Discharge coefficient prior. No independent flow measurement.'),('head_length_m','m','Effective head length in the tilt-dependent port model.'),('level_gain_rad','rad','Change in the effective onset criterion with depletion.'),('max_speed_mps','m/s','Upper limit for the launch speed component along the port axis.')]:
    add(o,label+'_'+key,port[key],unit,'prior' if key=='Cd' else 'assumed',note,'fluid.json','low')
  add(rec,'spreading_film_depth',.00248 if k=='onset' else .00215,'m','numerical','Radial spreading thickness for the early puddle. The free-surface height is solved to match inventory.','onset/flow/surface.py','low')
 else:
  for n,u,why in [('cup_radius_m','m','Ladle cavity inside rim.'),('cup_outer_radius_m','m','Effective outgoing lip radius, including the filament clearance.'),('cup_depth_m','m','Depth of the inner half-ellipsoid.'),('fill_time_s','s','Immersion filling response.'),('drain_time_s','s','Drain-down relaxation above angle-dependent capacity.')]:add(src,n,Q[n],u,'assumed' if u=='s' else 'derived',why,'fluid.json','low' if u=='s' else 'medium')
 sizes={'tray':dict(outer_length=.196,outer_width=.112,depth=.072,wall=.0035,corner_radius=.032),'basin':dict(outer_length=.306,outer_width=.304,depth=.108,wall=.004,corner_radius=.04),'ladle':dict(bowl_radius=.0345,bowl_depth=.0259,handle_reach=.221,handle_rise=.145),'dispenser':dict(height=.167,body_radius=.030,lip_radius=.033,handle_offset=.06),'flask':dict(height=.189,body_radius=.033,neck_inner_radius=.0238),'closure':dict(shell_radius=.033,spout_height=.039,opening_radius=.00365),'tube':dict(tube_length=.14366,tube_radius=.0035),'protector':dict(hinge_offset=.034,shield_height=.0217)}
 for name in [q['id'] for q in json.load(open(s.k/'scene.json'))['objects']]:
  for q,v in sizes[name].items():
   quality=q in ['body_radius','outer_length','outer_width','height','bowl_radius','handle_reach']
   add(name,q,v,'m','fit' if quality else 'assumed','Approximate extent from stereo rim or endpoint measurements, held constant across all samples.' if quality else 'Profile assumption constrained by the visible silhouette. No wall thickness gauge or caliper was present.','onset/flow/rigids.py','medium' if quality else 'low')
 add('support','height',json.load(open(s.k/'scene.json'))['support']['point'][1]*.001,'m','fit' if k=='onset' else 'assumed','Table under the basin, using stereo floor and wall cues.' if k=='onset' else 'Lower scene boundary only. Receiver is held in the left hand above this plane.','onset/flow/rigids.py','medium' if k=='onset' else 'low')
 (s.k/'params.json').write_text(json.dumps(rows,indent=2,allow_nan=False));print(k,len(rows))
if __name__=='__main__':
 for k in sys.argv[1:]:make(k)

