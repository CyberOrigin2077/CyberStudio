// 面板基础层的格式化与文案规则（Node 内置测试运行器；由 tests/unit/test_web.py 调用）
import test from 'node:test';
import assert from 'node:assert/strict';
import {fmt, delta, html, raw, esc, fmtMetric, metricInfo, thresholdText, blockedText, evidence, chip, protocol, runStatus,
  openDrawer, PROTOCOL, OWNER, SPLIT, MEMORY_KIND, RUN_STATUS, PRINCIPAL, SUBJECT, EVIDENCE_HELP, DOMAIN_HELP, METRICS, NODE_STATE,
  stepState, stepName, STEP_NAME, OP_NAME, ownerText, plainText, runTitle, thresholdValue, THRESHOLD_OP, closeDrawer,
  staleReason, staleMarks, evidenceMark, markChip} from '../../src/cyberstudio/web/js/core.js';

test('弧度按精确换算显示为度，空值不补数', () => {
  assert.equal(fmt.deg(0.0483), '2.77°');
  assert.equal(fmt.deg(Math.PI), '180.00°');
  assert.equal(fmt.deg(null), '—');
  assert.equal(fmt.deg(undefined), '—');
  assert.equal(fmt.deg(NaN), '—');
});

test('相对变化与方向词：越小越好的指标下降才算变好', () => {
  assert.match(String(delta(0.0142, 0.0051, -1)), /delta-good">降低 64%/);
  assert.match(String(delta(0.0051, 0.0142, -1)), /delta-bad">提高 178%/);
  assert.match(String(delta(0.4, 1.0, 1)), /delta-good">提高 150%/);
  assert.match(String(delta(null, 1, -1)), /delta-none/);
  assert.equal(fmt.change(0, 1), null, '基线为 0 时不计算相对变化');
});

test('百分比、分数、负号与有效数字', () => {
  assert.equal(fmt.pct(0.4), '40%');
  assert.equal(fmt.frac(6, 15), '6/15');
  assert.equal(fmt.frac(null, 15), '—');
  assert.equal(fmt.signedPct(-0.64), '−64%');
  assert.equal(fmt.n(-0.00641), '−0.00641');
  assert.equal(fmt.n(20.243), '20.24');
  // 去尾零只作用于小数部分：1 位有效数字时 9.73 → 10、29.6 → 30（曾被错误地显示成 1、3）
  assert.equal(fmt.n(9.73, 1), '10');
  assert.equal(fmt.n(29.6, 1), '30');
  assert.equal(fmt.n(19.96, 2), '20');
  assert.equal(fmt.n(2.50, 3), '2.5');
});

test('指标人话标签与单位', () => {
  assert.equal(metricInfo('eval_fit/control.success_rate').label, '任务通过率');
  assert.equal(metricInfo('model.holdout_rmse_rad').label, '模型预测误差（留出探测）', '模型检验与控制器层面的“未见参考轨迹”不能同名');
  assert.equal(fmtMetric('control.mean_lag_ms', 4.1318), '4.1 ms');
  assert.equal(fmtMetric('model.holdout_rmse_rad', 0.003), '0.17°');
  assert.equal(fmtMetric('control.success_rate', null), '未评测');
  assert.equal(thresholdText({metric: 'lag_ms', op: '<', value: 20, unit: 'ms'}), '响应滞后 < 20 ms');
  assert.equal(blockedText({blocked_by: ['多指灵巧手模型（CyberHand URDF 预计 12/10）']}), '等待多指手模型接入');
});

test('模板插值一律转义，raw 只放行自己生成的标记', () => {
  const evil = '<img src=x onerror=alert(1)>';
  assert.equal(String(html`<b>${evil}</b>`), '<b>&lt;img src=x onerror=alert(1)&gt;</b>');
  assert.equal(String(html`${[evil, raw('<i></i>')]}`), esc(evil) + '<i></i>');
  assert.ok(!String(evidence('sim+fixture', true)).includes('<script'));
  assert.match(String(evidence('sim', true)), /仿真.*上游含合成数据/s);
});

test('词典补齐：研究记录“流程”、物体泛化划分、尝试中断、负责团队', () => {
  assert.equal(MEMORY_KIND.procedure, '流程');
  assert.equal(SPLIT.object_generalization, '物体泛化');
  assert.equal(RUN_STATUS.interrupted, '中断');
  assert.match(String(runStatus('interrupted')), /chip-bad".*<span>中断<\/span>/s);
  assert.match(String(runStatus('lost')), /chip-bad".*<span>失联<\/span>/s);
  assert.match(String(runStatus('cancelling')), /chip-warn".*<span>还没确认停下<\/span>/s);
  assert.deepEqual(['lost', 'unknown', 'cancelling'].map(s => [stepState({state: s}).kind, stepState({state: s}).text]),
    [['bad', '失联'], ['bad', '状态未知'], ['warn', '还没确认停下']], '步骤的状态标记与尝试的一致');
  assert.deepEqual(OWNER, {platform: '平台组', bench: '评测组', data: '数据与触觉团队', retarget: '重定向团队', mimic: '跟踪控制团队'});
});

test('固定有效数字：保留末尾 0，负号用 U+2212，大数不用科学计数，空值不补数', () => {
  assert.equal(fmt.sig(0.0483), '0.04830');
  assert.equal(fmt.sig(-0.00641), '−0.006410');
  assert.equal(fmt.sig(2.5, 3), '2.50');
  assert.equal(fmt.sig(1234.5), '1235');
  assert.equal(fmt.sig(15), '15', '整数原样');
  assert.equal(fmt.sig(-3), '−3');
  assert.equal(fmt.sig(-0), '0');
  assert.equal(fmt.sig(9999.6), '10,000', '进位到 10⁴ 时不出现 1.000e+4');
  assert.equal(fmt.sig(123456.7), '123,457');
  assert.equal(fmt.sig(-1.2e-7), '−1.200e−7');
  for (const v of [null, undefined, NaN, Infinity, '0.5']) assert.equal(fmt.sig(v), '—');
});

test('协议状态短版：表格里只写“草案 / 已冻结”，完整说法在悬停提示；完整版不变', () => {
  const d = String(protocol('draft', {short: true})), f = String(protocol('frozen', {short: true}));
  assert.match(d, /chip-warn" title="评测标准待确认（草案）：结果仅供开发参考，不算验收成绩">.*<span>草案<\/span>/s);
  assert.match(f, /chip-ok" title="评测标准已冻结">.*<span>已冻结<\/span>/s);
  assert.match(String(protocol(undefined, {short: true})), /class="dim"[^>]*>—</, '没有状态时不写成草案');
  assert.match(String(protocol('draft')), new RegExp(`<span>${PROTOCOL.draft}</span>`));
  assert.match(String(protocol('draft')), /title="评测标准尚未冻结：结果仅供开发参考，不算验收成绩"/, '完整版悬停不再写“协议”');
  assert.ok(!/协议/.test(String(protocol('draft'))) && !/协议/.test(String(protocol(undefined))));
  assert.match(String(protocol('frozen')), new RegExp(`chip-ok.*<span>${PROTOCOL.frozen}</span>`, 's'));
  assert.match(String(chip('warn', '等待 URDF', '', {wrap: true})), /class="chip chip-warn wrap"/);
  assert.match(String(chip('warn', '等待 URDF')), /class="chip chip-warn"/);
});

test('接触类任务的草案阈值说人话（取自 T1–T3 的协议）', () => {
  const t = (metric, op, value, unit) => thresholdText({metric, op, value, unit});
  assert.equal(t('hold_s', '>=', 2, 's'), '保持时长 ≥ 2 s');
  assert.equal(t('slip_mm', '<', 5, 'mm'), '滑移距离 < 5 mm');
  assert.equal(t('drop', '==', 0, 'bool'), '不掉落');
  assert.equal(t('drop', '<=', 1, 'bool'), '掉落 ≤ 1');
  assert.equal(t('final_pos_err_mm', '<', 10, 'mm'), '末态位置误差 < 10 mm');
  assert.equal(t('rotation_deg', '>=', 170, 'deg'), '转角 ≥ 170°');
  assert.equal(t('off_axis_deg', '<', 10, 'deg'), '轴外偏差 < 10°');
  assert.equal(t('rmse_rad', '<', 0.035, 'rad'), '跟踪误差 < 2.0°');
  assert.equal(t('limit_violations', '==', 0, 'count'), '关节越界次数 = 0');
  assert.equal(t('grip_force', '<', 3.5, 'N'), 'grip_force < 3.5 N', '未收录的指标保持原样');
  assert.equal(t('drop', '==', null, 'bool'), '掉落 = —', '没有数值时不当成 0');
  assert.equal(t('hold_s', '>=', null, 's'), '保持时长 ≥ —');
});

/** 最小 DOM 替身：只实现 openDrawer 用到的查询、innerHTML、焦点与事件 */
function fakeDom() {
  const keydown = new Set();
  const doc = {activeElement: null, querySelector: s => (s === '#drawerRoot' ? root : null),
    addEventListener(t, f) { if (t === 'keydown') keydown.add(f); },
    removeEventListener(t, f) { if (t === 'keydown') keydown.delete(f); },
    press(key) { [...keydown].forEach(f => f({key})); }};
  const el = (role, close = false) => ({role, close, on: true, listeners: [], html: '',
    get isConnected() { return this.on; }, set innerHTML(v) { this.html = String(v); }, get innerHTML() { return this.html; },
    focus() { doc.activeElement = this; }, addEventListener(t, f) { if (t === 'click') this.listeners.push(f); },
    click() { this.listeners.forEach(f => f({target: this})); }});
  const root = {kids: [], html: '',
    set innerHTML(v) {
      this.kids.forEach(k => { k.on = false; });
      this.html = String(v);
      this.kids = this.html ? [el('scrim', true), el('closeBtn', true), el('body')] : [];
    },
    get innerHTML() { return this.html; },
    querySelector(s) { return this.kids.find(k => (s === '.drawer-body' ? k.role === 'body' : s === '.drawer [data-close]' && k.role === 'closeBtn')) || null; },
    querySelectorAll(s) { return s === '[data-close]' ? this.kids.filter(k => k.close) : []; },
    contains(x) { return this.kids.includes(x); }};
  doc.body = el('page-body');
  doc.activeElement = doc.body;
  const cls = new Set();
  doc.documentElement = {classList: {add: c => cls.add(c), remove: c => cls.delete(c), contains: c => cls.has(c)}};
  const hash = new Set();
  const win = {addEventListener(t, f) { if (t === 'hashchange') hash.add(f); }, removeEventListener(t, f) { if (t === 'hashchange') hash.delete(f); },
    navigate() { [...hash].forEach(f => f({})); }};
  return {doc, root, el, keydown, win, hash, cls};
}

test('抽屉只保留一个：替换时移除旧的 Esc 监听，旧句柄关不掉新抽屉，关闭后焦点回到最初的触发元素', () => {
  const {doc, root, el, keydown, win, hash, cls} = fakeDom();
  globalThis.document = doc;
  const hadWindow = 'window' in globalThis, oldWindow = globalThis.window;
  globalThis.window = win;
  try {
    const trigger = el('trigger');
    trigger.focus();
    const a = openDrawer('抽屉 A', html`<p>a</p>`);
    assert.equal(keydown.size, 1);
    assert.equal(a.body.innerHTML, '<p>a</p>');
    assert.equal(doc.activeElement.role, 'closeBtn', '打开后焦点在关闭按钮');
    const b = openDrawer('抽屉 B', html`<p>b</p>`);       // 焦点还在抽屉 A 里时直接打开 B
    assert.equal(keydown.size, 1, '旧抽屉的 Esc 监听已移除');
    assert.ok(!a.body.isConnected && b.body.isConnected);
    a.close();
    assert.ok(b.body.isConnected && /抽屉 B/.test(root.innerHTML), '被替换的旧句柄 close() 不生效');
    doc.press('Escape');
    assert.equal(root.innerHTML, '');
    assert.equal(keydown.size, 0);
    assert.equal(doc.activeElement, trigger, '焦点回到打开第一个抽屉之前的元素');
    b.close();
    assert.equal(doc.activeElement, trigger, '重复关闭没有副作用');

    const other = el('other');
    other.focus();
    const c = openDrawer('抽屉 C', '');
    assert.equal(keydown.size, 1);
    root.querySelectorAll('[data-close]')[0].click();     // 点遮罩关闭
    assert.ok(!c.body.isConnected);
    assert.equal(keydown.size, 0);
    assert.equal(doc.activeElement, other);

    // 路由变化（后退、切换工作区）时关闭，并撤掉背景的“抽屉打开”状态与路由监听
    const d = openDrawer('抽屉 D', '');
    assert.equal(hash.size, 1);
    assert.ok(cls.has('drawer-open'));
    win.navigate();
    assert.ok(!d.body.isConnected, '切换路由后抽屉已关闭');
    assert.equal(hash.size, 0);
    assert.equal(keydown.size, 0);
    assert.ok(!cls.has('drawer-open'));

    // closeDrawer：路由开始前由 app.js 调用；关闭当前抽屉、撤掉监听、焦点回到触发元素；没有抽屉时什么也不做
    const t2 = el('t2');
    t2.focus();
    const e = openDrawer('抽屉 E', '');
    assert.equal(keydown.size, 1);
    closeDrawer();
    assert.ok(!e.body.isConnected && root.innerHTML === '');
    assert.equal(keydown.size, 0);
    assert.equal(hash.size, 0);
    assert.ok(!cls.has('drawer-open'));
    assert.equal(doc.activeElement, t2);
    closeDrawer();
    assert.equal(doc.activeElement, t2, '没有抽屉时无副作用');
  } finally {
    delete globalThis.document;
    if (hadWindow) globalThis.window = oldWindow; else delete globalThis.window;
  }
});

/* ---------------------------------------------------------------- 评审后统一口径（brief2）：共享词典、步骤名与状态、登记原文转人话 */

test('发起方：科研会话写成“科研会话「会话名」”', () => {
  assert.equal(PRINCIPAL('researcher@e15-lowbudget'), '科研会话「e15-lowbudget」');
  assert.equal(PRINCIPAL('researcher@'), '科研会话', '没有会话名时不出现空引号');
  assert.equal(PRINCIPAL('platform'), '平台组');
  assert.equal(PRINCIPAL('auditor@x'), '独立评测');
  assert.equal(PRINCIPAL(''), '—');
});

test('多指手模型、公开模型、硬件替身与评测标准的统一叫法', () => {
  assert.equal(blockedText({blocked_by: ['多指灵巧手模型（CyberHand URDF 预计 12/10，或参考灵巧手）', 'Mimic 通用参考追踪控制器']}), '等待多指手模型接入');
  assert.equal(blockedText({blocked_by: ['Mimic 通用参考追踪控制器']}), '等待控制器接入');
  assert.equal(blockedText({blocked_by: ['物体位姿与接触观测']}), '等待观测接入');
  assert.equal(blockedText({blocked_by: []}), '');
  assert.equal(SUBJECT.public, '公开多指绳驱手模型');
  assert.equal(EVIDENCE_HELP.mock, '硬件替身：只验证通信协议，不涉及真机，不产生任务通过率');
  assert.equal(DOMAIN_HELP.mock, '模拟硬件通信协议，验证握手、单位、超时与日志；不涉及真机，不产生任务通过率');
  assert.match(String(evidence('sim+mock')), /title="硬件替身：只验证通信协议，不涉及真机，不产生任务通过率">硬件替身</);
  for (const s of [EVIDENCE_HELP.mock, DOMAIN_HELP.mock]) assert.ok(!/成功率/.test(s), '任务判定只说“通过率”');
});

test('合成血缘标记：写“上游含合成数据”，悬停说明不变；证据本身已含合成数据时不再重复挂', () => {
  const lin = String(evidence('sim', true));
  assert.match(lin, /<span class="ev ev-lineage" title="这条结果的上游用到了合成数据，不能作为研究结论">上游含合成数据<\/span>/);
  for (const k of ['sim+fixture', 'fixture']) {
    const s = String(evidence(k, true));
    assert.ok(!/ev-lineage/.test(s), `${k}：已标“合成数据”，不另挂血缘`);
    assert.match(s, /ev-fixture[^>]*>合成数据</);
  }
  assert.ok(!/ev-lineage/.test(String(evidence('sim', false))));
  assert.ok(!/ev-lineage/.test(String(evidence('sim'))));
  assert.match(String(evidence('', true)), /证据未登记.*上游含合成数据/s, '没有证据类型时血缘照挂');
  assert.ok(!/使用了合成测试数据/.test(lin));
});

test('指标标签与说明：通信演练、技能库、跟踪误差、误差降幅', () => {
  assert.equal(METRICS['mock.interface_ok'].label, '通信演练全部检查通过（硬件替身）');
  assert.equal(metricInfo('mock/mock.interface_ok').label, '通信演练全部检查通过（硬件替身）');
  assert.equal(METRICS['skill.registered'].label, '已写入技能库');
  assert.equal(METRICS['control.mean_rmse_rad'].help, 'MCP 与 PIP 关节角与参考轨迹之差的均方根（计分时段内，各回合平均）');
  assert.equal(METRICS['model.holdout_improvement'].label, '相对校准前模型的误差降幅');
  assert.equal(fmtMetric('model.holdout_improvement', 0.936), '94%');
  assert.equal(fmtMetric('skill.registered', true), '是');
});

test('步骤状态：正常步骤“已完成”（中性），占位实现 / 合成数据的步骤“已跑通（…）”（琥珀）', () => {
  assert.equal(NODE_STATE.succeeded, '已完成');
  const st = n => { const s = stepState(n); return [s.kind, s.text]; };
  assert.deepEqual(st({state: 'succeeded', algorithm_id: 'mock.retarget'}), ['warn', '已跑通（占位实现）']);
  assert.deepEqual(st({state: 'succeeded', op: 'mock.mimic.train@0.1.0'}), ['warn', '已跑通（占位实现）'], '开发者区的节点只有 op 引用');
  assert.deepEqual(st({state: 'succeeded', algorithm_id: 'fixture.human_episode'}), ['warn', '已跑通（合成数据）']);
  assert.deepEqual(st({state: 'succeeded', op: 'fixture.human_episode@0.1.0'}), ['warn', '已跑通（合成数据）']);
  assert.deepEqual(st({state: 'succeeded', op: 'builtin.mock.rehearsal@1.0.0'}), ['done', '已完成'], '按命名空间判断：平台的硬件通信演练不是占位实现');
  assert.deepEqual(st({state: 'succeeded', algorithm_id: 'builtin.sysid.fit'}), ['done', '已完成']);
  assert.deepEqual(st({state: 'succeeded', op: 'research.my_fit@0.2.0'}), ['done', '已完成']);
  assert.deepEqual(st({state: 'cache_hit', op: 'builtin.bench.evaluate@1.0.0'}), ['done', '复用已有结果']);
  assert.deepEqual(st({state: 'failed', algorithm_id: 'builtin.sysid.fit'}), ['bad', '失败']);
  assert.deepEqual(st({state: 'running', algorithm_id: 'mock.retarget'}), ['live', '运行中'], '占位步骤没跑完时照常显示进度状态');
  assert.deepEqual(st({state: 'pending'}), ['off', '未执行']);
  assert.deepEqual(st({state: 'skipped'}), ['off', '跳过']);
  assert.deepEqual(st({state: 'cancelled'}), ['off', '已取消']);
  assert.deepEqual(st({state: 'pinned', op: 'builtin.sysid.fit@1.0.0'}), ['neutral', '固定输入（沿用基线输出）']);
  assert.deepEqual(st({state: 'resumed', op: 'builtin.sysid.fit@1.0.0'}), ['done', '已完成（中断后恢复）']);
  // 复用 / 恢复得到的占位产物仍是占位产物：主标记照写“已跑通（占位实现）”，reused 告诉页面另加“复用已有结果”
  const c = stepState({state: 'cache_hit', algorithm_id: 'mock.retarget'});
  assert.deepEqual([c.kind, c.text, c.reused], ['warn', '已跑通（占位实现）', 'cache']);
  assert.match(c.help, /复用了之前运行的输出/);
  assert.equal(stepState({state: 'resumed', op: 'fixture.human_episode@0.1.0'}).reused, 'resume');
  assert.equal(stepState({state: 'succeeded', op: 'builtin.sysid.fit@1.0.0'}).reused, '');
  assert.deepEqual(st({state: 'weird'}), ['neutral', 'weird'], '未收录的状态原样显示');
  assert.deepEqual(st({state: 'constructor'}), ['neutral', 'constructor'], '不会取到对象原型上的键');
  assert.deepEqual(st(null), ['neutral', '—']);
  // A 线代表运行的 9 步（取自 /api/pipeline-view）：4 步是占位实现或合成数据
  const A = [['episode', 'fixture.human_episode'], ['interaction', 'mock.interaction'], ['reference', 'mock.retarget'],
    ['replay', 'builtin.reference.replay'], ['train', 'mock.mimic.train'], ['execute', 'builtin.policy.execute'],
    ['score', 'builtin.bench.score'], ['register', 'builtin.skill.register'], ['evaluate', 'builtin.bench.evaluate']];
  const kinds = A.map(([id, a]) => stepState({id, algorithm_id: a, state: 'succeeded'}).kind);
  assert.deepEqual(kinds, ['warn', 'warn', 'warn', 'done', 'warn', 'done', 'done', 'done', 'done']);
  // 直接交给 chip：颜色类、文字与悬停说明
  const s = stepState({state: 'succeeded', algorithm_id: 'mock.retarget'});
  assert.match(String(chip(s.kind, s.text, s.help)), /class="chip chip-warn" title="占位实现：[^"]+">.*<span>已跑通（占位实现）<\/span>/s);
  const d = stepState({state: 'succeeded', algorithm_id: 'builtin.sysid.fit'});
  assert.match(String(chip(d.kind, d.text, d.help)), /class="chip chip-done"/, '过程完成不用亮绿');
});

test('步骤人话名：单一来源，先按步骤键再按算法，口径是“留出探测”；未收录返回 null', () => {
  assert.equal(stepName({id: 'holdout', algorithm_id: 'builtin.sysid.holdout'}), '模型检验（留出探测）');
  assert.equal(stepName({id: 'holdout_probes', op: 'builtin.probe.design@1.0.0'}), '设计留出探测动作', '同一算法在不同位置按步骤键命名');
  assert.equal(stepName({id: 'probes', op: 'builtin.probe.design@1.0.0'}), '设计探测动作');
  assert.equal(stepName({id: 'holdout_obs', algorithm_id: 'builtin.target.probe'}), '测量留出探测动作');
  assert.equal(stepName({id: 'eval_fit', algorithm_id: 'builtin.bench.evaluate'}), '校准后控制器评测');
  assert.equal(stepName({id: 'evaluate', algorithm_id: 'builtin.bench.evaluate'}), '多种子评测');
  assert.equal(stepName({id: 'mock', op: 'builtin.mock.rehearsal@1.0.0'}), '硬件通信演练');
  assert.equal(stepName({op: 'mock.retarget@0.1.0'}), '动作重定向', '只有 op 引用也能命名');
  assert.equal(stepName({id: 'arm_fit', op: 'research.my_fit@0.2.0'}), null, '未收录时由页面显示原始键');
  assert.equal(stepName({}), null);
  assert.equal(stepName(null), null);
  assert.equal(stepName({id: 'constructor'}), null, '不会取到对象原型上的键');
  assert.equal(stepName({id: 'ctrl_fit'}, {breaks: true}), '整定控制器|（校准后模型）', '窄卡片可用“|”断行');
  assert.equal(stepName({algorithm_id: 'builtin.sysid.holdout'}, {breaks: true}), '模型检验|（留出探测）');
  // 两条管线代表运行的全部步骤（取自 /api/pipeline-view）都有人话名
  const B = [['probes', 'builtin.probe.design'], ['source_obs', 'builtin.target.probe'], ['hidden_obs', 'builtin.target.probe'],
    ['compare', 'builtin.sysid.compare'], ['fit', 'builtin.sysid.fit'], ['holdout_probes', 'builtin.probe.design'],
    ['holdout_obs', 'builtin.target.probe'], ['holdout', 'builtin.sysid.holdout'], ['ctrl_nominal', 'builtin.controller.tune'],
    ['ctrl_fit', 'builtin.controller.tune'], ['eval_nominal', 'builtin.bench.evaluate'], ['eval_fit', 'builtin.bench.evaluate'],
    ['freeze', 'builtin.candidate.freeze'], ['mock', 'builtin.mock.rehearsal']];
  const names = B.map(([id, a]) => stepName({id, algorithm_id: a}));
  assert.ok(names.every(Boolean));
  assert.equal(new Set(names).size, names.length, 'B 线每一步的名字互不相同');
  const all = [...Object.values(STEP_NAME), ...Object.values(OP_NAME)];
  assert.ok(all.every(n => !n.includes('|')), '导出的词典不带断行标记');
  assert.ok(all.every(n => !/新动作|留出验证|留出动作/.test(n)), '不用“新动作”等旧说法');
  assert.ok(['holdout_probes', 'holdout_obs'].every(k => STEP_NAME[k].includes('留出探测')) && OP_NAME['builtin.sysid.holdout'].includes('留出探测'));
});

test('负责团队与负责人：统一团队表，登记写法整串对照（空格不计），其余只换术语', () => {
  const cases = {
    '评测/Shared 负责人': '评测与共享基础设施负责人', '评测/Shared': '共享基础设施负责人', 'Shared': '共享基础设施负责人',
    '数据/触觉团队': '数据与触觉团队', '机械 + 仿真负责人（待定）': '机械与仿真负责人（人选待定）', '硬件 + 现场负责人': '硬件与现场负责人',
    '评测 + R/M': '评测、重定向与跟踪控制负责人', '平台 + 硬件': '平台组与硬件负责人', 'Codex / 负责人': '设计评审（Codex）与项目负责人',
    'Retarget 团队': '重定向团队', 'Mimic 团队': '跟踪控制团队', 'Retarget 负责人': '重定向负责人', 'Mimic 负责人': '跟踪控制负责人',
  };
  for (const [k, v] of Object.entries(cases)) assert.equal(ownerText(k), v, k);
  assert.equal(ownerText('评测 / Shared  负责人'), '评测与共享基础设施负责人', '斜杠两侧与多余空格不影响对照');
  assert.equal(ownerText('机械+仿真负责人（待定）'), '机械与仿真负责人（人选待定）');
  assert.equal(ownerText(' Codex/负责人 '), '设计评审（Codex）与项目负责人');
  assert.equal(ownerText('机械团队'), '机械团队');
  assert.equal(ownerText('评测负责人'), '评测负责人');
  assert.equal(ownerText('Retarget · 接触锚点 / Mimic · 持物控制'), '重定向 · 接触锚点 / 跟踪控制 · 持物控制', '未收录的写法只换术语');
  assert.equal(ownerText('Shared / 平台'), '共享基础设施 / 平台', '正文里的 Shared 与团队表同名（共享基础设施）');
  assert.equal(ownerText(null), '');
  assert.equal(ownerText(OWNER.retarget), '重定向团队');
});

/* PENDING.md 原文（docs/PENDING.md，含 Markdown 行内代码标记；接口返回的同一段已去掉反引号） */
const P = {
  'P-1': {item: 'CyberHand URDF 交付日（会话预计 12/10）、许可、关节顺序、坐标约定', owner: '机械团队',
    state: '用参数化单指 `finger-v1` 起步；新模板按 CONTRACTS §5 接入'},
  'P-4': {item: 'T0 正式阈值（当前草案：RMSE<0.035 rad、滞后<20 ms、最大误差<0.12 rad、不越界）、评测种子数与每种子 episode 数', owner: '评测负责人'},
  'P-7': {item: 'Retarget 候选形态（求解器/专用策略/混合）、输出模态与单位、可调白名单；SPIDER 非商业许可核验', owner: 'Retarget 负责人'},
  'P-8': {item: 'Mimic 通用跟踪控制器接口（观测/动作/历史/频率/归一化/导出 ONNX）；PPO 与 MBRL 的预算口径', owner: 'Mimic 负责人'},
  'P-11': {item: '科研共享额度（当前每个隐藏目标 400 次探测、400 个评测 episode）与会话级配额是否需要', owner: '评测/Shared'},
  'P-17': {item: '首个多指闭环是否按建议改为 Aero Hand Open + Playground 立方体绕 z 旋转（CPU 适配版），而非 ORCA/POMDAR；第一阶段需下载 Menagerie `tetheria_aero_hand_open`（约 9 MB，Apache-2.0）、Playground 任务源码（不到 0.1 MB）与回归用 mujoco 3.3.7',
    owner: 'Codex / 负责人', state: '计划见 `docs/HANDS_BENCHMARKS_PLAN.md` §4；未下载任何外部资产'},
};

test('待确认事项原文 → 主视图用语（P-1、P-4、P-7、P-8、P-11、P-17）：只换术语、日期与内部引用，不截断', () => {
  assert.equal(plainText(P['P-1'].item), 'CyberHand URDF 交付日（初步预计 12月10日）、许可、关节顺序、坐标约定');
  assert.equal(plainText(P['P-1'].state), '用参数化单指 finger-v1 起步；新模板按接入契约接入');
  assert.equal(ownerText(P['P-1'].owner), '机械团队');
  assert.equal(plainText(P['P-4'].item), 'T0 正式阈值（当前草案：跟踪误差<2.0°、响应滞后<20 ms、最大误差<6.9°、不越界）、评测种子数与每种子回合数',
    '主视图角度以度显示');
  assert.equal(ownerText(P['P-4'].owner), '评测负责人');
  assert.equal(plainText(P['P-7'].item), '重定向候选形态（求解器/专用策略/混合）、输出模态与单位、可调白名单；SPIDER 非商业许可核验');
  assert.equal(ownerText(P['P-7'].owner), '重定向负责人');
  assert.equal(plainText(P['P-8'].item), '通用跟踪控制器接口（观测/动作/历史/频率/归一化/导出 ONNX）；PPO 与 MBRL 的预算口径');
  assert.equal(ownerText(P['P-8'].owner), '跟踪控制负责人');
  assert.equal(plainText(P['P-11'].item), '科研共享额度（当前每个目标环境 400 次探测、400 个评测回合）与会话级配额是否需要');
  assert.equal(ownerText(P['P-11'].owner), '共享基础设施负责人');
  assert.equal(plainText(P['P-17'].item), '首个多指闭环是否按建议改为 Aero Hand Open + Playground 立方体绕 z 旋转（CPU 适配版），而非 ORCA/POMDAR；第一阶段需下载 Menagerie tetheria_aero_hand_open（约 9 MB，Apache-2.0）、Playground 任务源码（不到 0.1 MB）与回归用 mujoco 3.3.7');
  assert.equal(plainText(P['P-17'].state), '接入计划已写好；未下载任何外部资产', '“计划见 …md §4”整句换掉，不只剩“计划”');
  assert.equal(plainText('计划见 docs/HANDS_BENCHMARKS_PLAN.md §4；未下载任何外部资产'), '接入计划已写好；未下载任何外部资产', '接口返回的写法（无反引号）');
  assert.equal(ownerText(P['P-17'].owner), '设计评审（Codex）与项目负责人');
});

test('术语表：环境名、团队名、平台用语与计划编号（顺序：具体写法在通用写法之前）', () => {
  const eq = (a, b, m) => assert.equal(plainText(a), b, m || a);
  // Source / Hidden / Audit
  eq('在 Source Twin 上整定预瞄前馈控制器（真实数值优化，非 SuperMimic/PPO）', '在开发仿真模型上整定预瞄前馈控制器（实际的数值优化，不是 SuperMimic 或 PPO 强化学习训练）');
  eq('执行前做兼容性检查（动作维度/频率/通道/观测集），Source 域保存实际转移与渲染帧', '执行前做兼容性检查（动作维度/频率/通道/观测集），开发仿真保存实际运动记录与渲染帧');
  eq('Source：完整观测；Hidden：只返回关节编码器读数，每条探测扣预算', '开发仿真：完整观测；目标环境：只返回关节编码器读数，每条探测扣预算');
  eq('观测通道（Source: 完整；Hidden: 编码器）', '观测通道（开发仿真：完整；目标环境：编码器）');
  eq('低探测预算（1 次）下，D-optimal 主动探测比固定单通道阶跃得到更准的 Source', '低探测预算（1 次）下，D-optimal 主动探测比固定单通道阶跃得到更准的开发仿真模型');
  eq('Hidden/Audit 改为独立服务（HTTP/子进程）后的认证方式', '目标环境与独立验收改为独立服务（HTTP/子进程）后的认证方式');
  eq('Hidden / Audit 的持有人', '目标环境与独立验收的持有人');
  eq('Hidden Target / Independent Audit 的持有人与进程/主机隔离方式', '目标环境与独立验收的持有人与进程/主机隔离方式');
  eq('隐藏目标的扰动族（摩擦、时延、质量偏移），用于鲁棒性评测', '目标环境的扰动族（摩擦、时延、质量偏移），用于鲁棒性评测');
  eq('机械先验名义值（CAD/经验）；隐藏目标与之存在未知偏差', '机械先验名义值（CAD/经验）；目标环境与之存在未知偏差');
  // 团队：“Mimic 通用跟踪控制器”先于通用的 Mimic 规则
  eq('SuperMimic / Dex-SuperMimic / PPO 公平基线由 Mimic 团队交付', 'SuperMimic / Dex-SuperMimic / PPO 公平基线由跟踪控制团队交付', '只换独立的词，不动 SuperMimic');
  eq('关节比例映射 + 平滑 + 限位裁剪占位；等待 Retarget 团队候选', '关节比例映射 + 平滑 + 限位裁剪占位；等待重定向团队候选');
  eq('Mimic 通用参考追踪控制器', '通用参考跟踪控制器');
  eq('合成 Episode（30 Hz 手部角 + 22 通道触觉，后半缺测）', '合成示范片段（30 Hz 手部角 + 22 通道触觉，后半缺测）', '大写 Episode 是人手示范，不是评测回合');
  // 平台用语
  eq('平台基础控制器整定（管线 B 用于“模型改善 → 控制改善”检验，不依赖 Mimic 插件）', '平台基础控制器整定（B 线用于“模型改善 → 控制改善”检验，不依赖跟踪控制插件）');
  eq('管线 A/B 共用同一套评测', 'A 线 / B 线共用同一套评测');
  eq('管线 A 的运行', 'A 线的运行');
  eq('独立保留环境；只受理冻结候选与已冻结协议；对科研端只给汇总', '独立保留环境；只受理冻结候选与已冻结的评测标准；对科研方只给汇总');
  eq('候选版本；晋升为 twin 主版本需留出验证与负责人批准', '候选版本；晋升为主版本需通过留出探测检验并经负责人批准');
  eq('留出验证未通过', '留出探测检验未通过', '整句规则之外的“留出验证”照常换');
  // 计划编号只去掉纯编号括注
  eq('合成数据，仅验证接口；不可用于人类数据增益结论（E10/E11）', '合成数据，仅验证接口；不可用于人类数据增益结论');
  eq('D-optimal 主动探测基线（E15 对照组工具）', 'D-optimal 主动探测基线（E15 对照组工具）', '括注里有说明文字时保留');
  eq('finger-v1 用等效关节伺服 + DIP 耦合 + 被动刚度近似；E02（等效关节 vs 显式绳驱）待模型', 'finger-v1 用等效关节伺服 + DIP 耦合 + 被动刚度近似；E02（等效关节对比显式绳驱）待模型');
  // 原有规则照旧
  eq('Real 适配器 unavailable；Mock 协议演练可用', '真机接口暂不可用；硬件替身协议演练可用');
  eq('真实 Ego 数据：样例引用、时间基', '真实第一视角人手数据：样例引用、时间基');
  eq('显式绳驱；MJCF 与显式绳驱的维护人', '显式绳驱；仿真模型文件与显式绳驱的维护人');
});

test('术语表（第 4 轮）：单独的 Hidden / Audit / Mock / Real、探测动作与实验前登记、算法说明、角度阈值按度', () => {
  const eq = (a, b, m) => assert.equal(plainText(a), b, m || a);
  eq('单指 Source / Hidden / 预算 / 可观测限制', '单指开发仿真模型 / 目标环境 / 预算 / 可观测限制');
  eq('正式评测（Audit）只接受已冻结的协议', '正式评测（独立验收环境）只接受已冻结的协议');
  eq('在 Hidden 环境上跑 Audit 环境检查', '在目标环境上跑独立验收环境检查', '“Audit 环境”不重复“环境”');
  eq('Independent Audit / Mock Hardware / Real。', '独立验收 / 硬件替身 / 真实硬件。');
  eq('Mock 结果只证明协议链路；Real 为 unavailable 状态', '硬件替身结果只证明协议链路；真实硬件为不可用状态');
  eq('AuditReport 与 MockAdapter 不是单独的词', 'AuditReport 与 MockAdapter 不是单独的词', '词中的 Audit / Mock 不换');
  eq('留出激励与拟合激励重叠（按激励内容）', '留出探测动作与拟合探测动作重叠（按探测动作内容）');
  eq('共享留出观测；留出观测；留出 RMSE', '共享的留出探测数据；留出探测数据；模型预测误差（留出探测）');
  eq('研究记忆的结论采用“预注册主张”；主动探测零增益', '研究记忆的结论采用“实验前登记主张”；主动探测没有差别');
  eq('E15 · 低预算（1 次探测）· 固定 vs 主动', 'E15 · 低预算（1 次探测）· 固定对比主动');
  eq('占位训练：训练→导出→执行→评测', '占位训练，“训练 → 导出 → 执行 → 评测”');
  eq('先回放判断参考物理可行性', '先回放判断参考动作在物理上能否做到');
  eq('机械组提供先验；手物追踪；未见参考族：梯形保持', '机械团队提供先验；手物跟踪；未见参考轨迹族：梯形保持');
  eq('传感噪声 0.002 rad，最大误差<0.12 rad', '传感噪声 0.11°，最大误差<6.9°', '1° 以下两位有效数字，以上一位小数');
  eq('RMSE ≤ 0.035 rad', '跟踪误差≤2.0°');
  eq('角速度上限 2 rad/s', '角速度上限 2 rad/s', '复合单位不换算');
  eq('外部资产入库方式（提交进仓库 vs 按锁定清单拉取，建议拉取）', '外部资产入库方式（提交进仓库还是按锁定清单拉取，建议拉取）', '二选一的待定事项写“还是”');
  eq('当前草案：RMSE<0.035 rad、滞后<20 ms', '当前草案：跟踪误差<2.0°、响应滞后<20 ms', '阈值写法与判定规则一致');
  eq('滞后超限的回合；平均滞后为 12.0 ms；响应滞后 < 20 ms', '滞后超限的回合；平均滞后为 12.0 ms；响应滞后 < 20 ms', '只改阈值写法');
  for (const t of ['单指 Source / Hidden / 预算', '在 Hidden 环境上跑 Audit 环境检查', '留出激励', '传感噪声 0.002 rad', 'Mock 结果；Real 为 unavailable']) {
    const once = plainText(t); assert.equal(plainText(once), once, '可重复执行：' + t);
  }
  assert.equal(ownerText('平台'), '平台组');
  assert.equal(ownerText('负责人'), '项目负责人');
  assert.equal(ownerText('数据团队'), '数据与触觉团队', '与 OWNER.data 一致');
});

test('格式化（第 4 轮）：取整为 0 的负数不带负号；signed 接受格式函数；时长；阈值的数值部分', () => {
  assert.equal(fmt.deg(-0.00001), '0.00°');
  assert.equal(fmt.fixed(-0.001, 2), '0.00');
  assert.equal(fmt.ms(-0.01), '0.0 ms');
  assert.equal(fmt.pct(-0.0001), '0%');
  assert.equal(fmt.deg(-0.1), '−5.73°', '非零的负数照常用 U+2212');
  assert.equal(fmt.ms(-3.21), '−3.2 ms');
  assert.equal(fmt.signed(0.0123, v => v.toFixed(2)), '+0.01');
  assert.equal(fmt.signed(-0.5, v => `${(v * 100).toFixed(0)} 个百分点`), '−50 个百分点');
  assert.equal(fmt.signed(-5, 2), '−5');
  assert.equal(fmt.signed(0, v => v.toFixed(1)), '0.0');
  assert.equal(fmt.signed(-0.000039, v => `${(v * 100).toFixed(2)} 个百分点`), '0.00 个百分点', '取整为 0 时不带符号');
  assert.deepEqual([4.24, 12.6, 59.4, 125, 5400, 90000].map(fmt.span), ['4.2 秒', '13 秒', '59 秒', '2 分钟', '1.5 小时', '1 天']);
  assert.equal(fmt.span(null), '');
  assert.equal(thresholdValue({metric: 'rmse_rad', op: '<', value: 0.035, unit: 'rad'}), '< 2.0°');
  assert.equal(thresholdValue({metric: 'lag_ms', op: '<=', value: 20, unit: 'ms'}), '≤ 20 ms');
  assert.equal(thresholdText({metric: 'lag_ms', op: '<', value: 20, unit: 'ms'}), '响应滞后 < 20 ms', '完整写法照旧');
  assert.equal(THRESHOLD_OP['>='], '≥');
});

test('证据标记可替换文字：labels 按类型换标签，empty 替代“证据未登记”；血缘规则不变', () => {
  const s = String(evidence('sim+mock', false, {labels: {mock: '硬件替身 · 仅通信协议演练'}}));
  assert.match(s, />仿真</);
  assert.match(s, /硬件替身 · 仅通信协议演练/);
  assert.match(s, /title="硬件替身：只验证通信协议/, '悬停说明仍取 EVIDENCE_HELP');
  assert.match(String(evidence('', false, {empty: '运行中，证据待登记'})), /运行中，证据待登记/);
  assert.match(String(evidence('')), /证据未登记/);
  assert.match(String(evidence('sim', true, {labels: {}})), /上游含合成数据/);
});

test('回合、日期与空格：episode 吞掉与中文相邻的空格；日期只在日期语境里改写，分数不动；中文之间不留空格', () => {
  const eq = (a, b, m) => assert.equal(plainText(a), b, m || a);
  eq('评测种子数与每种子 episode 数', '评测种子数与每种子回合数');
  eq('400 个评测 episode）与配额', '400 个评测回合）与配额');
  eq('每个种子 5 episodes', '每个种子 5 回合', '数字与中文之间保留空格');
  eq('3 个种子 × episode 数', '3 个种子 × 回合数', '符号后的空格保留');
  eq('episode 数为 5', '回合数为 5');
  eq('n_episodes 字段', 'n_episodes 字段', '标识符里的 episode 不换');
  // 日期
  eq('CyberHand URDF 预计 12/10', 'CyberHand URDF 预计 12月10日');
  eq('预计 12/10 交付', '预计 12月10日交付');
  eq('12/10 前完成标定', '12月10日前完成标定');
  eq('截至 12/6', '截至 12月6日');
  eq('预计 2027-01 到机；需现场负责人完成标定与安全验收后接入', '预计 2027 年 1 月到机；需现场负责人完成标定与安全验收后接入');
  eq('到件时间（2027-01）', '到件时间（2027 年 1 月）');
  eq('2026-12-06 已解决', '2026-12-06 已解决', '完整日期不按“年月”改');
  eq('预计 2026-13 到件', '预计 2026-13 到件', '月份越界不改');
  eq('预计 13/40 交付', '预计 13/40 交付', '月、日越界不改');
  for (const s of ['处理组 3/3 个种子更低', '校准前通过 14/15，失败 1/15', '低于 1/3 的回合超限', '预计 2/3 的种子会改善', '3/5 前者更好', '版本 1/2'])
    eq(s, s, `分数不当日期：${s}`);
  // 中文之间、中文与全角括号 / 引号之间不留空格；中英、中数之间的空格保留
  eq('重定向 （接触锚点）', '重定向（接触锚点）');
  eq('标记为 “草案” 的结果', '标记为“草案”的结果');
  eq('用参数化单指 finger-v1 起步', '用参数化单指 finger-v1 起步');
  eq('A 线 / B 线', 'A 线 / B 线');
  eq('探测 → 校准', '探测 → 校准');
  // 收尾规则
  eq('；；仅验证接口：：', '仅验证接口：');
  eq('', '');
  eq(null, '');
});

test('术语替换可重复执行：结果再过一遍不变（页面可能叠加调用）', () => {
  const texts = [...Object.values(P).flatMap(p => [p.item, p.state].filter(Boolean)),
    'Source：完整观测；Hidden：只返回关节编码器读数', 'Hidden Target / Independent Audit 的持有人', '管线 A/B 共用', '预计 2027-01 到机',
    '晋升为 twin 主版本需留出验证与负责人批准', '合成 Episode（30 Hz）', '不可用于人类数据增益结论（E10/E11）'];
  for (const t of texts) { const once = plainText(t); assert.equal(plainText(once), once, t); }
});

test('运行标题：没有 pipeline 字段时按标题前缀判断；合成测试目标不出现嵌套括号', () => {
  const B = '管线 B · 探测 → 辨识 → 迁移验证 · hidden/finger-h1', BF = '管线 B · 探测 → 辨识 → 迁移验证 · hidden/fixture-h1';
  const A = '管线 A · 人类经验 → 技能 · finger-v1', AF = '管线 A · 人类经验 → 技能 · fixture-linear-v1';
  assert.equal(runTitle({title: B, pipeline: 'B'}), 'B 线：测量 → 校准模型 → 验证控制改善（目标环境 finger-h1）');
  assert.equal(runTitle({title: B}), 'B 线：测量 → 校准模型 → 验证控制改善（目标环境 finger-h1）', '模型版本的 run_title 没有 pipeline 字段');
  assert.equal(runTitle({run_title: B}), 'B 线：测量 → 校准模型 → 验证控制改善（目标环境 finger-h1）');
  assert.equal(runTitle({title: BF, pipeline: 'B'}), 'B 线：测量 → 校准模型 → 验证控制改善（目标环境 · 合成测试目标）');
  assert.equal(runTitle({run_title: BF}), 'B 线：测量 → 校准模型 → 验证控制改善（目标环境 · 合成测试目标）');
  assert.equal(runTitle({title: '管线 B · 探测 → 辨识 → 迁移验证 · hidden/finger-h1-perturbed'}), 'B 线：测量 → 校准模型 → 验证控制改善（目标环境 finger-h1 · 动力学扰动版）');
  assert.equal(runTitle({title: A, pipeline: 'A'}), 'A 线：人类示范 → 机器人技能（参考模型 finger-v1）');
  assert.equal(runTitle({title: AF}), 'A 线：人类示范 → 机器人技能（合成测试模型）');
  assert.equal(runTitle({title: '共享留出观测 · hidden/finger-h1', pipeline: 'B'}), '准备共享的留出探测数据（目标环境 finger-h1）');
  assert.equal(runTitle({title: '共享留出观测 · hidden/fixture-h1'}), '准备共享的留出探测数据（目标环境 · 合成测试目标）');
  assert.equal(runTitle({title: 'E15 · 低预算（1 次探测）· 固定 vs 主动 · active · seed 2', pipeline: 'B'}), 'E15 · 低预算（1 次探测）· 固定 vs 主动 · active · 种子 2', '实验子运行保留实验标题');
  assert.equal(runTitle({title: '管线 Beta 试验'}), '管线 Beta 试验', '前缀后面不是独立的 A / B 时不当成管线运行');
  assert.equal(runTitle({title: A, pipeline: 'B'}), A, 'pipeline 字段与标题矛盾时不改写');
  assert.equal(runTitle(null), '运行');
  for (const t of [B, BF, A, AF, '共享留出观测 · hidden/fixture-h1']) {
    const s = runTitle({title: t});
    assert.ok(!/（[^）]*（/.test(s), `没有嵌套括号：${s}`);
  }
});

/* ---------------------------------------------------------------- 过期与依据 */
const dead = {type: 'invalidated', artifact_id: 'a-1', reason: '评测有误', self: false};
const moved = {type: 'ref_advanced', ref: 'twin/x', used_version: 1, head_version: 2, artifact_id: 'a-2'};

test('作废与命名版本前移是两个标记、两种说法，不混成一个“过期”', () => {
  assert.deepEqual(staleMarks({staleness: []}), []);
  assert.deepEqual(staleMarks({}), []);
  assert.deepEqual(staleMarks({staleness: [dead]}).map(m => [m.kind, m.text]), [['bad', '已作废']]);
  assert.deepEqual(staleMarks({staleness: [moved]}).map(m => [m.kind, m.text]), [['info', '命名版本前移']]);
  assert.deepEqual(staleMarks({staleness: [moved, dead, dead], untraceable: true}).map(m => m.text), ['已作废', '不可追溯', '命名版本前移']);
  assert.match(staleReason(dead), /已作废：评测有误/);
  assert.match(staleReason(moved), /twin\/x 已从 v1 前移到 v2（没有作废）/);
  assert.doesNotMatch(staleReason(dead), /a-1/, '主视图不写编号');
  assert.match(staleReason(dead, true), /a-1/, '开发者区写出编号');
  assert.match(staleReason({...dead, self: true}), /^本身已作废/);
  assert.equal(staleMarks({staleness: [dead, dead]})[0].help, staleReason(dead), '同样的原因只写一遍');
});

test('研究记录的依据：有问题才标，写清原因；已被新依据接替的不算', () => {
  const st = (status, label, ...details) => ({status, label, details});
  const d = (status, reasons, extra = {}) => ({status, reasons, report_artifact: 'a-9', ...extra});
  for (const none of [undefined, null, st('valid', '有效', d('valid', []))]) assert.equal(evidenceMark(none), null);
  const m = evidenceMark(st('needs_review', '待复核', d('needs_review', [dead]), d('newer_version', [moved]), d('valid', [])));
  assert.deepEqual([m.kind, m.text], ['bad', '待复核']);
  assert.equal(m.help, `${staleReason(dead)}；${staleReason(moved)}`, '每份依据的原因都写');
  const u = evidenceMark(st('untraceable', '不可追溯', d('untraceable', [{type: 'untraceable', reason: '找不到当时的报告'}])));
  assert.deepEqual(u, {kind: 'warn', text: '不可追溯', help: '找不到当时的报告'});
  assert.equal(evidenceMark(st('newer_version', '依据有新版本', d('needs_review', [dead], {replaced: true}), d('newer_version', [moved]))).help, staleReason(moved));
  assert.match(String(markChip(m)), /chip-bad" title="上游产物已作废：评测有误；.*<span>待复核<\/span>/s);
  assert.equal(markChip(null), '');
});
