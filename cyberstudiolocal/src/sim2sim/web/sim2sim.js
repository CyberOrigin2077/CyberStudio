/* Sim2Sim 实验室（仿真实验工作区的子页面 #lab/sim2sim）。面板的内容扩展：声明在 sim2sim/provider.py 的 panel，
   经 /ext/sim2sim/ 取到，所以面板的公共模块用绝对路径导入。
   被试：公开参考手 Wuji Hand 2 的方块翻转任务与 Dex-SuperMimic 公开权重（冻结）。
   Source = 上游 mjlab / MuJoCo Warp 回放环境；Deploy = 我们的 CPU MuJoCo 独立部署回路。
   数据由 python -m sim2sim.labdata 从产物包整理（/api/ext/sim2sim），研究案例来自实验库（Research Case）。
   措辞纪律：只写测得的数；候选原因一律带验证状态；没有的数据写“未评测 / 未运行”。 */
import {$, $$, api, chip, emptyState, errorBox, evidence, fmt, html, icon, raw, setHTML} from '/js/core.js';
import {lineChart} from '/js/charts.js';

const COLOR = {source: 'var(--c1)', deploy: 'var(--c2)', deploy_numpy: 'var(--c3)', warp: 'var(--peri)', eps: 'var(--ink-3)'};
const ARM = {
  source: 'Source · MuJoCo Warp（CUDA）', deploy: 'Deploy · CPU MuJoCo（ONNX 推理）', deploy_numpy: 'Deploy · CPU MuJoCo（numpy 推理）',
  nominal: '名义参数', joint_dr: '联合扰动（参数在训练范围内 + 0–2 步延迟）', hidden_target: 'Hidden Target（参数保密）',
  audit_nominal: '验收 · 名义', audit_variant_1: '验收 · 变体 1', audit_variant_2: '验收 · 变体 2',
};
const FACTOR = {friction: '摩擦系数', object_mass: '物体质量', kp: '关节刚度 Kp', kd: '关节阻尼 Kd', obs_delay: '观测延迟', act_delay: '执行延迟'};
const FACTOR_X = {friction: '名义值的倍数', object_mass: '名义值的倍数', kp: '名义值的倍数', kd: '名义值的倍数', obs_delay: '延迟步数（每步 20 ms）', act_delay: '延迟步数（每步 20 ms）'};
const END = {drop: '掉落', timeout: '60 s 到时', truncated: '截断', unstable: '数值发散', nan: '非有限值'};
const CONTACT = {tip_f1: '拇指尖', tip_f2: '食指尖', tip_f3: '中指尖', tip_f4: '无名指尖', tip_f5: '小指尖',
  palm_object_found: '掌心 / 近端', distal_finger_object_found: '远端指节', finger_collision: '手指自碰撞'};
const CONTACT_ORDER = ['tip_f1', 'tip_f2', 'tip_f3', 'tip_f4', 'tip_f5', 'distal_finger_object_found', 'palm_object_found', 'finger_collision'];
const CAUSE = {untested: '未验证', supported: '有对照支持', refuted: '被对照否定', partial: '部分支持'};

let S = null;

const n1 = v => fmt.fixed(v, 1);   // 固定小数位（fmt.n 的第二个参数是有效数字位数）
const n2 = v => fmt.fixed(v, 2);
const pct = v => (fmt.isNum(v) ? `${fmt.fixed(v * 100, 0)}%` : '—');
const ci = (c, f = n1) => (Array.isArray(c) && fmt.isNum(c[0]) && fmt.isNum(c[1]) ? `[${f(c[0])}, ${f(c[1])}]` : '—');
const pctCi = c => (Array.isArray(c) && fmt.isNum(c[0]) ? `[${pct(c[0])}, ${pct(c[1])}]` : '—');
const sci = v => (fmt.isNum(v) ? (v === 0 ? '0' : v.toExponential(1).replace('e-', '×10⁻').replace(/⁻(\d+)/, (_, d) => '⁻' + [...d].map(x => '⁰¹²³⁴⁵⁶⁷⁸⁹'[x]).join(''))) : '—');
const runLink = id => (id ? html`<code class="s2s-run" title="产物包 run_id">${id}</code>` : '—');

/* ---------------------------------------------------------------- 渲染入口 */
async function render(root, parts) {
  S = {root, charts: [], pair: null, pairData: {}, joint: 0, seq: 0};
  setHTML(root, html`<div class="s2s-page"><div class="page-loading" aria-busy="true"></div></div>`);
  let d;
  try { d = await api.get('ext/sim2sim'); } catch (e) { setHTML(root, errorBox(e, 'Sim2Sim 数据读取失败')); return; }
  if (!S) return;
  paint(d);
  const t = parts && parts[0] && document.getElementById(parts[0]);
  if (t) t.scrollIntoView({block: 'start'});
}

function paint(d) {
  const lab = d.lab;
  const page = S.root.querySelector('.s2s-page') || S.root;
  if (!lab) {
    setHTML(page, html`${head(null)}${emptyState('还没有整理好的实验数据',
      '先运行实验并执行 python -m sim2sim.labdata（见 docs/SIM2SIM_LAB.md），这里才会出现结果。', 'wait')}`);
    return;
  }
  const kase = (d.cases || [])[0] || null;
  setHTML(page, html`${head(lab)}
    ${toc()}
    ${glance(lab)}
    <section class="sec" id="s2s-replay" aria-labelledby="s2s-replay-h">${replaySec(lab)}</section>
    <section class="sec" id="s2s-s04" aria-labelledby="s2s-s04-h">${s04Sec(lab)}</section>
    <section class="sec" id="s2s-s03" aria-labelledby="s2s-s03-h">${s03Sec(lab)}</section>
    <section class="sec" id="s2s-s02" aria-labelledby="s2s-s02-h">${s02Sec(lab)}</section>
    <section class="sec" id="s2s-s05" aria-labelledby="s2s-s05-h">${s05Sec(lab, d.optimization)}</section>
    <section class="sec" id="s2s-s06" aria-labelledby="s2s-s06-h">${s06Sec(lab)}</section>
    <section class="sec" id="s2s-s07" aria-labelledby="s2s-s07-h">${s07Sec(lab)}</section>
    <section class="sec" id="s2s-opt" aria-labelledby="s2s-opt-h">${optSec(d.optimization)}</section>
    <section class="sec" id="s2s-case" aria-labelledby="s2s-case-h">${caseSec(kase, d.imported_runs || [])}</section>
    <section class="sec" id="s2s-versions" aria-labelledby="s2s-versions-h">${versionsSec(lab)}</section>`);
  drawCharts(lab, d.optimization);
  bindReplay(lab);
}

function head(lab) {
  const s = (lab && lab.subject) || {};
  return html`<header class="page-head s2s-head"><div>
    <a class="s2s-back" href="#lab">${icon('chevron')}<span>仿真实验</span></a>
    <h1>Sim2Sim 实验室</h1>
    <p class="lede">研究问题：冻结的原版策略从原版 GPU 仿真（MuJoCo Warp）换到独立部署的 CPU MuJoCo 后，任务表现能否保持？对哪些物理差异最敏感？</p>
    <p class="s2s-subject">${evidence('sim')}<span class="s2s-tag">被试：${s.robot || 'Wuji Hand 2（公开参考手）'}</span>
      <span class="s2s-tag">任务：${s.task || 'hand2-reorient'}</span><span class="s2s-tag">策略：${s.policy || '公开权重（冻结）'}</span></p>
  </div></header>`;
}

function toc() {
  const items = [['s2s-replay', '同步回放'], ['s2s-s04', '闭环对照'], ['s2s-s03', '开环分叉'], ['s2s-s02', '推理一致性'],
    ['s2s-s05', '鲁棒性'], ['s2s-s06', '联合扰动与验收'], ['s2s-s07', '探测计划'], ['s2s-opt', '优化研发线'], ['s2s-case', '研究案例'],
    ['s2s-versions', '版本与证据']];
  return html`<nav class="s2s-toc" aria-label="本页目录">${items.map(([id, t]) => html`<a href="#lab/sim2sim/${id}" data-jump="${id}">${t}</a>`)}</nav>`;
}

/* ---------------------------------------------------------------- 结论速览 */
function glance(lab) {
  const a = (lab.s04 && lab.s04.arms) || {};
  const pr = ((lab.s04 && lab.s04.paired) || {}).deploy || {};
  const s3 = lab.s03 || {};
  const fe = k => ((((s3[k] || {}).first_exceed_s) || {})['10deg'] || {}).median_s;
  const sens = topFactor(lab);
  const hid = ((lab.s06 || {}).arms || {}).hidden_target;
  const nom = ((lab.s06 || {}).arms || {}).nominal;
  const cards = [
    {k: '闭环表现（S04，64 对回合）', v: a.source && a.deploy ? `${n1(a.source.goals_mean)} → ${n1(a.deploy.goals_mean)}` : '未运行',
     sub: a.deploy ? html`平均连续目标数（Source → Deploy）；配对差 ${fmt.isNum(pr.goals_diff_mean) ? (pr.goals_diff_mean >= 0 ? '+' : '') + n2(pr.goals_diff_mean) : '—'}，95% 区间 ${ci(pr.goals_diff_ci95, n2)}，未检出差异` : ''},
    {k: '逐条轨迹多久分叉（S03）', v: fmt.isNum(fe('source_vs_deploy')) ? `${n2(fe('source_vs_deploy'))} s` : '未运行',
     sub: html`同初态、同控制序列，方块姿态差超过 10° 的中位时间；Warp 换设备 ${fmt.isNum(fe('warp_cpu_vs_cuda')) ? n2(fe('warp_cpu_vs_cuda')) + ' s' : '—'}，Deploy 自身给 10⁻⁹ rad 初值差 ${fmt.isNum(fe('deploy_vs_eps')) ? n2(fe('deploy_vs_eps')) + ' s' : '—'}`},
    {k: '最敏感的物理差异（S05）', v: sens ? FACTOR[sens.factor] : '未运行',
     sub: sens ? html`训练随机化范围内最多少 ${n1(sens.loss)} 个目标（${sens.level}× 时 ${n1(sens.goals)}，名义 ${n1(sens.nominal)}）` : ''},
    {k: '参数保密的目标环境（S06）', v: hid ? `${n1(hid.goals_mean)}` : '未运行',
     sub: hid && nom ? html`平均连续目标数（名义 ${n1(nom.goals_mean)}）；掉落率 ${pct(hid.drop_rate)}（名义 ${pct(nom.drop_rate)}）` : ''},
  ];
  return html`<section class="s2s-glance" aria-label="结论速览">${cards.map(c => html`<div class="s2s-card">
    <div class="s2s-card-k">${c.k}</div><div class="s2s-card-v">${c.v}</div><p class="s2s-card-sub">${c.sub}</p></div>`)}</section>`;
}

