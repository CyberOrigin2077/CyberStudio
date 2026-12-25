/* A challenge is one cell of a physics level: its conditions, what counts as success, the rollouts that can be
   watched, and the one standard a visitor may change. The first screen and the play screen both read it here, so
   a link opens the same task on both. The description is made by `cyberstudio/play/challenge.py`.

   Challenge.list()            every challenge this copy can show
   Challenge.resolve(doc, ref) the challenge a reference names, or { error, reason } when this copy cannot open it.
                               A reference that cannot be opened is never replaced by another task.
   Challenge.judge(cell, checks, circleMm)
                               the verdict of one rollout from what was measured, with the circle of the level or
                               one of your own. Lifting and carrying are read as the rollout decided them.
   Challenge.next(state)       the one next step to offer after a result, with the sentence that goes with it */
(() => {
  'use strict';
  const REF = /^([a-z0-9]+(?:-[a-z0-9]+)*?)-(\d{1,3})-(\d{1,3})(?:@([0-9a-f]{8,64}))?$/;
  let asked = null;
  function list() { return asked || (asked = Flow.json('/api/play/challenge')); }
  function resolve(doc, ref) {
    const text = String(ref || '').trim(), m = REF.exec(text);
    if (!text) return doc.challenges.find(c => c.id === doc.default) || { error: 'This copy holds no rollout to show a challenge with.', reason: 'cell' };
    if (!m) return { error: `"${text.slice(0, 80)}" is not a challenge reference. One looks like ${doc.level}-2-1.`, reason: 'format', ref: text.slice(0, 80) };
    if (m[1] !== doc.level) return { error: `This copy has no level named ${m[1]}. It has: ${doc.level}.`, reason: 'level', ref: text };
    if (m[4] && !doc.level_sha256.startsWith(m[4]))
      return { error: `The link was made with version ${m[4].slice(0, 12)} of the level ${m[1]}. This copy has version ${doc.version}, so the conditions and the scores may differ.`, reason: 'version', ref: text };
    const found = doc.challenges.find(c => c.id === `${m[1]}-${Number(m[2])}-${Number(m[3])}`);
    return found || { error: `This copy holds no rollout of the cell ${m[1]}-${Number(m[2])}-${Number(m[3])}. On your own machine every cell can be played.`, reason: 'cell', ref: text };
  }
  function judge(cell, checks, circleMm) {
    const limit = circleMm == null ? checks.placed.final_xy_max_m * 1000 : Number(circleMm);
    const placed = cell.final_xy_mm <= limit && cell.final_speed_mm_s <= checks.placed.final_speed_max_m_s * 1000;
    return { lifted: !!cell.lifted, carried: !!cell.carried, placed, ok: !!cell.lifted && !!cell.carried && placed };
  }
  /* What a visitor is offered after a result: one sentence and one action. `x` is what the page knows:
       loaded    a rollout is on show          known     its verdict is on the page
       ok        that verdict                  act       'run' when the hand moved last, 'standard' when the circle did
       before    the verdict of the run on show before this one, under the same circle (null when there was none)
       pair      the challenge has a second grip            otherFails  that grip was watched and fails here too
       circle, official, tighter (the next smaller step, or null), officialOk (the verdict of the level itself)
       hand      what can take over when no recorded grip passes, or null: { kind, rollouts, about_s }, with kind
                 'start' (a search on this machine, inside that budget), 'more' (the last search used its budget:
                 a bigger one), 'running' (a search is at work), 'found' (it found a better grip; `met` false
                 when that grip is closer and still outside), 'closer' (this grip fails before the release and
                 another one only misses the circle),
                 'install' (this copy cannot simulate: the way to a machine that can)
       carried   the challenge was brought here from a copy that cannot simulate, to be tried here
     A missing rollout is not a failure, and one cell that passes is not a skill: both are said as they are. */
  function next(x) {
    const mine = x.circle !== x.official, under = mine ? `your ${x.circle} mm circle` : `the ${x.official} mm circle of the level`, h = x.hand || null;
    if (!x.loaded) return { id: 'no-recording', action: 'play', label: 'Open the full level', say: 'This copy holds no recording to show here, so there is nothing to judge. That is not a failure of the hand.' };
    if (!x.known) return { id: 'watching', action: x.pair ? 'grip' : null, label: 'Try another grip', say: '' };
    // When no recorded grip passes, the next step is not to give up the circle: something tries to do better.
    const over = (id, lead) => !h ? null
      : h.kind === 'start' ? { id, action: 'agent', label: `Let a search try: allow ${h.rollouts} simulations`, say: `${lead} Next: a search tries this cell under ${under}, on this machine, inside ${h.rollouts} simulations (about ${h.about_s} s). Your own AI app can take the same goal: the card below has the sentence for it.` }
      : h.kind === 'more' ? { id, action: 'agent', label: `Let the search go further: allow ${h.rollouts} simulations`, say: `${lead} The last search got closer and did not get inside. Next: another search goes on from the grip it found, inside ${h.rollouts} simulations (about ${h.about_s} s).` }
      : h.kind === 'closer' ? { id, action: 'closer', label: `Go back to ${h.name}: it only misses the circle`, say: `${lead} This grip fails before the release, and a search here may only shift the wrist at the release. Next: ${h.name}, which lifts and carries the piece and only ends outside ${under}. Nothing is switched before you choose it.` }
      : h.kind === 'install' ? { id, action: 'install', label: 'Continue on my computer', say: `${lead} This page replays recordings and cannot try a new grip. Next: the app on your own machine, where a search or your own AI app tries this cell under ${under}.` }
      : null;
    if (x.ok) {
      const id = x.act === 'run' && x.before === false ? 'improved' : 'passed';
      const lead = (id === 'improved' ? 'Better: this grip passes where the last one failed, from the same start and under the same rules.' : `It passes under ${under}.`) + ' One cell of the level passes. That is not the skill.';
      return x.tighter != null ? { id, action: 'stricter', label: `Make it stricter: ${x.tighter} mm`, say: lead + ' Next: ask for more.' }
        : { id, action: 'share', label: 'Copy a link to this challenge', say: lead + ' The circle cannot get smaller. Next: hand it on.' };
    }
    if (h && h.kind === 'running') return { id: 'searching', action: 'task', label: 'View progress', say: `A search is trying this cell under ${under}. It runs on this machine and stops by itself.` };
    if (h && h.kind === 'found') return { id: 'found', action: 'watch', label: 'Watch the grip the search found', say: (h.met === false ? `A search found a grip that ends closer to the centre, still outside ${under}.` : `A search found a grip that ends inside ${under}.`) + ' Next: watch it, from the same start and under the same rules.' };
    if (x.act === 'run' && x.before === true) return { id: 'regressed', action: 'grip', label: 'Go back to the grip that passed', say: `Worse: the last grip passed under ${under}, and this one fails.` };
    if (x.carried && h && h.kind !== 'install') { const step = over('carried', `This challenge was carried here to be tried: the grip on show fails under ${under}.`); if (step) return step; }
    if (x.act === 'run' && x.before === false) return over('no-improvement', mine ? `No improvement: this grip fails under ${under}, and so did the last one.` : 'No improvement: this grip fails as well, and this copy holds no other recording of this cell.') || (mine
      ? { id: 'no-improvement', action: 'reset', label: `Reset to ${x.official} mm`, say: `No improvement: this grip fails under ${under}, and so did the last one. Next: the circle of the level.` }
      : { id: 'no-improvement', action: 'play', label: 'Open the full level', say: 'No improvement: this grip fails as well, and this copy holds no other recording of this cell. Next: every cell of the level, and a policy of your own.' });
    if (x.act === 'standard' && x.officialOk) return x.otherFails || !x.pair
      ? over('your-standard', `No recorded grip passes ${under}. The level itself still passes this run.`)
        || { id: 'your-standard', action: 'share', label: 'Copy a link to this challenge', say: `No recorded grip passes ${under}. The level itself still passes this run. Next: send it to someone who can do better.` }
      : { id: 'your-standard', action: 'grip', label: 'Try the other grip under this circle', say: `It fails only under ${under}. Next: the other grip, under the same circle.` };
    return x.pair ? { id: 'failed', action: 'grip', label: 'Try another grip', say: 'Next: the same task, from the same start, with another grip.' }
      : over('failed', 'This copy holds no second recording of this cell, so there is no other grip to switch to.')
        || { id: 'failed', action: 'play', label: 'Open the full level', say: 'This copy holds no second recording of this cell, so there is no other grip to switch to. Next: every cell of the level.' };
  }
  window.Challenge = { list, resolve, judge, next };
})();
