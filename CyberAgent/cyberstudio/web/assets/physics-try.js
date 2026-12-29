// Top-level only. Environment scopes IDs, events, timers and URL changes to one trial.
window.startPhysicsTrial = function (visit) {
const {document,location,history,Flow,addEventListener,requestAnimationFrame,setTimeout,ResizeObserver,scrollBy}=visit;
const PinchUI=window.makeTrialUI(visit);
const CodexJourney=window.makeTrialJourney(visit);
PinchUI.mount('try');
const { el } = Flow;
const $ = id => document.getElementById(id);
// The static copy has no simulation behind it: it replays the rollouts that were made with the level.
const STATIC = !!document.documentElement.dataset.static;
const CALM = matchMedia('(prefers-reduced-motion: reduce)').matches;
const COLOR = { idle: 0xf3f2ec, pass: 0x3fe58c, fail: 0xff6b5e, other: 0xf0c35a };
const KEEP = 'cyberstudio.try', LITE = 'cyberstudio.lite', BOUND = 'cyberstudio.tasks';
let L = null, C = null, run = null, rep = null, source = 'recorded', twin = null, slots = null, scene = null, view = null, ring = null;
let s = 0, W = 1, playing = false, last = 0, shown = 0, circle = 0, official = 0, touched = false, drag = false, act = 'run';
// `before` is the run that was on show before this one, when its verdict was on the page. `step` is the one next step on offer.
let openTool = null, before = null, comparing = false, stills = null, pictures = false;
let lite = false, liteWhy = '', drawn = 0, spent = 0, odd = 0;
// A link someone sent holds a state that stays theirs (`origin`). The last visit kept in this browser is `resumed`.
let relay = false, origin = null, resumed = null, stale = null, choices = 0, taken = false, led = 'auto', later = 0;
const docs = new Map(), loaded = new Map(), seen = new Set(), log = [];
// Grips this machine found or kept. They are simulated here and are not part of the recorded pair.
const finds = [];
let back = null;
const all = () => [...C.runs, ...finds];
const nameOf = r => r.found ? ExperimentLabels.title(L.runs.find(l=>l.run===r.id)) : r.id==='reference'?'Copied motion':'Tuned grip';
const live = () => !STATIC && !!L?.physics_available && !C?.gridOnly;
const key = () => run.id + ':' + source;
const revealed = () => seen.has(key());
const watched = r => seen.has(r.id + ':recorded') || seen.has(r.id + ':computed');
const other = () => !C.pair ? null : run.found ? (back && !back.found ? back : C.runs[0]) : C.runs[(C.runs.indexOf(run) + 1) % C.runs.length];
// A piece that rolls off the table keeps falling: past a metre the distance is said in metres.
const far = (mm, digits) => Math.abs(mm) >= 1000 ? (mm / 1000).toFixed(1) + ' m' : (digits == null ? mm : mm.toFixed(digits)) + ' mm';
// A recording keeps one decimal. A distance next to the circle is said with as many decimals as it takes to show
// which side of the line it is on.
const tight = mm => far(mm, mm === circle ? 1 : [1, 2].find(n => Number(mm.toFixed(n)) !== circle) || 3);
// What this machine measured at full precision, by run: by a task that solved this cell, or by the one simulation
// that is asked for when a recorded number reads exactly on the line of the circle. An entry without a number is
// a question that has not been answered yet.
const exact = new Map();
const onLine = () => !!rep && rep.cell.final_xy_mm === circle;
const settling = () => onLine() && exact.has(run.id) && exact.get(run.id).final_xy_mm == null && !exact.get(run.id).failed;
function sharp(id, doc) {
  const p = exact.get(id);
  if (p && p.final_xy_mm != null && doc && doc.cell && doc.cell.final_xy_mm !== p.final_xy_mm && Math.abs(doc.cell.final_xy_mm - p.final_xy_mm) <= 0.15) {
    p.was = doc.cell.final_xy_mm;
    Object.assign(doc.cell, { final_xy_mm: p.final_xy_mm, final_speed_mm_s: p.final_speed_mm_s });
  }
  return doc;
}
function know(id, p) { exact.set(id, p); sharp(id, loaded.get(id)); if (run && run.id === id) sharp(id, rep); }
// A task that solved this cell measured the grip it started from and the grip it found at full precision.
function learn() {
  if (!T || T.mode !== 'cell' || T.challenge !== C.id) return;
  for (const [id, v] of [[T.start.run, T.baseline], [T.best && T.best.run, T.best]])
    if (id && v && v.trial && (exact.get(id) || {}).final_xy_mm == null) know(id, { final_xy_mm: v.cell.final_xy_mm, final_speed_mm_s: v.cell.final_speed_mm_s, by: 'task' });
}
// A rounded number on the line decides nothing. Where this copy can simulate, the end is measured once more.
function settle() {
  const id = run.id;
  if (!live() || !onLine() || exact.has(id)) return;
  exact.set(id, {});render();
  ask(`/api/play/exact?c=${C.ref}&run=${encodeURIComponent(id)}`).then(p => know(id, { final_xy_mm: p.final_xy_mm, final_speed_mm_s: p.final_speed_mm_s, by: 'asked' }), () => exact.set(id, { failed: true }))
    .then(() => {
      if (!run || run.id !== id) return;
      const tail = log[log.length - 1];
      if (tail && tail.ok != null && revealed()) tail.ok = Challenge.judge(rep.cell, C.success, circle).ok;
      paint(); render(); keep();
    });
}
const signed = v => (v > 0 ? '+' : v < 0 ? '\u2212' : '') + Math.abs(v);
const under = mm => mm === official ? `the ${official} mm circle of the level` : `a ${mm} mm circle`;
// A browser may refuse storage. Then nothing is kept, and the page works as on a first visit.
const store = { get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }, set(k, v) { try { v == null ? localStorage.removeItem(k) : localStorage.setItem(k, v); } catch (e) {} } };

async function ask(url) {
  const res = await fetch(url), out = await res.json().catch(() => null);
  if (!res.ok || !out || out.error) throw new Error(out && out.error || url + ' · HTTP ' + res.status);
  return out;
}
// A rollout that did not arrive is asked for again the next time, not remembered as missing.
const recorded = r => docs.get(r.id) || docs.set(r.id, ask(r.replay).then(doc => (loaded.set(r.id, doc), doc), e => { docs.delete(r.id); throw e; })).get(r.id);

/* ---------- the scene of the Play screen, with a circle on the table ---------- */
async function prepare() {
  const head = await Flow.json('/assets/scribe/scribe-twin.json'), src = await (await fetch('/assets/scribe/' + head.bin)).arrayBuffer();
  const n = L.steps + L.settle_steps, nb = head.robot.bodies.length, ns = head.robot.sites.length, size = shape => shape.reduce((a, b) => a * b, 1);
  const at = {}; let offset = Math.ceil(src.byteLength / 4) * 4;
  for (const [k, shape] of Object.entries({ focus: [n, 3], reference: [n, 7], pose: [n, nb, 7], object: [n, 7], contact_point: [n, ns, 3], contact_force: [n, ns, 3] })) { at[k] = { offset, type: '<f4', shape }; offset += 4 * size(shape); }
  const buf = new ArrayBuffer(offset); new Uint8Array(buf).set(new Uint8Array(src));
  Object.assign(head, { steps: n, step_s: L.step_s, focus: at.focus });
  head.object.reference = at.reference;
  head.robot.runs = { model: { pose: at.pose, object: at.object, contact_point: at.contact_point, contact_force: at.contact_force } };
  slots = Object.fromEntries(Object.entries(at).map(([k, d]) => [k, new Float32Array(buf, d.offset, size(d.shape))]));
  scene = { head, buf };
}
// The camera stays where it is for the whole run, so that two grips are seen from the same place.
const page = { get s() { return s; }, run: 'model', rows: null, peak: 8, hot: -1, setHot() {}, still: true, get lite() { return lite; } };

// The circle lies where the recording sets the piece down. It is drawn on the table; the check measures the centre of the piece.
function dress() {
  view = twin.views[0];
  const o = (rep.steps - 1) * 7, flat = opacity => new THREE.MeshBasicMaterial({ color: CyberStage.lin(COLOR.idle), transparent: true, opacity, depthWrite: false, side: THREE.DoubleSide });
  const g = new THREE.Group(); g.position.set(rep.reference[o], rep.reference[o + 1], .0009);
  const part = opacity => new THREE.Mesh(new THREE.BufferGeometry(), flat(opacity));
  const edge = part(1), fill = part(.13), was = part(.4), dot = new THREE.Mesh(new THREE.CircleGeometry(.0015, 24), flat(.95));
  const drop = new THREE.Mesh(new THREE.CircleGeometry(.0024, 24), flat(.95));
  const tie = new THREE.Line(new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(), new THREE.Vector3()]), new THREE.LineBasicMaterial({ color: CyberStage.lin(COLOR.idle), transparent: true, opacity: .8 }));
  g.add(fill, was, edge, dot);
  view.world.add(CyberStage.decor(g), CyberStage.decor(drop), CyberStage.decor(tie));
  ring = { g, edge, fill, was, dot, drop, tie, x: g.position.x, y: g.position.y, r: 0, goal: 0 };
  // A narrow window keeps the width of the picture: the hand and the circle stay in it.
  const host = $('s-dex'), wide = 1.15, half = Math.tan(13.5 * Math.PI / 180);
  new ResizeObserver(() => {
    const aspect = (host.clientWidth || 320) / (host.clientHeight || 240);
    view.cam.fov = aspect < wide ? Math.min(58, 2 * Math.atan(half * wide / aspect) * 180 / Math.PI) : 27;
    view.cam.updateProjectionMatrix(); twin.invalidate();
  }).observe(host);
  if (matchMedia('(pointer: coarse)').matches) { view.controls.enabled = false; view.renderer.domElement.style.touchAction = 'pan-y'; }   // a finger on the picture scrolls the page
  view.controls.enableZoom = false;
  // One place to look from: aimed between where the piece starts and where the circle is, far enough back for both.
  const t = view.controls.target, here = twin.lookAt(0), there = twin.lookAt(rep.steps - 1), away = view.cam.position.clone().sub(t).multiplyScalar(1.3);
  t.copy(here).lerp(there, .5); t.y = Math.min(here.y, there.y) - .012;
  view.cam.position.copy(t).add(away); view.controls.update();
  twin.ghost.material.visible = false;
}
// The outline is the piece under the other grip, at the same moment. Without a comparison it is not drawn: the
// outline of where the recording has the piece ends in the middle of the circle and would read as a second circle.
function outline() {
  const o = comparing && other() ? loaded.get(other().id) : null, chip = $('ghost-chip');
  chip.hidden = !(o && twin);
  if (o) chip.textContent = `OUTLINE · THE PIECE UNDER ${nameOf(other()).toUpperCase()} · SAME CLOCK`;
  if (!twin || !slots) return;
  slots.reference.set(o ? o.object : rep.reference);
  Object.assign(twin.ghost.material, { visible: !!o, opacity: .9 }); twin.ghost.material.color.copy(CyberStage.lin(COLOR.other));
  twin.invalidate();
}
function shape(r) {
  const R = official / 1000;
  for (const m of [ring.edge, ring.fill, ring.was]) m.geometry.dispose();
  ring.edge.geometry = new THREE.RingGeometry(Math.max(0, r - .0016), r + .0016, 128);
  ring.fill.geometry = new THREE.CircleGeometry(r, 96);
  ring.was.geometry = new THREE.RingGeometry(R - .0007, R + .0007, 128);
  ring.was.visible = Math.abs(r - R) > .0004;
  ring.r = r;
}
// Where the centre of the piece is over the table now, and at the end the line from there to the centre of the circle.
function mark() {
  if (!ring || !rep) return;
  const k = Math.min(rep.steps - 1, Math.max(0, Math.round(s / rep.step_s))), x = rep.object[k * 7], y = rep.object[k * 7 + 1];
  ring.drop.position.set(x, y, .0012);
  const p = ring.tie.geometry.attributes.position;
  p.setXYZ(0, ring.x, ring.y, .0011); p.setXYZ(1, x, y, .0011); p.needsUpdate = true;
  ring.tie.visible = revealed() && s >= W - .03;
}
function paint() {
  if (!ring || !rep) return;
  const v = revealed() ? Challenge.judge(rep.cell, C.success, circle) : null, color = CyberStage.lin(!v ? COLOR.idle : v.placed ? COLOR.pass : COLOR.fail);
  for (const m of [ring.edge, ring.fill, ring.dot, ring.drop, ring.tie]) m.material.color.copy(color);
  ring.edge.material.color.multiplyScalar(v ? 2 : 1.3);
  ring.goal = circle / 1000;
  if (CALM || !ring.r) shape(ring.goal);
  const tag = $('ring-label'), sent = relay && !touched && circle === origin.circle && circle !== official;
  tag.textContent = (circle === official ? 'target circle · ' : sent ? 'circle of the link · ' : 'your circle · ') + circle + ' mm';
  tag.dataset.tone = !v ? '' : v.placed ? 'pass' : 'fail';
  mark(); twin.invalidate();
}
const at3 = new THREE.Vector3(), to3 = new THREE.Vector3();
function label() {
  const tag = $('ring-label'), host = $('s-dex');
  if (!ring) { tag.hidden = true; return; }
  view.world.updateMatrixWorld();
  view.world.localToWorld(at3.set(ring.x, ring.y, 0));
  to3.copy(view.cam.position).sub(at3); to3.y = 0; to3.normalize();
  at3.addScaledVector(to3, ring.r + .003).project(view.cam);
  const x = (at3.x * .5 + .5) * host.clientWidth, y = (-at3.y * .5 + .5) * host.clientHeight;
  tag.hidden = at3.z > 1 || x < 0 || x > host.clientWidth || y < 40 || y > host.clientHeight - 90;
  // Near an edge of the picture the label stays whole and is no longer centred under the circle.
  const half = tag.offsetWidth / 2 + 8, mid = Math.min(host.clientWidth - half, Math.max(half, x));
  tag.style.transform = `translate(${mid.toFixed(1)}px, ${y.toFixed(1)}px) translate(-50%, 7px)`;
}
// A browser that cannot draw in 3D gets pictures of the same recorded run, when the copy has them for this version.
function still() {
  if(!pictures&&!twin&&rep)PinchUI.projection(rep,s,circle);
  if($('pose-preview'))$('pose-preview').hidden=!!(pictures||twin);
  if (!pictures) return;
  const set = stills.runs[run.id], img = $('still');
  let i = 0; while (i + 1 < set.times.length && set.times[i + 1] <= s + 1e-6) i++;
  if (img.dataset.i !== run.id + i) { img.src = set.files[i]; img.dataset.i = run.id + i; }
}

