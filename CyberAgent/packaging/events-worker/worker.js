// The receiver of the first-screen events of the public copy. A Cloudflare Worker: one small program, no server.
//
// It takes the same events as `cyberstudio/events.py` and keeps the same rule: an event is a name and a few values
// from fixed lists, and a field this file does not know is dropped before anything is stored. It never reads the
// address of the sender, sets no cookie, and stores nothing a person typed.
//
// The lists below are the ones of cyberstudio/events.py and cyberstudio/web/assets/events.js. A test holds the
// three together (tests/test_events.py).
export const SCHEMA = 'cyberstudio.events/v1';
export const NAMES = ['first_choice', 'result_viewed', 'retry', 'share', 'relay_open', 'relay_change', 'resume', 'restart', 'task_start', 'task_stop', 'task_result', 'task_keep'];
const ONE_OF = {
  name: NAMES,
  page: ['try', 'play', 'workspace'],
  verdict: ['pass', 'fail', 'pending'],
  after: ['auto', 'grip', 'standard', 'link', 'resume'],
  source: ['recorded', 'computed', 'pictures'],
  mode: ['static', 'local'],
  exit: ['goal_reached', 'already_met', 'candidates_tried', 'budget_reached', 'stopped', 'error'],
};
const LIKE = {
  challenge: /^[a-z0-9]+(?:-[a-z0-9]+)*-\d{1,3}-\d{1,3}$/,
  version: /^[0-9a-f]{8,64}$/,
  run: /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/,
  session: /^[0-9a-f]{16}$/,
  visitor: /^[0-9a-f]{16}$/,
};
export const FIELDS = [...Object.keys(ONE_OF), ...Object.keys(LIKE), 'circle_mm', 'relay'];
const MAX_BYTES = 2048;

// The event in `payload` with only the fields and the values this file knows, or null when it names no known event.
export function clean(payload) {
  if (!payload || typeof payload !== 'object' || Array.isArray(payload) || !NAMES.includes(payload.name)) return null;
  const out = {};
  for (const [key, allowed] of Object.entries(ONE_OF)) if (allowed.includes(payload[key])) out[key] = payload[key];
  for (const [key, shape] of Object.entries(LIKE)) if (typeof payload[key] === 'string' && shape.test(payload[key])) out[key] = payload[key];
  if (typeof payload.circle_mm === 'number' && payload.circle_mm > 0 && payload.circle_mm <= 1000) out.circle_mm = Math.round(payload.circle_mm * 10) / 10;
  if (typeof payload.relay === 'boolean') out.relay = payload.relay;
  return out;
}

// One row of the dataset. The order of the columns is part of the queries in the README: add at the end only.
export function row(event) {
  return {
    indexes: [event.name],
    blobs: [event.name, event.page || '', event.mode || '', event.challenge || '', event.version || '', event.run || '', event.verdict || '', event.after || '',
      event.source || '', event.session || '', event.visitor || '', event.exit || ''],
    doubles: [event.circle_mm || 0, event.relay ? 1 : 0],
  };
}

export default {
  async fetch(request, env) {
    const allowed = String(env.ALLOWED_ORIGINS || '').split(',').map(s => s.trim()).filter(Boolean);
    const origin = request.headers.get('Origin') || '', known = allowed.includes(origin);
    const head = { 'Access-Control-Allow-Origin': known ? origin : allowed[0] || 'null', 'Access-Control-Allow-Methods': 'POST, OPTIONS', 'Access-Control-Allow-Headers': 'Content-Type', Vary: 'Origin', 'Cache-Control': 'no-store' };
    const say = (status, doc) => new Response(doc ? JSON.stringify(doc) : null, { status, headers: doc ? { ...head, 'Content-Type': 'application/json' } : head });
    if (request.method === 'OPTIONS') return say(204);
    if (request.method === 'GET') return say(200, { schema: SCHEMA, names: NAMES, fields: FIELDS, note: 'Send one event as JSON with POST. Counts are read from the dataset, not from here.' });
    if (request.method !== 'POST') return say(405, { error: 'Send an event with POST.' });
    if (!known) return say(403, { error: 'This receiver takes events from the public copy of the screens only.' });
    const text = await request.text();
    if (text.length > MAX_BYTES) return say(413, { error: 'An event is a few short fields.' });
    let payload = null;
    try { payload = JSON.parse(text); } catch (e) {}
    const event = clean(payload);
    if (!event) return say(400, { error: 'An event needs a name, one of: ' + NAMES.join(', ') + '.' });
    if (env.EVENTS) env.EVENTS.writeDataPoint(row(event));
    return say(204);
  },
};
