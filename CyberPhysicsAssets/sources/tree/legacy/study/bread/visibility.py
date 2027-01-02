from pathlib import Path
import re,json,csv
source=[]
for line in Path('work/trial.log').read_text().splitlines():
 if line.startswith('source'):
  f,h,p,n,count,area=map(float,re.findall(r'[0-9.]+',line));source.append(dict(frame=int(f),object=['left','right','loaf'][int(h)],nonadjacent_intersections=int(p),incident_faces=int(n),primary_camera_visible_centroids=int(count),sum_area_of_selected_faces_mm2=area))
with open('self_visibility_samples.csv','w') as f:
 w=csv.DictWriter(f,list(source[0]));w.writeheader();w.writerows(source)