function topFactor(lab) {
  const f = (lab.s05 && lab.s05.factors) || {};
  let best = null;
  Object.entries(f).forEach(([factor, rows]) => {
    if (factor === 'obs_delay' || factor === 'act_delay') return;
    const nom = rows.find(r => r.arm === 'nominal');
    if (!nom) return;
    rows.filter(r => r.in_train_dr && r.arm !== 'nominal').forEach(r => {
      const loss = nom.goals_mean - r.goals_mean;
      if (!best || loss > best.loss) best = {factor, loss, level: r.level, goals: r.goals_mean, nominal: nom.goals_mean};
    });
  });
  return best;
}

/* ---------------------------------------------------------------- 同步回放 */
function replaySec(lab) {
  const pairs = (lab.s04 && lab.s04.pairs) || [];
  if (!pairs.length) return html`<div class="sec-head"><h2 id="s2s-replay-h">Source / Deploy 同步回放</h2></div>${emptyState('还没有配对回合', '', 'wait')}`;
  return html`<div class="sec-head"><h2 id="s2s-replay-h">Source / Deploy 同步回放</h2>
    <span class="sec-note">同一初态、同一串目标；左右两半是两个后端各自跑出的真实轨迹（按记录的状态逐帧还原），蓝色半透明方块是当前目标姿态</span></div>
    <div class="s2s-pairtabs" role="tablist" aria-label="代表性回合">${pairs.map((p, i) => html`<button type="button" role="tab" class="s2s-pairtab"
      data-pair="${i}" aria-selected="${i === 0 ? 'true' : 'false'}"><b>${p.category}</b><span>回合 ${p.episode} · Source ${p.source_goals} 个目标${p.source_end === 'drop' ? '后掉落' : ''} · Deploy ${p.deploy_goals} 个${p.deploy_end === 'drop' ? '后掉落' : ''}</span></button>`)}</div>
    <div class="s2s-replay panel">
      <div class="s2s-video-wrap"><video class="s2s-video" controls muted playsinline preload="metadata"></video>
        <p class="note s2s-video-none" hidden>这个回合没有渲染视频（运行 python -m sim2sim.render 生成）。</p></div>
      <div class="s2s-now" aria-live="off"></div>
    </div>
    <div class="grid s2s-replay-charts">
      <div class="panel s2s-chart-box"><h3 class="s2s-h3">方块与目标的姿态误差</h3><div class="s2s-chart" data-chart="err"></div></div>
      <div class="panel s2s-chart-box"><h3 class="s2s-h3">累计达成的目标数</h3><div class="s2s-chart" data-chart="goals"></div></div>
      <div class="panel s2s-chart-box s2s-wide"><h3 class="s2s-h3">接触时序<span class="dim">每行上为 Source、下为 Deploy；竖线是结束时刻</span></h3><div class="s2s-contacts"></div></div>
      <div class="panel s2s-chart-box s2s-wide"><h3 class="s2s-h3">关节：控制目标、实际角度与网络动作
        <label class="s2s-joint-pick">关节 <select class="s2s-joint"></select></label></h3>
        <p class="note">网络动作已换算成关节目标（默认姿态 + 0.5 × 动作，按软限位截断），EMA 平滑后才是控制目标。</p>
        <div class="s2s-chart" data-chart="joint"></div></div>
    </div>`;
}

function bindReplay(lab) {
  const pairs = (lab.s04 && lab.s04.pairs) || [];
  if (!pairs.length) return;
  $$('.s2s-pairtab', S.root).forEach(b => b.addEventListener('click', () => selectPair(+b.dataset.pair, pairs)));
  const sel = $('.s2s-joint', S.root);
  if (sel) sel.addEventListener('change', () => { S.joint = +sel.value; drawJoint(); });
  const v = $('.s2s-video', S.root);
  if (v) ['timeupdate', 'seeked'].forEach(ev => v.addEventListener(ev, () => nowReadout(v.currentTime)));
  $$('.s2s-toc a', S.root).forEach(a => a.addEventListener('click', e => {
    const t = document.getElementById(a.dataset.jump);
    if (t) { e.preventDefault(); t.scrollIntoView({behavior: 'smooth', block: 'start'}); }
  }));
  selectPair(0, pairs);
}

async function selectPair(i, pairs) {
  const p = pairs[i];
  if (!p) return;
  S.pair = i;
  $$('.s2s-pairtab', S.root).forEach(b => b.setAttribute('aria-selected', String(+b.dataset.pair === i)));
  const v = $('.s2s-video', S.root), none = $('.s2s-video-none', S.root);
  if (p.video) {
    v.hidden = false; none.hidden = true;
    v.src = `/api/ext/sim2sim/media/${p.video.split('/').pop()}`;
  } else { v.hidden = true; v.removeAttribute('src'); none.hidden = false; }
  const my = ++S.seq;
  let d = S.pairData[p.episode];
  if (!d) {
    try { d = await api.get(`ext/sim2sim/pair/${p.episode}`); } catch (e) {
      setHTML($('.s2s-contacts', S.root), errorBox(e, '这个回合的时序数据读取失败'));
      return;
    }
    S.pairData[p.episode] = d;
  }
  if (my !== S.seq || !S) return;
  S.cur = d;
  const sel = $('.s2s-joint', S.root);
  setHTML(sel, html`${(d.joint_names || []).map((n, k) => html`<option value="${k}" ${k === S.joint ? raw('selected') : ''}>${jointLabel(n)}</option>`)}`);
  drawPair(d);
  nowReadout(0);
}

function jointLabel(n) {
  const m = /finger(\d)_joint(\d)/.exec(n || '');
  const finger = ['', '拇指', '食指', '中指', '无名指', '小指'];
  return m ? `${finger[+m[1]]} 关节 ${m[2]}（${n}）` : n;
}

function seriesT(side, dt, stride) { return side.ori_err_deg.map((_, i) => +(i * dt * stride).toFixed(3)); }

function drawPair(d) {
  destroyPairCharts();
  const dt = d.dt, st = d.stride;
  const err = $('[data-chart="err"]', S.root), goals = $('[data-chart="goals"]', S.root);
  const endMarks = ['source', 'deploy'].filter(k => d[k].end_reason === 'drop').map(k => ({kind: 'vline', x: d[k].end_t, color: COLOR[k], label: `${k === 'source' ? 'Source' : 'Deploy'} 掉落`}));
  S.pcharts = [];
  S.pcharts.push(lineChart(err, {
    series: ['source', 'deploy'].map(k => ({key: k, label: k === 'source' ? 'Source' : 'Deploy', color: COLOR[k], x: seriesT(d[k], dt, st), values: d[k].ori_err_deg})),
    xTitle: '时间（s）', yTitle: '姿态误差（°）', yFormat: v => `${fmt.fixed(v, 1)}°`, xFormat: v => `${fmt.fixed(v, 0)} s`, tipX: v => `${fmt.fixed(v, 2)} s`,
    thresholds: [{y: 11.46, label: '达标线 0.2 rad（11.5°）'}], yDomain: [0, 180], height: 230, sparse: true,
    caption: '两条线是两个后端各自的方块姿态误差；低于达标线并保持 13 步记为达成一个目标',
    markers: endMarks,
  }));
  S.pcharts.push(lineChart(goals, {
    series: ['source', 'deploy'].map(k => ({key: k, label: k === 'source' ? 'Source' : 'Deploy', color: COLOR[k], x: seriesT(d[k], dt, st), values: d[k].goal_count})),
    xTitle: '时间（s）', yTitle: '已达成目标数', yFormat: v => fmt.fixed(v, 0), xFormat: v => `${fmt.fixed(v, 0)} s`, tipX: v => `${fmt.fixed(v, 2)} s`,
    height: 230, yZero: true, sparse: true, markers: endMarks,
  }));
  drawContacts(d);
  drawJoint();
}

