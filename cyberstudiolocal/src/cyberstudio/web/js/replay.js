/* 同步回放：MuJoCo 渲染帧 + 关节曲线（目标 / 实测，或校准前 / 校准后）共用一条时间准线。
   画面只来自 RenderFrames 产物；没有提供画面的回放（例如目标环境的评测回合）不占画面栏，曲线占满整行。 */
import {api, esc, fmt, html, icon, raw, reducedMotion, emptyState, TERMINAL} from './core.js';
import {lineChart, toDeg} from './charts.js';

// 亮绿只表达“好 / 校准后”：单条轨迹回放的仿真关节角用分类色蓝，不用亮绿
export const C = {target: '#b3bebc', measured: '#3987e5', before: '#8a9799', after: '#cefa79', mcp: '#3987e5', pip: '#d95926', dip: '#199e70'};
const JOINT = {mcp: 'MCP（掌指关节）', pip: 'PIP（近端指间关节）', dip: 'DIP（远端指间关节）'};
const get = (g, key, ch) => { const s = g && g.series.find(x => x.key === key && x.channel === ch); return s ? s.values : null; };
const given = v => v !== undefined && v !== null && v !== '';
let UID = 0;
/** 横轴标题占的高度：关节图加上横轴标题后整体加高这么多，曲线区不被压矮 */
const XTITLE_H = 16;

/** 判定原因 → 对应的回合指标与阈值单位；简称用于“滞后 22.1 ms，超过 20 ms 阈值” */
const TERM_METRIC = {lag_exceeded: ['lag_ms', 'ms'], tracking_rmse_exceeded: ['rmse_rad', 'rad'], max_error_exceeded: ['max_err_rad', 'rad'],
  joint_limit_violation: ['limit_violations', 'count']};
const METRIC_WORD = {lag_ms: '滞后', rmse_rad: '跟踪误差', max_err_rad: '最大误差', limit_violations: '关节越界'};
const METRIC_WORD_LONG = {...METRIC_WORD, lag_ms: '响应滞后'};
/** 两个读数在浮点误差内相等（判定“等于阈值”用） */
const sameVal = (a, b) => a === b || Math.abs(a - b) <= 1e-12 * Math.max(1, Math.abs(a));
/**
 * 未通过回合超出了哪条阈值：返回 [读数, 与阈值的关系]，例如 ['滞后 22.1 ms', '超过 20 ms 阈值']；
 * 没有对应阈值（或单位对不上）时返回 null，由调用方退回判定原因。thresholds 为任务阈值列表 [{metric, op, value, unit}]。
 * opts.long：指标用全称（“响应滞后”），用于悬停与读屏；opts.bare：没有对应阈值时也返回只含读数的 [读数]。
 */
export function overParts(r, thresholds, {long = false, bare = false} = {}) {
  const km = r && TERM_METRIC[r.terminal_reason];
  if (!km) return null;
  const [k, unit] = km, v = (r.metrics || {})[k];
  if (!fmt.isNum(v)) return null;
  const word = (long ? METRIC_WORD_LONG : METRIC_WORD)[k];
  const t = Array.isArray(thresholds) ? thresholds.find(h => h && h.metric === k && fmt.isNum(h.value) && (!h.unit || h.unit === unit)) : null;
  if (!t) {
    if (!bare) return null;
    return [k === 'limit_violations' ? `关节越界 ${fmt.n(v)} 次` : `${word} ${unit === 'ms' ? fmt.ms(v, 1) : fmt.deg(v)}`];
  }
  if (k === 'limit_violations') return [`关节越界 ${fmt.n(v)} 次`, `允许 ${fmt.n(t.value)} 次`];
  let val, lim;
  if (unit === 'ms') {
    val = fmt.ms(v, 1); lim = `${fmt.n(t.value)} ms`;
    if (val === fmt.ms(t.value, 1)) val = fmt.ms(v, 2);           // 免得出现“20.0 ms，超过 20 ms 阈值”
  } else { val = fmt.deg(v); lim = fmt.deg(t.value, 1); }
  const rel = sameVal(v, t.value) ? '等于' : v > t.value ? '超过' : '低于';
  return [`${word} ${val}`, `${rel} ${lim} 阈值`];
}

