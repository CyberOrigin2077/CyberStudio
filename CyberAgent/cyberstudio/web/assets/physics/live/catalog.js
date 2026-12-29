// A single permalink per physical model. IDs belonging to separate archives can coincide.
window.objectIndex = async () => {
  const $=id=>document.getElementById(id), base='/assets/physics/live/';
  const original=base+'library/', parts=base+'entries/', kitchen=base+'kitchen/';
  const registry=[
    // URL, label, short label, source body, kitchen archive.
    ['soy-sauce', 'Soy sauce bottle', 'Soy sauce', 'soy16', true],
    ['pump-sprayer', 'Pump sprayer', 'Sprayer', 'sprayer16', true],
    ['water-bowl', 'Water bowl', 'Water bowl', 'waterbowl16', true],
    ['cooking-wine', 'Cooking wine · wok pour', 'Wok pour', 'cooking16', true],
    ['wok', 'Ceramic wok', 'Wok', 'pan16', true],
    ['glass-lid', 'Glass lid', 'Glass lid', 'panlid16', true],
    ['nesting-bowl', 'Nesting bowl', 'Nesting bowl', 'bowl16', true],
    ['saucer', 'Sunflower saucer', 'Saucer', 'dish16', true],
    ['funnel', 'Inverted funnel', 'Funnel', 'funnel16', true],
    ['bamboo-board', 'Bamboo cutting board', 'Cutting board', 'board16', true],
    ['ivory-chopstick', 'Ivory chopstick', 'Ivory stick', 'chopstick16', true],
    ['serving-plate', 'Fiber serving plate', 'Serving plate', 'plate16', true],
    ['biscuit', 'Cocoa biscuit', 'Biscuit', 'cookie16', true],
    ['wok-spatula', 'Wok spatula', 'Wok spatula', 'spatula16', true],
    ['plum','Plum wine bottle','Plum wine'],
    ['cooking','Cooking wine bottle','Cooking wine'],
    ['bottle','Insulated bottle','Insulated'],
    ['pet-bottle','PET water bottle','PET bottle','bottle'],
    ['bottle-cap','Bottle cap','Bottle cap','cap'],
    ['flask','Travel flask','Flask','flask'],
    ['flask-lid','Flask lid','Flask lid','closure'],
    ['flip-cover','Flip cover','Flip cover','protector'],
    ['straw','Drinking straw','Straw','tube'],
    ['water-dispenser','Water dispenser','Dispenser','dispenser'],
    ['dispenser','Receiving carafe','Carafe'],
    ['water-tray','Water tray','Water tray','tray'],
    ['basin','Wash basin','Basin','basin'],
    ['ladle','Water ladle','Ladle','ladle'],
    ['spatula','Spatula','Spatula','spatula'],
    ['plate','Dinner plate','Plate','plate'],
    ['board','Bamboo board','Board'],
    ['box','Lidded box','Lidded box'],
    ['container','Lunch box base','Box base','container'],
    ['lid','Lunch box lid','Box lid','lid'],
    ['bowl','Open bowl','Bowl'],
    ['tray','Open tray','Open tray'],
    ['bread','Bread slice','Bread','bread'],
    ['eggplant','Eggplant','Eggplant','eggplant'],
    ['chopstick','Chopstick','Chopstick'],
    ['phones','Earbud case','Earbuds'],
    ['keys','Key set','Key set'],
    ['key-ring','Key ring','Key ring','wire_ring'],
    ['key-a','Key A','Key A','blade_a'],
    ['key-b','Key B','Key B','blade_b'],
    ['key-c','Key C','Key C','blade_c'],
  ];
  const old={pour:'water-dispenser',scoop:'ladle',onset:'flask',bottle:'pet-bottle',box:'container',key:'key-ring',
    bread:'bread',eggplant:'eggplant',plate:'plate',spatula:'spatula'};
  const read=async root=>{
    const res=await fetch(root+'manifest.json');
    if(!res.ok)throw Error('Cannot load object list ('+res.status+')');
    return res.json();
  };
  const groups=await Promise.allSettled([read(original),read(parts),read(kitchen)]);
  const items=new Map(), bySlug=new Map(), byBody=new Map();
  for(const [slug,name,short,body,newBatch] of registry){
    const source=groups[newBatch?2:body?1:0].value;
    const record=source?.objects.find(o=>o.id===(body||slug));
    if(!record)continue;
    const key=newBatch?'kitchen-'+body:body?'part-'+body:'capture-'+slug,root=newBatch?kitchen:body?parts:original;
    const soft=['bread','eggplant'].includes(body);
    const routes=record.scenes.map(id=>{
      const take=source.scenes.find(t=>t.id===id);
      if(newBatch)return {id,title:take.title,video:root+take.video,zip:root+take.download};
      return {id,title:body?DexTasks.scenes[id][5]:take.title,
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
  const collection=groups[2].value?.library;
  const first=items.values().next().value;
  function requested(){
    const q=new URLSearchParams(location.search),id=q.get('object'),scene=q.get('scene');
    const found=bySlug.get(id)||byBody.get(id)||byBody.get(q.get('body'))||bySlug.get(old[scene]);
    const notice=$('routeNotice');
    notice.hidden=!!found||(!id&&!scene&&!q.has('body'));
    if(!notice.hidden)notice.textContent='Object unavailable. Showing '+first.name+'. Choose another in Objects.';
    return found||first;
  }
  const dialog=$('catalog'),input=$('filter'),rail=$('objects'),grid=$('gallery');
  const normal=s=>s.toLowerCase().replace(/[-_]/g,' ');
  const size=bytes=>bytes<1048576?Math.ceil(bytes/1024)+' KiB':Number((bytes/1048576).toFixed(bytes>50*1048576?0:1))+' MiB';
  $('total').textContent=items.size;
  function filter(){
    const terms=normal(input.value.trim()).split(/\s+/);
    let n=0;
    for(const a of grid.children){
      a.hidden=!terms.every(word=>a.dataset.search.includes(word));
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
  $('catalogButton').onclick=()=>{
    input.value='';filter();dialog.showModal();
    input.focus({preventScroll:true});
    const link=grid.querySelector('[aria-current=true]');
    if(link)grid.scrollTop=Math.max(0,link.offsetTop-grid.clientHeight/2+link.clientHeight/2);
  };
  $('closeCatalog').onclick=()=>dialog.close();
  dialog.addEventListener('click',e=>{
    const r=dialog.getBoundingClientRect();
    if(e.target===dialog&&(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom))dialog.close();
  });
  function mount(open){
    for(const entry of items.values()){
      for(const box of [rail,grid]){
        const link=document.createElement('a'),image=new Image(96,96),wrap=document.createElement('span');
        const title=document.createElement('strong'),text=document.createElement('div');
        link.href='?object='+entry.slug;
        link.dataset.object=entry.slug;
        link.setAttribute('aria-label',entry.name);link.title=entry.name;
        image.src=entry.thumb;image.alt='';
        wrap.append(image);title.textContent=box===rail?entry.short:entry.name;text.append(title);
        if(box===grid){
          const kind=document.createElement('small');kind.textContent=entry.kind;text.append(kind);
          const keywords=[entry.name,entry.short,entry.material,entry.kind,entry.slug,entry.label].filter(Boolean);
          link.dataset.search=normal([...keywords,...keywords.map(word=>window.StudioLocale?.t(word,'zh')||word)].join(' '));
        }
        link.append(wrap,text);
        link.onclick=e=>{
          if(e.ctrlKey||e.metaKey||e.altKey||e.shiftKey)return;
          e.preventDefault();if(dialog.open)dialog.close();
          if(document.body.dataset.ready!=='error' && document.body.dataset.object===entry.slug)return;
          const target=new URL(link.href);
          // Browsing objects should not silently exit the recording that was being watched.
          if(new URLSearchParams(location.search).get('view')==='recording')target.searchParams.set('view','recording');
          history.pushState({},'',target.href);open();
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
  function mark(item){
    for(const nav of [rail,grid])for(const a of nav.children)a.setAttribute('aria-current',a.dataset.object===item.slug);
    const n=[...items.keys()].indexOf(item.key)+1;
    $('sequence').textContent=String(n).padStart(2,'0')+' / '+items.size;
    $('heading').textContent=item.name;
    $('material').textContent=item.material||'';
    $('category').textContent=item.kind;
    document.title=item.name+' · Objects · CyberStudio';
    document.body.dataset.object=item.slug;
    const available=['bottle-cap','pet-bottle','spatula'].includes(item.slug);
    const challenge=$('objectChallenges');
    challenge.href=available?'/challenges?object='+item.slug+'#objects':'/challenges#objects';
    challenge.title=available?'Find the lift and hold test for '+item.name:'Explore three local lift and hold tests';
    challenge.dataset.available=String(available);
  }
  function downloads(o,simulation=false){
    const zip=$(simulation?'object':'bundle'),all=$(simulation?'all':'wholeLibrary');
    zip.href=o.root+o.package.download;
    if(!simulation){
      const blend=$('objectBlend');blend.hidden=!o.kitchen;
      if(o.kitchen)blend.href=o.root+o.blend;
      else blend.removeAttribute('href');
    }
    $(simulation?'objectSize':'archiveSize').textContent='ZIP · '+size(o.package.bytes);
    $(simulation?'simulationMesh':'mesh').href=o.mesh;
    $(simulation?'param':'params').href=o.root+o.parameters;
    all.hidden=!collection?.bytes||items.size!==registry.length;
    if(!all.hidden){
      all.href=kitchen+collection.download;
      all.querySelector('span').textContent='All '+items.size+' objects';
      all.querySelector('small').textContent=size(collection.bytes);
    }
  }
  return {items,byBody,mark,requested,mount,downloads};
};
