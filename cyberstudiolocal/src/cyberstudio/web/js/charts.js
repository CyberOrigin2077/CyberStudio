/* 手写 SVG 图表：折线（十字准线 + 悬停读数 + 键盘 + 表格视图）与点阵图（悬停 / 键盘读数 + 表格视图）。
   规则（dataviz）：2px 线、≥8px 标记带 2px 面板色描边、细实线网格、单一 y 轴、≥2 条序列有图例、
   读数只用文字色，序列色只用于标记。
   纵轴：首刻度 ≤ 最小值、末刻度 ≥ 最大值（含阈值与 yDomain），折线和点不会画到坐标区外。
   图内文字（阈值、竖向标注）先找不出界、不压数据的位置再画；放不下时才退回默认位置。 */
import {esc, fmt, icon, html, raw} from './core.js';

const NS = 'http://www.w3.org/2000/svg';
let MEASURE;
/** 文字宽度（px）；没有 canvas 时（例如 Node 里做单元测试）按字符粗估 */
function textW(s, size = 12) {
  const str = String(s ?? '');
  if (MEASURE === undefined) {
    try { MEASURE = typeof document === 'undefined' ? null : document.createElement('canvas').getContext('2d'); } catch { MEASURE = null; }
  }
  if (!MEASURE) return [...str].reduce((w, c) => w + (c.codePointAt(0) > 0x2e7f ? size : size * 0.6), 0);
  MEASURE.font = `${size}px -apple-system, "PingFang SC", "Microsoft YaHei", system-ui, sans-serif`;
  return MEASURE.measureText(str).width;
}
/** 图内文字的面板色描边：万一压到线上也能读 */
const HALO = 'paint-order:stroke;stroke:var(--panel);stroke-width:3px;stroke-linejoin:round';

const NICE = [1, 2, 2.5, 5];
const tidy = v => (Math.abs(v) < 1e-300 ? 0 : +v.toPrecision(12));
/**
 * 好看的刻度（1/2/2.5/5 × 10^k），向外取整：首刻度 ≤ lo、末刻度 ≥ hi。
 * n 是期望的间隔数，maxN 是允许的最多间隔数（默认 n + 1）；在不超过 maxN 的步长里
 * 选留白最少、间隔数最接近 n 的（2.5 略扣分）。返回 {ticks, step}。
 */
export function niceTicks(lo, hi, n = 4, maxN) {
  if (!Number.isFinite(lo) || !Number.isFinite(hi)) { lo = 0; hi = 1; }
  if (!(hi > lo)) { const d = Math.abs(lo) || 1; lo -= d * 0.5; hi += d * 0.5; }
  const target = Math.max(1, n), most = Math.max(2, Math.floor(maxN ?? target + 1));
  const span = hi - lo, e0 = Math.floor(Math.log10(span / target));
  let best = null;
  for (let e = e0 - 1; e <= e0 + 2; e++) for (const m of NICE) {
    const step = tidy(m * Math.pow(10, e));
    if (!(step > 0)) continue;
    const a = Math.floor(lo / step + 1e-9), b = Math.ceil(hi / step - 1e-9), k = b - a;
    if (!(k >= 1 && k <= most)) continue;
    const score = span / (k * step) - 0.35 * Math.abs(k - target) / target - (m === 2.5 ? 0.06 : 0);
    if (!best || score > best.score + 1e-9) best = {score, step, a, b};
  }
  if (!best) return {ticks: [lo, hi], step: hi - lo};
  const out = [];
  for (let i = best.a; i <= best.b; i++) out.push(tidy(i * best.step));
  return {ticks: out, step: best.step};
}
/** 时间刻度（毫秒时间戳）：按 1/5/10/15/30 分钟、1/2/3/6/12 小时、1/2/7 天对齐本地时间；更长的跨度取 7 天的整数倍 */
export function timeTicks(lo, hi, n = 5) {
  const M = 60000, H = 60 * M, D = 24 * H;
  const steps = [M, 5 * M, 10 * M, 15 * M, 30 * M, H, 2 * H, 3 * H, 6 * H, 12 * H, D, 2 * D, 7 * D];
  if (!(hi > lo)) { lo -= 30 * M; hi += 30 * M; }
  const step = steps.find(s => (hi - lo) / s <= n) || 7 * D * Math.ceil((hi - lo) / (7 * D * Math.max(1, n)));
  const tz = new Date(lo).getTimezoneOffset() * M;
  let t = Math.ceil((lo - tz) / step) * step + tz;
  const out = [];
  for (; t <= hi + 1; t += step) out.push(t);
  return {ticks: out, step};
}
/**
 * 点阵图横轴：首末刻度就是坐标范围（与折线图纵轴一样向外取整），所以任何宽度下至少有首末两个刻度。
 * 线性轴：期望间隔数按绘图宽每 110px 一个；标签（按实际文字宽度）互相挤占时减少间隔数，最后只留首末两个。
 * 对数轴（lo > 0）：先试 1/2/5 × 10^k，挤不下时退到 1 × 10^k，再退到每隔 2、3… 个数量级一个。
 * opts：plot 绘图区宽（px）；left / right 绘图区两侧可容纳标签的余量；log；format 刻度文字；size 字号；gap 标签最小间距。
 * 返回 {ticks, lo, hi}：lo / hi 即首末刻度，坐标从 lo 映射到 hi。
 */