/**
 * 跟踪误差随时间：每个采样时刻，各关节（仿真关节角 − 目标）平方的均值再开方，单位度（与 g.t 等长）。
 * 只用同时有读数与目标的关节；某一时刻所有关节都缺值时该点为 null；没有可用关节时返回 null。
 * 注意这是逐时刻的瞬时误差，不是评测指标（评测按计分时段先对每个关节求均方根、再对关节取平均）。
 */
export function trackingError(g, joints = ['mcp', 'pip']) {
  if (!g || !Array.isArray(g.t) || !Array.isArray(g.series)) return null;
  const chans = joints.map(ch => [get(g, 'q_obs', ch), get(g, 'reference', ch)]).filter(([q, r]) => q && r);
  if (!chans.length) return null;
  return g.t.map((_, i) => {
    let s = 0, n = 0;
    chans.forEach(([q, r]) => { if (fmt.isNum(q[i]) && fmt.isNum(r[i])) { s += (q[i] - r[i]) ** 2; n++; } });
    return n ? Math.sqrt(s / n) * 180 / Math.PI : null;
  });
}
/** 计分时段 [w0, w1]（秒）→ 误差图上的竖线标注：只标落在轨迹时间范围内部的端点 */
export function scoreMarkers(win, t) {
  if (!Array.isArray(win) || win.length < 2 || !Array.isArray(t) || t.length < 2) return [];
  const [w0, w1] = win.map(Number), t0 = t[0], t1 = t[t.length - 1];
  const out = [];
  if (Number.isFinite(w0) && w0 > t0 && w0 < t1) out.push({x: w0, label: `${fmt.n(w0)} s 起计分`});
  if (Number.isFinite(w1) && w1 > t0 && w1 < t1 && w1 > w0) out.push({x: w1, label: '计分结束'});
  return out;
}

export class Replay {
  /**
   * opts.mode: 'track'（单条轨迹，可带画面）| 'compare'（同一回合的校准前 / 校准后）
   * track:   {traj, frames?, group?, frameLabel?, measuredLabel?}
   *          只有提供了 frames 才显示画面栏；指定的 group 不存在时显示“这个回合没有保存轨迹”，不换成别的回合。
   *          setGroup(name) 可在同一轨迹产物里切换回合，不必重建组件。
   * compare: {before: {aid, label}, after: {aid, label}, episodes: [{key, label, before, after}], episode?,
   *          onEpisode?(key, replay)：显示的回合确定或切换后调用（载入后的首个回合也算；回合没变时不重复调用），
   *          thresholds?：任务阈值列表 [{metric, op, value, unit}]，有时回合列表把未通过写成“滞后 22.1 ms，超过 20 ms 阈值”，
   *          errorChart?：默认 true，在关节曲线下再画一张“跟踪误差随时间”（MCP 与 PIP 的均方根，单位度）；false 不画，
   *          scoreWindow?：任务的计分时段 [起, 止]（秒，即 TaskSpec.scoring_window_s），误差图上用竖线标出}
   * 公共：  {joints: ['mcp','pip'], height（关节图高度，另加横轴标题行）, caption,
   *          autoplay（两种模式都支持：载入后进入视口时播放一次；偏好减少动态时不播放）, onSeek?(t, idx, replay),
   *          bands?: [{x0, x1, label, tone?}]（单位秒）或 (回合名, 关节) => 同样的数组 —— 传给每张关节曲线图，例如“误差偏大时段”}
   * rp.ready：载入完成（或失败、已销毁）后 resolve 的 Promise，结果为 {ok, episodes, episode, error?, dead?}：
   *          读取失败 ok 为 false 并带 error；compare 模式的 episodes 是两次评测都保存了轨迹的回合（没有共同回合时为空数组），
   *          track 模式为 null。页面可 await 后再读 rp.t / rp.episode。
   */
  constructor(host, opts) {
    this.host = host; this.o = Object.assign({joints: ['mcp', 'pip'], height: 150}, opts);
    this.charts = []; this.anim = 0; this.idx = 0; this.dead = false; this.imgs = [];
    this.uid = ++UID;
    this.host.classList.add('replay');
    this.ready = this.render();
  }
  destroy() { this.dead = true; this.stop(); this.charts.forEach(c => c.destroy()); if (this.io) this.io.disconnect(); }
  /** 当前显示的数据组：track → {track}；compare → {before, after, episode}（每组含 t 与 series） */
  groups() {
    if (this.o.mode === 'compare') return this.sA ? {before: this.sA.groups.find(g => g.name === this.episode), after: this.sB.groups.find(g => g.name === this.episode), episode: this.episode} : {};
    return {track: this.g || null};
  }
  /** 某个回合、某个关节的区段（例如“误差偏大时段”）；页面给的函数出错时不影响回放 */
  bandsFor(name, ch) {
    const b = this.o.bands;
    let out = b;
    if (typeof b === 'function') { try { out = b(name, ch); } catch (e) { console.error(e); out = null; } }
    return Array.isArray(out) ? out : [];
  }
  /** 关节图的公共选项：横轴标题“时间（s）”（也是数据表首列表头）；读数与数据表统一两位小数，刻度仍按有效数字 */
  chartOpts(extra) {
    const h = fmt.isNum(this.o.height) ? this.o.height : 150;
    return {height: h + XTITLE_H, xTitle: '时间（s）', yFormat: v => fmt.fixed(v, 2) + '°', yTickFormat: v => fmt.n(v, 3) + '°',
      xFormat: v => fmt.n(v) + ' s', tipX: v => `t = ${v.toFixed(2)} s`, tableX: v => fmt.fixed(v, 2), stickyCursor: true, ...extra};
  }

