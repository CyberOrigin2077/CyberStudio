// 图表刻度规则：纵轴刻度必须完整覆盖数据（否则曲线会画出坐标区）；时间刻度按本地整分钟/整点/整天对齐。
// 点阵图横轴：首末刻度就是坐标范围，任何宽度都至少有首末两个刻度；折线 breaks 只影响画线。
import test from 'node:test';
import assert from 'node:assert/strict';
import {niceTicks, timeTicks, dotTicks, xDomain, seqTicks, linePath} from '../../src/cyberstudio/web/js/charts.js';
import {overParts} from '../../src/cyberstudio/web/js/replay.js';

const CASES = [
  [0, 100], [0, 2.005], [0, 20.24], [4.13, 20.24], [-0.53, 0.31], [-12, -3], [33.0, 34.1],
  [0.00012, 0.00019], [1e6, 3.2e6], [0, 1], [27, 33], [-1, 1],
  [23.3, 62.8], [24.2, 59.8], [16.5, 63.1],          // 前后对比回放里 MCP/PIP 的实际范围（度）
];

test('纵轴刻度：首刻度 ≤ 最小值、末刻度 ≥ 最大值，间隔数不超上限', () => {
  for (const [lo, hi] of CASES) {
    for (const most of [2, 3, 4, 5, 6]) {
      const t = niceTicks(lo, hi, 4, most);
      const eps = (hi - lo) * 1e-9;
      assert.ok(t.ticks[0] <= lo + eps, `${lo}..${hi}：首刻度 ${t.ticks[0]} 高于最小值`);
      assert.ok(t.ticks.at(-1) >= hi - eps, `${lo}..${hi}：末刻度 ${t.ticks.at(-1)} 低于最大值`);
      const k = t.ticks.length - 1;
      assert.ok(k >= 1 && k <= most, `${lo}..${hi}：间隔数 ${k} 超出 1..${most}`);
      for (let i = 1; i < t.ticks.length; i++) assert.ok(t.ticks[i] > t.ticks[i - 1], '刻度必须严格递增');
    }
  }
});

test('时间刻度落在本地整分钟、整点或整天上', () => {
  const span = [['2026-12-06T13:37:20+08:00', '2026-12-06T14:58:10+08:00'], ['2026-12-06T05:36:32+08:00', '2026-12-06T14:58:10+08:00'],
    ['2026-12-01T10:00:00+08:00', '2026-12-07T09:00:00+08:00']];
  for (const [a, b] of span) {
    const t = timeTicks(Date.parse(a), Date.parse(b), 5);
    assert.ok(t.ticks.length >= 2, `${a}..${b} 至少两个刻度`);
    for (const v of t.ticks) {
      const d = new Date(v);
      assert.equal(d.getSeconds(), 0, '刻度落在整分钟');
      if (t.step >= 3600000) assert.equal(d.getMinutes(), 0, '小时级步长落在整点');
    }
  }
});

// Node 里没有 canvas，charts.js 的 textW 按字符估宽（CJK 记 1 个字号宽，其余 0.6 个），这里用同一估算检查标签不重叠
const estW = (s, size = 11) => [...String(s)].reduce((w, c) => w + (c.codePointAt(0) > 0x2e7f ? size : size * 0.6), 0);
/** 按 dotTicks 的映射与收边规则，相邻刻度标签之间的最小间距（px） */
function minLabelGap(t, {plot, left = 0, right = 0, log = false, format}) {
  const f = log ? Math.log10 : (v => v), a = f(t.lo), b = f(t.hi);
  const box = t.ticks.map(v => {
    const w = estW(format(v)), x = left + ((f(v) - a) / (b - a)) * plot;
    const c = Math.max(w / 2, Math.min(left + plot + right - w / 2, x));
    return [c - w / 2, c + w / 2];
  });
  let gap = Infinity;
  for (let i = 1; i < box.length; i++) gap = Math.min(gap, box[i][0] - box[i - 1][1]);
  return gap;
}