export function dotTicks(lo, hi, {plot = 300, left = 0, right = 0, log = false, format = v => fmt.n(v), size = 11, gap = 6} = {}) {
  if (!Number.isFinite(lo) || !Number.isFinite(hi)) { lo = 0; hi = 1; }
  if (lo > hi) [lo, hi] = [hi, lo];
  const useLog = log && lo > 0;
  const f = useLog ? Math.log10 : (v => v);
  const fits = ticks => {
    const a = f(ticks[0]), b = f(ticks[ticks.length - 1]);
    let prevR = -Infinity;
    for (const v of ticks) {
      const w = textW(format(v), size), x = left + ((f(v) - a) / ((b - a) || 1)) * plot;
      const c = Math.max(w / 2, Math.min(left + plot + right - w / 2, x));   // 绘制时标签也这样收进图框
      if (c - w / 2 < prevR + gap) return false;
      prevR = c + w / 2;
    }
    return true;
  };
  const out = ticks => ({ticks, lo: ticks[0], hi: ticks[ticks.length - 1]});
  if (useLog) {
    /** 尾数 ms、每 s 个数量级取一组；返回包住 [lo, hi] 的最短一段（首刻度 ≤ lo、末刻度 ≥ hi） */
    const ladder = (ms, s) => {
      const c = [];
      for (let e = Math.floor(Math.floor(Math.log10(lo)) / s) * s - s; e <= Math.ceil(Math.log10(hi)) + s; e += s) ms.forEach(m => c.push(tidy(m * 10 ** e)));
      c.sort((x, y) => x - y);
      let i0 = c.length - 1, i1 = 0;
      while (i0 > 0 && c[i0] > lo * (1 + 1e-9)) i0--;
      while (i1 < c.length - 1 && c[i1] < hi * (1 - 1e-9)) i1++;
      if (i1 <= i0) { i0 = Math.max(0, i0 - 1); i1 = Math.min(c.length - 1, i1 + 1); }   // 只有一个值且正好落在刻度上
      return c.slice(i0, i1 + 1);
    };
    let t = null;
    for (const [ms, s] of [[[1, 2, 5], 1], [[1], 1], [[1], 2], [[1], 3], [[1], 5], [[1], 10]]) { t = ladder(ms, s); if (fits(t)) return out(t); }
    return out([t[0], t[t.length - 1]]);
  }
  const n0 = Math.max(2, Math.floor(plot / 110));
  for (let most = n0 + 1; most >= 2; most--) {
    const t = niceTicks(lo, hi, Math.min(n0, most), most).ticks;
    if (fits(t)) return out(t);
  }
  const t = niceTicks(lo, hi, 1, 2).ticks;
  return out(fits(t) ? t : [t[0], t[t.length - 1]]);
}
/** 折线横轴范围：类别轴（'seq'）两端各留半个类别宽，即 [x0 − 0.5, x1 + 0.5]；其余就是数据的首末横坐标 */
export function xDomain(xs, kind) {
  const x0 = xs[0], x1 = xs[xs.length - 1], pad = kind === 'seq' ? 0.5 : 0;
  return [x0 - pad, x1 + pad];
}
/**
 * 类别轴刻度抽稀：按实际文字宽度，取让相邻标签不重叠（间距 ≥ gap）的最小步长 k，标出第 0、k、2k… 个类别。
 * xs 横坐标；label(v) 刻度文字；X(v) 像素位置；W 图宽（标签收进 [0, W]）。
 */
export function seqTicks(xs, label, X, W, size = 11, gap = 6) {
  const ws = xs.map(v => textW(label(v), size));
  const cx = i => Math.max(ws[i] / 2, Math.min(W - ws[i] / 2, X(xs[i])));
  for (let k = 1; k < xs.length; k++) {
    let ok = true, prevR = -Infinity;
    for (let i = 0; i < xs.length && ok; i += k) { const c = cx(i); if (c - ws[i] / 2 < prevR + gap) ok = false; else prevR = c + ws[i] / 2; }
    if (ok) return xs.filter((_, i) => i % k === 0);
  }
  return xs.slice(0, 1);
}
/**
 * 一条序列的折线路径。xs / ys 为数据，X / Y 把数据映射到像素；breaks：从这些下标处抬笔重新起笔（与前一点不相连）。
 * 缺值（非数字）同样断开。返回 {d, pts}：d 为 SVG path 的 d；pts 为各点像素坐标，断开处插入 null（供图内文字避让线段）。
 */
export function linePath(xs, ys, X, Y, breaks) {
  const br = new Set([...(breaks || [])].map(Number).filter(Number.isInteger));
  const pts = [];
  let d = '', pen = false;
  const lift = () => { pen = false; if (pts.length && pts[pts.length - 1]) pts.push(null); };
  for (let i = 0; i < ys.length; i++) {
    if (br.has(i)) lift();
    const v = ys[i];
    if (!fmt.isNum(v) || !fmt.isNum(xs[i])) { lift(); continue; }
    const px = X(xs[i]), py = Y(v);
    pts.push([px, py]);
    d += (pen ? 'L' : 'M') + px.toFixed(1) + ' ' + py.toFixed(1);
    pen = true;
  }
  return {d, pts};
}
const nearestIdx = (arr, v) => {
  let lo = 0, hi = arr.length - 1;
  if (hi < 0) return -1;
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (arr[m] < v) lo = m; else hi = m; }
  return Math.abs(arr[lo] - v) <= Math.abs(arr[hi] - v) ? lo : hi;
};
function el(tag, attrs = {}, parent) {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v !== null && v !== undefined) e.setAttribute(k, v);
  if (parent) parent.appendChild(e);
  return e;
}
/** 线段是否穿过矩形（分离轴：x、y 与线段法向） */
function segHitsBox(x1, y1, x2, y2, b) {
  if (Math.max(x1, x2) < b.x0 || Math.min(x1, x2) > b.x1 || Math.max(y1, y2) < b.y0 || Math.min(y1, y2) > b.y1) return false;
  const f = (x, y) => (y2 - y1) * x - (x2 - x1) * y + x2 * y1 - y2 * x1;
  const c = [f(b.x0, b.y0), f(b.x1, b.y0), f(b.x0, b.y1), f(b.x1, b.y1)];
  return !(c.every(v => v > 0) || c.every(v => v < 0));
}
/** 序列标识：连线序列用短线，只画点的序列用圆点（与图中的标记一致） */
const keyMark = s => (s.connect === false
  ? html`<i class="mk" style="--c:${s.color}"></i>`
  : html`<i class="key ${s.dash ? 'dash' : ''}" style="--c:${s.color}"></i>`);

