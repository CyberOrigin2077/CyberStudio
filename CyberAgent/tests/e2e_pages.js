// Browser check of the static copy with no dependencies: opens every screen of the flow the way a static host serves it,
// over the Chrome DevTools Protocol.
//   python3 packaging/pages.py --base /CyberStudio --serve 8800      (in another terminal)
//   BASE=http://127.0.0.1:8800/CyberStudio node tests/e2e_pages.js
// Env: BASE (default http://127.0.0.1:8800/CyberStudio), CHROME (browser binary), OUT (screenshot folder), CDP_PORT.
const { spawn } = require('child_process');
const http = require('http');
const fs = require('fs');
const os = require('os');
const path = require('path');

const BASE = (process.env.BASE || 'http://127.0.0.1:8800/CyberStudio').replace(/\/$/, '');
const ROOT = new URL(BASE + '/').pathname.replace(/\/$/, '');   // the path the copy is served under, '' at the root of a host
const OUT = process.env.OUT || path.join(os.tmpdir(), 'cyberstudio-e2e-pages');
const HOST = new URL(BASE + '/').origin;                        // the public board is read from another host and is not part of the copy
const REPO = 'https://github.com/CyberOrigin2077/CyberStudio';   // every screen names it: a copy has no other way back to its source
const PORT = Number(process.env.CDP_PORT || 9467);
const CHROME = process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
fs.mkdirSync(OUT, { recursive: true });
const PROFILE = path.join(os.tmpdir(), `cyberstudio-e2e-pages-profile-${PORT}`);
fs.rmSync(PROFILE, { recursive: true, force: true });

const chrome = spawn(CHROME, [
  '--headless=new', '--lang=en-US', '--disable-backgrounding-occluded-windows', '--disable-renderer-backgrounding', '--enable-webgl', '--ignore-gpu-blocklist', '--use-angle=metal', '--hide-scrollbars', '--autoplay-policy=no-user-gesture-required',
  '--window-size=1440,900', `--remote-debugging-port=${PORT}`, `--user-data-dir=${PROFILE}`, 'about:blank'], { stdio: 'ignore' });
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const getJson = (url) => new Promise((res, rej) => http.get(url, r => { let d = ''; r.on('data', c => d += c); r.on('end', () => res(JSON.parse(d))); }).on('error', rej));

let failures = 0;
function check(name, ok, detail = '') {
  if (!ok) failures++;
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail !== '' ? '  [' + detail + ']' : ''}`);
}

// name, address, what the screen says when it is ready
const SCREENS = [
  ['Pipeline', '/', `document.body.dataset.ready === 'home'`],
  ['CyberData', '/data/', `document.body.dataset.ready === 'data'`],
  ['Scene', '/scene/', `document.body.dataset.ready === 'scene'`],
  ['CyberScribe', '/scribe/', `document.body.dataset.ready === 'scribe'`],
  ['Pinch', '/pinch/', `document.body.dataset.ready === 'measure'`],
  ['Friction fit', '/fit/', `document.body.dataset.ready === 'fit'`],
  ['Plate slide', '/slide/?t=3.42', `document.body.dataset.ready === 'slide'`],
  ['Objects', '/physics/recordings/?object=plate&view=simulation', `document.body.dataset.ready === 'simulation-plate'`],
  ['Diag', '/physics/?scene=lab', `/^lab\\//.test(document.body.dataset.ready || '')`],
  ['Attributes', '/attributes/', `document.body.dataset.ready === 'attributes'`],
  ['CyberMimic', '/mimic/', `document.body.dataset.ready === 'mimic'`],
  ['Chain', '/measure/', `document.body.dataset.ready === 'measure'`],
  ['Play', '/play/', `document.body.dataset.ready === 'play'`],
  ['Try', '/try/', `document.body.dataset.ready === 'try'`],
  ['CyberMemory', '/memory/', `document.body.dataset.ready === 'memory'`],
];

