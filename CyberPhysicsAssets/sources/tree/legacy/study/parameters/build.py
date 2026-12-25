"""Recreate the parameter bundle in-place from the unmodified run tree."""
from pathlib import Path
import numpy as np, csv, math, json, re, hashlib, sys
D=Path(__file__).resolve().parent
R=D.parent.parent
pkg=D/'physics_parameters'
pkg.mkdir(exist_ok=True)
scenes=['bottle','eggplant','bread']
def read(k):return json.loads((R/k).read_text())
def write(path,obj):path.write_text(json.dumps(obj,indent=2,ensure_ascii=False,allow_nan=False)+'\n')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def val(v):
 if isinstance(v,(int,np.integer)): return int(v)
 if not math.isfinite(float(v)):raise ValueError(v)
 return float(v)
rows=[]; verified=set()
def record(asset,name,v,unit,kind,source,evidence,stage,bounds=None,conf=None,basis=None):
 v=val(v)
 if not conf:conf={'fit':'medium','measured':'medium','prior':'low','numerical':'high','derived':'medium','assumed':'low'}[kind]
 if bounds is None:bounds=[v,v]
 bounds=list(map(val,bounds))
 if not basis:
  basis='Fixed at the recorded setting, no uncertainty interval.' if bounds[0]==bounds[1] else 'Extrema of tested candidates, not a statistical interval.'
 mode='transfer' if kind=='assumed' else 'run'
 if mode=='run':
  file=re.split('[:#]',source,1)[0]
  if (R/file).is_file():verified.add(file)
  elif (D/file).is_file():verified.add('study/parameters/'+file)
  else:raise FileNotFoundError(file)
 rows.append(dict(id=f'{mode}.{scene}.{asset}.{name}',scene=scene,asset=asset,name=name,unit=unit,value=v,kind=kind,used_in_run=mode=='run',stage=stage,source=source,evidence=evidence,confidence=conf,bounds=bounds,bounds_source=basis))
def parts(asset,kind,source,stage,values,conf=None):
 for name,v,unit,why in values:record(asset,name,v,unit,kind,source,why,stage,conf=conf)
def sec(path):verified.add(path);return read(path)
def arrays(path):verified.add(path);return np.load(R/path,allow_pickle=False)
scene='bottle'
fc=sec('fluid/config.json');tw=sec('cap/twist_fit.json');wa=sec('fluid/audit.json')
dt=fc['step'];a=arrays('cap/model.npz');assert np.allclose(np.diff(a['t']),dt)
def interval(source):
 record('solver','sample_period',dt,'s','measured',source,'Time between consecutive aligned acquisition frames.','timing',conf='high')
interval('cap/model.npz#t')
parts('bottle','measured','cap/solve.py:61-75','geometry',[
 ('body_radius',.0298,'m','Stereo label contours at F430 and F750 anchored the fixed fitting radius.'),
 ('cap_center_to_base',.184,'m','Rounded fixed distance from stereo estimates of 182.5 and 187.7 mm.')])
parts('cap','measured','cap/solve.py:61','geometry',[('fitting_radius',.0158,'m','Rounded cap radius used by the tracking surface, distinct from its contact envelope.')])
parts('cap','prior','cap/contacts.py:8','contact',[('contact_radius',.01584,'m','Analytical contact profile around cap grooves.')])
parts('cap','prior','cap/model.py:63','geometry',[('height',.01595,'m','Profile extends from -8.30 to +7.65 mm in cap coordinates.'),('inner_radius',.0134,'m','Profile interior. The thread stops are handled separately.')])
parts('hand','numerical','cap/contacts.py:36-39','contact',[('vertex_correction_limit',.0075,'m','Cap applied to each hand vertex correction in the cached meshes.')])
parts('thread','prior','cap/dynamics.py:37-41','kinematics',[
 ('lead_per_turn',.004,'m','Axial travel per full turn of the engaged cap. No thread gauge was available.'),
 ('initial_angle',-.55,'rad','Zero denotes the tight stop. Negative angles represent opening.'),
 ('minimum_angle',-2*math.pi,'rad','Single-turn limit. The cap stays engaged.'),
 ('maximum_angle',0.,'rad','Tight stop. The sign convention follows the constrained integrator.')])
cg=np.loadtxt(R/'cap/fit_candidates.csv',delimiter=',',skiprows=1);verified.add('cap/fit_candidates.csv')
assert len(cg)==1512
for j,(key,name,unit,scale,why) in enumerate([
 ('gain','angular_gain','1',1,'Relative hand angular increment multiplier. It does not measure torque.'),
 ('lag','discrete_lag','1',1,'Previous angular increment coefficient in a first-order recurrence.'),
 ('adc_threshold','contact_gate_threshold','1',1,'Normalised tactile gate onset, with a finite ramp even at zero.'),
 ('finger_weight','finger_motion_weight','1',1,'Finger vs palm rotation mixture.'),
 ('frame_shift','drive_time_shift','s',dt,'Grid lag in frames converted using the acquisition period.')]):
 v=tw[key];domain=cg[:,4+j]*scale
 assert np.isclose(cg[cg[:,0].argmin(),4+j],v)
 record('thread',name,v*scale,unit,'fit','cap/twist_fit.json#'+key,why+' Grid selection used 119 four-frame pairs. The 79 held-out pairs had 14.26 deg median error vs 10.01 deg from raw hand increments.','kinematics',[min(domain),max(domain)],'low','cap/fit_candidates.csv, marginal limits of the 1512 tested combinations.')
