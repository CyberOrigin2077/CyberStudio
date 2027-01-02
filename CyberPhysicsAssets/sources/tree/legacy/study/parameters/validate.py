"""Validate the two independent parameter collections. Optionally verify source hashes."""
from pathlib import Path
import csv,json,hashlib,math,argparse
base=Path(__file__).resolve().parent
parser=argparse.ArgumentParser();parser.add_argument('--check-source',type=Path);args=parser.parse_args()
def read(p):
 def reject(v):raise ValueError('Nonfinite JSON number '+v)
 return json.loads((base/p).read_text(),parse_constant=reject)
def digest(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for part in iter(lambda:f.read(1024*1024),b''):h.update(part)
 return h.hexdigest()
def ensure(ok,msg):
 if not ok:raise ValueError(msg)
def full(obj):
 if isinstance(obj,dict):return bool(obj) and all(full(i) for i in obj.values())
 if isinstance(obj,list):return bool(obj) and all(full(i) for i in obj)
 if isinstance(obj,str):return bool(obj.strip()) and obj.lower().strip() not in ('na','n/a','null','tbd','unknown','todo','nan','-')
 return isinstance(obj,(int,float)) and math.isfinite(obj)
idx=read('index.json');schema=read('schema.json')
try:
 from jsonschema import Draft202012Validator
 Draft202012Validator.check_schema(schema);test=Draft202012Validator(schema).validate;method='JSON Schema 2020-12 and semantic checks'
except ImportError:
 test=lambda x:None;method='semantic checks only, install jsonschema for JSON Schema validation'
count=0;vals={};refs=read('source_sha256.json')
for g,info in idx['collections'].items():
 fullset=read(info['json']);test(fullset);ensure(full(fullset),'Missing, blank or non-finite record')
 seq=fullset['records'];lookup={r['id']:r for r in seq};ensure(len(lookup)==len(seq)==info['records'],'duplicate ID or count discrepancy')
 flat=read(info['flat_si']);ensure(flat=={k:r['value'] for k,r in lookup.items()},'flat dictionary mismatch')
 for k,r in lookup.items():
  ensure(k=='.'.join((g,r['scene'],r['asset'],r['name'])),k)
  ensure(type(r['value']) in (int,float) and r['bounds'][0]<=r['value']<=r['bounds'][1],k)
  ensure(r['used_in_run']==(g=='run') and (r['kind']=='assumed')==(g=='transfer'),k)
  ensure(r['unit'] in schema['$defs']['record']['properties']['unit']['enum'],k)
  if r['name']=='kinetic_friction':ensure(r['value']<=flat[k.replace('kinetic_friction','static_friction')],k)
 for s,t in info['scenes'].items():
  z=read(t['file']);test(z)
  ensure(z['scope']==g and z['scene']==s and z['records']==[r for r in seq if r['scene']==s] and len(z['records'])==t['records'],s)
 with (base/info['csv']).open() as fh:
  lines=list(csv.DictReader(fh));ensure(len(lines)==len(seq),g)
  for a,r in zip(lines,seq):
   c=a.copy();c['bounds']=[float(c.pop('lower_bound')),float(c.pop('upper_bound'))];c['value']=float(c['value']);c['used_in_run']=json.loads(c['used_in_run']);ensure(c==r,'CSV mismatch '+r['id'])
 count+=len(flat);vals.update(flat)
def v(k):return vals['run.'+k]
def t(k):return vals['transfer.'+k]
def eq(a,b):ensure(math.isclose(a,b,rel_tol=1e-9,abs_tol=1e-12),str((a,b)))
eq(v('bottle.water.volume'),v('bottle.bottle.cavity_volume')*v('bottle.water.initial_fill_fraction'))
eq(v('bottle.water.mass'),v('bottle.water.volume')*v('bottle.water.density'))
eq(v('bottle.fluid_solver.pic_fraction')+v('bottle.fluid_solver.flip_fraction'),1.)
for s,a in [('bottle','fluid_solver'),('bread','solver')]:eq(v(s+'.solver.sample_period'),v(s+'.'+a+'.time_step')*v(s+'.'+a+'.substeps'))
for name in ['water.dynamic_viscosity','water.contact_angle_on_pet','water.surface_tension']:
 ensure('run.bottle.'+name not in vals and t('bottle.'+name)>0,name)
eq(sum(v('eggplant.fruit.station_%02d_length'%k) for k in range(1,12)),v('eggplant.fruit.length'))
times=[v('eggplant.events.cut_%02d_reference_time'%k) for k in range(1,20)]
ensure(all(a<b for a,b in zip(times,times[1:])),'Unsorted releases')
eq(v('eggplant.contact.apparent_braking_acceleration'),v('eggplant.contact.apparent_braking_ratio')*9.81)
extra=read('checks_from_run.json');ensure(full(extra),'Nonfinite source checks')
eq(t('bread.crumb.density')*extra['bread_reference_volume_m3'],v('bread.loaf.mass'))
eq(t('eggplant.fruit.mass'),t('eggplant.flesh.density')*extra['eggplant_station_volume_m3'])
for k in ['flesh','skin']:
 p='eggplant.'+k+'.';eq(t(p+'failure_opening')*t(p+'peak_traction')*.5,t(p+'fracture_energy'))
if args.check_source:
 for name,h in refs.items():ensure(digest(args.check_source/name)==h,'Source changed '+name)
elif (base/'SHA256SUMS').is_file():
 for line in (base/'SHA256SUMS').read_text().splitlines():
  h,k=line.split('  ',1);ensure(digest(base/k)==h,'Corrupt file '+k)
print('PASS |',method,'|',count,'parameters |',len(refs),'source hashes recorded')