/* ---------- one rollout on show ---------- */
function put(doc) {
  rep = doc; W = doc.steps * doc.step_s;
  let note = '';
  if (slots && Object.keys(slots).every(k => doc[k].length === slots[k].length)) {
    for (const k in slots) slots[k].set(doc[k]);
    if (!twin) try { twin = HandTwin(scene.head, scene.buf, { robot: $('s-dex') }, page); dress(); } catch (e) { console.warn('3D is not available:', e); twin = null; slots = null; }
  } else slots = null;
  pictures = !twin && source === 'recorded' && !!(stills && stills.runs[run.id]);
  if (!twin && !pictures) PinchUI.projection(doc,0,circle);
  $('still').hidden = !pictures;
  if (pictures) { $('still').alt = `Pictures of the recorded run: ${run.label.toLowerCase()}`; for (const f of stills.runs[run.id].files) new Image().src = f; }
  $('notice').hidden = !note; $('notice').textContent = note;
  document.body.dataset.twin = twin ? '3d' : pictures ? 'pictures' : 'none';
  learn(); sharp(run.id, doc);
  outline(); phases();
}
function entry(e) { log.push(e); }
// What an event says about the page: which challenge, which run, which circle. Nothing else leaves the page.
const told = more => ({ challenge: C.id, version: C.version, run: run.id, circle_mm: circle, source: pictures ? 'pictures' : source, relay, ...more });
function chose(kind) {
  carried = false;
  Events.send(choices++ ? 'retry' : 'first_choice', told({ after: kind }));
  if (relay && !taken) { taken = true; Events.send('relay_change', told({ after: kind })); }
}
// On a narrow screen the picture and the verdict lie under each other. When the hand moves the picture is brought
// into view, and when the verdict comes the page moves just far enough for it to stand whole above the main button.
const NARROW = matchMedia('(max-width: 980px)');
function bring(what) {
  if (!NARROW.matches || !visit.active || !what) return;
  const stage = $('stage').getBoundingClientRect(), v = $('verdict').getBoundingClientRect(), bar = $('another').offsetHeight + 26, behavior = CALM ? 'auto' : 'smooth';
  if (what === 'stage') { if (stage.top < 0 || stage.bottom > innerHeight) scrollBy({ top: stage.top - 8, behavior }); }
  else if (stage.bottom > 80 && v.bottom > innerHeight - bar) scrollBy({ top: Math.min(v.bottom - (innerHeight - bar), v.top - 8), behavior });
}
function reveal() {
  if (!rep || revealed()) return;
  seen.add(key());
  const ok = Challenge.judge(rep.cell, C.success, circle).ok, open = [...log].reverse().find(e => e.kind !== 'standard' && e.ok == null);
  if (open) open.ok = ok;

  Events.send('result_viewed', told({ after: led, verdict: ok ? 'pass' : 'fail' }));
  paint(); render(); keep();
  // Completing a replay must never pull the page away from its current scroll position.
}
function finish() { seek(W);setPlaying(false);reveal(); }
// `opts.first` is the run the page opens with, `opts.instant` shows its end at once (a visit that goes on), and
// `opts.quiet` is a change the visitor did not choose: going back to what a link held.
async function choose(next, opts = {}) {
  const mine = ++shown, main = $('another');
  main.disabled = true; $('trial-run').disabled = true; setPlaying(false);
  let doc = null;
  try { doc = await recorded(next); } catch (e) { if (mine === shown) missing(next, opts, e); }
  if(mine !== shown)return;
  main.disabled=false;$('trial-run').disabled=false;
  if(!doc){if(run)$('trial-run').value=run.id;return;}
  // The same grip chosen again is not its own last grip: what was on show before it stays what it is compared with.
  if (run !== next || opts.first) before = !opts.first && rep && revealed() ? { id: run.id, cell: rep.cell } : null;
  if (run && run !== next) back = run;
  run = next; source = next.found || next.computed ? 'computed' : 'recorded'; act = 'run'; led = opts.instant ? 'resume' : opts.first ? (relay ? 'link' : 'auto') : 'grip';
  put(doc);
  if (!opts.first || !log.length) entry({ kind: 'run', title: next.found || next.computed ? 'Loaded simulation' : 'Loaded replay', text: next.found || next.computed ? `${next.label}, simulated on this machine` : `Grip ${C.runs.indexOf(next) + 1} of ${C.runs.length}, recorded: ${next.label.toLowerCase()}`, ok: seen.has(key()) ? Challenge.judge(doc.cell, C.success, circle).ok : null });
  if (!opts.first && !opts.quiet) chose('grip');
  sync(); seek(0); paint(); render();
  if (!opts.first && !opts.quiet && !document.hidden) bring('stage');
  if (CALM || opts.instant) finish(); else setPlaying(true);
}
// A recording that does not arrive is no result: the page says so and offers to ask again.
function missing(next, opts, e) {
  const say = Challenge.next({ loaded: false });
  $('notice').hidden = false;
  $('notice').replaceChildren(`The recorded run did not arrive (${String(e.message || e).slice(0, 120)}). ${say.say} `, el('button', { type: 'button', id: 'retry', text: 'Ask for it again', onclick: () => choose(next, opts) }));
  document.body.dataset.outcome = say.id;
}
// The same policy, the same cell, simulated now by the machine that runs this Studio.
async function again() {
  const mine = ++shown, note = $('again-note'), was = await recorded(run);
  $('again').disabled = true; note.dataset.state = ''; note.textContent = 'Simulating on this machine …';
  try {
    const t0 = performance.now(), doc = await ask(`/api/play/replay?run=${encodeURIComponent(run.id)}&rung=${C.condition.rung}&start=${C.condition.start}`), ms = performance.now() - t0;
    if (mine !== shown) { $('again').disabled = false; return; }
    const names = { lift_mm: 'lift', error_max_mm: 'off the path', turn_max_deg: 'turn', final_xy_mm: 'from the centre', final_speed_mm_s: 'speed at the end' };
    sharp(run.id, doc);
    const diff = Object.keys(names).filter(k => was.cell[k] !== doc.cell[k]).map(k => `${names[k]} ${was.cell[k]} → ${doc.cell[k]}`);
    source = 'computed'; act = 'run'; led = 'auto'; before = null; seen.delete(key());
    put(doc);
    entry({ kind: 'computed', title: 'Ran locally', text: `${nameOf(run)}, simulated on this machine just now`, ok: null });
    note.textContent = `Simulated here just now, answered in ${ms.toFixed(0)} ms. ` + (diff.length ? 'It differs from the recorded run: ' + diff.join(', ') + '.' : 'Every measured number is the same as in the recorded run.');
    note.dataset.same = diff.length ? '0' : '1';
    seek(0); paint(); render();
    if (CALM) finish(); else setPlaying(true);
  } catch (e) { note.textContent = String(e.message || e); note.dataset.state = 'error'; }
  $('again').disabled = false;
}
function setCircle(mm, quiet) {
  const a = C.adjustable[0], next = Math.min(a.max, Math.max(a.min, Math.round(mm)));
  if (!revealed() || next === circle) { render(); return; }
  const from = circle, tail = log[log.length - 1];
  circle = next; touched = true; act = 'standard';
  // The card follows the circle on the page. A trial of another goal steps aside, and stays in the list under the card.
  if (pin && T && T.id === pin && T.goal.circle_mm !== circle) pin = null;
  if (live()) askSoon();

  const ok = Challenge.judge(rep.cell, C.success, circle).ok;
  if (tail && tail.kind === 'standard') { tail.to = next; tail.ok = ok; if (tail.from === next) log.pop(); }
  else entry({ kind: 'standard', title: 'Target changed', from, to: next, ok });
  // A slider passes through many values: the change is counted once, when it has come to rest.
  clearTimeout(later);
  if (!quiet) later = setTimeout(() => { chose('standard'); Events.send('result_viewed', told({ after: 'standard', verdict: Challenge.judge(rep.cell, C.success, circle).ok ? 'pass' : 'fail' })); }, 600);
  sync(); paint(); render();
}
// The address always says what is on show, so a refresh opens the same thing.
function sync() {
  history.replaceState(null, '', C.links.try + `&run=${encodeURIComponent(run.id)}` + (document.body.dataset.tool&&document.body.dataset.tool!=='practice'?'&tool='+document.body.dataset.tool:'')  + (circle !== official ? `&circle=${circle}` : '')
    + (pin ? `&task=${pin}` : '') + (relay ? `&from=link&sent=${encodeURIComponent(origin.run)}~${origin.circle}` : ''));
  if(run.found){
    const raw=new URL(location.href);
    const current=L.runs.find(row=>row.run===run.id);
    history.replaceState(history.state,'',raw.pathname+'?'+ExperimentLabels.locate(raw.searchParams,current));
  }
  keep();
}
function keep() {
  if (!run || C.gridOnly) return;
  store.set(KEEP, JSON.stringify({ c: C.ref, run: run.id, circle, known: revealed(), ok: revealed() ? Challenge.judge(rep.cell, C.success, circle).ok : null }));
}

/* ---------- where a run fails, and two runs side by side ---------- */
// What was measured in one rollout, next to what it is held against, under the circle in force.
function measured(doc) {
  const c = doc.cell, ck = C.success, v = Challenge.judge(c, ck, circle);
  const need = Math.max(...doc.object_z_mm.reference) * ck.lifted.lift_min_fraction, lim = ck.carried.error_max_m * 1000, rest = ck.placed.final_speed_max_m_s * 1000;
  // A piece can stay with the hand and still fail the second check, and end in place and still fail the third.
  const turned = c.error_max_mm <= lim && c.turn_max_deg > ck.carried.turn_max_deg, moving = c.final_speed_mm_s > rest && c.final_xy_mm <= circle;
  return { c, v, need, lim, rest, turned, moving, rows: [
    ['Lift', v.lifted, `rose ${c.lift_mm} mm`, `needs ${need.toFixed(0)} mm`, ck.lifted.what],
    ['Carry', v.carried, turned ? `turned ${c.turn_max_deg.toFixed(0)}°` : `${far(c.error_max_mm, 1)} off`, turned ? `limit ${ck.carried.turn_max_deg}°` : `limit ${lim} mm`, ck.carried.what],
    ['Place', v.placed, moving ? `${c.final_speed_mm_s.toFixed(0)} mm/s` : `${tight(c.final_xy_mm)} off`, moving ? `limit ${rest} mm/s` : `circle ${circle} mm`, ck.placed.what]] };
}
// The explanation comes with the run, and is the one the chat, an agent and the command line give: for each check
// the step at which the run first breaks it, what was measured, what may be behind it (a guess, and marked as
// one), and what a rollout does not hold. The page picks the first check that fails under its own circle.
const explained = () => (rep && rep.explain) || (run && run.explain) || null;
function where() {
  const m = measured(rep), E = explained();
  if (m.v.ok || !E) return null;
  const check = !m.v.lifted ? 'lifted' : !m.v.carried ? 'carried' : 'placed', part = E.by_check[check], at = part.moment, p = exact.get(run.id);
  // The sentence came with the rounded number. Where the end was measured exactly, it says that number.
  const text = check === 'placed' && p && p.was != null ? at.say.replace(`lies ${p.was} mm`, `lies ${tight(m.c.final_xy_mm)}`) : at.say;
  return { check, step: at.step == null ? null : Math.min(at.step, rep.steps - 1), text, located: at.located, causes: part.causes };
}
// Stand on one step of the run on show.
function locate(k) { setPlaying(false); seek(k * rep.step_s); document.body.dataset.located = String(k); bring('stage'); }
function versus() {
  const box = $('versus'), table = $('versus-table'), btn = $('compare');
  box.hidden = !C.pair;
  if (!C.pair) return;
  const side = run.found ? [...C.runs, run] : C.runs, ready = side.every(r => watched(r) && (r === run || loaded.has(r.id)));
  if (!ready) comparing = false;
  btn.disabled = !ready; btn.textContent = comparing ? 'Stop comparing' : 'Compare results'; btn.setAttribute('aria-pressed', String(comparing));
  $('compare-note').textContent = !ready ? 'Finish both replays to compare.' : comparing ? 'The outline follows the other grip.' : 'Same conditions, different grips.';
  table.hidden = !comparing;
  if (comparing) {
    const cols = side.map(r => measured(r === run ? rep : loaded.get(r.id)));
    table.replaceChildren(el('tr', {}, [el('th', { text: 'Check' }), ...side.map(r => el('th', { class: r === run ? 'on' : '', text: nameOf(r) + (r === run ? ' · on show' : '') }))]),
      ...[0, 1, 2].map(i => el('tr', {}, [el('td', {}, [cols[0].rows[i][0]]), ...cols.map(m => el('td', { class: m.rows[i][1] ? '' : 'bad' }, [m.rows[i][2], el('small', { text: m.rows[i][3] })]))])),
      el('tr', { id: 'versus-verdict' }, [el('td', {}, ['Verdict', el('small', { text: circle === official ? 'official circle' : 'your circle' })]), ...cols.map(m => el('td', { class: m.v.ok ? '' : 'bad', text: m.v.ok ? 'PASS' : 'FAIL' }))]));
  }
  document.body.dataset.compare = comparing ? '1' : '0';
}

