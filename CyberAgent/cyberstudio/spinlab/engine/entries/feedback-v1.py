A=np.array([ord(c)-70 for c in 'J?8Rd@I^kFZ>J8SE7EWKSCg<KDZJ-PP>6<>K?HIEO6VJKBVY]=LNHVA6NJ7XYV=TPNDIYVFAGFQY^D6KO@SKKE7<GHZED7SH=BFBQMCRSDMLNCA=66k@<@QPSALAAJCMNHJS5?bM::ELMN@A<RJLODGI<F[L8DWF>=BH365R-T.KE>J44IWfdO?]XG=]8QvcCHTHJ:Q=MFBFXV:QT6ELbPG<GG]R*V0O;CCWI6RU/6Q>RBWO']).reshape(12,20)/24
def step(o):
 global phase,start
 i=o['i']
 if i==0: phase=-1
 if i<9:return o['last']
 x,y,z=o['axis']
 a=math.degrees(math.atan2(y,x))%360
 if phase<7 and i>=9+13*(phase+1):
  phase+=1
  start=i
 elif phase>=7 and phase<11:
  j=phase-7
  dt=i-start
  if dt>=16 or dt>=9 and (a-[222,288,12,40][j]+180)%360>=180:
   phase+=1
   start=i
 return A[phase]
