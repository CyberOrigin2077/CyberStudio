/* The annotation panel: one recording, every layer on one time axis.
   Video with the tracked body and hands, the semantic labels, the two gloves, and, for the sub-clip that is
   compared pad by pad, the simulated CyberDex contact drawn in the same six rows as the glove contact. */
(function () {
  const { el } = Flow;
  // Canvas glyphs are outside the DOM translation observer.
  const localize = text => window.StudioLocale?.t(text) ?? text;
  const STEP = 0.033216, FRAMES = 7357, LAST = FRAMES - 1, DURATION = FRAMES * STEP, FPS = 30;
  const A = '/assets/scribe/';
  const HANDS = ['left', 'right'];
  const HAND = [{ line: '#ed892c', joint: '#f8aa59', rgb: '237 137 44' }, { line: '#209fdb', joint: '#65c3ef', rgb: '54 170 232' }];
  const BODY = { line: '#2cc18e', joint: '#6ddcb2' }, OUTLINE = '#071019b8';
  const SIM_RGB = '64 208 232';
  // The first 22 SMPL-X joints, pelvis first.
  const JOINTS = 22, TORSO = [0, 3, 6, 9, 12, 15];
  const ARMS = [[9, 13, 16, 18, 20], [9, 14, 17, 19, 21]], LEGS = [[0, 1, 4, 7, 10], [0, 2, 5, 8, 11]];
  const FINGERS = [[0, 1, 2, 3, 4], [0, 5, 6, 7, 8], [0, 9, 10, 11, 12], [0, 13, 14, 15, 16], [0, 17, 18, 19, 20], [5, 9, 13, 17]];
  // Pad centres, radii and rotations in the 218 x 324 palm drawing. The right hand mirrors x.
  const PADS = [[20, 171, 26, -38], [61.93, 52.86, 25.11, -9], [107, 28.28, 25.92, -1.5], [152.97, 41.67, 24.3, 6], [190.29, 84.62, 20.25, 14],
    [102, 165, 31, -12], [133, 165, 30, 0], [163, 180, 29, 14], [166, 208, 29, 8], [149, 242, 34, 20], [99, 230, 37, -24]];
  const PRESSURE_MAX = 1.5;
  const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
  const frameOf = t => clamp(Math.floor(t / STEP + 1e-6), 0, LAST);

  function line(ctx, points, color, width) {
    ctx.strokeStyle = color; ctx.lineWidth = width; ctx.beginPath();
    let drawing = false;
    for (const p of points) {
      if (p) { if (drawing) ctx.lineTo(p[0], p[1]); else ctx.moveTo(p[0], p[1]); }
      drawing = !!p;
    }
    ctx.stroke();
  }
  function dot(ctx, p, color, radius) { ctx.beginPath(); ctx.arc(p[0], p[1], radius, 0, 2 * Math.PI); ctx.fillStyle = color; ctx.fill(); }
  // Landmarks are in 1/16 pixel of the 960 x 600 image. -32768 marks a joint that was not seen.
  function landmark(stream, index) { if (!stream) return null; const j = index * 2; return stream[j] === -32768 ? null : [stream[j] / 16, stream[j + 1] / 16]; }

  function drawOverlay(ctx, body, hands, frame) {
    ctx.lineCap = ctx.lineJoin = 'round';
    const bones = (segments, color, width) => {
      for (const s of segments) line(ctx, s, OUTLINE, width + 3);
      for (const s of segments) line(ctx, s, color, width);
    };
    const joint = (p, color, r) => { if (!p) return; dot(ctx, p, OUTLINE, r + 1.4); dot(ctx, p, color, r); };
    const at = i => landmark(body, frame * JOINTS + i);
    const spine = TORSO.map(at);
    ctx.save(); ctx.globalAlpha = .8;
    LEGS.forEach((path, side) => { const leg = path.map(at); bones([leg], HAND[side].line, 3); for (let i = 1; i < leg.length; i++) joint(leg[i], HAND[side].joint, 4); });
    ctx.restore();
    bones([spine], BODY.line, 3.5);
    for (const side of [0, 1]) {
      const arm = ARMS[side].map(at);
      const hand = Array.from({ length: 21 }, (_, i) => landmark(hands, frame * 42 + side * 21 + i));
      bones([arm], HAND[side].line, 3.5);
      bones(FINGERS.map(path => path.map(i => hand[i])), HAND[side].line, 2.4);
      for (let i = 1; i < arm.length; i++) joint(arm[i], HAND[side].joint, 4.5);
      for (let i = body ? 1 : 0; i < hand.length; i++) joint(hand[i], HAND[side].joint, 3);
    }
    for (const p of spine) joint(p, BODY.joint, 4.5);
  }

  async function bin(url, bytes) {
    const res = await fetch(url), buf = await res.arrayBuffer();
    if (!res.ok || buf.byteLength !== bytes) throw new Error(url + ': unexpected size');
    return buf;
  }

  window.drawScribeOverlay = drawOverlay;
  window.ScribeCapture = {PADS, STEP, FRAMES, frameOf, bin};
  window.ScribePanel = function (root) {
    const $ = s => root.querySelector(s);
    const view = $('[data-view]'), vctx = view.getContext('2d'), video = $('video'), poster = new Image();
    const tl = $('[data-timeline]'), tctx = tl.getContext('2d'), tip = $('[data-tip]');
    const poseCanvas = $('[data-pose]');
    let body, hands, touch, words, changes, contacts, sim = null, clips = false;
    let t = 0, frame = -1, playing = false, rate = 1, span = 12, hasVideo = false, waiting = true, last = 0, dirty = true, overlay = true;
    let selected = -1, lanes = [], listeners = [];
    const stats = { ratio: null, finer: null };

    // ---- clock ----------------------------------------------------------------------------------------------
    function seek(seconds, keepPlaying) {
      t = clamp(seconds, 0, DURATION - STEP);
      if (hasVideo) video.currentTime = t / STEP / FPS;
      if (!keepPlaying) pause();
      dirty = true;
    }
    function play() {
      if (t >= DURATION - 2 * STEP) seek(0, true);
      playing = true;
      if (hasVideo) roll();
      StudioMedia.playback($('[data-play]'), playing, t >= DURATION - 2 * STEP);
    }
    function roll() {
      video.playbackRate = rate;
      video.play().catch(e => {
        if (e.name === 'AbortError') return;   // a later click paused or moved it: the video is still there
        if (e.name === 'NotAllowedError') return pause();
        tracksOnly();
      });
    }
    function pause() {
      playing = false;
      if (hasVideo) video.pause();
      StudioMedia.playback($('[data-play]'), playing, t >= DURATION - 2 * STEP);
    }
    function tick(now) {
      if (playing) {
        if (hasVideo) t = video.currentTime * FPS * STEP;
        else if (!waiting) t += (now - last) / 1000 * rate;
        if (t >= DURATION - STEP) { t = DURATION - STEP; pause(); }
      }
      last = now;
      const f = frameOf(t);
      if (f !== frame || dirty) { frame = f; dirty = false; paint(); } else if (playing) drawTimeline();
      requestAnimationFrame(tick);
    }

    // ---- video and overlay ----------------------------------------------------------------------------------
    function drawView() {
      vctx.fillStyle = '#050907'; vctx.fillRect(0, 0, 960, 600);
      if (hasVideo && video.readyState >= 2) vctx.drawImage(video, 0, 0, 960, 600);
      else if (poster.complete && poster.naturalWidth) { vctx.globalAlpha = .28; vctx.drawImage(poster, 0, 0, 960, 600); vctx.globalAlpha = 1; }
      if (overlay && body) drawOverlay(vctx, body, hands, frame);
    }

    // ---- lookups --------------------------------------------------------------------------------------------
    function current(rows, time) {
      for (let i = 0; i < rows.length; i++) if (rows[i].start <= time && time < rows[i].end) return i;
      return -1;
    }
    // The state of one glove site at a time: null when free, else touch, stable or release.
    function stateOf(side, site, time) {
      const events = contacts ? contacts.hands[HANDS[side]][Flow.SITES[site]] : [];
      for (const e of events) {
        if (e.start > time) break;
        if (time < e.end) { for (const p of e.phases) if (time < p.end) return p.state; return 'release'; }
      }
      return null;
    }

    // ---- cards ----------------------------------------------------------------------------------------------
    let cardKey = '';
    function drawCards(force) {
      if (!words) return;
      const i = ['steps', 'actions', 'vision', 'left', 'right'].map(k => current(words[k], t));
      const live = [0, 1].map(side => Flow.SITES.map((_, s) => stateOf(side, s, t)));
      const key = i.join() + '|' + live.map(a => a.join()).join('|');
      if (key === cardKey && !force) return;
      cardKey = key;
      const fill = (name, lane, idx, label) => {
        const row = words[lane][idx];
        $(`[data-count="${name}"]`).textContent = idx < 0 ? '—' : `${label} ${idx + 1}/${words[lane].length}`;
        $(`[data-label="${name}"]`).textContent = row ? row.label : 'Nothing labelled here.';
        const verb = root.querySelector(`[data-verb="${name}"]`);
        if (verb) { verb.textContent = row && row.verb ? row.verb.replace(/_/g, ' ') : ''; verb.hidden = !(row && row.verb); }
      };
      fill('steps', 'steps', i[0], 'Subtask');
      fill('actions', 'actions', i[1], 'Action');
      fill('vision', 'vision', i[2], 'Action');
      [0, 1].forEach(side => {
        const row = words[HANDS[side]][i[3 + side]];
        $(`[data-hand-label="${side}"]`).textContent = row ? row.label : '—';
        const on = live[side].map((state, s) => state ? el('span', { class: 'st ' + state, text: Flow.siteName(s) + ' · ' + state }) : null).filter(Boolean);
        $(`[data-hand-contact="${side}"]`).replaceChildren(...(on.length ? on : [el('span', { class: 'st free', text: 'no contact' })]));
      });
    }

    // ---- palms ----------------------------------------------------------------------------------------------
    const siteButtons = [];
    function buildPalms() {
      const box = $('[data-palms]');
      box.replaceChildren(...[0, 1].map(side => {
        const palm = el('div', { class: 'palm' }, [el('img', { src: A + 'scribe-palm.svg', alt: '', draggable: 'false' })]);
        PADS.forEach(([x, y, radius, angle], i) => {
          const b = el('button', { class: 'site' + (i < 5 ? ' fingertip' : ''), type: 'button',
            style: `left:${(side ? 218 - x : x) / 218 * 100}%;top:${y / 324 * 100}%;--angle:${side ? -angle : angle}deg;--d:${2 * radius / 218 * 100}` });
          b.onclick = () => { selected = selected === side * 11 + i ? -1 : side * 11 + i; dirty = true; };
          siteButtons[side * 11 + i] = b;
          palm.appendChild(b);
        });
        return el('div', { class: 'hand', 'data-side': side }, [palm, el('div', { class: 'reading' }, [el('span', { 'data-hand-name': side }), el('strong', { 'data-total': side, text: '—' })])]);
      }));
    }
    function drawPalms() {
      if (!touch) return;
      const o = frame * 24;
      [0, 1].forEach(side => { $(`[data-total="${side}"]`).textContent = touch[o + side].toFixed(4); $(`[data-hand-name="${side}"]`).textContent = side ? 'Right' : 'Left'; });
      siteButtons.forEach((b, i) => {
        const v = touch[o + 2 + i];
        b.style.setProperty('--heat', v < .00005 ? 0 : Math.min(1, Math.log1p(30 * v) / Math.log(31)));
        b.toggleAttribute('data-selected', i === selected);
        b.setAttribute('aria-label', (i < 11 ? 'Left' : 'Right') + ' · ' + Flow.siteName(i % 11));
      });
      const read = $('[data-reading]');
      if (selected < 0) { read.textContent = 'Raw readings, not newtons. Select a pad to track it.'; read.style.color = ''; return; }
      const side = Math.floor(selected / 11), state = stateOf(side, selected % 11, t);
      read.textContent = `${side ? 'Right' : 'Left'} · ${Flow.siteName(selected % 11)}  ${touch[o + 2 + selected].toFixed(4)}  ${state || 'free'}`;
      read.style.color = `rgb(${HAND[side].rgb})`;
    }

    // ---- timeline -------------------------------------------------------------------------------------------
    const GUTTER = 132, ROW = 6;
    function layout() {
      const word = (id, name, h, rgb) => ({ id, kind: 'words', name, h, rgb });
      lanes = [
        { id: 'axis', kind: 'axis', name: '', h: 16 },
        word('steps', 'Subtask', 22, '105 237 172'),
        word('vision', 'Action · vision only', 18, '159 198 232'),
        word('actions', 'Action · vision + touch', 18, '240 195 90'),
        word('left', 'Left hand', 18, HAND[0].rgb),
        ...(clips ? [word('clips0', 'Left sub-clips', 16, HAND[0].rgb)] : []),
        { id: 'c0', kind: 'contact', side: 0, name: 'Left contact', h: 6 * ROW + 2 },
        { id: 'p0', kind: 'pressure', side: 0, name: 'Left pressure', h: 31 },
        word('right', 'Right hand', 18, HAND[1].rgb),
        ...(clips ? [word('clips1', 'Right sub-clips', 16, HAND[1].rgb)] : []),
        { id: 'c1', kind: 'contact', side: 1, name: 'Right contact', h: 6 * ROW + 2 },
        { id: 'p1', kind: 'pressure', side: 1, name: 'Right pressure', h: 31 },
      ];
      if (sim) lanes.splice(lanes.findIndex(l => l.id === (sim.hand === 'left' ? 'p0' : 'p1')) + 1, 0, { id: 'sim', kind: 'sim', name: (window.StudioLocale?.lang==='zh'?'手套 / 旧手仿真':'Glove / prior model'), h: 6 * (ROW + 3) + 2 });   // under the hand it belongs to
      let y = 4;
      for (const lane of lanes) { lane.y = y; y += lane.h + 3; }
      tl.style.height = y + 2 + 'px';
    }
    const X = (time, width) => GUTTER + (time - (t - span / 2)) * (width - GUTTER) / span;
    function drawTimeline() {
      if (!tl.width || !words) return;
      const ratio = tl.width / tl.clientWidth, W = tl.clientWidth, H = tl.clientHeight;
      const ctx = tctx, t0 = t - span / 2, t1 = t + span / 2, x = time => X(time, W);
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      ctx.clearRect(0, 0, W, H);
      ctx.textBaseline = 'middle';
      // Before the start and after the end of the recording.
      ctx.fillStyle = 'rgb(243 242 236 / .03)';
      if (t0 < 0) ctx.fillRect(GUTTER, 0, x(0) - GUTTER, H);
      if (t1 > DURATION) ctx.fillRect(x(DURATION), 0, W - x(DURATION), H);
      for (const lane of lanes) {
        const y = lane.y, h = lane.h;
        ctx.save();
        ctx.beginPath(); ctx.rect(GUTTER, y, W - GUTTER, h); ctx.clip();
        if (lane.kind !== 'axis') { ctx.fillStyle = 'rgb(243 242 236 / .028)'; ctx.fillRect(GUTTER, y, W - GUTTER, h); }
        if (lane.kind === 'axis') {
          const tick = span / 6;
          ctx.font = '10px "JetBrains Mono", monospace'; ctx.fillStyle = '#8f9b94';
          for (let i = Math.ceil(t0 / tick); i * tick < t1; i++) {
            if (i * tick < 0 || i * tick > DURATION) continue;
            ctx.fillRect(x(i * tick), y + h - 4, 1, 4);
            ctx.fillText(Flow.clock(i * tick), x(i * tick) + 4, y + 7);
          }
        } else if (lane.kind === 'words') {
          ctx.font = '11px Inter, sans-serif';
          for (const [i, r] of words[lane.id].entries()) {
            if (r.end < t0 || r.start > t1) continue;
            const a = x(r.start), b = x(r.end), on = r.start <= t && t < r.end;
            ctx.fillStyle = `rgb(${lane.rgb} / ${on ? .34 : .14})`;
            ctx.fillRect(a + .5, y + 1, Math.max(1, b - a - 1), h - 2);
            ctx.fillStyle = `rgb(${lane.rgb} / ${on ? 1 : .55})`;
            ctx.fillRect(a + .5, y + 1, 1.5, h - 2);
            if (b - a > 34) {
              ctx.save(); ctx.beginPath(); ctx.rect(a, y, b - a - 4, h); ctx.clip();
              ctx.fillStyle = on ? '#f3f2ec' : '#a9b3ad';
              ctx.fillText((r.verb && lane.id !== 'steps' ? localize(r.verb.replace(/_/g, ' ')) + ' · ' : '') + localize(r.label), Math.max(a, GUTTER) + 6, y + h / 2 + .5);
              ctx.restore();
            } else if (r.id && x((words[lane.id][i + 1] || { start: Infinity }).start) - b > 48) {   // too short for its name: written behind it
              ctx.fillStyle = on ? '#f3f2ec' : '#a9b3ad'; ctx.fillText(Flow.clock(r.start), b + 4, y + h / 2 + .5);
            }
          }
        } else if (lane.kind === 'contact' && contacts) {
          const rgb = HAND[lane.side].rgb;
          Flow.SITES.forEach((site, s) => {
            const row = Math.min(s, 5), ry = y + 1 + row * ROW;
            for (const e of contacts.hands[HANDS[lane.side]][site]) {
              if (e.end < t0) continue;
              if (e.start > t1) break;
              for (const p of e.phases) {
                ctx.fillStyle = p.state === 'touch' ? '#fff3df' : `rgb(${rgb} / ${p.state === 'stable' ? (s < 5 ? .95 : .6) : .38})`;
                ctx.fillRect(x(p.start), ry, Math.max(1, x(p.end) - x(p.start)), ROW - 2);
              }
            }
            if (selected === lane.side * 11 + s) { ctx.strokeStyle = '#f3f2ec'; ctx.lineWidth = 1; ctx.strokeRect(GUTTER + .5, ry - .5, W - GUTTER - 1, ROW - 1); }
          });
        } else if (lane.kind === 'pressure' && touch) {
          drawPressure(ctx, lane, x, W);
        } else if (lane.kind === 'sim') {
          const [a, b] = sim.window_s, rh = ROW + 3;
          ctx.fillStyle = `rgb(${SIM_RGB} / .07)`; ctx.fillRect(x(a), y, x(b) - x(a), h);
          ctx.fillStyle = `rgb(${SIM_RGB} / .7)`; ctx.fillRect(x(a), y, 1, h); ctx.fillRect(x(b), y, 1, h);
          sim.rows.forEach((r, i) => {
            const ry = y + 1 + i * rh;
            ctx.fillStyle = `rgb(${HAND[sim.hand === 'left' ? 0 : 1].rgb} / .95)`;
            for (const [s, e] of r.glove) ctx.fillRect(x(s), ry, Math.max(1, x(e) - x(s)), 3.5);
            ctx.fillStyle = `rgb(${SIM_RGB})`;
            for (const [s, e] of r.sim) ctx.fillRect(x(s), ry + 4.5, Math.max(1, x(e) - x(s)), 3.5);
          });
          if (x(a) > W || x(b) < GUTTER) {
            ctx.font = '10.5px Inter, sans-serif'; ctx.fillStyle = '#8f9b94';
            ctx.fillText(localize(`Contact compared pad by pad for Pinch only: ${a.toFixed(1)} to ${b.toFixed(1)} s`), GUTTER + 10, y + h / 2);
          }
        }
        ctx.restore();
        // Lane names, and the six row letters of a contact lane.
        ctx.font = '11px Inter, sans-serif'; ctx.fillStyle = '#a9b3ad'; ctx.textAlign = 'left';
        ctx.fillText(localize(lane.name), 2, lane.kind === 'contact' || lane.kind === 'sim' ? y + 8 : y + h / 2);
        if (lane.kind === 'contact' || lane.kind === 'sim') {
          const rh = lane.kind === 'sim' ? ROW + 3 : ROW;
          ctx.font = '7.5px "JetBrains Mono", monospace'; ctx.fillStyle = '#8f9b94'; ctx.textAlign = 'right';
          (window.StudioLocale?.lang === 'zh' ? '拇食中环小掌' : 'TIMRLP').split('').forEach((c, i) => ctx.fillText(c, GUTTER - 5, y + 1 + i * rh + (rh - 2) / 2));
          ctx.textAlign = 'left';
          if (lane.kind === 'sim') {
            ctx.font = '10px "JetBrains Mono", monospace';
            ctx.fillStyle = `rgb(${SIM_RGB})`; ctx.fillText(localize('agreement ' + sim.agreement.toFixed(2)), 2, y + 24);
            ctx.fillStyle = '#8f9b94'; ctx.fillText('Pinch', 2, y + 38);
          } else {
            ctx.font = '9.5px "JetBrains Mono", monospace'; ctx.fillStyle = '#8f9b94';
            ctx.fillText(localize('touch·stable·release'), 2, y + 21);
          }
        }
      }
      // The playhead sits in the middle; the recording moves under it.
      const cx = GUTTER + (W - GUTTER) / 2;
      ctx.fillStyle = '#f3f2ec'; ctx.fillRect(cx - .75, 0, 1.5, H);
    }
    function drawPressure(ctx, lane, x, W) {
      const { side, y, h } = lane, rgb = HAND[side].rgb;
      const first = frameOf(t - span / 2), lastF = Math.min(LAST, frameOf(t + span / 2) + 1);
      const py = v => y + h - 4 - (h - 8) * Math.min(v / PRESSURE_MAX, 1);
      const trace = c => { ctx.moveTo(x(first * STEP), py(touch[first * 24 + c])); for (let i = first + 1; i <= lastF; i++) ctx.lineTo(x(i * STEP), py(touch[i * 24 + c])); };
      const pick = Math.floor(selected / 11) === side && selected >= 0 ? 2 + selected : side;
      const fill = ctx.createLinearGradient(0, y, 0, y + h);
      fill.addColorStop(0, `rgb(${rgb} / ${pick >= 2 ? .55 : .3})`); fill.addColorStop(1, `rgb(${rgb} / .03)`);
      ctx.beginPath(); trace(pick); ctx.lineTo(x(lastF * STEP), y + h - 4); ctx.lineTo(x(first * STEP), y + h - 4); ctx.fillStyle = fill; ctx.fill();
      if (pick < 2) {
        ctx.beginPath(); for (let i = 0; i < 11; i++) trace(2 + side * 11 + i);
        ctx.lineWidth = 1; ctx.strokeStyle = `rgb(${rgb} / .45)`; ctx.stroke();
      }
      ctx.beginPath(); trace(pick); ctx.lineWidth = 2; ctx.strokeStyle = `rgb(${rgb})`; ctx.lineJoin = 'round'; ctx.stroke();
      // Where the total rises or falls sharply.
      if (changes && pick < 2) {
        for (const c of changes[HANDS[side]]) {
          const time = c.frame * STEP;
          if (time < t - span / 2 || time > t + span / 2) continue;
          const up = c.after > c.before, px = x(time), yy = py(c.after) + (up ? -7 : 7);
          ctx.beginPath(); ctx.moveTo(px, yy + (up ? -4 : 4)); ctx.lineTo(px - 3.5, yy + (up ? 2 : -2)); ctx.lineTo(px + 3.5, yy + (up ? 2 : -2)); ctx.closePath();
          ctx.fillStyle = '#f3f2ec'; ctx.fill();
        }
      }
      dot(ctx, [GUTTER + (W - GUTTER) / 2, py(touch[frame * 24 + pick])], `rgb(${rgb})`, 3.5);
    }
    function laneAt(yy) { return lanes.find(l => yy >= l.y && yy <= l.y + l.h); }
    function hover(e) {
      const box = tl.getBoundingClientRect(), px = e.clientX - box.left, py = e.clientY - box.top, lane = laneAt(py);
      const time = t - span / 2 + (px - GUTTER) * span / (box.width - GUTTER);
      let text = '';
      if (lane && px > GUTTER && words) {
        if (lane.kind === 'words') { const r = words[lane.id][current(words[lane.id], time)]; if (r) text = `${Flow.clock(r.start)} – ${Flow.clock(r.end)}  ${r.label}`; }
        if (lane.kind === 'contact') {
          const row = clamp(Math.floor((py - lane.y - 1) / ROW), 0, 5);
          const hit = (row < 5 ? [row] : [5, 6, 7, 8, 9, 10]).map(s => [s, stateOf(lane.side, s, time)]).filter(a => a[1]);
          text = hit.length ? hit.map(([s, state]) => `${Flow.siteName(s)} · ${state}`).join(', ') : `${Flow.siteName(row < 5 ? row : 'palm')} · free`;
        }
        if (lane.kind === 'sim') {
          const i = clamp(Math.floor((py - lane.y - 1) / (ROW + 3)), 0, 5), r = sim.rows[i], inside = s => s.some(([a, b]) => a <= time && time < b);
          if (time >= sim.window_s[0] && time <= sim.window_s[1]) text = `${Flow.siteName(i < 5 ? i : 'palm')} · glove ${inside(r.glove) ? '●' : '○'} · simulation ${inside(r.sim) ? '●' : '○'}`;
        }
      }
      tip.hidden = !text;
      if (text) { tip.textContent = text; tip.style.left = clamp(px, GUTTER, box.width - 260) + 'px'; tip.style.top = (lane.y + lane.h + 4) + 'px'; }
    }
    let drag = null;
    tl.addEventListener('pointerdown', e => { if (e.button) return; tl.setPointerCapture(e.pointerId); drag = { x: e.clientX, t, moved: false }; });
    tl.addEventListener('pointermove', e => {
      if (!drag) return hover(e);
      const dx = e.clientX - drag.x;
      if (Math.abs(dx) > 3) drag.moved = true;
      if (drag.moved) seek(drag.t - dx * span / (tl.clientWidth - GUTTER));
    });
    tl.addEventListener('pointerup', e => {
      if (drag && !drag.moved) { const box = tl.getBoundingClientRect(); if (e.clientX - box.left > GUTTER) seek(t - span / 2 + (e.clientX - box.left - GUTTER) * span / (box.width - GUTTER)); }
      drag = null;
    });
    tl.addEventListener('pointerleave', () => { tip.hidden = true; });
    new ResizeObserver(() => {
      const ratio = Math.min(2, devicePixelRatio || 1);
      tl.width = Math.round(tl.clientWidth * ratio); tl.height = Math.round(tl.clientHeight * ratio);
      drawTimeline();
    }).observe(tl);

    // ---- 3D body --------------------------------------------------------------------------------------------
    const pose = { worker: null, ready: false, busy: false, painted: -1, yaw: Math.PI / 4, paintedYaw: 0 };
    function requestPose() {
      if (!pose.ready || pose.busy || !poseCanvas.width || (pose.painted === frame && pose.paintedYaw === pose.yaw)) return;
      pose.busy = true;
      pose.worker.postMessage({ frame, yaw: pose.yaw, width: poseCanvas.width, height: poseCanvas.height });
    }
    function startPose() {
      try { pose.worker = new Worker(A + 'smplx-worker.js'); } catch (e) { return poseError(); }
      pose.worker.onerror = poseError;
      pose.worker.onmessage = ({ data }) => {
        if (data === false) return poseError();
        pose.ready = true;
        if (data) {
          pose.busy = false;
          if (data.image.width === poseCanvas.width && data.image.height === poseCanvas.height) { poseCanvas.getContext('2d').putImageData(data.image, 0, 0); pose.painted = data.frame; pose.paintedYaw = pose.yaw; }
        }
        requestPose();
      };
      pose.worker.postMessage(FRAMES);
      let px = 0;
      poseCanvas.addEventListener('pointerdown', e => { poseCanvas.setPointerCapture(e.pointerId); px = e.clientX; });
      poseCanvas.addEventListener('pointermove', e => { if (!poseCanvas.hasPointerCapture(e.pointerId)) return; pose.yaw += (e.clientX - px) * .015; px = e.clientX; requestPose(); });
      new ResizeObserver(([{ contentRect }]) => {
        const scale = Math.min(2, Math.max(1.5, devicePixelRatio || 1));
        poseCanvas.width = Math.round(contentRect.width * scale); poseCanvas.height = Math.round(contentRect.height * scale);
        pose.painted = -1; requestPose();
      }).observe(poseCanvas);
    }
    function poseError() { if (pose.worker) pose.worker.terminate(); pose.worker = null; pose.ready = false; $('[data-pose-error]').hidden = false; }

    // ---- everything for one frame ---------------------------------------------------------------------------
    function paint() {
      drawView(); drawTimeline(); drawPalms(); drawCards(); requestPose();
      $('[data-time]').textContent = `${Flow.clock(t)} / ${Flow.clock(DURATION)}`;
      $('[data-frame]').textContent = 'frame ' + frame;
      const scrub = $('[data-scrub]');
      if (document.activeElement !== scrub) scrub.value = Math.round(t / DURATION * 10000);
      listeners.forEach(f => f(t, frame));
    }
    function relabel() {
      layout(); cardKey = '';
      StudioMedia.playback($('[data-play]'), playing, t >= DURATION - 2 * STEP);
      $('[data-overlay]').textContent = 'Pose overlay';
      if (stats.ratio) $('[data-gain]').textContent = `Touch adds: ${stats.ratio.toFixed(1)}× the actions, ${stats.finer.toFixed(1)}× finer timing`;
      $('[data-novideo]').textContent = 'HEAD-CAMERA VIDEO NOT INSTALLED · DATA TRACKS ONLY';
      dirty = true;
    }

    addEventListener('studio-language', () => { dirty = true; });

    // ---- controls -------------------------------------------------------------------------------------------
    $('[data-play]').onclick = () => (playing ? pause() : play());
    $('[data-speed]').onchange = e => { rate = Number(e.target.value); if (hasVideo) video.playbackRate = rate; };
    $('[data-overlay]').onclick = e => { overlay = !overlay; e.currentTarget.classList.toggle('on', overlay); dirty = true; };
    $('[data-scrub]').oninput = e => seek(Number(e.target.value) / 10000 * DURATION);
    root.querySelectorAll('[data-span]').forEach(b => b.onclick = () => {
      span = Number(b.dataset.span);
      root.querySelectorAll('[data-span]').forEach(o => o.classList.toggle('on', o === b));
      dirty = true;
    });
    root.addEventListener('keydown', e => {
      if (e.target.tagName === 'SELECT' || e.target.tagName === 'INPUT') return;
      if (e.key === ' ') { e.preventDefault(); playing ? pause() : play(); }
      if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') { e.preventDefault(); seek(t + (e.key === 'ArrowLeft' ? -1 : 1) * (e.shiftKey ? 1 : STEP)); }
    });
    video.addEventListener('loadedmetadata', () => { hasVideo = true; waiting = false; root.dataset.video = 'on'; video.currentTime = t / STEP / FPS; if (playing) roll(); });
    function tracksOnly() {
      hasVideo = waiting = false;
      root.dataset.video = 'off';
      dirty = true;
    }
    video.addEventListener('error', tracksOnly);
    video.addEventListener('seeked', () => { dirty = true; });
    video.addEventListener('loadeddata', () => { dirty = true; });
    poster.onload = () => { dirty = true; };
    poster.src = A + 'words-start.jpg';
    Flow.json('/api/media').then(m => {
      if (m.files.includes('ego_full.mp4')) video.src = '/media/ego_full.mp4';
      else tracksOnly();
    }).catch(tracksOnly);

    async function load() {
      buildPalms();
      const [signals, landmarks, w, c, ev, s] = await Promise.all([
        bin(A + 'f501-body-signals.bin', FRAMES * (JOINTS * 4 + 24 * 4)), bin(A + 'ego_hands.bin', FRAMES * 42 * 4),
        Flow.json(A + 'scribe-words.json'), Flow.json(A + 'scribe-signal-changes.json'), Flow.json(A + 'scribe-contacts.json'),
        Flow.json(A + 'scribe-sim.json').catch(() => null),
      ]);
      body = new Int16Array(signals, 0, FRAMES * JOINTS * 2);
      touch = new Float32Array(signals, body.byteLength);
      hands = new Int16Array(landmarks);
      words = w; changes = c; contacts = ev; sim = s;
      const median = rows => { const d = rows.map(r => r.end - r.start).sort((a, b) => a - b), n = d.length; return (d[n >> 1] + d[(n - 1) >> 1]) / 2; };
      stats.ratio = words.actions.length / words.vision.length;
      stats.finer = median(words.vision) / median(words.actions);
      relabel();
      startPose();
      requestAnimationFrame(tick);
      return { words, contacts, sim };
    }
    function setClips(rows) {
      HANDS.forEach((hand, side) => { words['clips' + side] = rows.filter(r => r.hand === hand).map(r => ({ id: r.id, start: r.start, end: r.end, label: r.action || 'Contact' })); });
      clips = true; layout(); dirty = true;
    }
    return { load, seek, play, pause, setClips, setSpan(s) { const b = root.querySelector(`[data-span="${s}"]`); if (b) b.click(); }, onFrame(f) { listeners.push(f); }, get time() { return t; } };
  };
})();