/**
 * 折线图。
 * o.series: [{key, label, color, values, x?, dash?, width?, points?, muted?, connect?, labels?, breaks?}]
 *   points：在线上画点；connect:false：只画点不连线（散点）；labels：逐点文字（与 values 等长），
 *   悬停读数与数据表优先显示它（例如“100%（15/15）”），没有时按 yFormat 格式化数值；
 *   breaks：下标数组，画线时在这些下标处抬笔（与前一点不相连，例如评测代码版本切换处），只影响画线，读数与数据表照常
 * o.x: 共享横坐标（序列没有自己的 x 时使用）
 * o.xKind: 'num' | 'time'（毫秒时间戳，刻度对齐整分钟 / 整点 / 整天）| 'seq'（类别轴：两端各留半个类别宽，
 *   刻度按实际标签宽度抽稀）
 * o.yFormat：读数与数据表的数值格式；o.yTickFormat：纵轴刻度格式（默认同 yFormat）；o.xFormat：横轴刻度；
 * o.tipX：读数里的横坐标；o.tableX：数据表首列（默认同 tipX）；o.yTitle / o.xTitle：坐标轴说明（xTitle 也是数据表首列表头）
 * o.thresholds: [{y, label, align?: 'start'|'end'|'auto', above?}]（auto：某序列末点离阈值线不足 14px 时标签放到左端，
 *   并避开数据；above:true 时阈值线画在序列之上，默认在序列之下；线型由 CSS 的 .threshold 控制）
 * o.bands: [{x0, x1, label, tone?}]（区段至少画 6px 宽；准线落在区段内时读数追加 label；tone 输出 class band-<tone>，
 *   例如 'before' | 'after'）；o.markers: [{x, label}]（靠右边界时标签画在竖线左侧；空串不画字）
 * o.height, o.yZero, o.yDomain（纵轴至少包含这一范围，数据超出时照样包住数据）, o.yTicks,
 * o.legend(默认≥2 条时显示), o.endLabels, o.table, o.caption, o.onCursor(x), o.tipExtra(x, i), o.stickyCursor, o.sparse
 */
