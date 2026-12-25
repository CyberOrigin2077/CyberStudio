// Added to every screen of the static copy. The screens are written for the local app; these lines send the
// addresses the app answers with a program to the files the build wrote in their place.
(() => {
  const BASE = '__BASE__', EVENTS = '__EVENTS__';
  // What the repository keeps in Git LFS is not in the copy: a static host has no room for it.
  const MEDIA = '__MEDIA__', APART = new Set(__APART__);
  function file(address) {
    let url;
    try { url = new URL(address, location.href); } catch (e) { return address; }
    if (url.origin !== location.origin) return address;
    const path = url.pathname.startsWith(BASE + '/') ? url.pathname.slice(BASE.length) : url.pathname;
    const scene = url.searchParams.get('scene'), body = url.searchParams.get('body');
    if (path === '/api/physics/parameters') return BASE + '/assets/physics/' + (scene ? scene + '-parameters.json' : 'physics-parameters.zip');
    if (path === '/api/physics/objects') return BASE + '/assets/physics/live/downloads/' + scene + (body ? '-' + body : '') + '.zip';
    if (path.startsWith('/api/') && !path.endsWith('.json')) return BASE + path + '.json';
    return address;
  }
  // The address that hands out a file the copy left out. Any other address stays.
  function far(address) {
    try {
      const url = new URL(address, location.href);
      if (url.origin !== location.origin) return address;
      const path = decodeURIComponent(url.pathname.startsWith(BASE + '/') ? url.pathname.slice(BASE.length) : url.pathname);
      return APART.has(path) ? MEDIA + path : address;
    } catch (e) { return address; }
  }
  const ask = window.fetch.bind(window);
  window.fetch = (input, init) => {
    if (typeof input !== 'string') return ask(input, init);
    const to = far(file(input)), answer = ask(to, init);
    if (!/\.gz($|\?)/.test(to)) return answer;
    // The local app lets the browser unpack a .gz recording. A static host hands it out as it is stored.
    return answer.then(async res => {
      if (!res.ok) return res;
      const bytes = await res.arrayBuffer(), head = new Uint8Array(bytes.slice(0, 2));
      const packed = head[0] === 0x1f && head[1] === 0x8b;
      return new Response(packed ? new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip')) : bytes,
        { status: res.status, headers: { 'Content-Type': 'application/json' } });
    });
  };
  // Download links are followed by the browser and not by fetch, so they are pointed at their file just before use.
  const point = e => {
    const a = e.target instanceof Element && e.target.closest('a[href]');
    if (!a) return;
    const to = far(a.matches('a[href*="/api/"]') ? file(a.href) : a.href);
    if (to !== a.href) a.href = to;
  };
  for (const type of ['pointerdown', 'focusin', 'click', 'auxclick', 'contextmenu']) document.addEventListener(type, point, true);
  document.documentElement.dataset.static = BASE || '/';
  // The address of the receiver of the first-screen events. A copy built without one sends nothing.
  if (EVENTS) document.documentElement.dataset.events = EVENTS;
})();
