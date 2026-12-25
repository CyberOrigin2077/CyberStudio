from pathlib import Path
import json
P=Path(__file__).resolve().parent;O=P/'joint'
audit=json.load((O/'audit.json').open());records=[]
def add(name,value,unit,code,note,kind='numerical'):
 records.append({'asset':'hand','name':name,'value':value,'unit':unit,'kind':kind,'source':'study/handaudit/'+code,'stage':'hand_contact','evidence':note})
add('render_subdivision_level',2,'1','realize.py','Both glove meshes are evaluated at the same second subdivision level for display and verification.')
add('contact_projection_iterations',18,'1','solver.py','Upper bound on simultaneous self-contact and tool projection iterations. Additional local repairs use the recorded mesh and its point-cache stencil.')
add('tool_projection_margin',.000085,'m','kernel.cpp','Normal offset applied to an intersecting tool triangle before local projection. Not a guaranteed global clearance.')
add('adjacent_patch_hops',6,'1','kernel.cpp','Nearby folds use spatial relaxation when their nearest cage vertices are at most six mesh edges apart.')
add('local_fold_relaxation',.51,'1','solver.py','Laplacian update weight for local control-mesh foldovers.')
add('contact_temporal_sigma',.77*519/15625,'s','solver.py','Gaussian time filter on separating displacement for the first four iterations.')
add('left_local_reference_frame',2424,'1','leftpatch.py','Observed local pose registered to the folded patch. Only its local correction is blended into affected frames.')
add('left_sleeve_peak_control_lift',.03675,'m','joint/sleeve0.json','Largest upward motion of the distal sleeve controls to clear the board and cut material. The sleeve solve leaves all 778 palm and finger controls unchanged.','derived')
for key,h in audit['hands'].items():
 add(key+'_peak_glove_correction',h['per_frame_peak_hand_surface_change_mm']['max']*.001,'m','joint/audit.json','Maximum evaluated glove-surface displacement relative to the previous contact cache. Excludes the sleeve.','derived')
 add(key+'_p95_frame_peak_glove_correction',h['per_frame_peak_hand_surface_change_mm']['p95']*.001,'m','joint/audit.json','95th percentile of per-frame maximum evaluated glove-surface displacement relative to the previous contact cache. Excludes the sleeve.','derived')
(O/'solver_input.json').write_text(json.dumps({'source':'study/handaudit/solver.py','records':records},indent=2)+'\n')