function drawJoint() {
  const d = S.cur;
  if (!d) return;
  const host = $('[data-chart="joint"]', S.root);
  if (S.jchart && S.jchart.destroy) S.jchart.destroy();
  const j = S.joint, dt = d.dt, js = d.joint_stride;
  const col = (side, key) => (d[side].joints[key] || []).map(r => r[j]);
  const t = side => (d[side].joints.actual || []).map((_, i) => +(i * dt * js).toFixed(3));
  const deg = arr => arr.map(v => (fmt.isNum(v) ? v * 180 / Math.PI : null));
  const series = [];
  ['source', 'deploy'].forEach(side => {
    const lab = side === 'source' ? 'Source' : 'Deploy';
    series.push({key: `${side}-act`, label: `${lab} 实际角度`, color: COLOR[side], x: t(side), values: deg(col(side, 'actual'))});
    series.push({key: `${side}-tgt`, label: `${lab} 控制目标`, color: COLOR[side], dash: true, x: t(side), values: deg(col(side, 'target').length ? [null, ...col(side, 'target')] : [])});
  });
  series.push({key: 'source-raw', label: 'Source 网络动作（换算成目标）', color: 'var(--ink-3)', width: 1, x: t('source'), values: deg(col('source', 'raw_target').length ? [null, ...col('source', 'raw_target')] : []), muted: true});
  S.jchart = lineChart(host, {series, xTitle: '时间（s）', yTitle: '角度（°）', yFormat: v => `${fmt.fixed(v, 1)}°`,
    xFormat: v => `${fmt.fixed(v, 0)} s`, tipX: v => `${fmt.fixed(v, 2)} s`, height: 240, sparse: true,
    caption: '实线：关节实际角度；虚线：EMA 后的控制目标；灰线：网络原始动作换算成的目标（未平滑）'});
}

function drawContacts(d) {
  const host = $('.s2s-contacts', S.root);
  const T = Math.max(d.source.end_t, d.deploy.end_t) || 1;
  const groups = CONTACT_ORDER.filter(g => (d.source.contacts || {})[g] || (d.deploy.contacts || {})[g]);
  // 画布宽度取容器的实际像素宽，文字保持 CSS 字号（不随 viewBox 缩放；手机上不会小到看不清）
  const W = Math.max(320, Math.round(host.clientWidth || 1000)), L = W < 600 ? 78 : 110, R = 12, rowH = W < 600 ? 18 : 22, gap = 6, top = 8;
  const H = top + groups.length * (rowH * 2 + gap) + 28;
  const X = t => L + (t / T) * (W - L - R);
  const ticks = []; const step = T > 40 ? 10 : T > 15 ? 5 : T > 6 ? 2 : 1;
  for (let t = 0; t <= T + 1e-9; t += step) ticks.push(t);
  const rows = groups.map((g, gi) => {
    const y0 = top + gi * (rowH * 2 + gap);
    const segs = (side, y) => ((d[side].contacts || {})[g] || []).map(([a, b]) => `<rect x="${X(a).toFixed(1)}" y="${y + 3}" width="${Math.max(1.2, X(b) - X(a)).toFixed(1)}" height="${rowH - 6}" fill="${COLOR[side]}" rx="2"/>`).join('');
    return `<text x="${L - 8}" y="${y0 + rowH + 4}" text-anchor="end" class="s2s-ct-label">${CONTACT[g] || g}</text>
      <rect x="${L}" y="${y0}" width="${W - L - R}" height="${rowH * 2}" class="s2s-ct-bg" rx="3"/>${segs('source', y0)}${segs('deploy', y0 + rowH)}`;
  }).join('');
  const ends = ['source', 'deploy'].map(side => `<line x1="${X(d[side].end_t)}" x2="${X(d[side].end_t)}" y1="${top - 4}" y2="${H - 24}" stroke="${COLOR[side]}" stroke-width="2" stroke-dasharray="${side === 'deploy' ? '4 3' : ''}"/>`).join('');
  const axis = ticks.map(t => `<text x="${X(t)}" y="${H - 8}" text-anchor="middle" class="s2s-ct-tick">${fmt.fixed(t, 0)} s</text>`).join('');
  setHTML(host, html`<svg viewBox="0 0 ${W} ${H}" class="s2s-ct-svg" role="img" aria-label="接触时序：各接触组在两个后端里的接触时段">${raw(rows + ends + axis)}</svg>
    <p class="s2s-legend"><span><i style="background:${COLOR.source}"></i>Source</span><span><i style="background:${COLOR.deploy}"></i>Deploy</span>
    <span class="dim">Source 结束 ${fmt.fixed(d.source.end_t, 1)} s（${END[d.source.end_reason] || d.source.end_reason}），Deploy 结束 ${fmt.fixed(d.deploy.end_t, 1)} s（${END[d.deploy.end_reason] || d.deploy.end_reason}）</span></p>`);
}

function nowReadout(t) {
  const d = S && S.cur;
  const el = S && $('.s2s-now', S.root);
  if (!d || !el) return;
  const k = Math.max(0, Math.round(t / (d.dt * d.stride)));
  const side = s => {
    const x = d[s], i = Math.min(k, x.ori_err_deg.length - 1), over = k >= x.ori_err_deg.length - 1;
    const inContact = CONTACT_ORDER.filter(g => g.startsWith('tip_') && ((x.contacts || {})[g] || []).some(([a, b]) => t >= a && t < b)).length;
    return html`<div class="s2s-now-side"><b style="color:${COLOR[s]}">${s === 'source' ? 'Source' : 'Deploy'}</b>
      <span>${over ? `已结束（${END[x.end_reason] || x.end_reason}，${fmt.fixed(x.end_t, 1)} s）` : `误差 ${fmt.fixed(x.ori_err_deg[i], 1)}°`}</span>
      <span>已达成 ${x.goal_count[i]} 个</span><span>指尖接触 ${inContact} 个</span></div>`;
  };
  setHTML(el, html`<div class="s2s-now-t">${fmt.fixed(t, 1)} s</div>${side('source')}${side('deploy')}`);
  if (t > 0) [...(S.pcharts || []), S.jchart].forEach(c => { if (c && c.setCursorX) c.setCursorX(t); });
}

/* ---------------------------------------------------------------- S04 */
function armTable(arms, keys) {
  return html`<div class="tbl-scroll"><table class="tbl num s2s-arms"><thead><tr><th>环境</th><th>回合</th><th>平均连续目标数</th><th>95% 区间</th><th>中位数</th>
    <th>掉落率</th><th>95% 区间</th><th>首个目标 20 s 内达成</th><th>首个目标用时中位数</th></tr></thead><tbody>
    ${keys.filter(k => arms[k]).map(k => { const a = arms[k]; return html`<tr><td>${ARM[k] || k}</td><td>${a.n}</td><td>${n2(a.goals_mean)}</td><td>${ci(a.goals_ci95)}</td>
      <td>${n1(a.goals_median)}</td><td>${pct(a.drop_rate)}</td><td>${pctCi(a.drop_rate_ci95)}</td><td>${pct(a.first_goal_success_rate)} <span class="dim">${pctCi(a.first_goal_success_ci95)}</span></td>
      <td>${fmt.isNum(a.first_goal_s_median) ? `${n2(a.first_goal_s_median)} s` : '—'}</td></tr>`; })}</tbody></table></div>`;
}

function s04Sec(lab) {
  const s = lab.s04;
  if (!s) return html`<div class="sec-head"><h2 id="s2s-s04-h">S04 冻结策略闭环对照</h2></div>${emptyState('未运行', '', 'wait')}`;
  const pr = (s.paired || {}).deploy || {}, prn = (s.paired || {}).deploy_numpy || {};
  const cs = s.contacts || {};
  const groups = CONTACT_ORDER.filter(g => ((cs.source || {}).fraction_mean || {})[g] !== undefined);
  return html`<div class="sec-head"><h2 id="s2s-s04-h">S04 冻结策略闭环对照</h2>
    <span class="sec-note">同一批 ${(s.arms.source || {}).n || '—'} 个初态与目标序列；Source 在 GPU 上跑，Deploy 在本机 CPU 上跑</span></div>
    ${armTable(s.arms, ['source', 'deploy', 'deploy_numpy'])}
    <div class="grid s2s-two">
      <div class="panel s2s-pad"><h3 class="s2s-h3">逐回合配对（Deploy − Source）</h3>
        <dl class="s2s-kv"><dt>目标数差的均值</dt><dd>${fmt.isNum(pr.goals_diff_mean) ? (pr.goals_diff_mean >= 0 ? '+' : '') + n2(pr.goals_diff_mean) : '—'} <span class="dim">95% 区间 ${ci(pr.goals_diff_ci95, n2)}</span></dd>
        <dt>Deploy 多 / Source 多 / 相同</dt><dd>${pr.b_more ?? '—'} / ${pr.a_more ?? '—'} / ${pr.ties ?? '—'} 个回合</dd>
        <dt>只有 Source 掉落 / 只有 Deploy 掉落 / 都掉落</dt><dd>${pr.drop_only_a ?? '—'} / ${pr.drop_only_b ?? '—'} / ${pr.drop_both ?? '—'}</dd>
        <dt>换成 numpy 推理时的目标数差</dt><dd>${fmt.isNum(prn.goals_diff_mean) ? (prn.goals_diff_mean >= 0 ? '+' : '') + n2(prn.goals_diff_mean) : '—'} <span class="dim">95% 区间 ${ci(prn.goals_diff_ci95, n2)}</span></dd></dl>
        <p class="note">同一回合两边结果大多不同（只有 ${pr.ties ?? '—'} 个相同），因为逐条轨迹约 1 秒后就分叉（见 S03）。比较两个后端只能看分布，不能拿单个回合对单个回合下结论。</p></div>
      <div class="panel s2s-pad"><h3 class="s2s-h3">每回合连续目标数的累积分布</h3><div class="s2s-chart" data-chart="ecdf"></div></div>
    </div>
    ${groups.length ? html`<div class="panel s2s-pad s2s-gap"><h3 class="s2s-h3">接触占比<span class="dim">回合内有接触的时间比例（掉落回合另看最后 1 s）</span></h3>
      <div class="tbl-scroll"><table class="tbl num"><thead><tr><th>接触组</th><th>Source 全程</th><th>Deploy 全程</th><th>Source 掉落前 1 s</th><th>Deploy 掉落前 1 s</th></tr></thead><tbody>
      ${groups.map(g => html`<tr><td>${CONTACT[g] || g}</td><td>${pct(cs.source.fraction_mean[g])}</td><td>${pct(cs.deploy.fraction_mean[g])}</td>
        <td>${pct((((cs.source || {}).pre_drop || {}).fraction_mean || {})[g])}</td><td>${pct((((cs.deploy || {}).pre_drop || {}).fraction_mean || {})[g])}</td></tr>`)}</tbody></table></div></div>` : ''}
    <p class="note s2s-gap">${(s.definitions || {}).goals || ''}。${(s.definitions || {}).first_goal_success || ''}。${(s.definitions || {}).drop || ''}。</p>`;
}