(async () => {
  let page;
  for (let i = 0; i < 60 && !page; i++) {
    try { page = (await getJson(`http://127.0.0.1:${PORT}/json`)).find(t => t.type === 'page'); } catch (e) {}
    if (!page) await sleep(250);
  }
  const ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise(r => ws.onopen = r);
  let id = 0; const pending = new Map(); const errors = []; let missing = []; const asked = new Map();
  ws.onmessage = (m) => {
    const msg = JSON.parse(m.data);
    if (msg.id && pending.has(msg.id)) { pending.get(msg.id)(msg.result || msg.error); pending.delete(msg.id); }
    if (msg.method === 'Runtime.exceptionThrown') errors.push('EXC ' + JSON.stringify(msg.params.exceptionDetails).slice(0, 400));
    if (msg.method === 'Runtime.consoleAPICalled' && msg.params.type === 'error') errors.push('console.error ' + msg.params.args.map(a => a.value || a.description).join(' ').slice(0, 300));
    if (msg.method === 'Network.requestWillBeSent') asked.set(msg.params.requestId, msg.params.request.url);
    if (msg.method === 'Network.responseReceived' && msg.params.response.status >= 400 && msg.params.response.url.startsWith(HOST)) missing.push(msg.params.response.status + ' ' + msg.params.response.url);
    if (msg.method === 'Network.loadingFailed' && !msg.params.canceled && (asked.get(msg.params.requestId) || HOST).startsWith(HOST)) missing.push(msg.params.errorText + ' ' + (asked.get(msg.params.requestId) || ''));
  };
  const send = (method, params = {}) => new Promise(r => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
  const ev = async (expr) => { const r = await send('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true }); return r.result ? r.result.value : JSON.stringify(r); };
  const shot = async (name) => { const r = await send('Page.captureScreenshot', { format: 'png' }); fs.writeFileSync(path.join(OUT, `${name}.png`), Buffer.from(r.data, 'base64')); };
  const waitFor = async (expr, ms = 20000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (await ev(expr)) return true; await sleep(300); } return false; };
  const open = async (address) => { missing = []; await send('Page.navigate', { url: BASE + address }); };
  await send('Runtime.enable'); await send('Page.enable'); await send('Network.enable');
  await send('Emulation.setFocusEmulationEnabled', { enabled: true }).catch(() => {});

  for (const [name, address, ready] of SCREENS) {
    await open(address);
    check(`${name} opens from the static copy`, await waitFor(ready, 60000), await ev(`document.body.dataset.ready || document.title`));
    check(`${name} carries the lines of the static copy`, await ev(`document.documentElement.dataset.static`) === (ROOT || '/'));
    const links = await ev(`[...document.querySelectorAll('header.top a:not(#flow-repo), #views a')].map(a => a.pathname).filter(p => !(p.startsWith('${ROOT}/') && p.endsWith('/'))).join(' ')`);
    check(`${name} links to screens of the copy only`, links === '', links);
    const back = await ev(`[...document.querySelectorAll('#flow-repo, #repo, #nav-github')].filter(a => a.getClientRects().length).map(a => a.href).join(' ')`);
    check(`${name} leads back to the repository`, back === REPO, back);
    await sleep(1200);
    check(`${name} asks for nothing the copy lacks`, missing.length === 0, missing.slice(0, 4).join(' | '));
    await shot('pages_' + name.toLowerCase().replace(/[^a-z]+/g, '_'));
  }

  await open('/data/');
  check('the title bar is coloured by the answer written for /api/flow', await waitFor(`!!document.getElementById('rail-physics') && !!document.getElementById('rail-physics').dataset.tone`, 15000));
  await ev(`document.getElementById('flow-next').click()`);
  check('the next stage opens from the title bar', await waitFor(`document.body.dataset.ready === 'scribe' && location.pathname === '${ROOT}/scribe/'`, 30000), await ev(`location.pathname`));
  check('CyberScribe plays the head camera from the copy', await waitFor(`[...document.querySelectorAll('video')].some(v => v.src.endsWith('${ROOT}/media/ego_full.mp4') && v.readyState >= 2)`, 20000));

  await open('/pinch/');
  check('Pinch shows the recording and the two 3D scenes', await waitFor(`document.body.dataset.ready === 'measure' && document.getElementById('v-rec').readyState >= 2 && document.body.dataset.twin === '3d'`, 30000));

  // A row of the exchange that points at the screen it is on is plain text. The copy serves a screen as a folder.
  await open('/measure/');
  await waitFor(`document.querySelectorAll('#exchange .x-row').length === 2`, 30000);
  check('Chain links only the row of the exchange that leads elsewhere', await ev(`[...document.querySelectorAll('#exchange .x-row')].map(r => r.tagName + (r.getAttribute('href') || '')).join(' ')`) === `DIV A${ROOT}/fit/`,
        await ev(`[...document.querySelectorAll('#exchange .x-row')].map(r => r.tagName + (r.getAttribute('href') || '')).join(' ')`));

  await open('/slide/?t=3.42');
  check('Plate slide draws both pictures from the film of the copy', await waitFor(`document.body.dataset.ready === 'slide' && document.body.dataset.film === 'shown' && document.getElementById('film').src.endsWith('${ROOT}/assets/physics/plate-slide.mp4')`, 30000)
        && await ev(`new URL(document.getElementById('filed').href).pathname + ' ' + new URL(document.getElementById('to-pinch').href).pathname`) === `${ROOT}/physics/recordings/ ${ROOT}/pinch/`);

  await open('/physics/recordings/?object=plate&view=simulation');
  await waitFor(`document.body.dataset.ready === 'simulation-plate'`, 60000);
  const plate = JSON.parse(await ev(`fetch('${ROOT}/api/physics/parameters?scene=plate').then(r => r.json()).then(p => JSON.stringify({ all: p.records.length, own: p.records.filter(r => r.asset === 'plate' && r.kind === 'fit').length }))`));
  check('Objects reads the parameters of a scene from their file', plate.all > 0 && await waitFor(`document.querySelectorAll('#known div').length === ${plate.own}`, 10000), JSON.stringify(plate));
  const MEDIA = 'https://media.githubusercontent.com/media/CyberOrigin2077/CyberStudio/main/CyberAgent/cyberstudio/web';
  const downloads = await ev(`Promise.all(['object', 'sceneZip', 'param', 'all'].map(id => { const a = document.getElementById(id);
    a.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }));
    if (a.href.startsWith('${MEDIA}/')) return 'apart:' + a.href.slice(${MEDIA.length});
    return fetch(a.href, { method: 'HEAD' }).then(r => (r.ok ? '' : r.status + ' ') + new URL(a.href).pathname.slice(${ROOT.length})); })).then(list => list.join(' '))`);
  // The archives that Git LFS holds are not in the copy: their links leave for the address that hands them out, which this suite does not ask.
  check('every download of Objects points at a file of the copy, or at the address that hands out what Git LFS holds',
    downloads === 'apart:/assets/physics/live/entries/objects/plate.zip /assets/physics/live/downloads/plate.zip /assets/physics/live/entries/parameters/plate.json apart:/assets/physics/live/kitchen/collection.zip', downloads);
  await ev(`document.querySelector('#objects a[data-object="bread"]').click()`);
  check('Objects moves to another scene without leaving the copy', await waitFor(`document.body.dataset.ready === 'part-bread' && location.pathname === '${ROOT}/physics/recordings/'`, 60000), await ev(`location.href`));
  await open('/physics/recordings/?object=ivory-chopstick&view=recording&take=164907');
  check('Objects loads the glove and both chopsticks under the site base', await waitFor(`document.querySelector('#motion[data-ready=true][data-take="164907"] #trajectory canvas') && !document.getElementById('gripReplay').hidden`, 90000), await ev(`document.body.dataset.ready`));
  check('the close-up asks for nothing the copy lacks', missing.length === 0, missing.slice(0, 4).join(' | '));
  // What Git LFS holds is not in the copy. A link to it leaves for the address that hands the file out; a link to a file of the copy stays.
  const farLinks = await ev(`(() => {
    const made = ['kitchen/collection.zip', 'kitchen/video/164907.mp4'].map(name => document.body.appendChild(Object.assign(document.createElement('a'), { href: '${ROOT}/assets/physics/live/' + name, hidden: true })));
    for (const a of made) a.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }));
    const hrefs = made.map(a => a.href.replace(location.origin, ''));
    for (const a of made) a.remove();
    return hrefs.join(' ');
  })()`);
  check('a link made later is sent the same way, and a link to a file of the copy stays', farLinks === `${MEDIA}/assets/physics/live/kitchen/collection.zip ${ROOT}/assets/physics/live/kitchen/video/164907.mp4`, farLinks);

  await open('/physics/?scene=xmas');
  check('Diag unpacks its recording, which a static host hands out packed', await waitFor(`/^xmas\\//.test(document.body.dataset.ready || '')`, 60000)
        && await ev(`fetch('${ROOT}/assets/physics/soft.json.gz').then(r => r.json()).then(d => typeof d === 'object' && Object.keys(d).length > 0)`));

  await open('/play/?run=random-search&rung=3&start=0');
  check('Play replays a rollout made with the level and says how to play at home', await waitFor(`document.body.dataset.ready === 'play' && document.body.dataset.live === '0' && document.body.dataset.twin === '3d' && !document.getElementById('verdict-chip').hidden`, 60000)
        && await ev(`document.querySelectorAll('#grid .c.kept').length > 0 && !document.getElementById('btn-score') && /pip install numpy mujoco/.test(document.getElementById('yours').textContent)`), await ev(`document.getElementById('notice').textContent`));
  check('the rollout on show asks for nothing the copy lacks', missing.length === 0, missing.slice(0, 4).join(' | '));
  check('Play says whether the public board is open, and offers no entry from a copy that cannot prepare one', await waitFor(`['0', '1'].includes(document.getElementById('public').dataset.open)`, 20000)
        && await ev(`!document.getElementById('btn-public') && (document.getElementById('public').dataset.open === '1' ? !!document.querySelector('#public table') : /not open yet/.test(document.getElementById('public').textContent))`), await ev(`document.getElementById('public').textContent.slice(0, 80)`));
  await open('/try/');
  check('Try replays the rollouts made with the level and offers no simulation', await waitFor(`document.body.dataset.ready === 'try' && document.body.dataset.state === 'ok' && document.body.dataset.twin === '3d'`, 60000)
        && await ev(`document.body.dataset.live === '0' && !document.getElementById('again') && /cannot simulate a new grip/.test(document.getElementById('here-say').textContent) && document.getElementById('kind-chip').textContent === 'RECORDED SIMULATION'`), await ev(`document.body.dataset.reason || document.getElementById('here').textContent.slice(0, 80)`));
  const links = await ev(`[document.querySelector('header.bar .brand-home'), document.getElementById('nav-how'), document.getElementById('to-play'), document.getElementById('refused-open')].map(a => a.pathname).join(' ')`);
  check('every link of the first screen stays in the copy', links === `${ROOT}/try/ ${ROOT}/ ${ROOT}/play/ ${ROOT}/try/`, links);
  const manual = await ev(`[document.getElementById('nav-docs'), document.getElementById('nav-install')].map(a => a.pathname).join(' ')`);
  check('the first screen names the manual of the copy for the docs and for the install', manual === `${ROOT}/manual/ ${ROOT}/manual/start/install/`, manual);
  await ev(`document.getElementById('skip').click()`);
  const failed = await waitFor(`document.body.dataset.verdict === 'fail'`, 5000);
  check('the copy says why the grip fails from what was recorded: a marked guess, what was measured, what is not available, and no package to make', failed && await ev(`(() => { const g = document.getElementById('guess'); document.getElementById('explain').open = true;
    return [typeof Vocab.label, !g.hidden && g.querySelector('.chip').textContent, document.getElementById('where').dataset.check, document.querySelectorAll('#facts li').length > 2,
      [...document.querySelectorAll('#gone li')].map(li => li.dataset.field).join(','), document.getElementById('pack').hidden].join(' | '); })()`) === 'function | A GUESS · NOT MEASURED | lifted | true | pad_slip,friction_margin,turn_by_step,joint_torque | true',
        await ev(`document.getElementById('guess').textContent.slice(0, 140)`));
  await ev(`document.getElementById('another').click()`);
  const moved = await waitFor(`document.body.dataset.run === 'random-search' && document.body.dataset.playing === '1'`, 15000);
  await ev(`document.getElementById('skip').click()`);
  check('Try switches the grip from the copy: the first fails, the other passes', failed && moved && await waitFor(`document.body.dataset.verdict === 'pass'`, 5000), await ev(`document.body.dataset.run + ' ' + document.body.dataset.verdict`));
  const still = await ev(`s + ' ' + performance.getEntriesByType('resource').length`);
  await ev(`document.getElementById('stricter').click(); document.getElementById('stricter').click()`);
  check('Try judges the same run again with a stricter circle and asks for nothing', await ev(`[document.body.dataset.circle, document.body.dataset.verdict, document.body.dataset.official, document.getElementById('circle-note').textContent].join(' ')`) === '10 fail pass Only the standard changed. The hand did not move.'
        && await ev(`s + ' ' + performance.getEntriesByType('resource').length`) === still, still);
  check('where nothing can simulate the main button is the way to a machine that can', await ev(`[document.body.dataset.outcome, document.body.dataset.action, document.getElementById('another').textContent, document.getElementById('carry').hidden].join(' | ')`) === 'your-standard | install | Continue on my computer | true'
        && /^No recorded grip passes your 10 mm circle\. The level itself still passes this run\. This page replays recordings and cannot try a new grip\./.test(await ev(`document.getElementById('next').textContent`)), await ev(`document.getElementById('another').textContent + ' · ' + document.getElementById('next').textContent`));
  await ev(`document.getElementById('another').click()`);
  check('it shows how to install the app and the address that opens this cell, this grip and this circle there, and asks for nothing', await ev(`[document.body.dataset.carry, document.getElementById('carry').hidden, document.querySelector('#carry h4').textContent,
        /^git clone https:\\/\\/github\\.com\\/CyberOrigin2077\\/CyberStudio\\.git\\ncd CyberStudio\\npip install "\\.\\/CyberAgent\\[physics\\]"\\ncyberstudio run$/.test(document.getElementById('carry-install').textContent),
        document.getElementById('carry-link').textContent, document.querySelector('#carry-fine a').pathname, document.getElementById('agent').hidden].join(' | ')`)
          === `1 | false | Continue on my computer | true | http://127.0.0.1:8791/try?c=${await ev(`C.ref`)}&run=random-search&circle=10&hand=1 | ${ROOT}/manual/tutorials/connect-agent/ | true`
        && await ev(`s + ' ' + performance.getEntriesByType('resource').length`) === still, await ev(`document.getElementById('carry').textContent.slice(0, 200)`));
  check('the copy offers no workspace to carry the challenge to and no search, counts nothing and says so', await ev(`[!document.getElementById('to-workspace'), document.getElementById('agent').hidden, Events.where, document.documentElement.dataset.events, document.getElementById('count').textContent].join(' | ')`) === 'true | true | page |  | This copy counts nothing and sends nothing.',
        await ev(`Events.where + ' | ' + document.getElementById('count').textContent`));
  await ev(`window.__copied = []; Object.defineProperty(navigator.clipboard, 'writeText', { configurable: true, value: async t => { window.__copied.push(t); } }); document.getElementById('copy').click()`);
  const sent = `/try/?c=${await ev(`C.ref`)}&run=random-search&circle=10&from=link`;
  check('a link copied in the copy is the address of the copy, with the grip and the circle on show', await waitFor(`document.getElementById('copy-note').dataset.copied === '1'`, 8000)
        && await ev(`[document.getElementById('link').textContent, window.__copied[0], document.getElementById('copy-note').dataset.where, document.getElementById('copy-note').textContent].join(' | ')`)
          === `${BASE}${sent} | ${BASE}${sent} | copy | Copied. It opens in any browser with nothing to install, on this grip and this circle.`, await ev(`document.getElementById('link').textContent`));
  await ev(`try { localStorage.removeItem('cyberstudio.try'); sessionStorage.clear(); } catch (e) {}`);
  await open(sent);
  check('the link opens in the copy on what was sent, and says so', await waitFor(`document.body.dataset.ready === 'try' && document.body.dataset.state === 'ok'`, 60000)
        && await ev(`[document.body.dataset.relay, document.body.dataset.run, document.body.dataset.circle, document.getElementById('relay').dataset.kind, document.getElementById('relay').dataset.same, /^Sent to you\\./.test(document.getElementById('relay').textContent)].join(' ')`) === '1 random-search 10 link 1 true',
        await ev(`location.search`));
  await ev(`document.getElementById('skip').click()`);
  await waitFor(`document.body.dataset.verdict === 'fail'`, 5000);
  await ev(`document.getElementById('reset').click()`);
  check('what is changed there is the visitor\'s own, and the address still holds what was sent', await ev(`[document.body.dataset.circle, document.getElementById('relay').dataset.same, new URLSearchParams(location.search).get('sent'), Events.log.map(e => e.name).join(',')].join(' ')`) === '40 0 random-search~10 relay_open,result_viewed', await ev(`location.search`));
  await ev(`setCircle(12)`);
  check('a recorded number that reads on the line of the circle is said as that, where nothing can measure it again', await ev(`[document.body.dataset.verdict, document.getElementById('verdict').dataset.exact,
        / The recording keeps one decimal, so this number is on the line: the app on your own machine measures it exactly\\.$/.test(document.getElementById('why').textContent)].join(' ')`) === 'pass rounded true', await ev(`document.getElementById('why').textContent`));
  await ev(`document.getElementById('reset').click()`);
  await sleep(800);
  check('the first screen asks for nothing the copy lacks', missing.length === 0, missing.slice(0, 4).join(' | '));
  const cell = await ev(`C.condition.rung + '-' + C.condition.start`), ref = await ev(`C.id`);
  await ev(`location.href = document.getElementById('to-play').href`);
  check('the full level opens from Try on the cell of the challenge', await waitFor(`document.body.dataset.ready === 'play' && location.pathname === '${ROOT}/play/' && !!document.querySelector('#grid .c.on')`, 60000)
        && await ev(`document.querySelector('#grid .c.on').dataset.cell`) === cell, await ev(`location.href`));
  check('Play of the copy keeps the way back to the first screen and offers no workspace', await ev(`document.getElementById('to-try').pathname + ' ' + new URLSearchParams(document.getElementById('to-try').search).get('c') + ' ' + !document.getElementById('to-workspace')`) === `${ROOT}/try/ ${await ev(`dares.challenges.find(c => c.id === '${ref}').ref`)} true`,
        await ev(`document.getElementById('to-try').href`));
  const quiet = errors.length;
  const blind = await send('Page.addScriptToEvaluateOnNewDocument', { source: `(() => { const get = HTMLCanvasElement.prototype.getContext; HTMLCanvasElement.prototype.getContext = function (kind, ...rest) { return /webgl/.test(kind) ? null : get.call(this, kind, ...rest); }; })()` });
  await open('/try/');
  check('a browser that cannot draw in 3D gets the pictures of the copy', await waitFor(`document.body.dataset.ready === 'try' && document.body.dataset.state === 'ok' && document.body.dataset.twin === 'pictures'`, 60000)
        && await waitFor(`document.getElementById('still').naturalWidth > 0`, 10000) && await ev(`new URL(document.getElementById('still').src).pathname.startsWith('${ROOT}/assets/play/frames/') && /PICTURES/.test(document.getElementById('kind-chip').textContent)`),
        await ev(`document.body.dataset.twin + ' ' + document.getElementById('still').src`));
  await ev(`document.getElementById('skip').click()`);
  await waitFor(`document.body.dataset.verdict === 'fail'`, 5000);
  await sleep(800);
  check('the pictures ask for nothing the copy lacks', missing.length === 0, missing.slice(0, 4).join(' | '));
  await send('Page.removeScriptToEvaluateOnNewDocument', { identifier: blind.identifier });
  for (let i = errors.length - 1; i >= quiet; i--) if (/WebGL/i.test(errors[i])) errors.splice(i, 1);   // the 3D library says that it found no WebGL: that is the case under test
  await open(`/try/?c=${ref}@00000000`);
  check('the copy refuses a link made with another version of the level', await waitFor(`document.body.dataset.ready === 'try'`, 30000)
        && await ev(`document.body.dataset.state + ' ' + document.body.dataset.reason + ' ' + document.getElementById('try').hidden`) === 'refused version true', await ev(`document.getElementById('refused-why').textContent.slice(0, 100)`));
  await open(`/play/?c=${ref}@00000000`);
  check('Play of the copy refuses it too and points at its own level', await waitFor(`document.body.dataset.ready === 'play'`, 30000)
        && await ev(`document.body.dataset.refused + ' ' + document.getElementById('refused-open').pathname`) === `version ${ROOT}/play/`, await ev(`document.getElementById('notice').textContent.slice(0, 100)`));
  await open('/attributes/#onset-flask/tripod.top.wide.centre');
  check('Attributes shows the matrix as it was made and says how to run a cell at home', await waitFor(`document.body.dataset.ready === 'attributes' && document.body.dataset.live === '0' && Number(document.body.dataset.cells) > 0 && document.body.dataset.sel === 'onset-flask/tripod.top.wide.centre'`, 60000)
        && await ev(`!document.getElementById('again') && /attributes cell onset-flask tripod\\.top\\.wide\\.centre/.test(document.querySelector('#cell .cmd').textContent)`)
        && await waitFor(`(() => { const m = document.querySelector('#cell .shot video, #cell .shot img'); return !!m && (m.tagName === 'VIDEO' ? m.readyState >= 2 : m.naturalWidth > 0); })()`, 20000), await ev(`document.getElementById('cell').textContent.slice(0, 80)`));
  await sleep(1200);
  check('the cell on show asks for nothing the copy lacks', missing.length === 0, missing.slice(0, 4).join(' | '));
  await open('/memory/');
  await waitFor(`document.body.dataset.ready === 'memory'`, 30000);
  const kept = JSON.parse(await ev(`fetch('${ROOT}/api/memory').then(r => r.json()).then(m => JSON.stringify({ chains: m.chains.length, rows: document.querySelectorAll('button.row').length }))`));
  check('CyberMemory lists what the answer written for /api/memory holds', kept.chains > 0 && kept.rows >= kept.chains, JSON.stringify(kept));

  // ---- the manual is a folder of the copy: the screens lead to it, and its pages lead back to the screens the copy has ----
  await open('/pinch/');
  await waitFor(`document.body.dataset.ready === 'measure'`, 30000);
  const docs = await ev(`document.getElementById('flow-docs').pathname`);
  await ev(`document.getElementById('flow-docs').click()`);
  check('the title bar of a screen opens the page of the manual about it', docs === `${ROOT}/manual/modules/cyberphysics/`
        && await waitFor(`location.pathname === '${ROOT}/manual/modules/cyberphysics/' && document.body.dataset.ready === '1'`, 20000) && await ev(`document.querySelector('h1').textContent`) === 'CyberPhysics: physics before policy', docs);
  check('the manual leads back to the pipeline of the copy', await ev(`document.getElementById('to-app').pathname`) === `${ROOT}/`, await ev(`document.getElementById('to-app').pathname`));
  await open('/manual/tutorials/first-screen/');
  await waitFor(`document.body.dataset.ready === '1'`, 20000);
  await ev(`document.getElementById('open-screen').click()`);
  check('a tutorial opens its screen in the copy', await waitFor(`location.pathname === '${ROOT}/try/' && document.body.dataset.ready === 'try'`, 30000), await ev(`location.pathname`));
  await open('/manual/tutorials/practice-and-verify/');
  check('a tutorial about a screen of the local app says so and offers no dead link', await waitFor(`document.body.dataset.ready === '1'`, 20000)
        && await ev(`!document.getElementById('open-screen') && /opens in the local app only/.test(document.querySelector('.go').textContent)`));
  await open('/manual/modules/');
  await waitFor(`document.body.dataset.ready === '1'`, 20000);
  // One after another: a burst of connections is more than a small server on a laptop takes.
  const named = await ev(`(async () => { const a = []; for (const u of new Set([...document.querySelectorAll('a.screen')].map(s => s.href))) a.push(await fetch(u).then(r => r.status + ' ' + new URL(u).pathname)); return a.filter(s => !s.startsWith('200 ')).join(' | ') + '#' + a.length; })()`);
  check('every screen the manual names is in the copy', /^#\d+$/.test(named) && Number(named.slice(1)) >= 10, named);
  await ev(`document.getElementById('search-open').click()`);
  await ev(`(() => { const q = document.getElementById('q'); q.value = 'budget'; q.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  check('the search of the manual works in the copy', await waitFor(`document.querySelectorAll('#hits li').length > 3`, 10000), await ev(`document.querySelectorAll('#hits li').length`));
  check('the manual asks for nothing the copy lacks', missing.length === 0, missing.slice(0, 4).join(' | '));
  const lost = await ev(`fetch('${ROOT}/workspace').then(async r => r.status + ' ' + /not in the static copy/.test(await r.text()))`);
  check('a screen that needs the local app says so', lost === '404 true', lost);
  check('no errors in the browser', errors.length === 0, errors.slice(0, 3).join(' | '));

  ws.close(); chrome.kill();
  console.log(failures ? `${failures} checks failed` : 'all checks passed');
  process.exit(failures ? 1 : 0);
})().catch(e => { console.error(e); chrome.kill(); process.exit(1); });
