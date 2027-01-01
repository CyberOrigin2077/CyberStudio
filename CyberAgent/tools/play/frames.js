#!/usr/bin/env node
// Take pictures of the recorded rollouts of one challenge, for a browser that cannot draw in 3D.
//
//   python3 run.py run --port 8791                               # the local app, in another terminal
//   node tools/play/frames.js --base http://127.0.0.1:8791       # writes cyberstudio/web/assets/play/frames/
//   node tools/play/frames.js --base ... --challenge pinch-3-1 --frames 13 --size 640
//
// The pictures are taken from the first screen itself, with a Chrome this script starts: the same hand, the same
// camera and the same circle a visitor with 3D sees, at evenly spaced moments of the same clock. The circle in
// the pictures is the circle of the level, drawn before any verdict, so a picture never shows a verdict of its own.
// The manifest names the version of the level. The app offers the pictures only while that version is the one it
// has: after the level changes, run this again.
//
// Needs Node 22 or newer (fetch and WebSocket are built in) and Google Chrome. CHROME names another browser.
'use strict';
const { spawn } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');

const arg = (name, otherwise) => { const i = process.argv.indexOf('--' + name); return i > 0 && process.argv[i + 1] ? process.argv[i + 1] : otherwise; };
const BASE = String(arg('base', 'http://127.0.0.1:8791')).replace(/\/$/, '');
const COUNT = Math.max(2, Number(arg('frames', 13))), SIZE = Number(arg('size', 640)), QUALITY = Number(arg('quality', 74));
const OUT = path.resolve(arg('out', path.join(__dirname, '..', '..', 'cyberstudio', 'web', 'assets', 'play', 'frames')));
const PORT = Number(arg('cdp', 9499));
const CHROME = process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const SCHEMA = 'cyberstudio.frames/v1';
const sleep = ms => new Promise(r => setTimeout(r, ms));
// What is drawn over the picture in the page is drawn over the pictures as well, so it is left out of them.
const BARE = `body.shell.physics-shell #physics-content { position:fixed;inset:0;z-index:100; }
  .trial-surface #stage { position: fixed !important; left: 0; top: 0; width: ${SIZE}px !important; height: ${SIZE}px !important; min-height: 0 !important; z-index: 99; border: 0 !important; border-radius: 0 !important; }
  #stage .tagline, #stage .ring-label, #stage .notice, #stage .deck, #stage .name { visibility: hidden !important; } #stage .screen::after { display: none !important; }`;

