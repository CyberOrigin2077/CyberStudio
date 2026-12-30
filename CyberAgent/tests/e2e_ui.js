// Browser end-to-end check with no dependencies: drives the real pages over the Chrome DevTools Protocol.
//   node tests/e2e_ui.js            (server must be running: cyberstudio run --port 8791)
// Env: BASE (default http://127.0.0.1:8791), CHROME (browser binary), OUT (screenshot folder), CDP_PORT, SCALE (device scale factor for the screenshots, default 1),
//      SCENE (lab or xmas: the backdrop every page is checked in, default lab).
const { spawn } = require('child_process');
const http = require('http');
const fs = require('fs');
const os = require('os');
const path = require('path');

const BASE = process.env.BASE || 'http://127.0.0.1:8791';
const OUT = process.env.OUT || path.join(os.tmpdir(), 'cyberstudio-e2e');
const PORT = Number(process.env.CDP_PORT || 9457);
const SCALE = Number(process.env.SCALE || 1);
const SCENE = process.env.SCENE === 'xmas' ? 'xmas' : 'lab';
const SCENES = ['bottle', 'eggplant', 'bread', 'box', 'key', 'onset', 'plate', 'pour', 'scoop', 'spatula'];   // the object scenes of /physics/recordings
const LOGO = `(() => { const i = document.querySelector('header .co-logo'); return !!i && i.complete && i.naturalWidth > 0 && i.getBoundingClientRect().height > 8; })()`;
const CHROME = process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
fs.mkdirSync(OUT, { recursive: true });
// The pages remember the guide and the backdrop in localStorage, so every run starts from an empty profile.
const PROFILE = path.join(os.tmpdir(), `cyberstudio-e2e-profile-${PORT}`);
fs.rmSync(PROFILE, { recursive: true, force: true });

const chrome = spawn(CHROME, [
  '--headless=new', '--lang=en-US', '--disable-backgrounding-occluded-windows', '--disable-renderer-backgrounding', '--enable-webgl', '--ignore-gpu-blocklist', '--use-angle=metal', '--hide-scrollbars', '--autoplay-policy=no-user-gesture-required',
  '--window-size=1440,900', `--force-device-scale-factor=${SCALE}`, `--remote-debugging-port=${PORT}`, `--user-data-dir=${PROFILE}`, 'about:blank'], { stdio: 'ignore' });
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const getJson = (url) => new Promise((res, rej) => http.get(url, r => { let d = ''; r.on('data', c => d += c); r.on('end', () => res(JSON.parse(d))); }).on('error', rej));

