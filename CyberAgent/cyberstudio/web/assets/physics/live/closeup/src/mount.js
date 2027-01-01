// The close-up inside another page: loading, input and the frame loop. The page draws the controls.
import * as T from '/assets/salon/three.js';
import things from './objects/index.js';
import { Studio } from './studio.js';
import { Play } from './play.js';
import { Stage } from './stage.js';
import { enter, leave, loadHand, loadObject } from './load.js';
import { Glyph } from './glyph.js';
import { Pace } from './pace.js';

const wait = ms => new Promise(r => setTimeout(r, ms));
export { things };

/** `host` gets the canvas. `svg` and `words` show the parts of the hand that touch. `on.progress(0..1)`, `on.state(state)`. */
const standard={T,Studio,Play,Stage,Pace,enter,leave,loadHand,loadObject};
export async function mount(host, { svg, words, on, runtime=standard, glyph: sharedGlyph }) {
  const {T,Studio,Play,Stage,Pace,enter,leave,loadHand,loadObject,discard}=runtime;
  const canvas = Object.assign(document.createElement('canvas'), { hidden:true, tabIndex: -1 });
  canvas.setAttribute('aria-label', 'Close-up of CyberDex and the object');
  host.prepend(canvas);
  const kept = new Map(), share = { hand: 0, object: 0 };
  let item = null, key = null, turn = 0, running = false, device = 'mouse', calm = 0, last = 0, told = 0, loop = 0;
  const progress = part => e => { if (e.total) share[part] = e.loaded / e.total; on.progress(.7 * share.hand + .3 * share.object); };

  const studio = new Studio(canvas);
  studio.patient = true;
  // CPU-backed WebGL cannot amortize the multi-frame calibration on each switch.
  const gl = studio.renderer.getContext(), info = gl.getExtension('WEBGL_debug_renderer_info');
  const cpu = info && /swiftshader|llvmpipe/i.test(gl.getParameter(info.UNMASKED_RENDERER_WEBGL))
    && new URLSearchParams(location.search).get('quality') !== 'studio';
  if (cpu) {
    studio.key.shadow.mapSize.setScalar(768);
    for (const light of [studio.rim, studio.dome]) light.shadow.mapSize.setScalar(384);
  }
  studio.renderer.debug.checkShaderErrors = false;
  const glyph = sharedGlyph || new Glyph(svg, words), pace = new Pace(studio), hand = await loadHand(progress('hand'));
  const play = new Play(studio, hand), stage = new Stage(studio, play);
  studio.scene.add(hand.root);

  // ---------------------------------------------------------- objects
  function get(k, spec) {
    if (!kept.has(k)) {
      share.object = 0;
      const source = spec ? Promise.resolve(spec) : import(`./objects/${k}.js`).then(m => m.default);
      const p = source.then(config => discard
        ? loadObject(config, studio, undefined, progress('object'))
        : loadObject(config, studio, progress('object')));
      kept.set(k, p);
      p.catch(() => kept.delete(k));
    }
    const cached=kept.get(k);
    kept.delete(k);kept.set(k,cached);
    return cached;
  }
  /** Resolves to false when another object was asked for in the meantime. */
  async function show(k, spec) {
    const mine = ++turn;
    if (k === key) { canvas.classList.remove('away'); return true; }
    if (play.pressed) play.release();
    const next = await get(k, spec);
    if (mine !== turn) return false;
    if (item) {
      canvas.classList.add('away');
      await wait(220);
      if (mine !== turn) return false;
      leave(item, studio);
    }
    item = next; key = k; resting = null;
    if(discard)for(const [id,value] of kept){
      if(kept.size<=6)break;
      if(id!==key){kept.delete(id);value.then(discard,()=>{});}
    }
    fit();
    play.use(item);
    enter(item, studio);
    stage.use(item.spec);
    attend(false);
    play.update(1 / 60);
    if (cpu) {
      studio.render(.016, false);
    } else {
      await studio.warm();
      if (mine !== turn) return false;
      stage.rehearse(() => studio.render(.016, false));
      pace.fresh(item);
    }
    calm = 0;
    canvas.classList.remove('away');
    return true;
  }

  // ---------------------------------------------------------- input
  // While nobody points at the picture, the hand waits at the grip it would use, or rests on the object.
  let resting = null, gesture = null, dwell = 0, spread = 0;
  const spot = new T.Vector3(), down = new Map(), live = new AbortController(), opts = { signal: live.signal };
  const aim = at => { spot.copy(at).applyMatrix4(play.place).project(studio.camera); play.move(spot.x, spot.y); };
  function park() {
    if (play.state === 'hold' || play.state === 'reach' || play.state === 'lay') return;
    const { grips, body, loose } = play.item;
    const available = g => g.mode === play.mode && (!g.when || (g.when === 'on') === loose?.on);
    if (loose && play.mode !== 'touch' && !grips.some(g => g.at === resting && available(g))) resting = null;
    resting ??= play.mode === 'touch'
      ? [body.com, ...grips.map(g => g.at)].find(p => { aim(p); return play.over() && Math.abs(spot.x) < .7 && Math.abs(spot.y) < .7; }) ?? grips[0].at
      : (grips.find(g => g === play.last && available(g)) ?? grips.find(available)).at;
    aim(resting);
  }
  function attend(yes) { if (play.idle !== !yes) resting = null; play.idle = !yes; if (!yes) park(); }
  function point(e) {
    const r = canvas.getBoundingClientRect(), lift = device === 'touch' ? 46 : 0;      // keep the hand visible above a finger
    attend(true);
    play.move((e.clientX - r.left) / r.width * 2 - 1, 1 - (e.clientY - lift - r.top) / r.height * 2);
  }
  function grab() { play.press(); gesture = 'grab'; }
  const listen = (name, f, o) => canvas.addEventListener(name, f, { ...opts, ...o });

  listen('pointerdown', e => {
    if (!item) return;
    device = e.pointerType === 'touch' ? 'touch' : 'mouse';
    canvas.focus({ preventScroll: true });
    canvas.setPointerCapture(e.pointerId);
    down.set(e.pointerId, { x: e.clientX, y: e.clientY });
    clearTimeout(dwell);
    if (down.size === 2) { if (gesture === 'grab') play.release(); gesture = 'two'; spread = 0; return; }
    if (down.size > 1) return;
    if (e.button === 2 || e.altKey) { gesture = 'orbit'; return; }
    if (e.button) return;
    point(e);
    if (!play.over()) { gesture = 'orbit'; return; }
    if (device === 'mouse') { if (play.pressed) play.release(); else grab(); return; }
    gesture = 'hover';
    dwell = setTimeout(grab, 260);
  });
  listen('pointermove', e => {
    if (!item) return;
    const p = down.get(e.pointerId);
    if (!p) { if (e.pointerType !== 'touch') point(e); return; }
    const dx = e.clientX - p.x, dy = e.clientY - p.y;
    if (gesture === 'two') {
      const q = [...down].find(([id]) => id !== e.pointerId)?.[1];
      p.x = e.clientX; p.y = e.clientY;
      if (!q) return;
      const d = Math.hypot(p.x - q.x, p.y - q.y);
      if (spread) stage.zoom(spread / d);
      spread = d;
      stage.orbit(dx * .0028, dy * .0028);
      return;
    }
    // The right button turns the view even while the left one holds on.
    if (gesture === 'orbit' || e.buttons & 2) { p.x = e.clientX; p.y = e.clientY; stage.orbit(dx * .0055, dy * .0055); return; }
    if (gesture === 'hover' && Math.hypot(dx, dy) > 7) { p.x = e.clientX; p.y = e.clientY; clearTimeout(dwell); dwell = setTimeout(grab, 260); }
    point(e);
  });
  const up = e => {
    if (!down.delete(e.pointerId)) return;
    clearTimeout(dwell);
    if (gesture === 'grab') play.release();
    if (!down.size) { gesture = null; if (e.pointerType === 'touch') attend(false); }
  };
  listen('pointerup', up);
  listen('pointercancel', up);
  listen('pointerleave', e => { if (item && !down.size && e.pointerType !== 'touch') attend(false); });
  listen('contextmenu', e => e.preventDefault());
  listen('wheel', e => { e.preventDefault(); if (item) stage.zoom(Math.exp(e.deltaY * (e.ctrlKey ? .01 : .0012) * (e.deltaMode ? 16 : 1))); }, { passive: false });
  listen('webglcontextlost', e => { e.preventDefault(); pause(); on.lost(); });
  addEventListener('blur', () => { if (play.pressed && gesture) { play.release(); gesture = null; down.clear(); } }, opts);
  addEventListener('keydown', e => {
    if (!running || !item || document.querySelector('dialog[open]') || e.metaKey || e.ctrlKey || e.altKey || e.target.closest?.('a, button, input, select, textarea')) return;
    const mode = { 1: 'hold', 2: 'pinch', 3: 'touch' }[e.key];
    if (mode) setMode(mode);
    else if (e.key === ' ') { e.preventDefault(); if (!e.repeat) toggle(); }
  }, opts);

  function setMode(mode, initialGrip) {
    play.setMode(mode);
    resting = item.grips[initialGrip]?.at ?? null;
    if (resting) attend(false);
    calm = 0;
    tell();
  }
  function toggle() { if (item) play.pressed ? play.release() : play.press(); }

  function commandLiquid(degrees, spray = false) {
    const liquid = item?.liquid;
    if (!liquid || !running || (spray && !liquid.shape.spray)) return;
    if (play.mode === 'touch') setMode('hold');
    if (!play.pressed && (spray || degrees > 0)) {
      attend(false);
      play.press();
    }
    liquid.sloshTime = null;
    liquid.directed = true;
    liquid.targetDeg = T.MathUtils.clamp(Number(degrees) || 0, 0, 125);
    if (spray) liquid.armed = true;
    calm = 0;
    tell();
  }

  // ---------------------------------------------------------- frames
  function fit() {
    const w = host.clientWidth, h = host.clientHeight;
    if (!w || !h) return;
    const ratio = pace.ratio(w, h);
    if (cpu) studio.liveScale = 1;
    studio.resize(w, h, cpu ? Math.min(ratio, Math.sqrt(285000 / (w * h))) : ratio);
    if (item && stage.spec) stage.show();
    calm = 0;
  }
  const size = new ResizeObserver(() => { if (running) fit(); });
  size.observe(host);
  const swing = new T.Quaternion();
  function tell() {
    const { body, spec } = item, { state, mode } = play;
    swing.copy(body.rest).invert().premultiply(body.q);
    const up = new T.Vector3(0, 1, 0).applyQuaternion(swing);
    on.state({ key, name: spec.name, mode, liquid: item.liquid?.state ?? null, tip: discard && document.documentElement.lang==='en' ? spec.enTips?.[mode] ?? '' : spec.tips[mode] ?? '', pressed: play.pressed, mass: body.mass,
      doing: state === 'hold' ? 'holding' : state === 'reach' ? 'closing' : (state === 'open' || state === 'lay') ? 'letting go' : mode === 'touch' && play.stroking > .5 ? play.pressed ? 'pressing' : 'stroking' : 'ready',
      height: Math.max(0, body.lowest()), tilt: T.MathUtils.radToDeg(Math.acos(T.MathUtils.clamp(up.y, -1, 1))) });
  }
  function frame(now) {
    loop = requestAnimationFrame(frame);
    const gap = now - last, dt = Math.min(.05, gap / 1000);
    last = now;
    if (!item || dt <= 0) return;
    if (play.idle) park();
    const moved = Math.max(stage.update(dt), play.update(dt));
    calm = moved > 2.5e-5 ? 0 : calm + 1;
    const quiet = calm > 3;
    if (cpu) {
      if (!quiet || calm === 4) studio.render(dt, false);
    } else if (!(quiet && studio.settled)) { studio.render(dt, quiet); pace.tick(gap, quiet); }
    glyph.show(play);
    if (now - told > 90) { told = now; tell(); }
    const over = gesture === 'orbit' || gesture === 'two' ? 3 : play.pressed ? 2 : play.idle || !play.over() ? 0 : 1;
    if (canvas.dataset.over !== String(over)) canvas.dataset.over = over;
  }
  function pause() {
    running = false;
    cancelAnimationFrame(loop);
    if (play.pressed) play.release();
  }
  function resume() {
    if (running) return;
    running = true;
    if (item) {glyph.now=null;tell();}
    fit();
    loop = requestAnimationFrame(t => { last = t - 16; frame(t); });
  }

  return {
    canvas, show, setMode, toggle, pause, resume,
    setTilt(degrees) { commandLiquid(degrees); },
    spray() { commandLiquid(item?.liquid?.targetDeg ?? 0, true); },
    slosh() {
      if (!item?.liquid?.shape.sealed || !running) return;
      commandLiquid(30);
      item.liquid.sloshTime = 0;
      tell();
    },
    /** Stands the object back where it began, with an empty hand and the first view. */
    reset() { if (!item) return; resting = null; play.use(item); stage.use(item.spec); attend(false); calm = 0; tell(); },
    view() { stage.reset(); calm = 0; },
    cancel() { turn++; },
    get inside() { return { studio, play, stage, item, key, calm }; },
  };
}
