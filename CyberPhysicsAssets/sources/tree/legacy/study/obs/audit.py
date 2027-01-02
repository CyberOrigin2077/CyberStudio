from measure import *
prox=np.genfromtxt(R/'veg/guard/cut_proximity_new.csv',delimiter=',',names=True)
exec(open('points.py').read().split('for k,pair')[0])
# Select a single manually audited transect across the pale band in each early-cut crop.
# Each entry gives a frame and an approximate seed on the band. Endpoints are thresholded.
def width(img,y,x0,delta=0):
 b,g,r=np.mean(img[y-2:y+3],0).T
 mask=(r>197+delta)&(g>150+delta)&(b>118+delta)
 runs=np.where(np.diff(np.r_[0,mask,0]))[0].reshape((-1,2))
 a=[(x1,x2) for x1,x2 in runs if x2-x1>=3]
 if not a:return (-1,-1)
 return min(a,key=lambda q:abs(q[0]+q[1]-2*x0))
panels=[]
with open('band_observations.csv','w') as fo:
 w=csv.writer(fo);w.writerow('event frame row_px left_px right_px_exclusive apparent_width_approx_mm interpretation'.split())
 for k,pair in enumerate(pairs):
  cells=[]
  for f,y,xc in pair:
   im=crop(k,f,225)[52:177,37:188].copy()
   x1,x2=width(im,y,xc)
   typ='visible_face_proxy' if 3<=k<=7 else 'ambiguous_blade_or_face'
   w.writerow([k+1,f,y,x1,x2,(x2-x1)*.5,typ])
   cv2.line(im,(x1,y),(x2-1,y),(22,175,255),1)
   for x in (x1,x2-1):
    cv2.line(im,(x,y-5),(x,y+5),(22,175,255),1)
   im=tag(im,f);cv2.rectangle(im,(0,104),(150,124),(16,12,7),-1);cv2.putText(im,'#%02d   ~%.1f mm'%(k+1,(x2-x1)*.5),(5,120),0,.47,(210,235,245),1,cv2.LINE_AA)
   cells.append(im)
  if 3<=k<=7: panels.append(np.hstack(cells+[np.zeros_like(cells[0])]*(4-len(cells))))
cv2.imwrite('transects.jpg',cv2.resize(np.vstack(panels),None,fx=1.65,fy=1.65,interpolation=cv2.INTER_CUBIC),[1,96])
with open('cut_audit.csv','w') as fo:
 w=csv.writer(fo);w.writerow('event phase window_start old_geom_contact_proxy near_grip_min old_max_incision rgb_release visible_clear prior_conditioned_split old_peak_kerf_frame old_peak_kerf_ml old_pre_split_kerf_ml old_kerf_reversal_pct old_pre_split_offset_mm rgb_face_transect'.split())
 for k,t in enumerate(cut):
  ev=d[k];a=old[old[:,0]==k+1];b=a[:,4]>.2;I=np.convolve(b.astype(int),np.ones(3),'valid')==3
  p=a[np.argmax(a[:,4])]
  w.writerow([k+1,ev['phase'],ev['start_frame'],int(a[np.argmax(I),1]) if np.any(I) else '',ev['near_grip_min'],int(prox[k]['max_incision_frame']),ev['rgb_release'],ev['visible_clear'],int(t),int(p[1]),round(p[4],3),round(a[-1,4],3),round((1-a[-1,4]/p[4])*100,1),prox[k]['lateral_offset_at_last_unsplit_mm'],'visible_face_proxy' if 3<=k<=7 else 'ambiguous' if k<10 else 'unresolved'])
s=np.load(R/'egg/table.npz')['data'];ss=s[(s[:,1]==0)&(s[:,0]>=350)&(s[:,0]<=1585)];f=ss[:,0].astype(int);x=ss[:,2];h=ss[:,3];cy=c['C'][f-24,1];mm=x*((cy-711)/h-1)
step=(cy-711)*mm/((x+mm)*(x+1+mm));print(len(f),np.percentile(step,[5,50,95]))
np.savetxt('stereo_step.csv',np.c_[f,x,h,step],fmt=['%d','%d','%.3f','%.3f'],delimiter=',',header='frame,disparity_mm,whole_mask_height_mm,height_step_mm',comments='')
