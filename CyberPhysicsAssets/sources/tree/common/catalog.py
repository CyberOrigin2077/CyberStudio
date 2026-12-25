"""Rebuild or verify the versioned SI parameter catalog. Source data and model files are read only."""
# BEGIN PORTABLE CHECK
from pathlib import Path
import argparse, csv, hashlib, json, math, re, sys, collections, xml.etree.ElementTree as ET
VERSION='1.2.0'
NEW=('pour','key','onset','box','spatula','plate','scoop')
PREV=('bottle','bread','eggplant')
SCENES=NEW+PREV
RIGID=NEW+('bottle',)
LIQUID=('pour','scoop','onset')
FIELDS='id scene asset name value unit kind used_in_run confidence stage lower_bound upper_bound bounds_source source evidence'.split()
def check(ok,msg):
 if not ok:raise ValueError(str(msg))
def sha(p):
 h=hashlib.sha256()
 with p.open('rb')as f:
  for part in iter(lambda:f.read(1024*1024),b''):h.update(part)
 return h.hexdigest()
def read(p):
 def reject(x):raise ValueError('Non-finite number '+x)
 def unique(pairs):
  r=dict(pairs);check(len(r)==len(pairs),'Duplicate JSON key in '+str(p));return r
 return json.loads(p.read_text(),parse_constant=reject,object_pairs_hook=unique)
def eq(x,y,info=''):
 check(math.isclose(float(x),float(y),rel_tol=1.e-9,abs_tol=1.e-12),(x,y,info))
def complete(x):
 if isinstance(x,list):return all(complete(t) for t in x)
 if isinstance(x,dict):return bool(x) and all(complete(y) for y in x.values())
 if isinstance(x,str):return bool(x.strip()) and x.strip().lower() not in ('null','na','n/a','unknown','tbd','todo','-','nan')
 return type(x) in (int,float,bool) and math.isfinite(x)
