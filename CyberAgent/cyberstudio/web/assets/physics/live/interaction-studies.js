// The 26 interaction configurations may share an object type. Keep their download archive separate.
(async () => {
  'use strict';
  const $ = id => document.getElementById(id);
  const dialog = $('studies'), opener = $('studiesButton'), grid = $('studyGrid');
  const query = $('studyQuery'), category = $('studyCategory'), catalog = $('catalog');
  const requested = () => new URL(location.href).searchParams.get('study');
  const file = '/assets/physics/live/interaction-studies-v2.json';
  const make = (tag, text) => {
    const el = document.createElement(tag);
    if (text != null) el.textContent = text;
    return el;
  };
  const resource = value => {
    if (!value) return '';
    try {
      const url = new URL(value, new URL(file, location.href));
      return url.protocol === 'https:' || url.origin === location.origin ? url.href : '';
    } catch { return ''; }
  };
  let data;
  try {
    if ($('studyData')) {
      // The read-only LAN viewer serves a fixed list of static files.
      data = JSON.parse($('studyData').textContent);
    } else {
      const response = await fetch(file);
      if (!response.ok) throw Error('HTTP ' + response.status);
      data = await response.json();
    }
    if (!Array.isArray(data.items) || !data.items.length || data.items.some(item => !item.groups?.length))
      throw Error('Incomplete study data');
  } catch (error) {
    // An unavailable supplement must not delay or break the original viewer.
    if (requested()) {
      $('routeNotice').hidden = false;
      $('routeNotice').textContent = 'Interaction studies are unavailable. Please reload to try again.';
    }
    return;
  }
  const items = data.items;
  const normalize = s => s.toLowerCase().replace(/[-_]/g, ' ');
  const groupText = group => normalize([group.title, ...group.rows.flatMap(row => [row.label, row.key])].join(' '));
  const keywords = items.map(item => normalize([item.id, item.title, item.category,
    item.description, ...item.metrics.map(m => m.label), ...(item.groups || []).map(groupText)].join(' ')));
  const matches = (text, group = '') => {
    const words = normalize(text.trim()).split(/\s+/);
    return items.filter((item, i) => (!group || item.category === group) &&
      words.every(word => keywords[i].includes(word)));
  };
  function linkTo(id) {
    const url = new URL(location.href);
    if (id) url.searchParams.set('study', id);
    else url.searchParams.delete('study');
    return url;
  }
  // Changing a study should leave the user's model, take and camera untouched.
  function setRoute(id) {
    if (requested() !== id) history.replaceState(history.state, '', linkTo(id));
  }
  function picture(item, small) {
    const wrap = make('div');
    wrap.className = 'study-photo';
    const image = new Image();
    image.alt = small ? '' : item.title;
    image.decoding = 'async';
    if (small) image.loading = 'lazy';
    image.onerror = () => { wrap.textContent = 'Preview unavailable'; };
    const url = small && item.thumb ? item.thumb : /^data:image\/jpeg;base64,/.test(item.preview) ? item.preview : resource(item.preview);
    if (url) { image.src = url; wrap.append(image); }
    else image.onerror();
    return wrap;
  }
  function download(anchor, value) {
    const url = resource(value);
    anchor.hidden = !url;
    if (url) anchor.href = url;
    else anchor.removeAttribute('href');
  }
  const measure = m => [m.value, m.unit].filter(v => v != null && v !== '').join(' ');
  let visible = [], selected = null, lastScroll = 0;
  // Hugging Face may serve a JSON file inline even with ?download=true.
  // Keep the original href for copying and opening in a separate tab.
  const fileLink = $('studyFile'), fileStatus = make('p');
  fileStatus.setAttribute('role', 'status');
  fileStatus.hidden = true;
  fileLink.after(fileStatus);
  let pending;
  function resetDownload() {
    pending?.abort();
    pending = null;
    fileLink.removeAttribute('aria-busy');
    fileStatus.hidden = true;
    fileStatus.replaceChildren();
  }
  fileLink.onclick = async event => {
    if (event.ctrlKey || event.metaKey || event.altKey || event.shiftKey || !selected) return;
    event.preventDefault();
    if (pending) return;
    const item = selected, href = fileLink.href, request = new AbortController();
    pending = request;
    fileLink.setAttribute('aria-busy', 'true');
    fileStatus.textContent = 'Checking parameters…';
    fileStatus.hidden = false;
    const timer = setTimeout(() => request.abort(), 20000);
    try {
      const res = await fetch(href, {credentials:'omit', signal:request.signal});
      if (!res.ok) throw Error('HTTP ' + res.status);
      const blob = new Blob([await res.arrayBuffer()], {type:'application/json'});
      const record = JSON.parse(await blob.text());
      if (record.schema !== 'cyberorigin.interaction-study.v2' || record.id !== item.id || !record.groups?.length)
        throw Error('Unexpected study');
      if (pending !== request) return;
      const save = make('a');
      save.download = item.id + '.json';
      save.href = URL.createObjectURL(blob);
      save.hidden = true;
      document.body.append(save);
      try { save.click(); }
      finally {
        save.remove();
        setTimeout(() => URL.revokeObjectURL(save.href), 30000);
      }
      fileStatus.hidden = true;
    } catch {
      if (pending !== request) return;
      const source = make('a', 'Open original JSON ↗');
      source.href = href;
      source.target = '_blank';
      source.rel = 'noopener';
      source.style.textDecoration = 'underline';
      fileStatus.replaceChildren('Could not verify this download. ', source);
    } finally {
      clearTimeout(timer);
      if (pending === request) {
        pending = null;
        fileLink.removeAttribute('aria-busy');
      }
    }
  };
  // Keep capture observations separate from simulation parameters.
  const physics = make('section'), tabs = make('div'), physicalTab = make('button');
  const observationTab = make('button'), expand = make('button'), sources = make('dl');
  const basisNotes = {
    Observed: 'Read from the recording',
    Fitted: 'Fit to recorded data',
    Derived: 'Calculated from inputs or assumptions',
    Prior: 'Assumed for simulation'
  };
  sources.id = 'studySources';
  sources.setAttribute('aria-label', 'Parameter sources');
  $('studyImage').parentElement.append(sources);
  physics.id = 'studyPhysics';
  physics.setAttribute('aria-label', 'Physical parameters');
  tabs.id = 'studyTabs';
  tabs.setAttribute('role', 'group');
  tabs.setAttribute('aria-label', 'Study information');
  physicalTab.id = 'studyPhysicsTab';
  physicalTab.setAttribute('aria-controls', 'studyPhysics');
  observationTab.id = 'studyObservationTab';
  observationTab.setAttribute('aria-controls', 'studyMetrics studyNotes');
  expand.id = 'studyExpand';
  expand.setAttribute('aria-controls', 'studyPhysics');
  tabs.append(physicalTab, observationTab, expand);
  fileStatus.after(tabs, physics);

  function panel(showPhysics) {
    physicalTab.setAttribute('aria-pressed', String(showPhysics));
    observationTab.setAttribute('aria-pressed', String(!showPhysics));
    physics.hidden = expand.hidden = sources.hidden = !showPhysics;
    $('studyMetrics').hidden = showPhysics;
    $('studyNotes').hidden = showPhysics || !selected.notes;
  }
  physicalTab.onclick = () => panel(true);
  observationTab.onclick = () => panel(false);
  function updateExpand() {
    expand.textContent = physics.querySelector('.study-group:not([open])') ? 'Expand all' : 'Collapse all';
  }
  expand.onclick = () => {
    const open = !!physics.querySelector('.study-group:not([open])');
    for (const group of physics.children) group.open = open;
    updateExpand();
  };
  function parameter(row) {
    const field = make('details'), line = make('summary');
    field.className = 'study-row';
    field.dataset.key = row.key;
    const label = make('span', row.label), value = make('span', row.unit === '1' ? row.value : measure(row));
    if (row.unit === '1') value.title = 'Dimensionless';
    const basis = make('span', row.basis), reason = make('p', row.detail);
    label.className = 'study-label';
    value.className = 'study-value';
    basis.className = 'study-basis';
    basis.dataset.basis = row.basis;
    reason.className = 'study-reason';
    line.append(label, basis, value);
    field.append(line, reason);
    return field;
  }
  function showPhysics(item) {
    const groups = item.groups || [];
    tabs.hidden = !groups.length;
    panel(!!groups.length);
    physics.replaceChildren();
    if (!groups.length) return;
    const rows = groups.flatMap(g => g.rows);
    physicalTab.replaceChildren('Physics', make('small', rows.length));
    observationTab.replaceChildren('Observations', make('small', item.metrics.length));
    sources.replaceChildren();
    for (const [basis, description] of Object.entries(basisNotes)) {
      const count = rows.filter(row => row.basis === basis).length;
      if (!count) continue;
      const entry = make('div'), label = make('dt', basis);
      label.prepend(make('b', count));
      entry.append(label, make('dd', description));
      sources.append(entry);
    }
    const terms = normalize(query.value).split(/\s+/).filter(term => term.length > 2);
    const matches = groups.filter(group => terms.some(term => groupText(group).includes(term)));
    for (const group of groups) {
      const block = make('details'), summary = make('summary');
      block.className = 'study-group';
      block.open = matches.length ? matches.includes(group) : group === groups[0];
      block.ontoggle = updateExpand;
      summary.append(make('span', group.title), make('small', group.rows.length));
      block.append(summary, ...group.rows.map(parameter));
      physics.append(block);
    }
    updateExpand();
  }
  const cards = new Map();
  for (const item of items) {
    const card = make('a'), copy = make('div');
    const mass = item.groups?.[0]?.rows.find(row => row.key === 'mass_g');
    const first = mass || item.metrics[0];
    card.href = linkTo(item.id);
    card.className = 'study-card';
    copy.append(make('small', item.category), make('strong', item.title));
    if (first) {
      const line = make('span', mass ? 'Estimated mass' : first.label);
      line.append(make('b', measure(first)));
      copy.append(line);
    }
    card.append(picture(item, true), copy);
    card.onclick = event => {
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      show(item);
    };
    cards.set(item, card);
    grid.append(card);
  }
  for (const group of [...new Set(items.map(item => item.category))].sort()) {
    category.add(new Option(group, group));
  }
  function filter() {
    visible = matches(query.value, category.value);
    for (const [item, card] of cards) card.hidden = !visible.includes(item);
    $('studyCount').textContent = visible.length + ' / ' + items.length;
    $('studyEmpty').hidden = !!visible.length;
    grid.scrollTop = 0;
  }
  function mode(detail) {
    if(!detail)studyPlayer.stop();
    resetDownload();
    $('studyBack').hidden = $('studyDetail').hidden = !detail;
    $('studiesTitle').hidden = $('studyFilters').hidden = grid.hidden = detail;
    dialog.setAttribute('aria-labelledby', detail ? 'studyName' : 'studiesTitle');
  }
  const media=$('studyImage'), assetBar=make('div'), glbLink=make('a'),packLink=make('a');
  assetBar.className='asset-downloads';packLink.className='asset-pack';packLink.textContent='Simulation kit ↓';
  glbLink.textContent='Model · GLB';fileLink.textContent='Parameters · JSON';
  fileLink.before(assetBar);assetBar.append(packLink,glbLink,fileLink);
  const loadReading=make('div'),net=make('b');
  net.dataset.liveMass='';loadReading.className='model-load';loadReading.hidden=true;
  loadReading.append(make('span','Current mass'),net);assetBar.after(loadReading);
  function liveModel(item){
    studyPlayer.stop();
    download(packLink,item.simulation);download(glbLink,item.glb);
    const photo=picture(item,false),tabs=make('div'),model=make('button','3D model'),image=make('button','Capture'),label=make('small','Interactive');
    tabs.className='sim-modes';tabs.append(model,image,label);
    media.replaceChildren(tabs,photo);
    function view(show){
      model.setAttribute('aria-pressed',show);image.setAttribute('aria-pressed',!show);
      photo.hidden=show;
      loadReading.hidden=!show||!item.groups.some(g=>g.title==='Fluid');
      if(show){
        try{const a=studyPlayer.open(media,item);media.insertBefore(tabs,a.holderUI)}
        catch(e){loadReading.hidden=true;console.error('3D view:',e);studyPlayer.stop();photo.hidden=false;model.setAttribute('aria-pressed',false);image.setAttribute('aria-pressed',true);label.textContent='WebGL required';}
      }else studyPlayer.stop();
    }
    model.onclick=()=>{if(!studyPlayer.current)view(true)};
    image.onclick=()=>view(false);
    view(true);
  }

  function show(item) {
    if (!selected) lastScroll = grid.scrollTop;
    const index = visible.indexOf(item);
    selected = item;
    mode(true);
    $('studyKind').textContent = item.category;
    $('studyName').textContent = item.title;
    $('studyDescription').textContent = item.description;
    $('studyNotes').textContent = item.notes || '';
    showPhysics(item);
    if (!dialog.open) dialog.showModal();
    liveModel(item);
    download($('studyFile'), item.download);
    $('studyMetrics').replaceChildren(...item.metrics.map(m => {
      const row = make('div'), label = make('dt', m.label);
      if (m.basis) label.append(make('small', m.basis));
      row.append(label, make('dd', measure(m)));
      return row;
    }));
    $('studyPosition').textContent = (index + 1) + ' / ' + visible.length;
    $('studyPrev').disabled = index === 0;
    $('studyNext').disabled = index === visible.length - 1;
    $('studyDetail').scrollTop = 0;
    if (!dialog.open) dialog.showModal();
    $('studyName').focus({preventScroll: true});
    setRoute(item.id);
  }
  function browse(text = '', id = '') {
    query.value = text;
    category.value = '';
    selected = null;
    mode(false);
    filter();
    const item = visible.find(row => row.id === id);
    if (item) return show(item);
    if (!dialog.open) dialog.showModal();
    if (matchMedia('(pointer:fine)').matches) query.focus({preventScroll: true});
    setRoute('all');
  }
  $('studyBack').onclick = () => {
    mode(false);
    grid.scrollTop = lastScroll;
    const card = cards.get(selected);
    card.focus({preventScroll:true});
    card.scrollIntoView({block:'nearest'});
    selected = null;
    setRoute('all');
  };
  function step(delta) {
    const item = visible[visible.indexOf(selected) + delta];
    if (item) show(item);
  }
  $('studyPrev').onclick = () => step(-1);
  $('studyNext').onclick = () => step(1);
  dialog.addEventListener('keydown', event => {
    if (event.target.type==='range')return;
    if (selected && !event.altKey && !event.metaKey && !event.ctrlKey &&
        ['ArrowLeft','ArrowRight'].includes(event.key)) {
      event.preventDefault();
      step(event.key === 'ArrowLeft' ? -1 : 1);
    }
  });
  $('studyClear').onclick = () => browse();
  query.oninput = category.onchange = filter;
  query.onkeydown = event => {
    if (event.key === 'Enter' && visible.length && !event.isComposing) show(visible[0]);
  };
  $('studyClose').onclick = () => dialog.close();
  dialog.onclose = () => {
    if (dialog.open) return;
    studyPlayer.stop();
    resetDownload();
    if (requested()) setRoute(null);
  };
  dialog.onclick = event => {
    if (event.target !== dialog) return;
    const r = dialog.getBoundingClientRect();
    if (event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom) dialog.close();
  };
  $('studyBundle').lastChild.textContent=' Download 26 models';
  download($('studyBundle'), data.download);
  ($('filesToggle') || $('help')).before(opener);
  opener.querySelector('span').textContent='3D studies';
  $('studiesTitle').textContent='Interactive models';
  opener.querySelector('sup').textContent = items.length;
  opener.hidden = false;
  opener.onclick = () => browse();
  function catalogCount() {
    const hits = matches($('filter').value);
    $('studyMatches').textContent = hits.length;
    $('catalogStudies').hidden = !hits.length;
    $('studySamples').replaceChildren(...hits.slice(0, 3).map(item => picture(item, true)));
  }
  // Listen on the parent so the original object picker resets its query first.
  catalog.addEventListener('input', catalogCount);
  $('catalogButton').parentElement.addEventListener('click', event => {
    if (event.target.closest('#catalogButton')) catalogCount();
  });
  $('catalogStudies').onclick = () => {
    catalog.close();
    browse($('filter').value);
  };
  $('filter').addEventListener('keydown', event => {
    if (event.key === 'Enter' && !event.isComposing && !$('catalogStudies').hidden &&
        !$('gallery').querySelector('a:not([hidden])')) {
      event.preventDefault();
      $('catalogStudies').click();
    }
  });
  // Mount the measured configurations alongside the existing scene models.
  // The studio catalog is asynchronous and may finish after the study manifest.
  function extendCatalog(){
    const rail=$('objects'),gallery=$('gallery');
    if(!gallery.querySelector('a[data-object]')||!rail.querySelector('a[data-object]'))return false;
    for(const box of [rail,gallery])for(const [i,item] of items.entries()){
      const a=make('a'),wrap=make('span'),img=new Image(96,96),text=make('div');
      a.href=linkTo(item.id);a.dataset.study=item.id;a.dataset.search=keywords[i];a.title=item.title;
      a.setAttribute('aria-label',item.title);img.src=item.thumb||item.preview;img.loading='lazy';img.alt='';
      wrap.append(img);text.append(make('strong',item.title));
      if(box===gallery)text.append(make('small',item.category+' · 3D'));
      a.append(wrap,text);
      a.onclick=e=>{
        if(e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;
        e.preventDefault();if(catalog.open)catalog.close();browse('',item.id);
      };
      box.append(a);
    }
    const count=gallery.children.length;
    $('total').textContent=count;
    const updateSequence=()=>{
      const entry=gallery.querySelector('a[aria-current=true]');
      const i=Array.from(gallery.children).indexOf(entry);
      const seq=$('sequence');
      if(i>=0)seq.textContent=String(i+1).padStart(2,'0')+' / '+count;
      for(const id of ['wholeLibrary','all']){
        const label=$(id)?.querySelector('span');
        if(label&&label.textContent.startsWith('All '))label.textContent='Base collection · '+(count-items.length);
      }
    };
    new MutationObserver(updateSequence).observe(gallery,{attributes:true,subtree:true,attributeFilter:['aria-current']});
    updateSequence();
    function tally(){
      const n=Array.from(gallery.children).filter(a=>!a.hidden).length;
      $('matches').textContent=n+' / '+count;
    }
    $('filter').addEventListener('input',tally);
    catalog.addEventListener('toggle',tally);
    $('catalogButton').addEventListener('click',()=>queueMicrotask(tally));tally();
    return true;
  }
  if(!extendCatalog()){
    const ready=new MutationObserver(()=>{if(extendCatalog())ready.disconnect()});
    ready.observe($('gallery'),{childList:true});
  }
  if (catalog.open) catalogCount();
  if (requested()) browse('', requested());
  addEventListener('popstate', () => {
    if (requested()) browse('', requested());
    else if (dialog.open) dialog.close();
  });
})();