record('thread','print_phase_reference',math.radians(tw['angle0_deg']),'rad','fit','cap/twist_fit.json#angle0_deg','Initial logo phase from F142–168, independent of the assumed thread offset.','kinematics')
parts('thread','numerical','cap/dynamics.py:20-22','kinematics',[('gate_transition_width',.155,'1','Normalised tactile activation ramp.'),('drive_smoothing_time',.75*dt,'s','Gaussian sigma applied to angular increments.')])
zr=arrays('fluid/forcing.npz')['zr'];assert zr.shape[1]==2
parts('bottle','prior','fluid/forcing.py:5-10','geometry',[('neck_inner_radius',float(np.interp(0,*zr.T))*.001,'m','Inner profile at local axial coordinate zero.'),('maximum_inner_radius',np.max(zr[:,1])*.001,'m','Peak profile radius, not uniform wall thickness.'),('sealed_top_coordinate',-.004,'m','Axial inner boundary, positive axis toward base.'),('base_center_coordinate',.1774,'m','Recessed floor at the central axis.'),('outer_floor_coordinate',.1815,'m','Deepest floor in the radial profile.')])
parts('bottle','derived','fluid/config.json#estimated_envelope_ml','initialization',[('cavity_volume',fc['estimated_envelope_ml']*1e-6,'m^3','Integrated rotating cavity profile with a recessed base. No direct volume measurement.')])
for f,h in zip(wa['reference_frames'],wa['manual_axis_mm']):
 record('water',f'level_reference_f{f}',h*.001,'m','measured','fluid/audit.json#manual_axis_mm','Hand-picked right-wrist liquid-level distance from the cap centre, along the bottle axis. Refraction is uncorrected.','calibration',conf='low')
assert min(wa['fit'],key=lambda x:x[-1])[0]==fc['initial_fill_fraction']
record('water','initial_fill_fraction',fc['initial_fill_fraction'],'1','fit','fluid/config.json#initial_fill_fraction','Three right-wrist frames selected 0.93. Five held-out readings gave 5.36 mm mean error. The Python fallback of 0.915 was overridden.','initialization',[.895,.94],'medium','fluid/fit.csv tests exactly 0.895, 0.915, 0.93 and 0.94.')
parts('water','derived','fluid/config.json#water_ml','initialization',[('volume',fc['water_ml']*1e-6,'m^3','Cavity volume multiplied by fitted fill fraction. Used in surface-volume matching.')])
parts('water','prior','fluid/forcing.py:29','mass_accounting',[('density',998.2,'kg/m^3','Mass conversion only. No density-dependent feedback on the bottle or pressure projection.')],conf='medium')
parts('water','derived','fluid/config.json#liquid_mass_g','mass_accounting',[('mass',fc['liquid_mass_g']*.001,'kg','Reported mass from the fitted volume and assumed density. No two-way coupling.')])
parts('fluid_solver','prior','fluid/config.json#gravity_m_s2','forward',[('gravity_magnitude',fc['gravity_m_s2'],'m/s^2','World gravity applied down the Y axis and transformed into the accelerating bottle frame.')],conf='high')
parts('fluid_solver','numerical','fluid/config.json','forward',[
 ('grid_spacing',fc['grid_mm']*.001,'m','Staggered pressure and velocity grid spacing.'),('substeps',fc['substeps'],'1','Substeps per captured interval.'),
 ('settling_steps',fc['foregoing_settle_steps'],'1','Pre-roll before storing the initial liquid state.'),('pressure_sweeps',fc['projection_sweeps'],'1','Pressure correction iterations per substep.'),
 ('flip_fraction',fc['flip_fraction'],'1','Velocity transfer weight. The PIC contribution produces numerical dissipation.'),
 ('particle_count',fc['particles'],'1','Number of equal-weight particles.')])
parts('fluid_solver','derived','fluid/flip.cpp:19-54','forward',[('time_step',dt/fc['substeps'],'s','Camera interval divided by six.'),('pic_fraction',1-fc['flip_fraction'],'1','Complement of the FLIP fraction. This coefficient does not represent viscosity.')],conf='high')
parts('fluid_solver','numerical','fluid/forcing.py:15-28','initialization',[('initial_lattice_spacing',.0032,'m','Seed spacing before selecting the lowest particles in effective gravity.'),('seed_inset',.00135,'m','Initial wall exclusion distance.'),('acceleration_filter_sigma',2.4*dt,'s','Pose second derivative filter width.'),('angular_filter_sigma',1.85*dt,'s','Angular velocity filter width.')])
parts('fluid_solver','numerical','fluid/flip.cpp:31-121','forward',[
 ('particle_wall_inset',.0012,'m','Particle-centre offset. It is unrelated to PET wall thickness.'),
 ('particle_separation',.003,'m','Trigger radius for pairwise separation every second step.'),
 ('separation_gain',.33,'1','Fraction of the short-range pair correction per particle.'),
 ('speed_limit',1.2,'m/s','Cap on particle velocity. Advection uses interpolated grid velocity.'),
 ('pressure_memory',.995,'1','Warm-start carryover for previous pressure correction.'),
 ('projection_relaxation',1.75,'1','Relaxation numerator divided by the count of open neighbours.'),
 ('cell_activation_threshold',2.75,'1','Threshold on weighted particle count for active fluid cells.'),
 ('crowding_threshold',6.40,'1','Weighted particle occupancy threshold for divergence bias.'),
 ('crowding_speed_gain',.033,'m/s','Divergence correction per excess weighted particle.'),
 ('grid_count_x',16,'1','Grid resolution in the first transverse direction.'),
 ('grid_count_y',16,'1','Grid resolution in the second transverse direction.'),
 ('grid_count_z',38,'1','Grid resolution along the bottle.')])