  async render() {
    const o = this.o;
    const withFrame = o.mode === 'track' && !!o.frames;
    this.host.innerHTML = String(html`
      <div class="rp-grid ${withFrame ? 'with-frame' : ''}">
        ${withFrame ? html`<figure class="rp-frame"><div class="rp-img"><div class="rp-missing">${icon('cube')}<span>载入画面…</span></div></div>
          <figcaption class="rp-frame-cap"></figcaption></figure>` : ''}
        <div class="rp-plots"><div class="rp-loading">载入轨迹…</div></div>
      </div>
      <div class="rp-controls">
        <button type="button" class="icon-btn rp-play" aria-label="播放">${icon('play')}</button>
        <input type="range" class="rp-scrub" min="0" max="0" value="0" aria-label="回放时间">
        <output class="rp-time">0.00 s</output>
      </div>
      ${o.mode === 'compare' ? html`<div class="rp-episodes"></div>` : ''}`);
    this.host.querySelector('.rp-play').addEventListener('click', () => { this.touched = true; this.toggle(); });
    const sc = this.host.querySelector('.rp-scrub');
    sc.addEventListener('input', () => { this.touched = true; this.stop(); this.seek(Number(sc.value), true); });
    try {
      if (o.mode === 'track') await this.loadTrack();
      else await this.loadCompare();
    } catch (e) {
      if (this.dead) return {ok: false, dead: true, error: e};
      // 主视图只说发生了什么，接口原文（含产物 ID）放在悬停里，开发者区可追溯
      const why = e && e.status === 0 ? '无法连接实验库服务。' : '轨迹文件缺失或损坏，暂时无法回放。';
      this.host.querySelector('.rp-plots').innerHTML = String(html`<div class="errbox" title="${(e && e.message) || ''}">${icon('alert')}<div><b>轨迹读取失败</b><p>${why}</p></div></div>`);
      const f = this.host.querySelector('.rp-img'); if (f) f.innerHTML = String(html`<div class="rp-missing">${icon('alert')}<span>没有画面</span></div>`);
      this.t = null; this.setupScrub();
      return {ok: false, error: e};
    }
    if (this.dead) return {ok: false, dead: true};
    return {ok: true, episodes: o.mode === 'compare' ? (this.both || []).slice() : null, episode: this.episode || null};
  }

