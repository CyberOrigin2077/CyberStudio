/* Shared by every screen: the title bar with the stages of the flow, the bar of the current stage with its
   views, the status bar, and small DOM helpers. The title bar names the stages without the "Cyber" they all
   share; the bar under it gives the full name. */
(function () {
  const store = { get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }, set(k, v) { try { localStorage.setItem(k, v); } catch (e) {} } };
  const query = new URLSearchParams(location.search);

  // The flow. The overview screen and every title bar are drawn from this list. CyberPhysics and CyberMimic are one
  // step done by two: the physical parameters are checked first, then the trajectories that rely on them, and
  // each feeds the other, so they carry the same number and name each other as `pair`. The first view of a stage
  // is where it opens.
  // `pages` are screens opened from a view rather than from the bar: the bar lights the view they sit `under`
  // and names the page after it.
  // `rgb` is the colour a stage is drawn in wherever the stages are told apart.
  // The bench (/workspace), the teacher replay (/replay) and the arena (/arena) are not in the flow: they show the
  // practice model and not the recording. The command line and the MCP tools still open them.
  const STAGES = [
    { id: 'data', n: '01', rgb: '126 170 255', name: 'CyberData', href: '/data', role: 'Scenes & recordings', views: [
      { id: 'library', name: 'Library', href: '/data', hint: 'Scene types and the recordings filed under them' },
      { id: 'scene', name: 'Scene', href: '/scene', hint: 'The room of the recording in 3D: the person as recorded, the room and its objects as a twin' },
    ] },
    { id: 'scribe', n: '02', rgb: '74 222 158', name: 'CyberScribe', href: '/scribe', role: 'Contact annotation', views: [{ id: 'annotate', name: 'Annotate', href: '/scribe' }] },
    { id: 'physics', n: '03', rgb: '64 208 232', pair: 'mimic', name: 'CyberPhysics', href: '/pinch', role: 'Contact & calibration', views: [
      { id: 'pinch', name: 'Pinch reference', href: '/pinch', hint: 'The measure of the stage: one grasp, the glove against simulated contact, touch by touch' },
      { id: 'try', name: 'Try', href: '/try', hint: 'Pinch · a single condition' },
      { id: 'play', name: 'Play', href: '/play', hint: 'Pinch · the 63-condition grid' },
      { id: 'recordings', name: 'Objects', href: '/physics/recordings', hint: 'Browse objects and recordings, inspect physical properties and download assets' },
      { id: 'hardware', name: 'Hardware', href: '/hardware', hint: 'Hands and humanoid bodies' },
      { id: 'attributes', name: 'Grasp test', href: '/attributes', hint: 'Test a library object with Wuji Hand 2.2' },
      { id: 'diag', name: 'Diagnostics', href: '/physics', hint: 'The probe bench: friction, contact force and soft bodies, one material at a time' },
    ], pages: [
      { id: 'fit', name: 'Friction fit', href: '/fit', under: 'pinch', hint: 'Fingertip friction, fitted at an assumed mass so that the replay carries the piece' },
      { id: 'slide', name: 'Plate slide', href: '/slide', under: 'recordings', hint: 'The sliding friction of the plate, fitted to the frames in which it coasts, and replayed in simulation' },
    ] },
    { id: 'mimic', n: '03', rgb: '176 148 255', pair: 'physics', name: 'CyberMimic', href: '/mimic', role: 'Demonstrations & policies', views: [
      { id: 'hands', name: 'Hands', href: '/mimic#hand', hint: 'The 22 steps of the recording as references for two CyberDex hands, and the policies learned from them' },
      { id: 'body', name: 'Whole body', href: '/mimic#body', hint: 'Four whole-body tasks of the same recording, replayed with planned control' },
      { id: 'chain', name: 'Chain', href: '/measure', hint: 'The steps in the order of the recording: each policy against the person, and which steps run on into the next' },
      { id: 'handbench', name: 'CyberHand-Bench', href: '/mimic/bench', hint: 'Apollo · 300 whole-body simulation demonstrations, five tasks' },
    ], pages: [   // the practice model: named in the bar, under no view, and linked from no screen
      { id: 'bench', name: 'Christmas practice', hint: 'Two CyberDex hands in 3D on the practice model, opened by the command line and the MCP tools' },
      { id: 'teacher', name: 'Reference replay', hint: 'The recorded reference a skill of the bench learns from' },
      { id: 'arena', name: 'Practice scores', hint: 'What each agent reached on the practice model, per skill and for the chain' },
    ] },
    { id: 'memory', n: '04', rgb: '236 150 210', name: 'CyberMemory', href: '/memory', role: 'Guides & decisions', views: [{ id: 'deposits', name: 'Deposits', href: '/memory' }] },
  ];
  // What comes after memory. It is named so that the flow does not look finished; nothing of it exists yet.
  const DEPLOY = { id: 'deploy', n: '05', name: 'Deploy', role: 'Deployment on the CyberDex hand', note: 'not built yet' };
  // The steps in order; a step holds one stage, or the two that run in parallel.
  const STEPS = STAGES.reduce((steps, s) => {
    const last = steps[steps.length - 1];
    if (last && last[0].pair === s.id) last.push(s); else steps.push([s]);
    return steps;
  }, []);
  const short = s => s.name.replace(/^Cyber/, '');
  // The page of the manual about a stage, or about one view of it. The first page when nothing is named.
  const DOCS = { data: 'modules/cyberdata/', scribe: 'modules/cyberscribe/', physics: 'modules/cyberphysics/', mimic: 'modules/cybermimic/', memory: 'modules/cybermemory/',
    try: 'tutorials/first-policy/', play: 'tutorials/first-policy/', attributes: 'tutorials/attributes/', bench: 'modules/cyberagent/', arena: 'modules/arena/' };
  // Where the Studio is published. A copy on a static host has no other way back to its source.
  const REPO = 'https://github.com/CyberOrigin2077/CyberStudio';
  // Finger pads first, as the glove orders them. The simulation tells the five pads and the palm apart.
  const SITES = ['thumb', 'index', 'middle', 'ring', 'little', 'inner_palm', 'center_palm', 'outer_palm', 'palm_edge', 'palm_heel', 'thumb_base'];
  const SITE_NAMES = ['Thumb', 'Index', 'Middle', 'Ring', 'Little', 'Inner palm', 'Center palm', 'Outer palm', 'Palm edge', 'Palm heel', 'Thumb base', 'Palm'];

  function el(tag, props, kids) {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(props || {})) {
      if (v == null || v === false) continue;
      if (k === 'class') n.className = v; else if (k === 'text') n.textContent = v; else if (k === 'html') n.innerHTML = v;
      else if (k.startsWith('on')) n.addEventListener(k.slice(2), v); else n.setAttribute(k, v);
    }
    for (const k of [].concat(kids || [])) if (k != null && k !== false) n.appendChild(typeof k === 'object' ? k : document.createTextNode(String(k)));
    return n;
  }
  function chip(kind, text) { return el('span', { class: 'chip ' + kind, text }); }
  function siteName(i) { return SITE_NAMES[typeof i === 'number' ? i : i === 'palm' ? 11 : SITES.indexOf(i)]; }

  // How the followed sub-clip stands at each stage: passed, passed with a caveat, failed, or not run. Asked once
  // per screen; the last answer is kept so that the title bar is coloured before the answer arrives.
  let asked = null;
  function run() {
    if (!asked) asked = fetch('/api/flow').then(r => r.ok ? r.json() : null).then(doc => { if (doc) store.set('cyberstudio.flow', JSON.stringify(doc)); return doc; }).catch(() => null);
    return asked;
  }
  // Recording and clip keys are for looking up the evidence, not for display.
  function note(text, doc) {
    if (doc?.recording) text = text.replace(', ' + doc.recording, '');
    if (doc?.episode) text = text.replace(' (' + doc.episode + ')', '');
    return text;
  }
  function paint(doc) {
    if (!doc || !doc.stages) return;
    for (const s of STAGES) {
      const a = document.getElementById('rail-' + s.id), st = doc.stages[s.id];
      if (!a || !st) continue;
      a.dataset.tone = st.tone;
      a.title = s.id==='memory' ? 'CyberMemory · Object skills and research notes' : s.name + ' · ' + s.role + ' · ' + note(st.note, doc);
    }
  }

  /* current: a stage id, or 'home' for the overview. badge: { kind, text } says what kind of result the screen
     shows; { kind: 'stage' } says where the work stands, in the shared words (the page loads vocab.js). opts.view picks the view of the stage; opts.tools are the controls of that view. */

  // In-tab breadcrumbs keep the exact screen (including its fragment, query and condition).
  // Never use a supplied external URL as a return address.
  function wireNavigation(stage, view, head, bar) {
    if(document.documentElement.dataset.physPane)return;
    const path = location.pathname, here = () => location.pathname + location.search + location.hash;
    const key = 'studio:trail:v1', session = (k, v) => {
      try { if(v!==undefined)sessionStorage.setItem(k,JSON.stringify(v));else return JSON.parse(sessionStorage.getItem(k)); } catch {}
    };
    const valid = x => typeof x==='string' && x.startsWith('/') && new URL(x,location.href).origin===location.origin;
    const last = session(key), from = document.referrer ? new URL(document.referrer) : null;
    const previous = last && valid(last.url) ? last.url : '';
    const visited = previous && (from?.origin===location.origin || performance.getEntriesByType('navigation')[0]?.type==='back_forward');
    let trail = visited && Array.isArray(last.trail) ? last.trail.filter(valid) : [];
    const urlPath = u => u.split(/[?#]/)[0];
    if(visited && urlPath(previous)!==path){
      const i=trail.findLastIndex(u=>urlPath(u)===path);
      if(i>=0)trail=trail.slice(0,i);
      else trail.push(previous);
    } else if(!visited && from?.origin===location.origin && from.pathname!==path) trail.push(from.pathname+from.search+from.hash);
    function remember() {
      let url=here();
      if(location.pathname==='/' && document.querySelector('#clip')?.search)url='/'+document.querySelector('#clip').search;
      session(key,{url,trail:trail.slice(-18)});
      if(location.pathname==='/try'||location.pathname==='/play') session('studio:pinch:last',url);
      session('studio:route:'+location.pathname,url);
    }
    addEventListener('pagehide',remember);
    document.addEventListener('click',e=>{
      const a=e.target.closest('a[href],[data-href]');
      if(!a||a.target==='_blank'||e.ctrlKey||e.metaKey||e.shiftKey||a.hasAttribute('download'))return;
      remember();
    },true);
    // Keep the selected case study when a linked stage returns to the overview.
    const overview=trail.findLast(u=>urlPath(u)==='/'&&new URL(u,location.href).searchParams.has('step'));
    const pipeline=head.querySelector('.stages a.home');
    if(overview&&pipeline&&stage!=='home')pipeline.href=overview;
    const back=head.querySelector('#flow-back');
    const names={'/':'Pipeline','/try':'Try','/play':'Play','/measure':'Chain','/physics/recordings':'Objects','/mimic/bench':'CyberHand-Bench','/physics':'Diagnostics'};
    if(back){
      const href=trail.at(-1)||'/', source=urlPath(href), name=names[source]||source.slice(1).replace(/^./,x=>x.toUpperCase());
      back.href=href;back.title='Back to '+name;back.setAttribute('aria-label',back.title);back.textContent='← '+name;
    }
    const next=head.querySelector('#flow-next');
    if(stage==='scribe' && next)next.textContent='Inspect Pinch contact →';
    if((stage==='physics' && ['try','play'].includes(view))||['bench','arena','teacher','handbench'].includes(view)){
      if(next)next.remove();
    }
    if(view==='handbench' && back && !trail.length){ back.href='/mimic';back.textContent='← Mimic';back.title='Back to Mimic';back.setAttribute('aria-label',back.title); }
    if(!['try','play'].includes(view)){
      const recent=session('studio:pinch:last');
      if(valid(recent)){
        const u=new URL(recent,location.href);
        if(['/play','/try'].includes(u.pathname)){
          for(const id of ['try','play']){
            const a=bar.querySelector('[data-view="'+id+'"]');
            if(a&&u.searchParams.has('c')){const q=new URLSearchParams();for(const n of ['c','run','circle'])if(u.searchParams.has(n))q.set(n,u.searchParams.get(n));a.href='/'+id+'?'+q;}
          }
        }
      }
    }

    if(stage!=='home'&&view!=='try'&&view!=='play'&&view!=='recordings'){
      const next=head.querySelector('#flow-next');
      if(next&&['bench','teacher','arena','handbench'].includes(view)===false&&['mimic','physics'].includes(stage)){
        next.href=stage==='mimic'?'/challenges#mimic':'/challenges#objects';
        next.title='Explore related challenges';next.textContent='All challenges →';
      }
    }
    const docs=head.querySelector('#flow-docs'); if(docs)docs.addEventListener('click',remember);
    const align = () => {for(const n of [head.querySelector('.stages'),bar.querySelector('.views')]){
      const a=n?.querySelector('a.on');if(a && n.scrollWidth>n.clientWidth)n.scrollLeft+=a.getBoundingClientRect().left-n.getBoundingClientRect().left-(n.clientWidth-a.offsetWidth)/2;
    }};
    requestAnimationFrame(align);
    addEventListener('pageshow',align);
  }
  function header(current, badge, opts) {
    opts = opts || {};
    const stage = STAGES.find(s => s.id === current) || null, at = STEPS.findIndex(step => step.includes(stage));
    const link = s => el('a', { href: s.href, id: 'rail-' + s.id, class: s === stage ? 'on' : STEPS.findIndex(step => step.includes(s)) < at ? 'past' : '', title: s.name + ' · ' + s.role }, [el('i'), el('span', { text: short(s) })]);
    const nav = el('nav', { class: 'stages', 'aria-label': 'Flow' }, [el('a', { href: '/', class: 'home' + (stage ? '' : ' on'), text: 'Pipeline' })]);
    STEPS.forEach((step, i) => {
      nav.appendChild(el('span', { class: 'sep' + (!stage || i <= at ? ' lit' : ''), style: `--d:${(i * .22).toFixed(2)}s` }));
      if (step.length === 1) nav.appendChild(link(step[0]));
      else nav.appendChild(el('span', { class: 'pair' + (i === at ? ' on' : ''), id: 'rail-pair', title: 'Learned side by side: each feeds the other' },
        [link(step[0]), el('span', { class: 'x', 'aria-label': 'in parallel with', html: '<svg viewBox="0 0 16 16" width="13" height="13" aria-hidden="true"><path d="M2.5 5.5h10m0 0L10 3m2.5 2.5L10 8M13.5 10.5h-10m0 0L6 8m-2.5 2.5L6 13" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"/></svg>' }), link(step[1])]));
    });
    nav.appendChild(el('span', { class: 'sep dash' }));
    nav.appendChild(el('span', { class: 'soon', id: 'rail-deploy', title: DEPLOY.role + ' · ' + DEPLOY.note }, [el('i'), el('span', { text: DEPLOY.name })]));
    const name = step => step.map(short).join(' ⇄ ');
    // Within a pair the arrows lead from one stage to the other, so that neither is passed over.
    const own = stage ? STEPS[at] : [], first = own[own.indexOf(stage) - 1], second = own[own.indexOf(stage) + 1];
    const back = !stage ? null : first ? { href: first.href, name: short(first) } : at === 0 ? { href: '/', name: 'Pipeline' } : { href: STEPS[at - 1].at(-1).href, name: name(STEPS[at - 1]) };
    const next = !stage ? STEPS[0] : second ? [second] : STEPS[at + 1] || null;
    const other = stage && stage.pair ? STAGES.find(s => s.id === stage.pair) : null;
    // The page of the manual about what is on screen: the view when it has one of its own, else the stage.
    const doc = DOCS[opts.view] || DOCS[current] || '';
    const head = el('header', { class: 'top glass lit' }, [
      el('div', { class: 'brand' }, [
        el('a', { class: 'brand-home', href: '/', title: 'Pipeline' }, [
          el('img', { class: 'co-logo', src: '/assets/cyberorigin-logo.svg', alt: 'CyberOrigin' }),
          el('span', { class: 'brand-sep' }), el('span', { class: 'brand-title', 'aria-label': 'CyberStudio' }, [el('span', { text: 'Cyber' }), el('b', { text: 'Studio' })]),
        ]),
      ]),
      nav,
      el('div', { class: 'right' }, [
        el('a', { class: 'btn step repo', id: 'flow-repo', href: REPO, rel: 'noopener', title: 'The source of CyberStudio on GitHub', text: 'GitHub' }),
        el('a', { class: 'btn step docs', id: 'flow-docs', href: '/manual/' + doc, title: doc ? 'The manual, at the page about this screen' : 'The manual: tutorials, guides and reference', text: 'Docs' }),
        back ? el('a', { class: 'btn step prev', id: 'flow-back', href: back.href, title: 'Back to ' + back.name, 'aria-label': 'Back to ' + back.name, text: '←' }) : null,
        next ? el('a', { class: 'btn btn-line step', id: 'flow-next', href: next[0].href, title: next.map(s => s.role).join(' · '), text: name(next) + ' →' })
          : el('a', { class: 'btn btn-line step', id: 'flow-next', href: '/scribe', title: 'What is kept comes back to the next annotation', text: 'Open Scribe →' }),
      ]),
    ]);
    const views = stage ? stage.views : [], sub = stage && (stage.pages || []).find(p => p.id === opts.view) || null;
    const view = sub ? sub.under || null : opts.view || (views[0] && views[0].id);
    const bar = el('div', { class: 'viewbar' + (opts.tools && opts.tools.length ? ' tools' : ''), id: 'viewbar' }, [
      el('div', { class: 'vb-stage' }, [el('i', { text: stage ? stage.n : '00' }), el('b', { text: stage ? stage.name : 'Pipeline' }),
        el('span', { text: stage ? '' : 'Christmas assembly' })]),
      views.length > 1 ? el('nav', { class: 'views', id: 'views', 'aria-label': stage.name + ' views' }, views.map(v =>
        el('a', { href: v.href, 'data-view': v.id, class: v.id === view ? 'on' : '', title: v.hint, text: v.name }))) : null,
      sub ? el('span', { class: 'vb-crumb', id: 'crumb', 'data-page': sub.id, title: sub.hint }, [el('i', { text: '›' }), sub.name]) : null,
      el('span', { class: 'vb-sp' }),
      el('div', { class: 'vb-tools', id: 'vb-tools' }, opts.tools || []),
      !badge ? null : badge.kind === 'stage'
        ? el('span', { class: 'badge stage', id: 'page-badge', title: Vocab.stage.say }, [el('span', { text: 'SIMULATION' }), el('span', { class: 'to', text: '' })])
        : el('span', { class: 'badge ' + (badge.kind || 'warn'), id: 'page-badge', text: badge.text }),
    ]);
    if (stage) document.documentElement.style.setProperty('--stage', stage.rgb);
    document.body.prepend(head, bar);
    try { paint(JSON.parse(store.get('cyberstudio.flow') || 'null')); } catch (e) {}
    wireNavigation(current, opts.view, head, bar);
    run().then(paint);
    return head;
  }

  /* What one side of the pair hands to the other, and what it gets back. side: 'mimic' or 'physics'. */
  function exchange(side) {
    const me = STAGES.find(s => s.id === side), other = STAGES.find(s => s.id === me.pair);
    const box = el('details', { class: 'sec xchg fold', id: 'exchange' }, [el('summary', { text: 'Related ' + other.name + ' evidence' })]);
    run().then(doc => {
      const loop = doc && doc.loop;
      if (!loop) return;
      const out = side === 'mimic' ? loop.to_physics : loop.to_mimic, back = side === 'mimic' ? loop.to_mimic : loop.to_physics;
      // Each row opens the screen where what is sent is used, or where what is received was made. On that screen itself it is no link.
      // The static pages serve a screen as a folder, so the two addresses are compared without the ending.
      const bare = p => p.replace(/index\.html$/, '').replace(/\/$/, ''), here = href => { const u = new URL(href, location.href); return !u.search && !u.hash && bare(u.pathname) === bare(location.pathname); };
      const row = (dir, arrow, x, href = other.href) => x ? el(here(href) ? 'div' : 'a', { class: 'x-row ' + (x.tone || ''), href: here(href) ? null : href }, [
        el('i', { text: arrow }), el('span', {}, [el('b', { text: dir + ' ' + x.what }), el('small', { text: note(x.note, doc) })])]) : null;
      box.append(...[row('Sends', '→', out, out && out.to), row('Gets', '←', back, back && back.from)].filter(Boolean));
    });
    return box;
  }

  async function json(url) {
    const res = await fetch(url);
    if (!res.ok) throw new Error(url + ' · HTTP ' + res.status);
    return res.json();
  }
  // The bar along the bottom: what each colour means on this screen, then what it is showing. A screen that uses the
  // colours in its own way passes its own keys, [kind, label] with kind real, calc, sim, fail or none; [] draws no key.
  const KEYS = [['real', 'RECORDED'], ['calc', 'COMPUTED HERE'], ['sim', 'SIMULATION'], ['none', 'NOT RUN']];
  function status(note, keys = KEYS) {
    const text = el('span', { class: 'note', id: 'status-note', text: note }), draw = list => list.map(([kind, label]) => el('span', { class: 'key ' + kind, text: label }));
    const bar = document.body.appendChild(el('footer', { class: 'statusbar glass' }, [...draw(keys), el('span', { class: 'sp' }), text]));
    return { set(next) { text.textContent = next; }, keys(list) { bar.querySelectorAll('.key').forEach(k => k.remove()); bar.prepend(...draw(list)); } };
  }
  const clock = s => { const m = Math.floor(s / 60); return m + ':' + (s - m * 60).toFixed(1).padStart(4, '0'); };

  window.Flow = { note, wireNavigation, el, chip, siteName, header, exchange, run, status, json, clock, store, query, STAGES, STEPS, DEPLOY, SITES };
})();