parts('fluid_solver','numerical','fluid/surface.py:9','surface',[('reconstruction_voxel',.002,'m','Density field for isosurface extraction, separate from the pressure grid.')])
scene='eggplant'
em=sec('egg/metrics.json');ed=sec('veg/guard/dynamics.json');gm=arrays('veg/guard/model.npz')
assert np.isclose(1/em['fps'],dt)
interval('egg/metrics.json#fps')
parts('fruit','measured','egg/metrics.json','calibration',[
 ('stereo_skin_height',em['calibrated_skin_height_mm']*.001,'m','Pooled stereo estimate for intact skin used in the diameter prior. Resolution is inadequate for local compression.'),
 ('stereo_slice_height',em['calibrated_disk_height_mm']*.001,'m','Pooled median disk height used to regularise station spacing.')],conf='low')
parts('fruit','derived','egg/solve.py:8-18','geometry',[('length',gm['widths'].sum()*.001,'m','Sum of the eleven station lengths.'),('reference_diameter',em['approx_reference_diameter_mm']*.001,'m','Weighted combination of stereo skin height at 46 percent and 56 mm at 54 percent.')])
for j,x in enumerate(gm['widths']):
 record('fruit',f'station_{j+1:02d}_length',x*.001,'m','derived' if 0<j<10 else 'prior','veg/guard/model.npz#widths','Fixed material coordinates. Interior spacings blend 82 percent original guess and 18 percent stereo height. End pieces use fixed priors.','geometry')
for j,x in enumerate(gm['cut']):
 record('events',f'cut_{j+1:02d}_reference_time',(x-24)*dt,'s','derived','veg/guard/model.npz#cut',f'Base trajectory switch at original F{x}, relative to F24. Visual release contributes 76 percent. This does not measure fracture onset.','event_alignment')
parts('blade','prior','veg/guard/model.py:76-87','geometry',[
 ('length',np.ptp(gm['blade'][:,0])*.001,'m','Axial profile extent of the rigid blade.'),('height',np.ptp(gm['blade'][:,1])*.001,'m','Maximum blade profile height.'),
 ('edge_thickness',.00048,'m','Symmetric thickness with an offset of 0.24 mm at the first eight points.'),('spine_thickness',.0027,'m','Two 1.35 mm offsets at the remaining profile points.'),('handle_length',.122,'m','Handle profile spans -62 to +60 mm. Overlaps the blade at its heel.')])
for idx,axis in enumerate('xyz'):
 record('hand','tool_offset_'+axis,em['hand_to_tool_offset_mm'][idx]*.001,'m','fit','egg/metrics.json#hand_to_tool_offset_mm','Hand-frame tool transform from the initial knife registration, before clearance correction.','kinematics')
for idx,ax in enumerate(['yaw','pitch','roll']):
 record('hand','tool_'+ax,em['local_yaw_pitch_roll_rad'][idx],'rad','fit','egg/metrics.json#local_yaw_pitch_roll_rad','Local knife orientation from hand registration before regularisation.','kinematics')
parts('board','prior','veg/guard/model.py:42-43','geometry',[('length',.802,'m','Board visual envelope and support domain.'),('width',.503,'m','Board visual envelope and support domain.'),('thickness',.027,'m','Model slab thickness, unrelated to plane-fit uncertainty.')])
parts('board','fit','veg/guard/guard_geom.py:8-9','geometry',[('slope_x',-.0083,'1','Rounded fitted board slope dy/dx from stereo world points.'),('slope_z',-.0267,'1','Rounded fitted board slope dy/dz from stereo world points.')])
parts('contact','numerical','veg/dynamics.py:137-151','contact',[('board_clearance',ed['board_inset_mm']*.001,'m','Support offset for resting sections.'),('support_axis_count',ed['axis_count'],'1','Directions used by the planar separation solver.')])
parts('contact','numerical','egg/solve_knife.py:61','contact',[('initial_blade_board_clearance',.00058,'m','Floor for knife profile height in trajectory conditioning, before later guard corrections.')])
parts('hand','numerical','veg/guard/grip_guard.py:49-77','contact',[('base_vertex_margin',.00018,'m','Initial vertex projection padding for the hand mesh.'),('base_edge_margin',.00025,'m','Initial edge padding before refinement.'),('contact_iterations',14,'1','Base contact projection iterations.'),('refinement_step_limit',.00165,'m','Per-step cap before the 1.05 refinement multiplier.')])
d=ed['effective_deceleration']
record('contact','apparent_braking_acceleration',d['apparent_accel_mps2'],'m/s^2','fit','veg/guard/dynamics.json#effective_deceleration','Three visible centroid tracks. The measured motion includes tipping and external contact. Used by veg/dynamics.py at line 137. This is not Coulomb friction.','kinematics',[.003*9.81,9.81],'low','veg/fit_slide.py samples 41 log-spaced ratios of acceleration to gravity in [0.003, 1].')
record('contact','apparent_braking_ratio',d['mu_app'],'1','fit','veg/guard/dynamics.json#effective_deceleration','Ratio to 9.81 used to derive the braking input. The 10 percent score band spans 0.00620 to 0.02292. Do not transfer as a material coefficient.','calibration',[.003,1.],'low')
record('fruit','release_response_rate',em['damped_response_rate_per_s'],'1/s','fit','egg/metrics.json#damped_response_rate_per_s','Three visible release tracks fitted to a critically damped response. This rate describes trajectory recovery, not tissue damping.','kinematics',[1.6,15],'low','egg/solve.py:102-116 bounded scalar search.')
parts('events','numerical','egg/solve.py:94-101','event_alignment',[('visual_release_weight',.76,'1','Base switch times blend RGB release with predicted lag.'),('predicted_lag_weight',.24,'1','Predicted contribution, followed by clipping and rounding.')])
# Interface for the current material-space section solver.
inpath=D/'egg_solver_input.json'
if inpath.exists():
 payload=json.loads(inpath.read_text());verified.add('study/parameters/egg_solver_input.json')
 for x in payload['records']:
  assert x['kind'] in {'fit','measured','prior','numerical','derived'}
  record(x['asset'],x['name'],x['value'],x['unit'],x['kind'],x.get('source','study/config.py'),x['evidence'],x.get('stage','cut_solver'),x.get('bounds'),x.get('confidence'),x.get('bounds_source','Solver input bounds supplied by the cut model author.' if 'bounds' in x else None))
