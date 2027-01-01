A=np.empty((13,20))
A[[0,1,2,3,4,5,7,8,10]]=(np.array(list(b'J?8Rd@I^kFZ>:8SE7EWKSCg<KDZJ-PP>6<>K?HIEO6VJKBVY]=LNHVA6NJ7XYV=TPNDIYVFAGFQY^D6KO@SKKE7<GHZED7SH=BFBQMCRSDMLNCA=66k@<@QPMN@A<RJLODGI<F[L8DWF>=BH365R-T.KE>J44IWfMFBFXV:QT6ELbPG<GG]R')).reshape(9,20)-70)/24
A[[6,9,11,12]]=((np.array(list(b'Od;yHJ9Q=DL.?iLsKQGwEKTV1\\;6e1IY4*6VF&F\\`kL\\9i[BUnEb7d^;5,Now+aV>3C[QYD6FW4UNk8%"^R5&pPn<t@I?"IIIw/bKcQs&F6iHmO+[h;Jbx>DJpE3BIA3_7Tv5nL=O^7BW=J<b+P1ETB0HS;e[PMl')).reshape(4,20,2)-33)@[90,1]-3000)/2400
def step(o):
 global j,r
 i=o['i']
 if i<9:return o['last']
 if i<113:j=r=0;k=(i-9)//13
 else:
  a=np.degrees(np.arctan2(*o['axis'][1::-1]))%360
  if not j and (i>=128 or i>=121 and a>285 and o['v'][0]<-.07):j=i
  if i==j+13:r=a>300 or a<11 or o['p'][1]<-.125 or o['p'][0]<.028
  k=min(11,9+(i-j)//13)if j else 8
 return A[12 if k==10 and r else k].clip(o['lo'],o['hi'])