/* ---------- a link to hand on, and the state a link or the last visit brought ---------- */
// A link is only handed out for a place another person can open. The local app asks the public copy whether it
// holds this version of the challenge; when it does not, the link is said to open on this machine only.
async function linkFor() {
  const tail = `?c=${C.ref}&run=${encodeURIComponent(run.id)}` + (circle !== official ? `&circle=${circle}` : '') + '&from=link';
  if(C.gridOnly||run.computed)return {url:location.href,where:'machine'};
  if (STATIC) return { url: location.origin + location.pathname + tail, where: 'copy' };
  if (run.found) return { url: location.origin + location.pathname + tail, where: 'found' };
  try {
    const doc = await (await fetch(C.links.public_list, { cache: 'no-store', signal: AbortSignal.timeout(2500) })).json();
    if (doc.level_sha256 === C.level_sha256 && doc.challenges.some(c => c.id === C.id && c.runs.some(r => r.id === run.id))) return { url: C.links.public.split('?')[0] + tail, where: 'public' };
  } catch (e) {}
  return { url: location.origin + location.pathname + tail, where: 'machine' };
}
async function copy() {
  const btn = $('copy'), note = $('copy-note'), code = $('link');
  btn.disabled = true; if (!STATIC) note.textContent = 'Asking the public copy whether it holds this challenge …';
  const made = await linkFor();
  btn.disabled = false;
  code.hidden = false; code.textContent = made.url;
  let ok = false;
  try { await navigator.clipboard.writeText(made.url); ok = true; } catch (e) {}
  if (!ok) { const range = document.createRange(); range.selectNodeContents(code); const sel = getSelection(); sel.removeAllRanges(); sel.addRange(range); code.focus(); }
  note.textContent = (ok ? 'Copied. ' : 'Copying was not allowed here. The link is selected: copy it by hand. ')
    + (made.where === 'found' ? 'Local run. Share the package to move it to another machine.'
      : made.where === 'machine' ? 'This link opens on this machine.'
      : (made.where === 'public' ? 'It opens the public copy of this screen, which holds the same recorded runs. ' : '') + 'It opens in any browser with nothing to install, on this grip and this circle.');
  Object.assign(note.dataset, { copied: ok ? '1' : '0', where: made.where });
  Events.send('share', told());
}
function toSent() {
  const sent = all().find(r => r.id === origin.run);
  clearTimeout(later); circle = origin.circle; touched = false;
  if (sent !== run) choose(sent, { quiet: true }); else { act = 'run'; sync(); paint(); render(); }
}
// Keep stable identifiers available for the CLI and support without making them task names.
function trialReferences(id, fields, label='Technical details') {
  return el('details',{id,class:'support'},[el('summary',{text:label}),ExperimentLabels.detail(fields)]);
}
function taskReferences(t, id) {
  return trialReferences(id, [
    ['Task ID', t.id], ['Challenge reference', t.challenge], ['Starting run', t.start?.run],
    ['Saved run', t.best?.run], ['Created (UTC)', t.created_utc]
  ], 'Task details');
}
function banner() {
  const box = $('relay'), say = (lead, text, btns, fine) => box.replaceChildren(...[el('p', {}, [el('b', { text: lead + ' ' }), text]), btns && el('div', { class: 'btns' }, btns), fine && el('p', { class: 'fine', text: fine })].filter(Boolean));
  box.hidden = !(relay || resumed || stale);
  box.dataset.kind = relay ? 'link' : resumed ? 'resume' : stale ? 'stale' : '';
  if (relay) {
    const same = run.id === origin.run && circle === origin.circle, sent = all().find(r => r.id === origin.run);
    box.dataset.same = same ? '1' : '0';
    if (same) say('Sent to you.', `The link holds ${sent.label.toLowerCase()}, under ${under(origin.circle)}. Change the grip or the circle: what you change is yours, and the link stays as it is.`);
    else say('Yours now.', 'This differs from what you were sent. The link you were sent still opens what it held.', [el('button', { type: 'button', id: 'to-sent', text: 'Back to what was sent', onclick: toSent })]);
  } else if (resumed) {
    const r = all().find(x => x.id === resumed.run) || run;
    say('Last time in this browser.', `${r.label}, under ${under(resumed.circle)}` + (resumed.known ? `: ${resumed.ok ? 'PASS' : 'FAIL'}.` : ', not watched to the end.'),
      [el('button', { type: 'button', class: 'primary', id: 'go-on', text: 'Continue', onclick: () => { Events.send('resume', told()); resumed = null; banner(); } }),
        el('button', { type: 'button', id: 'start-over', text: 'Start over', onclick: () => { Events.send('restart', told()); store.set(KEEP, null); location.replace(location.pathname); } })],
      'Kept in this browser only, not in an account, and not on your other devices. To go on with it somewhere else, copy the link below and open it there.');
  } else if (stale) {
    say('The challenge has changed.', 'Your previous run used an older version. Start a new trial with the current conditions.',
      [el('button', { type: 'button', id: 'stale-ok', text: 'OK', onclick: () => { stale = null; banner(); } })]);
    box.append(trialReferences('previous-versions', [
      ['Previous challenge',stale.c], ['Previous run',stale.run], ['Current version',C.version]
    ]));
  }
}

/* ---------- a task that tries on its own, inside a budget you allow ---------- */
// The task runs in the program behind this page, not in the page. The page asks how far it is, so a refresh or
// a second tab finds the same task, and a task an AI app started over MCP shows up here as well.
const STATE = { running: ['RUNNING', 'calc'], completed: ['DONE', 'real'], no_improvement: ['NO IMPROVEMENT', 'sim'], stopped: ['STOPPED', 'sim'], error: ['DID NOT FINISH', 'fail'] };
const PHASE = { baseline: 'measuring the version it starts from', measure: 'measuring this cell at full precision', search: 'trying candidates', confirm: 'measuring the best candidate again',
  recheck: 'checking the best one again on the whole grid', done: 'done', connecting: 'starting a session of your AI app for this task', awaiting_decision: 'waiting for its decision on the next round' };
const EVID = { verified_simulation: 'measured twice in simulation, and the two measurements agree', unverified: 'measured once in simulation, not confirmed by a second measurement',
  inconclusive: 'measured twice in simulation, and the two measurements disagree' };