elif '--draft' not in sys.argv:raise RuntimeError('The current cut solver export is required for final release.')
scene='bread'
bs=sec('bread/src/selection.json');bw=sec('bread/src/blocked_fit.json')
interval('bread/src/model.inc:40')
parts('loaf','prior','bread/src/selection.json','geometry',[(nm,v*.001,'m','Fixed material chart dimension before the search, held constant in all frames.') for nm,v in zip(['length','width','thickness'],bs['reference_xyz_mm'])]+[('mass',bs['mass_kg'],'kg','Nominal mass distributed equally across the material nodes.')])
for key,name,unit,why in [('compliance','edge_compliance','m/N','XPBD axial edge softness in an SI grid, with alpha equal to compliance divided by the squared substep. This is not an elastic modulus.'),('damping','velocity_decay_rate','1/s','Velocity decays exponentially each substep. Alternating windows gave 12 per second instead of 66.'),('coupling','observation_coupling','1','Strength multiplying the per-node observation weights at each projection pass.')]:
 v=bs['selected'][key];vv=[q[key] for q in bs['trials']];assert v==max(vv)
 record('loaf',name,v,unit,'fit','bread/src/selection.json#selected.'+key,why+' The forward fit reached the upper grid boundary. The final cache also includes separate observation and contact correction.','forward',[min(vv),max(vv)],'low','bread/src/calibrate.py:44, 45 settings over 31 nine-frame windows. Grid extremes only.')
parts('solver','numerical','bread/src/calibrate.py:18-23','forward',[('nodes_x',15,'1','Axial node count.'),('nodes_y',13,'1','Transverse node count.'),('nodes_z',3,'1','Through-thickness node count.'),('projection_passes',6,'1','Iterations per substep.'),('substeps',3,'1','Substeps per acquired interval.')])
parts('solver','numerical','bread/src/model.inc:9-77','forward',[('two_edge_compliance_factor',7,'1','Relative to the axial edge compliance.'),('face_diagonal_compliance_factor',2,'1','Relative to the axial edge compliance.'),('body_diagonal_compliance_factor',3,'1','Relative to the axial edge compliance.'),('barrier_activation_ratio',.28,'1','Forward orientation safeguard trigger. It is not a guarantee on the offline corrected mesh.'),('barrier_target_ratio',.305,'1','Per-projection target for near-inverted tetrahedra.'),('velocity_limit',2.,'m/s','Upper bound on estimated nodal speed.'),('contact_projection_gain',.77,'1','Deepest kinematic sphere correction applied twice per projection sequence.'),('time_step',dt/3,'s','Forward integration interval.')])
parts('loaf','numerical','bread/src/kernel.hpp:32-38','forward',[('volume_penalty_scale',600,'Pa','In the tetrahedral XPBD volume constraint alpha equals absolute rest volume divided by this scale and squared substep. It is an effective solver setting.')])
parts('hand','prior','bread/src/model.py:11-27','contact',[('thumb_tip_radius',.0098,'m','Kinematic collision sphere.'),('central_tip_radius',.0083,'m','Index, middle and ring fingertip proxies.'),('little_tip_radius',.0075,'m','Kinematic little finger collision sphere.'),('palm_radius',.0145,'m','Palm proxy away from little finger.'),('ulnar_palm_radius',.0123,'m','Palm proxy at the little finger.')])
parts('hand','numerical','bread/src/calibrate.py:10-16','forward',[('tactile_falloff_length',.021,'m','Spatial Gaussian sigma of the normalised tactile anchor response.'),('proximity_falloff_length',.022,'m','Spatial Gaussian sigma for nearest hand anchor.'),('baseline_weight',.70,'1','Minimum observation input before the fitted coupling.'),('tactile_weight',.79,'1','Local tactile contribution.'),('aggregate_grip_weight',.18,'1','Relative aggregate grip proxy, not newtons.'),('proximity_weight',.52,'1','Nearest-anchor proximity gain.')])
# Optional material priors for new solvers. No record in this section can enter a run file.
def assume(asset,key,v,unit,lo,hi,why,source='Engineering assumption for model transfer',conf='low',basis='Proposed sensitivity sweep. New measurements should replace these limits.'):
 record(asset,key,v,unit,'assumed',source,why,'transfer_only',[lo,hi],conf,basis)
def material(asset,label,E,nu,rho,zeta):
 for key,unit,(v,l,h),note in [
  ('young_modulus','Pa',E,'Small-strain tangent modulus.'),
  ('poisson_ratio','1',nu,'Isotropic Poisson ratio.'),
  ('density','kg/m^3',rho,'Bulk mass per volume.'),
  ('damping_ratio','1',zeta,'Modal fraction of critical damping, independent of the frame rate.')]:
  assume(asset,key,v,unit,l,h,label+' '+note)