  async loadTrack() {
    const o = this.o;
    const [ser, fr] = await Promise.all([api.series(o.traj), o.frames ? api.series(o.frames).catch(e => ({error: e})) : Promise.resolve(null)]);
    if (this.dead) return;
    this.ser = ser;
    this.frames = fr && fr.frames ? fr.frames : null;
    const img = this.host.querySelector('.rp-img');
    if (img && this.frames) {
      img.innerHTML = String(html`<img alt="MuJoCo 仿真渲染画面" decoding="async"><span class="rp-hud">${o.frameLabel || 'MuJoCo 仿真'}</span>`);
      this.imgEl = img.querySelector('img');
      this.imgEl.addEventListener('error', () => { img.innerHTML = String(html`<div class="rp-missing">${icon('alert')}<span>画面读取失败（实验文件缺失或损坏）</span></div>`); this.frames = null; });
    } else if (img) {
      img.innerHTML = String(html`<div class="rp-missing">${icon('cube')}<span>${fr && fr.error ? '画面读取失败' : '这次执行没有渲染画面'}</span></div>`);
    }
    this.showGroup();
    this.autoplay();
  }
  /** track：画 o.group 指定的回合（没指定时取第一组）；指定的回合不存在时如实说明，不换成别的回合 */
  showGroup() {
    const o = this.o;
    const groups = (this.ser && this.ser.groups) || [];
    const want = given(o.group);
    const g = want ? groups.find(x => x.name === o.group) : groups[0];
    this.charts.forEach(c => c.destroy()); this.charts = [];
    const plots = this.host.querySelector('.rp-plots');
    if (!g) {
      this.t = null; this.g = null;
      plots.innerHTML = String(want ? emptyState('这个回合没有保存轨迹') : emptyState('产物中没有时间序列'));
      this.setupScrub();
      return;
    }
    this.t = g.t; this.g = g;
    plots.innerHTML = '';
    o.joints.forEach(ch => {
      const ref = get(g, 'reference', ch), q = get(g, 'q_obs', ch);
      if (!ref && !q) return;
      const box = document.createElement('div'); box.className = 'rp-plot';
      box.innerHTML = String(html`<div class="rp-plot-title">${JOINT[ch] || ch}</div><div class="rp-chart"></div>`);
      plots.appendChild(box);
      const series = [];
      if (ref) series.push({key: 'ref', label: '目标轨迹', color: C.target, dash: '6 4', values: toDeg(ref)});
      if (q) series.push({key: 'q', label: o.measuredLabel || '仿真关节角', color: C.measured, values: toDeg(q)});
      const ci = this.charts.length;
      this.charts.push(lineChart(box.querySelector('.rp-chart'), this.chartOpts({series, x: g.t, caption: `${JOINT[ch] || ch} 关节角`, legend: true,
        bands: this.bandsFor(g.name, ch), onCursor: x => this.seekT(x, ci)})));
    });
    if (!this.charts.length) plots.innerHTML = String(emptyState('这条轨迹没有可画的关节读数'));
    this.setupScrub();
  }
  /** 外部切换回合（track 模式，同一轨迹产物里的另一组）；extra.bands 可同时替换区段 */
  setGroup(name, extra) {
    if (this.dead || this.o.mode !== 'track') return;
    this.o.group = name;
    if (extra && Object.prototype.hasOwnProperty.call(extra, 'bands')) this.o.bands = extra.bands;
    this.stop(); this.idx = 0;
    if (this.ser) this.showGroup();          // 数据还在载入时，载入完成后按新的回合显示
  }