test('点阵图横轴（线性）：首末刻度即坐标范围、包住数据，任何宽度至少两个刻度', () => {
  const deg = v => `${v.toFixed(2)}°`;
  // 0.24–2.005 是仿真实验逐回合分布的真实范围：旧做法把 niceTicks 的 [0, 2.5] 过滤成空数组，窄屏没有刻度
  assert.deepEqual(niceTicks(0.24, 2.005, 2).ticks.filter(v => v >= 0.24 && v <= 2.005), [], '旧做法确实会滤空（回归用例的前提）');
  const ranges = [[0.24, 2.005], [0, 2.5], [0, 30.2], [4.13, 20.24], [-0.53, 0.31], [0.17, 1.09], [12, 12], [-3, -1]];
  for (const [lo, hi] of ranges) {
    for (const plot of [24, 60, 120, 222, 330, 600, 1200]) {
      const opt = {plot, left: 90, right: 16, format: deg};
      const t = dotTicks(lo, hi, opt);
      const tag = `${lo}..${hi} @${plot}px`;
      assert.ok(t.ticks.length >= 2, `${tag}：至少首末两个刻度，实际 ${JSON.stringify(t.ticks)}`);
      assert.equal(t.lo, t.ticks[0], `${tag}：坐标起点就是首刻度`);
      assert.equal(t.hi, t.ticks.at(-1), `${tag}：坐标终点就是末刻度`);
      assert.ok(t.lo <= lo && t.hi >= hi, `${tag}：首末刻度 ${t.lo}..${t.hi} 没有包住数据`);
      for (let i = 1; i < t.ticks.length; i++) assert.ok(t.ticks[i] > t.ticks[i - 1], `${tag}：刻度必须严格递增`);
      if (t.ticks.length > 2) {
        const step = t.ticks[1] - t.ticks[0];
        for (let i = 2; i < t.ticks.length; i++) assert.ok(Math.abs(t.ticks[i] - t.ticks[i - 1] - step) < step * 1e-9, `${tag}：等间距`);
      }
      if (plot >= 60) assert.ok(minLabelGap(t, opt) >= 6 - 1e-9, `${tag}：刻度标签互相重叠 ${JSON.stringify(t.ticks)}`);
    }
  }
  // 宽图与旧版同样的刻度（只是不再过滤），窄图只少不多
  assert.deepEqual(dotTicks(0, 2.5, {plot: 600, left: 90, right: 16, format: deg}).ticks, [0, 0.5, 1, 1.5, 2, 2.5]);
  assert.deepEqual(dotTicks(0.24, 2.005, {plot: 222, left: 90, right: 16, format: deg}).ticks, [0, 2.5]);
});

test('点阵图横轴（对数）：1/2/5 × 10^k 外扩取整，窄了先退到整数量级', () => {
  const fmtDeg = v => `${v}°`;
  const is125 = v => { const e = Math.floor(Math.log10(v) + 1e-9), m = +(v / 10 ** e).toPrecision(6); return [1, 2, 5].includes(m); };
  for (const [lo, hi] of [[0.136, 3.05], [0.3, 0.4], [0.2, 0.2], [1e-5, 1e3], [2.5e-4, 0.031]]) {
    for (const plot of [60, 120, 220, 600, 1400]) {
      const opt = {plot, left: 120, right: 16, log: true, format: fmtDeg};
      const t = dotTicks(lo, hi, opt), tag = `log ${lo}..${hi} @${plot}px`;
      assert.ok(t.ticks.length >= 2, `${tag}：至少两个刻度`);
      assert.ok(t.lo <= lo * (1 + 1e-9) && t.hi >= hi * (1 - 1e-9), `${tag}：首末刻度 ${t.lo}..${t.hi} 没有包住数据`);
      assert.ok(t.ticks.every(is125), `${tag}：刻度应为 1/2/5 × 10^k：${JSON.stringify(t.ticks)}`);
      for (let i = 1; i < t.ticks.length; i++) assert.ok(t.ticks[i] > t.ticks[i - 1], `${tag}：刻度必须严格递增`);
    }
  }
  assert.deepEqual(dotTicks(0.136, 3.05, {plot: 600, left: 120, right: 16, log: true, format: fmtDeg}).ticks, [0.1, 0.2, 0.5, 1, 2, 5]);
  assert.deepEqual(dotTicks(0.136, 3.05, {plot: 60, left: 120, right: 16, log: true, format: fmtDeg}).ticks, [0.1, 1, 10]);
  // 数据有非正值时按线性轴处理
  assert.equal(dotTicks(0, 3, {plot: 600, log: true}).lo, 0);
});