def friction(pair,static,sliding):
 for key,v,note in [('static_friction',static,'onset of sliding'),('kinetic_friction',sliding,'sliding')]:
  assume(pair,key,v,'1',round(v*.5,8),round(min(1.5,v*1.6),8),'Coulomb coefficient for '+note+'. Enforce kinetic <= static for this pair. Recalibrate on the actual surfaces.')
def glove():
 material('hand','Effective gloved finger pad, not the MANO kinematic driver.',(85000,15000,500000),(.45,.35,.49),(1030,900,1200),(.32,.08,.7))
 assume('hand','pad_thickness',.007,'m',.003,.013,'Effective compliant layer over the kinematic bone proxy.')
 assume('hand','effective_pad_mass',.008,'kg',.002,.025,'Optional effective inertia of one fingertip pad. Do not assign to the full hand.')
 assume('hand','mass',.43,'kg',.22,.7,'One whole hand if replaced by a dynamic body. Excludes forearm and tool.')
scene='bottle'
material('bottle','Assumed isotropic PET shell.',(2.4e9,1.2e9,4e9),(.38,.32,.44),(1380,1300,1450),(.035,.005,.12))
assume('bottle','wall_thickness',.00028,'m',.00012,.0007,'Thin-wall structural estimate. The two geometric envelopes are independent proxies and their gap is not a wall measurement.')
assume('bottle','dry_mass',.014,'kg',.007,.035,'Empty lightweight body, cap excluded. Weigh the dry body to replace.')
material('cap','Assumed HDPE cap. Polymer grade unverified.',(.9e9,.4e9,1.6e9),(.42,.33,.47),(950,900,980),(.055,.01,.15))
assume('cap','wall_thickness',.0015,'m',.0007,.0028,'Structural shell estimate, distinct from the rib envelope.')
assume('cap','mass',.0023,'kg',.001,.005,'Cap only, without a detached ring.')
assume('thread','breakaway_torque',.45,'N*m',.05,1.8,'Illustrative screw release threshold. Angular gain does not identify torque.')
assume('thread','rotational_damping',.008,'N*m*s/rad',.0001,.05,'Linear viscous resistance about the helical axis if a dynamic joint replaces the kinematic integrator.')
friction('cap_bottle',.28,.2);friction('hand_bottle',.65,.48);friction('hand_cap',.72,.55)
assume('water','temperature',293.15,'K',283.15,303.15,'Temperate fresh water for a solver with physical fluid coefficients. No thermometer was recorded.')
assume('water','dynamic_viscosity',.001002,'Pa*s',.000797,.00131,'Rounded liquid-water value near 293.15 K and 0.1 MPa. The run uses FLIP/PIC numerical dissipation only.','https://iapws.org/public/documents/fKF3T/LiquidWater.pdf','medium','Approximate 283 to 303 K sensitivity range near 0.1 MPa.')
assume('water','surface_tension',.07274,'N/m',.0711,.0743,'Rounded clean water-vapor reference at 293.15 K. The FLIP run has no explicit surface-tension force.','https://iapws.org/technical-guidance/release/Surf-H2O','medium','Approximate clean-water sensitivity from 283 to 303 K.')
assume('water','contact_angle_on_pet',math.radians(75),'rad',math.radians(45),math.radians(105),'Illustrative 75 degree static angle measured through liquid. The cited study motivates sensitivity to surface treatment. No angle was measured on this bottle.','https://www.mdpi.com/2073-4360/16/11/1552')
assume('water','bulk_modulus',2.2e9,'Pa',2e9,2.4e9,'Only for a compressible water formulation. Use a stable time step for its sound speed.')
glove()
scene='eggplant'
material('blade','Steel blade proxy.',(2e11,1.8e11,2.2e11),(.29,.26,.32),(7800,7500,8200),(.006,.001,.03))
assume('blade','knife_mass',.19,'kg',.09,.38,'Complete knife including handle. Do not add a second handle mass.')
assume('blade','edge_radius',.000025,'m',.000005,.00012,'Physical edge tip radius for a sharp wedge law. Do not infer this from the 0.48 mm proxy thickness.')
material('board','Effective wood normal to a chopping surface. No wood species measurement.',(.9e9,.15e9,3e9),(.3,.2,.45),(620,400,850),(.04,.005,.18))
assume('board','mass',.802*.503*.027*620,'kg',3.,10.,'Model slab dimensions multiplied by an assumed wood density of 620 kg/m^3. Use a fixed support for a stationary board.')
material('flesh','Porous aubergine pulp.',(600000,200000,1600000),(.35,.18,.47),(700,400,960),(.25,.06,.65))
rows[-4].update(source='https://doi.org/10.1080/10942912.2015.1045515',evidence='Rounded transfer guess near published middle-section compression results. Storage, fruit region, ripeness and loading rate differ. This is not a fit to the recording.')
material('skin','Thin resilient peel, treated as a membrane.',(6e6,1e6,3e7),(.38,.23,.48),(950,650,1150),(.14,.03,.45))
assume('skin','thickness',.00045,'m',.00015,.0012,'Thin peel estimate, unresolved by the stereo depth samples.')
# Integrate sectional polygon areas over reconstructed stations in metres.
fruit_volume=0.
for i in range(11):
 p=gm[f'r_{i}'].astype(float)*.001
 x=p[:,:,0].mean(1);A=.5*np.abs(np.sum(p[:,:,1]*np.roll(p[:,:,2],-1,axis=1)-p[:,:,2]*np.roll(p[:,:,1],-1,axis=1),axis=1))
 fruit_volume+=np.sum(np.diff(x)*.5*(A[:-1]+A[1:]))
