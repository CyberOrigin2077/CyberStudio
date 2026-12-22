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
// The pages remember the language and the guide in localStorage, so every run starts from an empty profile, in English.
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
  await send('Page.navigate', { url: BASE + '/' });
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
  await ev(`document.getElementById('btn-lang').click()`);
  check('workspace switches to Chinese', await ev(`document.documentElement.lang`) === 'zh-CN' && /练/.test(await ev(`document.getElementById('btn-practice').textContent`)) && /不是物理仿真/.test(await ev(`document.getElementById('plain-result').textContent`)));
  await shot('workspace_cn');
  await ev(`document.getElementById('btn-lang').click()`);
  check('and back to English', await ev(`document.getElementById('btn-practice').textContent`) === 'Start practice');
  await ev(`document.querySelector('.tab[data-tab="hub"]').click()`);
  await sleep(400);
  check('hub lists 8 skills', await ev(`document.querySelectorAll('#hub-list .skill-card').length`) === 8);
  check('3 skills offer a teacher replay', await ev(`[...document.querySelectorAll('#hub-list button')].filter(b => b.textContent === 'Teacher replay').length`) === 3);
  check('every card shows evidence badges', await ev(`[...document.querySelectorAll('#hub-list .skill-card')].every(c => /surrogate/.test(c.textContent) && /keyframe preview/.test(c.textContent))`));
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
  check('workspace links to the arena', await ev(`!!document.getElementById('btn-arena')`));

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

  // ---- physics lab page ----
  await send('Page.navigate', { url: `${BASE}/physics?scene=${SCENE}&t=3` });
  check('physics lab loads its recording', await waitFor(`(document.body.dataset.ready || '').startsWith('${SCENE}/')`, 30000), await ev(`document.body.dataset.ready`));
  check('physics lab lists 4 probes', await ev(`document.querySelectorAll('#probes button').length`) === 4);
  check('hand forward kinematics matches the simulator', Number(await ev(`document.body.dataset.fkErrorMm`)) < 0.5, await ev(`document.body.dataset.fkErrorMm`) + ' mm');
  check('physics lab says what it is not', /NOT A POLICY/.test(await ev(`document.getElementById('badge').textContent`)) && await ev(`document.querySelectorAll('#limits li').length`) > 0);
  check('every recorded check is listed as passed', await ev(`document.querySelectorAll('#checks .check').length > 0 && document.querySelectorAll('#checks .bad').length === 0`));
  check('physics lab carries the logo', await ev(LOGO));
  await sleep(1500);
  await shot('physics_lab');

  // ---- arena page ----
  await send('Page.navigate', { url: BASE + '/arena' });
  check('arena page loads', await waitFor(`document.body.dataset.ready === 'arena'`, 30000));
  check('arena carries the logo', await ev(LOGO));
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
  await ev(`document.getElementById('lang').click()`);
  check('arena switches to Chinese', /规则/.test(await ev(`document.getElementById('rules-title').textContent`)) && /名次不作数/.test(await ev(`document.getElementById('season-badge').textContent`)));
  await shot('arena_cn');

  // ---- workspace page held at one stage, for the preview image ----
  await send('Page.navigate', { url: `${BASE}/?t=9.7` });
  await waitFor(`/Ready/.test(document.getElementById('stage-status').textContent)`, 30000);
  await sleep(2000);
  await shot('workspace_preview');

  check('no console errors or exceptions', errors.length === 0, errors.slice(0, 4).join(' || '));
  console.log(`\n${failures ? failures + ' check(s) failed' : 'all checks passed'} · screenshots in ${OUT}`);
  ws.close(); chrome.kill();
  process.exit(failures ? 1 : 0);
})().catch(e => { console.error(e); chrome.kill(); process.exit(1); });