const mm2 = t => t ? (t.final_xy_m * 1000).toFixed(2) + ' mm' : 'not measured';
let T = null, held = null, elsewhere = null, plan = null, budget = 0, grantKey = '', fresh = false, wait = 0, said = '', lostOpen = false, past = [], askWait = 0;
// What a search climbs: `cell` is this cell under the circle on the page, `grid` is the whole level. The page
// opens on the first, because the page is about this one challenge.
let mode = 'cell', starting = false, planWait = 0, planFailed = '', planAsked = '', handSig = '', carried = false;
// The AI app of this machine that can decide the rounds of a task, with what this browser was allowed. Read from
// the program behind the page, never on the static copy; reading it asks no model anything.
let AG = null, agAsked = false, consent = false, agKind = 'once', agBusy = false;
// A task starts from the grip on show. The grip that is kept is one of the grips to watch: on show, it is the start.
const startRun = () => run?.id || null;
// One line that stays on the card before, while and after a task: the circle, the circle of the level, the grip.
const gripOf = id => { const r = id && all().find(x => x.id === id); return r ? nameOf(r) : id === 'reference' ? 'Reference' : id ? 'Saved policy' : 'the kept version'; };
const targetLine = (mm, id) => el('p', { class: 'fine', id: 'agent-target', text: (mm === official ? `Target ${official} mm, the circle of the level` : `Your target ${mm} mm · Official ${official} mm`) + ` · ${gripOf(id)}` });
const planKey = () => [circle, mode, startRun() || ''].join('|');
const goalSay = mm => mm === official ? `the ${official} mm circle of the level` : `your ${mm} mm circle`;
// A link from a chat or an agent names one task (`task=`). The card stays on that trial until a new one is started.
let pin = null;
const mine = new Set();
// A task this browser started is remembered by its challenge and its circle. The page that is opened again finds
// that task, and not a later one that had another goal.
const marks = () => { try { const m = JSON.parse(store.get(BOUND) || '{}'); return m && typeof m === 'object' ? m : {}; } catch (e) { return {}; } };
function bound(mm, id) {
  const m = marks(), k = `${C.ref}|${mm}`;
  delete m[k];
  if (id) m[k] = id;
  for (const old of Object.keys(m).slice(0, -40)) delete m[old];
  store.set(BOUND, JSON.stringify(m));
}
const askSoon = () => { clearTimeout(askWait); askWait = setTimeout(agentAsk, 200); };
const rnd = () => [...crypto.getRandomValues(new Uint8Array(6))].map(b => b.toString(16).padStart(2, '0')).join('');
async function post(url, body, more) {
  const res = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json', ...(more || {}) }, body: JSON.stringify(body) }), out = await res.json().catch(() => null);
  if (!res.ok || !out || out.error) { const e = new Error(out && out.error || url + ' · HTTP ' + res.status); e.busy = out && out.busy; e.code = out && out.code; throw e; }
  return out;
}
// The version a task found, and the version that is kept, can be watched like a recorded grip.
function adopt(id, label, replay, task) {
  if (!id || all().some(r => r.id === id) || !/^[0-9a-f]{12}$/.test(id)) return;
  finds.push({ id, label, replay: replay || `/api/play/replay?run=${id}&rung=${C.condition.rung}&start=${C.condition.start}`, found: true, task: task || null });
}
async function agentAsk() {
  clearTimeout(wait); clearTimeout(askWait);
  if (!live()) return agentDraw();
  const at = circle;
  try {
    let doc = null;
    const byId = id => ask(`/api/play/task?c=${C.ref}&id=${id}&circle_mm=${at}`).catch(() => null);
    // A trial of another challenge, or one this machine does not hold, is not shown in place of this one.
    const gone = d => !d || !d.task || d.task.challenge !== C.id, outrun = d => d.running && d.running.challenge === C.id && d.running.id !== d.task.id;
    if (pin) {
      doc = await byId(pin);
      if (gone(doc) || outrun(doc)) { pin = null; doc = null; }
    }
    const own = !doc && marks()[`${C.ref}|${at}`];
    if (own) {
      doc = await byId(own);
      if (gone(doc) || doc.task.goal.circle_mm !== at) { bound(at, null); doc = null; }
      else if (outrun(doc)) doc = null;
    }
    if (!doc) doc = await ask(`/api/play/task?c=${C.ref}&circle_mm=${at}`);
    // An answer for a circle the page no longer shows is dropped, and the task of the circle on the page is asked for.
    if (at !== circle) return askSoon();
    const was = T;
    T = doc.task; held = doc.kept; past = doc.others || []; elsewhere = doc.running && doc.running.challenge !== C.id ? doc.running : null;
    if (T && T.best) adopt(T.best.run, 'The grip the search found', T.best.replay, T.id);
    if (held) adopt(held.run, 'The grip you kept');
    if (T && T.state === 'running') mine.add(T.id);
    // A result is counted once, by the page that saw the task run.
    else if (T && mine.delete(T.id)) { if (T.state === 'stopped') Events.send('task_stop', told({ exit: T.exit })); else Events.send('task_result', told({ exit: T.exit })); if (T.agent) agentTargets(); }
    if (was && T && was.id !== T.id) { fresh = false; lostOpen = false; }
    if (said.startsWith('The program')) said = '';
  } catch (e) { said = 'The program behind this page did not answer: ' + String(e.message || e).slice(0, 160); }
  agentDraw();
  if (!document.hidden) wait = setTimeout(agentAsk, T && T.state === 'running' ? 700 : 6000);
}
// The plan is asked for the circle, the grip and the way to search that are on the page now. Nothing is simulated.
async function agentPlan() {
  const key = planKey(), from = startRun(), url = `/api/play/task/plan?c=${C.ref}&mode=${mode}` + (circle !== official ? `&circle_mm=${circle}` : '');
  planAsked = key;
  try {
    const got = await ask(url+(from?'&start_run='+encodeURIComponent(from):''));
    // An answer for what the page no longer shows is dropped: the newer question is already on its way.
    if (key !== planKey()) return wantPlan();
    plan = { ...got, from, key }; if(planFailed)said=''; planFailed = '';
    if (!plan.offered.some(o => o.rollouts === budget)) budget = plan.offered[0].rollouts;
  } catch (e) { if (key === planKey()) { plan=null; said=String(e.message||e); planFailed=key; } }
  finally { if (planAsked === key) planAsked = ''; }
  agentDraw();
}
// While the plan for what is on the page is on its way, the buttons that would start a task are held: a press
// allows the plan that is read, never one for a circle or a grip the page has left.
const planning = () => (!plan || plan.key !== planKey()) && planFailed !== planKey();
// One question for what is on the page: a second one is not sent while the first is on its way.
function wantPlan() { if ((!plan || plan.key !== planKey()) && planAsked !== planKey() && planFailed !== planKey()) { clearTimeout(planWait); planWait = setTimeout(agentPlan, plan ? 180 : 0); } }
// The request mirrors the actual selection, including the grid/cell budget.
const askLine = () => `Use CyberStudio to evaluate ${C.ref}, target ${circle} mm, mode "${mode}", starting from ${startRun()}, with up to ${budget||300} simulations. Report the result and any regressions.`;
const startedBy = t => t.source.via === 'mcp' ? 'started by an MCP client' : t.source.via === 'web-workspace-chat' ? 'started in the workspace' : t.source.via === 'web-try' ? 'started here' : 'started locally';
function agentDraw() {
  const box = $('agent');
  box.hidden = !live();
  if (box.hidden) return;
  const idle = !T || fresh, state = idle ? 'idle' : T.state, [word, tone] = idle ? ['READY', 'none'] : STATE[state] || [String(state).toUpperCase(), 'none'];
  const sig = [state, idle ? '' : T.id, idle ? '' : T.can_resume, held && held.run, budget, lostOpen, said, plan ? plan.key : 0, idle ? planKey() : '', planFailed, elsewhere && elsewhere.id, finds.length,
    past.map(t => t.id + t.state).join(), AG ? [AG.available, AG.reason_code, AG.grant.state, AG.grant.kind, AG.grant.left_today.rollouts, AG.grant.left_today.model_requests].join() : '', consent, agKind, agBusy].join('|');
  Object.assign(box.dataset, { state, task: idle ? '' : T.id, exit: idle ? '' : T.exit || '', kept: held ? held.run : '', pinned: pin || '', mode: idle ? mode : T.mode || 'grid', circle: String(idle ? circle : T.goal.circle_mm) });
  if (sig !== box.dataset.sig) {
    box.dataset.sig = sig;
    Object.assign($('agent-state'), { className: 'chip ' + tone, textContent: word });
    const open = [...$('agent-body').querySelectorAll('details[open]')].map(d => d.id);
    $('agent-body').replaceChildren(...[...(idle ? agentIdle() : state === 'running' ? agentRunning() : agentDone()), agentPast(),
      elsewhere && el('p', { class: 'fine', id: 'agent-busy', text: 'Another challenge is running on this machine. Wait for it to finish before starting this one.' }),
      elsewhere && taskReferences(elsewhere,'busy-task-details'),
      !idle && taskReferences(T,'active-task-details'),
      said && el('p', { class: 'fine', id: 'agent-error', 'data-state': 'error', text: said })].filter(Boolean));
    for (const id of open) { const d = id && $(id); if (d) d.open = true; }
  }
  if (state === 'running') {
    const p = T.progress, tail = T.events[T.events.length - 1];
    $('agent-bar').style.width = (100 * Math.min(1, p.rollouts / p.of)).toFixed(1) + '%';
    $('agent-meter').setAttribute('aria-valuenow', p.rollouts);
    $('agent-progress').textContent = `${p.rollouts} of ${p.of} simulations used · ${p.candidates} ${p.candidates === 1 ? 'candidate' : 'candidates'} tried` + (p.round ? ` · round ${p.round}` : '')
      + (T.agent ? ` · ${T.agent.requests} of ${T.agent.requests_max} model requests` : '')
      + ` · ${T.stopping ? (p.in_flight ? 'stop asked: finishing the measurement of the grid that had started' : 'stop asked') : PHASE[p.phase] || p.phase}`;
    const ev = T.evidence, lead = $('agent-best');
    if (lead) lead.textContent = ev && ev.best ? `Best landing ${mm2(ev.best)} · Target ${T.goal.circle_mm} mm` : `Target ${T.goal.circle_mm} mm · this cell is not measured yet`;
    $('agent-last').textContent = tail && tail.what !== 'allowed' ? tail.say : 'Nothing measured yet.';
  }
  const activity=document.querySelector('[data-pane="optimize"]');
  if(activity)activity.textContent=state==='running'?'Running…':'Optimize';
  const line = $('ladder-ask');
  if (line) line.textContent = askLine();
}
function agentIdle() {
  // The plan on the card is for what is on the page. When the circle, the grip or the way to search changes it is asked again.
  wantPlan();
  if(planFailed===planKey())return [el('button',{type:'button',text:'Retry plan',onclick:()=>{planFailed='';said='';agentDraw();}})];
  if (!plan) return [el('p', { class: 'fine', text: 'Loading search options…' })];
  const pick = plan.offered.find(o => o.rollouts === budget) || plan.offered[0], how = plan.modes.find(m => m.id === mode) || plan.modes[0];
  const from = plan.from && plan.from !== 'reference' && all().find(r => r.id === plan.from), held2 = planning() || starting;
  return [
    targetLine(circle, held2 ? startRun() || plan.start.run : plan.start.run),
    el('p',{id:'agent-plan',text:mode==='cell'?'Improves placement only. If lifting failed, use Full grip.':'Optimize the grip across all 63 tests at 40 mm.'}),
    el('div', { class: 'btns', id: 'agent-modes', role: 'group', 'aria-label': 'What the search climbs' }, plan.modes.map(m => el('button', { type: 'button', 'data-mode': m.id, 'aria-pressed': String(m.id === mode), text: m.id==='cell'?'Release only':'Full grip',
      onclick: () => { mode = m.id; agentDraw(); } }))),
    el('details', {class:'support'},[el('summary',{text:'Search method'}),el('p',{class:'fine',id:'agent-how',text:how.say})]),
    el('div', { class: 'btns', id: 'agent-budgets', role: 'group', 'aria-label': 'Budget in simulations' }, plan.offered.map(o => el('button', { type: 'button', 'data-rollouts': o.rollouts, 'aria-pressed': String(o.rollouts === pick.rollouts),
      text: `${o.rollouts} · about ${o.about_s} s`, onclick: () => { budget = o.rollouts; agentDraw(); } }))),
    el('div', { class: 'btns' }, [el('button', { type: 'button', class: 'primary', id: 'agent-start', disabled: elsewhere || held2 ? '' : null, 'aria-busy': held2 ? 'true' : null,
      text: held2 ? 'Reading the plan …' : `Start ${mode==='grid'?'grid':'single-start'} search · up to ${pick.rollouts} simulations`, onclick: agentStart }),
      T && el('button', { type: 'button', id: 'agent-back', text: 'Back to the last task', onclick: () => { fresh = false; agentDraw(); } })].filter(Boolean)),
    el('p', { class: 'fine', id: 'agent-fine', text: 'Local CPU · Includes baseline and final verification.' }),
    ...agentCodex(held2),
  ];
}
// Which AI app on this machine can decide, and what this browser was allowed. Asked once the card offers a start.
async function agentTargets() {
  if (!live()) return;
  agAsked = true;
  try { const got = await ask('/api/agent/targets'); AG = { ...got.targets[0], token: got.token, header: got.header }; } catch (e) { AG = null; }
  agentDraw();
}
// A session of the visitor's own AI app can decide the rounds, in place of the rule of this program. It is offered
// only where the program started one and checked it. What it may do is fixed by the program and allowed here, in
// this card: the page sends for how long, and nothing else.
const AGAIN = { used: 'The last grant was for one task, and that task was started.', expired: 'The last grant ran out.', revoked: 'The last grant was taken back.',
  account_changed: 'The last grant was given for another account of the AI app.', level_changed: 'The last grant was given for another version of this level.' };
function agentCodex(held2) {
  if (!agAsked && !$('agent-pane').hidden) agentTargets();
  if (mode !== 'cell' || !AG) return [];
  if (!AG.available && AG.reason_code==='version') return [el('details',{class:'support'},[el('summary',{text:'Legacy wrist-only controller'}),el('p',{class:'fine',text:'This legacy controller needs a different CLI version. Use Run Codex above to tune the full grip.'})])];
  if (!AG.available) return ['not_installed', 'off'].includes(AG.reason_code) ? [] : [el('p', { class: 'fine', id: 'codex-why', text: `${AG.alias} cannot decide a task here: ${AG.reason}` })];
  const g = AG.grant, sc = g.scope, left = g.left_today, on = g.state === 'active', name = AG.alias, item = (k, v) => el('li', {}, [el('b', { text: k + ': ' }), v]);
  const day = `A day: ${g.daily.rollouts} simulations and ${g.daily.model_requests} model requests. Left today: ${left.rollouts} and ${left.model_requests}.`;
  const acct = AG.account ? `${AG.account.type === 'chatgpt' ? 'a ChatGPT account' : 'an API key'}${AG.account.plan ? `, plan ${AG.account.plan}` : ''}` : 'an account that could not be read';
  const out = [el('div', { class: 'btns', id: 'codex-row' }, [el('button', { type: 'button', id: 'codex-start', disabled: elsewhere || held2 || agBusy || !g.enough_today ? '' : null, 'aria-expanded': on ? null : String(consent),
    'aria-controls': on ? null : 'codex-consent', text: agBusy ? 'Starting …' : on ? `Let my ${name} decide the rounds` : `Let my ${name} decide the rounds …`,
    onclick: on ? () => codexStart(false) : () => { consent = !consent; agentDraw(); } })])];
  if (!g.enough_today) out.push(el('p', { class: 'fine', id: 'codex-day', text: `Too little is left of today's amounts for ${name}. ${day} A task takes ${sc.rollouts} and ${sc.model_requests}.` }));
  else if (on) out.push(el('p', { class: 'fine', id: 'codex-grant' }, [`Allowed from this browser: ${g.kind === 'days' ? `this scope until ${String(g.expires_utc).slice(0, 10)}` : 'one task'}. `
    + `A task: at most ${sc.rollouts} simulations, ${sc.model_requests} model requests and ${sc.seconds} seconds. ${day} Before each round the numbers this task measured go to the provider of ${name}, on your plan. `,
    el('button', { type: 'button', class: 'link', id: 'codex-revoke', text: 'Take it back', onclick: codexRevoke })]));
  else if (consent) out.push(el('div', { id: 'codex-consent', role: 'group', 'aria-label': `Allow ${name} to decide this task` }, [
    el('p', {}, [el('b', { text: `Allow ${name} to decide the rounds of this task?` })]),
    el('ul', {}, [
      item('Who decides', `${name} ${AG.version} on this computer` + (AG.model ? `, model ${AG.model}` : '') + `, logged in with ${acct}.`),
      item('Asked from', `this browser, on the page at ${location.origin}.`),
      item('What it may do', `choose each round of one task in this cell, for ${goalSay(circle)}: where the wrist is at the release, and nothing else. CyberStudio runs the simulations and judges them.`),
      item('At most', `${sc.rollouts} simulations, ${sc.model_requests} model requests and ${sc.seconds} seconds for the task, one task at a time. ${day}`),
      item('What is sent', `before each round, the numbers this task measured go to the provider of ${name}. Each request is used from your plan.`),
      item('What it cannot do', `the session is started for this task alone, with no tools, no files and no network, and it is not kept. It cannot run the skills installed in your ${name}; whether their names are left out of what the model reads cannot be checked from here.`),
      AGAIN[g.state] && item('Why it asks again', AGAIN[g.state]),
    ].filter(Boolean)),
    el('div', { class: 'btns', id: 'codex-kinds', role: 'group', 'aria-label': 'For how long' }, Object.entries(g.kinds).map(([k, label]) => el('button', { type: 'button', 'data-kind': k, 'aria-pressed': String(k === agKind), text: label,
      onclick: () => { agKind = k; agentDraw(); } }))),
    el('div', { class: 'btns' }, [el('button', { type: 'button', class: 'primary', id: 'codex-allow', disabled: elsewhere || held2 || agBusy ? '' : null, text: agBusy ? 'Starting …' : 'Allow and start this one', onclick: () => codexStart(true) }),
      el('button', { type: 'button', id: 'codex-cancel', text: 'Cancel', onclick: () => { consent = false; agentDraw(); } })]),
    el('p', { class: 'fine', text: 'Cancel sends nothing. What you allow can be taken back in this card at any time, and that stops its task.' }),
  ]));
  return out;
}
// One press: the grant when it is given with this press, then the task. A task that an AI app decides is asked for
// with the token of this page, and the program behind the page checks the grant itself.
async function codexStart(grantFirst) {
  if (agBusy || starting || !AG) return;
  agBusy = true;
  agentDraw();
  const tok = { [AG.header]: AG.token }, own = a => ({ ...a.targets[0], token: a.token, header: a.header });
  grantKey = grantKey || 'try-' + rnd();
  try {
    if (!plan || plan.key !== planKey()) { clearTimeout(planWait); await agentPlan(); }
    if (!plan || plan.key !== planKey()) throw new Error((said ? said + ' ' : '') + 'The plan for what is on the page could not be read, so nothing was allowed and nothing was started.');
    const mine2 = await ask(`/api/play/task/plan?c=${C.ref}&mode=cell&controller=${AG.id}&rollouts=${AG.grant.scope.rollouts}` + (circle !== official ? `&circle_mm=${circle}` : '') + (plan.from ? `&start_run=${encodeURIComponent(plan.from)}` : ''));
    if (grantFirst) { AG = own(await post('/api/agent/grant', { target: AG.id, kind: agKind }, tok)); consent = false; }
    const out = await post('/api/play/task', { c: C.ref, controller: AG.id, mode: 'cell', rollouts: AG.grant.scope.rollouts, key: grantKey, circle_mm: circle !== official ? circle : null, start_run: plan.from, context_id: mine2.context_id }, tok);
    T = out.task; fresh = false; said = ''; lostOpen = false; carried = false; mine.add(T.id); bound(T.goal.circle_mm, T.id);
    if (pin) { pin = null; sync(); }
    if (!out.task.deduped) Events.send('task_start', told());
  } catch (e) { said = String(e.message || e); if (e.busy) elsewhere = e.busy; }
  grantKey = ''; agBusy = false;
  $('agent').dataset.sig = '';
  agentTargets();
  agentAsk();
}
async function codexRevoke() {
  try { const got = await post('/api/agent/revoke', { target: AG.id }, { [AG.header]: AG.token }); AG = { ...got.targets[0], token: got.token, header: got.header }; said = ''; } catch (e) { said = String(e.message || e); }
  $('agent').dataset.sig = '';
  agentAsk();
}
// The other tasks of this challenge, each with the goal it had. The card shows one goal, and nothing else is lost.
const ENDED = t => t.state === 'running' ? 'running now' : t.state === 'error' ? 'ended with an error' : t.met ? 'found a grip that passes' : t.improved ? 'found a closer grip'
  : t.exit === 'already_met' ? 'the start already passed' : t.state === 'stopped' ? 'stopped before it found a better grip' : 'found no better grip';
