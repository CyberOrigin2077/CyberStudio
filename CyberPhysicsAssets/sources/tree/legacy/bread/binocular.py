"""Read both RGB eyes. Reduced 4 px grids provide soft glove foreground and bread silhouette evidence."""
from observations import *
cv2.setNumThreads(1)
def field_rgb(im,hand):
 b,g,r=im.astype('f').transpose(2,0,1)
 white=((b-167)/53).clip(0,1)*((r-170)/56).clip(0,1)
 crust=((r-b-21)/30).clip(0,1)*((g-b-3)/9).clip(0,1)*((r-99)/43).clip(0,1)
 crumb=(((r+g)*.5-b-9)/32).clip(0,1)*((r-157)/35).clip(0,1)
 gloves=np.maximum(.65*white,np.minimum(1,(1.-.65*crust)*hand))
 food=np.maximum(crust,crumb)*(1.-.64*hand)
 bg=((r<174)&(r-b<32)).astype('f')
 reduce=lambda z:np.uint8(cv2.resize(z,(125,100),interpolation=cv2.INTER_AREA)*255)
 return np.stack([reduce(q) for q in [gloves,food,bg]])
def main():
 cap=cv2.VideoCapture(str(root/'03_processed/fisheye.mp4'))
 out=[];Cuv=uv.mean(axis=(1,3)).astype(int)
 for f in range(1776):
  ok=cap.grab()
  if f<128:continue
  im=cap.retrieve()[1]
  if (f-128)%30==0:
   blk=np.load(root/f'05_replay/vision/block31_{f:06d}.npz');mask=np.unpackbits(blk['mask'],axis=-1);orig=blk['origin'];assert blk['frame'][0]==f
  a=(f-128)%30;fields=[]
  for e in [0,1]:
   u,w=Cuv[f,e]
   x=u+e*1920
   rgb=im[w-200:w+200,x-250:x+250]
   assert rgb.shape==(400,500,3)
   seg=np.zeros((400,500),'uint8')
   for h in [e*2,e*2+1]:
    ox,oy=orig[a,h]-[u-250,w-200]
    i,j=max(0,ox),max(0,oy);l,r=min(400,oy+320),min(500,ox+320)
    if i<r and j<l:seg[j:l,i:r]|=mask[a,h,j-oy:l-oy,i-ox:r-ox]
   fields.append(field_rgb(rgb,seg))
  out.append(fields)
 np.savez_compressed('rgb.npz',field=np.stack(out),center=Cuv[128:])
 print('RGB',len(out),np.mean(out,axis=(0,3,4)))
if __name__=='__main__':main()