def validate(base,source=None,sim=None,required=False):
 idx=read(base/'index.json');schema=read(base/'schema.json');pack_schema=read(base/'case_schema.json')
 check(idx['version']==VERSION,'Wrong index version')
 try:
  from jsonschema import Draft202012Validator as Validator
  for s in (schema,pack_schema):Validator.check_schema(s)
  test=Validator(schema).validate;test_case=Validator(pack_schema).validate;method='JSON Schema 2020-12 plus semantic checks'
 except ImportError:
  if required:raise
  test=test_case=lambda x:None;method='semantic checks only'
 flat={};catalog={}
 for g,info in idx['collections'].items():
  doc=read(base/info['json']);test(doc);check(complete(doc),g)
  seq=doc['records'];d={r['id']:r for r in seq}
  check(len(d)==len(seq)==info['records'] and not set(d).intersection(flat),'Duplicate id or wrong size in '+g)
  check(read(base/info['flat_si'])=={k:x['value'] for k,x in d.items()},'Flat SI mismatch')
  check(set(info['scenes'])==set(SCENES),g)
  for k,r in d.items():
   check(k=='.'.join((g,r['scene'],r['asset'],r['name'])),k)
   check(r['used_in_run']==(g=='run') and (r['kind']=='assumed')==(g=='transfer') and (r['stage']=='transfer_only')==(g=='transfer'),k)
   check(r['unit']in schema['$defs']['record']['properties']['unit']['enum'],k)
   check(type(r['value']) in (int,float) and r['bounds'][0]<=r['value']<=r['bounds'][1],k)
  for k,c in info['scenes'].items():
   p=read(base/c['file']);test(p);check(p['scope']==g and p['scene']==k and p['version']==VERSION,k)
   check(p['records']==[r for r in seq if r['scene']==k] and len(p['records'])==c['records'],(g,k))
  with (base/info['csv']).open(newline='')as f:
   lines=csv.DictReader(f);check(lines.fieldnames==FIELDS,'CSV columns');lines=list(lines)
   check(len(lines)==len(seq),'CSV length')
   for a,r in zip(lines,seq):
    a['bounds']=[float(a.pop('lower_bound')),float(a.pop('upper_bound'))];a['value']=float(a['value']);a['used_in_run']=json.loads(a['used_in_run']);check(a==r,r['id'])
  flat.update({k:r['value'] for k,r in d.items()});catalog.update(d)
 def v(k):return flat['run.'+k]
 def t(k):return flat['transfer.'+k]
 def verify_pair(k):
  if k.endswith('.kinetic_friction'):check(flat[k]<=flat[k.replace('.kinetic_friction','.static_friction')],k)
 for k in flat:verify_pair(k)
 for k in SCENES:eq(v(k+'.solver.sample_period'),519/15625,k)
 for k in RIGID:
  eq(v(k+'.trajectory.frame_period'),v(k+'.solver.sample_period'))
  check(v(k+'.mujoco_solver.time_step')<v(k+'.solver.sample_period'),k)
  eq(v(k+'.mujoco_solver.gravity'),9.81)
 for k in LIQUID:
  eq(v(k+'.water.gravity'),9.80665);eq(t(k+'.water.density'),998.2)
  check('run.'+k+'.water.density' not in flat,k)
 for k in ('lead_per_turn','initial_angle','minimum_angle','maximum_angle'):eq(v('bottle.thread.'+k),v('bottle.mujoco_thread.'+k))
 eq(v('bottle.water.volume'),v('bottle.bottle.cavity_volume')*v('bottle.water.initial_fill_fraction'))
 eq(v('bottle.water.mass'),v('bottle.water.volume')*v('bottle.water.density'))
 eq(v('bottle.fluid_solver.pic_fraction')+v('bottle.fluid_solver.flip_fraction'),1.)
 for s,a in [('bottle','fluid_solver'),('bread','solver')]:eq(v(s+'.solver.sample_period'),v(s+'.'+a+'.time_step')*v(s+'.'+a+'.substeps'))
 for name in ['water.dynamic_viscosity','water.contact_angle_on_pet','water.surface_tension']:check('run.bottle.'+name not in flat and t('bottle.'+name)>0,name)
 eq(sum(v('eggplant.fruit.station_%02d_length'%i)for i in range(1,12)),v('eggplant.fruit.length'))
 times=[v('eggplant.events.cut_%02d_reference_time'%i)for i in range(1,20)]
 check(all(a<b for a,b in zip(times,times[1:])),'Unsorted releases')
 eq(v('eggplant.contact.apparent_braking_acceleration'),v('eggplant.contact.apparent_braking_ratio')*9.81)
 extra=read(base/'checks_from_run.json');check(complete(extra),'Incomplete source checks')
 eq(t('bread.crumb.density')*extra['bread_reference_volume_m3'],v('bread.loaf.mass'))
 eq(t('eggplant.fruit.mass'),t('eggplant.flesh.density')*extra['eggplant_station_volume_m3'])
 for name in ['flesh','skin']:
  p='eggplant.'+name+'.';eq(t(p+'failure_opening')*t(p+'peak_traction')*.5,t(p+'fracture_energy'))
 mapping=read(base/'source_map.json')
 check(set(mapping)==set(catalog),'Input mapping incomplete')
 for k,x in mapping.items():
  check(x['unit']==catalog[k]['unit'] and x['value']==flat[k] and x['used_in_run']==catalog[k]['used_in_run'],k)
 for row in read(base/'stage_comparisons.json')['relations']:
  for r in row['quantities']:check(flat[r['id']]==r['value'] and catalog[r['id']]['unit']==r['unit'],r)
  if row['check_equal']:
   a=row['quantities'];check(len(set(x['unit']for x in a))==1,'Unit mismatch')
   for x in a[1:]:eq(x['value'],a[0]['value'],x['id'])
 sim=Path(sim) if sim else base.parent/'simulator';n_sim=0
 if sim.is_dir():
  for k in SCENES:
   p=sim/k;doc=read(p/'parameters.json');test_case(doc);check(complete(doc),k)
   for g,key in [('run','records'),('transfer','transfer_records')]:
    check(doc[key]==read(base/g/(k+'.json'))['records'] and doc['scene']==k and doc['version']==VERSION,k)
   if k in RIGID:
    xml=ET.parse(p/'scene.xml');option=xml.find('option')
    eq(option.get('timestep'),v(k+'.mujoco_solver.time_step'));eq(-float(option.get('gravity').split()[1]),v(k+'.mujoco_solver.gravity'))
    for body in xml.findall('.//body'):
     name=body.get('name');prefix=k+'.'+name+'.';physical='run.'+prefix+'mass' in flat
     inertial=body.find('inertial');eq(inertial.get('mass'),v(prefix+('mass' if physical else 'carrier_mass')),prefix)
     if not physical:continue
     for ax,coord in zip('xyz',inertial.get('pos').split()):eq(coord,v(prefix+'center_of_mass_'+ax))
     for geom in body.findall('geom'):
      if geom.get('group')=='3':eq(geom.get('friction').split()[0],v(prefix+'sliding_friction'))
     a,b,c,d=[float(x) for x in inertial.get('quat').split()]
     R=[[1-2*c*c-2*d*d,2*b*c-2*a*d,2*b*d+2*a*c],[2*b*c+2*a*d,1-2*b*b-2*d*d,2*c*d-2*a*b],[2*b*d-2*a*c,2*c*d+2*a*b,1-2*b*b-2*c*c]]
     I=list(map(float,inertial.get('diaginertia').split()))
     check(min(I)>0 and 2*max(I)<=sum(I)+1.e-12,prefix)
     for u,w in ((0,0),(1,1),(2,2),(0,1),(0,2),(1,2)):
      eq(sum(R[u][h]*I[h]*R[w][h] for h in range(3)),v(prefix+'inertia_'+'xyz'[u]+'xyz'[w]),prefix)
   if k in LIQUID:
    q=read(p/'fluid/fluid.json')
    for j,key in [('dt_s','solver.sample_period'),('gravity_mps2','water.gravity'),('initial_m3','water.initial_total_volume'),('source_initial_m3',q['source']+'.initial_source_volume'),('min_flow_m3s','solver.minimum_emission_rate')]:
     eq(v(k+'.'+key),q[j])
    eq(t(k+'.water.density'),q['density_kgm3'])
   n_sim+=1
 refs=read(base/'source_sha256.json')
 if source:
  for f,h in refs.items():check(sha(source/f)==h,'Source changed '+f)
  for k,y in mapping.items():
   src=source/y['file']
   if src not in validate.files:validate.files[src]=read(src)
   rows=validate.files[src];seq=rows if isinstance(rows,list)else rows['records'];x=seq[y['row_zero_based']]
   check(x['value']==flat[k] and x['unit']==y['unit'] and x['name']==y['name'] and x['asset']==y['asset'],k)
   if y['input']=='legacy':check(x==catalog[k],k)
 if (base/'SHA256SUMS').is_file():
  for line in (base/'SHA256SUMS').read_text().splitlines():
   h,k=line.split('  ',1);check(sha(base/k)==h,'Corrupt file '+k)
 print('PASS',method,'|',len(flat),'unique SI records |',n_sim,'simulator cases |',len(refs),'source hashes',('verified' if source else 'recorded'))