test('折线 breaks：在这些下标处抬笔，缺值同样断开；不改动数据', () => {
  const id = v => v;
  const ys = [1, 2, 3, 4], xs = [0, 1, 2, 3];
  const plain = linePath(xs, ys, id, id);
  assert.equal(plain.d, 'M0.0 1.0L1.0 2.0L2.0 3.0L3.0 4.0');
  const br = linePath(xs, ys, id, id, [2]);
  assert.equal(br.d, 'M0.0 1.0L1.0 2.0M2.0 3.0L3.0 4.0', '第 2 个点重新起笔，与第 1 个点不相连');
  assert.deepEqual(br.pts, [[0, 1], [1, 2], null, [2, 3], [3, 4]], '断开处插入 null，图内文字避让时不把这一段当作线');
  assert.deepEqual(ys, [1, 2, 3, 4], '数据（读数与数据表用的值）不变');
  // 首个下标、越界、非整数下标不起作用；字符串下标按数字处理
  assert.equal(linePath(xs, ys, id, id, [0, 9, 1.5]).d, plain.d);
  assert.equal(linePath(xs, ys, id, id, ['3']).d, 'M0.0 1.0L1.0 2.0L2.0 3.0M3.0 4.0');
  // 缺值断线（性能演进页原先的做法：同一横坐标后补一个空值）照旧
  assert.equal(linePath([0, 1, 1, 2], [5, 6, null, 7], id, id).d, 'M0.0 5.0L1.0 6.0M2.0 7.0');
  // 断点与缺值相邻时只插一个 null
  assert.deepEqual(linePath(xs, [1, null, 3, 4], id, id, [2]).pts, [[0, 1], null, [2, 3], [3, 4]]);
  // 映射函数照常使用
  assert.equal(linePath([0, 1], [0, 1], x => 10 + x * 100, y => 200 - y * 100, [1]).d, 'M10.0 200.0M110.0 100.0');
});

test('类别轴：两端各留半个类别宽；刻度按标签实际宽度抽稀', () => {
  assert.deepEqual(xDomain([0, 1, 2], 'seq'), [-0.5, 2.5]);
  assert.deepEqual(xDomain([4], 'seq'), [3.5, 4.5], '只有一个类别时居中');
  assert.deepEqual(xDomain([0, 1, 2], 'num'), [0, 2], '数值轴不留白');
  assert.deepEqual(xDomain([1e12, 2e12], 'time'), [1e12, 2e12]);
  const lab = i => `第 ${i + 1} 轮`, xs = [...Array(10).keys()];
  const mapX = (W, L = 40, R = 12) => { const [d0, d1] = xDomain(xs, 'seq'); return v => L + ((v - d0) / (d1 - d0)) * (W - L - R); };
  assert.deepEqual(seqTicks([0, 1, 2], lab, v => 40 + (v + 0.5) * 100, 400), [0, 1, 2], '放得下时每个类别都标');
  for (const W of [260, 330, 600, 1200]) {
    const X = mapX(W), t = seqTicks(xs, lab, X, W);
    assert.equal(t[0], 0, `${W}px：从第一个类别开始`);
    const k = t.length > 1 ? t[1] - t[0] : xs.length;
    assert.ok(t.every((v, i) => v === i * k), `${W}px：等步长抽稀 ${JSON.stringify(t)}`);
    for (let i = 1; i < t.length; i++) {
      const a = X(t[i - 1]) + estW(lab(t[i - 1])) / 2, b = X(t[i]) - estW(lab(t[i])) / 2;
      assert.ok(b - a >= 6 - 1e-9, `${W}px：标签 ${lab(t[i - 1])} 与 ${lab(t[i])} 重叠`);
    }
    if (k > 1) {                                                         // 步长再小一档就会重叠
      const tighter = xs.filter((_, i) => i % (k - 1) === 0);
      const clash = tighter.some((v, i) => i > 0 && X(v) - estW(lab(v)) / 2 < X(tighter[i - 1]) + estW(lab(tighter[i - 1])) / 2 + 6);
      assert.ok(clash, `${W}px：步长 ${k} 不是最小的可行步长`);
    }
  }
});