(async () => {
  const list = await (await fetch(BASE + '/api/play/challenge')).json();
  const want = arg('challenge', list.default), dare = list.challenges.find(c => c.id === want);
  if (!dare) throw new Error(`This app has no challenge named ${want}. It has: ${list.challenges.map(c => c.id).join(', ')}.`);
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'frames-'));
  const chrome = spawn(CHROME, ['--headless=new', `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`, '--hide-scrollbars', `--window-size=${SIZE + 480},${SIZE + 200}`, '--enable-unsafe-swiftshader', 'about:blank'], { stdio: 'ignore' });
  // The browser still writes to its profile while it stops: the folder goes once it has.
  const done = async code => {
    await new Promise(r => { chrome.once('exit', r); chrome.kill(); setTimeout(r, 3000); });
    try { fs.rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }); } catch (e) {}
    process.exit(code);
  };
  try {
    let ws = null;
    for (let i = 0; i < 60 && !ws; i++) {
      try { const page = (await (await fetch(`http://127.0.0.1:${PORT}/json`)).json()).find(t => t.type === 'page'); if (page) ws = new WebSocket(page.webSocketDebuggerUrl); } catch (e) { await sleep(200); }
    }
    if (!ws) throw new Error('Chrome did not start. Set CHROME to the browser to use.');
    await new Promise(r => ws.addEventListener('open', r));
    let id = 0; const pending = new Map();
    ws.addEventListener('message', m => { const d = JSON.parse(m.data); if (d.id && pending.has(d.id)) { pending.get(d.id)(d); pending.delete(d.id); } });
    const send = (method, params = {}) => new Promise(r => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
    const ev = async expression => {
      const r = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
      if (r.result && r.result.exceptionDetails) throw new Error(r.result.exceptionDetails.exception ? r.result.exceptionDetails.exception.description : r.result.exceptionDetails.text);
      return r.result.result.value;
    };
    await send('Page.enable'); await send('Runtime.enable');
    await send('Emulation.setDeviceMetricsOverride', { width: SIZE + 480, height: SIZE + 200, deviceScaleFactor: 1, mobile: false });
    fs.mkdirSync(OUT, { recursive: true });
    for (const name of fs.readdirSync(OUT)) if (name === dare.id + '.json' || name.startsWith(dare.id + '-')) fs.rmSync(path.join(OUT, name));
    const runs = {};
    let bytes = 0;
    for (const run of dare.runs) {
      await send('Page.navigate', { url: `${BASE}/try?c=${dare.ref}&run=${encodeURIComponent(run.id)}` });
      for (let i = 0; i < 150 && !(await ev('document.querySelector(".trial-surface")?.dataset.ready === "try" && document.querySelector(".trial-surface").dataset.run === ' + JSON.stringify(run.id)).catch(() => false)); i++) await sleep(200);
      if (await ev('document.querySelector(".trial-surface")?.dataset.twin') !== '3d') throw new Error('This Chrome did not draw the hand in 3D, so there is nothing to take a picture of.');
      await ev(`(document.head.appendChild(document.createElement('style')).textContent = ${JSON.stringify(BARE)}, window.dispatchEvent(new KeyboardEvent('keydown',{key:'Home'})), 1)`);
      await sleep(600);
      const length = await ev('Number(document.querySelector("#track").getAttribute("aria-valuemax"))'), times = [], files = [];
      if (!length || !(await ev('document.querySelector("#s-dex").dataset.hand==="wuji22-left"'))) {
        throw Error('No current Wuji Hand 2.2 replay. Rebuild the level and twin before rendering.');
      }
      for (let k = 0; k < COUNT; k++) {
        const t = Math.round(1000 * length * k / (COUNT - 1)) / 1000;
        // Two frames of the page after the clock is set: the first draws the hand, the second is on the screen.
        const actual = await ev(`new Promise(done => {
          const url = new URL(location.href);
          url.searchParams.set('t', String(${t}));
          history.replaceState(history.state,'',url);
          dispatchEvent(new PopStateEvent('popstate',{state:history.state}));
          requestAnimationFrame(() => requestAnimationFrame(() => done(Number(document.querySelector('#track').getAttribute('aria-valuenow')))));
        })`);
        if(Math.abs(actual-t)>.011)throw Error('Replay seek missed its requested time');
        await sleep(120);
        const shot = await send('Page.captureScreenshot', { format: 'jpeg', quality: QUALITY, clip: { x: 0, y: 0, width: SIZE, height: SIZE, scale: 1 } });
        const name = `${dare.id}-${run.id}-${String(k).padStart(2, '0')}.jpg`, data = Buffer.from(shot.result.data, 'base64');
        fs.writeFileSync(path.join(OUT, name), data);
        bytes += data.length; times.push(t); files.push('/assets/play/frames/' + name);
      }
      if (await ev('document.querySelector(".trial-surface")?.dataset.verdict') !== 'pending' && COUNT) console.warn(`Note: the verdict of ${run.id} was on the page while its pictures were taken.`);
      runs[run.id] = { label: run.label, seconds: length, times, files };
      console.log(`${run.id}: ${COUNT} pictures over ${length.toFixed(2)} s`);
    }
    if (want===list.default) {
      const sample=runs['random-search']||runs.reference;
      const cover=path.basename(sample.files[Math.floor(COUNT/2)]);
      fs.copyFileSync(path.join(OUT,cover),path.join(OUT,'wuji-pinch.jpg'));
    }
    const doc = { schema: SCHEMA, challenge: dare.id, level: dare.level, level_sha256: dare.level_sha256, circle_mm: dare.adjustable[0].official, size: [SIZE, SIZE],
      note: 'Wuji Hand 2.2. Pictures of the recorded rollouts, taken from the 3D view of the first screen at evenly spaced moments. The circle is the circle of the level, drawn before any verdict.', runs };
    fs.writeFileSync(path.join(OUT, dare.id + '.json'), JSON.stringify(doc, null, 1) + '\n');
    console.log(`${Object.keys(runs).length} runs, ${(bytes / 1024).toFixed(0)} KB of pictures, manifest ${path.join(OUT, dare.id + '.json')}`);
    ws.close(); await done(0);
  } catch (e) { console.error(String(e.message || e)); await done(1); }
})().catch(e => { console.error(String(e.message || e)); process.exit(1); });