function agentPast() {
  if (!past.length) return null;
  return el('details', { id: 'agent-past' }, [el('summary', { text: past.length === 1 ? '1 other task on this challenge' : `${past.length} other tasks on this challenge` }),
    el('ul', {}, past.map((t,index) => el('li', { 'data-task': t.id, 'data-circle': String(t.circle_mm) }, [
      `${t.circle_mm === official ? `The ${official} mm circle of the level` : `A ${t.circle_mm} mm circle`}: ${ENDED(t)}. `, el('a', { href: t.open, text: 'Open task' }),taskReferences(t,'past-task-'+index)])))]);
}
function agentRunning() {
  return [
    targetLine(T.goal.circle_mm, T.start.run),
    el('p', { class: 'fine', id: 'agent-who' }, [
      el('span',{text:startedBy(T)}),' · ',el('span',{text:`Budget: ${T.grant.rollouts} simulations`}),
      T.agent && el('span',{text:` · Rounds decided by ${T.agent.alias}`})]),
    el('p', { class: 'fine', id: 'agent-goal', text: `Goal: the piece inside ${goalSay(T.goal.circle_mm)} in this cell. It searches ${T.searches || 'the whole grid'}.` }),
    T.mode === 'cell' && el('p', { id: 'agent-best', 'aria-live': 'polite' }),
    el('div', { class: 'meter', id: 'agent-meter', role: 'progressbar', 'aria-label': 'Simulations used', 'aria-valuemin': 0, 'aria-valuemax': T.grant.rollouts }, [el('b', { id: 'agent-bar' })]),
    el('p', { id: 'agent-progress' }),
    el('p', { class: 'fine', id: 'agent-last' }),
    el('div', { class: 'btns' }, [el('button', { type: 'button', id: 'agent-stop', text: 'Stop', onclick: agentStop })]),
    el('p', { class: 'fine', id: 'agent-runs-in', text: T.runs_in }),
  ];
}
function agentDone() {
  const b = T.baseline, best = T.best, r = T.result || {}, sp = T.spent, run0 = best && finds.find(x => x.id === best.run), isKept = !!(best && held && held.run === best.run);
  // A task that solved this cell judged it on what was measured, so the landing is shown to a hundredth.
  const ev = T.evidence, rounds = ev && ev.rounds || [];
  const cellSay = x => [x.verdict.ok ? 'PASS' : 'FAIL', el('small', { text: far(x.cell.final_xy_mm, ev ? 2 : 1) + ' from the centre' })], lost = r.lost || [], gained = r.gained || [];
  const keptRun = !best && held && !held.original ? finds.find(x => x.id === held.run) : null;
  const firstSay = x => x.first_violation ? [x.first_violation.name, el('small', { text: x.first_violation.measured })] : ['None', el('small', { text: 'every check holds' })];
  const where = ([rung, start]) => `friction ${L.score.pad_friction[rung].toFixed(2)} · start ${start + 1}`;
  return [
    targetLine(T.goal.circle_mm, T.start.run),
    el('p', { id: 'agent-exit', 'data-state': T.state === 'error' ? 'error' : '', text: (T.exit_say || T.error || 'It ended without saying why.').trim() }),
    best && b && el('table', { id: 'agent-table' }, [
      el('tr', {}, [el('th', { text: 'Measured' }), el('th', { text: 'Before' }), el('th', { class: 'on', text: 'After' })]),
      el('tr', {}, [el('td', {}, ['This cell', el('small', { text: `${T.goal.circle_mm} mm circle` })]), el('td', { class: b.verdict.ok ? '' : 'bad' }, cellSay(b)), el('td', { class: best.verdict.ok ? '' : 'bad' }, cellSay(best))]),
      el('tr', { id: 'agent-first' }, [el('td', {}, ['First check that fails', el('small', { text: 'in this cell' })]), el('td', { class: b.first_violation ? 'bad' : '' }, firstSay(b)), el('td', { class: best.first_violation ? 'bad' : '' }, firstSay(best))]),
      el('tr', {}, [el('td', {}, ['Whole grid', el('small', { text: 'every start, every friction' })]), el('td', { text: `${b.points} of ${b.of}` }), el('td', {}, [`${best.points} of ${best.of}`, el('small', { text: `${gained.length} gained · ${lost.length} lost` })])]),
    ]),
    lost.length ? el('p', { class: 'fine' }, [el('button', { type: 'button', class: 'link', id: 'agent-lost-toggle', 'aria-expanded': String(lostOpen), text: lostOpen ? 'Hide the cells it lost' : `See the ${lost.length} ${lost.length === 1 ? 'cell' : 'cells'} it lost`, onclick: () => { lostOpen = !lostOpen; agentDraw(); } })]) : null,
    lost.length && lostOpen ? el('ul', { id: 'agent-lost' }, lost.map(c => el('li', { text: where(c) + ' · passed before, fails now' }))) : null,
    ev && ev.best && el('p', { id: 'agent-evidence', text: `Best landing ${mm2(ev.best)} · Target ${T.goal.circle_mm} mm · it started at ${mm2(ev.baseline)}. Evidence: ${EVID[ev.status] || ev.status}.` }),
    rounds.length ? el('details', { id: 'agent-rounds' }, [el('summary', { text: `${rounds.length} ${rounds.length === 1 ? 'round' : 'rounds'}: what each one was decided from, and what it measured` }),
      el('ul', {}, rounds.map(x => el('li', { text: `Round ${x.round}, decided ${T.agent && x.by === T.agent.target ? `by ${T.agent.alias} ` : ''}from ${x.observed}: ${x.done} of ${x.asked} candidates from ${x.parent === 'best' ? 'the best version so far' : 'the version it started from'} (${x.parent_trial}), `
        + `${x.direction === 'axis' ? 'each wrist axis in turn' : 'points around it'}, ${x.step_scale} steps. Best before ${x.best_before}, after ${x.best_after}${x.progress ? '' : ': no closer'}.` })))]) : null,
    el('p', { class: 'fine', id: 'agent-cost' }, [
      el('span',{text:startedBy(T)}),' · ',el('span',{text:`Used ${sp.rollouts} of ${T.grant.rollouts} simulations`})]),
    el('details', {id:'agent-cost-breakdown',class:'support'}, [
      el('summary',{text:'Simulation breakdown'}),
      el('p',{class:'fine',text:`${sp.baseline} for the first measurement, `
      + (ev ? `${sp.search} for candidates, ${sp.goal_checks} for this cell at full precision` : `${sp.search + sp.goal_checks} for candidates`) + `, ${sp.recheck} for the final check.`
      + (T.agent && T.agent.requests ? ` Rounds decided by ${T.agent.alias}${T.agent.model ? ` (${T.agent.model})` : ''}: ${T.agent.requests} of ${T.agent.requests_max} model requests.` : '') })]),
    T.agent && T.state === 'stopped' && el('p', { class: 'fine', id: 'agent-paused' }, [`${T.agent.alias} is not asked again for this task, and no other search took over. `,
      el('button', { type: 'button', class: 'link', id: 'agent-own-search', text: 'Start a new task with the search of CyberStudio', onclick: () => { fresh = true; grantKey = ''; consent = false; agentDraw(); } })]),
    el('div', { class: 'btns' }, [
      run0 && el('button', { type: 'button', class: 'primary', id: 'agent-watch', text: 'Watch the new grip', onclick: () => seeFound(run0) }),
      keptRun && el('button', { type: 'button', class: 'primary', id: 'agent-watch-kept', text: 'Watch the kept grip', onclick: () => choose(keptRun) }),
      best && !isKept && r.improved && el('button', { type: 'button', id: 'agent-keep', text: Vocab.verb('keep'), title: Vocab.verbs.keep.say, onclick: () => agentKeep(best.run) }),
      held && held.depth > 0 && el('button', { type: 'button', id: 'agent-undo', text: Vocab.verb('back'), title: Vocab.verbs.back.say, onclick: agentUndo }),
      T.can_resume && el('button', { type: 'button', id: 'agent-resume', text: `Go on with the ${T.left} left`, onclick: agentResume }),
      el('button', { type: 'button', id: 'agent-again', text: Vocab.verb('again'), title: Vocab.verbs.again.say, onclick: () => { fresh = true; grantKey = ''; agentDraw(); } }),
    ].filter(Boolean)),
    el('p', { class: 'fine', id: 'agent-kept', text: isKept ? 'Kept: this is the version of this challenge now. A task that names no grip starts from it, and here it is a grip to watch. The one before was not deleted, and one step back restores it.'
      : best && r.improved ? 'Not kept yet. Nothing was overwritten: the version you had is still the kept one.'
      : best ? 'No better version was found, so there is nothing to keep. Nothing was overwritten: the version you had is still the kept one.'
      : T.exit === 'already_met' ? 'Nothing was searched and nothing was overwritten.' + (held && held.depth > 0 ? ' One step back gives the search an older version to start from.' : '')
      : T.agent ? 'Nothing was overwritten. The rounds were decided by a model, so the same request can end another way.'
      : ev ? 'Nothing was overwritten. The search is repeatable: the same request ends the same way.'
      : 'Nothing was overwritten. The search is repeatable: the same budget ends the same way, a bigger one goes further.' }),
  ].filter(Boolean);
}
// One click and a second one on its heels are the same request: the button is off at once, and the key is the same.
// The grant holds what is on the page: this circle, this way to search, and the grip the plan said it starts from.
async function agentStart() {
  const btn = $('agent-start');
  if (starting || (btn && btn.disabled)) return;
  starting = true;
  if (btn) { btn.disabled = true; btn.textContent = 'Starting …'; }
  grantKey = grantKey || 'try-' + rnd();
  try {
    if (!plan || plan.key !== planKey()) { clearTimeout(planWait); await agentPlan(); }
    // No plan for what is on the page, no grant: a task is never started on the plan of another circle or grip.
    if (!plan || plan.key !== planKey()) throw new Error((said ? said + ' ' : '') + 'The plan for what is on the page could not be read, so nothing was started.');
    const out = await post('/api/play/task', { c: C.ref, rollouts: budget, key: grantKey, agent_client: 'web-try', mode, circle_mm: circle !== official ? circle : null,
      start_run: plan.from, context_id: plan.context_id });
    T = out.task; fresh = false; said = ''; lostOpen = false; carried = false; mine.add(T.id); bound(T.goal.circle_mm, T.id);
    if (pin) { pin = null; sync(); }
    if (!out.task.deduped) Events.send('task_start', told());
  } catch (e) { said = String(e.message || e); if (e.busy) elsewhere = e.busy; }
  grantKey = ''; starting = false;
  $('agent').dataset.sig = '';
  agentAsk();
}
async function act2(url, body, then) {
  try { const out = await post(url, body); said = ''; then && then(out); } catch (e) { said = String(e.message || e); }
  $('agent').dataset.sig = '';
  agentAsk();
}
const agentStop = () => { $('agent-stop').disabled = true; act2('/api/play/task/stop', { id: T.id }); };
const agentResume = () => { $('agent-resume').disabled = true; act2('/api/play/task/resume', { id: T.id }, out => { T = out.task; mine.add(T.id); bound(T.goal.circle_mm, T.id); }); };
const agentKeep = id => act2('/api/play/keep', { c: C.ref, run: id, task: T.id, agent_client: 'web-try' }, out => { held = out.kept; plan = null; Events.send('task_keep', told()); });
const agentUndo = () => act2('/api/play/undo', { c: C.ref, agent_client: 'web-try' }, out => { held = out.kept; plan = null; });
// How far one AI app is from running the same task here. Each step is read when the box is opened, never guessed.
async function ladder() {
  const box = $('agent-ladder');
  box.replaceChildren(el('p', { class: 'fine', text: 'Checking Claude Code on this machine …' }));
  try {
    const c = await ask('/api/connect/check?client=claude-code');
    box.dataset.state = c.state;
    // The sentence follows the circle and the grip on the page, so it is read when it is copied.
    const copyIt = text => el('button', { type: 'button', class: 'link', text: 'Copy', onclick: e => navigator.clipboard.writeText(text === ask0 ? askLine() : text).then(() => { e.target.textContent = 'Copied'; }, () => { e.target.textContent = 'Select it and copy by hand'; }) });
    const ask0 = askLine();
    box.replaceChildren(...[
      el('p', { id: 'ladder-state' }, [el('b', { text: `${c.label}: ${c.state_label}.` }), c.can_execute ? ' It can start the same task, inside the budget you name to it. A task it starts shows in this card.' : ' It cannot start a task here yet.']),
      el('ol', { id: 'ladder-steps' }, c.steps.map(st => el('li', { 'data-state': st.state, 'data-step': st.id }, [el('b', { text: st.label + ' ' }), st.say]))),
      c.can_execute ? el('p', { class: 'fine' }, ['Say it to Claude Code in your own words, for example: ', copyIt(ask0), el('code', { id: 'ladder-ask', text: ask0 })])
        : c.next && el('p', { class: 'fine', id: 'ladder-next' }, [el('b', { text: 'Next: ' }), c.next.say + ' ', c.next.command ? copyIt(c.next.command) : '', c.next.command ? el('code', { text: c.next.command }) : '']),
      el('p', { class: 'fine' }, [c.note + ' ', el('button', { type: 'button', class: 'link', id: 'ladder-again', text: 'Check again', onclick: ladder })]),
    ].filter(Boolean));
  } catch (e) { box.replaceChildren(el('p', { class: 'fine', 'data-state': 'error', text: String(e.message || e) })); }
}
$('agent-own').addEventListener('toggle', e => { if (e.target.open) ladder(); });
document.addEventListener('visibilitychange', () => { if (!document.hidden && C && live()) agentAsk(); });

