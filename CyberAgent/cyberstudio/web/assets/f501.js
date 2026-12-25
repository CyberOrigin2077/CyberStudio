/* The 22 steps of recording F501 with the policy trained for each, and the whole-body runs. Pipeline, CyberMimic
   and CyberPhysics all read `f501/steps.json` through this file.

     F501.load()              the document, or null when it is not there
     F501.tone(step)          '' passed the automatic check, 'warn' over the limit, passed by a person and reviewed by an agent, 'off' no policy yet
     F501.Reel(panes, opts)   videos on one clock. panes: [{ host, src(key) }]. The next clip is loaded behind the
                              one on show, so going from step to step has no black frame.
     F501.Room(host, kind)    resolves to the furnished room in 3D with the runs in it ('steps' or 'tasks'), see
                              salon/salon.js, or to null where there is no WebGL. The pane then says so. */
(function () {
  const { el } = Flow, BASE = '/assets/f501/', two = n => String(n).padStart(2, '0');
  const clip = (who, n) => `${BASE}${who}-${two(n)}.mp4`, still = (who, n) => `${BASE}${who}-${two(n)}.jpg`;
  const load = () => Flow.json(BASE + 'steps.json').catch(() => null);
  const tone = s => !s.policy ? 'off' : s.passed === 'automatic' ? '' : 'warn';
  const mm = v => v.toFixed(Math.abs(v - 10) < .1 ? 2 : 1);   // next to the limit, one digit would hide which side it is on
  const minutes = m => m >= 90 ? (m / 60).toFixed(1) + ' h' : Math.round(m) + ' min';

  function Reel(panes, opts) {
    opts = opts || {};
    const sets = [0, 1].map(k => panes.map(p => {
      const v = el('video', { playsinline: '', preload: 'auto', class: 'reel', 'aria-hidden': 'true' });
      v.muted = true; v.style.opacity = k ? 0 : 1; p.host.insertBefore(v, p.host.firstChild);
      return v;
    }));
    const room = opts.room || null;
    let at = 0, key = null, behind = null, playing = false, rate = 1, asked = 0, busy = false;
    const front = () => sets[at], back = () => sets[1 - at];
    const ready = v => new Promise(done => {
      if (v.readyState >= 2) return done();
      const off = () => { v.removeEventListener('loadeddata', off); v.removeEventListener('error', off); done(); };
      v.addEventListener('loadeddata', off); v.addEventListener('error', off);
    });
    const fill = next => { if (behind === next && !back().some(v => v.error)) return; behind = next; back().forEach((v, i) => { v.src = panes[i].src(next); v.load(); }); };
    const main = () => front()[0];
    // How long the run on show takes. The room may know it better than the first clip, which is then played to match.
    const length = () => (opts.seconds && key != null && opts.seconds(key)) || main().duration || 0;
    const start = () => front().forEach(v => { v.playbackRate = rate * (length() ? v.duration / length() || 1 : 1); v.play().catch(() => {}); });
    // Clips of different length are stretched onto the first one, so 0 to 1 means the same on every pane.
    const place = f => front().forEach(v => { if (v.duration) v.currentTime = Math.min(v.duration - .001, Math.max(0, f) * v.duration); });
    const api = {
      get key() { return key; }, get playing() { return playing; }, get at() { return main().duration ? main().currentTime / main().duration : 0; }, get length() { return length(); },
      async show(next) {
        const mine = ++asked; busy = true;
        fill(next);
        await Promise.all([...back().map(ready), room && opts.step(next) ? room.show(opts.step(next)) : null]);
        if (mine !== asked) return false;
        busy = false;
        front().forEach(v => { v.pause(); v.style.opacity = 0; });
        at = 1 - at; key = next; behind = null;
        front().forEach(v => { v.style.opacity = 1; });
        place(0);
        if (playing) start();
        return true;
      },
      prepare(next) { if (next !== key) fill(next); if (room && opts.step(next)) room.prepare(opts.step(next)); },
      play(on) { playing = on; on ? start() : front().forEach(v => v.pause()); },
      rate(next) { rate = next; if (playing) start(); },
      seek(f) { place(f); if (playing) start(); },
      // Called on every frame: keeps the panes together and says when the clip is over.
      tick() {
        if (room && opts.step(key) && room.step === opts.step(key)) room.pose(api.at);
        if (!playing || !length()) return;
        const f = api.at;
        if (main().ended || f >= .999) { if (!busy) opts.onend ? opts.onend() : api.seek(0); return; }   // busy: the next clip is still on its way
        front().slice(1).forEach(v => { if (v.duration && Math.abs(v.currentTime / v.duration - f) * length() > .08) v.currentTime = f * v.duration; });
      },
    };
    return api;
  }

  /* The 3D view lives in salon/salon.js, a module, and is fetched when a page asks for it. Null means that there is no 3D here
     (no WebGL 2, or the files are missing); the page goes on without it. */
  let make;
  const Room = async (host, kind) => {
    make = make || import('/assets/salon/salon.js').then(m => m.Room, () => null);
    const room = await make, made = room ? room(host, kind) : null;
    host.dataset.wait = made ? 'Loading the 3D room' : 'This browser cannot show the 3D room';
    if (made) made.loaded.then(ok => { if (ok) delete host.dataset.wait; else host.dataset.wait = 'The 3D room could not be loaded'; });
    return made;
  };

  // Said next to every agent review, so that the review is not read as the decision.
  const PASSED = 'A person passed this step while the project ran. The agent looked at it again afterwards, from recording and replay.';
  window.F501 = { load, tone, minutes, mm, clip, still, Reel, Room, BASE, PASSED };
})();