assume('fruit','mass',fruit_volume*700,'kg',fruit_volume*400,fruit_volume*960,'Full unsliced mass from trapezoidal section volume times an assumed effective bulk density. Use this lumped mass or integrate layers, never both.','Engineering assumption using veg/guard/model.npz#r_0..r_10')
for a,g,lo,hi,s,l,h in [('flesh',35,3,200,80000,10000,300000),('skin',230,20,1200,1200000,100000,8000000)]:
 assume(a,'fracture_energy',g,'J/m^2',lo,hi,'Hypothetical mode-I cohesive work per unit crack area. Requires cutting work and section-area measurements.')
 assume(a,'peak_traction',s,'Pa',l,h,'Illustrative cohesive strength, independent of the tactile ADC scale.')
 assume(a,'failure_opening',2*g/s,'m',1e-5,.01,'Triangular cohesive law only. Full separation opening = 2 fracture energy / peak traction. Recompute after changing either input.')
friction('fruit_board',.4,.28);friction('blade_flesh',.22,.16);friction('blade_skin',.27,.19);friction('hand_knife',.68,.51);friction('hand_fruit',.62,.43)
assume('fruit_board','normal_restitution',.08,'1',.01,.28,'Small bounce after separation and landing.')
glove()
scene='bread'
rest=arrays('bread/src/forward.npz')['rest']*.001
tet=[]
for k in range(2):
 for j in range(12):
  for i in range(14):
   a=i+15*j+195*k;b,c,d=a+1,a+15,a+195;e,f,g,h=c+1,d+1,d+15,d+16
   tet.extend([(a,b,e,h),(a,e,c,h),(a,c,g,h),(a,g,d,h),(a,d,f,h),(a,f,b,h)])
t=rest[np.array(tet)];bv=np.sum(np.abs(np.linalg.det(t[:,1:]-t[:,0:1])))/6
assert len(tet)==2016 and .00017<bv<.00025
material('crumb','Effective porous crumb. Moisture and strain history unmeasured.',(22000,3000,120000),(.18,.02,.36),(bs['mass_kg']/bv,120,440),(.35,.12,.78))
rows[-2].update(source='Engineering assumption using bread/src/forward.npz#rest',evidence='Nominal 65 g divided by the integrated 2016-tetrahedron reference volume. Use as homogeneous bulk density or re-normalise with the crust.')
assume('crumb','compressive_yield_stress',4500,'Pa',500,25000,'Illustrative plateau onset for a compressible foam constitutive model.')
assume('crumb','relaxation_time',.7,'s',.08,5.,'Single-mode viscoelastic relaxation guess. It is unrelated to the XPBD velocity filter.')
material('crust','Outer baked layer, optional for a layered simulation.',(190000,30000,2e6),(.24,.08,.4),(400,180,720),(.18,.03,.6))
assume('crust','thickness',.0018,'m',.0005,.004,'Outer layer thickness if an explicit crust is added.')
friction('hand_crumb',.65,.45);friction('hand_crust',.55,.36);glove()
scene='bottle'
release_bottle=sec('study/bottle/solver_input.json')
for x in release_bottle['records']:
 srcname=x['evidence'].split()[0].rstrip(',')
 record(x['asset'],x['name'],x['value'],x['unit'],x['kind'],'study/bottle/'+srcname,x['evidence'],'surface' if x['asset']=='water' else 'contact')
scene='bread'
parts('hand','numerical','study/bread/fix.py','contact',[('patch_kernel_sigma',.0068,'m','Gaussian support of the initial hand correction in the measured subdivision basis.'),('temporal_filter_sigma',.65*dt,'s','Gaussian smoothing of the first pass before contact re-projection.'),('projection_target',.000215,'m','Target gap in the preliminary local normal projection. No minimum gap guarantee.'),('initial_detection_margin',.00021,'m','First-pass proximity threshold for hand samples.'),('correction_sweeps',8,'1','Maximum per-frame sweeps in each contact stage.')])
parts('hand','numerical','study/bread/prep.py','contact',[('cage_seed_limit',.0034,'m','Cap on the first cage displacement before exact mesh correction. It is not a bound on the final correction.')])
parts('hand','numerical','study/bread/target.py','contact',[('final_face_step',.00021,'m','Incident face retraction in the level-two subdivision stencil.'),('final_face_iteration_limit',20,'1','Maximum polish iterations. No scene required more than seven.')])
parts('environment','numerical','study/bread/scan.py','contact',[('table_z',-.172,'m','Height of the uncalibrated studio tabletop. One scene unit equals 0.1 m.')])
verified.update(['study/bread/project/hand_0.mdd','study/bread/project/hand_1.mdd','study/bread/project/loaf.mdd'])
scene='eggplant'
peel=sec('study/cache/peel_fit.json');verified.update(['study/fracture.py','study/obs/cut_audit.csv','study/obs/band_observations.csv'])
import csv
obs=list(csv.DictReader(open(R/'study/obs/cut_audit.csv')))
for e in obs:
 record('events',f"cut_{int(e['event']):02d}_onset_proxy",(int(e['old_geom_contact_proxy'])-24)*dt,'s','derived','study/obs/cut_audit.csv','First time the prior blade slot exceeds 0.2 mL for three frames. Model-derived contact proxy, relative to frame 24.','cut_solver',conf='low')
