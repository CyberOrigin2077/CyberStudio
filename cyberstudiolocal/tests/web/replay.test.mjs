// 前后对比回放的“跟踪误差随时间”：逐时刻按关节求均方根（度），缺值不补；计分时段只标落在轨迹时间范围内部的端点。
import test from 'node:test';
import assert from 'node:assert/strict';
import {trackingError, scoreMarkers} from '../../src/cyberstudio/web/js/replay.js';

const D = Math.PI / 180;
const group = (t, chans) => ({name: 'seed11_ep0', t, series: Object.entries(chans).flatMap(([ch, {q, r}]) => [
  ...(q ? [{key: 'q_obs', channel: ch, values: q}] : []), ...(r ? [{key: 'reference', channel: ch, values: r}] : [])])});

test('跟踪误差：两个关节的均方根，单位度', () => {
  const g = group([0, 0.01, 0.02], {
    mcp: {q: [3 * D, 0, 1 * D], r: [0, 0, 0]},
    pip: {q: [4 * D, 0, null], r: [0, 2 * D, 0]},
  });
  const e = trackingError(g, ['mcp', 'pip']);
  assert.equal(e.length, 3);
  assert.ok(Math.abs(e[0] - Math.sqrt((9 + 16) / 2)) < 1e-9, '√((3²+4²)/2)');
  assert.ok(Math.abs(e[1] - Math.sqrt((0 + 4) / 2)) < 1e-9, 'MCP 误差 0、PIP 误差 2°');
  assert.ok(Math.abs(e[2] - 1) < 1e-9, 'PIP 缺值时只用 MCP，不当作 0');
});

test('跟踪误差：缺目标或缺读数的关节不参与；全都缺时返回 null', () => {
  const t = [0, 0.01];
  const onlyMcp = group(t, {mcp: {q: [2 * D, 2 * D], r: [0, 0]}, pip: {q: [9 * D, 9 * D]}});
  assert.deepEqual(trackingError(onlyMcp, ['mcp', 'pip']).map(v => Math.round(v * 1e9) / 1e9), [2, 2], 'PIP 没有目标，不参与');
  assert.equal(trackingError(group(t, {pip: {q: [1, 1]}}), ['mcp', 'pip']), null);
  const gap = group(t, {mcp: {q: [null, 1 * D], r: [0, 0]}});
  assert.deepEqual(trackingError(gap, ['mcp']).map(v => (v === null ? null : Math.round(v * 1e9) / 1e9)), [null, 1], '该时刻全缺时为 null');
  assert.equal(trackingError(null), null);
  assert.equal(trackingError({t: [0]}), null, '没有 series');
});

test('计分时段标注：只标轨迹时间范围内部的端点', () => {
  const t = Array.from({length: 401}, (_, i) => i / 100);       // 0 … 4 s
  assert.deepEqual(scoreMarkers([0.5, 4], t), [{x: 0.5, label: '0.5 s 起计分'}], '止点与轨迹末端重合时不画');
  assert.deepEqual(scoreMarkers([0.5, 3], t).map(m => m.x), [0.5, 3]);
  assert.deepEqual(scoreMarkers([0, 4], t), [], '从头计到尾：不标');
  assert.deepEqual(scoreMarkers(null, t), []);
  assert.deepEqual(scoreMarkers([0.5, 4], [0]), [], '轨迹太短');
  assert.deepEqual(scoreMarkers(['0.5', '4'], t).map(m => m.x), [0.5], '字符串数值也认');
});