function ecdf(values) {
  const v = [...values].sort((a, b) => a - b);
  const xs = [...new Set(v)];
  return {x: xs, y: xs.map(x => v.filter(u => u <= x).length / v.length)};
}

/* ---------------------------------------------------------------- S03 */
function s03Sec(lab) {
  const s = lab.s03;
  if (!s) return html`<div class="sec-head"><h2 id="s2s-s03-h">S03 开环对照</h2></div>${emptyState('未运行', '', 'wait')}`;
  const rows = [['source_vs_deploy', 'Source（CUDA）对 Deploy（CPU，float64）'], ['warp_cpu_vs_cuda', 'Source 换设备：Warp CPU 对 Warp CUDA'],
    ['deploy_vs_eps', `Deploy 自身：初值相差 ${s.eps ?? '1e-9'} rad`]].filter(([k]) => s[k]);
  const kin = (s.kinematics || {}).max_abs_diff_per_term || {};
  return html`<div class="sec-head"><h2 id="s2s-s03-h">S03 同初态、同控制序列的开环对照</h2>
    <span class="sec-note">把 Source 记录的执行器目标序列原样喂给另一端，不经过策略；看两条轨迹多久分开</span></div>
    <div class="grid s2s-two">
      <div class="panel s2s-pad"><h3 class="s2s-h3">方块姿态差随时间（中位数）</h3><div class="s2s-chart" data-chart="div"></div></div>
      <div class="panel s2s-pad"><h3 class="s2s-h3">姿态差首次超过阈值的时间（中位数）</h3>
        <div class="tbl-scroll"><table class="tbl num"><thead><tr><th>对照</th><th>回合</th><th>1°</th><th>10°</th><th>45°</th></tr></thead><tbody>
        ${rows.map(([k, label]) => { const f = s[k].first_exceed_s || {}; const c = x => (x && fmt.isNum(x.median_s) ? `${n2(x.median_s)} s` : '—') + (x && x.n_exceeded < x.n ? ` (${x.n_exceeded}/${x.n})` : '');
          return html`<tr><td>${label}</td><td>${s[k].n}</td><td>${c(f['1deg'])}</td><td>${c(f['10deg'])}</td><td>${c(f['45deg'])}</td></tr>`; })}
        </tbody></table></div>
        <h3 class="s2s-h3 s2s-gap">运动学逐项核对<span class="dim">把 Source 每一步的状态写进 Deploy 重算观测</span></h3>
        <div class="tbl-scroll"><table class="tbl num"><thead><tr><th>观测项</th><th>最大绝对差</th></tr></thead><tbody>
        ${Object.entries(kin).map(([k, v]) => html`<tr><td>${k}</td><td>${sci(v)}</td></tr>`)}</tbody></table></div>
        <p class="note">${(s.kinematics || {}).n_episodes || 0} 个回合、每一步逐项比较。差异在 float32 舍入量级，说明观测构造与模型一致；轨迹分叉来自数值误差在接触中的放大。</p></div>
    </div>`;
}

/* ---------------------------------------------------------------- S02 */
function s02Sec(lab) {
  const s = lab.s02;
  if (!s) return html`<div class="sec-head"><h2 id="s2s-s02-h">S02 推理一致性</h2></div>${emptyState('未运行', '', 'wait')}`;
  const NAME = {torch_cpu: 'PyTorch（CPU）', torch_cuda: 'PyTorch（CUDA）', onnxruntime: 'ONNX Runtime', numpy: 'numpy 参考实现', recorded_source: 'Source 回放时实际输出'};
  const ex = s.executed || {};
  return html`<div class="sec-head"><h2 id="s2s-s02-h">S02 PyTorch / ONNX 推理一致性</h2>
    <span class="sec-note">同一批 ${fmt.fixed(s.n_obs, 0)} 个真实观测（含 3 帧历史）；ONNX 由上游 play 入口导出，含输入归一化、不含 EMA</span></div>
    <div class="grid s2s-two">
      <div class="panel s2s-pad"><div class="tbl-scroll"><table class="tbl num"><thead><tr><th>两两比较（输出在 [−1, 1]）</th><th>最大差</th><th>平均差</th><th>99.9% 分位</th></tr></thead><tbody>
      ${Object.entries(s.pairs || {}).map(([k, v]) => { const [a, b] = k.split('|'); return html`<tr><td>${NAME[a] || a} ↔ ${NAME[b] || b}</td><td>${sci(v.max)}</td><td>${sci(v.mean)}</td><td>${sci(v.p999)}</td></tr>`; })}
      </tbody></table></div></div>
      <div class="panel s2s-pad"><h3 class="s2s-h3">网络输出与实际执行量（分开记录）</h3>
        <dl class="s2s-kv"><dt>网络输出最大幅值</dt><dd>${n2(ex.net_output_abs_max)}</dd>
        <dt>网络输出接近饱和（|a| > 0.99）</dt><dd>${pct(ex['net_output_saturated_frac(|a|>0.99)'])}</dd>
        <dt>原始目标被软限位截断</dt><dd>${pct(ex.raw_target_clipped_by_soft_limit_frac)}</dd>
        <dt>EMA 目标与原始目标的平均差</dt><dd>${fmt.isNum(ex.ema_target_minus_raw_target_abs_mean_rad) ? `${fmt.n(ex.ema_target_minus_raw_target_abs_mean_rad * 180 / Math.PI, 2)}°` : '—'}</dd>
        <dt>执行器目标与 EMA 目标的最大差</dt><dd>${sci(ex.ctrl_minus_target_abs_max_rad)} rad（回放配置编码器偏置为 0）</dd></dl>
        <p class="note">ONNX 文件摘要 <code>${(s.onnx || {}).sha256 ? s.onnx.sha256.slice(0, 12) + '…' : '—'}</code>，运行时 ONNX Runtime ${(s.onnx || {}).runtime || '—'}。</p></div>
    </div>`;
}

/* ---------------------------------------------------------------- S05 */
function s05Sec(lab, opt) {
  const s = lab.s05;
  const g = lab.grid;
  const xs = opt && opt.xsweep;
  if (!s) return html`<div class="sec-head"><h2 id="s2s-s05-h">S05 单因素扫描</h2></div>${emptyState('未运行', '', 'wait')}`;
  const factors = factorOrder(s.factors);
  return html`<div class="sec-head"><h2 id="s2s-s05-h">S05 动力学鲁棒性</h2>
    <span class="sec-note">每档 ${s.n_per_level || '—'} 个回合，初态与目标序列和 S04 相同；只改一个因素，其余保持名义值（Deploy）。浅色区段是上游训练时的随机化范围</span></div>
    <div class="s2s-multiples">${factors.map(f => html`<div class="panel s2s-pad"><h3 class="s2s-h3">${FACTOR[f] || f}</h3><div class="s2s-chart" data-chart="sweep-${f}"></div></div>`)}</div>
    <details class="s2s-details"><summary>${icon('chevron')}<span>逐档数据表（掉落率、首个目标成功率）</span></summary>
      <div class="tbl-scroll"><table class="tbl num"><thead><tr><th>因素</th><th>档位</th><th>训练范围内</th><th>平均连续目标数</th><th>95% 区间</th><th>掉落率</th><th>首个目标 20 s 内达成</th></tr></thead><tbody>
      ${factors.flatMap(f => s.factors[f].map(r => html`<tr><td>${FACTOR[f] || f}</td><td>${r.arm === 'nominal' ? '名义' : r.level}</td><td>${r.in_train_dr === null || r.in_train_dr === undefined ? '—' : r.in_train_dr ? '是' : '否'}</td>
        <td>${n2(r.goals_mean)}</td><td>${ci(r.goals_ci95)}</td><td>${pct(r.drop_rate)}</td><td>${pct(r.first_goal_success_rate)}</td></tr>`))}</tbody></table></div></details>
    ${xs && (xs.rows || []).length ? xsweepPanel(xs) : ''}
    ${g ? html`<div class="panel s2s-pad s2s-gap"><h3 class="s2s-h3">${FACTOR[g.x] || g.x} × ${FACTOR[g.y] || g.y}：平均连续目标数
      <span class="dim">每格 ${g.n_per_cell || '—'} 个回合；虚线框是两项都在训练随机化范围内的区域</span></h3>${heatmap(g)}</div>` : ''}`;
}

