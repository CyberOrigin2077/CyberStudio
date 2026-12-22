# Stage-specific settings in the final cache correction.
scene='bread'
parts('loaf','numerical','study/bread/stage.py','self_contact',[
 ('fold_trial_limit',.3,'rad','Largest symmetric fold-angle candidate in the initial sweep. Not applied to every frame.'),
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
