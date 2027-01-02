#!/usr/bin/env python3
"""Physics in Motion. Run music.py and then edit.py in the film folder.
Needs FFmpeg with libx264, Python 3.10+, Pillow, OpenCV, NumPy, Ubuntu Mono and Nimbus Sans.
The source action is never retimed within a chapter. End frames are exclusive in the EDL.
"""
from pathlib import Path
import json,os,csv,sys,functools,subprocess as sp
from PIL import Image,ImageFont,ImageDraw
import cv2 as cv,numpy as np
cv.setNumThreads(1)
root=Path(__file__).resolve().parent
os.chdir(root)
base=Path(os.getenv("ASSET_ROOT",root.parent)).resolve()
cases=base/'cases'
masters=base/'renders'
BG=(13,18,24); W=(242,246,246); M=(109,227,204); B=(157,210,255); G=(165,181,194); A=(255,185,124)
chap=[
 ('pour',1230,'Water pouring','Effective outlet radius','4.71 mm'),
 ('onset',800,'Pour onset','Nozzle and neck angles','101.0°  /  88.9°'),
 ('scoop',370,'Water scooping','Ladle bowl radius','34.5 mm'),
 ('bottle',218,'Bottle cap twisting','Estimated initial fill','364 mL'),
 ('key',641,'Key selection','Eyelet to tip','58.69 mm'),
 ('box',288,'Lunch box opening','Container footprint','192.5 × 121.5 mm'),
 ('spatula',201,'Spatula lift','Container rim height','51.5 mm'),
 ('plate',104,'Plate sliding','Effective slide ratio','0.300'),
 ('bread',395,'Bread compression','Minimum model thickness','10.61 mm'),
 ('eggplant',1505,'Eggplant slicing','Cuts in the full take','19')]
@functools.lru_cache(60)
def font(size,weight):
 p={'b':'/usr/share/fonts/opentype/urw-base35/NimbusSans-Bold.otf',
    'r':'/usr/share/fonts/opentype/urw-base35/NimbusSans-Regular.otf',
    'm':'/usr/share/fonts/truetype/ubuntu/UbuntuMono-R.ttf'}[weight]
 return ImageFont.truetype(p,size)
def label(d,pos,t,size,color=W,w='r',anchor='ls'):
 d.text(pos,t,font=font(size,w),fill=color,anchor=anchor)
def bgr(im):return cv.cvtColor(np.asarray(im),cv.COLOR_RGB2BGR)
def ease(x):
 x=np.clip(x,0.,1.)
 return x*x*x*(10+x*(-15+6*x))
def cross(a,b,u):
 return cv.addWeighted(a,1-u,b,u,0.)
def bg():return Image.new('RGB',(1920,1080),BG)
def read_frames(k,start,n):
 # Optional direct access to the uncompressed render workspace. Both paths use the same RGB pixels.
 src=os.environ.get('FRAME_MAP')
 if src:
  path=Path(json.load(open(src))[k])
  for f in range(start,start+n):
   m=cv.imread(str(path/('%04d.png'%f)))
   assert m is not None
   yield m
 else:
  f0=int(next(csv.DictReader(open(masters/k/'main.csv')))['source_frame'])
  # Count frames for accuracy, independent of Matroska timestamp rounding.
  c=cv.VideoCapture(str(masters/k/'main.mkv'))
  for _ in range(start-f0):assert c.grab()
  for _ in range(n):
   ok,m=c.read();assert ok
   yield m
  c.release()
def mark(d,x,y,u=1.0):
 pts=[(0,0),(13,0),(18,-10),(25,11),(33,-19),(43,20),(51,-6),(58,5),(63,0),(76,0)]
 d.line([(x+u*dx,y+u*dy) for dx,dy in pts],fill=M,width=round(3.6*u),joint='curve')
