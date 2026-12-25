// Added to every screen of the static copy. The screens are written for the local app; these lines send the
// addresses the app answers with a program to the files the build wrote in their place.
(() => {
  const BASE = '__BASE__', EVENTS = '__EVENTS__';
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
  const ask = window.fetch.bind(window);
  window.fetch = (input, init) => {
    if (typeof input !== 'string') return ask(input, init);
    const to = file(input), answer = ask(to, init);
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
  const point = e => { const a = e.target instanceof Element && e.target.closest('a[href*="/api/"]'); if (a) a.href = file(a.href); };
  for (const type of ['pointerdown', 'focusin', 'click', 'auxclick', 'contextmenu']) document.addEventListener(type, point, true);
  document.documentElement.dataset.static = BASE || '/';
  // The address of the receiver of the first-screen events. A copy built without one sends nothing.
  if (EVENTS) document.documentElement.dataset.events = EVENTS;
})();
