# Read the actual baked tool envelope and weld schedule.
from scipy.spatial import ConvexHull,HalfspaceIntersection
from ast import literal_eval
scene='eggplant'
parts('environment','numerical','study/assemble_welded.py','geometry',[('matte_ground_y',.552,'m','World Y of the external studio ground. The physical support for the fruit is the inclined board.')])
parts('board','prior','veg/guard/model.py:42-43','geometry',[
 ('center_x',-.671,'m','Slab center in the reconstructed scene.'),
 ('center_y',.6931,'m','Slab center in the reconstructed scene.'),
 ('center_z',-.450,'m','Slab center in the reconstructed scene.'),
 ('edge_bevel',.009,'m','Model bevel at the board perimeter.')])
gate=arrays('study/cache/envelope.npz');gv=arrays('study/cache/grid.npz')
blade=gv['blade'];xy=blade[:14,:2]
eps=next(r['value'] for r in rows if r['id']=='run.eggplant.solver.blade_contact_margin')
half=ConvexHull(xy).equations.copy();half[:,-1]-=eps*1000*1.06
points=HalfspaceIntersection(half,xy.mean(0)).intersections;points=points[ConvexHull(points).vertices]
eg=eps*1000;retries=0
while True:
 th=np.interp(points[:,1],[-38.-eg,0,11],[.24,1.35,1.35])+eg*1.18
 shape=np.vstack([np.c_[points,sign*th] for sign in (1,-1)])
 pl=ConvexHull(shape).equations
 clearance=-(blade@pl[:,:3].T+pl[:,3]).max(1)
 if clearance.min()>eps*1000:break
 k=eg;eg*=1.03;retries+=1;assert eg<1.2
assert np.max(np.linalg.norm(gate['cutter'][:,None]-shape[None,:],axis=2).min(1))<1.e-6
parts('blade','numerical','study/steel.py','kerf',[
 ('support_profile_vertices',14,'1','The initial planar polygon uses one side of the steel profile.'),
 ('planar_margin_multiplier',1.06,'1','Multiply the clearance by this factor and translate the convex x-y support planes. Not a rescaling of the blade.'),
 ('normal_margin_multiplier',1.18,'1','Multiply the clearance by this factor and add it to the half-thickness in the local z direction.'),
 ('edge_transition_start',-.038,'m','Local knife y where the edge thickness starts to increase, before subtracting the clearance.'),
 ('edge_transition_end',0.,'m','Local knife y at the end of the edge taper.')])
parts('blade','derived','study/steel.py','kerf',[
 ('planar_support_offset',eps*1.06,'m','Offset of each support half-space in the blade profile plane.'),
 ('additional_half_thickness',eg*1.18*.001,'m','Extra thickness on each side, before any frame-specific retry.')])
parts('solver','numerical','study/project_contacts.py','contact',[
 ('plane_direction_candidates',12,'1','Number of circular samples at each refinement scale for the separating direction.'),
 ('plane_refinement_levels',7,'1','Successive radii in the separating-axis search.'),
 ('radial_falloff_extent',.7,'1','Relative support depth for directional component separation.'),
 ('projection_time_padding',dt,'s','One sample on each side of the initially detected blade-contact window.')])
parts('solver','numerical','study/weld.py','weld',[
 ('half_domains',22,'1','Half-domains in the 11 longitudinal stations before interface welding.'),
 ('surface_angular_intervals',36,'1','Periodic angular resolution after joining both halves.'),
 ('domain_preparation_lead',4*dt,'s','Connectivity changes four samples before the onset proxy so the upcoming interface can open. This time is not a measured fibre rupture.'),
 ('axial_intervals',13,'1','Adjacent longitudinal stations share one end ring.')])
catalog=sec('study/project/caches/domains.json')
assert len(catalog)==39
for f in range(24,3894):assert sorted(j for o in catalog if o['first']<=f<o['stop'] for j in o['parts'])==list(range(22))
bake_src=(R/'study/bake_surface.py').read_text()
schedule=literal_eval(re.search(r'for j,\(mul,eps\) in enumerate\((\[.*?\])\):',bake_src).group(1))
bake_files=['study/qa/surface_r%d.csv'%k for k in range(6)]
verified.update(bake_files)
baked=np.vstack([np.loadtxt(R/item,skiprows=1,delimiter=',') for item in bake_files])
assert np.array_equal(baked[:,0],np.arange(24,3894)) and np.sum(baked[:,7:])==0 and np.min(baked[:,3])>0
for j,(scale,simplify) in enumerate(schedule[:1+int(np.max(baked[:,6]))]):
 parts('kerf','numerical','study/bake_surface.py','surface',[
  ('trial_%02d_normal_scale'%j,scale,'1','Ordered candidate for scaling the closed guard in local z only. Accept the first valid triangulation.'),
  ('trial_%02d_simplify_tolerance'%j,simplify*.001,'m','Mesh simplification tolerance for this candidate in meters. Zero disables simplification.')])
bake_extra=dict(eggplant_blade_guard_regenerations=retries,eggplant_minimum_sampled_profile_clearance_m=clearance.min()*.001,eggplant_guard_hull_vertices=len(gate['cutter']),eggplant_guard_hull_faces=len(gate['cuttri']),eggplant_material_domains=len(catalog))
