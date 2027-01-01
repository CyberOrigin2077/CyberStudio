// A single permalink per physical model. IDs belonging to separate archives can coincide.
window.objectIndex = async () => {
  const $=id=>document.getElementById(id), base='/assets/physics/live/';
  const original=base+'library/', parts=base+'entries/', kitchen=base+'kitchen/';
  const extras=StudyObjects.load();
  const registered=await (await fetch(base+'registry.json')).json();
  const old={pour:'water-dispenser',scoop:'ladle',onset:'flask',bottle:'pet-bottle',box:'container',key:'key-ring',
    bread:'bread',eggplant:'eggplant',plate:'plate',spatula:'spatula'};
  const read=async root=>{
    const res=await fetch(root+'manifest.json');
    if(!res.ok)throw Error('Cannot load object list ('+res.status+')');
    return res.json();
  };
  const groups=await Promise.allSettled([read(original),read(parts),read(kitchen)]);
  // New IDs are discovered from the same manifests as the local evaluator.
  const known=new Set(registered.map(r=>r.source+'/'+r.id));
  for(const [index,source] of ['library','entries','kitchen'].entries()){
    for(const o of groups[index].value?.objects||[]){
      if(!/^[a-zA-Z0-9_-]+$/.test(o.id)||known.has(source+'/'+o.id))continue;
      const name=o.name||o.label||o.id;
      registered.push({source,id:o.id,name,short:name,slug:source+'-'+o.id.replaceAll('_','-')});
    }
  }
  const registry=registered.map(r=>[r.slug,r.name,r.short,r.source==='library'?null:r.id,r.source==='kitchen']);
  const items=new Map(), bySlug=new Map(), byBody=new Map();
  for(const [slug,name,short,body,newBatch] of registry){
    const source=groups[newBatch?2:body?1:0].value;
    const record=source?.objects.find(o=>o.id===(body||registered.find(r=>r.slug===slug)?.id));
    if(!record)continue;
    const key=newBatch?'kitchen-'+body:body?'part-'+body:'capture-'+slug,root=newBatch?kitchen:body?parts:original;
    const soft=['bread','eggplant'].includes(body);
    const routes=(record.scenes||[]).map(id=>{
      const take=source.scenes.find(t=>t.id===id);
      if(newBatch)return {id,title:take?.title||id,video:root+take?.video,zip:root+take?.download};
      return {id,title:body?(DexTasks.scenes[id]?.[5]||id):take?.title||id,
        video:body?'/assets/physics/'+id+'.mp4':root+'video/'+id+'.mp4',
        zip:body?'/api/physics/objects?scene='+id:root+take.download};
    });
    const item={...record,slug,key,name,short,root,part:!!body&&!newBatch,kitchen:!!newBatch,soft,routes,
      thumb:root+'thumbs/'+record.id+'.webp',mesh:root+'models/'+record.id+'.glb',
      kind:soft?'Deformable':record.volume_ml>0?'Rigid + fluid':record.body_ids.length>1?'Assembly':'Rigid body'};
    items.set(key,item);bySlug.set(slug,item);
    if(body)byBody.set(body,item);
  }
  if(!items.size)throw Error('No object archive available');
  const modelCount=items.size;
  const interactive=await extras;
  for(const entry of interactive){
    items.set(entry.key,entry);bySlug.set(entry.slug,entry);
  }
  const cottage=await import('/assets/physics/live/cottage/collection.js');
  for(const entry of cottage.records){
    items.set(entry.key,entry);bySlug.set(entry.slug,entry);
  }
  const collection=groups[2].value?.library;
  const first=items.values().next().value;
  let missing=false,cottageOnly=false,overview=false;
  function requested(){
    const q=new URLSearchParams(location.search),id=q.get('object'),scene=q.get('scene');
    const legacy=q.get('study');
    const wanted=legacy==='all'?interactive[0]:interactive.find(o=>o.slug===legacy);
    const found=wanted||bySlug.get(id)||byBody.get(id)||byBody.get(q.get('body'))||bySlug.get(old[scene]);
    cottageOnly=!wanted&&q.get('collection')==='cottage';
    overview=cottageOnly&&!found?.cottage;
    const notice=$('routeNotice');
    if(cottageOnly){
      missing=false;notice.hidden=true;
      return overview?cottage.records[0]:found;
    }
    notice.hidden=!!found||(!id&&!scene&&!q.has('body')&&!legacy);
    missing=!notice.hidden;
    if(!notice.hidden)notice.textContent='Object unavailable. Showing '+first.name+'. Choose another in Objects.';
    return found||first;
  }
  const dialog=$('catalog'),input=$('filter'),rail=$('objects'),grid=$('gallery');
  const normal=s=>s.toLowerCase().replace(/[-_]/g,' ');
  const size=bytes=>bytes<1048576?Math.ceil(bytes/1024)+' KiB':Number((bytes/1048576).toFixed(bytes>50*1048576?0:1))+' MiB';
  $('total').textContent=items.size;
  function filter(){
    const terms=normal(input.value.trim()).split(/\s+/);
    const set=document.querySelector('#collections [aria-pressed=true]').dataset.set;
    const category=$('cottageCategory').value;
    let n=0;
    for(const a of grid.children){
      const item=bySlug.get(a.dataset.object);
      a.hidden=(set==='cottage'&&!item.cottage)||(set==='models'&&!!item.cottage)||
        (!!category&&category!==item.group)||!terms.every(word=>a.dataset.search.includes(word));
      if(!a.hidden)n++;
    }
    $('matches').textContent=n+' / '+items.size;
    $('empty').hidden=!!n;
    grid.scrollTop=0;
  }
  input.oninput=filter;
  input.onkeydown=e=>{
    if(e.key==='Enter'){
      const result=grid.querySelector('a:not([hidden])');
      if(result){e.preventDefault();result.click();}
    }
  };
  const choose=cottage.categories(filter);
  function browseModels(){browse('models')}
  $('catalogButton').onclick=()=>browse(cottageOnly?'cottage':'all');
  $('browseCottage').onclick=()=>browse('cottage');
  function browse(scope){
    input.value='';choose(scope);dialog.showModal();
    if(matchMedia('(pointer:fine)').matches)input.focus({preventScroll:true});
    else $('closeCatalog').focus({preventScroll:true});
    const link=grid.querySelector('[aria-current=true]:not([hidden])');
    if(link)grid.scrollTop=Math.max(0,link.offsetTop-grid.clientHeight/2+link.clientHeight/2);
  };
  $('closeCatalog').onclick=()=>dialog.close();
  dialog.addEventListener('click',e=>{
    const r=dialog.getBoundingClientRect();
    if(e.target===dialog&&(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom))dialog.close();
  });
  function mount(open){
    // If the visitor dismisses the scene picker, open its first object.
    dialog.addEventListener('close',()=>{
      if(!overview)return;
      const url=new URL(location.href);
      url.searchParams.set('object',cottage.records[0].slug);
      history.replaceState(history.state,'',url);
      open();
    });
    for(const entry of items.values()){
      for(const box of [rail,grid]){
        const link=document.createElement('a'),image=new Image(96,96),wrap=document.createElement('span');
        const title=document.createElement('strong'),text=document.createElement('div');
        link.href='?object='+entry.slug;
        link.dataset.object=entry.slug;
        link.setAttribute('aria-label',entry.name);link.title=entry.name;
        if(entry.study){link.classList.add('studyTile');image.loading='lazy';}
        if(entry.cottage){link.classList.add('cottageTile');image.loading='lazy';}
        image.src=entry.thumb;image.alt='';
        wrap.append(image);title.textContent=box===rail?entry.short:entry.name;text.append(title);
        if(box===grid){
          const kind=document.createElement('small');kind.textContent=entry.kind;text.append(kind);
          const keywords=[entry.name,entry.short,entry.material,entry.kind,entry.slug,entry.label,entry.zh,entry.group,entry.aliases,entry.cottage?'圣诞小屋 Christmas Cottage':''].filter(Boolean);
          link.dataset.search=normal([...keywords,...keywords.map(word=>window.StudioLocale?.t(word,'zh')||word)].join(' '));
        }
        link.append(wrap,text);
        link.onclick=e=>{
          if(e.ctrlKey||e.metaKey||e.altKey||e.shiftKey)return;
          e.preventDefault();if(dialog.open)dialog.close();
          if(document.body.dataset.ready!=='error' && document.body.dataset.object===entry.slug && !overview)return;
          const target=new URL(link.href);
          // Browsing objects should not silently exit the recording that was being watched.
          if(!entry.study&&!entry.cottage&&new URLSearchParams(location.search).get('view')==='recording')target.searchParams.set('view','recording');
          history.pushState({},'',target.href);open();
          if(innerWidth<=760)requestAnimationFrame(()=>document.scrollingElement.scrollTop=0);
        };
        box.append(link);
      }
    }
    rail.addEventListener('wheel',e=>{
      if(e.ctrlKey||e.shiftKey||Math.abs(e.deltaX)>=Math.abs(e.deltaY))return;
      const before=rail.scrollLeft;
      rail.scrollLeft+=e.deltaY*(e.deltaMode===1?16:1);
      if(before!==rail.scrollLeft)e.preventDefault();
    },{passive:false});
  }
  // A scene without a match has no active object until a choice is made.
  function markLinks(item){
    const lang=new URLSearchParams(location.search).get('lang');
    for(const nav of [rail,grid])for(const a of nav.children){
      const entry=bySlug.get(a.dataset.object);
      if(nav===rail)a.hidden=cottageOnly&&!entry.cottage;
      a.href='?object='+entry.slug+(cottageOnly&&entry.cottage?'&collection=cottage':'')+
        (cottageOnly&&lang?'&lang='+encodeURIComponent(lang):'');
      a.setAttribute('aria-current',entry===item);
    }
  }
  function openOverview(){
    if(!overview)return false;
    cottage.present(cottage.records[0]);
    markLinks(null);
    delete document.body.dataset.object;
    $('heading').textContent='Christmas Cottage';
    document.title='Christmas Cottage · Objects · CyberStudio';
    document.body.dataset.ready='catalog';
    browse('cottage');
    return true;
  }
  function mark(item){
    cottage.present(item);
    markLinks(item);
    const entries=cottageOnly?cottage.records:[...items.values()];
    $('sequence').textContent=String(entries.indexOf(item)+1).padStart(2,'0')+' / '+entries.length;
    $('heading').textContent=item.name;
    $('material').textContent=item.material||'';
    $('category').textContent=item.kind;
    document.title=item.name+' · Objects · CyberStudio';
    document.body.dataset.object=item.slug;
    const challenge=$('objectChallenges');
    challenge.hidden=!!(item.study||item.cottage);
    if(item.study||item.cottage){
      challenge.removeAttribute('href');
      return;
    }
    challenge.textContent=missing?'Choose another object':'Test grasp →';
    challenge.href=missing?'#catalog':'/objects/challenge?object='+encodeURIComponent(item.slug);
    challenge.onclick=missing?e=>{e.preventDefault();$('catalogButton').click()}:null;
  }
  function downloads(o,simulation=false){
    const zip=$(simulation?'object':'bundle'),all=$(simulation?'all':'wholeLibrary');
    if(o.study){StudyObjects.downloads(o.study);return;}
    if(o.cottage){
      $('mesh').href=o.mesh;
      return;
    }
    zip.href=o.root+o.package.download;
    if(!simulation){
      const blend=$('objectBlend');blend.hidden=!o.kitchen;
      if(o.kitchen)blend.href=o.root+o.blend;
      else blend.removeAttribute('href');
    }
    $(simulation?'objectSize':'archiveSize').textContent='ZIP · '+size(o.package.bytes);
    $(simulation?'simulationMesh':'mesh').href=o.mesh;
    $(simulation?'param':'params').href=o.root+o.parameters;
    all.hidden=!collection?.bytes||modelCount!==registry.length;
    if(!all.hidden){
      all.href=kitchen+collection.download;
      all.querySelector('span').textContent='All '+modelCount+' objects';
      all.querySelector('small').textContent=size(collection.bytes);
    }
  }
  return {items,cottage,byBody,mark,requested,browseModels,openOverview,mount,downloads};
};