/* ---------- one result as a file for another machine, and a file someone handed over ---------- */
// The file is made by the program behind this page and saved by the browser. Nothing leaves this machine.
const b64 = buf => { const u = new Uint8Array(buf); let out = ''; for (let i = 0; i < u.length; i += 0x8000) out += String.fromCharCode.apply(null, u.subarray(i, i + 0x8000)); return btoa(out); };
const PACK_MAX = 2 * 1024 * 1024;
let handed = null;
function packSay(text, state) { const note = $('pack-note'); note.hidden = !text; note.textContent = text || ''; note.dataset.state = state || ''; }
async function packExport() {
  const btn = $('pack-export');
  btn.disabled = true;
  packSay(live() ? `Packing ${nameOf(run).toLowerCase()}. A version with no score on this machine yet is scored first: ${L.score.of} simulations.` : 'Packing …');
  try {
    const out = await post('/api/play/pack', { c: C.ref, run: run.id, circle_mm: circle !== official ? circle : null, agent_client: 'web-try' });
    const url = URL.createObjectURL(new Blob([Uint8Array.from(atob(out.data_base64), c => c.charCodeAt(0))], { type: 'application/zip' }));
    const a = el('a', { href: url, download: out.name }); document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 4000);
    packSay(`Exported ${out.name} (${(out.bytes / 1000).toFixed(1)} kB): your browser saved it on this machine. ${out.say}` + (out.simulations ? ` ${out.simulations} ${out.simulations === 1 ? 'simulation was' : 'simulations were'} run to make it.` : ' Nothing was simulated to make it.'));
    Object.assign($('pack').dataset, { exported: out.name, sha: out.sha256 });
  } catch (e) { packSay(String(e.message || e), 'error'); }
  btn.disabled = false;
}
// A package is read first: whole, this version, these conditions, data and no code. It is played again only on
// a second click, which says what that costs.
async function packCheck(rerun) {
  const result = $('pack-result'), steps = $('pack-steps'), more = $('pack-more');
  packSay(rerun ? `Playing it again on this machine: ${L.score.of} simulations …` : `Reading ${handed.name} …`);
  more.hidden = true;
  try {
    const out = await post('/api/play/pack/check', { data_base64: handed.data, rerun: !!rerun, agent_client: 'web-try' });
    const WORD = { reproduced: 'REPRODUCED', differs: 'NOT REPRODUCED', not_checked: 'NOT CHECKED YET', refused: 'CANNOT BE CHECKED' };
    packSay('');
    result.hidden = false; result.dataset.state = out.state; result.dataset.reason = out.reason || '';
    // The word in front already says how it ended.
    const rest = out.say.replace(/^(Reproduced|Not reproduced): /, '');
    result.replaceChildren(el('b', { text: (WORD[out.state] || out.state) + '. ' }), rest.charAt(0).toUpperCase() + rest.slice(1));
    // The last step is the answer itself, and is said once.
    const list = out.steps.filter(st => !out.say.startsWith(st.say.trim()));
    steps.hidden = !list.length;
    steps.replaceChildren(...list.map(st => el('li', { 'data-step': st.id, 'data-ok': String(st.ok), text: st.say })));
    const again = out.state === 'not_checked' && out.reason === 'not_asked' && live();
    more.hidden = !(again || out.watch);
    more.replaceChildren(...[again && el('button', { type: 'button', class: 'primary', id: 'pack-rerun', text: `Play it again here · ${L.score.of} simulations`, onclick: () => packCheck(true) }),
      out.watch && el('a', { class: 'btn', id: 'pack-watch', href: out.watch, text: 'Watch it here' })].filter(Boolean));
    $('pack').dataset.checked = out.state;
  } catch (e) { packSay(String(e.message || e), 'error'); }
}
async function packPicked(e) {
  const file = e.target.files[0];
  e.target.value = '';
  if (!file) return;
  $('pack-result').hidden = true; $('pack-steps').hidden = true; $('pack-more').hidden = true;
  if (file.size > PACK_MAX) return packSay(`${file.name} is ${(file.size / 1e6).toFixed(1)} MB. A challenge package is a few kilobytes and never more than 2 MB, so this is not one. Nothing was read.`, 'error');
  handed = { name: file.name, data: b64(await file.arrayBuffer()) };
  packCheck(false);
}
$('pack-export').onclick = packExport;
$('pack-pick').onclick = () => $('pack-file').click();
$('pack-file').onchange = packPicked;

