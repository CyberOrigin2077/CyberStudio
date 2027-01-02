"""Run python3 rectify.py [output_directory]. 500 x 400, original frame numbers."""
import sys,cv2,numpy as np
from pathlib import Path
from camera_fit import raw_map, FIRST,LAST
import camera_bread as cam
cv2.setNumThreads(1)
output=Path(sys.argv[1]) if len(sys.argv)>1 else Path('rectified')
output.mkdir(parents=True,exist_ok=True)
capture=cv2.VideoCapture(str(cam.PROC/'fisheye.mp4'))
assert capture.isOpened()
for f in range(LAST+1):
    assert capture.grab(),f
    if f<FIRST:continue
    dst=output/('%04d.png'%f)
    if dst.exists():continue
    ok,img=capture.retrieve(); assert ok
    lhs=img[:,:cam.WIDTH]
    mx,my=raw_map(f)
    assert mx.min()>2 and mx.max()<cam.WIDTH-3 and my.min()>2 and my.max()<cam.HEIGHT-3
    roi=cv2.remap(lhs,mx,my,cv2.INTER_CUBIC)
    assert cv2.imwrite(str(dst),roi,[cv2.IMWRITE_PNG_COMPRESSION,1])
    if f%100==0 or f==LAST:print(f,flush=True)
capture.release()
