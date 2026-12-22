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
const LOGO = `(() => { const i = document.querySelector('header .co-logo'); return !!i && i.complete && i.naturalWidth > 0 && i.getBoundingClientRect().height > 8; })()`;
const CHROME = process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
fs.mkdirSync(OUT, { recursive: true });
// The pages remember the guide and the backdrop in localStorage, so every run starts from an empty profile.
const PROFILE = path.join(os.tmpdir(), `cyberstudio-e2e-profile-${PORT}`);
fs.rmSync(PROFILE, { recursive: true, force: true });

const chrome = spawn(CHROME, [
  '--headless=new', '--lang=en-US', '--enable-webgl', '--ignore-gpu-blocklist', '--use-angle=metal', '--hide-scrollbars', '--autoplay-policy=no-user-gesture-required',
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
  check('practice finishes and shows the surrogate gate', await waitFor(`/SURROGATE GATE/.test(document.getElementById('fast-gate-badge').textContent)`, 30000),
        await ev(`document.getElementById('fast-gate-badge').textContent + ' | ' + document.getElementById('cert-sha').textContent`));
  check('certificate line carries the seed', /seed \d+/.test(await ev(`document.getElementById('cert-sha').textContent`)));
  check('the result is also said in one plain sentence', /\d%.*not a physics simulation/.test(await ev(`document.getElementById('plain-result').textContent`)));
  check('practice ticks step 2 of the guide', await ev(`document.getElementById('g-step-2').classList.contains('done')`));
  check('workspace has no language switch', await ev(`!document.getElementById('btn-lang') && document.documentElement.lang`) === 'en');
  await ev(`document.querySelector('.tab[data-tab="hub"]').click()`);
  await sleep(400);
  check('hub lists 9 skills', await ev(`document.querySelectorAll('#hub-list .skill-card').length`) === 9);
  check('the standalone skill offers its reference and no practice', await ev(`(() => { const c = [...document.querySelectorAll('#hub-list .skill-card')].find(c => /spray-bottle/.test(c.textContent)); return [...c.querySelectorAll('button')].map(b => b.textContent).join('|') + ' ' + [...document.getElementById('prac-skill').options].some(o => o.value === 'spray-bottle'); })()`) === 'Install|Reference replay false');
  check('3 skills offer a teacher replay', await ev(`[...document.querySelectorAll('#hub-list button')].filter(b => b.textContent === 'Teacher replay').length`) === 3);
  const badges = JSON.parse(await ev(`JSON.stringify([...document.querySelectorAll('#hub-list .skill-card')].map(c => [/spray-bottle/.test(c.textContent), [...c.querySelectorAll('.badge')].map(x => x.textContent.trim())]))`));
  check('every card shows evidence badges, and the standalone skill claims no practice evidence', badges.every(([alone, b]) => alone ? b.includes('kinematic reference') && !b.includes('surrogate') : b.includes('surrogate') && b.includes('keyframe preview')),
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
  check('workspace is the Bench view of CyberMimic', await ev(`document.querySelector('header .stages a.on').id + ' ' + [...document.querySelectorAll('#views a')].map(a => a.dataset.view + (a.classList.contains('on') ? '*' : '') + '=' + a.getAttribute('href')).join(' ')`) === 'rail-mimic overview=/mimic bench*=/workspace teacher=/replay arena=/arena');
  check('workspace carries the logo and the body tools in the shell', await ev(LOGO) && await ev(`['hdr-body-name', 'btn-adopt', 'btn-feishu', 'btn-mcp'].every(id => !!document.querySelector('#viewbar #' + id))`));
  check('workspace fits the window without scrolling', await ev(`document.documentElement.scrollHeight <= innerHeight + 1 && document.documentElement.scrollWidth <= innerWidth + 1`));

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
  check('replay page is the Teacher view of CyberMimic', await ev(`document.querySelector('#views a.on').dataset.view + ' ' + !!document.querySelector('#viewbar #skill-select') + ' ' + !document.getElementById('own-head')`) === 'teacher true true');
  await send('Page.navigate', { url: `${BASE}/replay?skill=spray-bottle&t=14` });
  check('spray reference shows as motion only: one hand, a bottle, no object state', await waitFor(`document.body.dataset.ready === 'spray-bottle'`)
        && await ev(`[present.join(''), !!object && !carton, hands.l.wrist.visible, document.getElementById('page-badge').textContent.startsWith('KINEMATIC REFERENCE'), document.getElementById('state-card').style.display, document.getElementById('tips-l').style.display, /closes on the object/.test(document.getElementById('phase').textContent)].join(' ')`) === 'r true false true none none true');
  await shot('replay_spray');

  // ---- physics lab page ----
  await send('Page.navigate', { url: `${BASE}/physics?scene=${SCENE}&t=3` });
  check('physics lab loads its recording', await waitFor(`(document.body.dataset.ready || '').startsWith('${SCENE}/')`, 30000), await ev(`document.body.dataset.ready`));
  check('physics lab lists its 4 probes and the 2 deformable-object probes', await ev(`[...document.querySelectorAll('#probes button')].slice(4).map(b => b.dataset.id).join(',') + ' ' + document.querySelectorAll('#probes button').length + ' ' + document.querySelector('#probes .group').textContent`) === 'bend-foam,pinch-foam 6 Deformable objects');
  check('hand forward kinematics matches the simulator', Number(await ev(`document.body.dataset.fkErrorMm`)) < 0.5, await ev(`document.body.dataset.fkErrorMm`) + ' mm');
  check('physics lab says what it is not', /NOT A POLICY/.test(await ev(`document.getElementById('page-badge').textContent`)) && await ev(`document.querySelectorAll('#limits li').length`) > 0);
  check('physics lab is the Diag view of CyberPhysics', await ev(`document.querySelector('header .stages a.on').id + ' ' + [...document.querySelectorAll('#views a')].map(a => a.dataset.view + (a.classList.contains('on') ? '*' : '') + '=' + a.getAttribute('href')).join(' ')`) === 'rail-physics eval=/measure fit=/fit diag*=/physics recordings=/physics/recordings');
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
  check('arena is the Arena view of CyberMimic and fits the window', await ev(`document.querySelector('#views a.on').dataset.view + ' ' + (document.documentElement.scrollHeight <= innerHeight + 1)`) === 'arena true');
  check('arena opens the 7 policies and the chain', await ev(`[...document.querySelectorAll('#units .unit')].map(b => b.dataset.unit).join(',')`) === 'cut-tape,open-box,lift-box,pour-parts,tidy-up,glue-base,assemble-tree,chain');
  check('season badge says the place carries no weight', /NO RANKING WEIGHT/.test(await ev(`document.getElementById('season-badge').textContent`)));
  check('practice-model board lists the four baselines', await ev(`document.querySelectorAll('#board-surrogate tr').length`) >= 5);
  check('physics board is empty and says what an entry needs', /No physics entries yet/.test(await ev(`document.getElementById('board-policy_evaluation').textContent`)));
  check('7 rules and 5 known limits are shown', await ev(`document.querySelectorAll('#rules li').length + '/' + document.querySelectorAll('#limits li').length`) === '7/5');
  await ev(`document.querySelector('#units .unit[data-unit="chain"]').click()`);
  const rowsBefore = await ev(`document.querySelectorAll('#board-surrogate tr').length`);
  await ev(`document.getElementById('in-author').value = 'e2e'; document.getElementById('in-model').value = 'e2e-model'; document.getElementById('btn-submit').click()`);
  check('chain entry from the practiced body is scored and placed', await waitFor(`document.getElementById('msg').dataset.state === 'ok'`, 30000), (await ev(`document.getElementById('msg').textContent`)).slice(0, 70));
  check('entry appears on the chain board', await ev(`document.querySelectorAll('#board-surrogate tr').length`) === rowsBefore + 1);
  check('declared model is on the model board', /e2e-model/.test(await ev(`document.getElementById('models').textContent`)));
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
  check('title bar links the stages in order', await ev(`[...document.querySelectorAll('header .stages a')].map(a => a.getAttribute('href')).join(' ')`) === '/ /data /scribe /mimic /measure /memory');
  check('CyberMimic and CyberPhysics share one step, and deployment is shown as not built', await ev(`[...document.querySelectorAll('#rail-pair a')].map(a => a.id).join(',') + ' ' + document.getElementById('rail-deploy').tagName + ' ' + !!document.getElementById('node-deploy')`) === 'rail-mimic,rail-physics SPAN true',
        await ev(`[...document.querySelectorAll('#rail-pair a')].map(a => a.id).join(',')`));
  check('pipeline carries the logo', await ev(LOGO));
  check('pipeline fits the window without scrolling', await ev(`document.documentElement.scrollHeight <= innerHeight + 1 && document.documentElement.scrollWidth <= innerWidth + 1`));
  check('pipeline leads into the first stage and offers the bench', await ev(`document.getElementById('flow-next').getAttribute('href') + ' ' + !!document.querySelector('#node-mimic [data-href="/workspace"]')`) === '/data true');
  check('title bar shows how the run stands at each stage', await waitFor(`['data', 'scribe', 'mimic', 'physics', 'memory'].map(s => document.getElementById('rail-' + s).dataset.tone).join(' ') === 'ok ok warn warn warn'`, 8000), await ev(`['data', 'scribe', 'mimic', 'physics', 'memory'].map(s => document.getElementById('rail-' + s).dataset.tone).join(' ')`));
  await sleep(800);
  await shot('flow_pipeline');

  await send('Page.navigate', { url: BASE + '/data' });
  check('CyberData loads', await waitFor(`document.body.dataset.ready === 'data'`, 30000));
  check('CyberData lists scene types', await ev(`document.querySelectorAll('#scenes > *').length`) >= 3, await ev(`document.querySelectorAll('#scenes > *').length`));
  check('CyberData shows a scene with its inspector', await ev(`document.getElementById('scene-name').textContent.trim().length > 0 && document.getElementById('insp').textContent.trim().length > 0`));
  check('CyberData offers the room of its recording', await ev(`document.getElementById('to-scene').getAttribute('href') + ' ' + [...document.querySelectorAll('#views a')].map(a => a.dataset.view).join(',')`) === '/scene library,scene');
  await sleep(600);
  await shot('flow_data');

  await send('Page.navigate', { url: BASE + '/scene?t=52' });
  check('Scene loads the room of the recording', await waitFor(`document.body.dataset.ready === 'scene'`, 40000) && await ev(`!document.querySelector('#insp .err')`), await ev(`document.body.dataset.ready`));
  check('Scene lists the 23 subtasks and marks them on the timeline', await ev(`document.querySelectorAll('#segs .row').length + '/' + document.querySelectorAll('#bands .band').length`) === '23/23');
  check('Scene draws the room and holds the asked moment', await ev(`(() => { const c = document.querySelector('#stage canvas'); return !!c && c.width > 300 && c.height > 300; })()`)
        && await ev(`document.querySelector('#segs .row.on').dataset.seg + ' ' + document.getElementById('insp-title').textContent`) === 'S08 Subtask · S08', await ev(`document.querySelector('#segs .row.on').dataset.seg`));
  check('Scene says which objects of the twin move and that the CyberDex clip is not loaded', await ev(`document.querySelectorAll('#insp .tags i').length`) >= 1 && /not loaded here/.test(await ev(`document.getElementById('insp').textContent`)));
  await sleep(1200);
  await shot('flow_scene');

  await send('Page.navigate', { url: BASE + '/scribe' });
  check('CyberScribe loads', await waitFor(`document.body.dataset.ready === 'scribe'`, 40000), await ev(`document.body.dataset.ready`));
  check('CyberScribe lists the sub-clips cut from touch', await ev(`document.querySelectorAll('#clips > *').length`) === 39, await ev(`document.querySelectorAll('#clips > *').length`));
  check('CyberScribe shows the tactile pane and the timeline', await ev(`['touch', 'time', 'pose', 'viewer', 'say'].every(id => { const r = document.getElementById(id).getBoundingClientRect(); return r.width > 100 && r.height > 60; })`));
  const media = await ev(`fetch('/api/media').then(r => r.json()).then(m => m.files.includes('ego_full.mp4'))`);
  check('CyberScribe plays the head-camera video when it is installed, and says so when it is not', await waitFor(`document.getElementById('panel').dataset.video === '${media ? 'on' : 'off'}'`, 15000)
        && (media || /NOT INSTALLED/.test(await ev(`document.querySelector('[data-novideo]').textContent`))), media ? 'installed' : 'not installed');
  await sleep(1500);
  await shot('flow_scribe');

  await send('Page.navigate', { url: BASE + '/mimic' });
  check('CyberMimic loads', await waitFor(`document.body.dataset.ready === 'mimic'`, 30000));
  check('CyberMimic has the two units', await ev(`[...document.querySelectorAll('#unit-tabs button')].map(b => b.dataset.unit).join(',')`) === 'chain,hand');
  check('CyberMimic opens into the bench, the teacher and the arena', await ev(`[...document.querySelectorAll('#views a')].map(a => a.dataset.view).join(',')`) === 'overview,bench,teacher,arena');
  check('CyberMimic rows are text, not objects', await ev(`document.querySelectorAll('#rows > *').length > 0 && !/\\[object Object\\]|undefined|null/.test(document.getElementById('list').textContent)`));
  await ev(`document.querySelector('#unit-tabs [data-unit="hand"]').click()`);
  check('unit B draws CyberDex in 3D and can replay with the fitted friction', await ev(`document.body.dataset.twin`) === '3d'
        && await ev(`(() => { const c = document.getElementById('gl-dex'); return !!c && c.width > 200 && c.height > 200 && !document.getElementById('runs').hidden; })()`)
        && await ev(`(() => { document.querySelector('#runs [data-run="fit"]').click(); const r = document.body.dataset.run; document.querySelector('#runs [data-run="model"]').click(); return r; })()`) === 'fit');
  check('CyberMimic says what it sends to and gets from CyberPhysics', /In parallel with CyberPhysics.*Sends the reference replay.*Gets fitted contact parameters/.test(await ev(`document.getElementById('exchange').textContent`)),
        (await ev(`document.getElementById('exchange').textContent`)).slice(0, 90));
  await sleep(600);
  await shot('flow_mimic');
  await ev(`document.querySelector('#unit-tabs [data-unit="chain"]').click()`);
  check('unit A opens into the bench, with a preview of it', await ev(`document.getElementById('bench-card').getAttribute('href')`) === '/workspace'
        && await waitFor(`document.querySelector('#bench-card video').readyState >= 2`, 15000));
  await sleep(900);
  await shot('flow_mimic_chain');

  await send('Page.navigate', { url: BASE + '/measure' });
  check('CyberPhysics loads', await waitFor(`document.body.dataset.ready === 'measure'`, 30000));
  check('CyberPhysics says the piece was not lifted', /not lifted|Not lifted|left behind|FAIL|failure/i.test(await ev(`document.getElementById('result').textContent`)), (await ev(`document.getElementById('result').textContent`)).slice(0, 90));
  check('CyberPhysics lists its views with Eval open', await ev(`[...document.querySelectorAll('#views a')].map(a => a.dataset.view + (a.classList.contains('on') ? '*' : '')).join(',')`) === 'eval*,fit,diag,recordings');
  check('CyberPhysics plots contact on a canvas', await ev(`(() => { const c = document.getElementById('plot'); return c.width > 200 && c.height > 100; })()`));
  check('Eval shows the recording, the hand twin and CyberDex side by side', await waitFor(`document.getElementById('v-rec').readyState >= 2`, 15000) && await ev(`document.body.dataset.twin`) === '3d'
        && await ev(`['gl-twin', 'gl-dex'].every(id => { const c = document.getElementById(id); return !!c && c.width > 200 && c.height > 200; })`));
  check('Eval reads the 11 glove sites as a raw signal', await ev(`document.querySelectorAll('#glove .g').length + ' ' + /raw/.test(document.querySelector('#glove h5').textContent)`) === '11 true');
  await sleep(600);
  await shot('flow_physics');
  await ev(`document.querySelector('#runs [data-run="fit"]').click()`);
  check('Eval replays with the fitted friction on request', await ev(`document.body.dataset.run + ' ' + document.querySelector('#runs .on').dataset.run`) === 'fit fit'
        && /friction 0\.7/.test(await ev(`document.getElementById('result').textContent`)), (await ev(`document.getElementById('result').textContent`)).slice(0, 90));
  await sleep(600);
  await shot('flow_physics_fit');

  await send('Page.navigate', { url: BASE + '/fit' });
  check('Fit loads', await waitFor(`document.body.dataset.ready === 'fit'`, 30000));
  check('Fit is a view of CyberPhysics and fits the window', await ev(`[...document.querySelectorAll('#views a')].map(a => a.dataset.view + (a.classList.contains('on') ? '*' : '')).join(',') + ' ' + (document.documentElement.scrollHeight <= innerHeight + 1)`) === 'eval,fit*,diag,recordings true');
  const grid = JSON.parse(await ev(`fetch('/assets/scribe/scribe-fit.json').then(r => r.json()).then(f => JSON.stringify({ cells: f.grid.pad_friction.length * f.grid.mass_kg.length, starts: f.grid.starts, base: f.baseline.pad_friction, best: f.fitted.pad_friction }))`));
  check('Fit maps every cell of the grid', await ev(`document.querySelectorAll('#cells > *').length`) === grid.cells, JSON.stringify(grid));
  check('Fit states the before and after, and what is left for a policy', new RegExp(`friction ${grid.base} → ${grid.best}.*left for a policy`).test(await ev(`document.getElementById('delta').textContent`)), (await ev(`document.getElementById('delta').textContent`)).slice(0, 90));
  check('Fit says what it sends to CyberMimic', /In parallel with CyberMimic.*Sends fitted contact parameters/.test(await ev(`document.getElementById('exchange').textContent`)));
  await sleep(600);
  await shot('flow_fit');

  await send('Page.navigate', { url: BASE + '/memory' });
  check('CyberMemory loads', await waitFor(`document.body.dataset.ready === 'memory'`, 30000));
  const mem = JSON.parse(await ev(`fetch('/api/memory').then(r => r.json()).then(m => JSON.stringify({ s: m.skills.length, c: m.chains.length, p: m.problems.length }))`));
  check('memory holds a skill and a chain, with no broken deposit', mem.s >= 1 && mem.c >= 1 && mem.p === 0, JSON.stringify(mem));
  check('CyberMemory lists every deposit', await ev(`document.querySelectorAll('#rows > *').length`) >= mem.s + mem.c, await ev(`document.querySelectorAll('#rows > *').length`));
  check('CyberMemory shows no stray null or object', await ev(`!/\\[object Object\\]|undefined|\\bnull\\b/.test(document.body.innerText)`));
  await sleep(600);
  await shot('flow_memory');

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