validate.files={}
def cli_check(base):
 a=argparse.ArgumentParser(description='Validate all SI exports and optional source files.')
 a.add_argument('--check-source',type=Path,help='Directory containing the two source runs.')
 a.add_argument('--simulator',type=Path,help='Directory with the ten released case folders.')
 a.add_argument('--require-schema',action='store_true')
 args=a.parse_args()
 if args.simulator:check(args.simulator.is_dir(),'Specified simulator path is missing')
 validate(base,args.check_source,args.simulator,args.require_schema)
# END PORTABLE CHECK

import os,shutil,copy
BASE=Path(__file__).resolve().parents[1]
OLD=Path(os.environ.get('OLD',BASE/'legacy'))
LEG=OLD/'study/parameters/physics_parameters'
SIM=BASE/'deliver/simulator';OUT=BASE/'deliver/physics_parameters'
def save(p,x):
 p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(x,allow_nan=False,ensure_ascii=False,indent=2)+'\n')
def schemas():
 s=read(LEG/'schema.json');r=s['$defs']['record']['properties'];s['properties']['version']['const']=VERSION
 s['properties']['scene']['enum']=[*SCENES,'all'];r['scene']['enum']=list(SCENES)
 r['unit']['enum']+=['m^3/s','m/rad'];r['id']['pattern']='^(run|transfer)\\.('+'|'.join(SCENES)+')\\.[a-z][a-z0-9_]*\\.[a-z][a-z0-9_]*$'
 s['properties']['records']['minItems']=0;s['allOf']=s['allOf'][:2]
 s['allOf'][0]['then']['properties']['records']['minItems']=1
 for k in SCENES:s['allOf'].append(dict(**{'if':{'properties':{'scene':{'const':k}}},'then':{'properties':{'records':{'items':{'properties':{'scene':{'const':k}}}}}}}))
 pack=copy.deepcopy(s);pack['title']='SI records for one simulator case';del pack['properties']['scope']
 pack['properties']['scene']['enum']=list(SCENES);pack['properties']['transfer_records']=copy.deepcopy(pack['properties']['records'])
 pack['required']=['version','scene','records','transfer_records','description'];pack['allOf']=pack['allOf'][2:]
 for name,used in [('records',True),('transfer_records',False)]:
  pack['properties'][name]['items']['properties']={'used_in_run':{'const':used}};pack['properties'][name]['minItems']=int(used)
 for rule in pack['allOf']:
  t=rule['then']['properties'];t['transfer_records']=copy.deepcopy(t['records'])
 return s,pack