def overlay_text(i):
 k,f,title,attr,val=chap[i]
 im=bg();d=ImageDraw.Draw(im)
 mark(d,56,64,.83)
 label(d,(137,74),'CYBERPHYSICS',26,W,'b')
 label(d,(1862,75),f'{i+1:02d}    /    10',29,M,'m','rs')
 d.line((56,106,1864,106),fill=(58,71,81),width=2)
 label(d,(56,161),'RECORDED VIEW',24,M,'b');label(d,(974,161),'SIMULATION',24,B,'b')
 label(d,(56,1011),title,70,W,'b')
 label(d,(1861,946),attr,30,G,'r','rs')
 label(d,(1862,1012),val,53,W,'r','rs')
 return bgr(im)
def chapter_tag(i):
 im=Image.new('RGB',(388,47),(14,19,25));d=ImageDraw.Draw(im)
 label(d,(0,31),f'{i+1:02d} / 10',22,M,'m')
 d.line((105,13,105,32),fill=(107,132,145),width=2)
 label(d,(126,31),'RECORDED VIEWS',18,M,'b')
 return bgr(im)
def dashboard(i,n,a):
 y=19 if i<4 else 6
 a[y:y+47,36:424]=tags[i]
 for j in range(10):
  x=36+186*j
  a[1067:1070,x:x+174]=((141,137,83) if j<i else (59,49,39))
  if j==i:a[1067:1070,x:x+int(174*(n+1)/300)]=M[::-1]
 return a
def place(im,pane,start,end,u):
 x,y,w,h=[round((1-u)*a+u*b) for a,b in zip(start,end)]
 im[y:y+h,x:x+w]=cv.resize(pane,(w,h),interpolation=cv.INTER_LINEAR)
def caseframes(i):
 k,first,*_=chap[i]
 head=overlay_text(i)
 v=cv.VideoCapture(str(cases/k/'Highlight.mp4'))
 assert v.isOpened() and int(v.get(cv.CAP_PROP_FRAME_COUNT))==300
 sim=read_frames(k,first,72)
 blank=bgr(bg())
 eye=cv.VideoCapture(str(root/'camera'/f'{k}.mp4'))
 assert eye.isOpened()
 real=(36,138,352,282) if i<4 else (36,112,470,377)
 phys=(776,138,644,514) if i<4 else (1012,112,872,683)
 for n in range(300):
  ok,fr=v.read();assert ok
  full=dashboard(i,n,fr)
  if n<72:
   u=ease((n-51)/20.)
   if n<51:shown=head.copy()
   elif n<=59:shown=cross(head,blank,ease((n-51)/8.))
   else:
    target=full.copy()
    for xx,yy,ww,hh in (real,phys):target[yy:yy+hh,xx:xx+ww]=BG[::-1]
    shown=cross(blank,target,ease((n-59)/12.))
   x,y,w,h=real
   ok,left=eye.read();assert ok
   place(shown,left,(56,186,890,714),real,u)
   if n==71:eye.release()
   place(shown,next(sim),(974,186,890,714),phys,u)
   if n>=69:shown=cross(shown,full,ease((n-69)/2))
  else:shown=full
  yield shown
 v.release()