  async loadCompare() {
    const o = this.o;
    const [a, b] = await Promise.all([api.series(o.before.aid), api.series(o.after.aid)]);
    if (this.dead) return;
    this.sA = a; this.sB = b;
    const keys = new Set(b.groups.map(g => g.name));
    const both = a.groups.filter(g => keys.has(g.name)).map(g => g.name);
    this.both = both;
    if (!both.length) {
      this.host.querySelector('.rp-plots').innerHTML = String(emptyState('两次评测没有共同保存的回合', '评测只保存部分回合的轨迹（未通过的回合与前两个回合）；只有校准前、后两次评测都保存了轨迹的回合，才能叠加回放。'));
      this.t = null; this.setupScrub(); this.renderEpisodes(); return;
    }
    this.episode = o.episode && both.includes(o.episode) ? o.episode : both[0];
    this.drawCompare();
    this.renderEpisodes();
    this.notifyEpisode();
    this.autoplay();
  }
  /** 外部切换回合（compare 模式） */
  setEpisode(key, {focus = false} = {}) { this.switchEpisode(key, focus); }
  /** compare：切到另一个回合，重画曲线与回合列表并通知 onEpisode；focus 为真时把焦点放回该回合按钮（列表是重建的） */
  switchEpisode(key, focus = false) {
    if (this.dead || !this.both || !this.both.includes(key)) return;
    this.stop(); this.episode = key; this.idx = 0; this.drawCompare(); this.renderEpisodes();
    if (focus) {
      const again = [...this.host.querySelectorAll('.rp-episodes [data-ep]')].find(x => x.dataset.ep === key);
      if (again) again.focus();
    }
    this.notifyEpisode();
  }
  /** compare：显示的回合确定或切换后通知页面（载入后的首个回合也通知；回合没变时不重复） */
  notifyEpisode() {
    if (this.dead || this.o.mode !== 'compare' || !this.episode || this.epSent === this.episode) return;
    this.epSent = this.episode;
    if (this.o.onEpisode) { try { this.o.onEpisode(this.episode, this); } catch (e) { console.error(e); } }
  }
  drawCompare() {
    const o = this.o;
    const ga = this.sA.groups.find(g => g.name === this.episode), gb = this.sB.groups.find(g => g.name === this.episode);
    this.t = ga.t.length <= gb.t.length ? ga.t : gb.t;
    this.charts.forEach(c => c.destroy()); this.charts = [];
    const plots = this.host.querySelector('.rp-plots');
    plots.innerHTML = '';
    o.joints.forEach(ch => {
      const ref = get(ga, 'reference', ch) || get(gb, 'reference', ch), qa = get(ga, 'q_obs', ch), qb = get(gb, 'q_obs', ch);
      if (!qa && !qb) return;
      const box = document.createElement('div'); box.className = 'rp-plot';
      box.innerHTML = String(html`<div class="rp-plot-title">${JOINT[ch] || ch}</div><div class="rp-chart"></div>`);
      plots.appendChild(box);
      const series = [];
      if (ref) series.push({key: 'ref', label: '目标轨迹', color: C.target, dash: '6 4', values: toDeg(ref), x: get(ga, 'reference', ch) ? ga.t : gb.t});
      if (qa) series.push({key: 'a', label: o.before.label, color: C.before, values: toDeg(qa), x: ga.t, muted: true});
      if (qb) series.push({key: 'b', label: o.after.label, color: C.after, values: toDeg(qb), x: gb.t});
      const ci = this.charts.length;
      this.charts.push(lineChart(box.querySelector('.rp-chart'), this.chartOpts({series, x: ga.t, caption: `${JOINT[ch] || ch}：目标、校准前、校准后`,
        bands: this.bandsFor(this.episode, ch), onCursor: x => this.seekT(x, ci)})));
    });
    if (!this.charts.length) { plots.innerHTML = String(emptyState('这个回合没有可画的关节读数')); this.setupScrub(); return; }
    // 跟踪误差随时间：两条关节曲线的摆幅大、差别只有零点几度，误差图把校准前后的差别直接画出来；
    // 给了计分时段时标出起止（起步段的误差尖峰不计分，免得被误读成评测结果）
    if (o.errorChart !== false) {
      const ea = trackingError(ga, o.joints), eb = trackingError(gb, o.joints);
      if (ea || eb) {
        const box = document.createElement('div'); box.className = 'rp-plot rp-plot-err';
        const names = o.joints.map(ch => ch.toUpperCase()).join(' 与 ');
        box.innerHTML = String(html`<div class="rp-plot-title">跟踪误差随时间（${names} 的均方根，仿真关节角与目标之差）</div><div class="rp-chart"></div>`);
        plots.appendChild(box);
        const series = [];
        if (ea) series.push({key: 'ea', label: o.before.label, color: C.before, values: ea, x: ga.t, muted: true});
        if (eb) series.push({key: 'eb', label: o.after.label, color: C.after, values: eb, x: gb.t});
        const ci = this.charts.length;
        this.charts.push(lineChart(box.querySelector('.rp-chart'), this.chartOpts({series, x: ga.t, yZero: true,
          caption: '跟踪误差随时间：校准前、校准后', bands: this.bandsFor(this.episode, 'err'),
          markers: scoreMarkers(o.scoreWindow, this.t), onCursor: x => this.seekT(x, ci)})));
      }
    }
    this.setupScrub();
  }
  renderEpisodes() {
    const host = this.host.querySelector('.rp-episodes');
    if (!host) return;
    const eps = this.o.episodes || [];
    // 未通过：给了任务阈值时写出超出多少（两行：读数 / 与阈值的关系），否则写判定原因（滞后超限附滞后值）
    const fail = r => {
      const p = overParts(r, this.o.thresholds);
      if (p) return html`<span class="bad">${icon('x')}</span><span class="bad">${p[0]}，<br>${p[1]}</span>`;
      return html`<span class="bad">${icon('x')}${TERMINAL[r.terminal_reason] || r.terminal_reason || '未通过'}${fmt.isNum((r.metrics || {}).lag_ms) && r.terminal_reason === 'lag_exceeded' ? `（${fmt.ms(r.metrics.lag_ms)}）` : ''}</span>`;
    };
    const res = r => !r ? html`<span class="dim">未保存</span>` : r.result === 'success' ? html`<span class="ok">${icon('check')}通过</span>` : fail(r);
    const both = new Set(this.both || []);
    const miss = eps.filter(e => !both.has(e.key)).length, hid = `rpEpHead${this.uid}`;
    host.innerHTML = String(html`<div class="rp-ep-head"><b id="${hid}">选择回合</b>${miss ? html`<span class="note">有 ${miss} 个回合没有同时保存校准前、后两次评测的轨迹，不能叠加回放。</span>` : ''}</div>
      <ul class="rp-ep-list" aria-labelledby="${hid}">${eps.map(e => html`<li><button type="button" class="rp-ep ${e.key === this.episode ? 'on' : ''}" data-ep="${e.key}" ${both.has(e.key) ? '' : raw('disabled')} aria-pressed="${String(e.key === this.episode)}">
        <span class="rp-ep-name">${e.label}</span><span class="rp-ep-r">${res(e.before)}</span><span class="rp-ep-arrow" aria-hidden="true">→</span><span class="rp-ep-r">${res(e.after)}</span></button></li>`)}</ul>`);
    host.querySelectorAll('[data-ep]').forEach(btn => btn.addEventListener('click', () => {
      if (btn.disabled) return;
      this.touched = true;
      this.switchEpisode(btn.dataset.ep, true);
    }));
  }