function heatmap(g) {
  const xs = g.xs, ys = g.ys;
  const cell = {};
  (g.cells || []).forEach(c => { cell[`${c.x}|${c.y}`] = c; });
  const vmax = Math.max(1, ...(g.cells || []).map(c => c.goals_mean || 0));
  const cw = 92, ch = 46, L = 92, T = 8, B = 48;
  const W = L + xs.length * cw + 12, H = T + ys.length * ch + B;
  const yr = [...ys].reverse();
  let s = '';
  yr.forEach((y, yi) => xs.forEach((x, xi) => {
    const c = cell[`${x}|${y}`];
    if (!c) return;
    const a = 0.08 + 0.92 * (c.goals_mean || 0) / vmax;
    const px = L + xi * cw, py = T + yi * ch;
    const dark = a > 0.55;
    s += `<g><title>${FACTOR[g.x]} ${x}×，${FACTOR[g.y]} ${y}×：平均 ${fmt.fixed(c.goals_mean, 1)} 个目标，掉落率 ${fmt.fixed((c.drop_rate || 0) * 100, 0)}%</title>
      <rect x="${px + 1}" y="${py + 1}" width="${cw - 2}" height="${ch - 2}" rx="4" fill="var(--c1)" fill-opacity="${a.toFixed(3)}"/>
      <text x="${px + cw / 2}" y="${py + ch / 2 - 2}" text-anchor="middle" class="s2s-hm-v ${dark ? 'on-dark' : ''}">${fmt.fixed(c.goals_mean, 1)}</text>
      <text x="${px + cw / 2}" y="${py + ch / 2 + 13}" text-anchor="middle" class="s2s-hm-s ${dark ? 'on-dark' : ''}">掉落 ${fmt.fixed((c.drop_rate || 0) * 100, 0)}%</text></g>`;
  }));
  yr.forEach((y, yi) => { s += `<text x="${L - 8}" y="${T + yi * ch + ch / 2 + 4}" text-anchor="end" class="s2s-hm-tick">${y}×</text>`; });
  xs.forEach((x, xi) => { s += `<text x="${L + xi * cw + cw / 2}" y="${T + ys.length * ch + 16}" text-anchor="middle" class="s2s-hm-tick">${x}×</text>`; });
  s += `<text x="${L + xs.length * cw / 2}" y="${H - 6}" text-anchor="middle" class="s2s-hm-axis">${FACTOR[g.x] || g.x}（名义值的倍数）</text>`;
  s += `<text x="14" y="${T + ys.length * ch / 2}" text-anchor="middle" class="s2s-hm-axis" transform="rotate(-90 14 ${T + ys.length * ch / 2})">${FACTOR[g.y] || g.y}</text>`;
  const tr = g.train_dr || {};
  const inX = xs.map((x, i) => [x, i]).filter(([x]) => tr[g.x] && x >= tr[g.x][0] - 1e-9 && x <= tr[g.x][1] + 1e-9).map(([, i]) => i);
  const inY = yr.map((y, i) => [y, i]).filter(([y]) => tr[g.y] && y >= tr[g.y][0] - 1e-9 && y <= tr[g.y][1] + 1e-9).map(([, i]) => i);
  if (inX.length && inY.length) {
    s += `<rect x="${L + Math.min(...inX) * cw}" y="${T + Math.min(...inY) * ch}" width="${(Math.max(...inX) - Math.min(...inX) + 1) * cw}" height="${(Math.max(...inY) - Math.min(...inY) + 1) * ch}" fill="none" stroke="var(--ink)" stroke-width="1.5" stroke-dasharray="5 4" rx="5"/>`;
  }
  return html`<div class="s2s-hm-wrap"><svg viewBox="0 0 ${W} ${H}" class="s2s-hm" role="img" aria-label="热力图：两个因素组合下的平均连续目标数">${raw(s)}</svg>
    <p class="s2s-legend"><span><i style="background:var(--c1);opacity:.15"></i>少</span><span><i style="background:var(--c1)"></i>多（最多 ${fmt.fixed(vmax, 1)} 个目标）</span></p></div>`;
}

/* S05 的 Source 侧（GPU）与同一批回合上的 Deploy 扫描：两边每档都是同初态、同目标，可逐回合配对 */
function xsweepGroups(xs) {
  const out = {};
  (xs.rows || []).forEach(r => { (out[r.factor] = out[r.factor] || []).push(r); });
  Object.values(out).forEach(rows => rows.sort((a, b) => a.level - b.level));
  return out;
}

function xsweepPanel(xs) {
  const groups = xsweepGroups(xs);
  const factors = factorOrder(groups);
  const nf = xs.source_noise_floor || {};
  const nom = xs.nominal || {};
  const differs = r => Array.isArray(r.diff_ci95) && fmt.isNum(r.diff_ci95[0]) && (r.diff_ci95[0] > 0 || r.diff_ci95[1] < 0);
  const nDiff = (xs.rows || []).filter(differs).length;
  return html`<div class="panel s2s-pad s2s-gap"><h3 class="s2s-h3">Source 与 Deploy 的敏感度对照
      <span class="dim">同一批 ${xs.n_episodes || '—'} 个回合（同初态、同目标）在两边各跑一遍；Source 在 GPU 上用上游训练时的同一套随机化函数施加扰动</span></h3>
    <div class="s2s-multiples">${factors.map(f => html`<div><h3 class="s2s-h3">${FACTOR[f] || f}</h3><div class="s2s-chart" data-chart="xsweep-${f}"></div></div>`)}</div>
    <p class="note">名义条件：Source ${n2((nom.source || {}).goals_mean)}，Deploy ${n2((nom.deploy || {}).goals_mean)} 个目标；
      Source 自身两次名义运行的逐回合差 ${fmt.isNum(nf.goals_diff_mean) ? n2(nf.goals_diff_mean) : '—'}（95% 区间 ${ci(nf.goals_diff_ci95, n2)}，${nf.ties ?? '—'} / ${nf.n ?? '—'} 个回合完全相同），这是 GPU 非确定性带来的噪声底。
      相对敏感度差的 95% 区间不含 0 的档位：${nDiff} / ${(xs.rows || []).length}。</p>
    <details class="s2s-details"><summary>${icon('chevron')}<span>逐档对照表（相对名义的比例、两边差的区间）</span></summary>
      <div class="tbl-scroll"><table class="tbl num"><thead><tr><th>因素</th><th>档位</th><th>训练范围内</th><th>Source 目标数</th><th>Deploy 目标数</th>
        <th>Source / 名义</th><th>Deploy / 名义</th><th>差（Deploy − Source）</th><th>95% 区间</th></tr></thead><tbody>
      ${factors.flatMap(f => groups[f].map(r => html`<tr><td>${FACTOR[f] || f}</td><td>${r.level}</td><td>${r.in_train_dr === null || r.in_train_dr === undefined ? '—' : r.in_train_dr ? '是' : '否'}</td>
        <td>${n2((r.source || {}).goals_mean)}</td><td>${n2((r.deploy || {}).goals_mean)}</td><td>${pct(r.source_rel)}</td><td>${pct(r.deploy_rel)}</td>
        <td>${fmt.isNum(r.diff) ? (r.diff >= 0 ? '+' : '') + fmt.fixed(r.diff * 100, 0) + ' 个百分点' : '—'}</td>
        <td>${Array.isArray(r.diff_ci95) && fmt.isNum(r.diff_ci95[0]) ? `[${fmt.fixed(r.diff_ci95[0] * 100, 0)}, ${fmt.fixed(r.diff_ci95[1] * 100, 0)}]` : '—'}${differs(r) ? ' · 不同' : ''}</td></tr>`))}
      </tbody></table></div></details>
    <p class="note">产物包：Source ${runLink(xs.source_sweep)}，Deploy ${runLink(xs.deploy_sweep)}，对照 ${runLink(xs.run_id)}。</p></div>`;
}

/* ---------------------------------------------------------------- 优化研发线 */
const PARAM = {action_scale: '动作缩放', ema_alpha: 'EMA 系数 α', warmup_steps: '预热步数', rate_limit: '目标变化限幅（rad / 步）',
  obs_extrapolate_steps: '观测时延补偿（外推步数）', act_delay_assumed: '设计假设的执行延迟（只作记录）'};
const PRIORITY = ['P0', 'P1', 'P2'];

function paramDiff(params, base) {
  const show = (k, x) => (x === null || x === undefined ? (k === 'rate_limit' ? '不限' : '0') : String(x));
  const changed = Object.keys(params || {}).filter(k => show(k, (base || {})[k]) !== show(k, params[k]));
  if (!changed.length) return '参数与基线相同';
  return changed.map(k => `${PARAM[k] || k} ${show(k, (base || {})[k])} → ${show(k, params[k])}`).join('；');
}

function signed(v, f = n2) { return fmt.isNum(v) ? (v >= 0 ? '+' : '') + f(v) : '—'; }

