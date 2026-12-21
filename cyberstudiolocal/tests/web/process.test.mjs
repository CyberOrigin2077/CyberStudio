// 科研过程页的纯函数：挑主要指标、找依据、判断区间落在哪一侧、合并步骤、错开重叠。
import test from 'node:test';
import assert from 'node:assert/strict';

globalThis.document ??= {querySelector: () => null, querySelectorAll: () => []};
const {diffText, evidenceOf, here, mainMetric, rows, samples, settings, side, steps} = await import('../../src/cyberstudio/web/js/pages/process.js');

const M = 'control.tip_error_mm_mean';
const cmp = (id, ci95, extra = {}) => ({comparison_id: id, valid: true, interventions: [], undeclared: [], metrics: [
  {metric: 'control.other', a: 1, b: 1, delta: 0}, {metric: M, a: 2, b: 1, delta: -1, n: 10, ...(ci95 ? {ci95} : {})}], ...extra});

test('主要指标：主张里说得最多的；没有主张取对照里第一个有区间的', () => {
  const claim = metric => ({claim: {metric, direction: 'decrease'}});
  assert.equal(mainMetric({memory: [claim('x'), claim(M), claim(M), {claim: null}], comparisons: []}), M);
  assert.equal(mainMetric({memory: [], comparisons: [cmp('a', null), cmp('b', [-2, -1])]}), M);
  assert.equal(mainMetric({memory: [], comparisons: []}), null);
});

test('依据：下结论时引用的对照，带主张那个指标；引用了别处的对照就不猜', () => {
  const d = {comparisons: [cmp('a', [-2, -1]), cmp('b', [-1, 1])]};
  const m = {claim: {metric: M, direction: 'decrease'}, history: [{op: 'create'}, {op: 'status', comparison_id: 'b'}, {op: 'status', comparison_id: '不在这一段'}]};
  assert.deepEqual(evidenceOf(m, d).map(e => [e.c.comparison_id, e.row.metric]), [['b', M]]);
  assert.deepEqual(evidenceOf({...m, history: [{op: 'create'}]}, d), []);
  assert.equal(evidenceOf({...m, claim: {metric: '没有', direction: 'decrease'}}, d)[0].row, null);
});

test('区间落在哪一侧：要整个落在主张的方向才算好，跨过 0 就是不知道', () => {
  assert.equal(side({ci95: [-3, -1]}, 'decrease'), 'good');
  assert.equal(side({ci95: [-3, -1]}, 'increase'), 'bad');
  assert.equal(side({ci95: [-3, 1]}, 'decrease'), 'none');
  assert.equal(side({ci95: [0, 1]}, 'increase'), 'none');
  assert.equal(side({}, 'decrease'), 'none');
});

test('步骤：连着的查看合成一步，动手的各是一步，紧挨着提交的预演不单列；换了代理不合并', () => {
  const c = (tool, agent = 'a') => ({tool, agent, at: 't', ended_at: 't'});
  const s = steps({calls: [c('skill_list'), c('skill_read'), c('run_plan'), c('run_submit'), c('run_wait'), c('run_wait', 'b'), c('run_plan'), c('compare_runs')]});
  assert.deepEqual(s.map(x => x.calls.map(y => y.tool).join('+')), ['skill_list+skill_read', 'run_submit', 'run_wait', 'run_wait', 'run_plan', 'compare_runs']);
});

test('这一段里的记录：别的会话更早登记的那一笔不算', () => {
  const d = {who: 'b', first: '2026-01-01T01:00Z', last: '2026-01-01T02:00Z', memory: [{title: 'm', history: [
    {op: 'create', by: 'a', at: '2026-01-01T00:30Z'}, {op: 'status', by: 'b', at: '2026-01-01T01:30Z'}, {op: 'link', by: 'b', at: '2026-01-01T01:40Z'},
    {op: 'status', by: 'a', at: '2026-01-01T01:50Z'}, {op: 'status', by: 'b', at: '2026-01-01T03:00Z'}]}]};
  assert.deepEqual(here(d).map(p => p.h.at), ['2026-01-01T01:30Z']);
});

test('重叠的错开，不重叠的放同一行', () => {
  assert.deepEqual(rows([[0, 10], [5, 8], [6, 20], [10, 12]]), [0, 1, 2, 0]);
  assert.deepEqual(rows([[0, 10], [10, 20]], 2), [0, 1]);
  assert.deepEqual(rows([]), []);
});

test('写明的配置：列出各节点的，不含空值与对象', () => {
  assert.deepEqual(settings({nodes: [{config: {scaling: 1.2, a: null, b: {}}}, {config: {split: 'dev'}}, {}]}), ['scaling=1.2', 'split=dev']);
});

test('改了什么：换的资产写名字，两个节点换同一只手只说一遍；凭多少样本照协议的说法', () => {
  const robot = {a: 'a-1', b: 'a-2', a_name: 'allegro-right', b_name: 'wuji-hand2-2-right'};
  const c = {interventions: ['retarget.inputs.robot', 'eval.inputs.robot'], diffs: [{path: 'retarget.inputs.robot', ...robot}, {path: 'eval.inputs.robot', ...robot}]};
  assert.equal(diffText(c), '换机器人：allegro-right → wuji-hand2-2-right');
  assert.equal(diffText({interventions: ['r.op', 'r.config.k'], diffs: [{path: 'r.op', a: 'x.y.old@1', b: 'x.y.new@2'}]}), '换算法：old → new；k');
  assert.equal(samples({n: 3, sample: '次捏合'}), '3 次捏合');
  assert.equal(samples({n: 10}), '10 对');
});
