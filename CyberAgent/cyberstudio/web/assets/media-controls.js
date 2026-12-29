// The button describes the next action. The page keeps ownership of its clock.
(() => {
  'use strict';
  const icons = {
    play: ['Play', '<path fill="currentColor" d="M6.5 4.8a1.3 1.3 0 0 1 2-1.1l11.3 7.2a1.3 1.3 0 0 1 0 2.2L8.5 20.3a1.3 1.3 0 0 1-2-1.1Z"/>'],
    pause: ['Pause', '<rect fill="currentColor" x="5" y="4" width="5" height="16" rx="1.3"/><rect fill="currentColor" x="14" y="4" width="5" height="16" rx="1.3"/>'],
    replay: ['Replay from start', '<path d="M4 4v6h6M4.4 9.6A8 8 0 1 1 5 16" stroke-width="2.4"/>'],
    view: ['Reset view', '<path d="M3 9V5a2 2 0 0 1 2-2h4m6 0h4a2 2 0 0 1 2 2v4m0 6v4a2 2 0 0 1-2 2h-4m-6 0H5a2 2 0 0 1-2-2v-4"/><circle cx="12" cy="12" r="4"/>'],
    info: ['Show replay details', '<circle cx="12" cy="12" r="9"/><path d="M12 11v5m0-9v.2"/>'],
    close: ['Hide replay details', '<path d="m6 6 12 12m0-12L6 18"/>'],
  };
  StudioLocale.register({enToZh:{
    'Replay from start':'从头重播', 'Reset view':'重置视角',
    'Show replay details':'显示回放详情', 'Hide replay details':'收起回放详情',
  }});
  let tip, timer, anchor;
  function hide() {
    clearTimeout(timer);
    tip?.remove();
    anchor = null;
  }
  function hint(btn, delay) {
    hide();
    anchor = btn;
    timer = setTimeout(() => {
      if (!btn.isConnected || !btn.getClientRects().length || btn.disabled) return hide();
      tip ??= Object.assign(document.createElement('div'), {className:'media-hint'});
      tip.setAttribute('aria-hidden','true');
      tip.textContent = btn.getAttribute('aria-label');
      document.body.appendChild(tip);
      const r = btn.getBoundingClientRect();
      tip.style.left = Math.max(4, Math.min(innerWidth - tip.offsetWidth - 4, r.left + (r.width - tip.offsetWidth) / 2)) + 'px';
      tip.style.top = (r.top > tip.offsetHeight + 10 ? r.top - tip.offsetHeight - 7 : r.bottom + 7) + 'px';
    }, delay);
  }
  function set(btn, action) {
    if (btn.dataset.mediaAction === action && btn.firstElementChild) return;
    if (btn === anchor) hide();
    const [label, drawing] = icons[action];
    btn.dataset.mediaAction = action;
    btn.setAttribute('aria-label', label);
    btn.innerHTML = '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" focusable="false" aria-hidden="true">' + drawing + '</svg>';
  }
  function playback(btn, playing, ended = false) {
    set(btn, playing ? 'pause' : ended ? 'replay' : 'play');
  }
  window.StudioMedia = {playback, set};
  document.addEventListener('DOMContentLoaded', () => {
    for (const btn of document.querySelectorAll('button[data-media-action]')) {
      set(btn, btn.dataset.mediaAction);
    }
  }, {once:true});
  // Try is mounted on demand and can be replaced after the first page load.
  document.addEventListener('pointerover', e => {
    if (e.pointerType === 'mouse' && e.target.matches('button[data-media-action]')) hint(e.target, 550);
  });
  document.addEventListener('focusin', e => {
    if (e.target.matches('button[data-media-action]:focus-visible')) hint(e.target, 0);
  });
  for (const event of ['focusout','pointerout','pointerdown']) {
    document.addEventListener(event, e => { if (anchor === e.target) hide(); });
  }
  addEventListener('keydown', e => { if (anchor && e.key === 'Escape') hide(); });
  addEventListener('scroll', () => { if (anchor) hide(); }, true);
  for (const event of ['studio-language','pagehide','resize','blur']) addEventListener(event, hide);
})();
