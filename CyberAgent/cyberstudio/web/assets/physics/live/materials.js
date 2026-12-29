// Quantities stay in the archived solver frame until formatting. Visual PBR
// finishes have their own controls and never feed contact coefficients.
window.Materials=(()=>{
  'use strict';
  const $=id=>document.getElementById(id),sheet=$('materials');
  const records=new Map();
  const read=async url=>{
    const response=await fetch(url);
    if(!response.ok)throw Error(response.status+' · '+url);
    return response.json();
  };
  const finishes=read('/assets/physics/live/finishes.json').catch(()=>null);
  function report(item){
    if(!records.has(item.key))records.set(item.key,read(item.root+item.parameters).catch(e=>{
      records.delete(item.key);throw e;
    }));
    return records.get(item.key);
  }
  // The same vessel can contain different liquids in different recordings.
  // Resolve both views from the take, leaving the archived model untouched.
  const liquid=item=>item.liquid||({'capture-plum':'Plum wine','capture-cooking':'Cooking wine'})[item.key]||'Water';
  function forTake(model,incoming) {
    if(!incoming)return model;
    const receiver=model.fluid?.role==='receiver';
    const shell=model.shell_mass_kg??model.mass_kg;
    return {...model,
      shell_mass_kg:shell,mass_kg:shell,volume_ml:0,liquid_mass_kg:0,
      liquid:(receiver&&model.liquid)||liquid(incoming),
      density_kg_m3:(receiver?model.density_kg_m3:null)??incoming.density_kg_m3,
      viscosity_pa_s:(receiver?model.viscosity_pa_s:null)??incoming.viscosity_pa_s,
      surface_tension_n_m:(receiver?model.surface_tension_n_m:null)??incoming.surface_tension_n_m,
      fluid:receiver?model.fluid:{role:'receiver',volume_source:'Empty receiver prior'},
    };
  }
  function liquidName(item,v) {
    const name=v.liquid||liquid(item);
    return name==='Seasoning'?'Seasoning (assumed)':name;
  }
  function shapeCounts(v) {
    const shapes=v.contact_geometry;
    if(!shapes?.length||shapes.length!==v.collision_parts)return [];
    const counts=new Map();
    for(const g of shapes)counts.set(g.type,(counts.get(g.type)||0)+1);
    return [...counts];
  }
  const shapeName=type=>({cylinder:'Cylinders',box:'Box shapes',mesh:'Meshes',capsule:'Capsules'})[type]||type;
  const node=(tag,text,cls)=>Object.assign(document.createElement(tag),{className:cls||'',textContent:text??''});
  const number=(v,n=3)=>Number(v.toFixed(n)).toLocaleString('en-US',{maximumFractionDigits:n});
  const g=v=>number(v*1000,2)+' g', mm=v=>number(v*1000,3)+' mm', ms=v=>number(v*1000,4)+' ms';
  const length=v=>v.map(x=>number(x,2)).join(' × ')+' mm';
  const labels={fit:'Fitted',prior:'Prior',model:'Model',derived:'Derived',solver:'Solver',measured:'Measured'};
  const meaning={
    fit:'Estimated by matching an observation or a recorded action.',
    prior:'A material or contact assumption supplied to the solver.',
    model:'A value defined by the archived model.',
    derived:'Calculated from other model values.',
    solver:'A numerical setting of the simulation.',
    measured:'Read from a recorded observation.',
  };
  const tag=key=>{
    const b=node('small',labels[key],key);
    b.title=meaning[key];
    return b;
  };
  const section=(title,sub,body)=>{
    const el=node('section'),head=node('header');
    head.append(node('h3',title),node('span',sub));
    el.append(head,node('p',body),node('dl'));
    return el;
  };
  function add(el,label,value,kind='model'){
    if(value==null)return;
    const name=node('dt',label),data=node('dd');
    data.append(tag(kind),node('span',value));
    el.querySelector('dl').append(name,data);
  }
  function sub(el,title){
    el.querySelector('dl').append(node('dt',title,'subhead'));
  }
  const src=(v)=>/prior|assum|default/i.test(v)?'prior':/fit/i.test(v)?'fit':'model';
  function rigid(item,v,wet){
    const parts=v.parts??[],multiple=parts.length>1;
    const info=multiple?'The component masses are evaluated at the initial pose. The simulation tracks their contacts separately.':
      wet?'These are the initial model values. The total changes as liquid enters or leaves.':
      'The solid keeps its shape. The collision geometry determines where the hand or the table can apply a contact force.';
    const el=section(multiple?'Rigid assembly':'Rigid body',v.material||item.material,info);
    add(el,'Dimensions',length(v.dimensions_mm),'derived');
    add(el,wet?'Empty container':'Model mass',g(v.shell_mass_kg??v.mass_kg),src(v.mass_source));
    if(wet){
      const initialLiquid=v.liquid_mass_kg??(v.volume_ml*v.density_kg_m3*1e-6);
      if(Number.isFinite(initialLiquid))add(el,'Initial liquid mass',g(initialLiquid),'derived');
      add(el,'Initial total mass',g(v.mass_kg),'derived');
    }
    if(multiple)for(const part of parts)add(el,part.id.replaceAll('_',' ')+' mass',g(part.mass_kg));
    const com=v.display_com_m??v.com_m;
    if(com)add(el,'Mass center · mm',com.map(n=>number(n*1000,2)).join(' / '),v.display_com_m?'derived':'model');
    add(el,'Collision shapes',v.collision_parts,'model');
    const counts=shapeCounts(v);
    if(counts.length)for(const [type,n] of counts)add(el,shapeName(type),n);
    else if(v.contact_geometry?.length)add(el,'Shape types',[...new Set(v.contact_geometry.map(c=>c.type))].join(', '));
    const tensor=v.display_shell_inertia_kg_m2??v.inertia_kg_m2;
    if(!wet&&tensor){
      sub(el,'Axial inertia · kg·mm²');
      tensor.forEach((row,i)=>add(el,'About '+('XYZ'[i]),Number((row[i]*1e6).toPrecision(5)).toString(),'derived'));
    }
    el.append(node('p',v.display_com_m?'Axes follow the displayed model, with Y up.':'The mass center and inertia use the first body’s local axes.'));
    return el;
  }
  function contact(item,v,el){
    const text='Sliding friction resists slip. Torsional and rolling coefficients describe resistance to twisting and rolling. Pair behavior also depends on the other surface.';
    if(el)sub(el,'Surface contact');
    else el=section('Contact',v.solver,text);
    const c=v.contact_geometry?.[0],group=v.parts?.[0]?.collision_groups?.[0];
    const mu=c?.friction?.trim().split(/\s+/).map(Number);
    const dimension=Number(c?.condim??group?.condim);
    const twist=mu?.[1]??group?.torsional_friction_m;
    const roll=mu?.[2]??group?.rolling_friction_m;
    add(el,'Sliding friction · μ',number(v.friction),src(v.friction_source));
    if(dimension>=4&&twist!=null)add(el,'Torsional friction',mm(twist));
    if(dimension>=6&&roll!=null)add(el,'Rolling friction',mm(roll));
    if(group?.margin_m!=null)add(el,'Contact margin',mm(group.margin_m));
    if(dimension)add(el,'Contact dimensions',dimension,'solver');
    const pair=c?.solref?.trim().split(/\s+/).map(Number);
    if(pair?.[0]>0){add(el,'Contact time constant',ms(pair[0]),'solver');add(el,'Damping ratio',number(pair[1]),'solver');}
    const check=v.inverse_dynamics?.mesh_contact;
    if(check?.both_hands_all_frames){
      const both=check.both_hands_all_frames;
      sub(el,'Recorded grip');
      add(el,'Median grip gap',number(check.active_median_gap_mm,2)+' mm','derived');
      add(el,'Closest point',number(both.min_gap_mm,3)+' mm','derived');
      add(el,'Overlap frames',both.overlap_frames+' / '+both.count,'derived');
      el.append(node('p','Each frame tests 778 points on each hand against this object’s closed mesh surfaces. The check covers recorded frames only.'));
    }
    if(!v.volume_ml){
      sub(el,'Integration');
      add(el,'Time step',ms(v.time_step_s),'solver');
      add(el,'Gravity',number(Math.hypot(...v.gravity_m_s2),5)+' m/s²','solver');
      if(v.solver_options?.integrator)add(el,'Integrator',v.solver_options.integrator,'solver');
      if(v.parts?.length>1)el.append(node('p','Contact values above refer to the first body. The JSON includes each part’s collision groups.'));
    }
    return el;
  }
  function fluid(item,v){
    const f=v.fluid||{},p=f.particle_solver||{},cfg=f.settings||{},full=v.volume_ml>0;
    const source=f.volume_source??v.volume_source??item.volume_source;
    const provenance=/computed from/i.test(source)?'derived':/estimated from flow/i.test(source)?'fit':src(source);
    const note=!full?'The container starts empty. Its contents come from the pouring or scooping action.':
      item.kitchen&&item.id==='sprayer16'?
      'The wrist view shows amber liquid. Its identity and volume are uncertain. Pulses follow tactile peaks. Droplet size and dose are assumptions.' :
      item.kitchen&&full?'Initial fill is an estimate from the pouring sequence. The rigid trajectory drives the offline solver. Density, viscosity and surface tension are priors.':
      provenance==='fit'?'The fill was fitted to visible flow timing and retention. Density, viscosity and surface tension are material priors.':
      provenance==='derived'?'Initial volume comes from the fitted fill fraction and cavity volume. The model uses an assumed water density.':
      'The solver starts with an assumed inventory. Liquid mass follows from the initial volume and density.';
    const el=section('Fluid',liquidName(item,v),note);
    add(el,'Initial volume',number(v.volume_ml,2)+' mL',provenance);
    if(full&&v.mass_kg>0&&Number.isFinite(v.liquid_mass_kg))add(el,'Liquid share',number(100*v.liquid_mass_kg/v.mass_kg,1)+'%','derived');
    if(v.density_kg_m3!=null)add(el,'Density',number(v.density_kg_m3)+' kg/m³','prior');
    if(v.viscosity_pa_s!=null)add(el,'Dynamic viscosity',number(v.viscosity_pa_s*1000)+' mPa·s','prior');
    if(v.surface_tension_n_m!=null)add(el,'Surface tension',number(v.surface_tension_n_m*1000)+' mN/m','prior');
    if(f.sealed!=null)add(el,'Boundary',f.sealed?'Sealed':'Open');
    if(p.initial_fill_fraction!=null)add(el,'Fill fraction',number(p.initial_fill_fraction*100)+'%','fit');
    for(const r of v.records||[]){
      if(r.name.endsWith('critical_tilt'))add(el,'Critical tilt',number(r.value*180/Math.PI,2)+'°',r.kind);
      if(r.name.endsWith('effective_radius'))add(el,'Outlet radius',mm(r.value),r.kind);
    }
    sub(el,f.solver||'Fluid model');
    if(f.pulse_ml!=null){
      add(el,'Dose per press',number(f.pulse_ml,2)+' mL','prior');
      add(el,'Nozzle speed',number(f.emitter_speed_m_s,2)+' m/s','prior');
      add(el,'Estimated presses',String(f.pulse_frames.length),'derived');
    }
    if(f.particle_count!=null)add(el,'Particles',number(f.particle_count,0),'solver');
    if(f.cell_size_m!=null||p.grid_mm!=null)add(el,'Grid spacing',f.cell_size_m?mm(f.cell_size_m):number(p.grid_mm)+' mm','solver');
    if((p.substeps??f.substeps)!=null)add(el,'Substeps',p.substeps??f.substeps,'solver');
    if(p.projection_sweeps!=null)add(el,'Projection sweeps',p.projection_sweeps,'solver');
    if(f.parameters?.bulk!=null)add(el,'Bulk modulus',number(f.parameters.bulk/1000)+' kPa','solver');
    if(cfg.response_s!=null)add(el,'Flow response',ms(cfg.response_s),'solver');
    if(cfg.cup_radius_m!=null)add(el,'Cup radius',mm(cfg.cup_radius_m));
    if(cfg.cup_depth_m!=null)add(el,'Cup depth',mm(cfg.cup_depth_m));
    if(f.parameters?.flip!=null||p.flip_fraction!=null)add(el,'FLIP fraction',number(100*(f.parameters?.flip??p.flip_fraction))+'%','solver');
    if(f.final_ml){
      sub(el,'End of replay');
      for(const [key,label] of [['source','Retained'],['receiver','Collected'],['air','In flight'],['missed','Outside receiver']]){
        if(f.final_ml[key]!=null)add(el,label,number(f.final_ml[key],2)+' mL','solver');
      }
    }
    el.append(node('p', 'The interactive view uses a reduced model for real-time motion. The values here describe the archived run.'));
    return el;
  }
  function soft(item,v){
    const s=v.soft,bread=item.id==='bread';
    const left=section('Soft body',item.material,bread?
      'A tetrahedral mesh connects the crumb and crust. Edge compliance controls how easily the mesh bends and compresses.':
      'The flesh deforms under finger and blade contact. Connected sections separate progressively at the modeled cut planes.');
    const right=section(bread?'Deformation':'Cutting response',v.preview_model,bread?
      'Higher compliance allows greater stretch. Velocity decay damps motion after release. The fitted coupling controls how strongly the replay follows observations.':
      'Relaxation time sets the recovery timescale. The crush limit bounds the local indentation before section separation.');
    add(left,'Whole mass',g(v.mass_kg),'prior');
    add(left,'Rest dimensions',length(v.simulation_dimensions_mm),'derived');
    add(left,'Support friction · μ',number(v.friction),bread?'model':'prior');
    add(left,bread?'Tetrahedra':'Sections',number(bread?s.tetrahedra:s.sections,0),'solver');
    add(left,'Solver step',ms(v.time_step_s),'solver');
    if(bread){
      add(left,'Substeps',s.substeps,'solver');add(left,'Constraint passes',s.passes,'solver');
      add(right,'Edge compliance',number(s.edge_compliance_m_N)+' m/N','fit');
      add(right,'Velocity decay',number(s.velocity_decay_s_inv)+' s⁻¹','fit');
      add(right,'Observation coupling',number(s.observation_coupling),'fit');
      right.append(node('p','These fitted values describe this XPBD mesh. Compliance depends on its discretization.'));
    }else{
      add(left,'Available cuts',s.sections-1,'solver');
      add(right,'Relaxation time',ms(s.elastic_relaxation_time),'prior');
      add(right,'Screening length',mm(s.elastic_screening_length),'prior');
      add(right,'Finger compression limit',mm(s.finger_compression_limit),'prior');
      add(right,'Blade crush limit',mm(s.blade_crush_limit),'prior');
      add(right,'Cohesive zone',mm(s.cohesive_process_zone),'prior');
      const rate=v.records.find(r=>r.name==='release_response_rate');
      if(rate)add(right,'Release response',number(rate.value)+' s⁻¹',rate.kind);
      left.append(node('p','Values describe the whole model before cutting. The stem extends beyond the simulated flesh. The sidebar tracks each separated piece.'));
    }
    return [left,right];
  }
  function guide(item,v){
    const notes=$('readingNotes');
    notes.replaceChildren();
    const add=(title,body)=>{
      const entry=node('p');
      entry.append(node('strong',title+' '),document.createTextNode(body));
      notes.append(entry);
    };
    if(item.soft){
      if(item.id==='bread'){
        add('Compression and rebound.', 'Greater edge compliance lets the same squeeze shorten the mesh edges further. Faster velocity decay suppresses oscillation as the fingers release.');
        add('Observation coupling.', 'This weight pulls the replay toward the observed motion. It belongs to the reconstruction and depends on the mesh and solver settings.');
      }else{
        add('Local deformation.', 'The screening length sets how far a dent spreads from a contact. The relaxation time controls how quickly the dent recovers once the load is removed.');
        add('Cutting.', 'Blade contact compresses the flesh before sections separate. The cohesive zone sets the region over which the model represents progressive separation.');
      }
      add('Support friction.', 'A higher coefficient makes the object harder to slide along the table for the same normal force.');
    }else{
      add('Lifting and turning.', 'A heavier object requires more force for the same acceleration. A grip farther from the mass center creates more torque. Greater inertia about an axis makes turning around that axis harder.');
      add('Grip and slip.', 'For a given contact force, a higher sliding friction coefficient allows more tangential force before slip. The simulator combines the settings of both surfaces.');
      if(v.fluid){
        const tensor=v.display_shell_inertia_kg_m2??v.inertia_kg_m2;
        if(tensor){
          const values=tensor.map((row,i)=>number(row[i]*1e6,2)).join(' / ');
          add('Axial inertia.',(v.display_shell_inertia_kg_m2?'The empty vessel':'The rigid model at its initial fill')+' has X / Y / Z moments of '+values+' kg·mm².');
        }
        if(v.time_step_s&&v.gravity_m_s2)add('Rigid integration.',v.solver+' uses a '+ms(v.time_step_s)+' time step with gravity set to '+number(Math.hypot(...v.gravity_m_s2),5)+' m/s².');
        add('Liquid mass.', 'Volume multiplied by density gives the mass of the liquid. As the vessel empties, the remaining load decreases.');
        if(v.fluid.parameters?.bulk!=null)add('Bulk modulus.', 'This is the solver’s effective resistance to volume change. Higher values make the simulated liquid harder to compress.');
        if(v.viscosity_pa_s!=null)add('Viscosity.', 'A more viscous liquid resists shear more strongly. This slows internal flow and damps sloshing.');
        if(v.surface_tension_n_m!=null)add('Surface tension.', 'The liquid surface tends to contract. This influences the shape of the stream at the rim and how it breaks into drops.');
      }
    }
    if(v.collision_parts)add('Collision shapes.', 'Simple shapes approximate the surface for contact tests. The count describes the model, not the number of collisions.');
    add('Reading the labels.', 'Fitted values come from matching observations. Priors are assumptions. Derived values come from calculations. Model and Solver identify asset properties and numerical settings.');
    add('Surface finishes.', 'Roughness spreads reflected light. Transmission controls how much light passes through a material. Changing these visual properties leaves contact friction unchanged.');
  }
  function palette(list){
    $('surfaceSheet').hidden=!list?.length;
    if(!list?.length)return;
    $('surfaceCount').textContent=list.length===1?'1 material':list.length+' materials';
    const group=$('surfaceList');
    group.replaceChildren(...list.map(mat=>{
      const button=node('button'),swatch=node('i');
      swatch.style.backgroundColor=mat.hex;
      button.append(swatch,node('span',mat.name));button.dataset.source=mat.source_name;
      button.onclick=()=>{
        for(const b of group.children)b.setAttribute('aria-pressed',b===button);
        const fields=[[mat.texture?'Texture color':'Base color',mat.hex.toUpperCase()],['Roughness',mat.roughness],['Metalness',mat.metalness],['Opacity',mat.opacity]];
        if(mat.transmission!=null)fields.push(['Transmission',mat.transmission]);
        if(mat.ior!=null)fields.push(['IOR',mat.ior]);
        $('surfaceValues').replaceChildren(...fields.map(([label,value])=>{
          const cell=node('div');cell.append(node('span',label),node('b',typeof value==='number'?number(value):value));return cell;
        }));
      };
      return button;
    }));
    group.firstElementChild.click();
  }
  // The archived replay and the comparison may use different bodies or fills.
  // Never merge this data into the archived model passed to the simulation.
  const estimateRoot='/assets/physics/live/estimates-v1/';
  const estimateIndex=read(estimateRoot+'index.json').catch(()=>null);
  const supplemental=new Map();
  async function comparison(key,scene){
    const entry=(await estimateIndex)?.objects?.[key];
    if(!entry?.scenes.includes(scene)||entry.file!==key+'.json')return;
    const url=estimateRoot+entry.file;
    if(!supplemental.has(key))supplemental.set(key,read(url).catch(e=>{
      supplemental.delete(key);throw e;
    }));
    const data=await supplemental.get(key);
    if(data.version!==1||data.object!==key||!data.scenes.includes(scene)||data.use!=='comparison_only')return;
    const {solid,fluid:fill,contact_pair:pair}=data;
    const note={
      material_volume:'Dry mass uses the volume of each solid part and its assumed density. The render finish can differ from the assumed material.',
      articulated_parts:'The parts move separately. The assembly mass is the sum of their estimated masses.',
      thin_shell:'The mass range compares three shell constructions. Friction applies only to free sliding on the recorded tabletop.',
      uniform_cylinder:'The inertia uses a uniform cylinder and the original mass. The density follows from that shape.',
      tissue_layers:'Skin, flesh and calyx have separate density assumptions. The download includes the mechanical assumptions for skin and flesh.',
      alternative_shell:'The fill estimate uses the archived shell. Glass and PET are separate alternatives for the empty bottle.'
    };
    const event=fill?.basis==='stereo_onset';
    const text=[note[solid?.basis]];
    if(event)text.push('The fill range varies detection and arrival delay from two to six frames. Timing overlap evaluates later flow in this take.');
    if(event&&fill.event_timing_iou<0.6)text.push('The later flow matched poorly. Treat this fill as exploratory.');
    if(fill?.basis==='visible_event')text.push('Tilt describes the visible start of flow for this fill and motion.');
    const box=section('Parameter estimates','Comparison · v1','');
    // Keep each note separate so live language switches preserve qualifiers.
    const notes=box.querySelector('p');
    notes.append(node('span','For comparison only. These estimates do not change the simulation.'));
    for(const sentence of text.filter(Boolean))notes.append(' ',node('span',sentence));
    box.className='parameter-update';
    const row=(name,value,kind='derived')=>add(box,name,value,kind);
    const ml=x=>number(x,2)+' mL',degrees=x=>number(x,2)+'°';
    if(event){
      row('Estimated fill',ml(fill.initial_volume_ml));
      row('Sensitivity range',fill.sensitivity_range_ml.map(x=>number(x,2)).join(' – ')+' mL');
      row('Onset tilt',degrees(fill.onset_tilt_deg));
      row('Liquid mass',g(fill.initial_liquid_mass_kg));
      row('With original shell',g(fill.initial_total_with_archived_shell_kg));
      row('Timing overlap',number(100*fill.event_timing_iou,1)+'%');
    }
    if(solid){
      const alt=solid.basis==='alternative_shell',cylinder=solid.basis==='uniform_cylinder';
      row(alt?'Glass assembly':cylinder?'Assumed mass':'Estimated dry mass',g(solid.dry_mass_kg),cylinder?'prior':'derived');
      if(alt)row('PET assembly',g(solid.alternative_pet_dry_mass_kg));
      if(solid.scenario_mass_range_kg)row('Shell scenarios',solid.scenario_mass_range_kg.map(g).join(' – '));
      if(solid.assumed_thickness_mm)row('Shell thickness',number(solid.assumed_thickness_mm)+' mm','prior');
      if(solid.assumed_skin_thickness_mm)row('Skin thickness',number(solid.assumed_skin_thickness_mm)+' mm','prior');
      if(cylinder)row('Implied density',number(solid.implied_density_kg_m3,1)+' kg/m³');
      if(solid.components?.length===1){
        const part=solid.components[0];
        row('Material',part.assumed_material,'prior');
        row('Density',number(part.assumed_density_kg_m3)+' kg/m³','prior');
      }
      if(solid.components?.length>1){
        sub(box,alt?'Glass assembly · estimated parts':'Estimated parts');
        for(const c of solid.components)row(c.part==='ring'?'Key ring':c.part,g(c.mass_kg));
      }
    }
    if(pair)row('Plate on table · μₖ',number(pair.effective_kinetic_friction),'fit');
    for(const [outlet,value] of Object.entries(fill?.onset_tilt_deg_by_outlet??{}))row('Onset · '+outlet,degrees(value));
    const download=node('a','Download estimates · JSON');
    download.href=entry.download||url;download.download=entry.file;
    box.append(download);
    return box;
  }
  let item,take,inlet,sequence=0;
  function select(model,scene,incoming=null){item=model;take=scene;inlet=incoming;}
  async function open(){
    if(!item||sheet.open)return;
    const active=item,variant=take,source=inlet,ticket=++sequence;
    const box=$('physicsSheet');
    $('sheetName').textContent=active.name;
    $('sheetKind').textContent='Materials · '+(active.routes.find(r=>r.id===variant)?.title??active.kind);
    $('sample').src=active.thumb;$('sheetFile').href=active.root+active.parameters;
    $('surfaceSheet').hidden=true;
    $('readingGuide').hidden=true;
    $('readingGuide').open=false;
    box.replaceChildren(node('p','Loading material properties…'));
    sheet.showModal();$('sheetScroll').scrollTop=0;
    try{
      const [data,swatches]=await Promise.all([report(active),finishes]);
      if(ticket!==sequence)return;
      const raw=data.variants.find(o=>o.scene===variant)??data.variants[0];
      const v=forTake(raw,source);
      if(active.soft)box.replaceChildren(...soft(active,v));
      else{
        const hasLiquid=v.volume_ml!=null&&v.fluid!=null;
        const body=rigid(active,v,hasLiquid);
        if(hasLiquid){contact(active,v,body);box.replaceChildren(body,fluid(active,v));}
        else box.replaceChildren(body,contact(active,v));
      }
      comparison(active.key,variant??v.scene).then(extra=>{
        if(extra&&sheet.open&&ticket===sequence&&item===active&&take===variant&&source===inlet)box.append(extra);
      }).catch(()=>{}); // Missing supplements must leave archived downloads available.
      palette(swatches?.[active.key]);
      guide(active,v);
      $('readingGuide').hidden=false;
    }catch(e){
      if(ticket===sequence)box.replaceChildren(node('p','The material report could not be loaded. The original JSON is available above.'));
      console.error(e);
    }
  }
  $('info').onclick=$('benchInfo').onclick=$('material').onclick=open;
  $('closeSheet').onclick=()=>sheet.close();
  sheet.onclick=e=>{
    const r=sheet.getBoundingClientRect();
    if(e.target===sheet&&(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom))sheet.close();
  };
  sheet.onclose=()=>{
    const url=new URL(location.href);
    if(url.searchParams.get('view')==='materials'){
      // A direct report link may specify a different recording from the 3D preview.
      // Once dismissed, the materials button describes the preview again.
      if(item?.scene&&take!==item.scene)select(item,item.scene);
      url.searchParams.delete('view');
      history.replaceState({},'',url);
    }
  };
  return {select,open,liquid,report,forTake,liquidName,shapeCounts,shapeName};
})();