def classify(k,r,origin):
 a=r['asset'];n=r['name'].lower()
 if origin=='engine':return ('mujoco_'+a if a in ('solver','thread') else a,n,'mujoco')
 if not r['used_in_run']:return a,n,'transfer_only'
 if a=='solver' and n in ('frame_interval','time_step'):return a,'sample_period','timing'
 if k in LIQUID:
  if a=='water' or n=='initial_source_volume':return a,n,'initialization' if 'volume' in n else 'fluid_forward'
  if a=='solver' or any(n.startswith(q) for q in ('outlet_','nozzle_','neck_critical','neck_effective','neck_cd','neck_head','neck_level','neck_max','cup_','fill_time','drain_time')):return a,n,'fluid_forward'
  if n in ('wet_area','floor_level_local','spreading_film_depth'):return a,n,'fluid_surface'
 if a=='solver':
  if n in ('support_margin','body_margin','contact_falloff','support_sections'):return a,n,'contact'
  if n in ('time_step','gravity','hinge_substeps'):return a,n,'kinematics'
  return a,n,'calibration'
 if a in ('contact','joint'):return a,n,'contact' if a=='contact' else 'kinematics'
 if a in ('table','support'):return a,n,'calibration' if r['kind']=='fit' else 'geometry'
 return a,n,'geometry'
def normalize(k,r,origin):
 if origin=='legacy':return copy.deepcopy(r)
 used=r['used_in_run'];scope='run' if used else 'transfer'
 a,n,stage=classify(k,r,origin)
 kind=('prior' if r['kind']=='assumed' else r['kind']) if used else 'assumed'
 x={**r,'scene':k,'asset':a,'name':n,'kind':kind,'id':'.'.join((scope,k,a,n)),'stage':stage}
 if not used and k in LIQUID and n=='density':
  x['evidence']='Optional conversion of the reference volumes to mass. The forward volume balance does not evaluate density. No balance or thermometer measurement was supplied.'
 if origin=='engine' and a=='trajectory':
  x['evidence']='Measured median sample interval retained with the MuJoCo trajectory. It is distinct from the rigid-body integration step.'
 if origin=='engine' and a=='mujoco_solver' and n=='gravity':x['evidence']='Magnitude along negative Y in the rigid release. The liquid solver has its own gravity setting.'
 x['bounds']=[x['value'],x['value']]
 x['bounds_source']='Single recorded setting. No uncertainty interval was reported.' if used else 'Single optional conversion factor, with no uncertainty interval.'
 return x
