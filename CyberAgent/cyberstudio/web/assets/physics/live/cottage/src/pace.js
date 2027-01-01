// Keeps the hand responsive: while things move, detail gives way to frame rate, and it
// comes back in the still picture. Steps down when frames run late, tries stepping up later.
const STEPS = [1, .84, .7, .59, .5];

export class Pace {
  constructor(studio) { Object.assign(this, { studio, level: 0, mean: 16, since: 0, hold: 0, retry: 6000 }); }

  /** Pixels per CSS pixel for the finished still; live frames use a share of it. */
  ratio(w, h) {
    const full = Math.min(devicePixelRatio || 1, 2, Math.sqrt(5.4e6 / (w * h)));
    this.base = Math.min(1, Math.sqrt(2.3e6 / (w * h * full * full)));
    this.studio.liveScale = this.base * STEPS[this.level];
    return full;
  }
  /** A new object is on set and still out of sight: measure it and begin at the level that suits it. */
  fresh(item) {
    this.piles = item.extras?.piles ?? [];
    if (this.capped) this.level = 0;
    this.#go(this.level);
    for (let i = 0; i < 3 && !this.capped; i++) {
      // About a quarter of a frame does not depend on the number of pixels.
      const ms = this.studio.cost(), now = STEPS[this.level], at = STEPS.findIndex(k => ms * (.25 + .75 * (k / now) ** 2) < 12.5);
      const level = at < 0 ? STEPS.length - 1 : at;
      if (level === this.level) break;
      this.#go(level);
    }
    this.hold = 40; this.tried = false; this.retry = 6000;
  }

  #apply() {
    const k = STEPS[this.level];
    this.studio.setLiveScale(this.base * k);
    for (const p of this.piles) p.quality = k;
  }
  #go(level) { this.level = level; this.mean = 16; this.since = 0; this.hold = 30; this.#apply(); }

  /** Report the time since the last frame, in ms. */
  tick(gap, quiet) {
    if (quiet) { this.hold = 12; return; }
    if (this.hold > 0) { this.hold--; return; }
    if (gap > 150) return;                       // a hitch or a hidden tab, not a slow scene
    this.mean += (gap - this.mean) * .07;
    this.since += gap;
    this.best = Math.min(gap, (this.best ?? 40) + .4);       // the quickest of the last frames
    // Some browsers call only 30 times a second to save power, and fewer pixels do not help there. `capped`: true once that
    // is clear, false if full detail then turned out to be too slow after all, null as long as nothing points to it.
    const low = this.level === STEPS.length - 1;
    if (this.best < 28) this.capped = null;
    else if (this.capped) { if (this.mean < 42) return; this.capped = false; }
    else if (this.capped !== false && this.mean > 21.5 && (low || this.studio.cost(3) < 12.5)) { this.capped = true; return this.#go(0); }
    if (this.mean > 21.5 && !low) {
      if (this.tried) { this.retry = Math.min(60000, this.retry * 2.5); this.tried = false; }
      this.#go(this.level + 1);
    } else if (this.mean < 18 && this.level && this.since > this.retry) { this.tried = true; this.#go(this.level - 1); }
    else if (this.since > 3000) this.tried = false;
  }
}
