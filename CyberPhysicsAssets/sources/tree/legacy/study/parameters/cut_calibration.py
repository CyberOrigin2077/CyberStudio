parts('solver','numerical','study/fracture.py:47-52','cut_solver',[
 ('axial_edge_reference',.0023,'m','Reference step for screened elasticity along the material axis.'),
 ('perimeter_edge_reference',.0037,'m','Reference step in the local circumferential direction.'),
 ('radial_edge_reference',.0066,'m','Reference step for radial links in each half-cylinder.')])
parts('hand','numerical','study/fracture.py:137-148','cut_solver',[
 ('grip_baseline',.28,'1','Floor for the compression cue. A relative signal cannot establish an absolute force.'),
 ('relative_tactile_gain',.72,'1','Multiplier on the peak relative tactile reading.'),
 ('glove_load_gain',2.1,'1','Scale for the imposed glove-compression input before the screened solve.')])
parts('flesh','numerical','study/fracture.py:155-195','cut_solver',[
 ('blade_load_gain',1.17,'1','Multiplier on the local blade load before deformation.'),
 ('radial_compression_limit_fraction',.22,'1','Local upper bound on inward displacement relative to the radial coordinate. This precedes surface collision projection.'),
 ('axial_front_offset',.0015,'m','Advance applied to the transverse-cut damage ramp.'),
 ('longitudinal_front_offset',.0018,'m','Advance applied to the longitudinal-cut damage ramp.'),
 ('transverse_loaded_half_opening',.00174,'m','Loaded term for the transverse slit, blended with the residual half-gap.'),
 ('axial_opening_decay_exponent',1.65,'1','Power of normalized axial distance used to spread the opening.'),
 ('longitudinal_loaded_half_opening_increment',.00122,'m','Increment above the residual half-gap for the longitudinal slit.'),
 ('longitudinal_opening_decay_length',.012,'m','Spatial scale for the longitudinal half-opening field.'),
 ('later_cut_release_ramp',13*dt,'s','Video-conditioned lower bound for damage before release of longitudinal halves.'),
 ('plane_history_weight',.72,'1','Previous contact-plane contribution to the smoothing recurrence.')])
parts('peel','numerical','study/fracture.py:93-131','kinematics',[
 ('visible_band_fraction_cap',.87,'1','Upper clamp before the inverse sine of a projected band width.'),
 ('rotation_pivot_radius_fraction',.87,'1','Lower hinge offset from a reference section center.'),
 ('fall_time_scale',30*dt,'s','Decay time scale for the registered extra rotation after release.'),
 ('fall_angle_scale',1.38,'rad','Rotation scale used to fade the extra angle during free fall.')])
