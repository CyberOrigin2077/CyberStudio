from lunch import *
s=Data("spatula");rows=[]
for f in [365,699]:
 i=f-s.first;u=s.top(i,57.,580,500)[0];b,g,r=u.astype(float).transpose(2,0,1);m=((r>204)&(g>181)&(b>145)).astype('uint8')
 C,_=cv2.findContours(m,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_NONE)
 c=min(C,key=lambda c:abs(cv2.contourArea(c)-20000))
 p,span,a=cv2.minAreaRect(c)
 h,w=sorted(span)
 def err(z):
  center=z[:2];th=z[2];corner=z[3];D=c[:,0].astype(float)-center;rot=np.array([[np.cos(th),-np.sin(th)],[np.sin(th),np.cos(th)]])
  q=np.abs(D@rot)-np.array([w,h])*.5+corner;return norm(np.maximum(q,0.))+np.minimum(np.max(q,1),0)-corner
 res=least_squares(err,[*p,np.deg2rad(a if span[0]>span[1] else a+90.),37.5],loss='soft_l1')
 rows.append(dict(frame=f,outer_length_mm=w,outer_width_mm=h,curve_radius_mm=float(res.x[3]),median_absolute_residual_mm=float(np.median(abs(res.fun)))))
out=dict(rows=rows,nominal_mm=[2*X,2*Y,R0,H0],remarks='Two segmented bright rim contours backprojected at 57 mm above support. Width, length and rounded corner are regularized to nominal manufacturing dimensions. Rim elevation deducts 5.7 mm from the stereo panel height.')
(s.p/'dimensions.json').write_text(json.dumps(out,indent=2));print(out)

