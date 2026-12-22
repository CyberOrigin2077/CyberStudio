/* Shared by the screens of the flow: the title bar with the five stages, the status bar, and small DOM helpers. */
(function () {
  const store = { get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }, set(k, v) { try { localStorage.setItem(k, v); } catch (e) {} } };
  const query = new URLSearchParams(location.search);

  // The flow, in order. The overview screen and every title bar are drawn from this list.
  const STAGES = [
    { id: 'data', n: '01', name: 'CyberData', href: '/data', role: 'Scene and episode library' },
    { id: 'scribe', n: '02', name: 'CyberScribe', href: '/scribe', role: 'Annotate, cut, move to CyberDex' },
    { id: 'mimic', n: '03', name: 'CyberMimic', href: '/mimic', role: 'Learn the motion' },
    { id: 'physics', n: '04', name: 'CyberPhysics', href: '/measure', role: 'Measure against touch' },
    { id: 'memory', n: '05', name: 'CyberMemory', href: '/memory', role: 'Keep skills and the chain' },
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

  function header(current, badge) {
    const nav = el('nav', { class: 'stages', 'aria-label': 'Flow' }, [el('a', { href: '/', class: current === 'home' ? 'on' : '', text: 'Pipeline' })]);
    STAGES.forEach(s => {
      nav.appendChild(el('span', { class: 'sep' }));
      nav.appendChild(el('a', { href: s.href, class: s.id === current ? 'on' : '', title: s.role }, [el('i', { text: s.n }), s.name]));
    });
    const head = el('header', { class: 'top glass lit' }, [
      el('div', { class: 'brand' }, [
        el('a', { class: 'brand-home', href: '/', title: 'Pipeline' }, [
          el('img', { class: 'co-logo', src: '/assets/cyberorigin-logo.svg', alt: 'CyberOrigin' }),
          el('span', { class: 'brand-sep' }), el('span', { class: 'brand-title', text: 'CyberStudio' }),
        ]),
      ]),
      nav,
      el('div', { class: 'right' }, [
        badge ? el('span', { class: 'badge ' + (badge.kind || 'warn'), id: 'page-badge', text: badge.text }) : null,
        el('a', { class: 'btn', href: '/workspace', id: 'to-workspace', text: 'Workspace' }),
      ]),
    ]);
    document.body.prepend(head);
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
