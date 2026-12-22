/* Shared by every screen: the title bar with the five stages, the bar of the current stage with its views,
   the status bar, and small DOM helpers. */
(function () {
  const store = { get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }, set(k, v) { try { localStorage.setItem(k, v); } catch (e) {} } };
  const query = new URLSearchParams(location.search);

  // The flow, in order. The overview screen and every title bar are drawn from this list. The first view of a
  // stage is its summary; the others open it up.
  const STAGES = [
    { id: 'data', n: '01', name: 'CyberData', href: '/data', role: 'Scene and episode library', views: [{ id: 'library', name: 'Library', href: '/data' }] },
    { id: 'scribe', n: '02', name: 'CyberScribe', href: '/scribe', role: 'Annotate, cut, move to CyberDex', views: [{ id: 'annotate', name: 'Annotate', href: '/scribe' }] },
    { id: 'mimic', n: '03', name: 'CyberMimic', href: '/mimic', role: 'Learn the motion', views: [
      { id: 'overview', name: 'Overview', href: '/mimic', hint: 'The two units and where each one stands' },
      { id: 'bench', name: 'Bench', tag: 'A', href: '/workspace', hint: 'Unit A in 3D: two hands, 12 stages, practice' },
      { id: 'teacher', name: 'Teacher', tag: 'A', href: '/replay', hint: 'Unit A: the recorded physics-simulation reference' },
      { id: 'arena', name: 'Arena', tag: 'A', href: '/arena', hint: 'Unit A: score boards per policy and for the chain' },
    ] },
    { id: 'physics', n: '04', name: 'CyberPhysics', href: '/measure', role: 'Measure against touch', views: [
      { id: 'eval', name: 'Eval', href: '/measure', hint: 'One episode: a person\'s hand and CyberDex on one clock' },
      { id: 'diag', name: 'Diag', href: '/physics', hint: 'Material probes: friction, contact force, soft objects' },
    ] },
    { id: 'memory', n: '05', name: 'CyberMemory', href: '/memory', role: 'Keep skills and the chain', views: [{ id: 'deposits', name: 'Deposits', href: '/memory' }] },
  ];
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

  // How the followed sub-clip stands at each stage: passed, passed with a caveat, failed, or not run.
  function paint(run) {
    if (!run || !run.stages) return;
    for (const s of STAGES) {
      const a = document.getElementById('rail-' + s.id), st = run.stages[s.id];
      if (!a || !st) continue;
      a.dataset.tone = st.tone;
      a.title = s.role + ' · ' + st.note;
    }
  }

  /* current: a stage id, or 'home' for the overview. badge: { kind, text } says what kind of result the screen
     shows. opts.view picks the view of the stage; opts.tools are the controls of that view. */
  function header(current, badge, opts) {
    opts = opts || {};
    const at = STAGES.findIndex(s => s.id === current), stage = STAGES[at] || null;
    const nav = el('nav', { class: 'stages', 'aria-label': 'Flow' }, [el('a', { href: '/', class: 'home' + (stage ? '' : ' on'), text: 'Pipeline' })]);
    STAGES.forEach((s, i) => {
      nav.appendChild(el('span', { class: 'sep' + (!stage || i <= at ? ' lit' : ''), style: `--d:${(i * .22).toFixed(2)}s` }));
      nav.appendChild(el('a', { href: s.href, id: 'rail-' + s.id, class: i === at ? 'on' : i < at ? 'past' : '', title: s.role }, [el('i', { text: s.n }), el('span', { text: s.name })]));
    });
    const back = !stage ? null : at === 0 ? { href: '/', name: 'Pipeline' } : STAGES[at - 1];
    const next = !stage ? STAGES[0] : STAGES[at + 1] || null;
    const head = el('header', { class: 'top glass lit' }, [
      el('div', { class: 'brand' }, [
        el('a', { class: 'brand-home', href: '/', title: 'Pipeline' }, [
          el('img', { class: 'co-logo', src: '/assets/cyberorigin-logo.svg', alt: 'CyberOrigin' }),
          el('span', { class: 'brand-sep' }), el('span', { class: 'brand-title', text: 'CyberStudio' }),
        ]),
      ]),
      nav,
      el('div', { class: 'right' }, [
        back ? el('a', { class: 'btn step prev', id: 'flow-back', href: back.href, title: 'Back to ' + back.name, 'aria-label': 'Back to ' + back.name, text: '←' }) : null,
        next ? el('a', { class: 'btn btn-line step', id: 'flow-next', href: next.href, title: next.role, text: next.name + ' →' })
          : el('a', { class: 'btn btn-line step', id: 'flow-next', href: '/scribe', title: 'What is kept comes back to the next annotation', text: 'Back into CyberScribe ↺' }),
      ]),
    ]);
    const views = stage ? stage.views : [], view = opts.view || (views[0] && views[0].id);
    const bar = el('div', { class: 'viewbar' + (opts.tools && opts.tools.length ? ' tools' : ''), id: 'viewbar' }, [
      el('div', { class: 'vb-stage' }, [el('i', { text: stage ? stage.n : '00' }), el('b', { text: stage ? stage.name : 'Pipeline' }),
        el('span', { text: stage ? stage.role : 'One recording, followed through five stages' })]),
      views.length > 1 ? el('nav', { class: 'views', id: 'views', 'aria-label': stage.name + ' views' }, views.map(v =>
        el('a', { href: v.href, 'data-view': v.id, class: v.id === view ? 'on' : '', title: v.hint }, [v.tag ? el('i', { text: v.tag }) : null, v.name]))) : null,
      el('span', { class: 'vb-sp' }),
      el('div', { class: 'vb-tools', id: 'vb-tools' }, opts.tools || []),
      badge ? el('span', { class: 'badge ' + (badge.kind || 'warn'), id: 'page-badge', text: badge.text }) : null,
    ]);
    document.body.prepend(head, bar);
    try { paint(JSON.parse(store.get('cyberstudio.flow') || 'null')); } catch (e) {}
    fetch('/api/flow').then(r => r.ok ? r.json() : null).then(run => { if (run) { paint(run); store.set('cyberstudio.flow', JSON.stringify(run)); } }).catch(() => {});
    return head;
  }

  async function json(url) {
    const res = await fetch(url);
    if (!res.ok) throw new Error(url + ' · HTTP ' + res.status);
    return res.json();
  }
  // The bar along the bottom: what each colour means, then what this screen is showing.
  function status(note) {
    const text = el('span', { class: 'note', id: 'status-note', text: note });
    document.body.appendChild(el('footer', { class: 'statusbar glass' }, [
      el('span', { class: 'key real', text: 'RECORDED' }), el('span', { class: 'key calc', text: 'COMPUTED HERE' }),
      el('span', { class: 'key sim', text: 'SIMULATION' }), el('span', { class: 'key none', text: 'NOT RUN' }),
      el('span', { class: 'sp' }), text,
    ]));
    return { set(next) { text.textContent = next; } };
  }
  const clock = s => { const m = Math.floor(s / 60); return m + ':' + (s - m * 60).toFixed(1).padStart(4, '0'); };

  window.Flow = { el, chip, siteName, header, status, json, clock, store, query, STAGES, SITES };
})();