def intro(out=False):
 k,f=('eggplant',1805) if out else ('pour',1155)
 w,h=1920,1080
 # An unmodified continuation of a render, with a left-side title matte.
 xs=np.arange(w,dtype=np.float32)
 opacity=ease((xs-573)/770.).astype('float32')
 backdrop=np.zeros((h,w,3),np.uint8);backdrop[:]=BG[::-1]
 mask=np.repeat(opacity[None,:,None],h,axis=0)
 layer=Image.new('RGBA',(1160,830),(0,0,0,0));d=ImageDraw.Draw(layer)
 mark(d,83,156,1.05);label(d,(189,167),'CYBERPHYSICS',31,M,'b')
 t=('Physics in','Motion') if not out else ('CyberPhysics',)
 if out:
  label(d,(79,442),t[0],135,W,'b')
  label(d,(87,538),'Physical parameter identification',42,W,'r')
  label(d,(87,663),'10 CASES     /     4 CAMERAS     /     2 HANDS',25,M,'m')
 else:
  label(d,(77,385),t[0],150,W,'b');label(d,(77,533),t[1],150,W,'b')
  label(d,(86,651),'From observation to simulation',43,W,'r')
 color=bgr(layer).astype('float32'); alpha=np.array(layer)[:,:,3,None].astype('float32')/255
 for n,pic in enumerate(read_frames(k,f,75)):
  m=cv.resize(pic,(1347,1080),interpolation=cv.INTER_CUBIC)
  raw=backdrop.copy();raw[:,573:]=m
  frame=(raw*mask+backdrop*(1-mask)).astype('uint8')
  u=ease((n+1)/15)
  offset=110+round((1-u)*26)
  area=frame[offset:offset+830,0:1160]
  area[:]=np.clip(area*(1-alpha*u)+color*alpha*u,0,255).astype('uint8')
  if out and n>55:frame=cross(frame,backdrop,ease((n-55)/19.))
  if not out and n<8:frame=cross(backdrop,frame,ease((n+2)/9.))
  yield frame
tags=[chapter_tag(i) for i in range(10)]
def edit_list():
 edl=[dict(start=0,end=75,title='Physics in Motion',case='pour',source_first=1155,source_last=1229)]
 for i,(k,f,title,attr,value) in enumerate(chap):
  edl.append(dict(start=75+i*300,end=375+i*300,title=title,case=k,source_first=f,source_last=f+299,attribute=attr,value=value))
 edl.append(dict(start=3075,end=3150,title='CyberPhysics',case='eggplant',source_first=1805,source_last=1879))
 Path('timeline.json').write_text(json.dumps(dict(fps=30,frames=3150,format='1920x1080',end_frame='exclusive',source_last='inclusive',score='Afterimage, original synthesized stereo score, 96 BPM',chapters=edl),indent=2,ensure_ascii=False)+'\n')
 Path('chapters.ffmeta').write_text(';FFMETADATA1\ntitle=Physics in Motion\nartist=CyberPhysics\n'+''.join(f"[CHAPTER]\nTIMEBASE=1/30\nSTART={a['start']}\nEND={a['end']}\ntitle={a['title']}\n" for a in edl))
def run():
 edit_list()
 review='--proof' in sys.argv
 groups=[intro()]+[caseframes(i) for i in range(10)]+[intro(True)]
 if review:
  proof=root/'proof';proof.mkdir(exist_ok=True)
  for j in [1,10]:
   for idx,frame in enumerate(groups[j]):
    if idx in ([36] if j in (0,11) else [21,61,74]):
     cv.imwrite(str(proof/f'{j:02d}_{idx:02d}.jpg'),cv.resize(frame,(950,534),interpolation=cv.INTER_AREA),[cv.IMWRITE_JPEG_QUALITY,93])
    if idx>=74:groups[j].close();break
  return
 cmd='ffmpeg -nostdin -loglevel error -y -f rawvideo -pix_fmt bgr24 -s 1920x1080 -r 30 -i pipe:0 -i score.wav -f ffmetadata -i chapters.ffmeta -map 0:v -map 1:a -map_metadata 2 -map_chapters 2 -vf scale=out_color_matrix=bt709:flags=accurate_rnd+full_chroma_int,format=yuv420p -c:v libx264 -preset veryfast -crf 15 -threads 6 -g 75 -colorspace bt709 -color_primaries bt709 -color_trc bt709 -c:a aac -b:a 192k -ar 48000 -movflags +faststart CyberPhysics_10_Film.mp4'.split()
 p=sp.Popen(cmd,stdin=sp.PIPE)
 count=0
 for j,g in enumerate(groups):
  for frame in g:
   p.stdin.write(memoryview(frame));count+=1
  print('chapter',j,'frames',count,flush=True)
 p.stdin.close()
 assert p.wait()==0 and count==3150
if __name__=='__main__':run()