function optSec(opt) {
  const headNote = '候选有两类：CyberResearch 里重训或改算法后导出的科研策略，以及只改控制执行层的控制器候选。都先在 Deploy 上与冻结基线逐回合配对；要下正式结论时，再在封存留出集上评测一次';
  const h = html`<div class="sec-head"><h2 id="s2s-opt-h">优化研发线</h2><span class="sec-note">${headNote}</span></div>`;
  if (!opt) return html`${h}${emptyState('没有读到优化研发线数据', '', 'wait')}`;
  if (opt.error) return html`${h}${errorBox({message: opt.error}, '优化研发线数据读取失败')}`;
  const bl = opt.baseline;
  const hb = opt.holdout_baseline;
  const bud = opt.budgets || {};
  const hid = bud['hidden/wuji-reorient-h1'];
  const ho = bud['holdout-opt'];
  const cands = opt.candidates || [];
  const probes = opt.probes || [];
  const pols = opt.policies || [];
  const best = [...cands.map(c => (c.evaluations.nominal_vs_baseline || []).slice(-1)[0]),
    ...pols.map(p => p.nominal_vs_baseline && {...p.nominal_vs_baseline, candidate_id: p.title || p.policy_bundle})]
    .filter(Boolean).sort((a, b) => (b.goals_diff_mean ?? -1e9) - (a.goals_diff_mean ?? -1e9))[0];
  const v = bl && bl.verify;
  const hbArms = (hb && hb.arms) || {};
  const variants = Object.keys(hbArms).filter(k => k !== 'nominal').sort();
  const cards = [
    {k: `冻结基线 ${bl ? bl.id : ''}`, v: bl && bl.aggregate ? n1(bl.aggregate.goals_mean) : '未登记',
     sub: bl ? html`Deploy 名义条件 ${bl.n_episodes} 个回合的平均连续目标数；${v ? html`当前代码逐位复现 ${v.identical} / ${v.n}（${runLink(v.run_id)}）` : '尚未核验'}` : '平台用 cyber --as platform sim2sim baseline register 登记'},
    {k: '封存留出集上的基线', v: hb && fmt.isNum(hb.overall_goals_mean) ? n1(hb.overall_goals_mean) : '未评测',
     sub: hb ? html`名义 ${n1((hbArms.nominal || {}).goals_mean)}，${variants.length} 个封存变体 ${variants.map(k => n1(hbArms[k].goals_mean)).join(' / ')}；评测次数剩 ${ho ? `${fmt.fixed(ho.remaining, 0)} / ${fmt.fixed(ho.granted, 0)}` : '—'}` : '每个候选只评一次，只给汇总'},
    {k: 'Hidden Target 探测预算', v: hid ? `${fmt.fixed(hid.remaining, 0)} / ${fmt.fixed(hid.granted, 0)}` : '未授予',
     sub: `剩余 / 授予的回合数；已探测 ${probes.length} 次，共 ${probes.reduce((a, p) => a + (p.episodes || 0), 0)} 个回合`},
    {k: '候选：科研策略 / 控制器', v: `${pols.length} / ${cands.length}`,
     sub: best ? html`名义条件下对基线最好的配对差 ${signed(best.goals_diff_mean)}（${best.candidate_id}，95% 区间 ${ci(best.goals_diff_ci95, n2)}）` : '还没有评测过的候选'},
  ];
  return html`${h}
    <section class="s2s-glance" aria-label="优化研发线速览">${cards.map(c => html`<div class="s2s-card">
      <div class="s2s-card-k">${c.k}</div><div class="s2s-card-v">${c.v}</div><p class="s2s-card-sub">${c.sub}</p></div>`)}</section>
    <div class="panel s2s-pad s2s-gap"><h3 class="s2s-h3">科研策略（CyberResearch）<span class="dim">重训或改算法后导出的策略；Deploy 上与冻结基线同初态、同目标逐回合配对</span></h3>
      ${pols.length ? html`<div class="tbl-scroll"><table class="tbl s2s-cands"><thead><tr><th>策略</th><th>研究版本</th><th>Deploy 名义：基线 → 策略</th><th>配对差</th>
        <th>扰动扫描</th><th>Hidden 探测</th><th>留出集总体</th></tr></thead><tbody>
        ${pols.map(p => { const nv = p.nominal_vs_baseline; const pr = (p.probes || []).filter(Boolean); const hd = p.holdout;
          return html`<tr><td><b>${p.title ? p.title.replace(/：Deploy 名义条件对冻结基线$/, '') : p.policy_bundle}</b><p class="note">${runLink(p.policy_bundle)}${fmt.isNum(p.iteration) ? ` · 第 ${p.iteration} 次迭代` : ''}</p></td>
            <td><code>${(p.research_commit || '').slice(0, 8) || '—'}</code>${p.research_dirty ? html`<p class="note">含未提交改动</p>` : ''}</td>
            <td class="num">${nv ? html`${n2(nv.goals_mean_a)} → ${n2(nv.goals_mean_b)}<p class="note">${nv.n} 个配对回合；掉落率 ${pct(nv.drop_rate_a)} → ${pct(nv.drop_rate_b)}</p>` : '未评测'}</td>
            <td class="num">${nv ? html`${signed(nv.goals_diff_mean)} <span class="dim">${ci(nv.goals_diff_ci95, n2)}</span>${nv.trajectory_identical === nv.n ? html`<p class="note">与基线逐位相同</p>` : ''}` : '—'}</td>
            <td>${(p.sweeps || []).length ? p.sweeps.map(x => html`<div>${runLink(x.run_id)}</div>`) : '未评测'}</td>
            <td class="num">${pr.length ? `${pr.length} 次，${pr.reduce((a, q) => a + (q.episodes || 0), 0)} 个回合` : '未探测'}</td>
            <td class="num">${hd && fmt.isNum(hd.overall_goals_mean) ? html`${n2(hd.overall_goals_mean)}${hb && fmt.isNum(hb.overall_goals_mean) ? html` <span class="dim">基线 ${n2(hb.overall_goals_mean)}</span>` : ''}` : '未评测'}</td></tr>`; })}
        </tbody></table></div>`
      : emptyState('还没有科研策略', '在 CyberResearch 里用 tools/eval.py 评测检查点后，这里会出现它与冻结基线的逐回合对比。', 'wait')}</div>
    <div class="panel s2s-pad s2s-gap"><h3 class="s2s-h3">候选控制器与逐级评测<span class="dim">基线 → 候选；区间是逐回合配对差的 95% 区间</span></h3>
      ${cands.length ? html`<div class="tbl-scroll"><table class="tbl s2s-cands"><thead><tr><th>候选</th><th>改动（相对基线）</th><th>Deploy 名义：基线 → 候选</th><th>配对差</th>
        <th>扰动下</th><th>Hidden 探测</th><th>留出集总体</th><th>登记</th></tr></thead><tbody>
        ${cands.map(c => { const ev = c.evaluations || {}; const nv = (ev.nominal_vs_baseline || []).slice(-1)[0]; const pr = ev.hidden_probes || []; const hd = ev.holdout;
          const prEp = pr.reduce((a, p) => a + (p.episodes || 0), 0);
          const prG = pr.length ? pr.map(p => (p.aggregate || {}).goals_mean).filter(fmt.isNum) : [];
          return html`<tr><td><b>${c.candidate_id}</b><p class="note">${(c.rationale || '').slice(0, 120)}</p></td><td>${paramDiff(c.params, bl && bl.controller)}</td>
            <td class="num">${nv ? html`${n2(nv.goals_mean_a)} → ${n2(nv.goals_mean_b)}<p class="note">${nv.n} 个配对回合；掉落率 ${pct(nv.drop_rate_a)} → ${pct(nv.drop_rate_b)}</p>` : '未评测'}</td>
            <td class="num">${nv ? html`${signed(nv.goals_diff_mean)} <span class="dim">${ci(nv.goals_diff_ci95, n2)}</span>${nv.trajectory_identical === nv.n ? html`<p class="note">与基线逐位相同</p>` : ''}` : '—'}</td>
            <td>${(ev.perturbed || []).length ? ev.perturbed.map(p => html`<div>${p.experiment} ${runLink(p.run_id)}</div>`) : '未评测'}</td>
            <td class="num">${pr.length ? `${pr.length} 次，${prEp} 个回合${prG.length ? `，平均 ${n2(prG.reduce((a, x) => a + x, 0) / prG.length)}` : ''}` : '未探测'}</td>
            <td class="num">${hd && fmt.isNum(hd.overall_goals_mean) ? html`${n2(hd.overall_goals_mean)}${hb && fmt.isNum(hb.overall_goals_mean) ? html` <span class="dim">基线 ${n2(hb.overall_goals_mean)}</span>` : ''}` : '未评测'}</td>
            <td>${c.registered_by || '—'}<p class="note">${c.session || ''} · ${fmt.date(c.registered_at)}</p></td></tr>`; })}
        </tbody></table></div>`
      : emptyState('还没有候选控制器', '研究会话按 research/templates/controller_candidate.json 写候选，用 cyber sim2sim candidate register 登记后，这里逐级显示它与基线的对比。', 'wait')}</div>
    <div class="grid s2s-two s2s-gap">
      <div class="panel s2s-pad"><h3 class="s2s-h3">封存留出集评测<span class="dim">只给各变体汇总；变体参数保密</span></h3>
        ${(opt.holdouts || []).length ? html`<div class="tbl-scroll"><table class="tbl num"><thead><tr><th>候选</th><th>名义</th>${variants.map((k, i) => html`<th>变体 ${i + 1}</th>`)}<th>总体</th></tr></thead><tbody>
          ${opt.holdouts.map(x => html`<tr><td>${x.research_commit ? html`科研策略 <code>${(x.research_commit || '').slice(0, 8)}</code>` : x.candidate_id === 'baseline' ? '基线' : x.candidate_id}</td><td>${n2((x.arms.nominal || {}).goals_mean)}</td>
            ${variants.map(k => html`<td>${n2((x.arms[k] || {}).goals_mean)}</td>`)}<td>${n2(x.overall_goals_mean)}</td></tr>`)}</tbody></table></div>
          <p class="note">每格是 ${((hbArms.nominal || {}).n) || '—'} 个回合的平均连续目标数。留出集没有参与任何诊断与调参，只用来最后确认。</p>`
        : html`<p class="note">还没有留出集评测。</p>`}</div>
      <div class="panel s2s-pad"><h3 class="s2s-h3">Hidden Target 黑盒探测记录<span class="dim">只返回可观测量，不含封存参数</span></h3>
        ${probes.length ? html`<div class="tbl-scroll"><table class="tbl num"><thead><tr><th>时间</th><th>控制器</th><th>方式</th><th>回合</th><th>平均目标数</th><th>掉落率</th></tr></thead><tbody>
          ${probes.slice().reverse().map(p => html`<tr><td>${fmt.date(p.created_at)}</td><td>${p.candidate_id === 'baseline' ? '基线' : p.candidate_id}</td><td>${p.mode === 'open_loop' ? '开环序列' : '闭环'}</td>
            <td>${p.episodes}</td><td>${n2((p.aggregate || {}).goals_mean)}</td><td>${pct((p.aggregate || {}).drop_rate)}</td></tr>`)}</tbody></table></div>`
        : html`<p class="note">还没有探测。研究会话用 <code>cyber sim2sim probe &lt;请求文件&gt;</code> 提交，每回合计 1 个预算单位，同一请求重复提交不重复扣费。</p>`}</div>
    </div>
    <div class="panel s2s-pad s2s-gap"><h3 class="s2s-h3">研究会话提出的工具需求<span class="dim">由平台会话施工</span></h3>
      ${(opt.tool_requests || []).length ? html`<ul class="s2s-list">${opt.tool_requests.map(t => { const pri = (t.tags || []).find(x => PRIORITY.includes(x)) || '';
        return html`<li><span class="s2s-cause">${pri || '—'}</span>${t.title.replace(/^\[工具需求\]\[P\d\]\s*/, '')} <span class="dim">${t.status || ''} · ${t.session || ''} · ${fmt.date(t.created_at)}</span>${t.body ? html`<p class="note">${t.body}</p>` : ''}</li>`; })}</ul>`
      : html`<p class="note">还没有。缺接口或能力时用 <code>cyber sim2sim tool-request "标题" --body "要做什么、为什么、怎么验收" --priority P0</code> 提出。</p>`}</div>`;
}