let failures = 0;
function check(name, ok, detail = '') {
  if (!ok) failures++;
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail !== '' ? '  [' + detail + ']' : ''}`);
}

(async () => {
  let page;
  for (let i = 0; i < 60 && !page; i++) {
    try { page = (await getJson(`http://127.0.0.1:${PORT}/json`)).find(t => t.type === 'page'); } catch (e) {}
    if (!page) await sleep(250);
  }
  const ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise(r => ws.onopen = r);
  let id = 0; const pending = new Map(); const errors = [];
  ws.onmessage = (m) => {
    const msg = JSON.parse(m.data);
    if (msg.id && pending.has(msg.id)) { pending.get(msg.id)(msg.result || msg.error); pending.delete(msg.id); }
    if (msg.method === 'Runtime.exceptionThrown') errors.push('EXC ' + JSON.stringify(msg.params.exceptionDetails).slice(0, 400));
    if (msg.method === 'Runtime.consoleAPICalled' && msg.params.type === 'error') errors.push('console.error ' + msg.params.args.map(a => a.value || a.description).join(' ').slice(0, 300));
    if (msg.method === 'Log.entryAdded' && msg.params.entry.level === 'error') errors.push('LOG ' + msg.params.entry.text.slice(0, 300));
  };
  const send = (method, params = {}) => new Promise(r => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
  const ev = async (expr) => { const r = await send('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true }); return r.result ? r.result.value : JSON.stringify(r); };
  const shot = async (name) => { const r = await send('Page.captureScreenshot', { format: 'png' }); fs.writeFileSync(path.join(OUT, `${name}.png`), Buffer.from(r.data, 'base64')); };
  const waitFor = async (expr, ms = 20000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (await ev(expr)) return true; await sleep(300); } return false; };
  await send('Runtime.enable'); await send('Log.enable'); await send('Page.enable');
  // A page stops asking while it is hidden. The page under test is one a person looks at, whatever the desktop does.
  await send('Emulation.setFocusEmulationEnabled', { enabled: true }).catch(() => {});
  await send('Page.addScriptToEvaluateOnNewDocument', { source: `try { localStorage.setItem('cyberstudio.scene', '${SCENE}'); } catch (e) {}` });

  // ---- workspace page ----
  await send('Page.navigate', { url: BASE + '/workspace' });
  check('both hand models load', await waitFor(`/Ready/.test(document.getElementById('stage-status').textContent)`, 30000),
        await ev(`document.getElementById('stage-status').textContent`));
  check('each hand exposes 23 joints from the model', await ev(`[hands.right, hands.left].every(h => h.joints.filter(Boolean).length === 23 && !!h.glove)`));
  check('12 stage cells', await ev(`document.querySelectorAll('.stage-cell').length`) === 12);
  check('backdrop is the one asked for', await ev(`CyberStage.theme()`) === SCENE);
  check('workspace carries the logo', await ev(LOGO));
  check('the guide offers 3 first steps', await ev(`getComputedStyle(document.getElementById('guide')).display !== 'none' && document.querySelectorAll('#guide .step').length`) === 3);
  await ev(`document.getElementById('btn-practice').click()`);
  check('practice finishes and shows the practice gate', await waitFor(`/PRACTICE GATE/.test(document.getElementById('fast-gate-badge').textContent)`, 30000),
        await ev(`document.getElementById('fast-gate-badge').textContent + ' | ' + document.getElementById('cert-sha').textContent`));
  check('certificate line carries the seed', /seed \d+/.test(await ev(`document.getElementById('cert-sha').textContent`)));
  check('the result is also said in one plain sentence', /\d%.*practice model, the first step\. Physics simulation and the real robot come after it/.test(await ev(`document.getElementById('plain-result').textContent`)));
  check('practice ticks step 2 of the guide', await ev(`document.getElementById('g-step-2').classList.contains('done')`));
  check('workspace has no language switch', await ev(`!document.getElementById('btn-lang') && document.documentElement.lang`) === 'en');
  await ev(`document.querySelector('.tab[data-tab="hub"]').click()`);
  await sleep(400);
  check('hub lists 9 skills', await ev(`document.querySelectorAll('#hub-list .skill-card').length`) === 9);
  check('the standalone skill offers its reference and no practice', await ev(`(() => { const c = [...document.querySelectorAll('#hub-list .skill-card')].find(c => /spray-bottle/.test(c.textContent)); return [...c.querySelectorAll('button')].map(b => b.textContent).join('|') + ' ' + [...document.getElementById('prac-skill').options].some(o => o.value === 'spray-bottle'); })()`) === 'Install|Reference replay false');
  check('3 skills offer a teacher replay', await ev(`[...document.querySelectorAll('#hub-list button')].filter(b => b.textContent === 'Teacher replay').length`) === 3);
  const badges = JSON.parse(await ev(`JSON.stringify([...document.querySelectorAll('#hub-list .skill-card')].map(c => [/spray-bottle/.test(c.textContent), [...c.querySelectorAll('.badge')].map(x => x.textContent.trim())]))`));
  check('every card shows evidence badges, and the standalone skill claims no practice evidence', badges.every(([alone, b]) => alone ? b.includes('keyframe preview') && !b.includes('practice model') : b.includes('practice model') && b.includes('keyframe preview')),
        JSON.stringify(badges.find(x => x[0])[1]));
  await shot('workspace_hub');
  await ev(`document.getElementById('btn-mcp').click()`);
  check('MCP config names the cyberstudio server', /"cyberstudio"/.test(await ev(`document.getElementById('mcp-json-code').textContent`)));
  check('connect window gives one command per app', await ev(`['claude', 'chatgpt', 'claude-code'].every(a => new RegExp(' connect ' + a + '$').test(document.getElementById('cmd-' + a).textContent))`),
        await ev(`document.getElementById('cmd-claude').textContent`));
  check('connect window shows the MCP address of this page', await ev(`document.getElementById('mcp-url').textContent`) === BASE + '/mcp');
  const hello = await ev(`fetch(document.getElementById('mcp-url').textContent, { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'initialize', params: { protocolVersion: '2025-06-18', capabilities: {}, clientInfo: { name: 'e2e', version: '0' } } }) })
    .then(async r => r.status + ' ' + (r.headers.get('Mcp-Session-Id') ? 'session' : 'no-session') + ' ' + (await r.json()).result.serverInfo.name)`);
  check('that address answers an MCP handshake', hello === '200 session cyberstudio', hello);
  await shot('workspace_connect');
  await ev(`document.getElementById('close-mcp').click()`);
  check('workspace stands in the shell under CyberMimic, as a page of the practice model and not as a view', await ev(`document.querySelector('header .stages a.on').id + ' ' + document.querySelectorAll('#views a.on').length + ' ' + document.getElementById('crumb').dataset.page`) === 'rail-mimic 0 bench');
  check('workspace carries the logo and the body tools in the shell', await ev(LOGO) && await ev(`['hdr-body-name', 'btn-adopt', 'btn-feishu', 'btn-mcp'].every(id => !!document.querySelector('#viewbar #' + id))`));
  check('workspace fits the window without scrolling', await ev(`document.documentElement.scrollHeight <= innerHeight + 1 && document.documentElement.scrollWidth <= innerWidth + 1`));
  check('a workspace that was opened with no challenge shows none', await ev(`document.getElementById('carried').hidden`));

  // ---- teacher replay inside the workspace ----
  await ev(`openReplay('assembling-christmas')`);
  check('replay opens in the workspace', await waitFor(`(() => { const f = document.getElementById('replay-frame'); return f.contentDocument && f.contentDocument.body && f.contentDocument.body.dataset.ready === 'assembling-christmas'; })()`));
  await sleep(2500);
  await shot('workspace_replay_modal');
  await ev(`document.getElementById('close-replay').click()`);

  // ---- shareable clip ----
  await ev(`document.querySelector('.tab[data-tab="chat"]').click()`);
  await ev(`window.__lastClip = null; document.getElementById('btn-clip').click()`);
  await sleep(3000);
  await shot('workspace_recording');
  const clipOk = await waitFor(`!!window.__lastClip`, 60000);
  const clip = clipOk ? await ev(`JSON.stringify(window.__lastClip)`) : '';
  check('clip is recorded and stored', clipOk, clip.slice(0, 200));
  if (clipOk) fs.writeFileSync(path.join(OUT, 'clip.json'), clip);
  check('clip link appears', await ev(`document.getElementById('clip-row').style.display`) === 'block');
  // The WebGL buffer is only readable in the task that rendered it, so render and composite in one evaluation.
  const frame = await ev(`(() => { renderFrame(); drawClipFrame(); return clip.canvas.toDataURL('image/png'); })()`);
  if (frame) fs.writeFileSync(path.join(OUT, 'clip_frame.png'), Buffer.from(frame.split(',')[1], 'base64'));
  check('clip frame contains the rendered scene', await ev(`(() => { const d = clip.canvas.getContext('2d').getImageData(500, 300, 280, 120).data; let lit = 0; for (let i = 0; i < d.length; i += 4) if (d[i] + d[i + 1] + d[i + 2] > 150) lit++; return lit / (d.length / 4); })()`) > 0.5);

  // ---- standalone replay page, held at three moments ----
  for (const [name, t, expr, want] of [
    ['replay_cut', 13.0, `F.obj_state[Math.round(T / F.dt)][0]`, v => v > 0.2 && v < 0.95],
    ['replay_knife_down', 20.0, `F.obj_internal[Math.round(T / F.dt)][36]`, v => v === 0],
    ['replay_flaps', 40.0, `F.obj_state[Math.round(T / F.dt)][1]`, v => v > 0.9],
  ]) {
    await send('Page.navigate', { url: `${BASE}/replay?skill=assembling-christmas&t=${t}` });
    const ready = await waitFor(`document.body.dataset.ready === 'assembling-christmas'`);
    await sleep(1200);
    const v = await ev(expr);
    check(`${name}: page ready and recorded state matches`, ready && want(v), `t=${t}s value=${v} phase="${await ev(`document.getElementById('phase').textContent`)}"`);
    await shot(name);
  }
  check('tape cells follow the recording', await ev(`(() => { apply(13.0); const cut = tapeCells.filter(m => m.material === tapeCut).length; apply(0); const none = tapeCells.filter(m => m.material === tapeCut).length; return cut > 3 && cut < 32 && none === 0; })()`));
  check('flap pivots follow the recorded angles', await ev(`(() => { apply(duration); return flaps.every((f, i) => Math.abs(Math.abs(i < 2 ? f.rotation.x : f.rotation.y) - F.obj_internal[F.steps - 1][32 + i]) < 1e-6); })()`));
  await send('Page.navigate', { url: `${BASE}/replay?skill=open-box&t=12` });
  check('open-box reference loads without a knife', await waitFor(`document.body.dataset.ready === 'open-box'`) && await ev(`blade.visible`) === false);
  check('replay page carries the logo', await ev(LOGO));
  check('replay page stands in the shell under CyberMimic', await ev(`document.querySelector('header .stages a.on').id + ' ' + !!document.querySelector('#viewbar #skill-select') + ' ' + !document.getElementById('own-head') + ' ' + document.getElementById('crumb').dataset.page`) === 'rail-mimic true true teacher');
  await send('Page.navigate', { url: `${BASE}/replay?skill=spray-bottle&t=14` });
  check('spray reference shows as motion only: one hand, a bottle, no object state', await waitFor(`document.body.dataset.ready === 'spray-bottle'`)
        && await ev(`[present.join(''), !!object && !carton, hands.l.wrist.visible, document.getElementById('page-badge').textContent.startsWith('KINEMATIC REFERENCE'), document.getElementById('state-card').style.display, document.getElementById('tips-l').style.display, /closes on the object/.test(document.getElementById('phase').textContent)].join(' ')`) === 'r true false true none none true');
  await shot('replay_spray');

  // ---- physics lab page ----
  await send('Page.navigate', { url: `${BASE}/physics?scene=${SCENE}&t=3` });
  check('physics lab loads its recording', await waitFor(`(document.body.dataset.ready || '').startsWith('${SCENE}/')`, 30000), await ev(`document.body.dataset.ready`));
  check('physics lab lists its 4 probes and the 2 deformable-object probes', await ev(`[...document.querySelectorAll('#probes button')].slice(4).map(b => b.dataset.id).join(',') + ' ' + document.querySelectorAll('#probes button').length + ' ' + document.querySelector('#probes .group').textContent`) === 'bend-foam,pinch-foam 6 Deformable objects');
  check('hand forward kinematics matches the simulator', Number(await ev(`document.body.dataset.fkErrorMm`)) < 0.5, await ev(`document.body.dataset.fkErrorMm`) + ' mm');
  check('physics lab says what it is not', /SCRIPTED PROBE/.test(await ev(`document.getElementById('page-badge').textContent`)) && await ev(`document.querySelectorAll('#limits li').length`) > 0);
  check('physics lab is the Diag view of CyberPhysics', await ev(`document.querySelector('header .stages a.on').id + ' ' + [...document.querySelectorAll('#views a')].map(a => a.dataset.view + (a.classList.contains('on') ? '*' : '') + '=' + a.getAttribute('href')).join(' ')`) === 'rail-physics pinch=/pinch recordings=/physics/recordings attributes=/attributes inhand=/inhand diag*=/physics');
  check('every recorded check is listed as passed', await ev(`document.querySelectorAll('#checks .check').length > 0 && document.querySelectorAll('#checks .bad').length === 0`));
  check('physics lab carries the logo', await ev(LOGO));
  await sleep(1500);
  await shot('physics_lab');
  for (const probe of ['bend-foam', 'pinch-foam']) {
    await send('Page.navigate', { url: `${BASE}/physics?scene=${SCENE}&probe=${probe}&t=3` });
    check(`${probe} opens under this scene with every check passed`, await waitFor(`document.body.dataset.ready === '${SCENE}/${probe}'`, 30000)
          && await ev(`document.querySelectorAll('#checks .check').length >= 3 && document.querySelectorAll('#checks .bad').length === 0`), await ev(`document.body.dataset.ready`));
    check(`${probe} marks the foam values as assumed`, await ev(`document.querySelectorAll('.tag.assumed').length`) >= 1);
    await sleep(1500);
    await shot('physics_' + probe.replace('-', '_'));
  }

  // ---- arena page ----
  await send('Page.navigate', { url: BASE + '/arena' });
  check('arena page loads', await waitFor(`document.body.dataset.ready === 'arena'`, 30000));
  check('arena carries the logo', await ev(LOGO));
  check('arena stands in the shell under CyberMimic and fits the window', await ev(`document.querySelector('header .stages a.on').id + ' ' + document.getElementById('crumb').dataset.page + ' ' + (document.documentElement.scrollHeight <= innerHeight + 1)`) === 'rail-mimic arena true');
  check('arena opens the 7 policies and the chain', await ev(`[...document.querySelectorAll('#units .unit')].map(b => b.dataset.unit).join(',')`) === 'cut-tape,open-box,lift-box,pour-parts,tidy-up,glue-base,assemble-tree,chain');
  check('season badge says the place carries no weight', /NO RANKING WEIGHT/.test(await ev(`document.getElementById('season-badge').textContent`)));
  check('practice-model board lists the four baselines', await ev(`document.querySelectorAll('#board-surrogate tr').length`) >= 5);
  check('physics board is empty and says what an entry needs', /No physics entries yet/.test(await ev(`document.getElementById('board-policy_evaluation').textContent`)));
  check('7 rules and 5 known limits are shown', await ev(`document.querySelectorAll('#rules li').length + '/' + document.querySelectorAll('#limits li').length`) === '7/5');
  await ev(`document.querySelector('#units .unit[data-unit="chain"]').click()`);
  const rowsBefore = await ev(`document.querySelectorAll('#board-surrogate tr').length`);
  await ev(`document.getElementById('in-author').value = 'e2e'; document.getElementById('in-model').value = 'e2e-model'; document.getElementById('btn-submit').click()`);
  check('chain entry from the practiced body is scored and placed', await waitFor(`document.getElementById('msg').dataset.state === 'ok'`, 30000), (await ev(`document.getElementById('msg').textContent`)).slice(0, 70));
  check('entry appears on the chain board', await waitFor(`document.querySelectorAll('#board-surrogate tr').length === ${rowsBefore + 1}`, 15000));   // the boards load again after the message
  check('declared model is on the model board', await waitFor(`/e2e-model/.test(document.getElementById('models').textContent)`, 5000));
  await shot('arena_chain');
  const errorsBefore = errors.length;
  await ev(`document.getElementById('btn-submit').click()`);
  check('same settings are refused the second time', await waitFor(`document.getElementById('msg').dataset.state === 'error'`, 30000) && /listed once/.test(await ev(`document.getElementById('msg').textContent`)));
  // The refusal is an HTTP 400 by design; the browser logs it as a failed resource.
  for (let i = errors.length - 1; i >= errorsBefore; i--) if (/status of 400/.test(errors[i])) errors.splice(i, 1);
  check('arena has no language switch', await ev(`!document.getElementById('lang') && document.documentElement.lang`) === 'en');

  // ---- the screens of the flow ----
  await send('Page.navigate', { url: BASE + '/' });
  check('pipeline screen loads', await waitFor(`document.body.dataset.ready === 'home'`, 30000));
  check('title bar links the stages in order', await ev(`[...document.querySelectorAll('header .stages a')].map(a => a.getAttribute('href')).join(' ')`) === '/ /data /scribe /pinch /mimic /memory');
  check('CyberPhysics and CyberMimic share one step, parameters before trajectories, and deployment is shown as not built', await ev(`[...document.querySelectorAll('#rail-pair a')].map(a => a.id).join(',') + ' ' + document.getElementById('rail-deploy').tagName + ' ' + !!document.getElementById('node-deploy')`) === 'rail-physics,rail-mimic SPAN true',
        await ev(`[...document.querySelectorAll('#rail-pair a')].map(a => a.id).join(',')`));
  check('pipeline carries the logo', await ev(LOGO));
  check('pipeline offers the screen with one task', await ev(`document.getElementById('to-try').getAttribute('href')`) === '/try');
  check('pipeline fits the window without scrolling', await ev(`document.documentElement.scrollHeight <= innerHeight + 1 && document.documentElement.scrollWidth <= innerWidth + 1`));
  check('pipeline leads into the first stage and not to the bench, the teacher or the arena', await ev(`document.getElementById('flow-next').getAttribute('href') + ' ' + ![...document.querySelectorAll('a[href], [data-href]')].some(a => /^\\/(workspace|replay|arena)/.test(a.getAttribute('href') || a.dataset.href))`) === '/data true');
  check('title bar shows how the run stands at each stage', await waitFor(`['data', 'scribe', 'mimic', 'physics', 'memory'].map(s => document.getElementById('rail-' + s).dataset.tone).join(' ') === 'ok ok warn warn warn'`, 8000), await ev(`['data', 'scribe', 'mimic', 'physics', 'memory'].map(s => document.getElementById('rail-' + s).dataset.tone).join(' ')`));
  check('pipeline counts the steps with a trained policy, and plays one next to the person', /^20 of 22/.test(await ev(`document.querySelector('#node-mimic .fig').textContent`))
        && await waitFor(`document.querySelectorAll('#run-bar button').length === 22 && room && room.step === reel.key && room.info.triangles > 50000 && [...document.querySelectorAll('#clip video')].filter(v => v.style.opacity === '1' && v.readyState >= 2).length === 1`, 30000));
  await sleep(800);
  await shot('flow_pipeline');

  await send('Page.navigate', { url: BASE + '/data' });
  check('CyberData loads', await waitFor(`document.body.dataset.ready === 'data'`, 30000));
  check('CyberData lists scene types', await ev(`document.querySelectorAll('#scenes > *').length`) >= 3, await ev(`document.querySelectorAll('#scenes > *').length`));
  check('CyberData marks the scene types without a recording as coming soon', await ev(`[...document.querySelectorAll('#scenes .row')].map(r => r.querySelector('.t2').textContent).join('|')`) === '1 recording|Coming soon|Coming soon|Coming soon|Coming soon|Coming soon');
  check('CyberData shows a scene with its inspector', await ev(`document.getElementById('scene-name').textContent.trim().length > 0 && document.getElementById('insp').textContent.trim().length > 0`));
  check('CyberData offers the room of its recording', await ev(`document.getElementById('to-scene').getAttribute('href') + ' ' + [...document.querySelectorAll('#views a')].map(a => a.dataset.view).join(',')`) === '/scene library,scene');
  await sleep(600);
  await shot('flow_data');
  const card = JSON.parse(await ev(`(() => { const r = document.querySelector('.tile').getBoundingClientRect(); return JSON.stringify([r.x + r.width / 2, r.y + r.height / 2]); })()`));
  for (const type of ['mousePressed', 'mouseReleased']) await send('Input.dispatchMouseEvent', { type, x: card[0], y: card[1], button: 'left', clickCount: 1 });
  check('one click on the recording in CyberData opens it in CyberScribe', await waitFor(`location.pathname === '/scribe'`, 15000), await ev(`location.pathname`));

  await send('Page.navigate', { url: BASE + '/scene?t=52' });
  check('Scene loads the room of the recording', await waitFor(`document.body.dataset.ready === 'scene'`, 40000) && await ev(`!document.querySelector('#insp .err')`), await ev(`document.body.dataset.ready`));
  check('Scene lists the 23 subtasks and marks them on the timeline', await ev(`document.querySelectorAll('#segs .row').length + '/' + document.querySelectorAll('#bands .band').length`) === '23/23');
  check('Scene draws the room and holds the asked moment', await ev(`(() => { const c = document.querySelector('#stage canvas'); return !!c && c.width > 300 && c.height > 300; })()`)
        && await ev(`document.querySelector('#segs .row.on').dataset.seg + ' ' + document.getElementById('insp-title').textContent`) === 'S08 Subtask · S08', await ev(`document.querySelector('#segs .row.on').dataset.seg`));
  check('Scene says which objects of the twin move and leads to the CyberDex run', await ev(`document.querySelectorAll('#insp .tags i').length`) >= 1 && await ev(`!!document.querySelector('#insp a[href="/mimic#body-boxes"]')`));
  await sleep(1200);
  await shot('flow_scene');

  await send('Page.navigate', { url: BASE + '/scribe' });
  check('CyberScribe loads', await waitFor(`document.body.dataset.ready === 'scribe'`, 40000), await ev(`document.body.dataset.ready`));
  check('CyberScribe lists the sub-clips cut from touch', await ev(`document.querySelectorAll('#clips > *').length`) === 39, await ev(`document.querySelectorAll('#clips > *').length`));
  check('CyberScribe shows the tactile pane and the timeline', await ev(`['touch', 'time', 'pose', 'viewer', 'say'].every(id => { const r = document.getElementById(id).getBoundingClientRect(); return r.width > 100 && r.height > 60; })`));
  const media = await ev(`fetch('/api/media').then(r => r.json()).then(m => m.files.includes('ego_full.mp4'))`);
  check('CyberScribe plays the head-camera video when it is installed, and says so when it is not', await waitFor(`document.getElementById('panel').dataset.video === '${media ? 'on' : 'off'}'`, 15000)
        && (media || /NOT INSTALLED/.test(await ev(`document.querySelector('[data-novideo]').textContent`))), media ? 'installed' : 'not installed');
  check('CyberScribe starts at the beginning of the recording and plays', await waitFor(`panel.time > .3 && panel.time < 30 && document.querySelector('[data-play]').textContent === 'Pause'`, 15000), await ev(`panel.time`));
  await ev(`document.querySelector('#clips [data-id="L00304"]').click()`);
  check('a sub-clip in the list plays from its own time and is marked while it runs', await waitFor(`panel.time > 10.1 && panel.time < 20 && document.querySelector('#clips [data-id="L00304"]').classList.contains('on')`, 8000), await ev(`panel.time`));
  await ev(`['R00360', 'L01590', 'R00257'].forEach(id => document.querySelector('#clips [data-id="' + id + '"]').click())`);
  check('picking several sub-clips quickly does not lose the video', await waitFor(`panel.time > 8.6 && panel.time < 14`, 8000) && await ev(`document.getElementById('panel').dataset.video`) === (media ? 'on' : 'off'));
  await sleep(1500);
  await shot('flow_scribe');
  await send('Emulation.setDeviceMetricsOverride', { width: 1460, height: 660, deviceScaleFactor: 1, mobile: false });
  await sleep(400);
  check('CyberScribe keeps the picture in view in a low window', await ev(`['viewer', 'say', 'pose'].every(id => document.getElementById(id).clientHeight >= 240) && document.getElementById('time').clientHeight >= 200`), await ev(`document.getElementById('viewer').clientHeight`));
  await send('Emulation.clearDeviceMetricsOverride');

  await send('Page.navigate', { url: BASE + '/mimic' });
  check('CyberMimic loads', await waitFor(`document.body.dataset.ready === 'mimic'`, 30000));
  check('CyberMimic has its three views', await ev(`[...document.querySelectorAll('#views a')].map(a => a.dataset.view + (a.classList.contains('on') ? '*' : '') + '=' + a.getAttribute('href')).join(' ')`) === 'hands*=/mimic#hand body=/mimic#body chain=/measure');
  check('CyberMimic links to no page of the practice model', await ev(`!document.getElementById('crumb') && ![...document.querySelectorAll('a[href], [data-href]')].some(a => /^\\/(workspace|replay|arena)/.test(a.getAttribute('href') || a.dataset.href))`));
  check('CyberMimic rows are text, not objects', await ev(`document.querySelectorAll('#rows > *').length > 0 && !/\\[object Object\\]|undefined|null/.test(document.getElementById('list').textContent)`));
  check('Hands lists the 22 steps and says which have no policy', await ev(`document.querySelectorAll('#rows [data-step]').length + ' ' + [...document.querySelectorAll('#rows [data-step]')].filter(r => /none yet/.test(r.textContent)).map(r => r.dataset.step).join()`) === '22 2,14');
  check('Hands plays a step in 3D, with the person in the corner', await waitFor(`rooms.step && rooms.step.step === picked && reel.at > 0 && rooms.step.info.triangles > 50000 && document.querySelector('#ego-step video').videoWidth > 0`, 30000), await ev(`rooms.step ? rooms.step.info.triangles : 'no WebGL'`));
  check('CyberMimic says what it sends to and gets from CyberPhysics', /In parallel with CyberPhysics.*Sends policy rollouts.*Gets fitted contact parameters/.test(await ev(`document.getElementById('exchange').textContent`)),
        (await ev(`document.getElementById('exchange').textContent`)).slice(0, 90));
  await sleep(600);
  await shot('flow_mimic');
  await ev(`setHash('step-20')`);
  check('the list scrolls to the step on show', await waitFor(`(() => { const r = document.querySelector('#rows .on').getBoundingClientRect(), p = document.querySelector('#list .pane-b').getBoundingClientRect(); return r.top >= p.top - 1 && r.bottom <= p.bottom + 1; })()`, 4000));
  check('a step over the limit says that a person passed it before the agent reviewed it', /A person passed this step while the project ran/.test(await ev(`(document.querySelector('#inspb #review') || document.body).textContent`))
        && /passed by a person, reviewed by an agent/.test(await ev(`document.getElementById('proc').textContent`)) && /PASSED BY A PERSON · AGENT REVIEWED/.test(await ev(`document.querySelector('.statusbar').textContent`)));
  await ev(`document.querySelector('#rows [data-step="14"]').click()`);
  check('a step without a policy is shown as planned motion', await waitFor(`rooms.step.step === 14`, 15000) && /NO POLICY YET/.test(await ev(`document.getElementById('tagline').textContent`)) && /not passed/.test(await ev(`document.getElementById('proc').textContent`)));
  await ev(`document.getElementById('row-pinch').click()`);
  check('the pinch is drawn in 3D and can replay with the fitted friction', await waitFor(`document.body.dataset.twin === '3d' && location.hash === '#pinch'`, 15000)
        && await ev(`(() => { const c = document.getElementById('gl-dex'); return !!c && c.width > 200 && c.height > 200 && !document.getElementById('runs').hidden; })()`)
        && await ev(`(() => { document.querySelector('#runs [data-run="fit"]').click(); const r = document.body.dataset.run; document.querySelector('#runs [data-run="model"]').click(); return r; })()`) === 'fit');
  await ev(`document.querySelector('#views [data-view="body"]').click()`);
  check('Whole body shows four tasks and says that no policy drives them', await waitFor(`document.querySelector('#views a.on').dataset.view === 'body' && document.querySelectorAll('#rows [data-task]').length === 4`, 8000) && await ev(`document.querySelectorAll('#rows [data-task]').length`) === 4 && /NO POLICY/.test(await ev(`document.getElementById('tagline').textContent`))
        && await waitFor(`rooms.body && rooms.body.step === task.id + '-cyberdex' && reel.at > 0 && rooms.body.info.triangles > 200000`, 30000), await ev(`rooms.body ? rooms.body.info.triangles : 'no WebGL'`));
  check('Whole body keeps the time of the robot', await ev(`Math.abs(reel.length - rooms.body.seconds(reel.key)) < .01 && reel.length > 14`), await ev(`reel.length`));
  const body0 = JSON.parse(await ev(`(() => { const r = document.querySelector('#s-body canvas.room').getBoundingClientRect(); return JSON.stringify([r.left + r.width / 2, r.top + r.height / 3, rooms.body.camera.position.x]); })()`));
  await send('Input.dispatchMouseEvent', { type: 'mousePressed', x: body0[0], y: body0[1], button: 'left', clickCount: 1 });
  for (let i = 1; i <= 6; i++) await send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: body0[0] + i * 25, y: body0[1], button: 'left', buttons: 1 });
  await send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: body0[0] + 150, y: body0[1], button: 'left', clickCount: 1 });
  check('dragging turns the whole-body view, and it can be put back', await waitFor(`Math.abs(rooms.body.camera.position.x - (${body0[2]})) > .2 && !document.getElementById('reset').hidden`, 4000)
        && await ev(`(document.getElementById('reset').click(), !rooms.body.turned)`));
  await ev(`document.querySelector('#rows [data-task="chair"]').click()`);
  check('Whole body maps where the chair was put, and says that there is no trained result yet', await waitFor(`document.querySelectorAll('#moved circle').length === 14 && document.querySelectorAll('#moved circle.no').length === 2`, 8000) && /no trained result yet/.test(await ev(`document.getElementById('recipe').textContent`)));
  await shot('flow_mimic_moved');
  // Turned by 135 and 180 degrees the camera would be outside the room: it has to come closer. A picture of one colour is a wall.
  const spread = turn => ev(`(async () => { reel.play(false); rooms.body.reset(); const c = rooms.body.canvas, r = c.getBoundingClientRect(), o = { bubbles: true, pointerId: 1 }; c.setPointerCapture = () => {};
    c.dispatchEvent(new PointerEvent('pointerdown', { ...o, clientX: r.x, clientY: r.y })); c.dispatchEvent(new PointerEvent('pointermove', { ...o, clientX: r.x + ${turn} / .35, clientY: r.y })); c.dispatchEvent(new PointerEvent('pointerup', o));
    await new Promise(done => setTimeout(done, 1500)); const p = document.createElement('canvas').getContext('2d'); p.canvas.width = 64; p.canvas.height = 40; rooms.body.pose(reel.at + 1e-6); p.drawImage(c, 0, 0, 64, 40);
    const d = p.getImageData(0, 0, 64, 40).data, v = []; for (let i = 0; i < d.length; i += 4) v.push(d[i] + d[i + 1] + d[i + 2]); const m = v.reduce((a, b) => a + b) / v.length; rooms.body.reset(); return Math.round(Math.sqrt(v.reduce((a, b) => a + (b - m) ** 2, 0) / v.length)); })()`);
  const seen = [await spread(135), await spread(180)];
  check('turned all the way round, the camera stays in front of the walls', seen.every(s => s > 60), seen.join(' '));
  await ev(`document.getElementById('hold').click()`); await ev(`document.getElementById('hold').click()`);
  check('a run can be paused and goes on', await waitFor(`reel.playing && document.getElementById('hold').textContent === 'Pause'`, 4000) && await ev(`(document.getElementById('hold').click(), !reel.playing && document.getElementById('hold').textContent)`) === 'Play' && await ev(`(document.getElementById('hold').click(), reel.playing)`));
  await ev(`document.querySelector('#hands [data-hands="wuji2"]').click()`);
  check('the moved places belong to CyberDex only', await waitFor(`!document.getElementById('moved') && /not tested/.test(document.getElementById('proc').textContent)`, 8000));
  check('Whole body switches to the other pair of hands', await waitFor(`rooms.body.step === 'chair-wuji2'`, 15000));
  await sleep(400);
  await shot('flow_mimic_body');
  await ev(`document.querySelector('#views [data-view="chain"]').click()`);
  check('the Chain view of CyberMimic opens the 22 steps in order', await waitFor(`location.pathname === '/measure' && document.body.dataset.ready === 'measure'`, 30000), await ev(`location.pathname`));
  await send('Page.navigate', { url: BASE + '/mimic#chain' });
  check('the old address of the chain leads to the same view', await waitFor(`location.pathname === '/measure' && document.body.dataset.ready === 'measure'`, 30000), await ev(`location.pathname + location.hash`));

  await send('Page.navigate', { url: BASE + '/measure' });
  check('Chain loads', await waitFor(`document.body.dataset.ready === 'measure'`, 30000));
  check('Chain is a view of CyberMimic', await ev(`document.querySelector('header .stages a.on').id + ' ' + [...document.querySelectorAll('#views a')].map(a => a.dataset.view + (a.classList.contains('on') ? '*' : '')).join(',')`) === 'rail-mimic hands,body,chain*');
  check('Chain puts the person and CyberDex on one clock', await waitFor(`room && room.step === 1 && reel.at > .05 && room.info.triangles > 50000`, 30000), await ev(`room ? room.step + ' ' + reel.at : 'no WebGL'`));
  await ev(`document.querySelector('#strip [data-step="4"]').click()`);
  check('Chain goes to a step, with its error against the limit', await waitFor(`reel.key === 4 && room.step === 4 && location.search === '?step=4'`, 15000) && /^6\.0mm/.test(await ev(`document.querySelector('#result .big').textContent`)) && /automatic check/.test(await ev(`document.getElementById('result').textContent`)));
  const tile = JSON.parse(await ev(`(() => { const r = document.querySelector('#strip [data-step="4"]').getBoundingClientRect(); return JSON.stringify([r.x + r.width / 2, r.y + r.height / 2]); })()`));
  for (const type of ['mousePressed', 'mouseReleased']) await send('Input.dispatchMouseEvent', { type, x: tile[0], y: tile[1], button: 'left', clickCount: 1 });
  await waitFor(`reel.playing && reel.at > 0 && reel.at < .5`, 8000);
  for (const type of ['keyDown', 'keyUp']) await send('Input.dispatchKeyEvent', { type, key: ' ', code: 'Space', text: type === 'keyDown' ? ' ' : undefined, windowsVirtualKeyCode: 32 });
  check('Space pauses, also after a step was clicked', await waitFor(`!reel.playing && document.getElementById('play').textContent === 'Play'`, 3000));
  await ev(`document.getElementById('play').click()`);
  const turned = await ev(`(() => { const c = room.canvas, r = c.getBoundingClientRect(), o = { bubbles: true, pointerId: 1 }, was = room.camera.position.clone(); c.setPointerCapture = () => {};
    c.dispatchEvent(new PointerEvent('pointerdown', { ...o, clientX: r.x + 100, clientY: r.y + 100 })); c.dispatchEvent(new PointerEvent('pointermove', { ...o, clientX: r.x + 300, clientY: r.y + 100 })); c.dispatchEvent(new PointerEvent('pointerup', o));
    return new Promise(done => setTimeout(() => done(was.distanceTo(room.camera.position) > .1 && !document.getElementById('reset').hidden), 900)); })()`);
  check('dragging turns the 3D view and offers a way back', turned);
  check('Chain shows no stray null or object', await ev(`!/\\[object Object\\]|undefined|\\bnull\\b/.test(document.body.innerText)`));
  check('Chain fits the window without scrolling', await ev(`document.documentElement.scrollHeight <= innerHeight + 1 && document.documentElement.scrollWidth <= innerWidth + 1`));
  await sleep(400);
  await shot('flow_mimic_chain');
  await ev(`document.querySelector('#strip [data-step="2"]').click()`);
  check('Chain gives no error for a step without a policy', await waitFor(`reel.key === 2`, 15000) && /^—.*No policy yet/.test(await ev(`document.querySelector('#result .verdict').textContent`)) && /NO POLICY YET/.test(await ev(`document.getElementById('dex-tag').textContent`)));

  await send('Page.navigate', { url: BASE + '/pinch' });
  check('Pinch loads', await waitFor(`document.body.dataset.ready === 'measure' && /Pinch/.test(document.title)`, 30000));
  check('Pinch says the piece was not lifted', /not lifted|Not lifted|left behind|FAIL|failure/i.test(await ev(`document.getElementById('result').textContent`)), (await ev(`document.getElementById('result').textContent`)).slice(0, 90));
  check('Pinch is the first view of CyberPhysics', await ev(`document.querySelector('header .stages a.on').id + ' ' + [...document.querySelectorAll('#views a')].map(a => a.dataset.view + (a.classList.contains('on') ? '*' : '')).join(',')`) === 'rail-physics pinch*,recordings,attributes,inhand,diag');
  check('Pinch plots contact on a canvas', await ev(`(() => { const c = document.getElementById('plot'); return c.width > 200 && c.height > 100; })()`));
  check('Pinch shows the recording, the hand twin and CyberDex side by side', await waitFor(`document.getElementById('v-rec').readyState >= 2`, 15000) && await ev(`document.body.dataset.twin`) === '3d'
        && await ev(`['gl-twin', 'gl-dex'].every(id => { const c = document.getElementById(id); return !!c && c.width > 200 && c.height > 200; })`));
  check('Pinch reads the 11 glove sites as a raw signal', await ev(`document.querySelectorAll('#glove .g').length + ' ' + /raw/.test(document.querySelector('#glove h5').textContent)`) === '11 true');
  const masses = JSON.parse(await ev(`Promise.all(${JSON.stringify(SCENES)}.map(s => fetch('/api/physics/parameters?scene=' + s).then(r => r.json()))).then(d => { const m = d.flatMap(p => p.records.filter(r => r.name === 'mass'));
    return JSON.stringify({ all: m.length, prior: m.filter(r => r.kind === 'prior').length }); })`));
  check('Pinch files what it fitted under the labels of Objects, and counts the masses still assumed there', await waitFor(`!!document.getElementById('filed-open').dataset.masses`, 15000)
        && await ev(`[...document.querySelectorAll('#filed .origins em')].map(e => e.className.slice(2) + ':' + e.textContent).join() + ' ' + new URL(document.getElementById('filed').href).pathname + new URL(document.getElementById('filed').href).search`) === 'fit:Fit,prior:Prior,prior:Prior /physics/recordings?scene=plate&view=parameters'
        && await ev(`new URL(document.getElementById('next-study').href).pathname`) === '/slide'
        && new RegExp(`^${masses.prior} of ${masses.all} object masses in the ${SCENES.length} scenes`).test(await ev(`document.getElementById('filed-open').textContent`)), JSON.stringify(masses) + ' ' + await ev(`document.getElementById('filed-open').textContent.slice(0, 60)`));
  await sleep(600);
  await shot('flow_pinch');
  await ev(`document.querySelector('#runs [data-run="fit"]').click()`);
  check('Pinch replays with the fitted friction on request', await ev(`document.body.dataset.run + ' ' + document.querySelector('#runs .on').dataset.run`) === 'fit fit'
        && /friction 0\.7/.test(await ev(`document.getElementById('result').textContent`)), (await ev(`document.getElementById('result').textContent`)).slice(0, 90));
  await sleep(600);
  await shot('flow_pinch_fit');

  await send('Page.navigate', { url: BASE + '/fit' });
  check('Fit loads', await waitFor(`document.body.dataset.ready === 'fit'`, 30000));
  check('Fit stands under Pinch and fits the window', await ev(`[...document.querySelectorAll('#views a')].map(a => a.dataset.view + (a.classList.contains('on') ? '*' : '')).join(',') + ' ' + document.getElementById('crumb').dataset.page + ' ' + (document.documentElement.scrollHeight <= innerHeight + 1)`) === 'pinch*,recordings,attributes,inhand,diag fit true');
  const grid = JSON.parse(await ev(`fetch('/assets/scribe/scribe-fit.json').then(r => r.json()).then(f => JSON.stringify({ cells: f.grid.pad_friction.length * f.grid.mass_kg.length, starts: f.grid.starts, base: f.baseline.pad_friction, best: f.fitted.pad_friction }))`));
  check('Fit maps every cell of the grid', await ev(`document.querySelectorAll('#cells > *').length`) === grid.cells, JSON.stringify(grid));
  check('Fit states the before and after, and what is left for a policy', new RegExp(`friction ${grid.base} → ${grid.best}.*left for a policy`).test(await ev(`document.getElementById('delta').textContent`)), (await ev(`document.getElementById('delta').textContent`)).slice(0, 90));
  check('Fit says what it sends to CyberMimic', /In parallel with CyberMimic.*Sends fitted contact parameters/.test(await ev(`document.getElementById('exchange').textContent`)));

  await send('Page.navigate', { url: BASE + '/slide?t=3.42' });
  check('Plate slide loads', await waitFor(`document.body.dataset.ready === 'slide'`, 30000));
  check('Plate slide stands under Objects and fits the window', await ev(`[...document.querySelectorAll('#views a')].map(a => a.dataset.view + (a.classList.contains('on') ? '*' : '')).join(',') + ' ' + document.getElementById('crumb').dataset.page + ' ' + (document.documentElement.scrollHeight <= innerHeight + 1)`) === 'pinch,recordings*,attributes,inhand,diag slide true');
  const slide = JSON.parse(await ev(`fetch('/assets/physics/plate-slide.json').then(r => r.json()).then(d => JSON.stringify({ mu: d.fit.upstream.mu, n: d.samples.length, frames: d.clock.frames, step: d.clock.step_s, sim: d.fit.simulation, views: d.media.views,
    held: d.fit.upstream.held_out_mean_gap_m_s2, rows: d.samples.map(p => p.row) }))`));
  check('Plate slide shows the recording and the tracked plate from the same frame', await waitFor(`document.body.dataset.film === 'shown'`, 20000)
        && await ev(`['v-rec', 'v-twin'].map(id => { const c = document.getElementById(id), px = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let lit = 0; for (let i = 0; i < px.length; i += 4000) lit += px[i] > 24;
          return c.width + 'x' + c.height + (lit > 20 ? '' : ' dark'); }).join(' ')`) === `${slide.views.recorded[2]}x${slide.views.recorded[3]} ${slide.views.rebuilt[2]}x${slide.views.rebuilt[3]}`);
  const said = await ev(`document.getElementById('mu').textContent + ' | ' + document.querySelector('.hops').textContent + ' | ' + document.getElementById('replay').textContent + ' | ' + document.getElementById('say').textContent`);
  check('Plate slide states the fit, its samples and the replay as the file has them', said.startsWith(slide.mu.toFixed(2) + ' | ') && said.includes(`${slide.n} of ${slide.frames}`) && said.includes(`misses by ${slide.held.toFixed(2)} m/s²`)
        && said.includes(`${slide.sim.best_on_fit.toFixed(2)} · held out ${slide.sim.best_on_held_out.toFixed(2)}`) && said.includes(`off it ${Math.round(slide.sim.off_table_share * 100)} of 100 steps`)
        && said.includes(`hopping up to ${slide.sim.peak_hop_mm.toFixed(1)} mm`), said.slice(0, 120));
  check('Plate slide files its values under the labels of Objects', await ev(`[...document.querySelectorAll('#filed .origins em')].map(e => e.className.slice(2) + ':' + e.textContent).join() + ' ' + new URL(document.getElementById('filed').href).search + ' ' + new URL(document.getElementById('to-pinch').href).pathname`)
        === 'fit:Fit,prior:Prior,prior:Prior ?scene=plate&view=parameters /pinch');
  const under = Math.round(3.42 / slide.step);
  check('Plate slide marks the coasting sample under the playhead', slide.rows.includes(under) && await ev(`document.body.dataset.sample`) === String(under), String(under));
  await ev(`document.getElementById('play').click()`);
  await sleep(1600);
  check('Plate slide plays the film and the charts on one clock', await ev(`(() => { const t = parseFloat(document.getElementById('clock').textContent), film = document.getElementById('film'); return t > 3.9 && !film.paused && Math.abs(film.currentTime - t) < 0.3; })()`),
        await ev(`document.getElementById('clock').textContent + ' ' + document.getElementById('film').currentTime.toFixed(2)`));
  await ev(`document.getElementById('play').click()`);
  await shot('flow_slide');
  await sleep(600);
  await shot('flow_fit');

  await send('Page.navigate', { url: BASE + '/physics/recordings?scene=eggplant' });
  check('Objects opens the requested soft body', await waitFor(`document.body.dataset.ready === 'part-eggplant' && document.body.dataset.hand === 'CyberDex' && document.querySelector('#stage canvas')`, 30000));
  check('Objects is a view of CyberPhysics', await ev(`[...document.querySelectorAll('#views a')].map(a => a.dataset.view + (a.classList.contains('on') ? '*' : '')).join(',')`) === 'pinch,recordings*,attributes,inhand,diag');
  check('The hand passes fingertip registration', await ev(`Number(document.body.dataset.fkErrorMm) < 0.5`));
  check('The object catalog and the active component download are present', await ev(`document.querySelectorAll('#objects a').length === 45 && document.getElementById('object').href.endsWith('/assets/physics/live/entries/objects/eggplant.zip')`));
  await ev(`document.getElementById('lift').click()`);
  check('Lift engages a grasp', await waitFor(`document.getElementById('status').textContent === 'Grasp engaged'`, 5000));
  await ev(`document.getElementById('release').click()`);
  check('Releasing frees the body', await waitFor(`document.getElementById('status').textContent === 'Ready to grasp'`, 5000));
  await ev(`document.getElementById('ref').click()`);
  check('The original clip remains available on demand', await waitFor(`document.getElementById('video').readyState >= 2 && !!document.querySelector('#motion[data-ready=true] #trajectory canvas')`, 15000));
  await ev(`document.getElementById('live').click()`);
  await shot('flow_recordings');
  await send('Page.navigate', { url: BASE + '/physics/recordings?object=plate&view=simulation' });
  const plate = JSON.parse(await ev(`fetch('/api/physics/parameters?scene=plate').then(r => r.json()).then(p => JSON.stringify({ all: p.records.length, found: p.records.filter(r => r.kind === 'fit' || r.kind === 'measured').length,
    own: p.records.filter(r => r.asset === 'plate').length, ownFound: p.records.filter(r => r.asset === 'plate' && r.kind === 'fit').length, friction: p.records.filter(r => /friction/.test(r.name)).length,
    mass: p.records.filter(r => r.name === 'mass').length, massPrior: p.records.filter(r => r.name === 'mass' && r.kind === 'prior').length }))`));
  check('Objects says which values of the selected object come from the recording', await waitFor(`document.body.dataset.ready === 'simulation-plate' && document.querySelectorAll('#known div').length === ${plate.ownFound}`, 30000)
        && await ev(`document.getElementById('knownCount').textContent`) === `${plate.ownFound} of ${plate.own}`, JSON.stringify(plate));
  check('Objects marks the mass as assumed and the friction as fitted', await waitFor(`[...document.querySelectorAll('#benchValues i')].map(i => i.className).join() === 'k-prior,k-fit'`, 5000), await ev(`document.getElementById('benchValues').innerHTML.slice(0, 160)`));
  await ev(`document.getElementById('openPar').click()`);
  check('Parameters lists the values taken from the recording, each with its origin and evidence', await ev(`!document.getElementById('ledger').hidden && document.getElementById('lgLead').textContent`) === `${plate.found} of ${plate.all} values come from recordings`
        && await ev(`document.querySelectorAll('#lgList .lg-row').length + ' ' + [...document.querySelectorAll('#lgList .lg-row')].every(r => /^(fit|measured)$/.test(r.dataset.kind) && r.querySelector('.lg-why').textContent.length > 10)`) === `${plate.found} true`);
  const pinned = JSON.parse(await ev(`fetch('/assets/scribe/scribe-fit.json').then(r => r.json()).then(f => JSON.stringify({ base: f.baseline.pad_friction, best: f.fitted.pad_friction }))`));
  check('Parameters files the fingertip friction of the hand first, as fitted in Pinch', await waitFor(`!document.getElementById('lgStudy').hidden`, 5000)
        && await ev(`(() => { const r = document.querySelector('#lgStudy .lg-row'); return r.dataset.kind + ' ' + r.querySelector('.lg-val').textContent + ' ' + [...r.querySelectorAll('.lg-more a')].map(a => new URL(a.href).pathname).join(); })()`) === `fit ${pinned.base} → ≥ ${pinned.best} /pinch,/fit`,
        await ev(`document.querySelector('#lgStudy .lg-row').textContent.slice(0, 80)`));
  check('Parameters leads from the fitted friction of the plate to its study', await ev(`(() => { const r = document.querySelector('.lg-row[data-id="run.plate.plate.sliding_friction"]');
    return r.querySelector('.lg-study').textContent + ' ' + new URL(r.querySelector('.lg-more a').href).pathname + ' ' + document.querySelectorAll('#lgList .lg-study').length; })()`) === 'Study 01 /slide 2');
  await ev(`document.getElementById('lgOpenShow').click()`);
  check('Parameters marks the masses still assumed as open to the Pinch method', plate.massPrior > 0 && await ev(`(() => { const rows = [...document.querySelectorAll('#lgList .lg-row')];
    return rows.length + ' ' + rows.every(r => r.dataset.kind === 'prior' && !!r.querySelector('.lg-tag')) + ' ' + document.getElementById('lgOpen').textContent.slice(0, 6); })()`) === `${plate.massPrior} true ${plate.massPrior} of ${plate.mass}`,
        await ev(`document.getElementById('lgOpen').textContent.slice(0, 60)`));
  await ev(`document.querySelector('#lgKinds [data-origin="all"]').click()`);
  await ev(`(() => { const f = document.getElementById('lgFind'); f.value = ''; f.dispatchEvent(new Event('input')); })()`);
  check('Parameters can show every value of the run and open one', await ev(`document.querySelectorAll('#lgList .lg-row').length`) === plate.all
        && await ev(`(() => { const r = document.querySelector('#lgList .lg-row'); r.click(); return r.getAttribute('aria-expanded') + ' ' + getComputedStyle(r.querySelector('.lg-more')).display; })()`) === 'true block');
  await ev(`(() => { const f = document.getElementById('lgFind'); f.value = 'friction'; f.dispatchEvent(new Event('input')); })()`);
  check('Parameters can be searched by name', await ev(`document.querySelectorAll('#lgList .lg-row').length`) === plate.friction, plate.friction);
  await ev(`document.querySelector('#objects a[data-object="bread"]').click()`);
  check('Switching to bread loads the soft body', await waitFor(`document.body.dataset.ready === 'part-bread'`, 30000));
  await ev(`document.getElementById('par').click()`);
  check('The bread parameters are available', await waitFor(`!document.getElementById('ledger').hidden && / of 59 values/.test(document.getElementById('lgLead').textContent)`, 30000));
  await shot('flow_parameters');
  await ev(`document.getElementById('live').click()`);
  check('Interact brings the bench back', await ev(`document.getElementById('ledger').hidden && !document.getElementById('tools').hidden && document.getElementById('live').getAttribute('aria-pressed')`) === 'true');
  await ev(`document.querySelector('#objects a[data-object="ivory-chopstick"]').click()`);
  check('The chopstick opens close up', await waitFor(`document.body.dataset.ready === 'kitchen-chopstick16' && document.body.classList.contains('closeup')`, 60000));
  await ev(`document.getElementById('press').click()`);
  check('The hand takes the chopstick', await waitFor(`/Holding/i.test(document.getElementById('status').textContent)`, 20000));
  await shot('flow_closeup');
  await ev(`document.getElementById('recording').click()`);
  check('Capture and 3D motion start together', await waitFor(`!!document.querySelector('#motion[data-ready=true] #trajectory canvas') && +document.getElementById('motion').dataset.frame > 0`, 30000));
  await ev(`(() => { const seek = document.getElementById('motionSeek'); seek.value = 167; seek.dispatchEvent(new Event('input')); document.getElementById('gripReplay').click(); })()`);
  check('Grip follows both shafts at the selected time', await waitFor(`document.getElementById('motion').dataset.frame === '167' && document.getElementById('video').paused && document.getElementById('gripReplay').getAttribute('aria-pressed') === 'true'`, 10000));
  await ev(`document.querySelector('#objects a[data-object="key-ring"]').click()`);
  check('Changing objects releases the 3D recording', await waitFor(`document.body.dataset.ready === 'part-wire_ring' && !document.querySelector('#trajectory canvas')`, 60000));
  await ev(`document.getElementById('simulate').click()`);
  check('The key simulation is reachable from the object', await waitFor(`document.body.dataset.ready === 'simulation-key' && !document.body.classList.contains('closeup')`, 30000));

  // ---- the physics level: the screen holds with numpy and mujoco behind the server and without them ----
  await send('Page.navigate', { url: BASE + '/play?run=random-search&rung=3&start=0' });
  check('Play loads', await waitFor(`document.body.dataset.ready === 'play'`, 60000));
  const lvl = JSON.parse(await ev(`fetch('/api/play/level').then(r => r.json()).then(l => JSON.stringify({ of: l.score.of, live: !!l.physics_available, starter: l.starter.points, example: l.examples[0].points, first: l.baseline.points }))`));
  check('Play draws the score of the run on show, one cell per rollout', await ev(`document.querySelectorAll('#grid [data-cell]').length`) === lvl.of
        && await ev(`document.getElementById('points').firstChild.textContent + ' ' + document.querySelectorAll('#grid .c.ok').length`) === `${lvl.example} ${lvl.example}`, JSON.stringify(lvl));
  check('Play shows one rollout in 3D and says which of the three checks held', await waitFor(`document.body.dataset.twin === '3d' && document.querySelectorAll('#checks li').length === 3 && !document.getElementById('verdict-chip').hidden`, 30000),
        await ev(`document.getElementById('cell-chip').textContent + ' · ' + document.getElementById('verdict-chip').textContent`));
  const moving = JSON.parse(await ev(`(() => { const keep = rep.cell; rep.cell = { ...keep, ok: false, lifted: true, carried: true, placed: false, final_xy_mm: 8.8, final_speed_mm_s: 163.2 }; drawChecks();
    const out = [document.getElementById('verdict-chip').textContent, document.querySelector('#checks li:last-child em').textContent]; rep.cell = keep; drawChecks(); return JSON.stringify(out); })()`));
  check('Play says when a piece ends in place but is not at rest', moving[0] === 'NOT AT REST AT THE END' && moving[1] === 'moving at 163 mm/s, limit 20 mm/s', moving.join(' · '));
  check('Play says that it is a simulation, played now or recorded, and what stays open', /^(SIMULATED JUST NOW · THIS MACHINE|RECORDED SIMULATION)$/.test(await ev(`document.getElementById('kind-chip').textContent`)) && /^Open: /.test(await ev(`document.getElementById('open').textContent`))
        && await ev(`document.querySelectorAll('#side details.fold li').length`) > 0);
  await ev(`document.querySelector('#runs [data-run="reference"]').click()`);
  check('Play moves to the reference alone', await waitFor(`document.getElementById('points').firstChild.textContent === '${lvl.first}' && new URLSearchParams(location.search).get('run') === 'reference'`, 30000));
  if (lvl.live) {
    await ev(`document.getElementById('btn-score').click()`);
    check('Play scores the policy in the box, or says what to install', await waitFor(`document.getElementById('msg').dataset.state === 'ok' && document.getElementById('points').firstChild.textContent === '${lvl.starter}'`, 120000), await ev(`document.getElementById('msg').textContent.slice(0, 60)`));
  } else {
    check('Play scores the policy in the box, or says what to install', await ev(`!document.getElementById('btn-score') && /pip install numpy mujoco/.test(document.getElementById('yours').textContent)`), 'numpy and mujoco are not installed for this server');
  }
  check('Play says whether the public board is open', await waitFor(`['0', '1'].includes(document.getElementById('public').dataset.open)`, 20000)
        && await ev(`document.getElementById('public').dataset.open === '1' ? !!document.querySelector('#public table') && !document.getElementById('btn-public').hidden : document.getElementById('btn-public').hidden && /not open yet|could not be read/.test(document.getElementById('public').textContent)`), await ev(`document.getElementById('public').textContent.slice(0, 80)`));
  check('Play shows no stray null or object', await ev(`!/\\[object Object\\]|undefined|\\bNaN\\b|\\bnull\\b/.test(document.body.innerText)`));
  await sleep(600);
  await shot('flow_play');

  // ---- the first screen: one hand, one piece, one circle. Watching, judging again and running again are three things ----
  await send('Page.navigate', { url: BASE + '/try' });
  check('Try loads the challenge of this copy', await waitFor(`document.body.dataset.ready === 'try' && document.body.dataset.state === 'ok'`, 60000), await ev(`document.body.dataset.reason || ''`));
  check('Try starts with the grip that fails and holds the verdict back until the run was watched',
        await ev(`[document.body.dataset.run, document.body.dataset.verdict, document.getElementById('word').textContent, document.getElementById('circle-mm').disabled, document.getElementById('stricter').disabled, document.getElementById('checks').hidden].join(' ')`) === 'reference pending ? true true true',
        await ev(`[document.body.dataset.run, document.body.dataset.verdict, document.getElementById('word').textContent].join(' ')`));
  const ch = JSON.parse(await ev(`fetch('/api/play/challenge').then(r => r.json()).then(d => JSON.stringify({ id: d.default, ref: d.challenges.find(c => c.id === d.default).ref, cell: (c => c.condition.rung + '-' + c.condition.start)(d.challenges.find(c => c.id === d.default)),
    alone: (d.challenges.find(c => !c.pair) || {}).id || '', level: d.level }))`));
  check('Try asks one question and says that the hand on show is a recorded simulation', await ev(`[document.getElementById('question').textContent, document.querySelector('#lead .eyebrow').textContent, document.getElementById('kind-chip').textContent].join(' | ')`) === 'Can you get this piece inside the circle? | Give your AI a body. | RECORDED SIMULATION',
        await ev(`document.getElementById('kind-chip').textContent`));
  check('Try shows the hand in 3D, in one window, with nothing to fill in', await waitFor(`document.body.dataset.twin === '3d'`, 30000)
        && await ev(`!document.querySelector('form, textarea, input:not([type=range]):not([hidden])') && document.documentElement.scrollHeight <= innerHeight + 1 && !document.getElementById('cond-chip').hidden`), await ev(`document.documentElement.scrollHeight + ' / ' + innerHeight`));
  check('Try carries the logo and keeps the pipeline one link away', await ev(LOGO) && await ev(`document.getElementById('nav-how').getAttribute('href')`) === '/');
  await ev(`document.getElementById('skip').click()`);
  check('Try says why the first grip fails, with the three checks and where the piece was lost', await waitFor(`document.body.dataset.verdict === 'fail'`, 5000)
        && await ev(`[document.getElementById('word').textContent, document.querySelectorAll('#checks li').length, /not lifted/.test(document.getElementById('why').textContent), !document.getElementById('lost').hidden, document.getElementById('another').classList.contains('nudge')].join(' ')`) === 'FAIL 3 true true true',
        await ev(`document.getElementById('why').textContent.slice(0, 90)`));
  check('a failed grip is offered one next step, another grip, and the main button is that step', await ev(`[document.body.dataset.outcome, document.body.dataset.action, document.getElementById('another').textContent, document.getElementById('next').textContent].join(' | ')`) === 'failed | grip | Try another grip | Next: the same task, from the same start, with another grip.',
        await ev(`document.body.dataset.outcome + ' | ' + document.getElementById('next').textContent`));
  await ev(`document.getElementById('locate').click()`);
  check('the moment the run fails is marked on the track, and one click stands on it', await ev(`(() => { const t = document.getElementById('lost'), k = Number(t.dataset.step);
    return !t.hidden && k > 0 && k < rep.steps && Math.abs(s - k * rep.step_s) < 1e-9 && document.body.dataset.located === String(k) && document.body.dataset.playing === '0' && document.body.dataset.verdict === 'fail'
      && /^At \\d+\\.\\d s the recording has the piece \\d+ mm up\\. In this run it is /.test(document.getElementById('where').textContent); })()`), await ev(`document.getElementById('where').textContent.slice(0, 110)`));
  check('a possible cause is marked as a guess, what was measured is listed, and what a run does not sample is listed as not available', await ev(`(() => { const g = document.getElementById('guess'); document.getElementById('explain').open = true;
    return [!g.hidden && g.querySelector('.chip').textContent, /It rests on .+\\. Nothing in the run measures why\\.$/.test(g.textContent), document.getElementById('where').dataset.check, document.querySelectorAll('#facts li').length > 2,
      [...document.querySelectorAll('#gone li')].map(li => li.dataset.field).join(',')].join(' | '); })()`) === 'A GUESS · NOT MEASURED | true | lifted | true | pad_slip,friction_margin,turn_by_step,joint_torque',
        await ev(`document.getElementById('guess').textContent.slice(0, 140)`));
  check('two grips are put side by side only after both were watched', await ev(`!document.getElementById('versus').hidden && document.getElementById('compare').disabled && /Watch both grips to the end first/.test(document.getElementById('compare-note').textContent)`));
  await ev(`document.getElementById('another').click()`);
  check('Try another grip plays the other recorded rollout of the same cell', await waitFor(`document.body.dataset.run === 'random-search' && document.body.dataset.playing === '1'`, 15000)
        && await ev(`[location.search, document.body.dataset.verdict, document.body.dataset.source].join(' ')`) === `?c=${ch.ref}&run=random-search pending recorded`, await ev(`location.search`));
  await ev(`document.getElementById('skip').click()`);
  check('the other grip passes, and the page lists that the hand moved twice', await waitFor(`document.body.dataset.verdict === 'pass'`, 5000)
        && await ev(`[...document.querySelectorAll('#log li')].map(li => li.dataset.kind + ':' + li.querySelector('b').textContent + ':' + li.querySelector('em').textContent).join(' | ')`) === 'run:The hand moved:FAIL | run:The hand moved:PASS',
        await ev(`[...document.querySelectorAll('#log li')].map(li => li.dataset.kind + ':' + li.querySelector('em').textContent).join(' | ')`));
  check('a grip that passes where the last one failed is said as better, as one cell and not the skill, with one way on', await ev(`[document.body.dataset.outcome, document.body.dataset.action, document.getElementById('another').textContent].join(' | ')`) === 'improved | stricter | Make it stricter: 20 mm'
        && await ev(`(t => /^Better: this grip passes where the last one failed/.test(t) && /One cell of the level passes\\. That is not the skill\\./.test(t))(document.getElementById('next').textContent)`)
        && await ev(`document.getElementById('lost').hidden && document.getElementById('where').hidden`), await ev(`document.getElementById('next').textContent`));
  await ev(`document.getElementById('compare').click()`);
  const side = JSON.parse(await ev(`JSON.stringify({ on: document.body.dataset.compare, rows: document.querySelectorAll('#versus-table tr').length, head: [...document.querySelectorAll('#versus-table th')].map(t => t.textContent).join(','),
    verdict: [...document.querySelectorAll('#versus-verdict td')].map(t => t.textContent).join(','), cells: document.querySelectorAll('#versus-table tr:not(#versus-verdict) td + td').length,
    held: [...document.querySelectorAll('#versus-table tr:not(#versus-verdict) td + td')].every(t => t.firstChild.textContent.length > 2 && /^(needs|limit|circle) /.test(t.querySelector('small').textContent)),
    chip: document.getElementById('ghost-chip').hidden ? '' : document.getElementById('ghost-chip').textContent, ghost: twin.ghost.material.visible })`));
  check('side by side shows what each grip measured next to what it is held against, on one clock', side.on === '1' && side.rows === 5 && side.head === 'Check,Grip 1,Grip 2 · on show' && side.verdict === 'Verdictofficial circle,FAIL,PASS'
        && side.cells === 6 && side.held && side.chip === 'OUTLINE · THE PIECE UNDER GRIP 1 · SAME CLOCK' && side.ghost === true, JSON.stringify(side));
  await ev(`document.getElementById('compare').click()`);
  check('the comparison is taken off again and the outline goes with it', await ev(`[document.body.dataset.compare, document.getElementById('versus-table').hidden, document.getElementById('ghost-chip').hidden, twin.ghost.material.visible].join(' ')`) === '0 true true false');
  const held = await ev(`JSON.stringify([s, document.body.dataset.playing, document.body.dataset.run, document.body.dataset.source, document.getElementById('clock').textContent, performance.getEntriesByType('resource').filter(r => !/\/api\/events/.test(r.name)).length])`);
  await ev(`document.getElementById('stricter').click(); document.getElementById('stricter').click()`);
  check('a stricter circle judges the same run again: the verdict changes, the hand does not move and nothing is asked for',
        await ev(`[document.body.dataset.circle, document.body.dataset.verdict, document.body.dataset.official, document.getElementById('word').textContent, document.getElementById('official-word').textContent, document.getElementById('kind-chip').textContent].join(' ')`) === '10 fail pass FAIL PASS RECORDED SIMULATION'
        && await ev(`JSON.stringify([s, document.body.dataset.playing, document.body.dataset.run, document.body.dataset.source, document.getElementById('clock').textContent, performance.getEntriesByType('resource').filter(r => !/\/api\/events/.test(r.name)).length])`) === held, held);
  check('the page says that only the standard changed', await ev(`document.getElementById('circle-note').textContent`) === 'Only the standard changed. The hand did not move.'
        && await ev(`(li => li.dataset.kind + ':' + li.querySelector('b').textContent + ':' + li.querySelector('em').textContent + ':' + /Circle 40 → 10 mm, same run judged again/.test(li.textContent))(document.querySelector('#log li:last-child'))`) === 'standard:The hand did not move:FAIL:true'
        && await ev(`!document.getElementById('official').hidden && /Your circle changes no score/.test(document.getElementById('official').textContent) && /your circle · 10 mm/.test(document.getElementById('ring-label').textContent)`),
        await ev(`document.querySelector('#log li:last-child').textContent`));
  check('a run that fails only under the visitor\'s circle is not called a failure of the level, and the next step is one that can do better: a search inside a budget, or a link where nothing can simulate', await ev(`[document.body.dataset.outcome, document.body.dataset.action, document.getElementById('another').textContent].join(' | ')`) === (lvl.live ? 'your-standard | agent | Let a search try: allow 300 simulations' : 'your-standard | share | Copy a link to this challenge')
        && /^No recorded grip passes your 10 mm circle\. The level itself still passes this run\./.test(await ev(`document.getElementById('next').textContent`)), await ev(`document.getElementById('next').textContent`));
  await ev(`document.getElementById('reset').click()`);
  check('one click puts the circle of the level back', await ev(`[document.body.dataset.circle, document.body.dataset.verdict, document.getElementById('official').hidden, document.getElementById('reset').disabled, document.body.dataset.changes, document.getElementById('circle-val').textContent].join(' ')`) === '40 pass true true 2 40 mm · official',
        await ev(`document.body.dataset.circle + ' ' + document.body.dataset.changes`));
  check('the slider judges at any radius, on either side of where the piece came to rest', await ev(`(() => { const i = document.getElementById('circle-mm'), at = Math.ceil(rep.cell.final_xy_mm), out = [];
    for (const mm of [at - 1, at + 1]) { i.value = mm; i.dispatchEvent(new Event('input')); out.push(document.body.dataset.circle === String(mm) && document.body.dataset.verdict); }
    document.getElementById('reset').click(); return out.join(' ') + ' ' + document.body.dataset.circle; })()`) === 'fail pass 40');
  check('Try shows no stray null or object', await ev(`!/\\[object Object\\]|undefined|\\bNaN\\b|\\bnull\\b/.test(document.body.innerText)`));
  await sleep(400);
  await shot('flow_try');
  // ---- the main button is the one next step, and a link hands the challenge on ----
  const fresh = `try { setPlaying(false); localStorage.removeItem('cyberstudio.try'); localStorage.removeItem('cyberstudio.lite'); sessionStorage.clear(); } catch (e) {}`;
  const link = `${BASE}/try?c=${ch.ref}&run=random-search&circle=10&from=link`;
  const counted = JSON.parse(await ev(`fetch('/api/events').then(r => r.text())`));
  await ev(`document.getElementById('another').click()`);
  const step20 = await ev(`[document.body.dataset.circle, document.body.dataset.verdict, document.body.dataset.outcome, document.getElementById('another').textContent].join(' | ')`);
  await ev(`document.getElementById('another').click()`);
  const step10 = await ev(`[document.body.dataset.circle, document.body.dataset.verdict, document.body.dataset.outcome, document.getElementById('another').textContent].join(' | ')`);
  check('the main button walks the next steps: stricter, stricter, then a search inside a budget', step20 === '20 | pass | passed | Make it stricter: 10 mm' && step10 === '10 | fail | your-standard | ' + (lvl.live ? 'Let a search try: allow 300 simulations' : 'Copy a link to this challenge'), step20 + ' / ' + step10);
  check('the way to the level and the way to the workspace hold the grip and the circle on show', await ev(`['to-play', 'to-workspace'].map(id => (a => a.pathname + a.search)(document.getElementById(id))).join(' ')`) === `/play?c=${ch.ref}&run=random-search&circle=10 /workspace?c=${ch.ref}&run=random-search&circle=10`,
        await ev(`document.getElementById('to-workspace').getAttribute('href')`));
  // The public copy is not asked from a test. Its answer is put in its place: first as out of reach, then as holding this version.
  await ev(`(() => { const f = window.fetch; window.__public = 'missing'; window.__copied = [];
    window.fetch = (u, o) => String(u) !== C.links.public_list ? f(u, o) : window.__public === 'missing' ? Promise.reject(new Error('out of reach')) : f('/api/play/challenge');
    Object.defineProperty(navigator.clipboard, 'writeText', { configurable: true, value: async t => { window.__copied.push(t); } }); })()`);
  await ev(`document.getElementById('copy').click()`);
  check('the link holds the cell, the grip and the circle, and a link that opens on this machine only is said to be that', await waitFor(`document.getElementById('copy-note').dataset.copied === '1'`, 8000)
        && await ev(`[document.getElementById('link').textContent, window.__copied[0], document.getElementById('copy-note').dataset.where, /^Copied\\. It opens on this machine only/.test(document.getElementById('copy-note').textContent), /There is no link to hand to another person yet\\.$/.test(document.getElementById('copy-note').textContent)].join(' ')`) === `${link} ${link} machine true true`,
        await ev(`document.getElementById('link').textContent + ' · ' + document.getElementById('copy-note').textContent.slice(0, 60)`));
  await ev(`window.__public = 'held'; document.getElementById('copy').click()`);
  check('when the public copy holds this version of the challenge the link opens there, for anyone', await waitFor(`document.getElementById('copy-note').dataset.where === 'public'`, 8000)
        && await ev(`(t => /^https:\\/\\/[^/]+\\/CyberStudio\\/try\\/$/.test(C.links.public.split('?')[0]) && t === C.links.public.split('?')[0] + '?c=${ch.ref}&run=random-search&circle=10&from=link' && window.__copied[1] === t
          && /^Copied\\. It opens the public copy of this screen/.test(document.getElementById('copy-note').textContent))(document.getElementById('link').textContent)`), await ev(`document.getElementById('link').textContent`));
  await ev(`window.__public = 'missing'; Object.defineProperty(navigator.clipboard, 'writeText', { configurable: true, value: () => Promise.reject(new Error('not allowed')) }); document.getElementById('copy').click()`);
  check('where copying is not allowed the link is selected, to be copied by hand', await waitFor(`document.getElementById('copy-note').dataset.copied === '0' && document.getElementById('copy-note').dataset.where === 'machine'`, 8000)
        && await ev(`getSelection().toString() === document.getElementById('link').textContent && document.activeElement.id === 'link' && /^Copying was not allowed here\\. The link is selected: copy it by hand\\./.test(document.getElementById('copy-note').textContent)`),
        await ev(`document.getElementById('copy-note').textContent.slice(0, 70)`));
  check('the page says what it counts and where that stays', await ev(`/counted in a file on this machine and sent nowhere/.test(document.getElementById('count').textContent) && document.getElementById('to-events').getAttribute('href') === '/api/events' && Events.where === 'local'`));
  if (lvl.live) {
    await ev(`document.getElementById('again').click()`);
    check('Try runs the grip again on this machine, or says that it cannot', await waitFor(`document.body.dataset.source === 'computed' && ['0', '1'].includes(document.getElementById('again-note').dataset.same)`, 120000)
          && await ev(`[document.getElementById('kind-chip').textContent, document.body.dataset.run, document.querySelector('#log li:last-child').dataset.kind, /Simulated here just now/.test(document.getElementById('again-note').textContent)].join(' | ')`) === 'SIMULATED JUST NOW · THIS MACHINE | random-search | computed | true',
          await ev(`document.getElementById('again-note').textContent.slice(0, 120)`));
  } else {
    check('Try runs the grip again on this machine, or says that it cannot', await ev(`!document.getElementById('again') && /cannot run a new one/.test(document.getElementById('here-say').textContent)`), 'numpy and mujoco are not installed for this server');
  }
  // ---- a copied link in a browser that kept nothing: the state of the link on show, and what is changed there is the visitor's own ----
  await ev(fresh);
  await send('Page.navigate', { url: link });
  check('a copied link opens the same grip under the same circle, and says that it was sent', await waitFor(`document.body.dataset.ready === 'try' && document.body.dataset.state === 'ok'`, 60000)
        && await ev(`[document.body.dataset.relay, document.body.dataset.run, document.body.dataset.circle, document.body.dataset.verdict, document.getElementById('relay').dataset.kind, document.getElementById('relay').dataset.same,
          /^Sent to you\\. The link holds .+, under a 10 mm circle\\./.test(document.getElementById('relay').textContent), document.getElementById('ring-label').textContent].join(' ')`) === '1 random-search 10 pending link 1 true circle of the link · 10 mm',
        await ev(`document.getElementById('relay').textContent.slice(0, 90)`));
  await ev(`document.getElementById('skip').click()`);
  await waitFor(`document.body.dataset.verdict === 'fail'`, 5000);
  await ev(`document.getElementById('reset').click()`);
  check('what the visitor changes is their own: the page says so, and the address still holds what was sent', await ev(`[document.body.dataset.circle, document.body.dataset.verdict, document.getElementById('relay').dataset.same, /^Yours now\\. This differs from what you were sent\\./.test(document.getElementById('relay').textContent), location.search].join(' ')`)
        === `40 pass 0 true ?c=${ch.ref}&run=random-search&from=link&sent=random-search~10`, await ev(`location.search`));
  await sleep(900);   // a change is counted once it has come to rest
  await send('Page.navigate', { url: await ev(`location.href`) });
  check('a refresh keeps both: the visitor\'s own state on show, and the way back to what was sent', await waitFor(`document.body.dataset.ready === 'try' && document.body.dataset.state === 'ok' && document.body.dataset.verdict === 'pass'`, 60000)
        && await ev(`[document.body.dataset.circle, document.getElementById('relay').dataset.same, !!document.getElementById('to-sent')].join(' ')`) === '40 0 true', await ev(`document.getElementById('relay').textContent.slice(0, 60)`));
  await ev(`document.getElementById('to-sent').click()`);
  check('one click goes back to what was sent', await waitFor(`document.getElementById('relay').dataset.same === '1'`, 5000)
        && await ev(`[document.body.dataset.circle, document.body.dataset.run, document.body.dataset.verdict, location.search].join(' ')`) === `10 random-search fail ?c=${ch.ref}&run=random-search&circle=10&from=link&sent=random-search~10`, await ev(`location.search`));
  const told = JSON.parse(await ev(`fetch('/api/events').then(r => r.text())`)), more = name => told.counts[name] - counted.counts[name];
  check('the local app counted these steps in its own file: three links copied, one link opened, one challenge taken up', told.schema === 'cyberstudio.events/v1' && more('share') === 3 && more('relay_open') === 1 && more('relay_change') === 1
        && more('first_choice') >= 1 && more('retry') >= 1 && more('result_viewed') >= 3 && told.sessions > counted.sessions && told.events - counted.events === ['first_choice', 'result_viewed', 'retry', 'share', 'relay_open', 'relay_change', 'resume', 'restart'].reduce((n, k) => n + more(k), 0),
        JSON.stringify(Object.fromEntries(Object.keys(told.counts).map(k => [k, more(k)]))));
  check('an event holds a name and values from fixed lists, and nothing else', await ev(`Events.log.length > 0 && Events.log.every(e => Object.keys(e).every(k => ['name', 'page', 'mode', 'session', 'challenge', 'version', 'run', 'circle_mm', 'source', 'relay', 'after', 'verdict'].includes(k)))`),
        await ev(`JSON.stringify(Events.log[Events.log.length - 1])`));

  // ---- the last visit is kept in this browser, and can be dropped ----
  await ev(`setPlaying(false)`);
  await send('Page.navigate', { url: BASE + '/try' });
  check('the first screen with no link opens the last visit kept in this browser, and promises nothing across devices', await waitFor(`document.body.dataset.ready === 'try' && document.body.dataset.state === 'ok'`, 60000)
        && await ev(`[document.getElementById('relay').dataset.kind, document.body.dataset.run, document.body.dataset.circle, document.body.dataset.verdict, document.body.dataset.relay,
          /^Last time in this browser\\. .+, under a 10 mm circle: FAIL\\./.test(document.getElementById('relay').textContent), /Kept in this browser only, not in an account, and not on your other devices\\./.test(document.getElementById('relay').textContent)].join(' ')`) === 'resume random-search 10 fail 0 true true',
        await ev(`document.getElementById('relay').textContent.slice(0, 100)`));
  await ev(`document.getElementById('go-on').click()`);
  check('Continue goes on with it', await ev(`document.getElementById('relay').hidden + ' ' + document.body.dataset.circle + ' ' + document.body.dataset.run`) === 'true 10 random-search');
  await send('Page.navigate', { url: BASE + '/try' });
  await waitFor(`document.body.dataset.ready === 'try' && !!document.getElementById('start-over')`, 60000);
  await ev(`document.getElementById('start-over').click()`);
  check('Start over opens the first visit again', await waitFor(`document.body.dataset.ready === 'try' && document.body.dataset.state === 'ok' && document.body.dataset.run === 'reference' && document.getElementById('relay').hidden`, 60000)
        && await ev(`[location.search, document.body.dataset.circle, document.body.dataset.verdict].join(' ')`) === `?c=${ch.ref}&run=reference 40 pending`, await ev(`location.search`));
  const kept = JSON.parse(await ev(`fetch('/api/events').then(r => r.text())`));
  check('going on and starting over are counted too', kept.counts.resume - counted.counts.resume === 1 && kept.counts.restart - counted.counts.restart === 1, `${kept.counts.resume - counted.counts.resume} ${kept.counts.restart - counted.counts.restart}`);
  await ev(`setPlaying(false); localStorage.setItem('cyberstudio.try', JSON.stringify({ c: '${ch.id}@00000000', run: 'reference', circle: 20, known: true, ok: false }))`);
  await send('Page.navigate', { url: BASE + '/try' });
  check('a visit kept from another version of the level is not carried over, and the page says why', await waitFor(`document.body.dataset.ready === 'try' && document.body.dataset.state === 'ok'`, 60000)
        && await ev(`[document.getElementById('relay').dataset.kind, document.body.dataset.run, document.body.dataset.circle, /^A fresh start\\. Your last visit was on version 00000000 of this level\\. This copy has version /.test(document.getElementById('relay').textContent)].join(' ')`) === 'stale reference 40 true',
        await ev(`document.getElementById('relay').textContent.slice(0, 100)`));
  await ev(`document.getElementById('stale-ok').click()`);
  check('the note about the old visit goes away when it was read', await ev(`document.getElementById('relay').hidden`));

  // ---- reduced motion, the keyboard, and a browser that cannot draw in 3D ----
  await send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-reduced-motion', value: 'reduce' }] });
  await ev(fresh);
  await send('Page.navigate', { url: `${BASE}/try?c=${ch.ref}` });
  check('with reduced motion the verdict is on the page at once, with no run to sit through', await waitFor(`document.body.dataset.ready === 'try' && document.body.dataset.state === 'ok' && document.body.dataset.verdict === 'fail'`, 60000)
        && await ev(`document.body.dataset.playing === '0' && Math.abs(s - W) < 1e-9 && !document.getElementById('skip') && document.body.dataset.twin === '3d'`), await ev(`s + ' / ' + W`));
  await send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-reduced-motion', value: '' }] });
  await ev(fresh);
  await send('Page.navigate', { url: `${BASE}/try?c=${ch.ref}` });
  await waitFor(`document.body.dataset.ready === 'try' && document.body.dataset.state === 'ok' && document.body.dataset.playing === '1'`, 60000);
  const press = (key, shift = false) => ev(`document.body.dispatchEvent(new KeyboardEvent('keydown', { key: ${JSON.stringify(key)}, shiftKey: ${shift}, bubbles: true, cancelable: true }))`);
  await press(' ');
  const paused = await ev(`document.body.dataset.playing`);
  await press('Home'); await press('ArrowRight'); await press('ArrowRight', true);
  const stepped = await ev(`Math.round(s / rep.step_s)`);
  await press('ArrowLeft');
  const back = await ev(`Math.round(s / rep.step_s) + ' ' + document.body.dataset.verdict`);
  await press('End');
  check('the run is driven from the keyboard: space, Home, the arrows, End', paused === '0' && stepped === 11 && back === '10 pending'
        && await ev(`(t => document.body.dataset.verdict === 'fail' && t.getAttribute('role') === 'slider' && t.tabIndex === 0 && / seconds$/.test(t.getAttribute('aria-valuetext')) && Number(t.getAttribute('aria-valuenow')) === Number(t.getAttribute('aria-valuemax')))(document.getElementById('track'))`),
        `${paused} ${stepped} ${back}`);
  const quiet = errors.length;
  const blind = await send('Page.addScriptToEvaluateOnNewDocument', { source: `(() => { const get = HTMLCanvasElement.prototype.getContext; HTMLCanvasElement.prototype.getContext = function (kind, ...rest) { return /webgl/.test(kind) ? null : get.call(this, kind, ...rest); }; })()` });
  await ev(fresh);
  await send('Page.navigate', { url: `${BASE}/try?c=${ch.ref}` });
  check('a browser that cannot draw in 3D gets pictures of the same recorded run, and the page says how many and under which circle', await waitFor(`document.body.dataset.ready === 'try' && document.body.dataset.state === 'ok' && document.body.dataset.twin === 'pictures'`, 60000)
        && await waitFor(`document.getElementById('still').naturalWidth > 0`, 10000)
        && await ev(`[!document.getElementById('still').hidden, document.getElementById('notice').hidden, stills.runs.reference.files.length >= 8, document.getElementById('kind-chip').textContent === 'RECORDED SIMULATION · ' + stills.runs.reference.files.length + ' PICTURES · ' + stills.circle_mm + ' MM CIRCLE', /^Pictures of the recorded run: /.test(document.getElementById('still').alt)].join(' ')`) === 'true true true true true',
        await ev(`document.body.dataset.twin + ' ' + document.getElementById('kind-chip').textContent`));
  await ev(`document.getElementById('skip').click()`);
  check('the pictures follow the clock, and the verdict and the numbers are those of the run', await waitFor(`document.body.dataset.verdict === 'fail'`, 5000)
        && await ev(`(f => new URL(document.getElementById('still').src).pathname === new URL(f[f.length - 1], location.href).pathname && document.querySelectorAll('#checks li').length === 3 && !document.getElementById('lost').hidden)(stills.runs.reference.files)`), await ev(`document.getElementById('still').src`));
  await shot('flow_try_pictures');
  await send('Page.removeScriptToEvaluateOnNewDocument', { identifier: blind.identifier });
  for (let i = errors.length - 1; i >= quiet; i--) if (/WebGL/i.test(errors[i])) errors.splice(i, 1);   // the 3D library says that it found no WebGL: that is the case under test
  await ev(fresh);
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 2, mobile: true });
  await send('Page.navigate', { url: `${BASE}/try?c=${ch.ref}&run=random-search` });
  check('Try holds on a phone: nothing wider than the window, the hand in the first screen, the next step in reach', await waitFor(`document.body.dataset.ready === 'try' && document.body.dataset.state === 'ok' && document.body.dataset.run === 'random-search'`, 60000)
        && await ev(`(() => { const hand = document.getElementById('s-dex').getBoundingClientRect(), next = document.getElementById('another').getBoundingClientRect();
          return document.documentElement.scrollWidth <= innerWidth && hand.top >= 0 && hand.bottom <= innerHeight && hand.height > 200 && next.width > 200 && next.height >= 44; })()`),
        await ev(`document.documentElement.scrollWidth + ' / ' + innerWidth`));
  await shot('flow_try_phone');
  await ev(`document.getElementById('skip').click()`);
  await waitFor(`document.body.dataset.verdict === 'pass'`, 5000);
  await sleep(900);
  check('on a phone the verdict stands whole above the main button when it comes', await ev(`(() => { const v = document.getElementById('verdict').getBoundingClientRect(), b = document.getElementById('another').getBoundingClientRect(); return v.top >= 0 && v.bottom <= b.top && b.bottom <= innerHeight; })()`),
        await ev(`(() => { const v = document.getElementById('verdict').getBoundingClientRect(), b = document.getElementById('another').getBoundingClientRect(); return [v.top, v.bottom, b.top, b.bottom, innerHeight].map(Math.round).join(' '); })()`));
  await ev(`document.getElementById('switch').click()`);
  await waitFor(`document.body.dataset.run === 'reference' && document.body.dataset.playing === '1'`, 15000);
  await sleep(900);
  check('on a phone switching the grip brings the hand back into view', await ev(`(r => r.top >= 0 && r.bottom <= innerHeight)(document.getElementById('s-dex').getBoundingClientRect())`), await ev(`(r => Math.round(r.top) + ' ' + Math.round(r.bottom))(document.getElementById('s-dex').getBoundingClientRect())`));
  await ev(`document.getElementById('skip').click()`);
  await waitFor(`document.body.dataset.verdict === 'fail'`, 5000);
  await ev(`window.fetch = (f => (u, o) => String(u) === C.links.public_list ? Promise.reject(new Error('out of reach')) : f(u, o))(window.fetch); document.getElementById('compare').click(); document.getElementById('copy').click()`);
  await waitFor(`!!document.getElementById('copy-note').dataset.copied`, 8000);
  check('on a phone the comparison and the link stay inside the window', await ev(`document.body.dataset.compare === '1' && !document.getElementById('link').hidden && document.documentElement.scrollWidth <= innerWidth
    && ['versus-table', 'link', 'verdict', 'send', 'circle'].every(id => (r => r.left >= 0 && r.right <= innerWidth + .5)(document.getElementById(id).getBoundingClientRect()))`), await ev(`document.documentElement.scrollWidth + ' / ' + innerWidth`));
  await shot('flow_try_phone_compare');
  await ev(fresh);
  await send('Page.navigate', { url: `${BASE}/try?c=${ch.ref}&lite=1` });
  check('low-power drawing draws one pixel per pixel, and turning it off is remembered', await waitFor(`document.body.dataset.ready === 'try' && document.body.dataset.state === 'ok' && document.body.dataset.twin === '3d'`, 60000)
        && await ev(`[document.body.dataset.lite, view.renderer.getPixelRatio(), devicePixelRatio, document.getElementById('lite').textContent].join(' ')`) === '1 1 2 Turn it off'
        && await ev(`(() => { document.getElementById('lite').click(); return [document.body.dataset.lite, view.renderer.getPixelRatio(), localStorage.getItem('cyberstudio.lite'), document.getElementById('prefs').textContent].join(' '); })()`) === '0 2 0 Low-power drawing is off. Turn it on',
        await ev(`document.body.dataset.lite + ' ' + view.renderer.getPixelRatio() + ' ' + document.getElementById('prefs').textContent`));
  await ev(fresh);
  await send('Emulation.clearDeviceMetricsOverride');
  await send('Page.navigate', { url: `${BASE}/try?c=${ch.id}@00000000` });
  check('a link made with another version of the level is refused and not replaced by another task', await waitFor(`document.body.dataset.ready === 'try'`, 30000)
        && await ev(`[document.body.dataset.state, document.body.dataset.reason, document.getElementById('try').hidden, document.getElementById('refused').hidden, /This copy has version/.test(document.getElementById('refused-why').textContent), document.getElementById('refused-open').getAttribute('href'), !document.querySelector('#s-dex canvas')].join(' ')`) === 'refused version true false true /try true',
        await ev(`document.getElementById('refused-why').textContent.slice(0, 120)`));
  await send('Page.navigate', { url: `${BASE}/try?c=${ch.level}-0-0` });
  check('a cell this copy holds no rollout of is refused too', await waitFor(`document.body.dataset.ready === 'try'`, 30000) && await ev(`document.body.dataset.state + ' ' + document.body.dataset.reason`) === 'refused cell');
  if (ch.alone) {
    await send('Page.navigate', { url: `${BASE}/try?c=${ch.alone}` });
    check('a cell with one rollout says that there is no comparison and offers no second grip', await waitFor(`document.body.dataset.ready === 'try' && document.body.dataset.state === 'ok'`, 60000)
          && await ev(`document.getElementById('another').hidden && /no comparison to show/.test(document.getElementById('run-now').textContent)`), await ev(`document.getElementById('run-now').textContent.slice(0, 100)`));
  }
  await send('Page.navigate', { url: `${BASE}/try?c=${ch.ref}&run=no-such-run` });
  check('a run the link names and this copy lacks is said, and the task stays the same', await waitFor(`document.body.dataset.ready === 'try' && document.body.dataset.state === 'ok'`, 60000)
        && await ev(`document.body.dataset.run + ' ' + !document.getElementById('notice').hidden + ' ' + /holds no rollout of it/.test(document.getElementById('notice').textContent)`) === 'reference true true');
  await ev(`document.getElementById('skip').click(); document.getElementById('another').click()`);
  await waitFor(`document.body.dataset.run === 'random-search'`, 15000);
  await ev(`location.href = document.getElementById('to-play').href`);
  check('the full level opens on the cell and the run of the challenge', await waitFor(`document.body.dataset.ready === 'play' && !!document.querySelector('#grid .c.on')`, 60000)
        && await ev(`document.querySelector('#grid .c.on').dataset.cell + ' ' + (new URLSearchParams(location.search).get('run'))`) === `${ch.cell} random-search`, await ev(`location.search`));
  check('Play keeps the challenge in its address and offers the way back and the way on', await ev(`[new URLSearchParams(location.search).get('c'), document.body.dataset.challenge, document.getElementById('cell-links').dataset.c, ...['to-try', 'to-workspace'].map(id => (a => a.pathname + a.search)(document.getElementById(id)))].join(' ')`)
        === `${ch.ref} ${ch.id} ${ch.id} /try?c=${ch.ref}&run=random-search /workspace?c=${ch.ref}&run=random-search`, await ev(`location.search`));
  const away = await ev(`(() => { const b = [...document.querySelectorAll('#grid .c:not(.on):not(.off)')].find(b => !dares.challenges.some(c => c.condition.rung + '-' + c.condition.start === b.dataset.cell)); if (!b) return 'none';
    b.click(); return [new URLSearchParams(location.search).get('c'), !!document.getElementById('cell-links'), document.body.dataset.challenge].join(' '); })()`);
  await ev(`document.querySelector('#grid .c[data-cell="${ch.cell}"]').click()`);
  check('another cell is no longer that challenge, and the cell of the challenge is one again', away === ' false ' && await ev(`[new URLSearchParams(location.search).get('c'), !!document.getElementById('to-try'), document.querySelector('#grid .c.on').dataset.cell].join(' ')`) === `${ch.ref} true ${ch.cell}`, away);
  await ev(`location.href = document.getElementById('to-try').href`);
  const there = await waitFor(`document.body.dataset.ready === 'try' && document.body.dataset.state === 'ok' && document.body.dataset.run === 'random-search'`, 60000) && await ev(`location.search`) === `?c=${ch.ref}&run=random-search`;
  await ev(`setPlaying(false); location.href = document.getElementById('to-play').href`);
  check('from the level to the first screen and back, the cell and the grip stay the same', there && await waitFor(`document.body.dataset.ready === 'play' && !!document.querySelector('#grid .c.on')`, 60000)
        && await ev(`(q => [document.querySelector('#grid .c.on').dataset.cell, q.get('run'), q.get('c')].join(' '))(new URLSearchParams(location.search))`) === `${ch.cell} random-search ${ch.ref}`, await ev(`location.search`));
  await send('Page.navigate', { url: `${BASE}/play?c=${ch.ref}&run=random-search&circle=20` });
  check('a circle of the visitor\'s own goes along through Play, which says that it judges with the circle of the level', await waitFor(`document.body.dataset.ready === 'play' && !!document.getElementById('cell-links')`, 60000)
        && await ev(`[/Your 20 mm circle goes along\\. This screen judges with the 40 mm circle of the level\\.$/.test(document.getElementById('cell-links').textContent), (a => a.pathname + a.search)(document.getElementById('to-try')), new URLSearchParams(location.search).get('circle')].join(' ')`) === `true /try?c=${ch.ref}&run=random-search&circle=20 20`,
        await ev(`document.getElementById('cell-links').textContent.slice(-90)`));

  // ---- the challenge carried to the workspace: shown as what it is, with the way back, and nothing started in its place ----
  await send('Page.navigate', { url: `${BASE}/workspace?c=${ch.ref}&run=random-search&circle=20` });
  check('the workspace shows the challenge that was carried there, with the way back', await waitFor(`document.getElementById('carried') && document.getElementById('carried').dataset.state === 'carried'`, 30000)
        && await ev(`[document.getElementById('carried').dataset.c, /your 20 mm circle$/.test(document.getElementById('carried-what').textContent), /did not start it in place of this challenge\\. Here the chat does seven things on it: reproduce, explain, improve, compare, keep, undo, stop\\./.test(document.getElementById('carried-say').textContent),
          ...['carried-play', 'carried-try'].map(id => (a => a.pathname + a.search)(document.getElementById(id)))].join(' ')`) === `${ch.id} true true /play?c=${ch.ref}&run=random-search&circle=20 /try?c=${ch.ref}&run=random-search&circle=20`,
        await ev(`document.getElementById('carried').textContent.slice(0, 120)`));
  await waitFor(`/Ready/.test(document.getElementById('stage-status').textContent)`, 30000);
  const spent = await ev(`fetch('/api/state?body=' + encodeURIComponent(currentBody)).then(r => r.json()).then(d => JSON.stringify([d.budget_spent_usd, d.active_skill, (d.practice_runs || []).length]))`);
  await ev(`sendChat('try the other grip on this piece')`);
  check('asked for the challenge, the chat says that this task cannot be run here, and nothing was run', await ev(`(t => /Nothing was run\\./.test(t) && t.includes('${ch.ref}'))(document.getElementById('chat-list').lastElementChild.textContent)`)
        && await ev(`fetch('/api/state?body=' + encodeURIComponent(currentBody)).then(r => r.json()).then(d => JSON.stringify([d.budget_spent_usd, d.active_skill, (d.practice_runs || []).length]))`) === spent, await ev(`document.getElementById('chat-list').lastElementChild.textContent.slice(0, 140)`));
  check('the workspace with a carried challenge still fits the window', await ev(`document.documentElement.scrollHeight <= innerHeight + 1 && document.documentElement.scrollWidth <= innerWidth + 1`), await ev(`document.documentElement.scrollHeight + ' / ' + innerHeight`));
  await shot('workspace_carried');
  if (lvl.live) {   // the grip and the circle that came along are what a task asked for here aims at
    const nextC = `document.getElementById('carried-next')`, lastC = `document.getElementById('chat-list').lastElementChild.textContent`;
    await ev(`document.querySelector('#quick-chips [data-intent="improve"]').click()`);
    check('Improve in the workspace plans for the grip and the circle that were carried there: one budget, and nothing has started', await waitFor(`${nextC}.dataset.state === 'grant'`, 15000)
        && await ev(`[[...${nextC}.querySelectorAll('button')].map(b => b.dataset.rollouts).join(','), /inside the 20 mm circle/.test(${lastC}), /Starts from: run random-search/.test(${lastC}), /Nothing was run\\./.test(${lastC})].join(' ')`) === '300 true true true'
        && await ev(`fetch('/api/play/task?c=${ch.ref}').then(r => r.json()).then(d => d.running === null)`) === true
        && await ev(`fetch('/api/state?body=' + encodeURIComponent(currentBody)).then(r => r.json()).then(d => JSON.stringify([d.budget_spent_usd, d.active_skill, (d.practice_runs || []).length]))`) === spent, await ev(`${lastC}.slice(0, 220)`));
  }
  await send('Page.navigate', { url: `${BASE}/workspace?c=${ch.id}@00000000` });
  check('a link the workspace cannot open is said as it is, and nothing is put in its place', await waitFor(`document.getElementById('carried') && document.getElementById('carried').dataset.state === 'refused'`, 30000)
        && await ev(`/This copy has version/.test(document.getElementById('carried-why').textContent) && document.getElementById('carried-play').getAttribute('href') === '/play' && !document.getElementById('carried-try')`), await ev(`document.getElementById('carried').textContent.slice(0, 120)`));
  await send('Page.navigate', { url: `${BASE}/play?c=${ch.id}@00000000` });
  check('Play refuses a link made with another version of the level', await waitFor(`document.body.dataset.ready === 'play'`, 30000)
        && await ev(`document.body.dataset.refused + ' ' + document.getElementById('refused-open').getAttribute('href') + ' ' + !document.getElementById('notice').hidden + ' ' + !document.querySelector('#grid')`) === 'version /play true true', await ev(`document.getElementById('notice').textContent.slice(0, 100)`));
  // ---- the explanation leads to the frame: an address can stand on the step where a run breaks ----
  const why = JSON.parse(await ev(`fetch('/api/play/explain?c=${ch.ref}&run=reference').then(r => r.text())`));
  await send('Page.navigate', { url: BASE + why.frame.open });
  check('the explanation of a run gives an address that opens the first screen on the step where it breaks', why.simulations === 0 && why.causes.every(c => c.status === 'guess') && why.frame.open === `/try?c=${ch.ref}&run=reference&at=${why.first_violation.step}`
        && await waitFor(`document.body.dataset.ready === 'try' && document.body.dataset.located === '${why.first_violation.step}'`, 60000)
        && await ev(`[document.body.dataset.playing, document.body.dataset.verdict, document.getElementById('where').dataset.check].join(' ')`) === `0 fail ${why.first_violation.check}`, await ev(`document.body.dataset.located + ' ' + document.body.dataset.verdict`));
  // ---- a task with a budget: allowed once, shown while it runs, found again after a refresh, stopped, gone on with, and kept or not ----
  await send('Page.navigate', { url: `${BASE}/try?c=${ch.ref}` });
  await waitFor(`document.body.dataset.ready === 'try' && document.body.dataset.state === 'ok'`, 60000);
  if (await ev(`document.body.dataset.live`) === '1') {
    const J = async expr => JSON.parse(await ev(`Promise.resolve(${expr}).then(v => JSON.stringify(v))`));
    const post = (url, body) => `fetch('${url}', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(${JSON.stringify(body)}) }).then(r => r.json())`;
    const latest = () => J(`fetch('/api/play/task?c=${ch.ref}').then(r => r.json())`);
    const card = `document.getElementById('agent').dataset`, text = id => `document.getElementById('${id}').textContent`;
    // A home that was used before starts from the version of the level, with no result on the card.
    await ev(`(async () => { for (let i = 0; i < 20; i++) if (!(await ${post('/api/play/undo', { c: ch.ref })}).kept.changed) break; })()`);
    const had = await latest(), tasks0 = JSON.parse(await ev(`fetch('/api/events').then(r => r.text())`)).counts;
    if (had.task) { await ev(`agentAsk()`); await waitFor(`!!document.getElementById('agent-again')`, 10000); await ev(`document.getElementById('agent-again').click()`); }
    check('before anything is allowed the card says the goal, what may change and the budgets, and nothing has started',
      await waitFor(`${card}.state === 'idle' && !!document.getElementById('agent-start') && !document.getElementById('agent-start').disabled`, 15000)
        && await ev(`[${text('agent-state')}, /^Goal: the piece inside the \\d+ mm circle of the level in this cell, lifted and carried\\. May change: the grip only, and only where the wrist is at the release\\. Starts from: the person's grasp, copied as it is\\.$/.test(${text('agent-plan')}),
          [...document.querySelectorAll('#agent-budgets button')].map(b => b.dataset.rollouts + (b.getAttribute('aria-pressed') === 'true' ? '*' : '')).join(','), ${text('agent-start')}, /Nothing runs before you allow it/.test(${text('agent-fine')}), !document.getElementById('agent').hidden].join(' | ')`)
          === 'WAITING FOR YOUR OK | true | 300* | Allow 300 simulations and start | true | true'
        && (t => (t.task ? t.task.id : null) === (had.task ? had.task.id : null) && t.kept.run === 'reference' && t.running === null)(await latest()), await ev(`document.getElementById('agent').textContent.slice(0, 160)`));
    check('the card opens on the search of this cell and names its target: the circle and the grip on show', await ev(`[${card}.mode, ${text('agent-target')},
          [...document.querySelectorAll('#agent-modes button')].map(b => b.textContent + (b.getAttribute('aria-pressed') === 'true' ? '*' : '')).join(','), /^c-[0-9a-f]{16}$/.test(plan.context_id), plan.minimum, plan.objective, plan.controller, plan.spend.most].join(' | ')`)
          === 'cell | Target 40 mm, the circle of the level · Grip 1 | Solve my challenge*,Improve across the grid | true | 168 | cell_v1 | search | 288', await ev(text('agent-target')));
    // This round searches the whole grid, the way a request without a circle does.
    await ev(`document.querySelector('#agent-modes [data-mode="grid"]').click()`);
    check('the other way to search is one press away, and the plan is asked again for it', await waitFor(`${card}.mode === 'grid' && plan.key === planKey() && plan.mode === 'grid' && plan.minimum === 200 && plan.objective === 'grid_v1'
          && document.querySelector('#agent-modes [data-mode="grid"]').getAttribute('aria-pressed') === 'true'`, 10000)
        && await ev(`[[...document.querySelectorAll('#agent-budgets button')].map(b => b.dataset.rollouts).join(','), /May change: the grip only\\. Starts from/.test(${text('agent-plan')})].join(' ')`) === '300,600,1500 true', await ev(`${card}.mode + ' ' + plan.mode`));
    await ev(`document.querySelector('#agent-budgets [data-rollouts="600"]').click()`);
    const label = await ev(text('agent-start'));
    // Two clicks in one moment, and the same request sent once more by hand: one task.
    await ev(`(b => { b.click(); b.click(); })(document.getElementById('agent-start'))`);
    const started = await waitFor(`${card}.state === 'running' && /^t-[0-9a-f]{10}$/.test(${card}.task)`, 15000), tid = await ev(`${card}.task`);
    const twice = await J(post('/api/play/task', { c: ch.ref, rollouts: 900 }));
    check('one grant starts one task, and a second request for the same challenge gets that task back', label === 'Allow 600 simulations and start' && started && twice.task.id === tid && twice.task.deduped === true && twice.task.grant.rollouts === 600
        && await ev(`[new RegExp('^Task ${tid} · started from this page · budget 600 simulations$').test(${text('agent-who')}), ${text('agent-state')}, !!document.getElementById('agent-stop'), /Closing the page does not stop it/.test(${text('agent-runs-in')})].join(' ')`) === 'true RUNNING true true',
        await ev(`document.getElementById('agent').textContent.slice(0, 200)`));
    check('while it runs the card says how much of the budget is used', await waitFor(`/^[1-9]\\d* of 600 simulations used · \\d+ candidates? tried · /.test(${text('agent-progress')}) && parseFloat(document.getElementById('agent-bar').style.width) > 0`, 45000), await ev(text('agent-progress')));   // the first measurement is 63 simulations, slow on a busy machine
    await send('Page.navigate', { url: `${BASE}/try?c=${ch.ref}` });
    check('after a refresh the page finds the same task again', await waitFor(`document.body.dataset.ready === 'try' && ${card}.task === '${tid}' && ${card}.state !== 'idle'`, 60000), await ev(`${card}.state + ' ' + ${card}.task`));
    const ended = await waitFor(`${card}.state !== 'running' && ${card}.state !== 'idle'`, 90000), done = (await latest()).task, sp = done.spent;
    check('the task ends by itself and says why, what it cost and what it found: the goal is met, and nothing was overwritten', ended && done.id === tid && done.state === 'completed' && done.exit === 'goal_reached'
        && sp.rollouts <= 600 && sp.rollouts === sp.baseline + sp.search + sp.goal_checks + sp.recheck && sp.recheck > 0 && done.baseline.verdict.ok === false && done.best.verdict.ok === true && (await latest()).kept.run === 'reference'
        && await ev(`[${text('agent-state')}, /^The goal is met/.test(${text('agent-exit')}), [...document.querySelectorAll('#agent-table tr')].map(r => [...r.children].map(c => c.firstChild.textContent).join('>')).join(' '),
          ${text('agent-cost')}.includes('Used ${sp.rollouts} of 600 simulations: ${sp.baseline} for the first measurement, ${sp.search + sp.goal_checks} for candidates, ${sp.recheck} for the final check.'), /^Not kept yet\\. Nothing was overwritten/.test(${text('agent-kept')})].join(' | ')`)
          === `DONE | true | Measured>Before>After This cell>FAIL>PASS First check that fails>${done.baseline.first_violation.name}>None Whole grid>${done.baseline.points} of ${done.baseline.of}>${done.best.points} of ${done.best.of} | true | true`,
        `${done.state} ${done.exit} ` + await ev(`document.getElementById('agent').textContent.slice(0, 200)`));
    check('the result names the first check that fails before and after, and offers to keep the new version, or to try again', await ev(`[[...document.getElementById('agent-first').children].map(c => c.firstChild.textContent).join('>'),
          ['agent-keep', 'agent-undo', 'agent-again'].map(id => (b => b ? b.textContent : '-')(document.getElementById(id))).join(',')].join(' | ')`)
          === `First check that fails>${done.baseline.first_violation.name}>None | Keep the new version,-,Try again`, await ev(`document.getElementById('agent-first').textContent`));
    if (done.result.lost.length) {
      await ev(`document.getElementById('agent-lost-toggle').click()`);
      check('the cells the new version lost are listed, each with its friction and its start', await ev(`document.querySelectorAll('#agent-lost li').length`) === done.result.lost.length
          && await ev(`[...document.querySelectorAll('#agent-lost li')].every(li => /^friction \\d\\.\\d\\d · start \\d · passed before, fails now$/.test(li.textContent))`), await ev(text('agent-lost')));
    }
    await ev(`document.getElementById('agent-watch').click()`);
    await waitFor(`document.body.dataset.run === '${done.best.run}' && document.body.dataset.playing === '1'`, 20000);
    await ev(`finish()`);
    check('the version it found is watched like a grip: simulated on this machine, judged by the same checks, in the address', await ev(`[document.body.dataset.run, document.body.dataset.source, document.body.dataset.verdict, document.getElementById('kind-chip').textContent,
          /^The grip the search found\\. Same start, same fingertips, same rules\\. Simulated on this machine just now\\./.test(document.getElementById('run-now').textContent), location.search].join(' | ')`)
          === `${done.best.run} | computed | pass | SIMULATED JUST NOW · THIS MACHINE | true | ?c=${ch.ref}&run=${done.best.run}`, await ev(`document.getElementById('run-now').textContent`));
    await ev(`document.getElementById('copy').click()`);
    check('a link to a grip that was found here is said to open on this machine only', await waitFor(`document.getElementById('copy-note').dataset.where === 'found'`, 10000) && await ev(`/this grip was found here, and no other copy holds it/.test(${text('copy-note')})`), await ev(text('copy-note')));
    await ev(`document.getElementById('switch').click()`);
    check('from the found grip one click goes back to a recorded one', await waitFor(`document.body.dataset.run === 'reference' && document.body.dataset.source === 'recorded'`, 20000), await ev(`document.body.dataset.run`));
    await ev(`setPlaying(false); document.getElementById('agent-keep').click()`);
    check('keeping the new version is a choice, and it can be taken back', await waitFor(`${card}.kept === '${done.best.run}' && /^Kept: this is the version of this challenge now\\. A task that names no grip starts from it/.test(${text('agent-kept')}) && !document.getElementById('agent-keep') && !!document.getElementById('agent-undo')`, 10000)
        && (await latest()).kept.previous === 'reference', await ev(text('agent-kept')));
    await ev(`document.getElementById('agent-undo').click()`);
    check('one step back restores the version from before, and the new one is not deleted', await waitFor(`${card}.kept === 'reference' && !!document.getElementById('agent-keep') && !document.getElementById('agent-undo')`, 10000)
        && await ev(`fetch('/api/play/replay?run=${done.best.run}&rung=${ch.cell.split('-')[0]}&start=${ch.cell.split('-')[1]}').then(r => r.json()).then(d => d.verdict.ok)`) === true, await ev(`${card}.kept`));
    await shot('try_task_done');
    // The link of a task opens the same trial: the same challenge, the card of that task, the grip it found.
    await send('Page.navigate', { url: BASE + done.open });
    check('the link of a task opens the same trial, not a file', done.open === `/try?c=${ch.ref}&task=${tid}` && await waitFor(`document.body.dataset.ready === 'try' && document.body.dataset.task === '${tid}' && ${card}.pinned === '${tid}' && ${card}.task === '${tid}'`, 60000)
        && await ev(`[document.body.dataset.run, new URLSearchParams(location.search).get('task'), !!document.getElementById('agent-first')].join(' ')`) === `${done.best.run} ${tid} true`, await ev(`document.body.dataset.run + ' ' + location.search`));
    await ev(`setPlaying(false)`);
    // A result as a file for another machine: exported, read, played again. Nothing is sent and nothing in it is run.
    await send('Page.setDownloadBehavior', { behavior: 'deny' }).catch(() => {});
    await ev(`packExport()`);
    check('a result is exported as a challenge package, and the page says that nothing was sent', await waitFor(`!!document.getElementById('pack').dataset.exported`, 90000)
        && await ev(`[/^pinch-\\d-\\d\\.[0-9a-f]{12}\\.challenge\\.zip$/.test(document.getElementById('pack').dataset.exported), /your browser saved it on this machine/.test(${text('pack-note')}), /Nothing was sent: hand it on yourself/.test(${text('pack-note')}),
          /\\b(was|were|is|been) (sent|submitted|uploaded)\\b/.test(${text('pack-note')}.replace('Nothing was sent', ''))].join(' ')`) === 'true true true false', await ev(text('pack-note')));
    await ev(`(async () => { const out = await post('/api/play/pack', { c: C.ref, run: 'reference' }); handed = { name: out.name, data: out.data_base64 }; await packCheck(false); })()`);
    check('a package that was handed over is read first, and nothing is played before it is asked', await waitFor(`document.getElementById('pack').dataset.checked === 'not_checked'`, 60000)
        && await ev(`[document.getElementById('pack-result').dataset.reason, /^NOT CHECKED YET\\. /.test(${text('pack-result')}), ${text('pack-rerun')}, [...document.querySelectorAll('#pack-steps li')].map(li => li.dataset.step + ':' + li.dataset.ok).join(',')].join(' | ')`)
          === 'not_asked | true | Play it again here · 63 simulations | files:true,version:true,conditions:true,policy:true,rerun:null', await ev(text('pack-result')));
    await ev(`document.getElementById('pack-rerun').click()`);
    check('played again here, a run that fails reproduces as a failure', await waitFor(`document.getElementById('pack').dataset.checked === 'reproduced'`, 90000)
        && await ev(`/^REPRODUCED\\. .*A run that fails is a result too/.test(${text('pack-result')}) && /^\\/try\\?c=/.test(document.getElementById('pack-watch').getAttribute('href'))`), await ev(text('pack-result')));
    await ev(`(async () => { handed = { name: 'notes.challenge.zip', data: btoa('hello') }; await packCheck(false); })()`);
    check('a file that is not a package is refused in words, and nothing is run', await waitFor(`document.getElementById('pack').dataset.checked === 'refused'`, 30000)
        && await ev(`[document.getElementById('pack-result').dataset.reason, /^CANNOT BE CHECKED\\. This is not a challenge package\\..* Nothing was run\\.$/.test(${text('pack-result')})].join(' ')`) === 'not_a_package true', await ev(text('pack-result')));
    await shot('try_pack');
    // Another round: stopped by hand, gone on with, stopped again.
    // A task starts from the grip on show. The grip the first task found already meets the goal, so Grip 1 goes back on show.
    await ev(`choose(C.runs[0])`);
    await waitFor(`document.body.dataset.run === 'reference'`, 20000);
    await ev(`setPlaying(false); document.getElementById('agent-again').click()`);
    await waitFor(`${card}.state === 'idle' && !!document.getElementById('agent-start') && !!document.getElementById('agent-back')`, 10000);
    await ev(`document.querySelector('#agent-modes [data-mode="grid"]').click()`);
    await waitFor(`plan.key === planKey() && plan.mode === 'grid' && plan.start.run === 'reference'`, 10000);
    await ev(`document.querySelector('#agent-budgets [data-rollouts="1500"]').click(); document.getElementById('agent-start').click()`);
    const second = await waitFor(`${card}.state === 'running' && ${card}.task !== '${tid}'`, 15000), tid2 = await ev(`${card}.task`);
    await waitFor(`/^[1-9]\\d* of 1500 simulations used/.test(${text('agent-progress')})`, 20000);
    await shot('try_task_running');
    await ev(`document.getElementById('agent-stop').click()`);
    const halted = await waitFor(`${card}.state === 'stopped'`, 60000), stopped = (await latest()).task;
    check('Stop ends the task, keeps what it finished and says how much of the grant is left', second && halted && stopped.id === tid2 && stopped.exit === 'stopped' && stopped.can_resume === true && stopped.left === 1500 - stopped.spent.rollouts
        && await ev(`[${text('agent-state')}, /^Stopped by hand after ${stopped.spent.rollouts} of 1500 simulations/.test(${text('agent-exit')}), ${text('agent-resume')}].join(' | ')`) === `STOPPED | true | Go on with the ${stopped.left} left`, await ev(`document.getElementById('agent').textContent.slice(0, 200)`));
    await ev(`document.getElementById('agent-resume').click()`);
    const again = await waitFor(`${card}.state === 'running' && ${card}.task === '${tid2}'`, 15000);
    // The second stop is given from the keyboard: Stop is a button in the order of Tab, and Enter presses it.
    const key = async (k, vk, text) => { for (const type of ['keyDown', 'keyUp']) await send('Input.dispatchKeyEvent', { type, key: k, code: k, text: type === 'keyDown' ? text : undefined, windowsVirtualKeyCode: vk }); };
    const onStop = await ev(`(b => { b.focus(); return document.activeElement === b && b.tagName === 'BUTTON' && b.tabIndex === 0 && !b.disabled; })(document.getElementById('agent-stop'))`);
    await key('Enter', 13, '\r');
    check('Stop is a button the keyboard reaches, and Enter presses it', onStop && await waitFor(`${card}.state === 'stopped' || (b => !b || b.disabled)(document.getElementById('agent-stop'))`, 5000), String(onStop));
    const rested = await waitFor(`${card}.state !== 'running'`, 60000), after = (await latest()).task;
    check('a stopped task goes on inside the same grant: the same task, and what was spent before still counts', again && rested && after.id === tid2 && after.resumes === 1 && after.grant.rollouts === 1500 && after.spent.rollouts >= stopped.spent.rollouts && after.spent.rollouts <= 1500,
        `${after.state} ${after.exit} ${after.spent.rollouts}`);
    const tasks1 = JSON.parse(await ev(`fetch('/api/events').then(r => r.text())`)).counts;
    check('the local app counted two tasks allowed, one result kept and the stops', tasks1.task_start - tasks0.task_start === 2 && tasks1.task_keep - tasks0.task_keep === 1 && tasks1.task_stop - tasks0.task_stop >= 1
        && await ev(`Events.log.filter(e => e.name.startsWith('task_')).every(e => Object.keys(e).every(k => ['name', 'page', 'mode', 'session', 'challenge', 'version', 'run', 'circle_mm', 'source', 'relay', 'exit'].includes(k)))`),
        JSON.stringify(Object.fromEntries(Object.keys(tasks1).filter(k => k.startsWith('task_')).map(k => [k, tasks1[k] - tasks0[k]]))));
    // ---- the moment no recorded grip passes: one press lets a search try this cell, this circle, this grip ----
    let last3 = tid2;
    {
    // A search here may only shift the wrist at the release. Grip 1 lets the piece go before that, so the page first names the grip that only misses the circle.
    await ev(fresh);
    await send('Page.navigate', { url: `${BASE}/try?c=${ch.ref}&run=random-search&circle=10` });
    await waitFor(`document.body.dataset.ready === 'try' && document.body.dataset.state === 'ok' && document.body.dataset.run === 'random-search'`, 60000);
    await ev(`finish()`);
    await ev(`choose(C.runs[0])`);
    await waitFor(`document.body.dataset.run === 'reference' && document.body.dataset.playing === '1'`, 20000);
    await ev(`finish()`);
    check('a grip that fails before the release is not handed to the search: the main button goes back to the grip that only misses the circle', await waitFor(`document.body.dataset.action === 'closer'`, 10000)
        && await ev(`[document.body.dataset.verdict, document.getElementById('another').textContent, /may only shift the wrist at the release/.test(document.getElementById('next').textContent), /Nothing is switched before you choose it\\./.test(document.getElementById('next').textContent)].join(' | ')`)
          === 'fail | Go back to Grip 2: it only misses the circle | true | true', await ev(`document.body.dataset.action + ' ' + document.getElementById('another').textContent + ' / ' + document.getElementById('next').textContent`));
    await ev(`document.getElementById('another').click()`);
    check('one press goes back to that grip, and from there the search is on offer', await waitFor(`document.body.dataset.run === 'random-search' && document.body.dataset.playing === '1'`, 20000) && (await ev(`finish()`), true)
        && await waitFor(`document.body.dataset.action === 'agent' && document.getElementById('another').textContent === 'Let a search try: allow 300 simulations'`, 10000), await ev(`document.body.dataset.action + ' ' + document.getElementById('another').textContent`));
    await ev(fresh);
    await send('Page.navigate', { url: `${BASE}/try?c=${ch.ref}&run=random-search&circle=10&hand=1` });
    await waitFor(`document.body.dataset.ready === 'try' && document.body.dataset.state === 'ok' && document.body.dataset.run === 'random-search'`, 60000);
    await ev(`finish()`);
    // The card still holds the result of the task before. "Try again" puts the plan for what is on the page there.
    await waitFor(`!!document.getElementById('agent-again') || !!document.getElementById('agent-start')`, 15000);
    await ev(`(b => b && b.click())(document.getElementById('agent-again'))`);
    check('a challenge carried here from a copy that cannot simulate opens on its grip and its circle, and the main button offers a search inside a budget',
      await waitFor(`document.body.dataset.verdict === 'fail' && document.body.dataset.action === 'agent' && plan && plan.key === planKey()`, 15000)
        && await ev(`[document.body.dataset.circle, document.body.dataset.outcome, document.getElementById('another').textContent, ${card}.mode, ${text('agent-target')}, /^Goal: the piece inside your 10 mm circle in this cell, lifted and carried\\. May change: the grip only, and only where the wrist is at the release\\. Starts from: the grip on show \\(Grip 2\\)\\.$/.test(${text('agent-plan')})].join(' | ')`)
          === '10 | carried | Let a search try: allow 300 simulations | cell | Your target 10 mm · Official 40 mm · Grip 2 | true', await ev(`document.getElementById('another').textContent + ' · ' + ${text('agent-target')}`));
    // A plan that answers late is for a circle the page no longer shows. It is dropped.
    await ev(`(() => { const f = window.fetch; window.__late = 0; window.__lateDone = 0;
      window.fetch = (u, o) => !/task\\/plan.*circle_mm=20/.test(String(u)) ? f(u, o) : (window.__late++, new Promise(r => setTimeout(r, 1500)).then(() => f(u, o)).finally(() => setTimeout(() => { window.__lateDone++; }, 0))); })()`);
    await ev(`setCircle(20)`);
    const asked20 = await waitFor(`window.__late >= 1`, 10000);
    await ev(`setCircle(10)`);
    const back20 = await waitFor(`window.__lateDone >= 1`, 10000);
    await sleep(600);
    check('a plan that answers late for a circle the page no longer shows does not take the place of the plan on the page', asked20 && back20
        && await ev(`[document.body.dataset.circle, plan.goal.circle_mm, plan.key === planKey(), plan.context_id, ${text('agent-target')}, document.getElementById('another').textContent].join(' | ')`)
          === `10 | 10 | true | ${await ev(`plan.context_id`)} | Your target 10 mm · Official 40 mm · Grip 2 | Let a search try: allow 300 simulations`
        && /^c-[0-9a-f]{16}$/.test(await ev(`plan.context_id`)) && await ev(`plan.goal.circle_mm`) === 10, await ev(`plan.goal.circle_mm + ' ' + ${text('agent-target')}`));
    // The grip is changed while the plan for it is on its way. The buttons that would start a task are held, and
    // back on the grip the page left, the plan of that grip is the one that counts: the late answer changes nothing.
    await ev(`(() => { const f = window.fetch, w = window.__slow = { ref: 0, refDone: 0, nine: 0, nineDone: 0, id: '' };
      window.fetch = (u, o) => { const k = /task\\/plan.*start_run=reference/.test(String(u)) ? 'ref' : /task\\/plan.*circle_mm=9(&|$)/.test(String(u)) ? 'nine' : '';
        if (!k) return f(u, o);
        w[k]++;
        return new Promise(r => setTimeout(r, 5000)).then(() => f(u, o)).then(res => res.clone().json().then(d => { if (k === 'ref') w.id = d.context_id || ''; return res; }, () => res)).finally(() => setTimeout(() => { w[k + 'Done']++; }, 0)); }; })()`);
    await ev(`choose(C.runs[0])`);
    const heldBack = await waitFor(`document.body.dataset.run === 'reference' && window.__slow.ref >= 1 && (b => !!b && b.disabled)(document.getElementById('agent-start'))`, 10000);
    const heldSay = await ev(`(b => [b.getAttribute('aria-busy'), b.textContent, planning(), plan.key === planKey(), ${text('agent-target')}].join(' | '))(document.getElementById('agent-start'))`);
    await ev(`document.getElementById('agent-start').click(); agentStart()`);
    const nothing = (await latest()).running === null && await ev(`${card}.state + ' ' + starting`) === 'idle false';
    await ev(`finish(); choose(all().find(r => r.id === 'random-search'))`);
    const freed = await waitFor(`document.body.dataset.run === 'random-search' && plan.key === planKey() && (b => !!b && !b.disabled && b.textContent === 'Allow 300 simulations and start')(document.getElementById('agent-start'))`, 4000);
    const early = await ev(`window.__slow.refDone`);
    await ev(`finish()`);
    const lateIn = await waitFor(`window.__slow.refDone >= window.__slow.ref`, 15000);
    await sleep(600);
    const slowId = await ev(`window.__slow.id`);
    check('while the plan of a grip that was just chosen is on its way nothing can be started, and back on the grip before, its plan counts and the late answer changes nothing',
      heldBack && heldSay === 'true | Reading the plan … | true | false | Your target 10 mm · Official 40 mm · Grip 1' && nothing && freed && early === 0 && lateIn && /^c-[0-9a-f]{16}$/.test(slowId)
        && await ev(`[plan.from, plan.key === planKey(), plan.context_id !== window.__slow.id, ${text('agent-target')}, document.getElementById('another').textContent, document.getElementById('another').disabled].join(' | ')`)
          === 'random-search | true | true | Your target 10 mm · Official 40 mm · Grip 2 | Let a search try: allow 300 simulations | false',
      `${heldBack} ${heldSay} ${nothing} ${freed} ${early} ${lateIn} ${slowId} ` + await ev(`plan.from + ' ' + ${text('agent-target')}`));
    // The main button names a grant too. While the plan for a new circle is on its way a press on it starts nothing.
    await ev(`setCircle(9)`);
    const locked = await waitFor(`window.__slow.nine >= 1 && document.body.dataset.action === 'agent' && document.getElementById('another').disabled && document.getElementById('agent-start').disabled`, 10000);
    await ev(`document.getElementById('another').click()`);
    const still = (await latest()).running === null && await ev(`${card}.state + ' ' + starting`) === 'idle false';
    await ev(`setCircle(10)`);
    const unlocked = await waitFor(`plan.key === planKey() && !document.getElementById('another').disabled && !document.getElementById('agent-start').disabled`, 4000), early9 = await ev(`window.__slow.nineDone`);
    const late9 = await waitFor(`window.__slow.nineDone >= window.__slow.nine`, 15000);
    await sleep(600);
    check('the main button is held with it: under a circle whose plan is still on its way a press starts nothing, and back under the circle before it is free at once',
      locked && still && unlocked && early9 === 0 && late9 && await ev(`[plan.goal.circle_mm, plan.from, plan.key === planKey(), document.getElementById('another').disabled].join(' ')`) === '10 random-search true false',
      `${locked} ${still} ${unlocked} ${early9} ${late9}`);
    await ev(`(() => { const f = window.fetch; window.__asked = []; window.fetch = (u, o) => { if (/\\/api\\/play\\/task/.test(String(u))) window.__asked.push({ url: String(u), body: o && o.body ? JSON.parse(o.body) : null }); return f(u, o); }; })()`);
    const planned = await ev(`plan.context_id`);
    await ev(`document.getElementById('another').click()`);
    const went = await waitFor(`${card}.state === 'running' && /^t-[0-9a-f]{10}$/.test(${card}.task) && ${card}.task !== '${tid2}'`, 15000), tid3 = await ev(`${card}.task`);
    const grant = JSON.parse(await ev(`JSON.stringify((window.__asked.find(a => a.body && a.body.rollouts) || {}).body || null)`));
    check('one press is the grant, and the request holds what the page shows: the circle, the grip, the way to search and the name of the plan', went && !!grant && grant.rollouts === 300 && grant.circle_mm === 10
        && grant.start_run === 'random-search' && grant.mode === 'cell' && grant.context_id === planned && /^c-[0-9a-f]{16}$/.test(planned) && planned !== slowId, JSON.stringify(grant));
    // Asked from here and not from the page: a refusal is an answer, and the browser would log it as an error.
    const asks = body => fetch(`${BASE}/api/play/task`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ c: ch.ref, ...body }) }).then(r => r.json());
    const other = await asks({ rollouts: 300, circle_mm: 5 }), same = await asks({ rollouts: 600, circle_mm: 10, start_run: 'random-search' });
    const stale = await asks({ rollouts: 300, circle_mm: 10, start_run: 'random-search', context_id: 'c-0000000000000000' });
    last3 = tid3;
    check('while it runs another goal is refused with the task that is running, the same goal gets that task, and a plan that no longer holds starts nothing',
      other.busy === tid3 && other.code === 'busy' && /with another goal/.test(other.error) && same.task && same.task.id === tid3 && same.task.deduped === true && same.task.grant.rollouts === 300 && /a plan that no longer holds/.test(stale.error || ''),
      JSON.stringify([other.busy, other.error && other.error.slice(0, 60), same.task && same.task.id, stale.error && stale.error.slice(0, 40)]));
    // The key the page sent names that one request. The same key with another budget is not the same request.
    const clash = await fetch(`${BASE}/api/play/task`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ c: ch.ref, rollouts: 600, circle_mm: 10, start_run: 'random-search', mode: 'cell', key: grant.key }) })
      .then(async r => ({ status: r.status, ...(await r.json()) }));
    check('one key names one request: the same key with another budget is refused with the task it started, and nothing is started', /^try-/.test(grant.key || '') && clash.status === 409 && clash.code === 'key_conflict' && clash.task === tid3
        && /One key names one request\. Nothing was started\./.test(clash.error) && (await latest()).running.id === tid3, JSON.stringify(clash).slice(0, 240));
    check('while the search runs the main button leads to its progress, and the card names the target it works on', await ev(`[document.body.dataset.outcome, document.body.dataset.action, document.getElementById('another').textContent, ${text('agent-target')},
          /^Goal: the piece inside your 10 mm circle in this cell\\. It searches the cell of the goal, one simulation for each candidate, in at most 4 rounds of at most 40; it never spends more than 288\\.$/.test(${text('agent-goal')}),
          /^(Best landing \\d+\\.\\d\\d mm · Target 10 mm|Target 10 mm · this cell is not measured yet)$/.test(${text('agent-best')})].join(' | ')`)
          === 'searching | task | View progress | Your target 10 mm · Official 40 mm · Grip 2 | true | true', await ev(`document.getElementById('another').textContent + ' · ' + ${text('agent-goal')}`));
    const over = await waitFor(`${card}.state !== 'running' && ${card}.task === '${tid3}'`, 90000), found = (await latest()).task, fs = found.spent;
    check('the search ends by itself inside the grant: the goal is met in its cell, measured twice at full precision, one simulation for each candidate, and the cells it gave up are counted', over && found.id === tid3 && found.exit === 'goal_reached' && found.mode === 'cell'
        && found.goal.circle_mm === 10 && found.start.run === 'random-search' && fs.search === found.progress.candidates && fs.goal_checks === 2 && fs.baseline === lvl.of && fs.recheck === lvl.of
        && fs.rollouts === 2 * lvl.of + fs.search + 2 && fs.rollouts <= 288 && found.objective === 'cell_v1' && found.controller === 'search' && found.model_requests === 0 && found.evidence_status === 'verified_simulation'
        && found.baseline.verdict.ok === false && found.best.verdict.ok === true && found.best.cell.final_xy_mm <= 10 && Array.isArray(found.result.lost)
        && await ev(`[/^The goal is met: the piece ends inside the 10 mm circle/.test(${text('agent-exit')}), /loses ${found.result.lost.length} cells? it held before|and loses none/.test(${text('agent-exit')}) || ${found.result.lost.length} === 0,
          ${text('agent-target')}, document.querySelector('#agent-table tr:nth-child(2) small').textContent].join(' | ')`) === 'true | true | Your target 10 mm · Official 40 mm · Grip 2 | 10 mm circle',
        `${found.state} ${found.exit} ${JSON.stringify(fs)} ` + await ev(`${text('agent-exit')}.slice(0, 120)`));
    check('the result shows the landing to a hundredth, says it was measured twice, lists every round with what it was decided from, and splits the cost', await ev(`[
          /^Best landing \\d\\.\\d\\d mm · Target 10 mm · it started at 12\\.04 mm\\. Evidence: measured twice in simulation, and the two measurements agree\\.$/.test(${text('agent-evidence')}),
          document.querySelectorAll('#agent-rounds li').length, /^Round 1, decided from trial_0064: \\d+ of \\d+ candidates from the version it started from \\(trial_0064\\), each wrist axis in turn, medium steps\\. /.test(document.querySelector('#agent-rounds li').textContent),
          ${text('agent-cost')}.includes('Used ${fs.rollouts} of 300 simulations: ${fs.baseline} for the first measurement, ${fs.search} for candidates, ${fs.goal_checks} for this cell at full precision, ${fs.recheck} for the final check.'),
          /^(FAIL12\\.04 mm from the centre>PASS\\d\\.\\d\\d mm from the centre)$/.test([...document.querySelectorAll('#agent-table tr:nth-child(2) td')].slice(1).map(c => c.textContent).join('>'))].join(' | ')`)
          === `true | ${found.evidence.rounds.length} | true | true | true`, await ev(`${text('agent-evidence')} + ' / ' + document.querySelector('#agent-rounds').textContent.slice(0, 200) + ' / ' + ${text('agent-cost')}`));
    check('when a grip was found the main button is to watch it', await waitFor(`document.body.dataset.outcome === 'found'`, 10000)
        && await ev(`[document.body.dataset.action, document.getElementById('another').textContent].join(' | ')`) === 'watch | Watch the grip the search found', await ev(`document.body.dataset.outcome + ' ' + document.getElementById('another').textContent`));
    await ev(`document.getElementById('another').click()`);
    await waitFor(`document.body.dataset.run === '${found.best.run}' && document.body.dataset.playing === '1'`, 20000);
    await ev(`finish()`);
    check('watched from the same start under the same circle, the found grip passes, and the page says better, one cell, not the skill', await waitFor(`document.body.dataset.verdict === 'pass' && document.body.dataset.outcome === 'improved'`, 10000)
        && await ev(`[document.body.dataset.circle, document.body.dataset.source, document.body.dataset.action, document.getElementById('another').textContent, /One cell of the level passes\\. That is not the skill\\./.test(document.getElementById('next').textContent)].join(' | ')`)
          === '10 | computed | stricter | Make it stricter: 5 mm | true', await ev(`document.body.dataset.verdict + ' ' + document.getElementById('next').textContent.slice(0, 120)`));
    check('the grip that was found is said with the number the task measured, on the side of the line it is on', await ev(`[document.getElementById('verdict').dataset.exact, /at rest 9\\.\\d\\d mm from the centre\\. The circle allows 10 mm\\./.test(document.getElementById('why').textContent),
        /In the circle9\\.\\d\\d mm off/.test(document.getElementById('checks').textContent)].join(' ')`) === 'known true true',
        await ev(`document.getElementById('why').textContent + ' / ' + [...document.querySelectorAll('#checks li')].map(li => li.textContent).join(' ; ')`));
    const tasks2 = JSON.parse(await ev(`fetch('/api/events').then(r => r.text())`)).counts;
    check('the press was counted once as a task allowed, and its result once', tasks2.task_start - tasks1.task_start === 1 && tasks2.task_result - tasks1.task_result === 1, JSON.stringify([tasks2.task_start - tasks1.task_start, tasks2.task_result - tasks1.task_result]));
    await shot('try_search_found');
    await ev(`document.getElementById('agent-watch').click()`);
    await waitFor(`document.body.dataset.run === '${found.best.run}' && document.body.dataset.playing === '1'`, 20000);
    await ev(`finish()`);
    check('the same grip watched a second time is not its own last grip: it is still compared with the one that failed before it', await waitFor(`document.body.dataset.verdict === 'pass' && document.body.dataset.outcome === 'improved'`, 10000)
        && await ev(`document.body.dataset.action`) === 'stricter', await ev(`document.body.dataset.verdict + ' ' + document.body.dataset.outcome + ' ' + document.body.dataset.action`));
    // The grip a search found for a circle of the visitor's own is kept only when they say so, and one step back restores the one before.
    const heldBefore = (await latest()).kept.run;
    await ev(`setPlaying(false); document.getElementById('agent-keep').click()`);
    check('the grip found for the visitor\'s own circle is kept only on a press, and the one before is named', await waitFor(`${card}.kept === '${found.best.run}' && !document.getElementById('agent-keep') && !!document.getElementById('agent-undo')`, 10000)
        && heldBefore === 'reference' && (await latest()).kept.previous === 'reference', await ev(`${card}.kept`));
    await ev(`document.getElementById('agent-undo').click()`);
    check('one step back restores the version from before that search, and the found grip is not deleted', await waitFor(`${card}.kept === 'reference' && !!document.getElementById('agent-keep') && !document.getElementById('agent-undo')`, 10000)
        && (await latest()).kept.run === 'reference' && await ev(`fetch('/api/play/replay?run=${found.best.run}&rung=${ch.cell.split('-')[0]}&start=${ch.cell.split('-')[1]}').then(r => r.json()).then(d => typeof d.cell.final_xy_mm)`) === 'number', await ev(`${card}.kept`));
    // Asked for Grip 1 all the same, a task measures it, says why it cannot help, and stops without searching.
    const lim = await asks({ rollouts: 300, circle_mm: 10, start_run: 'reference', mode: 'cell' }), limId = lim.task && lim.task.id;
    let limited = null;
    for (let i = 0; i < 120 && limId; i++) { limited = await J(`fetch('/api/play/task?id=${limId}').then(r => r.json())`); limited = limited.task || limited; if (limited.state !== 'running') break; await sleep(500); }
    last3 = limId || last3;
    await send('Page.navigate', { url: `${BASE}/try?c=${ch.ref}&task=${limId}` });
    check('a task started from a grip that fails before the release pauses after the first measurement: nothing searched, nothing to keep, nothing to go on with', !!limited && limited.state === 'stopped' && limited.detail_code === 'scope_limit'
        && limited.spent.search === 0 && limited.spent.rollouts === lvl.of + 1 && limited.can_resume === false && limited.evidence_status === 'unverified'
        && await waitFor(`document.body.dataset.ready === 'try' && ${card}.task === '${limId}' && ${card}.state === 'stopped'`, 60000)
        && await ev(`[${text('agent-state')}, /^The version this task started from fails before the release: the check "Lifted"/.test(${text('agent-exit')}), /so nothing was searched\\. Start from another grip\\./.test(${text('agent-exit')}),
          ['agent-keep', 'agent-resume', 'agent-watch'].map(id => !!document.getElementById(id)).join(',')].join(' | ')`) === 'STOPPED | true | true | false,false,false',
        `${limited && limited.state} ${limited && limited.detail_code} ` + await ev(`document.getElementById('agent').textContent.slice(0, 240)`));
    await ev(`setPlaying(false)`);
    // ---- one card, one goal: the task on the card is the one of the circle on the page ----
    const pastList = `[...document.querySelectorAll('#agent-past li')].map(li => li.dataset.task + ':' + li.dataset.circle).join()`;
    const opened = async url => { await ev(fresh); await send('Page.navigate', { url }); return waitFor(`document.body.dataset.ready === 'try' && document.body.dataset.state === 'ok'`, 60000); };
    check('a link that names a task and no circle opens under the circle that task had', await ev(`[document.body.dataset.circle, ${card}.circle, ${card}.pinned].join(' ')`) === `10 10 ${limId}`, await ev(`document.body.dataset.circle + ' ' + location.search`));
    // With reduced motion, so the same visit also shows that the new parts of the card do not wait for an animation.
    await send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-reduced-motion', value: 'reduce' }] });
    await opened(`${BASE}/try?c=${ch.ref}&run=random-search&circle=10`);
    check('opened again under its circle, the page shows the task this browser started for that circle: not the later one, not one of another goal, and nothing was kept by the way',
      await waitFor(`${card}.task === '${tid3}' && ${card}.state === 'completed'`, 15000)
        && await ev(`[${card}.circle, ${card}.pinned, ${card}.kept, ${text('agent-target')}, document.querySelector('#agent-past summary').textContent, ${pastList}].join(' | ')`)
          === `10 |  | reference | Your target 10 mm · Official 40 mm · Grip 2 | 3 other tasks on this challenge | ${limId}:10,${tid2}:40,${tid}:40`
        && (await latest()).kept.run === 'reference', await ev(`${card}.task + ' ' + ${card}.circle + ' ' + ${pastList}`));
    check('each of the other tasks is said with the goal it had and how it ended, and has a link that opens it', await ev(`[...document.querySelectorAll('#agent-past li')].every(li =>
          /^(The 40 mm circle of the level|A \\d+ mm circle): (running now|ended with an error|found a grip that passes|found a closer grip|the start already passed|stopped before it found a better grip|found no better grip)\\. Open task t-[0-9a-f]{10}$/.test(li.textContent)
          && li.querySelector('a').getAttribute('href') === '/try?c=' + C.ref + '&task=' + li.dataset.task)`), await ev(`document.getElementById('agent-past').textContent`));
    check('the keyboard reaches the page from its first link, and every control of the card is a button, a link or a summary', await ev(`[...document.querySelectorAll('#agent *')].filter(n => (n.onclick || n.getAttribute('role') === 'button' || n.tabIndex >= 0)
          && !['BUTTON', 'A', 'SUMMARY', 'INPUT', 'TEXTAREA', 'SELECT'].includes(n.tagName)).map(n => n.tagName + '#' + n.id).join()`) === ''
        && (await ev(`document.activeElement.blur()`), await key('Tab', 9), await ev(`document.activeElement.className`)) === 'brand-home', await ev(`document.activeElement.tagName + '.' + document.activeElement.className`));
    await ev(`document.querySelector('#agent-past summary').focus()`);
    await key('Enter', 13, '\r');
    const listOpen = await ev(`document.getElementById('agent-past').open`);
    await key('Tab', 9);
    check('the list of the other tasks opens with Enter, Tab goes to its first link, and it stays open when the card is drawn again', listOpen
        && await ev(`(a => a.tagName + ' ' + a.getAttribute('href'))(document.activeElement)`) === `A /try?c=${ch.ref}&task=${limId}`
        && await ev(`document.getElementById('agent').dataset.sig = ''; agentDraw(); document.getElementById('agent-past').open`), await ev(`document.activeElement.tagName + ' ' + document.getElementById('agent-past').open`));
    check('the main button offers the grip that task found', await waitFor(`document.body.dataset.verdict === 'fail' && document.body.dataset.action === 'watch' && !document.getElementById('another').disabled`, 10000), await ev(`document.body.dataset.verdict + ' ' + document.body.dataset.action`));
    await ev(`document.getElementById('another').click()`);
    check('with reduced motion the found grip shows its verdict at once, and the bar of a task does not slide', await waitFor(`document.body.dataset.run === '${found.best.run}' && document.body.dataset.verdict === 'pass' && document.body.dataset.playing === '0'`, 20000)
        && await ev(`(() => { const m = document.createElement('div'), b = document.createElement('b'); m.className = 'meter'; m.append(b); document.body.append(m); const t = getComputedStyle(b).transitionDuration; m.remove(); return t; })()`) === '0s',
        await ev(`document.body.dataset.run + ' ' + document.body.dataset.verdict + ' ' + document.body.dataset.playing`));
    await send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-reduced-motion', value: '' }] });
    await opened(`${BASE}/try?c=${ch.ref}&run=random-search`);
    await ev(`finish()`);
    check('under the circle of the level the same challenge shows the task of that circle, and the task of the other goal is one link away', await waitFor(`${card}.task === '${tid2}'`, 15000)
        && await ev(`[${card}.circle, ${pastList}, (a => a && a.getAttribute('href'))(document.querySelector('#agent-past li[data-task="${tid3}"] a'))].join(' | ')`) === `40 | ${limId}:10,${tid3}:10,${tid}:40 | /try?c=${ch.ref}&task=${tid3}`,
        await ev(`${card}.task + ' ' + ${card}.circle + ' ' + ${pastList}`));
    await ev(`setCircle(10)`);
    const to10 = await waitFor(`${card}.task === '${tid3}' && ${card}.circle === '10' && document.body.dataset.action === 'watch' && !document.getElementById('another').disabled`, 10000);
    await ev(`setCircle(40)`);
    const to40 = await waitFor(`${card}.task === '${tid2}' && ${card}.circle === '40'`, 10000);
    await ev(`setCircle(25)`);
    const to25 = await waitFor(`${card}.task === '' && ${card}.state === 'idle' && ${card}.circle === '25' && !!document.getElementById('agent-start') && document.querySelectorAll('#agent-past li').length === 4`, 10000);
    // A slider passes through many circles on its way. The card ends on the one it rests on.
    await ev(`setCircle(40); setCircle(18); setCircle(10)`);
    const swept = await waitFor(`${card}.task === '${tid3}' && ${card}.circle === '10'`, 10000);
    check('the card follows the circle: 10 mm shows its task and offers the grip it found, 40 mm shows the other, a circle no task had shows a plan and no result, and a sweep ends on the circle it rests on', to10 && to40 && to25 && swept,
        `${to10} ${to40} ${to25} ${swept} ` + await ev(`${card}.task + ' ' + ${card}.circle`));
    await ev(`localStorage.removeItem('cyberstudio.tasks'); agentAsk()`);
    check('a browser that started none of them is shown the latest task of the circle on the page, and the others stay in the list', await waitFor(`${card}.task === '${limId}' && ${card}.circle === '10'`, 10000)
        && await ev(pastList) === `${tid3}:10,${tid2}:40,${tid}:40`, await ev(`${card}.task + ' ' + ${pastList}`));
    await ev(`document.querySelector('#agent-past li[data-task="${tid3}"] a').click()`);
    check('the link in the list opens that task under its own circle, with the grip it found', await waitFor(`document.body.dataset.ready === 'try' && ${card}.task === '${tid3}' && ${card}.pinned === '${tid3}'`, 60000)
        && await ev(`[document.body.dataset.circle, document.body.dataset.run, new URLSearchParams(location.search).get('task')].join(' ')`) === `10 ${found.best.run} ${tid3}`, await ev(`document.body.dataset.circle + ' ' + location.search`));
    await ev(`finish(); setCircle(40)`);
    check('moved to another circle, a page that was opened on one task lets it go: the card and the address are those of the circle', await waitFor(`${card}.pinned === '' && ${card}.task === '${tid2}'`, 10000)
        && await ev(`new URLSearchParams(location.search).get('task') + ' ' + new URLSearchParams(location.search).get('circle')`) === 'null null', await ev(`${card}.task + ' ' + location.search`));
    // The same card in a narrow window and in a wide one: the list open, nothing wider than the window.
    for (const [w, h, mobile] of [[320, 640, true], [390, 844, true], [1440, 900, false]]) {
      await send('Emulation.setDeviceMetricsOverride', { width: w, height: h, deviceScaleFactor: mobile ? 2 : 1, mobile });
      await opened(`${BASE}/try?c=${ch.ref}&task=${tid3}`);
      await waitFor(`${card}.task === '${tid3}' && !!document.getElementById('agent-past')`, 15000);
      await ev(`finish(); document.getElementById('agent-past').open = true; document.getElementById('agent-past').scrollIntoView({ block: 'center' })`);
      await sleep(400);
      check(`at ${w} px the card and its list of other tasks stay inside the window` + (mobile ? ', and the list is in reach of a thumb' : ''), await ev(`(() => { const fits = n => { const r = n.getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth + .5 && r.width > 0; };
            const sum = document.querySelector('#agent-past summary').getBoundingClientRect(), links = [...document.querySelectorAll('#agent-past a')];
            return document.documentElement.scrollWidth <= innerWidth && fits(document.getElementById('agent')) && [...document.querySelectorAll('#agent-past li'), ...document.querySelectorAll('#agent .btns button'), document.getElementById('agent-table')].every(fits)
              && links.length === 3 && (${!mobile} || (sum.height >= 44 && links.every(a => a.getBoundingClientRect().height >= 44))); })()`),
          await ev(`document.documentElement.scrollWidth + ' / ' + innerWidth + ' · summary ' + Math.round(document.querySelector('#agent-past summary').getBoundingClientRect().height) + ' · link ' + Math.round(document.querySelector('#agent-past a').getBoundingClientRect().height)`));
      if (w === 390) await shot('try_task_other_goals_phone');
      if (w === 1440) await shot('try_task_other_goals');
    }
    await send('Emulation.clearDeviceMetricsOverride');
    // A browser that cannot draw in 3D: a grip a search found has no pictures, and the page says so and still judges it.
    const quiet3 = errors.length;
    const blind3 = await send('Page.addScriptToEvaluateOnNewDocument', { source: `(() => { const get = HTMLCanvasElement.prototype.getContext; HTMLCanvasElement.prototype.getContext = function (kind, ...rest) { return /webgl/.test(kind) ? null : get.call(this, kind, ...rest); }; })()` });
    await opened(`${BASE}/try?c=${ch.ref}&task=${tid3}`);
    await waitFor(`${card}.task === '${tid3}' && document.body.dataset.run === '${found.best.run}'`, 15000);
    await ev(`finish()`);
    check('without 3D a grip a search found is still judged: the page says it holds no pictures of it, and the verdict, the number and the card are there', await waitFor(`document.body.dataset.verdict === 'pass'`, 10000)
        && await ev(`[document.body.dataset.twin, !document.getElementById('notice').hidden, /^3D is not available in this browser, and this copy holds no pictures of this run\\. The verdict and the numbers beside it are of the same run\\.$/.test(${text('notice')}.trim()),
          /at rest 9\\.\\d\\d mm from the centre\\. The circle allows 10 mm\\./.test(${text('why')}), !!document.getElementById('agent-table'), document.querySelectorAll('#agent-past li').length].join(' | ')`) === 'none | true | true | true | true | 3',
        await ev(`document.body.dataset.twin + ' ' + ${text('notice')}.trim().slice(0, 120)`));
    await ev(`choose(all().find(r => r.id === 'random-search'))`);
    check('back on a recorded grip the pictures of that run are shown again', await waitFor(`document.body.dataset.run === 'random-search' && document.body.dataset.twin === 'pictures' && !document.getElementById('still').hidden && document.getElementById('notice').hidden`, 20000),
        await ev(`document.body.dataset.run + ' ' + document.body.dataset.twin`));
    await ev(`setPlaying(false)`);
    await send('Page.removeScriptToEvaluateOnNewDocument', { identifier: blind3.identifier });
    for (let i = errors.length - 1; i >= quiet3; i--) if (/WebGL/i.test(errors[i])) errors.splice(i, 1);   // the 3D library says that it found no WebGL: that is the case under test
    await opened(`${BASE}/try?c=${ch.ref}&task=${limId}`);
    await waitFor(`${card}.task === '${limId}'`, 15000);
    await ev(`setPlaying(false)`);
    }
    await ev(`document.getElementById('agent-own').open = true`);
    check('the way for an AI app is checked step by step when it is opened, and connected is not said to mean a task succeeded', await waitFor(`!!document.getElementById('ladder-steps')`, 30000)
        && await ev(`[[...document.querySelectorAll('#ladder-steps li')].map(li => li.dataset.step).join(','), /^Claude Code: .+\\./.test(${text('ladder-state')}), /It does not mean a task succeeded/.test(${text('agent-ladder')})].join(' ')`) === 'installed,configured,starts,connected,can_execute true true',
        await ev(`${text('ladder-state')}`));

    // ---- a recorded number that reads on the line of the circle decides nothing: the end is measured once more ----
    await send('Page.navigate', { url: `${BASE}/try?c=${ch.ref}&run=random-search&circle=12` });
    await waitFor(`document.body.dataset.ready === 'try' && document.body.dataset.state === 'ok'`, 60000);
    await ev(`finish()`);
    check('12.0 mm recorded under a 12 mm circle is measured once more, and the page says the number that decides', await waitFor(`document.body.dataset.verdict === 'fail' && document.getElementById('verdict').dataset.exact === 'asked'`, 15000)
        && await ev(`[/^Carried, then set down 12\\.04 mm from the centre\\. The circle allows 12 mm\\. The recording keeps one decimal and reads 12\\.0 mm, on the line\\. This machine measured the end once more to place it: one simulation\\.$/.test(document.getElementById('why').textContent),
          /lies 12\\.04 mm from the centre/.test(document.getElementById('where').textContent), document.querySelector('#log li:last-child em').textContent].join(' ')`) === 'true true FAIL'
        && await ev(`fetch('/api/play/exact?c=${ch.ref}&run=random-search').then(r => r.json()).then(d => [d.final_xy_mm, d.simulations, d.evidence].join(' '))`) === '12.044 0 physics_rollout', await ev(`document.getElementById('verdict').dataset.exact + ' ' + document.getElementById('why').textContent`));
    await ev(`setCircle(13)`);
    check('one millimetre wider the same grip passes, and nothing more is measured', await ev(`[document.body.dataset.verdict, document.getElementById('verdict').dataset.exact, /at rest 12\\.0 mm from the centre\\. The circle allows 13 mm\\.$/.test(document.getElementById('why').textContent)].join(' ')`) === 'pass known true', await ev(`document.getElementById('why').textContent`));
    await send('Page.navigate', { url: `${BASE}/try?c=${ch.ref}&run=random-search&circle=13` });
    await waitFor(`document.body.dataset.ready === 'try' && document.body.dataset.state === 'ok'`, 60000);
    check('while the end is measured once more the slider and its buttons stay in the visitor\'s hand', await ev(`finish(); setCircle(12); [document.getElementById('verdict').dataset.exact, document.getElementById('word').textContent, document.getElementById('circle-mm').disabled, document.getElementById('reset').disabled].join(' ')`) === 'asking … false false'
        && await waitFor(`document.body.dataset.verdict === 'fail' && document.getElementById('verdict').dataset.exact === 'asked'`, 15000), await ev(`document.getElementById('verdict').dataset.exact + ' ' + document.getElementById('circle-mm').disabled`));

    // ---- a session of the visitor's own AI app decides the rounds: allowed in the card, started with one press, taken back there ----
    // Checked only where the stand-in of the tests answers for the command line (tests/fake_codex): no model is asked here.
    const agentsNow = () => J(`fetch('/api/agent/targets').then(r => r.json())`), codex = ((await agentsNow()).targets || [])[0];
    if (codex && codex.available && codex.model === 'fake-model') {
      await send('Page.navigate', { url: `${BASE}/try?c=${ch.ref}&run=random-search&circle=8` });
      await waitFor(`document.body.dataset.ready === 'try' && document.body.dataset.state === 'ok'`, 60000);
      await ev(`finish()`);
      if (await waitFor(`!!document.getElementById('agent-again')`, 3000)) await ev(`document.getElementById('agent-again').click()`);
      const before = (await latest()).task;
      check('where a session of Codex can be started the card offers it beside the search of CyberStudio, and nothing is allowed yet',
        await waitFor(`${card}.state === 'idle' && (b => !!b && !b.disabled)(document.getElementById('codex-start'))`, 20000)
        && await ev(`[${text('codex-start')}, ${text('agent-start')}, !!document.getElementById('codex-consent'), AG.grant.state].join(' | ')`) === 'Let my Codex decide the rounds … | Allow 300 simulations and start | false | none',
        await ev(`document.getElementById('agent-body').textContent.slice(-200)`));
      await ev(`document.getElementById('codex-start').click()`);
      const consent = await ev(`[...document.querySelectorAll('#codex-consent li')].map(li => li.textContent).join('\\n')`);
      check('the first press asks first: who decides, from where, what it may do, how much, what is sent and what it cannot do',
        consent.includes('Who decides: Codex 0.146.0 on this computer, model fake-model, logged in with a ChatGPT account, plan pro.') && consent.includes(`Asked from: this browser, on the page at ${BASE}.`)
        && consent.includes('for your 8 mm circle: where the wrist is at the release, and nothing else.')
        && consent.includes('At most: 300 simulations, 6 model requests and 600 seconds for the task, one task at a time. A day: 900 simulations and 18 model requests.')
        && consent.includes('What is sent: before each round, the numbers this task measured go to the provider of Codex. Each request is used from your plan.') && consent.includes('no tools, no files and no network')
        && await ev(`[...document.querySelectorAll('#codex-kinds button')].map(b => b.textContent + (b.getAttribute('aria-pressed') === 'true' ? '*' : '')).join(',')`) === 'Only this time*,This scope for 7 days', consent.slice(0, 240));
      await shot('try_codex_consent');
      await ev(`document.getElementById('codex-cancel').click()`);
      check('Cancel sends nothing: no grant and no task', await ev(`!document.getElementById('codex-consent')`) && (await agentsNow()).targets[0].grant.state === 'none' && ((await latest()).task || {}).id === (before || {}).id);
      await ev(`document.getElementById('codex-start').click(); document.querySelector('#codex-kinds [data-kind="days"]').click()`);
      await ev(`(b => { b.click(); b.click(); })(document.getElementById('codex-allow'))`);
      const ranC = await waitFor(`${card}.state === 'running' && !!document.getElementById('agent-who')`, 20000), cid = await ev(`${card}.task`);
      check('Allow and start this one starts one task that Codex decides, and the card says so while it runs', ranC && cid !== (before || {}).id
        && await ev(`/ · rounds decided by Codex$/.test(${text('agent-who')}) && / of 6 model requests · /.test(${text('agent-progress')})`), await ev(`${card}.state + ' ' + document.getElementById('agent-body').textContent.slice(0, 200)`));
      const doneC = await waitFor(`${card}.state === 'completed' && ${card}.task === '${cid}'`, 120000), tC = (await J(`fetch('/api/play/task?id=${cid}').then(r => r.json())`)).task;
      check('it meets the goal in two rounds, the second decided from what the first measured, and the card says who decided and what it cost', doneC && tC.controller === 'codex' && tC.exit === 'goal_reached'
        && tC.model_requests === 2 && tC.evidence.rounds.length === 2 && tC.evidence.rounds[1].observed !== tC.evidence.rounds[0].observed && tC.evidence.rounds[1].parent_trial === tC.evidence.rounds[0].best_after && tC.source.client === 'web-try'
        && await ev(`/The rounds were decided by Codex: 2 model requests of at most 6\\.$/.test(${text('agent-exit')}) && /Rounds decided by Codex \\(fake-model\\): 2 of 6 model requests\\.$/.test(${text('agent-cost')})
          && [...document.querySelectorAll('#agent-rounds li')].every(li => /decided by Codex from trial_\\d{4}/.test(li.textContent)) && !document.getElementById('agent-resume')`),
        `${tC.exit} ${tC.model_requests} ` + await ev(text('agent-cost')));
      await shot('try_codex_done');
      await ev(`document.getElementById('agent-again').click()`);
      check('with the scope allowed for seven days the next start is one press, and the card says what is left of the day',
        await waitFor(`!!document.getElementById('codex-grant') && ${text('codex-start')} === 'Let my Codex decide the rounds' && new RegExp('^Allowed from this browser: this scope until \\\\d{4}-\\\\d{2}-\\\\d{2}\\\\. .* Left today: ${900 - tC.spent.rollouts} and 16\\\\.').test(${text('codex-grant')})`, 15000),
        await ev(`(document.getElementById('codex-grant') || {}).textContent`));
      await ev(`document.getElementById('codex-start').click()`);
      const ranC2 = await waitFor(`${card}.state === 'running' && ${card}.task !== '${cid}' && !!document.getElementById('agent-stop')`, 20000), cid2 = await ev(`${card}.task`);
      await ev(`document.getElementById('agent-stop').click()`);
      check('one press started the next one; stopped, it does not go on, and no other search took over', ranC2 && await waitFor(`${card}.state === 'stopped' && ${card}.task === '${cid2}'`, 60000)
        && await ev(`!document.getElementById('agent-resume') && /^Codex is not asked again for this task, and no other search took over\\./.test(${text('agent-paused')})`) && (await latest()).running === null
        && (await J(`fetch('/api/play/task?id=${cid2}').then(r => r.json())`)).task.controller === 'codex', await ev(`${card}.state + ' ' + document.getElementById('agent-body').textContent.slice(0, 200)`));
      await ev(`document.getElementById('agent-own-search').click()`);
      await waitFor(`!!document.getElementById('codex-revoke')`, 15000);
      await ev(`document.getElementById('codex-revoke').click()`);
      check('Take it back closes the grant: the next press asks again and says why', await waitFor(`!document.getElementById('codex-grant') && !!document.getElementById('codex-start') && ${text('codex-start')}.endsWith('…')`, 15000)
        && (await agentsNow()).targets[0].grant.state === 'revoked'
        && await ev(`document.getElementById('codex-start').click(); [...document.querySelectorAll('#codex-consent li')].pop().textContent`) === 'Why it asks again: The last grant was taken back.', await ev(`document.getElementById('agent-body').textContent.slice(-240)`));
      const quietC = errors.length;
      const bare = await J(post('/api/play/task', { c: ch.ref, controller: 'codex', circle_mm: 8, start_run: 'random-search', key: 'e2e-no-token-0001' }));
      check('a request without the token of the page starts nothing, whatever it says it is', bare.code === 'no_token' && (await latest()).task.id === cid2 && (await latest()).running === null, JSON.stringify(bare).slice(0, 160));
      await sleep(150);
      for (let i = errors.length - 1; i >= quietC; i--) if (/status of 403/.test(errors[i])) errors.splice(i, 1);   // the refusal above is the case under test
      last3 = cid2;
    }

    // ---- the same seven things from the chat of the workspace: a button and a sentence are one request ----
    await send('Page.navigate', { url: `${BASE}/workspace?c=${ch.ref}` });
    await waitFor(`document.getElementById('carried') && document.getElementById('carried').dataset.state === 'carried' && /Ready/.test(document.getElementById('stage-status').textContent)`, 30000);
    const bench = () => ev(`fetch('/api/state?body=' + encodeURIComponent(currentBody)).then(r => r.json()).then(d => JSON.stringify([d.budget_spent_usd, d.active_skill, (d.practice_runs || []).length]))`);
    const bench0 = await bench(), last = `document.getElementById('chat-list').lastElementChild.textContent`, next = `document.getElementById('carried-next')`;
    check('with a challenge carried here the chat offers the seven things it can do on it, and no glove', await ev(`[...document.querySelectorAll('#quick-chips .chip')].map(c => c.dataset.intent).join(',') + ' ' + /glove/i.test(document.getElementById('quick-chips').textContent)`) === 'reproduce,explain,improve,compare,keep,undo,stop false',
        await ev(`document.getElementById('quick-chips').textContent`));
    await ev(`document.querySelector('#quick-chips [data-intent="explain"]').click()`);
    check('Explain reads what was measured, names the first check that fails, marks its guess and runs nothing', await waitFor(`/First check that fails: (Lifted|Carried|Placed)/.test(${last})`, 15000)
        && await ev(`/Nothing was run for this answer/.test(${last}) && /A guess, not a finding/.test(${last})`), await ev(`${last}.slice(0, 160)`));
    await ev(`document.querySelector('#quick-chips [data-intent="improve"]').click()`);
    check('Improve asks for a budget first: three buttons, and nothing has started', await waitFor(`${next}.dataset.state === 'grant'`, 15000)
        && await ev(`[...${next}.querySelectorAll('button')].map(b => b.dataset.rollouts).join(',') + ' ' + /I need a budget from you first\\. Nothing was run\\./.test(${last})`) === '300,600,1500 true'
        && (await latest()).task.id === last3 && (await latest()).running === null, await ev(`${next}.textContent`));
    await ev(`(b => { b.click(); b.click(); })(${next}.querySelector('[data-rollouts="300"]'))`);
    const viaChat = await waitFor(`${next}.dataset.state === 'running' && !!document.getElementById('carried-stop')`, 20000), tid3 = await ev(`${next}.dataset.task`), now3 = await latest();
    check('the button starts one task inside that grant, and the page shows it with a way to stop', viaChat && tid3 !== tid2 && now3.task.id === tid3 && now3.task.grant.rollouts === 300 && now3.task.source.client === 'web-workspace-chat'
        && await ev(`new RegExp('Started task ${tid3} on ').test(${last}) && new RegExp('^Task ${tid3} is running: \\\\d+ of 300 simulations used').test(document.getElementById('carried-progress').textContent)`), await ev(`${next}.textContent`));
    await send('Page.navigate', { url: `${BASE}/workspace?c=${ch.ref}` });
    check('after a refresh the workspace finds the running task again', await waitFor(`document.getElementById('carried-next') && ${next}.dataset.task === '${tid3}'`, 30000), await ev(`${next} && ${next}.dataset.state`));
    await ev(`document.querySelector('#quick-chips [data-intent="stop"]').click()`);
    check('Stop from the chat stops that task, and the task of this bench was never touched', await waitFor(`${next}.dataset.state !== 'running' && ${next}.dataset.state !== 'grant'`, 60000) && (await latest()).task.id === tid3 && (await latest()).running === null
        && await bench() === bench0, await ev(`${next}.textContent.slice(0, 160)`));
    // The comparison comes back in the same conversation, with the same three steps as on the first screen.
    await ev(`document.querySelector('#quick-chips [data-intent="compare"]').click()`);
    const offers = () => ev(`JSON.stringify([[...document.querySelectorAll('#carried-offers button')].map(b => b.dataset.intent + ':' + b.textContent).join(','), (a => a ? a.pathname + a.search : '')(document.getElementById('carried-watch'))])`).then(JSON.parse);
    const compared = await waitFor(`/Compared in /.test(${last}) && ${next}.dataset.state === 'offers'`, 20000), on = await offers();
    check('the comparison comes back in the chat with the steps on offer and a link to the same trial', compared && /^(keep:Keep the new version,)?improve:Try again$/.test(on[0]) && /&task=t-[0-9a-f]{10}$/.test(on[1]) && on[1].startsWith(`/try?c=${ch.ref}&task=`)
        && await ev(`/Only the policy differs/.test(${last})`), JSON.stringify(on));
    if (on[0].startsWith('keep:')) {
      await ev(`document.querySelector('#carried-offers [data-intent="keep"]').click()`);
      const kept = await waitFor(`!!document.querySelector('#carried-offers [data-intent="undo"]') && !document.querySelector('#carried-offers [data-intent="keep"]')`, 20000), held1 = (await latest()).kept;
      await ev(`document.querySelector('#carried-offers [data-intent="undo"]').click()`);
      check('keep the new version and go back one version work from the chat, and nothing is deleted', kept && held1.original === false && (await offers().then(() => waitFor(`!!document.querySelector('#carried-offers [data-intent="keep"]')`, 20000)))
          && (await latest()).kept.run === 'reference' && (await offers())[0] === 'keep:Keep the new version,improve:Try again', JSON.stringify(await offers()));
    }
    check('the task of this bench was never touched by any of it', await bench() === bench0);
    await shot('workspace_task');
  } else {
    check('without a simulator behind the page no task is offered', await ev(`document.getElementById('agent').hidden`) === true);
  }
  await send('Page.navigate', { url: BASE + '/attributes#bottle-cap/tripod.top.narrow.centre' });
  check('Attributes loads', await waitFor(`document.body.dataset.ready === 'attributes' && !!document.body.dataset.cells`, 30000), await ev(`document.getElementById('cell').textContent.slice(0, 120)`));
  const att = JSON.parse(await ev(`fetch('/api/attributes/pick').then(r => r.json()).then(d => JSON.stringify({ o: d.objects.length, a: d.attributes.length, ran: d.totals.ran, held: d.totals.held, trials: d.totals.trials, live: !!d.physics_available,
    cell: d.objects.find(o => o.id === 'bottle-cap').cells['tripod.top.narrow.centre'], na: d.objects.flatMap(o => Object.keys(o.cells).filter(a => o.cells[a].status !== 'run').map(a => o.id + '/' + a))[0] }))`));
  check('Attributes is a view of CyberPhysics and fits the window', await ev(`document.querySelector('header .stages a.on').id + ' ' + [...document.querySelectorAll('#views a')].map(a => a.dataset.view + (a.classList.contains('on') ? '*' : '')).join(',') + ' ' + (document.documentElement.scrollHeight <= innerHeight + 1)`) === 'rail-physics pinch,recordings,attributes*,inhand,diag true');
  check('Attributes draws one cell per object and attribute, with a count where a cell ran', await ev(`document.querySelectorAll('#matrix td.c').length + ' ' + document.querySelectorAll('#matrix td.c:not(.na)').length + ' ' + document.body.dataset.cells`) === `${att.o * att.a} ${att.ran} ${att.ran}`);
  check('Attributes sums the trials that held', await ev(`document.getElementById('held').textContent + ' ' + document.getElementById('all').textContent`) === `${(100 * att.held.improved / att.trials).toFixed(1)}% ${(100 * att.held.improved / att.trials).toFixed(0)}%`);
  check('Attributes opens the cell of the address with its counts and its rollout', await ev(`document.body.dataset.sel + ' ' + document.getElementById('n-held').firstChild.textContent + ' ' + document.querySelector('#matrix td.sel').textContent.replace(/[^0-9]/g, '')`) === `bottle-cap/tripod.top.narrow.centre ${att.cell.improved.held} ${att.cell.improved.held}`
        && await waitFor(`(() => { const m = document.querySelector('#cell .shot video, #cell .shot img'); return !!m && (m.tagName === 'VIDEO' ? m.readyState >= 2 : m.naturalWidth > 0); })()`, 20000));
  check('Attributes says that it is a simulation and what is assumed', /^SIMULATION/.test(await ev(`document.querySelector('#cell .tagline').textContent`)) && await ev(`document.querySelectorAll('#cell details.fold li').length`) >= 6
        && /In simulation\. The same picks on a real hand are the step that follows/.test(await ev(`document.querySelector('#cell details.fold li').textContent`)));
  await ev(`document.querySelector('[data-plan="baseline"]').click()`);
  check('Attributes shows the default settings on their own', await ev(`document.body.dataset.plan + ' ' + document.querySelector('#matrix td.sel').textContent + ' ' + document.getElementById('all').textContent`) === `baseline ${att.cell.baseline.held} ${(100 * att.held.baseline / att.trials).toFixed(0)}%`);
  await ev(`document.querySelector('[data-plan="improved"]').click()`);
  await ev(`document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }))`);
  check('Attributes moves from cell to cell with the arrow keys', await ev(`document.body.dataset.sel + ' ' + location.hash`) === 'bottle-cap/tripod.top.narrow.end #bottle-cap/tripod.top.narrow.end');
  await ev(`(() => { const [o, a] = ${JSON.stringify(att.na)}.split('/'); const i = O.findIndex(x => x.id === o), j = A.findIndex(x => x.id === a); document.querySelector('#matrix td.c[data-o="' + i + '"][data-a="' + j + '"]').click(); })()`);
  check('A cell that cannot be tried says why and offers no run', await ev(`document.body.dataset.sel`) === att.na && await ev(`document.getElementById('reason').textContent.length > 10 && !document.getElementById('again') && /NOT APPLICABLE/.test(document.querySelector('#cell .tagline').textContent)`));
  await ev(`document.querySelector('#matrix td.c[data-o="' + O.findIndex(x => x.id === 'bottle-cap') + '"][data-a="' + A.findIndex(x => x.id === 'tripod.top.narrow.centre') + '"]').click()`);
  if (att.live) {
    await ev(`document.getElementById('again').click()`);
    check('Attributes runs the cell again here, or says what to install', await waitFor(`document.body.dataset.ran === 'bottle-cap/tripod.top.narrow.centre' && document.getElementById('local').className === 'same'`, 120000), await ev(`document.getElementById('local').textContent.slice(0, 90)`));
  } else {
    check('Attributes runs the cell again here, or says what to install', await ev(`!document.getElementById('again') && /pip install numpy mujoco/.test(document.querySelector('#cell .cmd').textContent)`), 'numpy and mujoco are not installed for this server');
  }
  check('Attributes shows no stray null or object', await ev(`!/\\[object Object\\]|undefined|\\bNaN\\b|\\bnull\\b/.test(document.body.innerText)`));
  await sleep(600);
  await shot('flow_attributes');
  await send('Page.navigate', { url: BASE + '/inhand?move=roll&t=5' });
  check('In-hand loads', await waitFor(`document.body.dataset.ready === 'inhand' && document.body.dataset.film === 'shown'`, 30000), await ev(`(document.querySelector('.err') || { textContent: '' }).textContent.slice(0, 120)`));
  const ih = JSON.parse(await ev(`fetch('/assets/physics/inhand.json').then(r => r.json()).then(d => JSON.stringify({ step: d.step_s, n: d.moves.length,
    moves: d.moves.map(m => ({ id: m.id, turned: m.report.nominal.turned, bytes: m.bytes.length / 2, turns: m.tracks.turns })) }))`));
  const rolled = ih.moves.find(m => m.id === 'roll');
  check('In-hand is a view of CyberPhysics and fits the window', await ev(`document.querySelector('header .stages a.on').id + ' ' + [...document.querySelectorAll('#views a')].map(a => a.dataset.view + (a.classList.contains('on') ? '*' : '')).join(',') + ' ' + (document.documentElement.scrollHeight <= innerHeight + 1)`) === 'rail-physics pinch,recordings,attributes,inhand*,diag true');
  check('In-hand lists every move of the file and opens the one of the address', await ev(`document.querySelectorAll('#list .row').length + ' ' + document.body.dataset.move + ' ' + document.querySelector('#list .row.on').dataset.move`) === `${ih.n} roll roll`);
  check('In-hand states the turns of the run as the file has them', await ev(`document.getElementById('turns').textContent + ' ' + document.getElementById('belongs').textContent`) === `${rolled.turned.toFixed(2)} passes the entry checks`);
  check('In-hand stops at the time of the address: the film, the clock and the turns so far', await ev(`(() => { const film = document.getElementById('film'); return film.paused && Math.abs(film.currentTime - 5) < 0.05 && document.getElementById('clock').textContent === '5.00 s'; })()`)
        && await ev(`document.getElementById('turns-now').textContent`) === rolled.turns[Math.round(5 / ih.step)].toFixed(2), await ev(`document.getElementById('clock').textContent + ' ' + document.getElementById('turns-now').textContent`));
  check('In-hand shows the whole controller: one cell per byte and one gauge per joint', await ev(`document.querySelectorAll('#bytes b').length + ' ' + document.querySelectorAll('#bytes s').length`) === `${rolled.bytes} ${rolled.bytes / 3}`);
  await ev(`document.getElementById('play').click()`);
  await sleep(1500);
  check('In-hand plays the film and the chart on one clock', await ev(`(() => { const t = parseFloat(document.getElementById('clock').textContent), film = document.getElementById('film'); return t > 5.5 && !film.paused && Math.abs(film.currentTime - t) < 0.3; })()`),
        await ev(`document.getElementById('clock').textContent + ' ' + document.getElementById('film').currentTime.toFixed(2)`));
  await ev(`document.getElementById('play').click()`);
  await ev(`document.querySelector('#list [data-move="knob"]').click()`);
  check('In-hand opens another move with its own film and measurements', await waitFor(`document.body.dataset.move === 'knob' && document.body.dataset.film === 'shown' && document.getElementById('film').src.endsWith('/assets/physics/inhand-knob.mp4')`, 20000)
        && await ev(`document.getElementById('turns').textContent + ' ' + document.querySelectorAll('#sweeps .strip').length + ' ' + new URL(location.href).searchParams.get('move')`) === `${ih.moves.find(m => m.id === 'knob').turned.toFixed(2)} 3 knob`);
  check('In-hand says that it is a simulation and what is assumed', /^SIMULATION/.test(await ev(`document.querySelector('#view .tagline').textContent`)) && await ev(`document.querySelectorAll('#result details.fold li').length`) >= 5
        && /Nothing here was run on a CyberDex hand/.test(await ev(`document.querySelector('#result details.fold li').textContent`)));
  check('In-hand shows no stray null or object', await ev(`!/\\[object Object\\]|undefined|\\bNaN\\b|\\bnull\\b/.test(document.body.innerText)`));
  await sleep(600);
  await shot('flow_inhand');  await send('Page.navigate', { url: BASE + '/memory' });
  check('CyberMemory loads', await waitFor(`document.body.dataset.ready === 'memory'`, 30000));
  const mem = JSON.parse(await ev(`fetch('/api/memory').then(r => r.json()).then(m => JSON.stringify({ s: m.skills.length, c: m.chains.length, p: m.problems.length }))`));
  check('memory holds the procedures and the chain of the steps, with no broken deposit', mem.c === 4 && mem.p === 0, JSON.stringify(mem));
  check('CyberMemory lists every deposit', await ev(`document.querySelectorAll('#rows > *').length`) >= mem.s + mem.c, await ev(`document.querySelectorAll('#rows > *').length`));
  check('CyberMemory opens on the first procedure', /trainable motion/.test(await ev(`document.getElementById('title').textContent`)) && await ev(`document.querySelectorAll('#steps .stepr').length`) === 10);
  check('A procedure step says when, how to judge, what to change and when to accept', await ev(`[...document.querySelectorAll('#insp .sop b')].map(b => b.textContent).join(' ')`) === 'When Agent checks Agent changes Agent accepts' && await ev(`!!document.querySelector('#insp .case .gain')`));
  check('A procedure says that its corrections came from people', /Corrections that people gave/.test(await ev(`(document.querySelector('#insp #source') || document.createElement('i')).textContent`)));
  check('CyberMemory shows no stray null or object', await ev(`!/\\[object Object\\]|undefined|\\bnull\\b/.test(document.body.innerText)`));
  await sleep(600);
  await shot('flow_memory');
  await ev(`[...document.querySelectorAll('#rows > *')].find(r => /22 steps/.test(r.textContent)).click()`);
  check('CyberMemory still holds the chain of the 22 steps', await waitFor(`/22 steps/.test(document.getElementById('title').textContent) && document.querySelectorAll('#steps .stepr').length === 10`, 5000));

  // ---- the manual: served by the app, opened from a screen at the page about it, and back to the screen ----
  await send('Page.navigate', { url: BASE + '/play' });
  await waitFor(`document.body.dataset.ready === 'play'`, 30000);
  check('the title bar of the level names the tutorial about it', await ev(`document.getElementById('flow-docs').getAttribute('href')`) === '/manual/tutorials/first-policy/', await ev(`document.getElementById('flow-docs').getAttribute('href')`));
  await ev(`document.getElementById('flow-docs').click()`);
  check('the manual opens from the screen, built from this checkout', await waitFor(`location.pathname === '/manual/tutorials/first-policy/' && document.body.dataset.ready === '1'`, 60000)
        && await ev(`document.querySelector('h1').textContent`) === 'Score a policy of your own', await ev(`location.pathname + ' ' + document.title`));
  await shot('manual_tutorial');
  await ev(`document.getElementById('open-screen').click()`);
  check('the tutorial opens its screen again', await waitFor(`location.pathname === '/play' && document.body.dataset.ready === 'play'`, 30000), await ev(`location.pathname`));
  await send('Page.navigate', { url: BASE + '/try' });
  await waitFor(`document.body.dataset.ready === 'try'`, 30000);
  await ev(`document.getElementById('nav-docs').click()`);
  check('the first screen opens the first page of the manual, and that page leads back to the pipeline', await waitFor(`location.pathname === '/manual/' && document.body.dataset.ready === '1'`, 30000)
        && await ev(`new URL(document.getElementById('to-app').href).pathname`) === '/', await ev(`location.pathname`));
  await ev(`document.getElementById('search-open').click()`);
  await ev(`(() => { const q = document.getElementById('q'); q.value = 'budget'; q.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  check('the search of the manual finds pages', await waitFor(`document.querySelectorAll('#hits li').length > 3`, 10000), await ev(`document.querySelectorAll('#hits li').length`));
  // ---- workspace page held at one stage, for the preview image ----
  await send('Page.navigate', { url: `${BASE}/workspace?t=9.7` });
  await waitFor(`/Ready/.test(document.getElementById('stage-status').textContent)`, 30000);
  await sleep(2000);
  await shot('workspace_preview');

  check('no console errors or exceptions', errors.length === 0, errors.slice(0, 4).join(' || '));
  console.log(`\n${failures ? failures + ' check(s) failed' : 'all checks passed'} · screenshots in ${OUT}`);
  ws.close(); chrome.kill();
  process.exit(failures ? 1 : 0);
})().catch(e => { console.error(e); chrome.kill(); process.exit(1); });