def build():
 OUT.mkdir(parents=True,exist_ok=True)
 previous=read(LEG/'index.json');check(previous['version']=='1.1.0',previous['version'])
 schema,pack=schemas();save(OUT/'schema.json',schema);save(OUT/'case_schema.json',pack)
 rawmap={};refs={};catalog={};cases={};changed=collections.Counter()
 def track(path):
  name=path.relative_to(BASE.parent).as_posix()
  if name not in refs:refs[name]=sha(path)
  return name
 for f,digest in read(LEG/'source_sha256.json').items():
  path=OLD/f;name=path.relative_to(BASE.parent).as_posix();refs[name]=digest
 for f in (LEG/'index.json',LEG/'schema.json',LEG/'source_sha256.json',LEG/'checks_from_run.json',Path(__file__)):track(f)
 for k in SCENES:
  sources=[]
  if k in PREV:sources+=[('legacy',LEG/g/(k+'.json')) for g in ('run','transfer')]
  if k in NEW:sources.append(('reconstruction',BASE/k/'params.json'))
  if k in RIGID:sources.append(('engine',SIM/k/'engine_params.json'))
  if k in RIGID:
   for f in ('scene.xml','trajectory.npz'):track(SIM/k/f)
  if k in LIQUID:track(SIM/k/'fluid/fluid.json')
  for origin,path in sources:
   filename=track(path);obj=read(path)
   for i,r in enumerate(obj if isinstance(obj,list)else obj['records']):
    row=normalize(k,r,origin);uid=row['id'];check(uid not in catalog,'Duplicate key '+uid)
    check(row['used_in_run']==r['used_in_run'] and row['value']==r['value'] and row['unit']==r['unit'],uid)
    if row['kind']!=r['kind']:changed[r['kind']+'_to_'+row['kind']]+=1
    catalog[uid]=row
    rawmap[uid]=dict(file=filename,row_zero_based=i,input=origin,**{field:r[field] for field in ('asset','name','kind','value','unit','used_in_run')})
    if origin!='legacy':
     p=BASE/r['source'].split(':')[0]
     if p.is_file():track(p)
  cases[k]={g:sorted([r for r in catalog.values()if r['scene']==k and r['id'].startswith(g+'.')],key=lambda x:x['id']) for g in ('run','transfer')}
  case=dict(version=VERSION,scene=k,description='Run settings and separate, unused transfer assumptions. Numerical values use SI units.',records=cases[k]['run'],transfer_records=cases[k]['transfer'])
  save(SIM/k/'parameters.json',case)
 save(OUT/'source_map.json',dict(sorted(rawmap.items())));save(OUT/'source_sha256.json',dict(sorted(refs.items())))
 save(OUT/'checks_from_run.json',read(LEG/'checks_from_run.json'))
 idx=dict(version=VERSION,source_run=BASE.name,source_runs=[BASE.name,OLD.name],cut_model_export_included=True,collections={},normalized_kind_counts=dict(changed),case_schema='case_schema.json',schema='schema.json')
 for g in ('run','transfer'):
  desc='Physical inputs, effective parameters and numerical settings used by the recorded or simulator stage.' if g=='run' else 'Optional inputs for other solvers and conversions. No values in this collection drive a recorded stage.'
  ordered=[r for k in SCENES for r in cases[k][g]]
  info=idx['collections'][g]=dict(records=len(ordered),json=g+'/library.json',csv=g+'/library.csv',flat_si=g+'/flat_si.json',scenes={})
  for k in (*SCENES,'all'):
   seq=ordered if k=='all' else cases[k][g];file=info['json'] if k=='all' else g+'/'+k+'.json'
   save(OUT/file,dict(version=VERSION,scene=k,scope=g,description=desc,records=seq))
   if k!='all':info['scenes'][k]=dict(file=file,records=len(seq))
  save(OUT/info['flat_si'],{r['id']:r['value'] for r in ordered})
  with (OUT/info['csv']).open('w',newline='')as f:
   w=csv.DictWriter(f,fieldnames=FIELDS);w.writeheader()
   for r in ordered:
    y=r.copy();y['lower_bound'],y['upper_bound']=y.pop('bounds');y['used_in_run']=json.dumps(r['used_in_run']);w.writerow(y)
 save(OUT/'index.json',idx)

 relations=[]
 def relate(k,why,keys,equal=False):
  ids=[('transfer.'+k+'.'+j[1:] if j.startswith('?') else 'run.'+k+'.'+j)for j in keys]
  quantities=[{f:catalog[u][f] for f in ('id','value','unit','stage')} for u in ids]
  relations.append(dict(scene=k,explanation=why,check_equal=equal,quantities=quantities))
 for k in RIGID:
  relate(k,'The reconstruction and the archived trajectory have the same sample interval within floating point rounding.',['solver.sample_period','trajectory.frame_period'],True)
  relate(k,'The rigid release advances on its own finer integration clock. The two intervals need not divide evenly.',['solver.sample_period','mujoco_solver.time_step'])
  if k in ('plate','key'):relate(k,'Gravity is used in both the fitted motion and the rigid release.',['solver.gravity','mujoco_solver.gravity'],True)
  if k in LIQUID:
   relate(k,'The control volume and the dry rigid release use separate gravity settings.',['water.gravity','mujoco_solver.gravity'])
   relate(k,'The reconstructed support and the rigid support share the same reference height.',['support.height','table.anchor_y'],True)
  if k in ('plate','key','box','spatula'):relate(k,'The rigid support uses the reconstructed support height.',['table.height_at_anchor','table.anchor_y'],True)
 for x in ('initial_angle','lead_per_turn','maximum_angle','minimum_angle'):
  relate('bottle','The screw equality and hard stops use the original thread law.',['thread.'+x,'mujoco_thread.'+x],True)
 relate('bottle','Dry assembly masses enter the passive rigid model. The liquid inventory remains separate.',['bottle.mass','cap.mass','water.mass'])
 relate('bottle','The original transfer-only bottle mass is an alternate estimate. The dry rigid body includes the label.',['bottle.mass','?bottle.dry_mass'])
 relate('bottle','The original transfer-only cap mass is independent of the MuJoCo dry mass.',['cap.mass','?cap.mass'])
 relate('bottle','The recorded liquid and rigid solvers run on independent clocks.',['solver.sample_period','fluid_solver.time_step','mujoco_solver.time_step'])
 relate('bottle','Both solvers use the same magnitude of gravity.',['fluid_solver.gravity_magnitude','mujoco_solver.gravity'],True)
 relate('plate','The fitted effective sliding ratio also sets the MuJoCo contact coefficient for the plate.',['contact.effective_slide_ratio','plate.sliding_friction'],True)
 relate('bread','The forward XPBD stage takes three substeps per capture sample.',['solver.sample_period','solver.time_step'])
 for k in LIQUID:relate(k,'Volume simulation does not require this optional density conversion.',['water.initial_total_volume','?water.density'])
 save(OUT/'stage_comparisons.json',dict(relations=relations))
 summary=[]
 for k in SCENES:
  c=collections.Counter(x['kind'] for x in cases[k]['run'])
  summary.append([k,len(cases[k]['run']),*[c[j] for j in ('measured','fit','derived','prior','numerical')],len(cases[k]['transfer'])])
 sums=['Total',*[sum(x[j]for x in summary)for j in range(1,len(summary[0]))]]
 with (OUT/'summary.csv').open('w',newline='')as f:
  w=csv.writer(f);w.writerow(['scene','run','measured','fit','derived','prior','numerical','transfer']);w.writerows(summary+[sums])
 rows='\n'.join('| '+' | '.join(map(str,x))+' |'for x in summary+[sums])
 doc="""# Physical parameters in SI

Version 1.2.0 brings the ten cases into one catalog. Each record identifies one quantity in a specific use. A parameter can influence a fitted trajectory, a fluid calculation or a separate passive rigid-body release. The stage and source fields distinguish these uses.

## Inventory

| Case | Run | Measured | Fit | Derived | Prior | Numerical | Transfer |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
"""+rows+"""

## Reading the data

Use run/library.json for complete records and run/library.csv for a table. run/flat_si.json maps IDs directly to numeric values in SI. Every ID follows scope.scene.asset.name. Each case has its own file in both collections. The sibling simulator case directory also contains parameters.json with records and transfer_records. An empty transfer array means no optional inputs were supplied.

Run includes fixed engineering priors and numerical controls alongside measured, fitted and derived quantities. Transfer contains unused assumptions and optional conversions. Equal lower and upper bounds store the single supplied setting. They make no statement about measurement uncertainty. Edit and rerun a model through its solver inputs. Editing this catalog alone does not change the replay.

The original 456 entries from the bottle, bread and eggplant catalogs retain all values, IDs and evidence. The SI vocabulary adds m^3/s and m/rad. Source names containing Cd are normalized to lowercase. New quantities marked assumed in the source and actually used in a run become priors. A reference water density in three volume-only cases stays in transfer. source_map.json maps every catalog ID to its original input document and zero-based row, preserving original spelling, classification and use flags.

## Clocks, mass and contact

- The camera sample period is 0.033216 s in all ten cases. The recorded trajectory stores the same period. The rigid model advances at 0.0002 s. The earlier bottle fluid solver uses 0.005536 s and the bread XPBD solver uses 0.011072 s. Choose the interval belonging to the stage being advanced.
- The three volume-balance models use gravity of 9.80665 m/s². MuJoCo uses 9.81 m/s². Both point along negative world Y.
- The bottle and cap in the dry rigid model weigh 0.016 kg and 0.0022 kg. The earlier transfer estimates of 0.014 kg and 0.0023 kg remain in the optional collection. The earlier liquid mass is recorded separately under water.mass and does not enter the dry release.
- The fitted plate ratio sets its dry sliding coefficient. The other rigid masses and friction priors require independent weighing and slip tests for quantitative force prediction. Contact signals were not calibrated as absolute force or torque.
- The recorded cut switches are conditioned on observation. The proposed transfer fracture law does not provide an independently measured rupture time. The final bread surface includes post-fit corrections. Its edge compliance depends on the reference discretization.

stage_comparisons.json identifies overlapping quantities, expected equalities and intentional differences. checks_from_run.json retains the earlier bottle, bread and eggplant diagnostics. The original held-out bottle cap error can exceed the raw baseline. No new out-of-sample claim follows from successful file validation.

## Query and verify

Run Python from this directory.

    import json
    from pathlib import Path
    flat = json.loads(Path("run/flat_si.json").read_text())
    print(flat["run.bottle.solver.sample_period"])
    print(flat["run.bottle.mujoco_solver.time_step"])
    rows = json.loads(Path("run/library.json").read_text())["records"]
    fitted = [r for r in rows if r["kind"] == "fit"]

Run python3 validate.py to verify IDs, units, timing, mass accounting, original calibration checks, CSV and JSON consistency, manifests and available sibling packages. Install jsonschema for complete Draft 2020-12 validation and add --require-schema. On the source server, --check-source takes the parent directory containing both source runs. source_sha256.json uses paths relative to that parent. The packaged checks need no access to captures. The single-case combined exports use case_schema.json and both scope collections use schema.json.
"""
 (OUT/'README.md').write_text(doc)
 code=Path(__file__).read_text().split('# BEGIN PORTABLE CHECK\n',1)[1].split('# END PORTABLE CHECK\n',1)[0]
 (OUT/'validate.py').write_text('"""Portable catalog checks. Requires Python 3.9 or newer."""\n'+code+"\nif __name__=='__main__':cli_check(Path(__file__).resolve().parent)\n")
 paths=sorted(p for p in OUT.rglob('*')if p.is_file() and p.name!='SHA256SUMS' and '__pycache__' not in p.parts)
 (OUT/'SHA256SUMS').write_text(''.join(sha(p)+'  '+p.relative_to(OUT).as_posix()+'\n'for p in paths))
 print(rows,flush=True)
 check(len([s for s in rawmap.values()if s['input']=='legacy'])==456,'Original collection count')
 validate(OUT,BASE.parent,SIM,True)
if __name__=='__main__':
 ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--verify',action='store_true');a=ap.parse_args()
 if a.verify:validate(OUT,BASE.parent,SIM,True)
 else:build()