  /** 时间滑块与播放键：没有可播放的数据时禁用 */
  setupScrub() {
    const n = (this.t || []).length;
    const sc = this.host.querySelector('.rp-scrub'), play = this.host.querySelector('.rp-play'), out = this.host.querySelector('.rp-time');
    if (sc) { sc.max = String(Math.max(0, n - 1)); sc.disabled = n < 2; }
    if (play) play.disabled = n < 2;
    if (!n) { if (sc) { sc.value = '0'; sc.removeAttribute('aria-valuetext'); } if (out) out.textContent = '—'; return; }
    this.seek(Math.min(this.idx, n - 1), false);
  }
  /** opts.autoplay：载入后、组件进入视口时播放一次；偏好减少动态、没有数据、或用户已经操作过时不播放 */
  autoplay() {
    if (!this.o.autoplay || reducedMotion() || !this.t || this.t.length < 2) return;
    if (!window.IntersectionObserver) return;
    if (this.io) this.io.disconnect();
    // 观察曲线区（宿主可能是 display: contents 而没有盒子，也可能连同很长的回合列表高过视口）：
    // 曲线区的上沿进入视口上方 65% 的范围时播放一次
    const io = this.io = new IntersectionObserver(es => {
      if (!es.some(e => e.isIntersecting)) return;
      io.disconnect(); if (this.io === io) this.io = null;
      if (!this.dead && !this.anim && !this.touched) this.play();
    }, {threshold: 0, rootMargin: '0px 0px -35% 0px'});
    io.observe(this.host.querySelector('.rp-grid') || this.host);
  }
  /** 从某张图悬停定位：其余图的准线、滑块、画面帧与外部示意同步到该时刻 */
  seekT(tv, src = -1) { if (!this.t) return; let i = 0; while (i < this.t.length - 1 && this.t[i + 1] <= tv) i++; this.seek(i, false, src); }
  seek(i, fromScrub = false, srcChart = -1) {
    if (!this.t || !this.t.length) return;
    this.idx = Math.max(0, Math.min(this.t.length - 1, i));
    const tv = this.t[this.idx];
    const sc = this.host.querySelector('.rp-scrub');
    if (sc) { sc.value = String(this.idx); sc.setAttribute('aria-valuetext', `${tv.toFixed(2)} 秒`); }   // 读屏报时间，不报采样序号
    const out = this.host.querySelector('.rp-time'); if (out) out.textContent = `${tv.toFixed(2)} s`;
    this.charts.forEach((c, k) => { if (k !== srcChart) c.setCursorX(tv); });
    if (this.o.onSeek) { try { this.o.onSeek(tv, this.idx, this); } catch (e) { console.error(e); } }
    if (this.frames && this.imgEl) {
      const ft = this.frames.t; let k = 0;
      for (let j = 0; j < ft.length; j++) { if (ft[j] <= tv + 1e-9) k = j; else break; }
      if (this.imgEl.dataset.k !== String(k)) { this.imgEl.dataset.k = String(k); this.imgEl.src = `/api/artifacts/${encodeURIComponent(this.o.frames)}/frame/${k}.png`; }
      const cap = this.host.querySelector('.rp-frame-cap');
      if (cap) cap.textContent = `第 ${k + 1} / ${this.frames.n} 帧 · t = ${tv.toFixed(2)} s`;
    }
  }
  preload() {
    if (this._pre || !this.frames) return;
    this._pre = true;
    for (let k = 0; k < this.frames.n; k++) { const im = new Image(); im.src = `/api/artifacts/${encodeURIComponent(this.o.frames)}/frame/${k}.png`; this.imgs.push(im); }
  }
  toggle() { if (this.anim) this.stop(); else this.play(); }
  stop() { cancelAnimationFrame(this.anim); this.anim = 0; const b = this.host.querySelector('.rp-play'); if (b) { b.innerHTML = String(icon('play')); b.setAttribute('aria-label', '播放'); } }
  play() {
    if (!this.t || this.t.length < 2 || this.dead) return;
    this.preload();
    if (this.idx >= this.t.length - 1) this.idx = 0;
    const b = this.host.querySelector('.rp-play'); b.innerHTML = String(icon('pause')); b.setAttribute('aria-label', '暂停');
    const start = performance.now(), t0 = this.t[this.idx];
    const tick = now => {
      if (this.dead) return;
      const target = t0 + (now - start) / 1000;
      let i = this.idx;
      while (i < this.t.length - 1 && this.t[i + 1] <= target) i++;
      this.seek(i);
      if (i >= this.t.length - 1) { this.stop(); return; }
      this.anim = requestAnimationFrame(tick);
    };
    this.anim = requestAnimationFrame(tick);
  }
}

/** 评测回合 → 回放用的回合列表（按种子、回合编号；附校准前后结果） */
export function pairEpisodes(beforeEval, afterEval) {
  const map = new Map();
  (beforeEval && beforeEval.episodes || []).forEach(e => map.set(e.pair_key, {key: e.pair_key, seed: e.seed, episode: e.episode, before: e}));
  (afterEval && afterEval.episodes || []).forEach(e => { const x = map.get(e.pair_key) || {key: e.pair_key, seed: e.seed, episode: e.episode}; x.after = e; map.set(e.pair_key, x); });
  return [...map.values()].sort((a, b) => (a.seed - b.seed) || (a.episode - b.episode))
    .map(x => ({...x, label: `种子 ${x.seed} · 第 ${x.episode} 回合`}));
}
export {esc};