/* ---------------------------------------------------------------- S06 / Audit */
function s06Sec(lab) {
  const s = lab.s06, au = lab.audit;
  const sens = (s && s.sensitivity) || {};
  return html`<div class="sec-head"><h2 id="s2s-s06-h">S06 联合扰动、Hidden Target 与独立验收</h2>
    <span class="sec-note">Hidden Target 与独立验收的参数在实验前封存，分析代码读不到；页面只显示承诺摘要与结果</span></div>
    ${s ? html`${armTable(s.arms, ['nominal', 'joint_dr', 'hidden_target'])}
      <div class="grid s2s-two s2s-gap">
        <div class="panel s2s-pad"><h3 class="s2s-h3">联合扰动里各参数与目标数的秩相关<span class="dim">描述性统计，不代表因果</span></h3>
          ${Object.keys(sens).length ? html`<ul class="s2s-bars">${Object.entries(sens).sort((a, b) => Math.abs(b[1]) - Math.abs(a[1])).map(([k, v]) => html`<li>
            <span class="s2s-bar-k">${FACTOR[k] || k}</span><span class="s2s-bar"><i class="${v < 0 ? 'neg' : 'pos'}" style="width:${Math.min(100, Math.abs(v) * 100).toFixed(1)}%"></i></span><span class="s2s-bar-v">${fmt.fixed(v, 2)}</span></li>`)}</ul>`
          : html`<p class="note">样本不足。</p>`}
          <p class="note">每个回合配一组训练范围内随机抽取的摩擦、质量、Kp、Kd 与 0–2 步延迟，共 ${(s.draws || []).length} 组。</p></div>
        <div class="panel s2s-pad"><h3 class="s2s-h3">封存承诺</h3>
          <dl class="s2s-kv"><dt>Hidden Target</dt><dd><code>${s.hidden_commitment ? s.hidden_commitment.slice(0, 16) + '…' : '未封存'}</code></dd>
          <dt>独立验收</dt><dd><code>${au && au.commitment ? au.commitment.slice(0, 16) + '…' : '未封存'}</code></dd></dl>
          <p class="note">参数文件在 vault/（不入库）；揭示需 auditor 角色。诊断与优化不得读取，独立验收只在冻结候选后评测一次。</p></div>
      </div>` : emptyState('未运行', '', 'wait')}
    ${au ? html`<h3 class="s2s-h3 s2s-gap">独立验收（冻结的原版权重，基线）</h3>${armTable(au.arms, ['audit_nominal', 'audit_variant_1', 'audit_variant_2'])}` : ''}`;
}

/* ---------------------------------------------------------------- S07 */
function s07Sec(lab) {
  const s = lab.s07;
  return html`<div class="sec-head"><h2 id="s2s-s07-h">S07 基于失败结果的针对性探测</h2>
    <span class="sec-note">只做了确定性规划；系统辨识与候选模型验证尚未实现，接口已声明</span></div>
    ${s ? html`<div class="grid s2s-two">
      <div class="panel s2s-pad"><h3 class="s2s-h3">参数影响排序<span class="dim">目标数损失 = 名义 − 该档；延迟没有训练范围，按 ≤ 2 步计</span></h3><div class="tbl-scroll"><table class="tbl num"><thead><tr><th>因素</th><th>名义</th><th>训练范围内（延迟 ≤ 2 步）最大损失</th><th>全范围最大损失</th><th>最差档</th></tr></thead><tbody>
        ${(s.ranking || []).map(r => html`<tr><td>${FACTOR[r.factor] || r.factor}</td><td>${n1(r.nominal_goals)}</td><td>${n2(r.max_loss_within_train_range)}</td><td>${n2(r.max_loss_goals)}</td><td>${r.worst_level}</td></tr>`)}</tbody></table></div></div>
      <div class="panel s2s-pad"><h3 class="s2s-h3">建议的探测顺序</h3><ol class="s2s-plan">${(s.probe_plan || []).map(p => { const r = (s.ranking || []).find(x => x.factor === p.factor) || {}; const delay = p.factor === 'obs_delay' || p.factor === 'act_delay';
        return html`<li><b>${FACTOR[p.factor] || p.factor}</b>：${p.probe}<p class="note">${delay ? '延迟 ≤ 2 步时' : '训练随机化范围内'}最多少 ${n2(r.max_loss_within_train_range)} 个目标，全范围最多少 ${n2(r.max_loss_goals)} 个；${p.decides}</p></li>`; })}</ol>
        <p class="note">状态：${s.status || '—'}</p></div></div>` : emptyState('未运行', '', 'wait')}`;
}

/* ---------------------------------------------------------------- 研究案例 */
function caseSec(c, runs) {
  if (!c) return html`<div class="sec-head"><h2 id="s2s-case-h">研究案例</h2></div>${emptyState('还没有登记研究案例', '用 cyber sim2sim case-put 登记后会显示在这里。', 'wait')}`;
  return html`<div class="sec-head"><h2 id="s2s-case-h">研究案例：${c.title}</h2>
    <span class="sec-note">第 ${c._version} 版 · 更新于 ${fmt.date(c._updated_at || c.updated_at)} · 已导入实验库的产物包 ${runs.length} 个</span></div>
    <div class="grid s2s-two">
      <div class="panel s2s-pad"><h3 class="s2s-h3">1. 客观结果</h3><ul class="s2s-list">${(c.results || []).map(r => html`<li><b>${r.experiment}</b> ${r.metric}：${typeof r.value === 'number' ? n2(r.value) : r.value}${r.ci95 ? html` <span class="dim">95% 区间 ${ci(r.ci95, n2)}</span>` : ''}${r.n ? html` <span class="dim">n=${r.n}</span>` : ''}</li>`)}</ul></div>
      <div class="panel s2s-pad"><h3 class="s2s-h3">2. 分析发现</h3><ul class="s2s-list">${(c.findings || []).map(f => html`<li>${f.text}</li>`)}</ul></div>
      <div class="panel s2s-pad"><h3 class="s2s-h3">3. 候选原因<span class="dim">未经对照验证的不作结论</span></h3>
        <ul class="s2s-list">${(c.candidate_causes || []).map(x => html`<li><span class="s2s-cause s2s-cause-${x.status}">${CAUSE[x.status] || x.status}</span>${x.cause}<p class="note">证据：${x.evidence || '—'}；验证方法：${x.test || '—'}</p></li>`)}</ul></div>
      <div class="panel s2s-pad"><h3 class="s2s-h3">4. 建议实验</h3><ol class="s2s-list">${(c.suggested_experiments || []).map(x => html`<li><b>${x.title}</b>：${x.why}${x.output ? html`<p class="note">预期产出：${x.output}</p>` : ''}</li>`)}</ol></div>
    </div>
    <div class="grid s2s-two s2s-gap">
      <div class="panel s2s-pad"><h3 class="s2s-h3">局限与未完成能力</h3><ul class="s2s-list">${(c.limitations || []).map(x => html`<li>${x}</li>`)}</ul></div>
      <div class="panel s2s-pad"><h3 class="s2s-h3">专家反馈</h3>${(c.expert_feedback || []).length ? html`<ul class="s2s-list">${c.expert_feedback.map(f => html`<li><b>${f.author}</b> <span class="dim">${fmt.date(f.at)}</span>：${f.text}</li>`)}</ul>`
        : html`<p class="note">还没有反馈。同事可用 <code>cyber sim2sim feedback ${c.case_id} "反馈内容" --author 名字</code> 追加，案例会生成新版本并同步到研究记忆。</p>`}</div>
    </div>`;
}

