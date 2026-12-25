/* Six objects of the Christmas salon in the Objects page. The hand takes, pinches and strokes them.
   Their picture and motion are their own (closeup/), so the bench of lab.js rests while one is on show. */
window.CloseUp = page => {
  'use strict';
  const $ = id => document.getElementById(id);
  const list = { lighter: ['Long lighter', 'Rigid + flame'], santa: ['Santa jar', 'Glazed ceramic'], gift: ['Gift box', 'Rigid + ribbon'],
    snowman: ['Snowman', 'Plush'], sofa: ['Sofa', 'Rigid + fleece'], tree: ['Christmas tree', 'Rigid + foliage'] };
  const keys = Object.keys(list), modes = { hold: 'Take', pinch: 'Pinch', touch: 'Stroke' };
  const how = { touch: 'Move over the object to stroke it. Press to push harder.', other: $('how').textContent };
  let scene = null, making = null, active = false, wanted = null, mode = 'hold';
  const asked = () => { const key = new URLSearchParams(location.search).get('scene'); return keys.includes(key) ? key : null; };

  keys.forEach((key, i) => {
    const a = document.createElement('a');
    a.href = '?scene=' + key; a.dataset.scene = key;
    a.innerHTML = `<b>${page.first + i}</b><div><strong>${list[key][0]}</strong><small>${list[key][1]}</small></div>`;
    a.onclick = e => { if (e.ctrlKey || e.metaKey || e.shiftKey) return; e.preventDefault(); if (wanted !== key) { history.pushState({}, '', a.href); show(key); } };
    $('salon').append(a);
  });
  const buttons = [...document.querySelectorAll('#moves [data-mode]')];

  function state(s) {
    mode = s.mode;
    buttons.forEach(b => b.setAttribute('aria-pressed', b.dataset.mode === s.mode));
    $('press').textContent = s.mode === 'touch' ? s.pressed ? 'Ease off' : 'Press' : s.pressed ? 'Let go' : s.mode === 'pinch' ? 'Pinch it' : 'Take it';
    $('tip').textContent = s.tip; $('how').textContent = how[s.mode] || how.other;
    $('status').textContent = s.doing[0].toUpperCase() + s.doing.slice(1);
    const rows = [['Action', modes[s.mode]], ['Lifted', Math.round(s.height * 1000) + ' mm'], ['Tilt', Math.round(s.tilt) + '°'], ['Model mass', s.mass < 1 ? Math.round(s.mass * 1000) + ' g' : s.mass.toFixed(1) + ' kg']];
    const html = rows.map(([k, v]) => `<div><span>${k}</span><b>${v}</b></div>`).join('');
    if ($('facts').innerHTML !== html) $('facts').innerHTML = html;
  }
  const fail = text => { $('readout').hidden = false; $('readout').textContent = text; document.body.dataset.ready = 'error'; };
  const make = () => making ??= import('/assets/physics/live/closeup/src/mount.js').then(m => m.mount($('stage'), {
    svg: $('glyph'), words: $('touching'),
    on: { state, progress: k => { if (active) $('readout').textContent = `Loading ${list[wanted][0].toLowerCase()}… ${Math.round(k * 100)}%`; }, lost: () => fail('The graphics card was reset. Reload the page to go on.') },
  })).catch(e => { making = null; throw e; });

  async function show(key) {
    page.rest();
    active = true; wanted = key;
    document.body.classList.add('closeup');
    document.body.dataset.ready = 'loading';
    for (const a of $('salon').children) a.setAttribute('aria-current', a.dataset.scene === key);
    page.set('salon');
    $('category').textContent = `${page.first + keys.indexOf(key)}  /  ${list[key][1]}`;
    $('heading').textContent = $('thing').textContent = list[key][0];
    $('model').href = `/assets/physics/live/closeup/assets/objects/${key}.glb`;
    $('readout').hidden = false; $('readout').textContent = `Loading ${list[key][0].toLowerCase()}…`;
    try {
      scene = await make();
      if (wanted !== key) return;
      scene.canvas.hidden = false;
      if (!await scene.show(key) || wanted !== key) return;
      scene.setMode(mode);
      scene.resume();
      $('readout').hidden = true;
      document.body.dataset.ready = key;
    } catch (e) {
      console.error(e);
      if (wanted === key) fail('Could not open the object. ' + e.message);
    }
  }
  function hide() {
    if (!active) return;
    active = false; wanted = null;
    document.body.classList.remove('closeup');
    for (const a of $('salon').children) a.removeAttribute('aria-current');
    if (scene) { scene.cancel(); scene.pause(); scene.canvas.hidden = true; }
  }

  // A click on a button gives the keyboard back to the hand, or the space bar would press that button again.
  const act = f => e => { if (!scene || document.body.dataset.ready !== wanted) return; f(); if (e.detail) scene.canvas.focus({ preventScroll: true }); };
  buttons.forEach(b => b.onclick = act(() => scene.setMode(b.dataset.mode)));
  $('press').onclick = act(() => scene.toggle());
  $('again').onclick = act(() => scene.reset());
  return { show, hide, asked, first: () => keys[0], view: () => scene?.view(), get active() { return active; }, get scene() { return scene; } };
};