test('回合未通过时按任务阈值写出超出多少', () => {
  const thr = [{metric: 'rmse_rad', op: '<', unit: 'rad', value: 0.035}, {metric: 'lag_ms', op: '<', unit: 'ms', value: 20.0},
    {metric: 'max_err_rad', op: '<', unit: 'rad', value: 0.12}, {metric: 'limit_violations', op: '==', unit: 'count', value: 0}];
  const ep = (reason, metrics) => ({result: 'failure', terminal_reason: reason, metrics});
  assert.deepEqual(overParts(ep('lag_exceeded', {lag_ms: 22.077554458999973}), thr), ['滞后 22.1 ms', '超过 20 ms 阈值']);
  assert.deepEqual(overParts(ep('lag_exceeded', {lag_ms: 20.04}), thr), ['滞后 20.04 ms', '超过 20 ms 阈值'], '一位小数看起来与阈值相同时多给一位');
  assert.deepEqual(overParts(ep('tracking_rmse_exceeded', {rmse_rad: 0.04}), thr), ['跟踪误差 2.29°', '超过 2.0° 阈值']);
  assert.deepEqual(overParts(ep('joint_limit_violation', {limit_violations: 2}), thr), ['关节越界 2 次', '允许 0 次']);
  assert.equal(overParts(ep('lag_exceeded', {lag_ms: 22.1}), undefined), null, '没有阈值时退回判定原因');
  assert.equal(overParts(ep('lag_exceeded', {}), thr), null, '没有读数时退回判定原因');
  assert.equal(overParts(ep('contact_lost', {}), thr), null, '没有对应指标的判定原因');
  assert.equal(overParts(ep('lag_exceeded', {lag_ms: 22.1}), [{metric: 'lag_ms', unit: 's', value: 0.02}]), null, '单位对不上时不写');
  // 全称与只给读数（运行详情的悬停与读屏）
  assert.deepEqual(overParts(ep('lag_exceeded', {lag_ms: 22.08}), thr, {long: true}), ['响应滞后 22.1 ms', '超过 20 ms 阈值']);
  assert.deepEqual(overParts(ep('lag_exceeded', {lag_ms: 22.08}), undefined, {long: true, bare: true}), ['响应滞后 22.1 ms']);
  assert.deepEqual(overParts(ep('max_error_exceeded', {max_err_rad: 0.2}), [], {bare: true}), ['最大误差 11.46°']);
  assert.deepEqual(overParts(ep('joint_limit_violation', {limit_violations: 3}), null, {bare: true}), ['关节越界 3 次']);
  assert.equal(overParts(ep('lag_exceeded', {}), thr, {bare: true}), null, '没有读数时仍为 null');
  assert.deepEqual(overParts(ep('lag_exceeded', {lag_ms: 20 + 1e-15}), thr), ['滞后 20.00 ms', '等于 20 ms 阈值'], '浮点误差内算相等');
});