/* ---------- what the page says ---------- */
function render() {
  learn();
  const m = measured(rep), c = m.c, ck = C.success, a = C.adjustable[0], known = revealed() && !settling(), v = m.v, off = Challenge.judge(c, ck), custom = circle !== official;
  const box = $('verdict');
  box.dataset.state = !known ? 'pending' : v.ok ? 'pass' : 'fail';
  $('word').textContent = !known ? 'Watching grip' : v.ok ? 'Passed' : !v.lifted ? 'Lift failed' : !v.carried ? 'Carry failed' : 'Placement failed';
  $('under').textContent = custom ? `Personal · ${circle} mm` : `Standard · ${official} mm`;
  $('under').className = known && custom ? 'yours' : '';
  $('why').replaceChildren(...(!known ? ['Playing this grip. ',el('button',{type:'button',class:'link',id:'skip',text:'See result',onclick:finish})]
    : [!v.lifted ? `Lifted ${c.lift_mm} mm. Required ${m.need.toFixed(0)} mm.`
      : !v.carried ? (m.turned ? `Rotated ${c.turn_max_deg.toFixed(0)}°. Limit ${ck.carried.turn_max_deg}°.` : `Drifted ${far(c.error_max_mm,1)} off path. Limit ${m.lim} mm.`)
      : !v.placed ? (m.moving ? `Still moving at ${c.final_speed_mm_s.toFixed(0)} mm/s. Limit ${m.rest} mm/s.` : `Landed ${tight(c.final_xy_mm)} from center. Target ${circle} mm.`)
      : `Placed at rest, ${tight(c.final_xy_mm)} from center.`]));
  // A number on the line of the circle: said as measured again, as being measured, or as what a recording cannot settle.
  const sure = exact.get(run.id) || {};
  box.dataset.exact = settling() ? 'asking' : sure.by === 'asked' && sure.was === circle ? 'asked' : sure.final_xy_mm != null ? 'known' : onLine() ? 'rounded' : '';
  if (settling()) { $('word').textContent = '…'; $('why').replaceChildren('Checking the exact landing position…'); }
  else if (known && v.lifted && v.carried && !m.moving) {
    if (box.dataset.exact === 'asked') $('why').append(` The recording keeps one decimal and reads ${far(sure.was, 1)}, on the line. This machine measured the end once more to place it: one simulation.`);
    else if (box.dataset.exact === 'rounded') {
      box.dataset.state='pending';$('word').textContent='On the boundary';
      $('why').replaceChildren('Rounded to the target radius. ',live()?el('button',{type:'button',class:'link',text:sure.failed?'Retry 1 simulation':'Verify · 1 simulation',onclick:()=>{if(sure.failed)exact.delete(run.id);settle()}}):'Exact distance unavailable.');
    }
  }
  // Where it fails: a red tick on the track, a sentence, and one click to stand on that moment.
  const at = known ? where() : null, tick = $('lost');
  tick.hidden = !(at && at.step != null);
  if (!tick.hidden) { tick.style.left = (100 * at.step / rep.steps) + '%'; tick.title = at.text; tick.dataset.step = at.step; }
  $('where').hidden = !at;
  $('where').dataset.check = at ? at.check : '';
  $('where').replaceChildren(...(at ? [el('span',{class:'moment-detail',text:at.text}), at.step != null ? el('button', { type: 'button', class: 'link', id: 'locate', text:'Replay failure at '+(at.step*rep.step_s).toFixed(2)+' s', onclick: () => locate(at.step) }) : ''] : []));
  // Why it fails is not measured by a run. What may be behind it is said as a guess, with what it rests on.
  const E = known ? explained() : null, cause = at && at.causes && at.causes[0];
  $('guess').hidden = !cause;
  $('guess').replaceChildren(...(cause ? [el('span', { class: 'chip none', text: 'HYPOTHESIS' }), cause.say,
    el('small', { text: 'It rests on ' + E.facts.filter(f => cause.rests_on.includes(f.id)).map(f => f.about).join(' and ') + '. Nothing in the run measures why.' })] : []));
  $('explain').hidden = !E;
  if (E) $('explain-body').replaceChildren(
    at ? el('p',{class:'fine',text:at.text}) : '',
    el('h5', { text: 'Measured in this run' }),
    el('ul', { id: 'facts' }, E.facts.map(f => el('li', { 'data-fact': f.id }, [f.say + ' ', f.step != null ? el('button', { type: 'button', class: 'link', text: 'Show that moment', onclick: () => locate(Math.min(f.step, rep.steps - 1)) }) : '']))),
    el('h5', { text: 'Not available' }),
    el('ul', { id: 'gone' }, E.unavailable.map(u => el('li', { class: 'gone', 'data-field': u.field }, [el('b', { text: u.what[0].toUpperCase() + u.what.slice(1) }), ': ' + u.why + '.']))));
  const li = ([name, ok, got, held, what]) => el('li', { class: ok ? '' : 'bad', title: what }, [name, el('em', { text: got }), el('small', { text: held })]);
  $('checks').hidden = !known;
  $('checks').replaceChildren(...m.rows.map(li));
  if(known&&box.dataset.state==='pending'){
    const last=$('checks').lastElementChild;last.className='uncertain';last.querySelector('small').textContent='verify first';
  }
  $('official').hidden = !(known && custom);
  $('official').replaceChildren('Grid standard · '+official+' mm  ',el('b',{id:'official-word',text:off.ok?'PASS':'FAIL'}),' · unchanged');

  const alt=other(), swap=$('another');
  swap.hidden=!alt;
  $('compare-after').hidden=!(known&&run.id==='reference'&&!v.ok&&alt?.id==='random-search'&&!alt.computed);
  $('compare-after').onclick=()=>choose(alt);
  if(alt)swap.textContent=(alt.computed && !loaded.has(alt.id)?'Simulate ':'Watch ')+nameOf(alt).toLowerCase();
  $('motion-switch').hidden=!C.pair||!!run.found;
  $('copy-motion').setAttribute('aria-pressed',run.id==='reference');
  $('tuned-motion').setAttribute('aria-pressed',run.id==='random-search');
  $('run-field').hidden=!run.found && C.pair;
  $('motion-caption').textContent=run.id==='reference'?'Copied from human motion. The robot follows the path without correcting its grip, so the piece can slip.':run.id==='random-search'?'The software tested 1,500 variations of the same motion and kept a better grip. The scoring rules are unchanged.':'This is a saved policy tested in simulation. Select another grip to compare.';

  $('run-now').textContent=source==='computed'?'Local simulation':'Recorded simulation';
  const selector=$('trial-run');
  ExperimentLabels.mount($('study-trial'),L.runs.find(x=>x.run===run.id),L.level_sha256);

  const choices=all().map(r=>new Option(nameOf(r),r.id,false,r===run));
  if(selector.options.length!==choices.length||choices.some((o,i)=>o.value!==selector.options[i]?.value))selector.replaceChildren(...choices);
  selector.value=run.id;
  $('criteria').replaceChildren(...Object.values(ck).map(c=>el('li',{text:c.what})));
  $('page-badge').textContent=document.body.dataset.tool==='codex'?'Grid · 40 mm':'Simulation · '+circle+' mm';
  const input = $('circle-mm');
  // While a number on the line is measured once more the slider stays usable: a drag across that circle must not stop.
  const shown = revealed();
  Object.assign(input, { min: a.min, max: a.max, value: circle, disabled: !shown });
  $('circle-val').textContent = circle + ' mm' + (custom ? ' · yours' : ' · official');
  $('circle-val').className = custom ? 'yours' : '';
  $('stricter').disabled = !shown || !a.steps.some(x => x < circle);
  $('reset').disabled = !shown || !custom;
  $('reset').textContent = `Reset to ${official} mm`;
  // The line says what the last change was: after another grip it is no longer true that only the standard changed.
  $('circle-note').dataset.on = known && act === 'standard' ? '1' : '0';
  $('circle-note').textContent = !shown?'Finish the replay to adjust the target.':'Changes this trial only. The grid uses 40 mm.';
  const kind = source === 'computed' ? 'computed' : 'recorded';
  $('kind-chip').textContent = kind === 'computed' ? Vocab.label(kind, 'THIS MACHINE') : pictures ? Vocab.label(kind, `${stills.runs[run.id].files.length} PICTURES`, `${stills.circle_mm} MM CIRCLE`) : Vocab.label(kind);
  $('kind-chip').textContent = (kind==='computed'?'Simulation':'Recorded simulation')+' · '+nameOf(run);
  $('kind-chip').className = 'chip ' + Vocab.tone(kind);
  $('kind-chip').title = Vocab.kind(kind).say;
  // The way to the level and the way to the workspace hold what is on show: this cell, this grip, this circle.
  PinchUI.links({c:C,rung:C.condition.rung,start:C.condition.start,id:run.id,mm:circle,v:L.level_sha256});
  $('changes').hidden = log.length < 2;
  $('log').replaceChildren(...log.map(e => el('li', { 'data-kind': e.kind }, [
    el('span', {}, [el('b', { text: e.title }), e.kind === 'standard' ? `Circle ${e.from} → ${e.to} mm, same run judged again` : e.text]),
    el('em', { class: e.ok == null ? '' : e.ok ? 'pass' : 'fail', text: e.ok == null ? 'WATCHING' : e.ok ? 'PASS' : 'FAIL' })])));

  versus(); banner();
  Object.assign(document.body.dataset, { run: run.id, source, verdict: !known ? 'pending' : v.ok ? 'pass' : 'fail', official: off.ok ? 'pass' : 'fail', circle: String(circle), changes: String(log.length),
    relay: relay ? '1' : '0', lite: lite ? '1' : '0' });
  // The card of the task says the goal with the circle and the grip on the page.
  if (C && live()) agentDraw();
}
const swap = () => {const alt=other();if(alt)choose(alt)};
const ease = () => ({block:'nearest', behavior:CALM?'auto':'smooth'});
const seeFound = r => {openTool('practice');choose(r);$('verdict').scrollIntoView(ease());};
// A copy that cannot simulate hands the challenge to a machine that can: how to install the app, and the address
// that opens this cell, this grip and this circle there. Nothing is sent: the visitor carries both.
function carry() {
  const box = $('carry'), link = `${STATIC?'http://127.0.0.1:8791':location.origin}/try?c=${C.ref}&run=${encodeURIComponent(run.id)}` + (circle !== official ? `&circle=${circle}` : '') + '&hand=1';
  const cmds = 'git clone https://github.com/CyberOrigin2077/CyberStudio.git\ncd CyberStudio\npip install "./CyberAgent[physics]"\ncyberstudio run';
  const copyIt = text => el('button', { type: 'button', class: 'link', text: 'Copy', onclick: e => navigator.clipboard.writeText(text).then(() => { e.target.textContent = 'Copied'; }, () => { e.target.textContent = 'Select it and copy by hand'; }) });
  box.replaceChildren(el('h4', { text: 'Continue on my computer' }),
    el('p', { class: 'fine' }, [el('b', { text: '1. ' }), 'Install the app with its simulator: Python 3.11 or newer, a laptop processor, no GPU. ', copyIt(cmds)]),
    el('code', { id: 'carry-install', tabindex: 0, text: cmds }),
    el('p', { class: 'fine' }, [el('b', { text: '2. ' }), `Open this address on that machine. It holds this cell, ${nameOf(run).toLowerCase()} and ${under(circle)}, and its main button starts a search inside a budget you allow. `, copyIt(link)]),
    el('code', { id: 'carry-link', tabindex: 0, text: link }),
    el('p', { class: 'fine', id: 'carry-fine' }, ['Nothing on this page goes with it: the address holds the cell, the grip and the circle, and nothing else. Your own AI app can take the same goal there: ',
      el('a', { href: '/manual/tutorials/connect-agent/', text: 'connect an AI app' }), '.']));
  box.hidden = false; box.scrollIntoView(ease());
  document.body.dataset.carry = '1';
}
function drawHere() {
  const hasAgent=live();
  $('to-workspace').hidden=STATIC||C.gridOnly;
  $('pack').hidden=STATIC||C.gridOnly;
  $('agent-fallback').hidden=hasAgent;
  if(!hasAgent){
    const fb=$('agent-fallback');
    if(C.gridOnly)fb.replaceChildren('This grid cell supports replay. To optimize the policy, ',el('a',{'data-grid-link':'',href:'/play',text:'open the grid'}),' or ',el('a',{href:'/try?c=pinch-2-1',text:'switch to the paired challenge'}),'.');
    else fb.replaceChildren('Local simulation is required. ',el('a',{href:'/manual/start/install/',text:'Install CyberStudio'}),el('div',{id:'carry',hidden:''}));
    if(STATIC)fb.prepend(el('button',{type:'button',text:'Continue on my computer',onclick:carry}));
  }
  if(!STATIC&&L.physics_available){
    $('here').replaceChildren(el('button',{type:'button',class:'btn',id:'again',text:'Rerun locally · 1 simulation',onclick:again}),el('p',{class:'fine',id:'again-note'}));
  } else $('here').hidden=true;
}
// How the picture is drawn and what is counted, said where the fine print is.
function setLite(on, how) {
  lite = on; liteWhy = on ? how : '';
  if (how === 'you') store.set(LITE, on ? '1' : '0');
  if (twin) twin.quality();
  fine();
}
function fine() {
  $('prefs').replaceChildren(lite ? `Low-power drawing is on${liteWhy === 'slow' ? ', because this device drew the picture slowly' : ''}: fewer pixels, half as many pictures a second. ` : 'Low-power drawing is off. ',
    el('button', { type: 'button', class: 'link', id: 'lite', text: lite ? 'Turn it off' : 'Turn it on', onclick: () => setLite(!lite, 'you') }));
  document.body.dataset.lite = lite ? '1' : '0';
  const box = $('count');
  if (Events.where === 'local') box.replaceChildren('What you do here is counted in a file on this machine and sent nowhere: a name, the challenge and the circle, never anything typed. ', el('a', { id: 'to-events', href: '/api/events', text: 'See the counts' }));
  else if (Events.where === 'page') box.textContent = 'This copy counts nothing and sends nothing.';
  else box.replaceChildren('This page counts five kinds of clicks to see whether it works: a name, the challenge, the circle, and a random number kept in this browser. No cookie, no address, nothing typed. ',
    Events.quiet ? 'Your browser asks not to be tracked, so nothing is sent.' : el('button', { type: 'button', class: 'link', id: 'count-off', text: Events.off ? 'Counting is off. Turn it on' : 'Turn it off', onclick: () => { Events.setOff(!Events.off); fine(); } }));
}

/* ---------- one clock, in seconds of simulation ---------- */
function phases() {
  const T = L.timeline, n = rep.steps, list = [['reach', 0, T.first_touch_step], ['grasp', T.first_touch_step, T.unpin_step], ['carry', T.unpin_step, T.release_step], ['let go', T.release_step, T.reference_steps], ['hold', T.reference_steps, n]];
  $('phases').replaceChildren(...list.map(([name, a, b]) => el('div', { class: 'ph', style: `flex:${b - a}`, 'data-a': a, 'data-b': b, 'data-name': name }, [el('span', { text: name }), el('i', {}, [el('b')])])));
  $('track').setAttribute('aria-valuemax', W.toFixed(2));
  fit(); head();
}
function fit() { for (const ph of $('phases').children) { const name = ph.firstChild; name.style.visibility = ''; name.style.visibility = name.scrollWidth > name.clientWidth + 1 ? 'hidden' : ''; } }
function head() {
  if (!rep) return;
  const n = rep.steps, k = s / rep.step_s;
  let name = '';
  for (const ph of $('phases').children) {
    const a = Number(ph.dataset.a), b = Number(ph.dataset.b), on = k >= a && (k < b || b === n);
    ph.querySelector('b').style.width = (100 * Math.min(1, Math.max(0, (k - a) / (b - a)))).toFixed(1) + '%';
    ph.classList.toggle('now', on); if (on) name = ph.dataset.name;
  }
  $('knob').style.left = (100 * s / W).toFixed(2) + '%';
  $('clock').replaceChildren(el('span', { class: 'ph-name', text: name + ' · ' }), s.toFixed(1) + ' / ' + W.toFixed(1) + ' s');
  $('track').setAttribute('aria-valuenow', s.toFixed(2));
  $('track').setAttribute('aria-valuetext', `${name}, ${s.toFixed(1)} of ${W.toFixed(1)} seconds`);
}
function seek(next) {
  s = Math.min(W, Math.max(0, next));
  if (!playing) StudioMedia.playback($('play'), false, !!rep && s >= W - .01);
  if (twin) twin.invalidate();
  mark(); head(); still();
}
function setPlaying(on) {
  if (on && rep && s >= W - .01) seek(0);
  playing = on && !!rep;
  $('play').disabled = !rep;
  StudioMedia.playback($('play'), playing, !!rep && s >= W - .01);
  document.body.dataset.playing = playing ? '1' : '0';
}
function tick(now) {
  const dt = Math.min(.1, (now - last) / 1000); last = now;
  if (playing) {
    s += dt;
    if (s >= W) { s = W; setPlaying(false); reveal(); }
    if (twin) twin.invalidate(); mark(); head(); still();
    // A device that takes long over each picture is given the low-power drawing without being asked.
    if (twin && !lite && drawn < 90 && ++drawn && (spent += dt) && drawn === 90 && spent / 90 > .045 && store.get(LITE) !== '0') setLite(true, 'slow');
  }
  if (ring && Math.abs(ring.goal - ring.r) > 2e-5) { shape(Math.abs(ring.goal - ring.r) < 2e-4 ? ring.goal : ring.r + (ring.goal - ring.r) * Math.min(1, dt * 11)); twin.invalidate(); }
  if (twin && !(lite && (odd ^= 1))) { twin.frame(); label(); }
  requestAnimationFrame(tick);
}