export function lineChart(host, o) {
  const xs = s => s.x || o.x || [];
  const series = (o.series || []).filter(s => s && s.values && s.values.length);
  host.classList.add('chart');
  host.innerHTML = '';
  // 所有序列的横坐标并集（排序去重），用于准线吸附
  const allX = [...new Set(series.flatMap(s => xs(s).filter(v => fmt.isNum(v))))].sort((a, b) => a - b);
  if (!series.length || !allX.length) { host.innerHTML = String(html`<div class="chart-empty">没有可画的数据</div>`); return {setCursorX() {}, hideCursor() {}, destroy() {}, get el() { return host; }}; }
  const yFmt = o.yFormat || (v => fmt.n(v));
  const yTick = o.yTickFormat || yFmt;
  const xFmt = o.xFormat || (o.xKind === 'time' ? (v => fmt.dateShort(v)) : (v => fmt.n(v)));
  const tipX = o.tipX || xFmt;
  const tableX = o.tableX || tipX;
  const toneOK = t => typeof t === 'string' && /^[A-Za-z0-9_-]+$/.test(t);

  const top = document.createElement('div'); top.className = 'chart-top';
  const showLegend = o.legend ?? series.length >= 2;
  if (showLegend) top.innerHTML = String(html`<ul class="legend">${series.map(s => html`<li>${keyMark(s)}${s.label}</li>`)}</ul>`);
  const tableBtn = document.createElement('button');
  if (o.table !== false) {
    tableBtn.type = 'button'; tableBtn.className = 'chart-toggle';
    tableBtn.setAttribute('aria-pressed', 'false');
    tableBtn.innerHTML = String(html`${icon('table')}<span>数据表</span>`);
    top.appendChild(tableBtn);
  }
  host.appendChild(top);
  const box = document.createElement('div'); box.className = 'chart-box'; host.appendChild(box);
  const tipEl = document.createElement('div'); tipEl.className = 'chart-tip'; tipEl.hidden = true; box.appendChild(tipEl);
  const tableEl = document.createElement('div'); tableEl.className = 'chart-table'; tableEl.hidden = true; host.appendChild(tableEl);
  // 键盘移动读数时给读屏软件播报（视觉上隐藏）
  const live = document.createElement('div'); live.className = 'sr-only'; live.setAttribute('aria-live', 'polite'); host.appendChild(live);

  let svg = null, X = null, Y = null, geo = null, cursorIdx = -1, ro = null, dead = false, hovering = false, say = '';
  let bandHits = [];                                     // 已画区段的像素范围与文字，供读数判断准线是否落在区段内
  const H = o.height || 200;
  const sparse = s => !!(s.points || s.connect === false || o.xKind === 'seq' || o.sparse);
  /** 序列在横坐标 xv 处的下标；稀疏序列（只在自己的点上有值）没有这一点时返回 −1 */
  function idxAt(s, xv) {
    const sx = xs(s);                                    // 横坐标升序
    const j = nearestIdx(sx, xv);
    if (j < 0) return -1;
    if (sparse(s)) return sx[j] === xv ? j : -1;
    return j;
  }
  /** 读数文字：逐点文字优先，其次按 yFormat 格式化 */
  function cellText(s, j) {
    if (j < 0) return '—';
    const lab = s.labels ? s.labels[j] : null;
    if (lab !== null && lab !== undefined && lab !== '') return String(lab);
    return fmt.isNum(s.values[j]) ? yFmt(s.values[j]) : '—';
  }

  /** 纵轴范围：数据（只算横坐标有效的点）、阈值、yDomain、yZero 全部包住，再向外取整到好看的刻度 */
  function domainY(plotH) {
    let lo = Infinity, hi = -Infinity;
    const take = v => { if (fmt.isNum(v)) { if (v < lo) lo = v; if (v > hi) hi = v; } };
    series.forEach(s => { const sx = xs(s); s.values.forEach((v, i) => { if (fmt.isNum(sx[i])) take(v); }); });
    (o.thresholds || []).forEach(t => take(t && t.y));
    if (o.yDomain) { take(o.yDomain[0]); take(o.yDomain[1]); }
    if (o.yZero) take(0);
    if (!Number.isFinite(lo)) { lo = 0; hi = 1; }
    if (hi - lo < 1e-12) {
      if (o.yZero && lo === 0) hi = 1;
      else { const d = Math.abs(lo) * 0.1 || 1; lo -= d; hi += d; }
    }
    const n = o.yTicks || 4;
    // 刻度间距至少约 22px，避免矮图里刻度挤在一起
    return niceTicks(lo, hi, n, Math.max(2, Math.min(n + 2, Math.floor(plotH / 22))));
  }

  function draw() {
    if (dead) return;
    const W = Math.max(260, Math.floor(box.clientWidth || host.clientWidth || 600));
    const T = 10, B = 26 + (o.xTitle ? 16 : 0);
    const yt = domainY(H - T - B);
    const yLabels = yt.ticks.map(yTick);
    const L = Math.ceil(Math.max(...yLabels.map(t => textW(t, 11)), 18)) + 12;
    const endW = o.endLabels ? Math.ceil(Math.max(...series.map(s => textW(s.label, 12)))) + 16 : 0;
    const R = 12 + endW;
    const x0 = allX[0], x1 = allX[allX.length - 1];
    // 横轴范围：类别轴两端各留半个类别宽；其余为数据首末（只有一个横坐标时居中）
    const [d0, d1] = xDomain(allX, o.xKind);
    X = d1 > d0 ? (v => L + ((v - d0) / (d1 - d0)) * (W - L - R)) : (() => L + (W - L - R) / 2);
    const ylo = yt.ticks[0], yhi = yt.ticks[yt.ticks.length - 1];
    Y = v => T + (1 - (v - ylo) / ((yhi - ylo) || 1)) * (H - T - B);
    geo = {W, L, R, T, B, d0, d1};
    box.querySelectorAll('svg').forEach(n => n.remove());
    svg = el('svg', {viewBox: `0 0 ${W} ${H}`, width: W, height: H, role: 'img', 'aria-label': o.caption || ''});
    box.insertBefore(svg, tipEl);
    // 区段（例如“误差偏大时段”）：至少 6px 宽（起止相同的时段也看得见），以区段中点为中心
    bandHits = [];
    (o.bands || []).forEach(b => {
      if (!b || !fmt.isNum(b.x0) || !fmt.isNum(b.x1)) return;
      const a = Math.max(d0, Math.min(b.x0, b.x1)), c = Math.min(d1, Math.max(b.x0, b.x1));
      if (c < a) return;
      const xa = X(a), xc = X(c), w = Math.min(W - L - R, Math.max(6, xc - xa));
      const left = Math.max(L, Math.min(W - R - w, (xa + xc) / 2 - w / 2));
      const r = el('rect', {class: 'band' + (toneOK(b.tone) ? ` band-${b.tone}` : ''), x: left.toFixed(1), y: T, width: w.toFixed(1), height: H - T - B}, svg);
      el('title', {}, r).textContent = b.label || '';
      bandHits.push({l: left, r: left + w, label: b.label === null || b.label === undefined ? '' : String(b.label)});
    });
    // 网格与纵轴刻度
    yt.ticks.forEach((v, i) => {
      el('line', {class: 'grid', x1: L, x2: W - R, y1: Y(v).toFixed(1), y2: Y(v).toFixed(1)}, svg);
      el('text', {class: 'tick', x: L - 8, y: (Y(v) + 4).toFixed(1), 'text-anchor': 'end'}, svg).textContent = yLabels[i];
    });
    // 横轴刻度：标签不出图框、不互相重叠（类别轴按实际标签宽度抽稀）
    const nX = Math.max(2, Math.floor((W - L - R) / 110));
    let xticks = o.xKind === 'seq' ? seqTicks(allX, v => String(xFmt(v)), X, W)
      : (o.xKind === 'time' ? timeTicks(x0, x1, nX) : niceTicks(x0, x1, nX)).ticks.filter(v => v >= x0 - 1e-9 && v <= x1 + 1e-9);
    if (!xticks.length) xticks = x1 > x0 ? [x0, x1] : [x0];
    let prevR = -Infinity, prevText = null;
    xticks.forEach(v => {
      const text = String(xFmt(v));
      if (text === prevText) return;
      const w = textW(text, 11), cx = Math.max(w / 2, Math.min(W - w / 2, X(v)));
      if (cx - w / 2 < prevR + 6) return;
      el('text', {class: 'tick', x: cx.toFixed(1), y: H - B + 16, 'text-anchor': 'middle'}, svg).textContent = text;
      prevR = cx + w / 2; prevText = text;
    });
    el('line', {class: 'axis', x1: L, x2: W - R, y1: H - B, y2: H - B}, svg);
    if (o.xTitle) el('text', {class: 'axis-title', x: (L + W - R) / 2, y: H - 3, 'text-anchor': 'middle'}, svg).textContent = o.xTitle;
    // 竖向标注线（例如“评测代码更新”）与阈值线；文字等数据画完后再放
    const marks = (o.markers || []).filter(m => m && fmt.isNum(m.x) && m.x >= d0 && m.x <= d1);
    marks.forEach(m => el('line', {class: 'marker', x1: X(m.x).toFixed(1), x2: X(m.x).toFixed(1), y1: T, y2: H - B}, svg));
    const thr = (o.thresholds || []).filter(t => t && fmt.isNum(t.y));
    // 阈值线默认在序列之下；above:true 的在序列画完后再画（数据点紧贴阈值时线不被盖住）
    const thrLine = t => el('line', {class: t.above ? 'threshold above' : 'threshold', x1: L, x2: W - R, y1: Y(t.y).toFixed(1), y2: Y(t.y).toFixed(1)}, svg);
    thr.filter(t => !t.above).forEach(thrLine);
    // 序列：先画弱化的，再画强调的；记下几何形状，供图内文字避让
    const geom = [];
    const order = series.slice().sort((a, b) => (a.muted ? 0 : 1) - (b.muted ? 0 : 1));
    order.forEach(s => {
      const sx = xs(s), line = s.connect !== false, dots = !!s.points || !line;
      const {d, pts} = linePath(sx, s.values, X, Y, s.breaks);
      if (line) el('path', {class: 'line' + (s.muted ? ' muted' : ''), d, stroke: s.color, 'stroke-width': s.width || 2,
        'stroke-dasharray': s.dash || null, fill: 'none'}, svg);
      if (dots) pts.forEach(p => { if (p) el('circle', {class: 'pt', cx: p[0].toFixed(1), cy: p[1].toFixed(1), r: 4, fill: s.color}, svg); });
      geom.push({pts, line, r: dots ? 6 : 2});
    });
    thr.filter(t => t.above).forEach(thrLine);
    // 图内文字：候选位置里取第一个不出界、不压数据、不与已放文字重叠的
    const placed = [];
    const hitsData = b => geom.some(g => {
      for (let i = 0; i < g.pts.length; i++) {
        const p = g.pts[i];
        if (!p) continue;
        if (p[0] >= b.x0 - g.r && p[0] <= b.x1 + g.r && p[1] >= b.y0 - g.r && p[1] <= b.y1 + g.r) return true;
        const q = g.line ? g.pts[i + 1] : null;
        if (q && segHitsBox(p[0], p[1], q[0], q[1], {x0: b.x0 - 1, x1: b.x1 + 1, y0: b.y0 - 1, y1: b.y1 + 1})) return true;
      }
      return false;
    });
    const free = b => !hitsData(b) && !placed.some(q => b.x0 < q.x1 && b.x1 > q.x0 && b.y0 < q.y1 && b.y1 > q.y0);
    const fits = b => b.x0 >= L - 1 && b.x1 <= W - R + 1 && b.y0 >= 0 && b.y1 <= H - B;
    function putText(cls, text, cands) {
      const w = textW(text, 11);
      const boxOf = c => { const a = c.anchor === 'end' ? c.x - w : c.x; return {x0: a - 2, x1: a + w + 2, y0: c.y - 11, y1: c.y + 3}; };
      const all = cands.map(c => ({c, b: boxOf(c)}));
      const ok = all.filter(z => fits(z.b));
      const pick = ok.find(z => free(z.b)) || ok[0] || all[0];
      placed.push(pick.b);
      el('text', {class: cls, x: pick.c.x.toFixed(1), y: pick.c.y.toFixed(1), 'text-anchor': pick.c.anchor, style: HALO}, svg).textContent = text;
    }
    marks.forEach(m => {
      const text = m.label === null || m.label === undefined ? '' : String(m.label);
      if (!text) return;
      const px = X(m.x), w = textW(text, 11);
      // 竖线右侧放得下就放右侧，否则画在竖线左侧（text-anchor=end）；两边都放不下时取空间大的一边
      const rightFirst = px + 4 + w + 2 <= W - R + 1 || (px - 4 - w - 2 < L - 1 && W - R - px >= px - L);
      const sides = rightFirst ? [{x: px + 4, anchor: 'start'}, {x: px - 4, anchor: 'end'}] : [{x: px - 4, anchor: 'end'}, {x: px + 4, anchor: 'start'}];
      putText('marker-label', text, [T + 10, T + 23, T + 36, H - B - 5].flatMap(y => sides.map(s => ({...s, y}))));
    });
    const lastPts = geom.map(g => { for (let i = g.pts.length - 1; i >= 0; i--) if (g.pts[i]) return g.pts[i]; return null; }).filter(Boolean);
    thr.forEach(t => {
      const text = t.label === null || t.label === undefined ? '' : String(t.label);
      if (!text) return;
      const py = Y(t.y), align = t.align === 'start' || t.align === 'end' ? t.align : 'auto';
      // auto：某序列末点离阈值线不足 14px 时，标签放到左端
      const first = align === 'auto' ? (lastPts.some(p => Math.abs(p[1] - py) < 14) ? 'start' : 'end') : align;
      const at = side => (side === 'end' ? {x: W - R - 4, anchor: 'end'} : {x: L + 4, anchor: 'start'});
      const sides = align === 'auto' ? [first, first === 'end' ? 'start' : 'end'] : [first];
      putText('threshold-label', text, [py - 5, py + 14].flatMap(y => sides.map(s => ({...at(s), y}))));
    });
    // 末端标签（文字色，旁边短线标识序列）
    if (o.endLabels) {
      const ends = series.map(s => { const sx = xs(s); let i = s.values.length - 1; while (i >= 0 && !(fmt.isNum(s.values[i]) && fmt.isNum(sx[i]))) i--; return i < 0 ? null : {s, y: Y(s.values[i]), x: X(sx[i])}; }).filter(Boolean).sort((a, b) => a.y - b.y);
      for (let i = 1; i < ends.length; i++) if (ends[i].y - ends[i - 1].y < 14) ends[i].y = ends[i - 1].y + 14;
      ends.forEach(e => {
        el('line', {class: 'end-key', x1: W - R + 4, x2: W - R + 12, y1: e.y.toFixed(1), y2: e.y.toFixed(1), stroke: e.s.color, 'stroke-dasharray': e.s.dash || null}, svg);
        el('text', {class: 'end-label', x: W - R + 15, y: (e.y + 4).toFixed(1)}, svg).textContent = e.s.label;
      });
    }
    // 准线层
    const g = el('g', {class: 'cursor', visibility: 'hidden'}, svg);
    el('line', {class: 'cursor-line', x1: 0, x2: 0, y1: T, y2: H - B}, g);
    series.forEach(s => el('circle', {class: 'cursor-dot', r: 4.5, fill: s.color, 'data-k': s.key}, g));
    const hit = el('rect', {class: 'hit', x: L, y: T, width: Math.max(1, W - L - R), height: H - T - B, tabindex: 0,
      'aria-label': (o.caption || '图表') + '：用左右方向键移动读数'}, svg);
    hit.addEventListener('pointerenter', () => { hovering = true; });
    hit.addEventListener('pointermove', e => {
      hovering = true;
      const r = svg.getBoundingClientRect(), px = (e.clientX - r.left) * (W / r.width);
      setIdx(nearestIdx(allX, d1 > d0 ? d0 + ((px - L) / (W - L - R)) * (d1 - d0) : x0), true);
    });
    hit.addEventListener('pointerleave', () => { hovering = false; if (!o.stickyCursor) hideCursor(); else tipEl.hidden = true; });
    hit.addEventListener('keydown', e => {
      const n = allX.length; let i = cursorIdx < 0 ? 0 : cursorIdx;
      if (e.key === 'ArrowRight') i = Math.min(n - 1, i + Math.max(1, Math.round(n / 60)));
      else if (e.key === 'ArrowLeft') i = Math.max(0, i - Math.max(1, Math.round(n / 60)));
      else if (e.key === 'Home') i = 0; else if (e.key === 'End') i = n - 1; else return;
      e.preventDefault(); setIdx(i, true); live.textContent = say;
    });
    hit.addEventListener('focus', () => { hovering = true; if (cursorIdx < 0) setIdx(allX.length - 1, true); else setIdx(cursorIdx, false); live.textContent = say; });
    hit.addEventListener('blur', () => { hovering = false; if (!o.stickyCursor) hideCursor(); else tipEl.hidden = true; });
    if (cursorIdx >= 0) setIdx(cursorIdx, false);
    if (!tableEl.hidden) renderTable();
  }

  function hideCursor() { if (svg) svg.querySelector('.cursor').setAttribute('visibility', 'hidden'); tipEl.hidden = true; }
  function setIdx(i, fromUser) {
    if (i < 0 || !svg) return;
    cursorIdx = i;
    const xv = allX[i], px = X(xv);
    const g = svg.querySelector('.cursor');
    g.setAttribute('visibility', 'visible');
    const ln = g.querySelector('.cursor-line'); ln.setAttribute('x1', px); ln.setAttribute('x2', px);
    const rows = [], words = [];
    series.forEach(s => {
      const j = idxAt(s, xv), v = j < 0 ? null : s.values[j], text = cellText(s, j);
      const dot = g.querySelector(`.cursor-dot[data-k="${CSS.escape(String(s.key))}"]`);
      if (fmt.isNum(v)) { dot.setAttribute('cx', px); dot.setAttribute('cy', Y(v)); dot.setAttribute('visibility', 'visible'); }
      else dot.setAttribute('visibility', 'hidden');
      rows.push(html`<div class="tip-row">${keyMark(s)}<b>${text}</b><span>${s.label}</span></div>`);
      words.push(`${s.label} ${text}`);
    });
    // 准线落在区段（按画出来的范围，至少 6px）内时，读数追加区段说明
    const inBand = [...new Set(bandHits.filter(b => b.label && px >= b.l - 0.5 && px <= b.r + 0.5).map(b => b.label))];
    say = `${tipX(xv)}：${words.join('，')}${inBand.length ? '；' + inBand.join('；') : ''}`;
    tipEl.innerHTML = String(html`<div class="tip-x">${tipX(xv)}</div>${rows}${inBand.map(t => html`<div class="tip-row tip-band"><span>${t}</span></div>`)}${o.tipExtra ? raw(o.tipExtra(xv, i) || '') : ''}`);
    tipEl.hidden = false;
    const bw = box.clientWidth, tw = tipEl.offsetWidth;
    const left = px + 14 + tw > bw ? px - tw - 14 : px + 14;
    tipEl.style.left = Math.max(0, left) + 'px'; tipEl.style.top = '6px';
    if (fromUser && o.onCursor) o.onCursor(xv, i);
  }
  function renderTable() {
    const n = allX.length, step = Math.max(1, Math.ceil(n / 200));
    const idx = []; for (let i = 0; i < n; i += step) idx.push(i);
    if (idx[idx.length - 1] !== n - 1) idx.push(n - 1);
    tableEl.innerHTML = String(html`<div class="tbl-scroll"><table class="tbl num"><thead><tr><th>${o.xTitle || '横坐标'}</th>${series.map(s => html`<th>${s.label}</th>`)}</tr></thead>
      <tbody>${idx.map(i => html`<tr><td>${tableX(allX[i])}</td>${series.map(s => html`<td>${cellText(s, idxAt(s, allX[i]))}</td>`)}</tr>`)}</tbody></table></div>
      ${step > 1 ? html`<p class="note">共 ${n} 个点，表中每 ${step} 个取 1 个。</p>` : ''}`);
  }
  tableBtn.addEventListener('click', () => {
    const on = tableEl.hidden;
    tableEl.hidden = !on; box.hidden = on;
    tableBtn.setAttribute('aria-pressed', String(on));
    tableBtn.innerHTML = String(html`${icon(on ? 'chart' : 'table')}<span>${on ? '图表' : '数据表'}</span>`);
    if (on) renderTable();
  });

  draw();
  if (window.ResizeObserver) {
    let last = box.clientWidth, t = 0;
    ro = new ResizeObserver(() => { const w = box.clientWidth; if (Math.abs(w - last) > 8) { last = w; clearTimeout(t); t = setTimeout(draw, 80); } });
    ro.observe(box);
  }
  return {
    /** 外部同步（例如回放进度）：吸附到最近的横坐标 */
    setCursorX(xv) { if (!allX.length) return; setIdx(nearestIdx(allX, xv), false); if (!hovering) tipEl.hidden = true; },
    hideCursor,
    destroy() { dead = true; if (ro) ro.disconnect(); },
    get el() { return host; },
  };
}