for e in peel:
 event=int(e['event']); rgb=e['source'].startswith('RGB')
 for f,v in zip(e['frame'],e['proxy_radians']):
  why='Anchor of the pre-release interpolation at zero rotation.' if v==0 else ('Interpolated proxy at release extrapolated from the last band sample.' if f==gm['cut'][event-1] else 'Projected pale band width divided by the model diameter, then mapped through arcsine. This is not a calibrated three-dimensional angle.') if rgb else 'Fallback angular prior for an ambiguous or occluded cut.'
  record('peel',f'cut_{event:02d}_frame_{int(f):04d}',v,'rad','derived' if rgb and v else 'prior','study/cache/peel_fit.json#event'+str(event),why,'cut_solver',conf='low')
# Stage-specific settings in the final cache correction.
scene='bread'
parts('loaf','numerical','study/bread/stage.py','self_contact',[
 ('fold_trial_limit',.3,'rad','Largest symmetric fold-angle candidate in the initial sweep. Applied only where a fold is flagged.'),
 ('shape_temporal_sigma',.86*dt,'s','Time filter for material-cage corrections. Intersecting smoothed frames are projected again.'),
 ('local_regularization_step',.2,'1','Local in-layer smoothing gain for near-topological folds.'),
 ('fold_minimum_volume_ratio',.06,'1','Candidate rejection threshold on the minimum oriented tetrahedral volume ratio.')])
parts('loaf','numerical','study/bread/geometry.py','self_contact',[('recovery_activation_ratio',.09,'1','Trigger used in the post-fit orientation safeguard.'),('recovery_target_ratio',.125,'1','Volume ratio targeted for a flagged element.'),('recovery_iteration_limit',35,'1','Maximum sequential sweeps for one candidate.')])
parts('hand','numerical','study/bread/fingers.py','self_contact',[('finger_separation_iterations',26,'1','First hand-internal collision stage.'),('temporal_regularization',.28,'1','Early fraction of a time-smoothed separation update.'),('local_smoothing_weight',.54,'1','Local cage relaxation at folded fingers.'),('loaf_motion_sigma',.016,'m','Spatial falloff when propagating the corrected bread motion to nearby finger pads.')])
parts('hand','numerical','study/bread/combined.py','contact',[('post_fold_margin',.000165,'m','Target gap during alternating hand and loaf projection.'),('post_fold_step_cap',.00210,'m','Per-step cap for hand-to-loaf re-projection.'),('post_fold_iterations',7,'1','Contact sweeps per interleaved projection stage.')])
parts('hand','numerical','study/bread/exactfix.py','self_contact',[('polish_iteration_cap',38,'1','Maximum updates at Blender-specific residuals.'),('polish_initial_step',.00016,'m','Inward face correction before the seventh sweep.'),('polish_late_step',.00026,'m','Inward face correction during later sweeps.')])
scene='eggplant'
parts('solver','numerical','study/fracture.py:22-27','cut_solver',[('axial_layers',14,'1','Axial samples per material station.'),('half_section_angular_samples',19,'1','Nodes on each non-central semicircular ring.'),('radial_rings',4,'1','Non-central rings per cross section.')])
parts('solver','numerical','study/project_contacts.py','contact',[('section_projection_iterations',14,'1','Cap on the pairwise projection iterations.'),('section_softening_length',.0002,'m','Smoothing length of the positive-part operation used in directional compression.')])
verified.update(['study/bread/clean/hand_0.mdd','study/bread/clean/hand_1.mdd','study/bread/clean/loaf.mdd','study/bread/clean_audit.json','study/bread/clean_metrics.json','study/bottle/contact_summary.json','study/bottle/release/hand0.mdd','study/bottle/release/hand1.mdd'])

scene='eggplant'
hand_final=sec('study/handaudit/joint/solver_input.json')['records']
for q in hand_final:
 if q['kind']=='derived':continue
 record(q['asset'],q['name'],q['value'],q['unit'],q['kind'],q['source'],q['evidence'],q['stage'])
verified.update(['study/handaudit/joint/'+k for k in ['hand0.mdd','hand1.mdd','audit.json','sleeve0.json']])
for stage_file in ['surface_records.py','compress_records.py','cut_calibration.py','final_checks.py']:
 exec(compile((D/stage_file).read_text(),stage_file,'exec'))
import shutil,subprocess
version='1.1.0'
key={'type':'string','pattern':'^[a-z][a-z0-9_]*$'};txt={'type':'string','minLength':1,'pattern':r'\S'};num={'type':'number'}
allowed='1 m kg s K Pa N rad m^3 kg/m^3 1/s m/s m/s^2 m/N N/m Pa*s J/m^2 N*m N*m*s/rad N*s/m m^2/s rad/s J N*s 1/m Pa*s/m N/m^2 kg/s m^2 kg*m^2 rad/s^2 N*m/rad'.split()
recprops={'id':{'type':'string','pattern':r'^(run|transfer)\.(bottle|bread|eggplant)\.[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$'},'scene':{'enum':scenes},'asset':key,'name':key,'unit':{'enum':allowed},'value':num,'kind':{'enum':['measured','fit','prior','derived','numerical','assumed']},'used_in_run':{'type':'boolean'},'stage':key,'source':txt,'evidence':txt,'confidence':{'enum':['low','medium','high']},'bounds':{'type':'array','minItems':2,'maxItems':2,'items':num},'bounds_source':txt}
rec={'type':'object','additionalProperties':False,'properties':recprops,'required':list(recprops),'allOf':[{'if':{'properties':{'used_in_run':{'const':False}}},'then':{'properties':{'kind':{'const':'assumed'},'stage':{'const':'transfer_only'},'id':{'pattern':r'^transfer\.'}}},'else':{'properties':{'kind':{'not':{'const':'assumed'}},'stage':{'not':{'const':'transfer_only'}},'id':{'pattern':r'^run\.'}}}}]}
props={'version':{'const':version},'scope':{'enum':['run','transfer']},'scene':{'enum':scenes+['all']},'description':txt,'records':{'type':'array','minItems':1,'items':{'$ref':'#/$defs/record'}}}
schema={'$schema':'https://json-schema.org/draft/2020-12/schema','title':'Physical parameters in SI','type':'object','additionalProperties':False,'required':list(props),'properties':props,'$defs':{'record':rec},'allOf':[]}
for k,v,k2,v2 in [('scope','run','used_in_run',True),('scope','transfer','used_in_run',False)]+[('scene',s,'scene',s) for s in scenes]:
 schema['allOf'].append({'if':{'properties':{k:{'const':v}}},'then':{'properties':{'records':{'items':{'properties':{k2:{'const':v2}}}}}}})