$('play').onclick = () => setPlaying(!playing);
$('another').onclick = swap;
$('trial-run').onchange=e=>{const next=all().find(r=>r.id===e.target.value);if(next&&next!==run){openTool('practice');choose(next);}};
PinchUI.preserveTime(()=>!playing&&rep?s:null);
openTool=PinchUI.tabs($('tool-anchor'),[
  ['practice','Trial',[$('practice-pane')]],['codex','Codex',[$('codex-pane')]],['optimize','Search',[$('agent-pane')]],['share','Share & history',[$('share-pane')]]
],Flow.query.get('tool')||(Flow.query.get('task')||Flow.query.get('hand')?'optimize':'practice'),k=>{
  $('panel').scrollTop=0;
  document.body.dataset.tool=k;
  if(run)$('page-badge').textContent=k==='codex'?'Grid · 40 mm':'Simulation · '+circle+' mm';
  if(['share','optimize'].includes(k))$('task').textContent=k==='optimize'?'Built-in search · No Codex requests':'Share & history';
  else $('task').textContent='Lift the red piece, keep it steady and set it inside the circle.';
  PinchUI.mark(k==='codex'?'codex':'try');
  if(!STATIC)CodexJourney.view(k==='codex');
  if(run){
    const address=new URL(location.href);
    if(k==='practice')address.searchParams.delete('tool');else address.searchParams.set('tool',k);
    if(k!=='codex')address.searchParams.delete('job');
    history.replaceState(null,'',address.pathname+address.search);
  }
  if(k==='optimize'&&live()&&run&&!agAsked)agentTargets();
});
if (STATIC) {
  // A static copy can replay a shipped policy, but has no local AI bridge.
  $('codex-start-link').onclick=()=>openTool('codex');
  $('codex-pane').replaceChildren(
    el('p',{class:'cx-copy',text:'Local simulation is required.'}),
    el('a',{class:'btn btn-primary',href:'/manual/start/install/',text:'Install CyberStudio'}),
    el('button',{type:'button',text:'View 63 tests',onclick:()=>$('to-play').click()}));
}
const tools=$('viewbar');
$('lead').prepend(tools);
tools.querySelector('.vb-stage').remove();
const localSteps=$('views');
localSteps.querySelector('[data-view="try"]').textContent='Watch grasp';
localSteps.querySelector('[data-view="codex"]').textContent='Use Codex';
const menu=document.querySelector('.more-physics');
menu.querySelector('summary').textContent='More tools';
const extras=menu.querySelector('div');
extras.append(el('a',{href:'/challenges',text:'All challenges →'}));
for(const item of ['play','boards']){
  const link=localSteps.querySelector('[data-view="'+item+'"]');
  link.hidden=true;
  const proxy=el('button',{type:'button',text:item==='play'?'View 63 tests':'Local board',onclick:()=>{
    menu.open=false;link.click();
  }});
  extras.prepend(proxy);
}
for(const [item,text]of [['share','Share & history'],['optimize','Built-in search']]){
  extras.prepend(el('button',{type:'button',text,onclick:()=>{menu.open=false;openTool(item)}}));
}

for(const [key,id] of [['copy-motion','reference'],['tuned-motion','random-search']]){
  $(key).onclick=()=>{const target=C?.runs.find(t=>t.id===id);if(target&&target!==run)choose(target)};
}
for(const [id,k] of [['try','practice'],['codex','codex']]){
 const a=document.querySelector('#views [data-view="'+id+'"]');
 a.addEventListener('click',e=>{if(e.metaKey||e.ctrlKey)return;e.preventDefault();openTool(k)});
}
$('circle-mm').oninput = e => setCircle(Number(e.target.value));
$('stricter').onclick = () => setCircle(C.adjustable[0].steps.find(x => x < circle));
$('reset').onclick = () => setCircle(official);
$('compare').onclick = () => { comparing = !comparing; outline(); versus(); };
$('copy').onclick = copy;
const track = $('track'), at = e => { const box = track.getBoundingClientRect(); return (e.clientX - box.left) / box.width * W; };
const scrub = e => { const t = at(e); seek(t); if (t >= W) reveal(); };
track.addEventListener('pointerdown', e => { if (!rep) return; track.setPointerCapture(e.pointerId); drag = true; setPlaying(false); scrub(e); });
track.addEventListener('pointermove', e => { if (drag) scrub(e); });
track.addEventListener('pointerup', () => { drag = false; setPlaying(false); });
addEventListener('keydown', e => {
  if (!rep || /^(TEXTAREA|INPUT|BUTTON|SELECT|A|SUMMARY)$/.test(e.target.tagName)) return;
  if (e.key === ' ') { e.preventDefault(); setPlaying(!playing); }
  if (e.key === 'End') { e.preventDefault(); finish(); }
  if (e.key === 'Home') { e.preventDefault(); setPlaying(false); seek(0); }
  if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') { e.preventDefault(); setPlaying(false); seek(s + (e.key === 'ArrowLeft' ? -1 : 1) * rep.step_s * (e.shiftKey ? 10 : 1)); if (s >= W) reveal(); }
});
new ResizeObserver(fit).observe(track);
addEventListener('studio-language',()=>{if(rep){fit();still();head()}});

visit.onDispose=()=>{
  for(const v of twin?.views||[]){v.controls?.dispose?.();v.renderer?.dispose?.();v.renderer?.forceContextLoss?.();}
};
visit.onReveal=()=>{if(twin)twin.invalidate();if(rep){fit();head();still()}};
visit.seekTo=t=>{if(rep&&Number.isFinite(t)){setPlaying(false);seek(t)}};
visit.goTool=key=>openTool(key);
visit.cursor=()=>rep&&!playing?s:null;
function refuse(why) {
  $('try').hidden = true; $('refused').hidden = false;
  $('refused-why').textContent = why.error;
  $('trial-link-details')?.remove();
  if(why.ref||why.requestedVersion||why.currentVersion||why.run){
    $('refused-why').after(trialReferences('trial-link-details',[
      ['Challenge reference',why.ref],['Requested version',why.requestedVersion],['Current version',why.currentVersion],['Run ID',why.run]
    ]));
  }
  Object.assign(document.body.dataset, { state: 'refused', reason: why.reason || '' });
}
(async () => {
  try {
    const [list, level] = await Promise.all([Challenge.list(), ask('/api/play/level')]);
    L = level;
    const q = Flow.query;
    if(!ExperimentLabels.resolve(L,q)){refuse({error:'Experiment not found. Check the name and level version.',reason:'experiment'});return;}
    if(q.has('experiment') && q.get('tool')==='codex' && !q.has('job') && q.get('setup')!=='1'){
      const session=L.runs.find(r=>r.run===q.get('run'))?.experiment_job;
      if(session)q.set('job',session);
    }
    let ref = q.get('c'), asked = q.get('run'), ring0 = q.get('circle'), had = null;
    if(!STATIC&&q.get('tool')==='codex'&&q.get('job')&&q.get('setup')!=='1'){
      const {job}=await ask('/api/codex-play?id='+encodeURIComponent(q.get('job')));
      if(!job||job.level!==L.level_sha256)throw Error('This run is unavailable for the current level.');
      if(!ref&&!q.has('rung')&&list.challenges.some(d=>d.ref===job.challenge))ref=job.challenge;
      asked=job.best||job.seed;
    }
    try { had = JSON.parse(store.get(KEEP) || 'null'); } catch (e) { had = null; }
    if (!(had && typeof had.c === 'string' && typeof had.run === 'string')) had = null;
    // An address that names no challenge opens the last visit kept in this browser, when this copy still has it.
    if (!ref && had && !q.has("rung") && !asked) {
      const last = Challenge.resolve(list, had.c);
      if (last.error) { stale = had; store.set(KEEP, null); had = null; }
      // A visit that changed nothing and saw no verdict has nothing to go on with: it opens as a first visit.
      else if (had.known || last.id !== list.default || had.run !== (last.pair ? last.pair.first : last.runs[0].id) || had.circle !== last.adjustable[0].official) { resumed = had; ref = had.c; asked = had.run; ring0 = String(had.circle); }
    }
    const found = !ref&&q.has('rung') ? PinchUI.gridTrial(list,L,q) : Challenge.resolve(list, ref);
    if (found.error) refuse(found);
    else {
      C = found; official = C.adjustable[0].official; circle = official;
      document.body.dataset.live = live() ? '1' : '0';
      const cond = C.condition, a = C.adjustable[0], notes = [];
      if (ring0 != null) {
        const mm = Number(ring0);
        if (ring0 !== '' && Number.isFinite(mm) && mm >= a.min && mm <= a.max) circle = Math.round(mm);
        else notes.push(`The link names a circle of ${String(ring0).slice(0, 12)} mm. This challenge takes ${a.min} to ${a.max} mm, so the circle of the level is used.`);
      }
      $('question').textContent = 'Pinch';
      $('task').textContent = 'Lift the red piece, keep it steady and set it inside the circle.';
      $('cond-chip').hidden = false;
      $('cond-chip').textContent = `Friction ${cond.pad_friction.toFixed(2)} · Start ${cond.start + 1}`;
      $('foot').textContent = `Runs in simulation: MuJoCo on a CPU, one recorded grasp, the mass and the friction of the piece assumed. The real hand is the step this is built for. Level ${C.level} · version ${C.version} · evidence ${C.evidence}.`;
      lite = q.get('lite') === '1' || store.get(LITE) === '1' || (navigator.deviceMemory || 8) <= 2; liteWhy = lite ? 'set' : '';
      drawHere(); fine();

      // A link from a chat or an agent opens the trial it names: its task, and the version that task found.
      if (live() && /^t-[0-9a-f]{10}$/.test(q.get('task') || '')) pin = q.get('task');
      // A challenge that was carried here from a copy that cannot simulate came to be tried: the search is the next step.
      carried = live() && q.get('hand') === '1';
      // A task of this challenge that is running or has ended is found again before the first run is chosen.
      await agentAsk();
      // A link that names a task and no circle opens on the circle that task was for.
      if (pin && T && T.id === pin && ring0 == null && T.goal.circle_mm !== circle && Number.isInteger(T.goal.circle_mm) && T.goal.circle_mm >= a.min && T.goal.circle_mm <= a.max) circle = T.goal.circle_mm;
      // A version that was scored on this machine, by a task or by checking a package, can be watched by its id.
      if (!STATIC && L.physics_available && /^[0-9a-f]{12}$/.test(asked || '') && !all().some(r => r.id === asked)) await ask('/api/play/policy?run=' + asked).then(() => adopt(asked, 'A grip scored on this machine'), () => {});
      const found0 = pin && !asked && T && T.best ? all().find(r => r.id === T.best.run) : null;
      const first = all().find(r => r.id === asked) || found0 || C.runs.find(r => r.id === (C.pair && C.pair.first)) || C.runs[0];
      if (asked && first.id !== asked){refuse({error:'This grip is unavailable at the selected start. Choose another grip in Play.',reason:'run',run:asked.slice(0,40)});return;}
      relay = q.get('from') === 'link';
      if (relay) {
        const m = /^(.{1,64})~(\d{1,4})$/.exec(q.get('sent') || ''), fits = m && all().some(r => r.id === m[1]) && Number(m[2]) >= a.min && Number(m[2]) <= a.max;
        origin = fits ? { run: m[1], circle: Number(m[2]) } : { run: first.id, circle };
        touched = taken = !!fits && (origin.run !== first.id || origin.circle !== circle);
      }
      // The same state as the one kept from the last visit was already watched: its end is shown at once.
      const instant = !q.has('run') && !!(had && had.known && had.c === C.ref && had.run === first.id && had.circle === circle);
      if (C.frames) stills = await ask(C.frames).catch(() => null);
      await prepare().catch(e => { console.warn('The 3D scene is not available:', e); slots = null; });
      await choose(first, { first: true, instant });
      // A link to one moment (`at=`, a step of the run) opens on the end of the run and stands on that step.
      const at0 = q.get('at');
      if (rep && /^\d{1,4}$/.test(at0 || '') && Number(at0) < rep.steps) { finish(); locate(Number(at0)); }
      if(rep && q.has('t') && Number.isFinite(+q.get('t'))){finish();setPlaying(false);seek(+q.get('t'));}
      if(rep && !STATIC) {
        CodexJourney.boot({
          ref:()=>C.ref, current:()=>run.id, fingerprint:()=>L.level_sha256, switch:k=>openTool(k),
          preview:async (id,jobId)=>{
            if(run.id!==id){
              if(!L.runs.some(r=>r.run===id))L.runs=(await ask('/api/play/level')).runs;
              adopt(id,'Codex grip');
              const next=all().find(r=>r.id===id);
              if(next){
                $('stage').classList.add('switching');
                try{await choose(next,{quiet:true})}finally{$('stage').classList.remove('switching')}
              }
            }
            if(document.body.dataset.tool==='codex'){
              const link=new URL(location.href);if(jobId&&!link.searchParams.has('experiment'))link.searchParams.set('job',jobId);else link.searchParams.delete('job');link.searchParams.set('tool','codex');
              history.replaceState(null,'',link.pathname+link.search);
            }
          },
          parameters:()=>{const params=new URL($('to-play').href).searchParams;return params;},
          replay:id=>{adopt(id,'Saved Codex run');const r=all().find(t=>t.id===id);if(r){openTool('practice');choose(r)}}
        });
      }
      if (pin) { document.body.dataset.task = pin; $('agent').scrollIntoView({ block: 'nearest' }); }
      // What the link asked for and this copy does not have is said, and the task stays the same.
      if (notes.length && rep) { $('notice').hidden = false; $('notice').textContent = notes.join(' '); setTimeout(() => { $('notice').hidden = true; }, 7000); }
      if (relay && !q.get('sent')) Events.send('relay_open', told());
      for (const r of C.runs) if(!r.computed)recorded(r).catch(() => {});
      document.body.dataset.state = 'ok';
      requestAnimationFrame(tick);
    }
  } catch (e) { refuse({ error: String(e.message || e), reason: 'load' }); }
  document.body.dataset.ready = 'try';
  visit.ready('try');
})();

};
