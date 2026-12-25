/* What a visitor did on the first screen, as a short list of named events. An event is a name and a few values
   from fixed lists: the challenge, the run, the circle. It holds nothing a person typed, no address and no path.
   The names and the fields are the ones of `cyberstudio/events.py`.

   Events.send(name, props)  note one event
   Events.log                the events of this page, newest last
   Events.where              'local'  the local app writes them to a file on this machine and sends them nowhere
                             'remote' this copy was built with the address of a receiver, and sends them there
                             'page'   they stay in this page
   Events.off / setOff(on)   a visitor of a copy that sends can turn it off; the browser's "do not track" does too */
(() => {
  'use strict';
  const NAMES = ['first_choice', 'result_viewed', 'retry', 'share', 'relay_open', 'relay_change', 'resume', 'restart', 'task_start', 'task_stop', 'task_result', 'task_keep'];
  const root = document.documentElement, STATIC = !!root.dataset.static, remote = STATIC ? root.dataset.events || '' : '';
  const hex = n => [...crypto.getRandomValues(new Uint8Array(n))].map(b => b.toString(16).padStart(2, '0')).join('');
  // A browser may refuse storage. Then the number lives as long as the page.
  const kept = (kind, key, make) => { try { const store = window[kind]; let v = store.getItem(key); if (!v && make) { v = make(); store.setItem(key, v); } return v; } catch (e) { return make ? make() : null; } };
  const session = kept('sessionStorage', 'cyberstudio.session', () => hex(8));
  const quiet = navigator.doNotTrack === '1' || navigator.globalPrivacyControl === true;
  let off = quiet || kept('localStorage', 'cyberstudio.events.off') === '1';
  const log = [];
  function send(name, props) {
    if (!NAMES.includes(name)) return null;
    const event = { name, page: 'try', mode: STATIC ? 'static' : 'local', session, ...props };
    log.push(event); if (log.length > 200) log.shift();
    root.dataset.eventsSeen = String(log.length);
    const body = JSON.stringify(event);
    try {
      if (!STATIC) fetch('/api/events', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body, keepalive: true }).catch(() => {});
      // Only a copy that sends gives the browser a number of its own, so that two visits are not counted as two people.
      else if (remote && !off) navigator.sendBeacon(remote, JSON.stringify({ ...event, visitor: kept('localStorage', 'cyberstudio.visitor', () => hex(8)) }));
    } catch (e) {}
    return event;
  }
  window.Events = {
    send, log, names: NAMES, where: !STATIC ? 'local' : remote ? 'remote' : 'page', quiet,
    get off() { return off; },
    setOff(on) { off = !!on; try { on ? localStorage.setItem('cyberstudio.events.off', '1') : localStorage.removeItem('cyberstudio.events.off'); } catch (e) {} },
  };
})();