write(pkg/'schema.json',schema)
idx={'version':version,'source_run':R.name,'cut_model_export_included':inpath.exists(),'collections':{}}
for group in ['run','transfer']:
 path=pkg/group;path.mkdir(exist_ok=True)
 sub=sorted((x for x in rows if x['used_in_run']==(group=='run')),key=lambda x:x['id']);assert len(set(x['id'] for x in sub))==len(sub)
 info={'records':len(sub),'json':group+'/library.json','csv':group+'/library.csv','flat_si':group+'/flat_si.json','scenes':{}}
 for s in scenes+['all']:
  rec=[x for x in sub if x['scene']==s or s=='all']
  desc='Suggested starting values for new solvers only. All values are assumptions.' if group=='transfer' else 'Physical inputs, effective parameters and numerical settings from the recorded pipeline.'
  f='library.json' if s=='all' else s+'.json'
  write(path/f,{'version':version,'scene':s,'scope':group,'description':desc,'records':rec})
  if s!='all':info['scenes'][s]={'file':group+'/'+f,'records':len(rec)}
 idx['collections'][group]=info
 write(path/'flat_si.json',{x['id']:x['value'] for x in sub})
 with open(path/'library.csv','w',newline='') as f:
  fields='id scene asset name value unit kind used_in_run confidence stage lower_bound upper_bound bounds_source source evidence'.split()
  out=csv.DictWriter(f,fields);out.writeheader()
  for row in sub:
   line=row.copy();line['lower_bound'],line['upper_bound']=line.pop('bounds');line['used_in_run']=json.dumps(line['used_in_run']);out.writerow(line)
write(pkg/'index.json',idx)
verified.update(['veg/dynamics.py','veg/fit_slide.py','fluid/fit.csv','bread/src/base3.py','egg/events.csv','study/bread/contact_summary.json'])
write(pkg/'source_sha256.json',{p:sha(R/p) for p in sorted(verified)})
write(pkg/'checks_from_run.json',dict(cap_grid_candidates=len(cg),cap_training_pairs=tw['train_pairs'],cap_validation_pairs=tw['validation_pairs'],cap_validation_median_error_rad=math.radians(tw['constrained'][2]),cap_raw_baseline_median_error_rad=math.radians(tw['baseline'][2]),water_fill_grid=[r[0] for r in wa['fit']],water_training_mean_absolute_error_m=min(r[-1] for r in wa['fit'])*.001,water_held_out_mean_absolute_error_m=wa['holdout_MAE_mm']*.001,eggplant_station_volume_m3=fruit_volume,eggplant_slope_only_static_friction_lower_bound=ed['static_friction_lower_bound_from_slope_only'],eggplant_lag_before_visual_conditioning_error_s=em['lag_prediction_heldout_mae_s'],bread_reference_volume_m3=bv,bread_reference_tetrahedra=len(tet),bread_candidates=len(bs['trials']),bread_fit_windows=len(bs['window_centers']),bread_alternate_window_damping_per_s=bw['best_on_fit']['params'][1]))
print(json.dumps(idx,indent=1))
brc=read('study/bread/clean_audit.json')
wtc=read('study/bottle/contact_summary.json')['water']
z=json.loads((pkg/'checks_from_run.json').read_text())
z.update(water_final_cache_fit_mean_absolute_error_m=wtc['final_level_fit']['mean_absolute_mm']*.001,water_final_cache_holdout_mean_absolute_error_m=wtc['final_level_holdout']['mean_absolute_mm']*.001,bread_minimum_tetrahedral_volume_ratio=brc['geometry']['min_tet_ratio'],bread_visible_depth_capped_mean_absolute_error_m=brc['geometry']['depth_capped25_mm']*.001,bread_maximum_node_change_m=brc['loaf']['max_shift_mm']*.001,bread_minimum_studio_clearance_m=brc['measurements']['after']['min_clearance_to_table_mm']*.001)
z.update({'eggplant_'+q['name']+'_m':q['value'] for q in hand_final if q['kind']=='derived'})
z.update(bake_extra)
write(pkg/'checks_from_run.json',z)
for n in ['validate.py','README.md']:shutil.copy2(D/n,pkg/n)
subprocess.run([sys.executable,str(pkg/'validate.py'),'--check-source',str(R)],check=True)
with open(pkg/'SHA256SUMS','w') as f:
 for p in sorted(pkg.rglob('*')):
  if p.is_file() and p.name!='SHA256SUMS':f.write(sha(p)+'  '+p.relative_to(pkg).as_posix()+'\n')
if inpath.exists():shutil.make_archive(str(D/'physics_parameters'),'zip',D,'physics_parameters')
