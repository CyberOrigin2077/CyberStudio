"""Summarize the saved-scene audit only when all three audited files per take still match."""
from pathlib import Path
import csv,hashlib,json
import numpy as np
base=Path(__file__).resolve().parent.parent
scenes=('key','box','spatula','plate','scoop','onset','pour')
def digest(path):
    h=hashlib.sha256()
    with path.open('rb')as f:
        for z in iter(lambda:f.read(1<<20),b''):h.update(z)
    return h.hexdigest()
rows=[]
for name in scenes:
    p=base/name
    report=json.loads((p/'qa/reopened.json').read_text())
    details=list(csv.DictReader((p/'qa/reopened.csv').open()))
    assert [int(row['frame'])for row in details]==np.load(p/'camera.npz')['ids'].tolist()
    for f,h in report['sha256'].items():assert digest(p/'project'/f)==h,(name,f)
    counts=report['flagged_frame_counts']
    assert all(n==sum(int(row[key])>0 for row in details)for key,n in counts.items())
    out=dict(scene=name,first_frame=report['first'],last_frame=report['last'],frames=report['frames'],rigid_bodies=len(report['objects'])-3,
             passed=report['pass_all'],frames_with_any_collision=report['unique_flagged_frames'])
    out.update({key+'_flagged_frames':count for key,count in counts.items()})
    out.update(report['support_clearance']);out.update(report['rigid_and_cache_metrics'])
    rows.append(out)
    print(name,out['frames'],out['passed'],out['frames_with_any_collision'],*[f"{val:.9g}" for val in [*report['support_clearance'].values(),*report['rigid_and_cache_metrics'].values()]])
with (base/'qa/reopened_summary.csv').open('w',newline='')as f:
    w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
counts=dict(scene_count=len(rows),frames=sum(r['frames']for r in rows),passed=all(r['passed']for r in rows),
            collision_frames=sum(r['frames_with_any_collision']for r in rows),
            min_hand_clearance_mm=min(min(r['left_table_gap_mm'],r['right_table_gap_mm'])for r in rows),
            min_rigid_clearance_mm=min(r['object_table_gap_mm']for r in rows),
            peak_metrics={key:max(r[key]for r in rows)for key in rows[0] if key.startswith('max_')})
print('Totals',counts)
metrics={'frame_counts':'Number of integer source frames with at least one flagged triangle pair or below-plane vertex. Multiple categories may overlap.',
         'support_gap_mm':'Smallest signed distance from evaluated vertices to the oriented workspace plane. Positive values are clear of the support.',
         'max_rms_scale_change':'Largest absolute relative change in the root-mean-square distance of rigid vertices to their centroid, compared with the first frame.',
         'max_basis_scale_error':'Largest departure from unity among the singular values of the world transform. Detects anisotropic scaling and shear.',
         'max_edge_length_change_mm':'Maximum change of the first edge of each evaluated rigid loop triangle across frames.',
         'max_local_vertex_change_mm':'Maximum change of any rigid vertex in its own coordinates, measured against the first frame.',
         'max_hand_cache_error_mm':'Maximum Euclidean difference between an evaluated hand vertex and its corrected source at the same frame.',
         'max_rigid_source_error_mm':'Maximum distance between an evaluated rigid vertex and the corresponding source mesh transformed by the fitted pose.',
         'limits':'Solid surface audit at discrete source frames. Water, shader-only detail, complete containment, swept intervals, physical force accuracy and optical agreement with the recordings are outside this test.'}
(base/'qa/reopened_summary.json').write_text(json.dumps(dict(summary=counts,definitions=metrics,scenes=rows),ensure_ascii=False,indent=2,allow_nan=False))