/**
 * 点阵图：每行一个类别，横轴为数值；适合逐种子对比、参数分布。
 * o.rows: [{label, sub?, points: [{v, color, shape?: 'dot'|'ring'|'diamond', tip, label?}], refs?: [{v, label}], range?: [lo, hi]}]
 * o.domain?: [lo, hi]（横轴至少包含这一范围，数据超出时照样包住数据）；o.scale: 'linear'|'log'；o.xFormat；o.xTitle；
 *   横轴范围是首末刻度（见 dotTicks：向外取整到好看的刻度），窄屏也至少有首末两个刻度；
 * o.legend: [{color, label, shape}]；o.caption；o.rowHeight；o.table（默认 true：内置“数据表”切换，false 关闭）。
 * 键盘：整张图只占一个 Tab 焦点；←/→ 在点之间移动，↑/↓ 换到上 / 下一行最近的点，Home/End 到首末，焦点所在的点显示读数。
 * 数据表的“组”列取 point.label，没有时按颜色与形状从图例里找对应的名称。
 */
export function dotPlot(host, o) {
  host.classList.add('chart', 'dotplot');
  const rows = (o.rows || []).filter(Boolean);
  const fmtX = o.xFormat || (v => fmt.n(v));
  const legend = (o.legend || []).filter(Boolean);
  const withTable = o.table !== false;
  const hasData = rows.some(r => (r.points || []).some(p => p && fmt.isNum(p.v)) || (r.refs || []).some(p => p && fmt.isNum(p.v)));
  if (!hasData) { host.innerHTML = String(html`<div class="chart-empty">没有可画的数据</div>`); return {destroy() {}, get el() { return host; }}; }
  const topHTML = legend.length || withTable ? html`<div class="chart-top">${legend.length ? html`<ul class="legend">${legend.map(l => html`<li><i class="mk mk-${l.shape || 'dot'}" style="--c:${l.color}"></i>${l.label}</li>`)}</ul>` : ''}${withTable ? html`<button type="button" class="chart-toggle" aria-pressed="false">${icon('table')}<span>数据表</span></button>` : ''}</div>` : '';
  host.innerHTML = String(html`${topHTML}<div class="chart-box"></div><div class="chart-table" hidden></div>`);
  const box = host.querySelector('.chart-box'), tableEl = host.querySelector('.chart-table'), btn = host.querySelector('.chart-toggle');
  const tipEl = document.createElement('div'); tipEl.className = 'chart-tip'; tipEl.hidden = true; box.appendChild(tipEl);
  let ro = null, dead = false, svg = null, W = 0, items = [], cur = 0;

  function lift(it, on) {
    it.m.classList.toggle('on', on);
    if (it.p.shape === 'ring') it.m.style.strokeWidth = on ? '3px' : '';   // 环的描边是内联样式，悬停时加粗
  }
  function show(k) {
    const it = items[k];
    if (!it || !svg) return;
    items.forEach(z => lift(z, z === it));
    tipEl.textContent = it.text;
    tipEl.hidden = false;
    const sc = (svg.getBoundingClientRect().width / W) || 1, bw = box.clientWidth, tw = tipEl.offsetWidth, th = tipEl.offsetHeight;
    tipEl.style.left = Math.max(0, Math.min(bw - tw, it.x * sc - tw / 2)) + 'px';
    const up = it.cy * sc - th - 12;
    tipEl.style.top = (up >= 0 ? up : it.cy * sc + 16) + 'px';
  }
  function hide() { tipEl.hidden = true; items.forEach(z => lift(z, false)); }
  const focusedIdx = () => items.findIndex(z => z.h === document.activeElement);
  function setCur(k) {
    cur = k;
    items.forEach((z, j) => z.h.setAttribute('tabindex', j === k ? '0' : '-1'));
  }
  function onKey(e) {
    const it = items[cur];
    if (!it) return;
    let k;
    if (e.key === 'ArrowRight') k = Math.min(items.length - 1, cur + 1);
    else if (e.key === 'ArrowLeft') k = Math.max(0, cur - 1);
    else if (e.key === 'Home') k = 0;
    else if (e.key === 'End') k = items.length - 1;
    else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      const rowsWith = [...new Set(items.map(z => z.ri))];             // 有点的行，自上而下
      const to = rowsWith[rowsWith.indexOf(it.ri) + (e.key === 'ArrowDown' ? 1 : -1)];
      k = cur;
      if (to !== undefined) items.forEach((z, j) => { if (z.ri === to && (k === cur || Math.abs(z.x - it.x) < Math.abs(items[k].x - it.x))) k = j; });
    } else return;
    e.preventDefault();
    if (k !== cur) { setCur(k); items[k].h.focus(); }
  }

  function draw() {
    if (dead) return;
    const hadFocus = focusedIdx() >= 0;
    box.querySelectorAll('svg').forEach(n => n.remove());
    tipEl.hidden = true;
    W = Math.max(280, Math.floor(box.clientWidth || 600));
    const labW = Math.min(240, Math.ceil(Math.max(...rows.map(r => Math.max(textW(r.label, 13), r.sub ? textW(r.sub, 11) : 0)), 40)) + 16);
    const rowH = o.rowHeight || 40, T = 6, B = 24 + (o.xTitle ? 16 : 0), H = T + rows.length * rowH + B;
    // 横轴范围：数据、参考线、区间与 o.domain 全部包住
    let lo = Infinity, hi = -Infinity;
    const take = v => { if (fmt.isNum(v)) { if (v < lo) lo = v; if (v > hi) hi = v; } };
    rows.forEach(r => { (r.points || []).forEach(p => take(p && p.v)); (r.refs || []).forEach(p => take(p && p.v)); if (r.range) { take(r.range[0]); take(r.range[1]); } });
    if (o.domain) { take(o.domain[0]); take(o.domain[1]); }
    const log = o.scale === 'log' && lo > 0;
    const f = log ? Math.log10 : (v => v);
    const L = labW, R = 16;
    // 横轴：首末刻度就是坐标范围（向外取整），任何宽度都至少有首末两个刻度
    const ax = dotTicks(lo, hi, {plot: W - L - R, left: L, right: R, log, format: v => String(fmtX(v))});
    const a = f(ax.lo), b = f(ax.hi);
    const X = v => L + ((f(v) - a) / ((b - a) || 1)) * (W - L - R);
    svg = el('svg', {viewBox: `0 0 ${W} ${H}`, width: W, height: H, role: 'img', 'aria-label': o.caption || ''});
    box.insertBefore(svg, tipEl);
    // 刻度标签收进图框；首末两个一定画，中间的与相邻标签挤在一起时省略（dotTicks 已按宽度选好，通常不会发生）
    const tl = ax.ticks.map(v => { const text = String(fmtX(v)), w = textW(text, 11); return {v, text, w, c: Math.max(w / 2, Math.min(W - w / 2, X(v)))}; });
    const last = tl[tl.length - 1];
    let prevR = -Infinity;
    tl.forEach((t, i) => {
      el('line', {class: 'grid', x1: X(t.v).toFixed(1), x2: X(t.v).toFixed(1), y1: T, y2: H - B}, svg);
      const edge = i === 0 || t === last;
      if (!edge && (t.c - t.w / 2 < prevR + 6 || t.c + t.w / 2 > last.c - last.w / 2 - 6)) return;
      el('text', {class: 'tick', x: t.c.toFixed(1), y: H - B + 16, 'text-anchor': 'middle'}, svg).textContent = t.text;
      prevR = t.c + t.w / 2;
    });
    if (o.xTitle) el('text', {class: 'axis-title', x: (L + W - R) / 2, y: H - 3, 'text-anchor': 'middle'}, svg).textContent = o.xTitle;
    const marks = [];
    rows.forEach((r, ri) => {
      const cy = T + ri * rowH + rowH / 2;
      el('line', {class: 'row-rule', x1: L, x2: W - R, y1: cy, y2: cy}, svg);
      const t = el('text', {class: 'row-label', x: 0, y: r.sub ? cy - 2 : cy + 4}, svg); t.textContent = r.label;
      if (r.sub) el('text', {class: 'row-sub', x: 0, y: cy + 12}, svg).textContent = r.sub;
      if (r.range && fmt.isNum(r.range[0]) && fmt.isNum(r.range[1])) el('line', {class: 'range', x1: X(r.range[0]).toFixed(1), x2: X(r.range[1]).toFixed(1), y1: cy, y2: cy}, svg);
      (r.refs || []).forEach(p => {
        if (!p || !fmt.isNum(p.v)) return;
        const m = el('line', {class: 'ref', x1: X(p.v).toFixed(1), x2: X(p.v).toFixed(1), y1: cy - 11, y2: cy + 11}, svg);
        el('title', {}, m).textContent = p.label || '';
      });
      (r.points || []).forEach(p => {
        if (!p || !fmt.isNum(p.v)) return;
        const x = X(p.v);
        let m;
        if (p.shape === 'diamond') m = el('path', {class: 'pt', d: `M${x} ${cy - 6}L${x + 6} ${cy}L${x} ${cy + 6}L${x - 6} ${cy}Z`, fill: p.color}, svg);
        else if (p.shape === 'ring') {
          // 空心环：描边用内联样式，否则 .chart .pt { stroke: var(--panel) } 会把它盖成面板色
          m = el('circle', {class: 'pt ring', cx: x, cy, r: 5}, svg);
          m.style.stroke = p.color;
        } else m = el('circle', {class: 'pt', cx: x, cy, r: 4.5, fill: p.color}, svg);
        marks.push({p, r, ri, x, cy, m, text: p.tip || `${r.label}：${fmtX(p.v)}`});
      });
    });
    // 键盘：按行、行内按数值从小到大排列；只有当前点可被 Tab 聚焦（roving tabindex）
    items = marks.slice().sort((A, Z) => A.ri - Z.ri || A.x - Z.x);
    cur = Math.max(0, Math.min(cur, items.length - 1));
    if (items.length) { svg.setAttribute('role', 'group'); svg.setAttribute('aria-label', `${o.caption || '点图'}：用方向键在数据点之间移动`); }
    items.forEach((it, k) => {
      it.h = el('circle', {class: 'pt-hit', cx: it.x, cy: it.cy, r: 12, tabindex: k === cur ? 0 : -1, role: 'img', 'aria-label': it.text}, svg);
      it.h.addEventListener('pointerenter', () => show(k));
      it.h.addEventListener('pointerleave', () => { const fi = focusedIdx(); if (fi >= 0) show(fi); else hide(); });
      it.h.addEventListener('focus', () => { setCur(k); show(k); });
      it.h.addEventListener('blur', e => { if (!(e.relatedTarget && svg && svg.contains(e.relatedTarget))) hide(); });
      it.h.addEventListener('keydown', onKey);
    });
    if (hadFocus && items[cur]) items[cur].h.focus();
    if (!tableEl.hidden) renderTable();
  }
  function renderTable() {
    const groupOf = p => {
      if (p.label) return String(p.label);
      const m = legend.filter(l => l.color === p.color && (l.shape || 'dot') === (p.shape || 'dot'));
      return m.length === 1 ? m[0].label : '';
    };
    const lines = [];
    rows.forEach(r => {
      (r.points || []).forEach(p => { if (p && fmt.isNum(p.v)) lines.push({r, group: groupOf(p), v: fmtX(p.v), note: p.tip || ''}); });
      (r.refs || []).forEach(p => { if (p && fmt.isNum(p.v)) lines.push({r, group: '参考线', v: fmtX(p.v), note: p.label || ''}); });
      if (r.range && fmt.isNum(r.range[0]) && fmt.isNum(r.range[1])) lines.push({r, group: '区间', v: `${fmtX(r.range[0])} – ${fmtX(r.range[1])}`, note: ''});
    });
    const hasGroup = lines.some(l => l.group), hasNote = lines.some(l => l.note);
    tableEl.innerHTML = String(html`<div class="tbl-scroll"><table class="tbl"><thead><tr><th>类别</th>${hasGroup ? html`<th>组</th>` : ''}<th class="r">${o.xTitle || '数值'}</th>${hasNote ? html`<th>说明</th>` : ''}</tr></thead>
      <tbody>${lines.map(l => html`<tr><td>${l.r.label}${l.r.sub ? html`<br><span class="dim">${l.r.sub}</span>` : ''}</td>${hasGroup ? html`<td>${l.group}</td>` : ''}<td class="r">${l.v}</td>${hasNote ? html`<td>${l.note}</td>` : ''}</tr>`)}</tbody></table></div>`);
  }
  if (btn) btn.addEventListener('click', () => {
    const on = tableEl.hidden;
    tableEl.hidden = !on; box.hidden = on;
    btn.setAttribute('aria-pressed', String(on));
    btn.innerHTML = String(html`${icon(on ? 'chart' : 'table')}<span>${on ? '图表' : '数据表'}</span>`);
    if (on) renderTable();
  });

  draw();
  if (window.ResizeObserver) { let last = box.clientWidth, t = 0; ro = new ResizeObserver(() => { const w = box.clientWidth; if (Math.abs(w - last) > 8) { last = w; clearTimeout(t); t = setTimeout(draw, 80); } }); ro.observe(box); }
  return {destroy() { dead = true; if (ro) ro.disconnect(); }, get el() { return host; }};
}

/** 角度数据（rad）→ 度，保留 null */
export const toDeg = arr => (arr || []).map(v => (fmt.isNum(v) ? v * 180 / Math.PI : null));
export {esc};