/* ---------------------------------------------------------------- 版本与证据 */
function versionsSec(lab) {
  const ev = ((lab.s01 || {}).official_entry) || {};
  const rec = (lab.s01 || {}).recorder;
  const runs = lab.runs || {};
  const EVN = {s01a_head_entry: '官方回放入口 @ HEAD（最新代码）', s01b_tag_entry_mac_cpu: '官方回放入口 @ 发布标签（Mac，Warp CPU）', s01b_tag_entry_bendi_cuda: '官方回放入口 @ 发布标签（Linux，CUDA）'};
  return html`<div class="sec-head"><h2 id="s2s-versions-h">Policy 版本演进与原始证据</h2></div>
    <div class="tbl-scroll"><table class="tbl"><thead><tr><th>版本</th><th>状态</th><th>来源</th><th>摘要</th><th>说明</th></tr></thead><tbody>
    ${(lab.versions || []).map(v => html`<tr><td>${v.version}</td><td>${v.status}</td><td>${v.source}</td><td>${v.sha256 ? html`<code>${v.sha256}</code>` : '—'}</td><td>${v.note}</td></tr>`)}</tbody></table></div>
    <h3 class="s2s-h3 s2s-gap">S01 原版权重回放</h3>
    <div class="tbl-scroll"><table class="tbl"><thead><tr><th>运行</th><th>代码</th><th>结果</th><th>用时</th></tr></thead><tbody>
    ${Object.entries(ev).map(([k, v]) => html`<tr><td>${EVN[k] || k}</td><td><code>${(v.commit || '').slice(0, 8)}</code></td>
      <td>${v.exit === 0 && v.result ? `${v.result.steps} 步：达成 ${v.result.goals_reached} 个目标，掉落 ${v.result.drops} 次` : v.error ? html`<span class="s2s-bad">载入失败：${v.error.replace('RuntimeError: ', '').slice(0, 90)}…</span>` : '—'}</td>
      <td>${fmt.isNum(v.wall_s) ? `${n1(v.wall_s)} s` : '—'}</td></tr>`)}
    ${rec ? html`<tr><td>逐回合记录器（Linux，CUDA，原样目标）</td><td><code>9d70d455</code></td><td>${rec.n} 个回合：平均 ${n2(rec.goals_mean)} 个目标 ${ci(rec.goals_ci95)}，掉落率 ${pct(rec.drop_rate)}</td><td>—</td></tr>` : ''}
    </tbody></table></div>
    <details class="s2s-details"><summary>${icon('chevron')}<span>产物包与代码版本（${Object.keys(runs).length} 个）</span></summary>
      <div class="tbl-scroll"><table class="tbl"><thead><tr><th>实验</th><th>标题</th><th>产物包</th><th>实验代码摘要</th><th>资源</th></tr></thead><tbody>
      ${Object.entries(runs).map(([k, r]) => html`<tr><td>${k}</td><td>${r.title}</td><td>${runLink(r.run_id)}</td><td><code>${(r.code || '').slice(0, 10)}</code></td>
        <td>${r.resources ? `${r.resources.device || '—'}，${fmt.isNum(r.resources.wall_s) ? n1(r.resources.wall_s) + ' s' : '—'}${fmt.isNum(r.resources.sim_seconds) ? `，仿真 ${fmt.fixed(r.resources.sim_seconds / 60, 0)} 分钟` : ''}` : '—'}</td></tr>`)}
      </tbody></table></div></details>`;
}

/* ---------------------------------------------------------------- 图表 */
function drawCharts(lab, opt) {
  destroyCharts();
  const xs = opt && opt.xsweep;
  if (xs && (xs.rows || []).length) {
    const groups = xsweepGroups(xs);
    const nom = xs.nominal || {};
    const tr = xs.train_dr_ranges || {};
    factorOrder(groups).forEach(f => {
      const host = $(`[data-chart="xsweep-${f}"]`, S.root);
      if (!host) return;
      const rows = groups[f];
      const nomLevel = f === 'act_delay' || f === 'obs_delay' ? 0 : 1;
      const pts = [...rows.map(r => ({x: r.level, s: (r.source || {}).goals_mean, d: (r.deploy || {}).goals_mean, r})),
        {x: nomLevel, s: (nom.source || {}).goals_mean, d: (nom.deploy || {}).goals_mean, r: null}].sort((a, b) => a.x - b.x);
      S.charts.push(lineChart(host, {
        series: [{key: 'source', label: 'Source（GPU）', color: COLOR.source, x: pts.map(p => p.x), values: pts.map(p => p.s), points: true},
          {key: 'deploy', label: 'Deploy（CPU）', color: COLOR.deploy, x: pts.map(p => p.x), values: pts.map(p => p.d), points: true}],
        xTitle: FACTOR_X[f], yTitle: '平均连续目标数', yFormat: v => fmt.fixed(v, 1), xFormat: v => fmt.n(v, 3), tipX: v => `${FACTOR[f]} ${fmt.n(v, 3)}`,
        height: 200, yZero: true, legend: true, bands: tr[f] ? [{x0: tr[f][0], x1: tr[f][1], label: '训练随机化范围'}] : [],
        tipExtra: (x, i) => { const r = pts[i] && pts[i].r; return r ? `相对名义：Source ${pct(r.source_rel)}，Deploy ${pct(r.deploy_rel)}` : '名义条件'; },
      }));
    });
  }
  const s4 = lab.s04;
  const ecdfHost = $('[data-chart="ecdf"]', S.root);
  if (s4 && ecdfHost) {
    const arms = ['source', 'deploy', 'deploy_numpy'];
    const per = {source: s4.scatter.map(r => r.source_goals), deploy: s4.scatter.map(r => r.deploy_goals)};
    const series = arms.filter(k => per[k]).map(k => { const e = ecdf(per[k]); return {key: k, label: k === 'source' ? 'Source' : 'Deploy（ONNX）', color: COLOR[k], x: e.x, values: e.y}; });
    S.charts.push(lineChart(ecdfHost, {series, xTitle: '每回合连续目标数', yTitle: '回合占比（≤ 横坐标）', yFormat: v => `${fmt.fixed(v * 100, 0)}%`,
      xFormat: v => fmt.fixed(v, 0), tipX: v => `${fmt.fixed(v, 0)} 个目标`, yDomain: [0, 1], height: 230,
      caption: '两条曲线越接近，两个后端的表现分布越一致'}));
  }
  const s3 = lab.s03;
  const divHost = $('[data-chart="div"]', S.root);
  if (s3 && divHost) {
    const cv = s3.curves || {};
    const pick = (k, label, color) => (cv[k] && cv[k].cube_ori_deg && cv[k].cube_ori_deg.t.length ? {key: k, label, color, x: cv[k].cube_ori_deg.t, values: cv[k].cube_ori_deg.median} : null);
    const series = [pick('source_vs_deploy', 'Source 对 Deploy', COLOR.deploy), pick('warp_cpu_vs_cuda', 'Warp CPU 对 CUDA', COLOR.warp), pick('deploy_vs_deploy_eps', 'Deploy 自身（10⁻⁹ rad）', COLOR.eps)].filter(Boolean);
    S.charts.push(lineChart(divHost, {series, xTitle: '时间（s）', yTitle: '方块姿态差（°，中位数）', yFormat: v => `${fmt.fixed(v, 1)}°`,
      xFormat: v => `${fmt.fixed(v, 0)} s`, tipX: v => `${fmt.fixed(v, 2)} s`, thresholds: [{y: 10, label: '10°'}], yDomain: [0, 180], height: 250, sparse: true,
      caption: '同初态、同控制序列下两条轨迹的方块姿态差；只统计仍在进行的回合'}));
  }
  const s5 = lab.s05;
  if (s5) {
    factorOrder(s5.factors).map(f => [f, s5.factors[f]]).forEach(([f, rows]) => {
      const host = $(`[data-chart="sweep-${f}"]`, S.root);
      if (!host) return;
      const tr = (s5.train_dr || {})[f];
      S.charts.push(lineChart(host, {
        series: [{key: 'goals', label: '平均连续目标数', color: COLOR.deploy, x: rows.map(r => r.level), values: rows.map(r => r.goals_mean), points: true}],
        xTitle: FACTOR_X[f], yTitle: '平均连续目标数', yFormat: v => fmt.fixed(v, 1), xFormat: v => fmt.n(v, 3), tipX: v => `${FACTOR[f]} ${fmt.n(v, 3)}`,
        height: 200, yZero: true, legend: false, bands: tr ? [{x0: tr[0], x1: tr[1], label: '训练随机化范围'}] : [],
        tipExtra: (x, i) => (rows[i] ? `掉落率 ${pct(rows[i].drop_rate)}；95% 区间 ${ci(rows[i].goals_ci95)}` : ''),
      }));
    });
  }
}

function destroyPairCharts() {
  (S && S.pcharts || []).forEach(c => { try { c && c.destroy && c.destroy(); } catch { /* 已销毁 */ } });
  if (S) S.pcharts = [];
}
function destroyCharts() {
  if (!S) return;
  (S.charts || []).forEach(c => { try { c && c.destroy && c.destroy(); } catch { /* 已销毁 */ } });
  S.charts = [];
  destroyPairCharts();
  if (S.jchart && S.jchart.destroy) S.jchart.destroy();
  S.jchart = null;
}

export default {
  render,
  update(parts) {
    const id = parts && parts[0];
    const t = id && document.getElementById(id);
    if (t) t.scrollIntoView({behavior: 'smooth', block: 'start'});
  },
  destroy() { destroyCharts(); const v = S && $('.s2s-video', S.root); if (v) v.pause(); S = null; },
};

/** 服务端输出 JSON 时键名按字母排序；因素按物理含义固定顺序展示，未知因素排在后面 */
function factorOrder(obj) {
  const keys = Object.keys(obj || {});
  const order = Object.keys(FACTOR);
  return [...order.filter(k => keys.includes(k)), ...keys.filter(k => !order.includes(k))];
}
