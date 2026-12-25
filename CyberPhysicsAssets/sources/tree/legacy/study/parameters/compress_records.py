parts('solver','numerical','study/bake_surface.py','surface',[
 ('contact_screening_weight',1.2,'1','Graph Laplacian weight for a contact patch on the connected surface.'),
 ('core_axis_suppression',.98,'1','Suppress the principal-axis component when compressing an uncut core near a finger.'),
 ('surface_compression_iterations',48,'1','Upper bound on projection sweeps for a single hand.'),
 ('surface_compression_step',.00034,'m','Inward step at maximum normalized load. The solver stops once triangles clear.'),
 ('surface_board_margin',.000088,'m','Support correction for newly compressed connected domains.'),
 ('surface_plane_test_floor',.00002,'m','Minimum separation used by the final board-plane test.')])
parts('kerf','numerical','study/bake_surface.py','surface',[
 ('retry_translation_bound',.000056,'m','Symmetric per-axis bound of the reproducible world-space offset on retries. The initial trial applies no offset.'),
 ('retry_rng_frame_multiplier',50,'1','Multiply the source frame by this constant and add the zero-based trial index to reproduce the generator seed.'),
 ('sliver_iterations',10,'1','Limit on one-ring sliver repairs after rounding the meter and millimeter representations to float32.'),
 ('sliver_relaxation',.12,'1','Fraction of the neighbor averaging displacement per local update, subject to a step cap.'),
 ('sliver_step_limit',.000024,'m','Per-update movement limit for vertices affected by a local sliver.'),
 ('sliver_displacement_limit',.000105,'m','Maximum total offset from the raw clipped surface for a sliver repair.'),
 ('minimum_clipped_board_gap',.000025,'m','Candidate clearance threshold at the board before final float32 checks.')])
