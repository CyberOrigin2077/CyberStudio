/* 总览（#overview）：一页回答三件事——在研究什么、最新结果如何、还有哪些没完成。
   首屏：研究对象与完成情况（完成度、评测覆盖）；最新结果（模型检验与控制器评测分开写，各标样本量，附证据级别与适用范围）；
   目标环境里同一回合的校准前 / 校准后对比回放（主视觉）。其后：研发进度、本次改进、最近动态。
   数据：GET /api/summary（主结果与各轮、研究对象、子系统进度、待确认事项、最近动态）；
         GET /api/lab/<任务>（同一运行的逐回合配对、连杆几何、测试环境与接入计划、各划分的研究用评测数）；
         GET /api/evolution（模型版本：校准候选是否晋升；独立验收报告数）。
   规则：数字全部来自接口，取不到就不写，或如实写“未评测 / 尚无”；主视图不出现运行 ID、目标 ID、事项编号与文件路径。
   实时刷新：按区块比较数据签名，只重绘变化的区块（保留折叠展开、键盘焦点与滚动位置）；
   回放区块只在主结果换成另一次运行时重建，平时不打断正在看的回合与时刻。
   登记原文（待确认事项、负责人、划分说明、研究记录标题、对照实验各组说明、模型参数名）一律经 core 的 plainText / ownerText
   换成主视图用语，发起者用 PRINCIPAL；任务名、引擎名是登记好的中文名称，照写。 */
import {api, ARM_NAME, blockedText, chip, delta, DOMAIN, emptyState, evidence, evidenceMark, fmt, fmtMetric, html, icon, metricInfo, MEMORY_KIND,
  MEMORY_STATUS, MODULE_STATUS, ownerText, PIPELINE_NAME, plainText, PRINCIPAL, protocol, raw, reducedMotion, RUN_STATUS, runTitle,
  segBar, setHTML, SPLIT, staleMarks, SUBJECT, subject, tip, trace} from '../core.js';
import {pairEpisodes, Replay} from '../replay.js';
import {makeSketch} from '../kinematics.js';

const TARGET_FULL = '目标环境（参数保密的仿真，代替尚未到位的真机，不是真机）';
const ROLE = {before: '校准前控制器', after: '校准后控制器'};
const SUBJECT_STATE = {in_use: ['done', '使用中'], registered: ['off', '已登记，未使用'], not_connected: ['plan', '未接入'],
  waiting: ['warn', '等待模型'], unavailable: ['off', '未到机'], available: ['done', '已接入']};
// 已在研究对象条的说明里展示的待确认事项，不在进度行重复；面板与本机环境的杂项不算研发等待（只用于筛选，不显示编号）
const SHOWN_IN_SUBJECTS = new Set(['P-1', 'P-9', 'P-17']);
const HOUSEKEEPING = new Set(['P-13', 'P-14', 'P-15', 'P-16']);
const MEM_KIND = {hypothesis: '研究假设', finding: '研究发现'};
const SECTIONS = ['intro', 'result', 'status', 'cmp', 'prog', 'change', 'feed'];
const FOCUSABLE = 'a[href], button:not([disabled]), input, select, textarea, summary, [tabindex]:not([tabindex="-1"])';
const MOD_ORDER = ['implemented', 'partial', 'mock', 'interface', 'external', 'not_started'];
/** 对比回放每张图的高度（另加横轴标题行）：关节图之外还有一张“跟踪误差随时间”，三张都调低一些，主视觉不至于比结果卡长出太多 */
const CMP_CHART_H = 110;

let S = null;   // {root, data, sig, rp, timer, seq}

/* ---------------------------------------------------------------- 小工具 */
const isNum = fmt.isNum;
const failed = x => !x || !!x.__err;
const runHref = id => `#dev/runs/${encodeURIComponent(id)}`;
/** 百分比：取整，小于 10% 时一位小数 */
const pctDigits = c => (isNum(c) && Math.abs(c) < 0.1 ? 1 : 0);
const dlt = (a, b, sense = -1) => delta(a, b, sense, {pctDigits: pctDigits(fmt.change(a, b))});
/** 接入计划里的月份（日期写法由 plainText 统一：“2027-01” → “2027 年 1 月”）；写不出就返回空 */
const planMonth = s => (/\d{4} 年 \d{1,2} 月/.exec(plainText(s)) || [''])[0];
const shortTitle = t => String(t || '').replace(/（.*?）/g, '');
/** “T1、T2…T6” → “T1–T6”（连续编号时） */
function idRange(ids) {
  const m = ids.map(x => /^([A-Za-z]+)(\d+)$/.exec(x));
  if (ids.length > 2 && m.every(Boolean) && m.every(x => x[1] === m[0][1]) && m.every((x, i) => i === 0 || Number(x[2]) === Number(m[i - 1][2]) + 1)) {
    return `${ids[0]}–${ids[ids.length - 1]}`;
  }
  return ids.join('、');
}

/* ---------------------------------------------------------------- 页头 */
function lede(d) {
  if (!d.has_runs) return '实验库还没有运行记录。平台或科研智能体提交实验后，这里会显示最新结果。';
  const subj = d.subjects || [];
  const ref = subj.find(s => s.class === 'reference' && s.status === 'in_use');
  const real = subj.find(s => s.class === 'cyberhand_real');
  const waiting = subj.filter(s => ['public', 'cyberhand_sim', 'cyberhand_real'].includes(s.class) && !['in_use', 'available'].includes(s.status));
  const simOnly = !real || real.status !== 'available';
  // 等待接入的一句在窄屏由下面的“还没完成”一行代替（同样的信息不在首屏写两遍）
  const main = `研究问题：用少量目标环境测量校准仿真模型，能否让据此整定的控制器跟踪得更好。当前研究对象是${ref ? `参考单指模型 ${ref.name}` : '参考模型'}`
    + `${simOnly ? '，所有结果都来自仿真' : ''}${d.headline ? `：最新结果的测量与控制器评测都在${TARGET_FULL}里进行` : ''}`;
  return html`${main}${waiting.length ? html`<span class="ov-lede-wait">；多指手模型与 CyberHand 尚未接入</span>` : ''}。`;
}
/** 窄屏首屏的“还没完成”：与下方研究对象条、评测覆盖同一来源，只列未完成的项（宽屏首屏已能看到那两行，不显示） */
function todoItems({d, lab, evo}) {
  const out = [];
  const subj = d.subjects || [];
  const waiting = subj.filter(s => ['public', 'cyberhand_sim'].includes(s.class) && !['in_use', 'available'].includes(s.status));
  if (waiting.length) out.push('多指手模型与 CyberHand 仿真未接入');
  const real = subj.find(s => s.class === 'cyberhand_real');
  if (real && real.status !== 'available') {
    const realT = !failed(lab) ? (lab.targets || []).find(x => x.role === 'real') : null;
    const month = realT ? planMonth(realT.plan) : '';
    out.push(`真机未到${month ? `（预计 ${month}）` : ''}`);
  }
  if (!failed(lab)) {
    const t = lab.task || {}, se = lab.split_evals || {};
    const open = (t.splits || []).filter(x => x.name !== 'train' && !(se[x.name] > 0) && x.status === 'available');
    if (open.length) out.push(`${open.map(x => SPLIT[x.name] || '其他划分').join('、')}未评测`);
    if (t.status && t.status !== 'frozen') out.push('评测标准仍是草案');
  }
  if (!failed(evo) && evo.audit && evo.audit.count === 0) out.push('独立验收尚未进行');
  return out;
}
function introHTML(D) {
  const {d} = D;
  const todo = d.has_runs ? todoItems(D) : [];
  return html`<div><h1>绳驱灵巧手 · 仿真研发总览</h1><p class="ov-lede">${lede(d)}</p>
      ${todo.length ? html`<p class="ov-todo"><b>还没完成</b>${todo.join('；')}。<button type="button" class="textlink ov-jump" data-jump="ovStatusTitle">详情</button></p>` : ''}</div>
    ${d.as_of ? html`<p class="ov-asof">数据截至 ${fmt.date(d.as_of)}</p>` : ''}`;
}

/* ---------------------------------------------------------------- 研究对象 · 完成度 · 评测覆盖 */
/** 待确认事项的悬停说明。负责人本身就是项目负责人时（登记写“负责人”，ownerText 换成“项目负责人”）写“由项目负责人确认”，
    不写成“负责人：项目负责人” */
function pendingTip(p, plan = '') {
  const o = ownerText(p.owner);
  return `待确认：${plainText(p.item)}。${/^(?:项目)?负责人/.test(o) ? `由${o}确认` : `负责人：${o}`}。现状：${plainText(p.state)}。${plan ? `接入计划：${plainText(plan)}。` : ''}`;
}
function subjectItem(s, lab) {
  const [k, t] = SUBJECT_STATE[s.status] || ['off', s.status || '—'];
  const label = SUBJECT[s.class] || s.name;
  const realT = s.class === 'cyberhand_real' && !failed(lab) ? (lab.targets || []).find(x => x.role === 'real') : null;
  const month = realT ? planMonth(realT.plan) : '';
  let note = '', noteTitle = '';
  if (s.class === 'reference' && s.runs) { note = `用于 ${s.runs} 次运行`; noteTitle = '引用这个模型的运行次数（两条管线与对照实验合计）'; }
  else if (month) note = `预计 ${month}`;
  else if (s.pending) note = `等待：${ownerText(s.pending.owner)}`;
  return html`<li class="ov-subject">
    <span class="ov-subject-name">${subject(s.class, s.class === 'reference' ? s.name : '')}</span>
    <span class="ov-subject-chip">${chip(k, t)}</span>
    ${note ? html`<small class="ov-subject-note" title="${noteTitle}">${note}</small>` : ''}
    ${s.pending ? tip(pendingTip(s.pending, realT && realT.plan), `${label}：为什么还没有`) : html`<span class="ov-tip-pad" aria-hidden="true"></span>`}</li>`;
}
function doneFact(progress) {
  if (!progress.length) return '';
  return html`<div class="ov-fact"><dt>完成度</dt><dd>
    <ul class="ov-done" aria-label="各引擎已实现的子系统数 / 子系统总数">${progress.map(p => html`<li><span>${shortTitle(p.title)}</span><b>${(p.counts || {}).implemented || 0}/${p.total ?? '—'}</b></li>`)}</ul>
    <span class="ov-fact-note">已实现 / 子系统数</span>
    <button type="button" class="textlink ov-jump" data-jump="ovProgTitle">各引擎详情</button></dd></div>`;
}
function coverageFact({d, lab, evo}) {
  const dt = html`<dt>评测覆盖</dt>`;
  if (failed(lab)) {
    const none = lab && lab.__err && lab.__err.status === 404;
    return html`<div class="ov-fact">${dt}<dd class="dim">${none ? '尚无评测记录' : '评测记录读取失败'}</dd></div>`;
  }
  const t = lab.task || {}, se = lab.split_evals || {};
  // 整定用划分只用来整定控制器，不算评测覆盖
  const splits = (t.splits || []).filter(s => s.name !== 'train');
  const done = splits.filter(s => se[s.name] > 0);
  const open = splits.filter(s => !(se[s.name] > 0) && s.status === 'available');
  const name = s => SPLIT[s.name] || '其他划分';
  const lead = done.length ? `${done.length === 1 ? '仅' : ''}评测了${done.map(name).join('、')}` : '尚未评测';
  const tpl = (((d.headline || {}).target) || {}).template;
  const auditT = (lab.targets || []).find(x => x.role === 'audit' && (!tpl || x.template === tpl));
  const auditN = !failed(evo) && evo.audit ? evo.audit.count : null;
  const auditChip = auditN > 0 ? chip('done', `独立验收 · ${auditN} 次`)
    : auditN === 0 || auditT ? chip('off', '独立验收 · 尚未进行', auditT && auditT.status === 'sealed' ? `验收环境就绪；${t.status === 'frozen' ? '还没有冻结的候选送验' : '评测标准冻结后才能送验'}` : '')
      : chip('off', '独立验收 · 状态读取失败');
  const blocked = (d.tasks || []).filter(x => !x.runnable);
  const reasons = [...new Set(blocked.map(x => blockedText(x) || '暂不能评测'))];
  return html`<div class="ov-fact">${dt}<dd>
    <span class="ov-cov-lead"><b>${t.task_id || ''} ${t.title || ''}</b>：${lead}</span>
    ${open.map(s => chip('off', `${name(s)} · 未评测`, s.description ? plainText(s.description) : ''))}
    ${auditChip}
    ${t.status === 'frozen' ? chip('done', '评测标准已冻结') : chip('warn', '评测标准仍是草案', '阈值是草案，冻结前可能调整；草案下的结果仅供开发参考，不算验收成绩')}
    ${blocked.length ? html`<span class="ov-cov-more">${idRange(blocked.map(x => x.task_id))} ${reasons.length === 1 ? reasons[0] : '暂不能评测'}</span>` : ''}</dd></div>`;
}
function statusHTML(D) {
  const {d, lab} = D;
  const subj = (d.subjects || []).filter(s => s.class !== 'synthetic');   // 合成测试模型只验证软件流程，不在总览展示
  return html`<ul class="ov-subjects" aria-label="研究对象">${subj.map(s => subjectItem(s, lab))}</ul>
    <dl class="ov-facts">${doneFact(d.progress || [])}${coverageFact(D)}</dl>`;
}

/* ---------------------------------------------------------------- 最新结果 */
function claimHTML(h) {
  const b = h.before, a = h.after, m = h.model || {};
  const hasM = isNum(m.base_rad) && isNum(m.candidate_rad), hasC = isNum(b.mean_rmse_rad) && isNum(a.mean_rmse_rad);
  if (!hasM && !hasC) return html`<p class="ov-claim">校准前后的误差无法比较（缺少数据）。</p>`;
  return html`<p class="ov-claim">${hasM ? html`校准后模型的预测误差${dlt(m.base_rad, m.candidate_rad)}` : ''}${hasM && hasC ? '；' : ''}${
    hasC ? html`${hasM ? '据此' : '用校准后的模型'}重新整定的控制器跟踪误差${dlt(b.mean_rmse_rad, a.mean_rmse_rad)}` : ''}。</p>`;
}
/** 一行指标：校准前 → 校准后（可带 ± 标准差）与相对变化 */
function kpiRow({label, help, a, b, num, unit = '', sdA, sdB}) {
  const sd = v => (isNum(v) ? ` ± ${num(v)}` : '');
  const val = v => (isNum(v) ? num(v) : '—');
  const tailB = isNum(b) ? `${sd(sdB)}${unit}` : '';
  return html`<div class="ov-kpi" role="row">
    <div class="ov-kpi-label" role="rowheader"><span>${label}</span>${help ? tip(help, `${label}：说明`) : ''}</div>
    <div class="ov-kpi-vals" role="cell"><span class="sr-only">校准前</span><span class="ov-kpi-a">${val(a)}${isNum(a) ? `${sd(sdA)}${unit}` : ''}</span><span class="ov-kpi-arrow" aria-hidden="true">→</span><span class="sr-only">，校准后</span><span class="ov-kpi-b"><b>${val(b)}</b>${tailB ? html`<small>${tailB}</small>` : ''}</span></div>
    <div class="ov-kpi-delta" role="cell">${dlt(a, b, -1)}</div></div>`;
}
function modelBlock(m) {
  const head = sample => html`<div class="ov-block-h"><h3 id="ovModelH">模型检验</h3>${sample ? html`<p>${sample}</p>` : ''}</div>`;
  if (!isNum(m.base_rad) || !isNum(m.candidate_rad)) {
    return html`<section class="ov-block" aria-labelledby="ovModelH">${head('')}<p class="dim">这次运行没有留出探测的检验记录。</p></section>`;
  }
  const info = metricInfo('model.holdout_rmse_rad');
  return html`<section class="ov-block" aria-labelledby="ovModelH">
    ${head(`1 次校准，在 ${isNum(m.probes) ? m.probes : '—'} 段留出探测动作上`)}
    <div class="ov-kpis" role="table" aria-label="模型检验：校准前后模型的预测误差">
      <div class="ov-kpi ov-kpi-head" role="row"><span role="columnheader">指标</span><span role="columnheader">校准前模型 → 校准后模型</span><span role="columnheader">变化</span></div>
      ${kpiRow({label: info.label, help: info.help, a: m.base_rad, b: m.candidate_rad, num: v => fmt.deg(v)})}
    </div></section>`;
}
/** 通过数（次要）：草案阈值、校准前未通过的原因、同一设置的各轮通过数与评测代码版本 */
function passNotes(h) {
  const b = h.before, a = h.after, t = h.task || {};
  const draft = t.status !== 'frozen';
  const items = [html`<li><span class="ov-pass-k">通过数</span>${fmt.frac(b.n_success, b.n_valid)} → ${fmt.frac(a.n_success, a.n_valid)}<span>（${draft ? '草案阈值，' : ''}按单个回合判定）</span></li>`];
  const lagTh = (t.thresholds || []).find(x => x.metric === 'lag_ms');
  const fails = isNum(b.n_valid) && isNum(b.n_success) ? b.n_valid - b.n_success : 0;
  const lagFails = ((b.terminal_counts || {}).lag_exceeded) || 0;
  if (lagTh && isNum(lagTh.value) && lagTh.value > 0 && isNum(b.mean_lag_ms)) {
    const r = b.mean_lag_ms / lagTh.value;
    const rel = r > 1 ? (r <= 1.1 ? '略高于' : '高于') : r < 1 ? (r >= 0.9 ? '略低于' : '低于') : '等于';
    const near = r >= 0.9 && r <= 1.1;
    const why = fails > 0 && lagFails ? (lagFails === fails ? `未通过的 ${fails} 个回合都是滞后超限` : `未通过的 ${fails} 个回合中有 ${lagFails} 个是滞后超限`) : '';
    items.push(html`<li>校准前控制器的平均响应滞后 ${fmt.ms(b.mean_lag_ms)}，${rel} ${fmt.n(lagTh.value)} ms 的单回合阈值${draft ? '（草案）' : ''}${near ? '，所以通过数对滞后很敏感' : ''}${why ? `：${why}` : ''}。</li>`);
  }
  const rs = (h.rounds || []).filter(r => r && r.before && r.after).reverse();      // 接口最新在前；这里按时间先后
  if (rs.length > 1) {
    const ver = r => (isNum(r.code_version) ? `第 ${r.code_version} 版` : '版本未登记');
    const list = rs.map((r, i) => `${fmt.frac(r.before.n_success, r.before.n_valid)}（${i === 0 && isNum(r.code_version) ? '评测代码' : ''}${ver(r)}${r.run_id === h.run_id ? '，本轮' : ''}）`);
    const afters = rs.map(r => fmt.frac(r.after.n_success, r.after.n_valid));
    const vers = new Set(rs.map(r => r.code_version).filter(isNum));
    let s = `同一任务、划分与目标环境共 ${rs.length} 轮（每轮是一次 B 线运行）：校准前控制器通过 ${list.join('、')}；`
      + `校准后控制器${new Set(afters).size === 1 ? `都是 ${afters[0]}` : `通过 ${afters.join('、')}`}。`;
    if (vers.size > 1) s += vers.has(1) ? '第 1 版评测代码的滞后估计与之后的版本不同，各版本的结果不直接比较。' : '各轮的评测代码版本不同，结果不直接比较。';
    const span = side => {
      const v = rs.map(r => r[side].mean_rmse_rad);
      if (!v.every(isNum)) return null;
      const lo = Math.min(...v), hi = Math.max(...v);
      return {close: hi - lo <= 0.05 * Math.abs(hi), text: fmt.deg(lo) === fmt.deg(hi) ? fmt.deg(lo) : `${fmt.deg(lo)}–${fmt.deg(hi)}`};
    };
    const sb = span('before'), sa = span('after');
    if (sb && sa && sb.close && sa.close) s += `跟踪误差各轮基本一致（校准前 ${sb.text}，校准后 ${sa.text}），比通过数更能代表这次改进。`;
    items.push(html`<li>${s}</li>`);
  }
  return html`<ul class="ov-pass">${items}</ul>`;
}
function ctrlBlock(h) {
  const b = h.before, a = h.after, t = h.task || {};
  const sb = b.episode_stats || {}, sa = a.episode_stats || {};
  const seeds = (t.eval_seeds || []).length, eps = t.episodes_per_seed;
  const nText = b.n_valid === a.n_valid
    ? `每个控制器 ${isNum(b.n_valid) ? b.n_valid : '—'} 次测试${seeds && eps && seeds * eps === b.n_valid ? `（${seeds} 个种子 × ${eps} 回合）` : ''}`
    : `校准前 ${isNum(b.n_valid) ? b.n_valid : '—'} 次、校准后 ${isNum(a.n_valid) ? a.n_valid : '—'} 次测试`;
  const rmse = metricInfo('control.mean_rmse_rad'), lag = metricInfo('control.mean_lag_ms');
  const ms1 = v => fmt.fixed(v, 1);
  const spread = (help, key, num, unit) => {
    const r = s => (s && isNum(s.min) && isNum(s.max) ? `${num(s.min)}–${num(s.max)}${unit}` : '—');
    return sb[key] || sa[key] ? `${help}。逐回合：校准前 ${r(sb[key])}，校准后 ${r(sa[key])}（均值 ± 标准差按回合计算）。` : help;
  };
  return html`<section class="ov-block" aria-labelledby="ovCtrlH">
    <div class="ov-block-h"><h3 id="ovCtrlH">控制器评测</h3><p>目标环境 · ${SPLIT[b.split] || '未登记的划分'} · ${nText}</p></div>
    <div class="ov-kpis" role="table" aria-label="控制器评测：校准前后控制器的跟踪误差与响应滞后">
      <div class="ov-kpi ov-kpi-head" role="row"><span role="columnheader">指标</span><span role="columnheader">校准前 → 校准后（均值 ± 标准差）</span><span role="columnheader">变化</span></div>
      ${kpiRow({label: rmse.label, help: spread(rmse.help, 'rmse_rad', v => fmt.deg(v), ''), a: b.mean_rmse_rad, b: a.mean_rmse_rad,
        num: v => fmt.deg(v), sdA: (sb.rmse_rad || {}).std, sdB: (sa.rmse_rad || {}).std})}
      ${kpiRow({label: lag.label, help: spread(lag.help, 'lag_ms', ms1, ' ms'), a: b.mean_lag_ms, b: a.mean_lag_ms,
        num: ms1, unit: ' ms', sdA: (sb.lag_ms || {}).std, sdB: (sa.lag_ms || {}).std})}
    </div>
    ${passNotes(h)}</section>`;
}
/** 证据阶梯：开发仿真 → 目标环境（本结果）→ 独立验收 → 真机 */
function ladderHTML({d, lab, evo}) {
  const h = d.headline, tpl = (h.target || {}).template;
  const targets = failed(lab) ? [] : lab.targets || [];
  const auditT = targets.find(x => x.role === 'audit' && (!tpl || x.template === tpl));
  const auditN = !failed(evo) && evo.audit ? evo.audit.count : null;
  const realS = (d.subjects || []).find(s => s.class === 'cyberhand_real');
  const realT = targets.find(x => x.role === 'real');
  const month = realT ? planMonth(realT.plan) : '';
  const split = SPLIT[h.before.split];
  const draft = (h.task || {}).status !== 'frozen';
  // 独立验收：以验收报告数为准；取不到时只凭验收环境的登记状态说“尚未验收”；两者都取不到就如实说读取失败
  const auditStep = auditN > 0 ? {name: DOMAIN.audit, note: `已验收 ${auditN} 次`, state: 'past'}
    : auditN === 0 || auditT ? {name: DOMAIN.audit, note: '尚未进行', state: 'todo', title: auditT && auditT.status === 'sealed' ? `验收环境就绪；${draft ? '评测标准冻结后才能送验' : '还没有冻结的候选送验'}` : ''}
      : {name: DOMAIN.audit, note: '状态读取失败', state: 'todo'};
  const steps = [
    {name: DOMAIN.source, note: '参数公开', state: 'past'},
    {name: DOMAIN.hidden, note: `本结果${split ? ` · ${split}` : ''}`, state: 'here'},
    auditStep,
    realS && realS.status === 'available' ? {name: '真机', note: '已接入', state: 'todo'}
      : {name: '真机', note: `未到机${month ? `（预计 ${month}）` : ''}`, state: 'todo'},
  ];
  return html`<div class="ov-ladder"><p class="ov-ladder-h" id="ovLadderH">证据级别</p>
    <ol class="ov-ladder-list" aria-labelledby="ovLadderH">${steps.map(s => html`<li class="is-${s.state}" ${s.state === 'here' ? raw('aria-current="step"') : ''} title="${s.title || ''}"><b>${s.name}</b><small>${s.note}</small></li>`)}</ol></div>`;
}
function resultHTML(D) {
  const {d} = D, h = d.headline;
  const head = html`<div class="ov-card-head"><h2 class="ov-card-title" id="ovResultTitle">最新结果</h2>${h ? trace(runHref(h.run_id)) : ''}</div>`;
  if (!h) {
    return html`<div class="pad">${head}${emptyState('未评测', '还没有一次 B 线运行同时包含“校准前”和“校准后”两个控制器在同一目标环境上的评测（仿真证据、上游无合成数据）。提交 B 线运行后会出现在这里。', 'wait')}</div>`;
  }
  const t = h.task || {}, tpl = (h.target || {}).template || '';
  const code = d.code || {}, b = h.before, a = h.after;
  return html`<div class="pad">${head}
    ${claimHTML(h)}
    <p class="ov-when">${tpl ? subject('reference', tpl) : ''}${evidence(a.evidence_kind, a.fixture_lineage || b.fixture_lineage)}${protocol(t.status)}
      <span>${t.task_id || ''} ${t.title || ''}</span><span>${fmt.date(h.created_at)} 开始的 B 线运行（${PIPELINE_NAME.B.split('：')[1] || ''}）</span></p>
    ${modelBlock(h.model || {})}
    ${ctrlBlock(h)}
    ${ladderHTML(D)}
    <p class="ov-scope">${icon('info')}<span>适用范围：参考单指 ${tpl || '模型'}，不代表 CyberHand 的性能。</span></p>
    <div class="ov-actions"><a class="btn" href="#lab/${encodeURIComponent(t.task_id || 'T0')}">${icon('flask')}<span>在仿真实验页查看全部轮次</span></a><a class="textlink" href="#evolution">性能演进</a></div>
    ${code.headline && !code.fresh ? html`<p class="ov-fresh">${icon('clock')}<span>这些结果由上一版平台代码产生；代码之后有更新，尚未用当前代码重跑。</span></p>` : ''}
  </div>`;
}

/* ---------------------------------------------------------------- 同一回合的校准前 / 校准后（主视觉） */
function mujocoEntry(d) {
  const r = d.replay;
  if (!r || !r.run_id) return '';
  return html`<p class="ov-mujoco">${icon('cube')}<a class="textlink" href="#lab/${encodeURIComponent(r.task_id || 'T0')}">在仿真实验页查看 MuJoCo 仿真画面（${r.fixture_lineage ? '合成示范，只演示执行链路' : '开发仿真'}）</a></p>`;
}
function cmpHTML({d}) {
  const h = d.headline;
  const title = html`<h2 class="ov-card-title" id="ovCmpTitle">目标环境<span class="ov-def">（参数保密的仿真，代替尚未到位的真机，不是真机）</span>里同一回合的校准前 / 校准后</h2>`;
  if (!h) {
    return html`<div class="pad"><div class="ov-card-head">${title}</div>
      ${emptyState('尚无可对比的回合', '需要一次 B 线运行里同时有“校准前”和“校准后”两个控制器在同一目标环境上的评测。', 'wait')}${mujocoEntry(d)}</div>`;
  }
  const b = h.before, a = h.after, t = h.task || {}, tpl = (h.target || {}).template || '';
  return html`<div class="pad">
    <div class="ov-card-head">${title}${trace(runHref(h.run_id))}</div>
    <div class="ov-cmp-meta">${tpl ? subject('reference', tpl) : ''}${evidence(a.evidence_kind, a.fixture_lineage || b.fixture_lineage)}${protocol(t.status)}
      <span class="dim">${SPLIT[b.split] || '未登记的划分'} · 每个控制器 ${isNum(a.n_valid) ? a.n_valid : '—'} 次测试 · ${fmt.date(h.created_at)} 开始的运行</span></div>
    <p class="ov-cmp-lede">同一个测试回合（同一种子、同一参考轨迹）分别交给两个控制器执行：一个用校准前模型（名义参数）整定，一个用校准后的模型整定。最下面一张图是两个控制器各自的跟踪误差随时间的变化。可在回合列表里切换；悬停任一曲线或拖动时间条时，各图与运动学示意同步到同一时刻。</p>
    <div class="ov-cmp-grid"><div class="ov-cmp-rp"></div><aside class="ov-sketch" aria-label="二维运动学示意"></aside></div>
    ${mujocoEntry(d)}
  </div>`;
}
function destroyCmp() {
  if (!S) return;
  if (S.rp) { S.rp.destroy(); S.rp = null; }
}
/** 载入后（rp.ready 的 {ok, episodes}）：读取失败，或两次评测没有共同保存的回合时，给示意区如实说明；
    回合区限高、可在区内滚动时给它一个键盘可达的滚动焦点（不滚动时不加，免得多一个空的 Tab 停留点） */
function afterLoad(rp, host, sketch, {ok, episodes}) {
  if (!S || S.rp !== rp || rp.dead) return;
  if (!ok) { sketch.message('轨迹读取失败，无法画示意。'); return; }
  if (!episodes.length) { sketch.message('两次评测没有共同保存的回合，无法叠加示意。'); return; }
  const box = host.querySelector('.rp-episodes');
  if (box && box.scrollHeight > box.clientHeight + 1) {
    box.tabIndex = 0; box.setAttribute('role', 'region'); box.setAttribute('aria-label', '回合列表（可滚动）');
  }
}
function mountCmp(keepEpisode) {
  destroyCmp();
  const host = S.root.querySelector('.ov-cmp-rp'), skHost = S.root.querySelector('.ov-sketch');
  if (!host || !skHost) return;
  const {d, lab} = S.data, h = d.headline;
  const pair = failed(lab) ? null : (lab.pairs || []).find(p => p.run_id === h.run_id);
  const eps = pair ? pairEpisodes(pair.before, pair.after) : [];
  const tpl = (h.target || {}).template;
  const kin = !failed(lab) && lab.kinematics && tpl ? lab.kinematics[tpl] : null;
  const sketch = makeSketch(skHost, kin, tpl, eps, {labels: {before: ROLE.before, after: ROLE.after}});
  const bA = h.before.bundle, aA = h.after.bundle;
  if (!bA || !aA) {
    setHTML(host, emptyState('这一轮没有保存逐回合轨迹', '评测报告在，但轨迹包缺失，无法回放。'));
    sketch.message('没有轨迹，无法画示意。');
    return;
  }
  // 默认回合：校准前未通过、校准后通过的第一个回合（两次评测都保存了它时才生效）。
  // 进入视口自动播放一次（偏好减少动态时不播、用户操作过就不播）由回放组件负责；“有 N 个回合没有保存轨迹”的说明也由它按实际缺失显示；
  // 误差图标出计分时段的起点（起步段的误差尖峰不计分）
  const pick = keepEpisode || (eps.find(e => e.before && e.after && e.before.result !== 'success' && e.after.result === 'success') || {}).key;
  const rp = new Replay(host, {mode: 'compare', before: {aid: bA, label: ROLE.before}, after: {aid: aA, label: ROLE.after},
    episodes: eps, episode: pick, joints: ['mcp', 'pip'], height: CMP_CHART_H, autoplay: true,
    scoreWindow: !failed(lab) && lab.task ? lab.task.scoring_window_s : null, onSeek: (tv, idx, r) => sketch.update(tv, r)});
  S.rp = rp;
  rp.ready.then(r => afterLoad(rp, host, sketch, r));
}

/* ---------------------------------------------------------------- 研发进度 */
function progHTML({d}) {
  const progress = d.progress || [], pending = d.pending || [];
  const engines = progress.filter(p => p.key !== 'S').map(p => shortTitle(p.title));
  const note = engines.length ? `${engines.length === 3 ? '三大引擎' : '各引擎'}（${engines.join('、')}）与共享基础设施的子系统完成情况，以及正在等待的外部输入。` : '';
  const head = html`<div class="sec-head"><h2 id="ovProgTitle" tabindex="-1">研发进度</h2>${note ? html`<p class="sec-note">${note}</p>` : ''}</div>`;
  if (!progress.length) return html`${head}<div class="panel">${emptyState('没有子系统登记')}</div>`;
  const waitItem = x => html`<li><span class="dim">等待 ${ownerText(x.owner)}：</span>${plainText(x.item)}</li>`;
  const rows = progress.map(p => {
    // 英文名也是登记原文：产品名（CyberAgent 等）照写；“Shared”换成中文后与标题重复，就只写负责团队
    const en = plainText(p.en), who = [en && en !== shortTitle(p.title) ? en : '', ownerText(p.owner)].filter(Boolean).join(' · ');
    const parts = MOD_ORDER.map(k => ({key: k, label: MODULE_STATUS[k], value: (p.counts || {})[k] || 0}));
    const words = parts.filter(x => x.value).map(x => `${x.label} ${x.value}`).join('，');
    const wait = (p.pending || []).filter(x => !HOUSEKEEPING.has(x.id) && !SHOWN_IN_SUBJECTS.has(x.id));
    return html`<div class="ov-prog-row">
      <div class="ov-prog-name"><b>${p.title}</b>${who ? html`<small>${who}</small>` : ''}</div>
      <div class="ov-prog-bar">${segBar(parts, {label: `${p.title} 子系统状态`})}<small>${p.total} 个子系统：${words || '尚无登记'}</small></div>
      <div class="ov-prog-wait">${wait.length ? html`<ul>${wait.slice(0, 2).map(waitItem)}</ul>${wait.length > 2
        ? html`<details class="ov-more" data-k="wait-${p.key}"><summary>另外 ${wait.length - 2} 项</summary><ul>${wait.slice(2).map(waitItem)}</ul></details>` : ''}`
        : html`<p class="dim">没有登记的外部等待</p>`}</div>
    </div>`;
  });
  return html`${head}<div class="panel ov-prog">
    <ul class="legend ov-prog-legend">${MOD_ORDER.map(k => html`<li><i class="sw seg-${k}"></i>${MODULE_STATUS[k]}</li>`)}</ul>
    ${rows}
    <p class="note ov-prog-foot">子系统状态来自代码登记，不代表算法质量；待确认事项共 ${pending.length} 项。<a class="textlink" href="#dev/docs/pending">查看全部</a></p></div>`;
}

/* ---------------------------------------------------------------- 本次改进 */
/** 参数在先验范围内的相对位置（log 刻度按参数声明） */
function rangePos(v, p) {
  const [lo, hi] = p.range || [];
  if (!isNum(v) || !isNum(lo) || !isNum(hi) || hi <= lo) return null;
  const log = p.scale === 'log' && lo > 0 && v > 0;
  const f = log ? Math.log : (x => x);
  return Math.max(0, Math.min(1, (f(v) - f(lo)) / (f(hi) - f(lo))));
}
const paramUnit = p => (p.unit === 's' ? {k: 1000, u: 'ms'} : {k: 1, u: p.unit && p.unit !== '-' ? p.unit : ''});
function paramRow(p) {
  const {k, u} = paramUnit(p), us = u ? ' ' + u : '';
  const a = rangePos(p.base, p), b = rangePos(p.value, p);
  const v = x => (isNum(x) ? fmt.n(x * k, 3) : '—');
  const lo = p.range ? v(p.range[0]) : '', hi = p.range ? v(p.range[1]) : '';
  const label = plainText(String(p.label || p.name).replace(/（.*?）/g, ''));   // 参数名也是登记原文（模型参数表）
  const left = a !== null && b !== null ? Math.min(a, b) : null, width = a !== null && b !== null ? Math.abs(b - a) : 0;
  const pos = x => `${(x * 100).toFixed(1)}%`;
  return html`<li class="ov-pr-row">
    <div class="ov-pr-name" title="参数名 ${p.name}"><b>${label}</b></div>
    <div class="ov-pr-track" role="img" aria-label="${label}：名义值 ${v(p.base)}${us}，校准后 ${v(p.value)}${us}，先验范围 ${lo}–${hi}${us}">
      <span class="ov-pr-rail"></span>
      ${left !== null ? html`<span class="ov-pr-move" style="left:${pos(left)};width:${pos(width)}"></span>` : ''}
      ${a !== null ? html`<span class="ov-pr-base" style="left:${pos(a)}" title="名义值 ${v(p.base)}${us}"></span>` : ''}
      ${b !== null ? html`<span class="ov-pr-fit" style="left:${pos(b)}" title="校准后 ${v(p.value)}${us}"></span>` : ''}
      <span class="ov-pr-lo">${lo}</span><span class="ov-pr-hi">${hi}${us}</span>
    </div>
    <div class="ov-pr-val"><span class="dim">${v(p.base)}</span><span aria-hidden="true">→</span><b>${v(p.value)}</b>${u ? html`<small>${u}</small>` : ''}</div>
  </li>`;
}
/** 机理（数据齐全且方向一致时才写因果）：预瞄前馈控制器的提前量随校准出的指令时延增加，所以响应滞后降低 */
function mechanism(h) {
  const c = h.controllers || {}, cb = c.before || {}, ca = c.after || {};
  if (!isNum(cb.lead_s) || !isNum(ca.lead_s) || cb.kind !== 'preview_ff' || ca.kind !== 'preview_ff') return '';
  const ms0 = s => fmt.ms(s * 1000, 0);
  const delay = ((h.fit || {}).params || []).find(p => p.name === 'delay');
  const lagB = h.before.mean_lag_ms, lagA = h.after.mean_lag_ms;
  if (delay && isNum(delay.base) && isNum(delay.value) && delay.value > delay.base && ca.lead_s > cb.lead_s && isNum(lagB) && isNum(lagA) && lagA < lagB) {
    return `控制器带预瞄前馈：在校准后的模型上整定时，预瞄提前量从 ${ms0(cb.lead_s)} 增加到 ${ms0(ca.lead_s)}，`
      + `补偿了模型里多出来的指令时延（校准出的“指令到执行的时延”约 ${ms0(delay.value)}，名义值 ${ms0(delay.base)}），`
      + `所以目标环境上的平均响应滞后从 ${fmt.ms(lagB)} 降到 ${fmt.ms(lagA)}。`;
  }
  return `控制器带预瞄前馈：预瞄提前量在校准前模型上整定为 ${ms0(cb.lead_s)}，在校准后的模型上整定为 ${ms0(ca.lead_s)}。`;
}
/** 校准成果是否已被下游使用（模型版本：候选是否晋升为主版本） */
function promotion(evo, tpl) {
  if (failed(evo) || !tpl) return '';
  const tw = (evo.twins || []).find(t => t.template === tpl);
  if (!tw) return '';
  const vs = tw.versions || [];
  const head = vs.find(v => v.is_head);
  const cands = vs.filter(v => v.origin === 'fit' && !v.is_head);
  const hv = tw.head && isNum(tw.head.version) ? `v${tw.head.version} ` : '';
  if (!head) return '';
  if (head.origin === 'nominal') {
    return cands.length ? `这次校准的成果还没有被下游使用：${tpl} 的 ${cands.length} 个校准候选都没有晋升为主版本，主版本仍是 ${hv}名义参数，所以 A 线仍用名义模型。` : '';
  }
  return `${tpl} 的主版本 ${hv}来自一次校准；另有 ${cands.length} 个校准候选未晋升。`;
}
function changeHTML({d, evo}) {
  const h = d.headline;
  if (!h) return '';
  const fit = h.fit || {}, m = h.model || {}, b = h.before, a = h.after;
  const params = (fit.params || []).filter(p => isNum(p.value));
  const top = params.slice(0, 6), rest = params.slice(6);
  const went = (x, y) => (isNum(x) && isNum(y) ? `从 ${fmt.deg(x)}${y <= x ? ' 降到 ' : ' 升到 '}${fmt.deg(y)}` : '');
  const rs = fit.residual_scale;
  const resid = !isNum(rs) ? '' : Math.abs(rs - 1) <= 0.1 ? `；剩余误差与传感噪声相当（${fmt.n(rs, 3)} 倍），说明已拟合到噪声水平`
    : `；剩余误差是传感噪声的 ${fmt.n(rs, 3)} 倍${rs > 1 ? '，还没有降到噪声水平' : ''}`;
  const nT = isNum(b.n_valid) && b.n_valid === a.n_valid ? `同样的 ${b.n_valid} 次测试` : '同样的测试回合';
  const steps = [
    ['测量', `在目标环境上执行 ${isNum(fit.probes) ? fit.probes : '—'} 段探测动作，记录目标环境返回的关节角读数（每段消耗 1 次探测预算）。`],
    ['校准', `拟合 ${params.length} 个模型参数${went(fit.fit_rmse_before, fit.fit_rmse_after) ? `，拟合误差${went(fit.fit_rmse_before, fit.fit_rmse_after)}` : ''}${resid}。`],
    ['检验', isNum(m.base_rad) && isNum(m.candidate_rad)
      ? `在 ${isNum(m.probes) ? m.probes : '—'} 段从未参与拟合的探测动作（留出探测）上，模型预测误差从 ${fmt.deg(m.base_rad)}（校准前模型）${m.candidate_rad <= m.base_rad ? '降到' : '升到'} ${fmt.deg(m.candidate_rad)}（校准后模型）。`
      : '这次运行没有留出探测的检验记录。'],
    ['整定并评测', `分别用校准前模型（名义参数，未经校准）和校准后的模型整定控制器，在同一目标环境、${nT}上比较。`],
  ];
  const why = mechanism(h), promo = promotion(evo, (h.target || {}).template);
  return html`<div class="sec-head"><h2 id="ovChangeTitle" tabindex="-1">本次改进</h2><p class="sec-note">最新结果背后的四步，都在同一次 B 线运行里完成；以及校准后模型参数相对名义值的变化。</p></div>
    <div class="panel ov-change">
      <div class="ov-change-main">
        <ol class="ov-steps">${steps.map(([t, x]) => html`<li><b>${t}</b><p>${x}</p></li>`)}</ol>
        ${why ? html`<div class="ov-why"><h3>为什么响应滞后降低了</h3><p>${why}</p></div>` : ''}
        ${promo ? html`<p class="ov-promo">${icon('info')}<span>${promo}</span></p>` : ''}
      </div>
      <div class="ov-params">
        <div class="ov-params-head"><h3>参数变化</h3><p class="note">空心点为名义值，实心点为校准后的值；横条是机械先验允许的范围，按相对变化从大到小排列。</p></div>
        ${params.length ? html`<ul class="ov-pr-list">${top.map(paramRow)}</ul>
          ${rest.length ? html`<details class="ov-more ov-pr-more" data-k="params-more"><summary>另外 ${rest.length} 个参数</summary><ul class="ov-pr-list">${rest.map(paramRow)}</ul></details>` : ''}`
          : html`<p class="dim">这次运行没有参数拟合记录。</p>`}
      </div>
    </div>`;
}

/* ---------------------------------------------------------------- 最近动态 */
/** 发起者：一律用 PRINCIPAL 的写法（研究方写成“科研会话「x」”）；记录只带会话名、没有发起者时按同样写法补全 */
const whoOf = (principal, session) => PRINCIPAL(principal || (session ? `researcher@${session}` : ''));
const expSynthetic = e => ((e.result || {}).metrics || []).some(m => m.fixture_lineage || (m.evidence && m.evidence !== 'sim'));
/** 对照实验一句话：组间比较写成“主动探测（处理组）x、固定探测（对照组）y”（不用箭头），差别小于 1% 时写“两组都约为 x” */
function experimentSentence(e) {
  const r = e.result;
  if (!r || !r.metrics || !r.metrics.length) return e.phase === 'running' ? '运行中' : '报告未生成';
  const m = r.metrics[0], info = metricInfo(m.metric), u = v => fmtMetric(m.metric, v);
  const arms = new Map((e.arms || []).map(x => [x.name, x]));
  // 各组说明是登记原文（“预定激励顺序（同一姿态的阶跃与扫频）”）：先去掉括注里的细节，再经 plainText 换成主视图用语
  // （激励 → 探测动作；术语换出的括注，如“模型预测误差（留出探测）”，不被去掉）
  const group = (k, fallback) => {
    const x = arms.get(k);
    const role = x && x.role === 'treatment' ? '处理组' : x && x.role === 'control' ? '对照组' : fallback;
    if (ARM_NAME[k]) return `${ARM_NAME[k]}（${role}）`;
    const desc = x && x.description ? plainText(String(x.description).replace(/（.*?）/g, '')) : '';
    return desc ? `${role}（${desc}）` : role;
  };
  // 报告里 a 是对照臂（vs）的数值，b 是被比较的臂（arm）
  if (!isNum(m.mean_a) || !isNum(m.mean_b)) return `${info.label}：没有可比较的数值`;
  const c = fmt.change(m.mean_a, m.mean_b);
  const n = r.n_pairs, better = m.sense < 0 ? m.negative : m.sense > 0 ? m.positive : null;
  const armRole = ARM_NAME[r.arm] || ((arms.get(r.arm) || {}).role === 'control' ? '对照组' : '处理组');
  const word = m.sense < 0 ? '更低' : '更高';
  const seeds = isNum(better) && isNum(n) && n ? `${better}/${n} 个种子` : '';
  if (isNum(c) && Math.abs(c) < 0.01) {
    return `${info.label}：两组平均都约为 ${u((m.mean_a + m.mean_b) / 2)}（相差 ${fmt.pct(Math.abs(c), pctDigits(c))}），差别可忽略${seeds ? `；${armRole}在 ${seeds}上${word}` : ''}`;
  }
  const dir = isNum(c) ? `${armRole}${c < 0 ? '低' : '高'} ${fmt.pct(Math.abs(c), pctDigits(c))}` : '';
  const tail = [dir, seeds ? `${seeds}${word}` : ''].filter(Boolean).join('，');
  return `${info.label}：${group(r.arm, '处理组')}平均 ${u(m.mean_b)}、${group(r.vs, '对照组')}平均 ${u(m.mean_a)}${tail ? `；${tail}` : ''}`;
}
function runItem(r) {
  const ev = String(r.evidence_kind || '');
  const synth = /fixture/.test(ev);
  const m = r.metrics || {};
  let detail = RUN_STATUS[r.status] || r.status || '—';
  if (synth) detail += '；上游用到合成数据，只演示执行链路，不作为研究结论';
  else if (isNum(m['model.holdout_rmse_rad'])) {
    detail += `，${metricInfo('model.holdout_rmse_rad').label} ${isNum(m['model.holdout_rmse_base_rad']) ? `${fmt.deg(m['model.holdout_rmse_base_rad'])}（校准前模型）→ ` : ''}${fmt.deg(m['model.holdout_rmse_rad'])}${isNum(m['model.holdout_rmse_base_rad']) ? '（校准后模型）' : ''}`;
  } else if (isNum(m['control.mean_rmse_rad'])) {
    detail += `，跟踪误差 ${fmt.deg(m['control.mean_rmse_rad'])}${isNum(m['control.n_valid']) ? `（${m['control.n_valid']} 次测试）` : ''}`;
  }
  const main = ev.split('+').filter(x => x && x !== 'fixture').join('+') || 'sim';
  return {icon: 'route', who: PRINCIPAL(r.principal), text: runTitle(r), detail, href: runHref(r.run_id), badge: synth ? evidence(main, true) : '', dim: synth};
}
function feedItems(d) {
  return (d.activity || []).filter(a => {
    if (a.kind === 'run') return a.run && !a.run.self_test && !a.run.purpose;          // 软件自检与辅助运行不列出
    if (a.kind === 'memory') return a.memory && a.memory.status !== 'superseded';     // 已被取代的研究记录不进总览
    if (a.kind === 'experiment') return a.experiment && !expSynthetic(a.experiment);  // 用到合成数据的对照实验不进研究动态
    return false;
  }).slice(0, 8);
}
function feedRow(a) {
  let s;
  if (a.kind === 'experiment') {
    const e = a.experiment;
    const budget = e.budget && isNum(e.budget.hidden_probes) ? `（探测预算 ${fmt.n(e.budget.hidden_probes)} 次）` : '';
    const marks = staleMarks(e).map(m => m.text).join('、');
    s = {icon: 'flask', who: whoOf(e.created_by, e.session),
      text: `${e.phase === 'running' ? '对照实验进行中' : '完成对照实验'}${budget}`, detail: `${experimentSentence(e)}${marks ? `（${marks}）` : ''}`, href: '#research'};
  } else if (a.kind === 'memory') {
    const m = a.memory, mark = evidenceMark(m.evidence_status);
    s = {icon: 'doc', who: whoOf(m.principal, m.session),
      text: `${MEM_KIND[m.kind] || MEMORY_KIND[m.kind] || '研究记录'}“${plainText(m.title)}”`, detail: `${MEMORY_STATUS[m.status] || m.status || '—'}${mark ? `（${mark.text}）` : ''}`, href: '#research'};
  } else s = runItem(a.run);
  return html`<li class="ov-feed-item ${s.dim ? 'is-dim' : ''}"><span class="ov-feed-icon">${icon(s.icon)}</span><div class="ov-feed-body">
    <p class="ov-feed-title"><a href="${s.href}">${s.text}</a>${s.badge || ''}</p><p class="note">${s.who} · ${s.detail}</p></div>
    <time datetime="${a.ts || ''}" title="${fmt.date(a.ts)}">${fmt.ago(a.ts)}</time></li>`;
}
function feedHTML({d}) {
  const list = feedItems(d);
  const hidden = (d.activity_counts && d.activity_counts.self_test_runs) || 0;
  const head = html`<div class="sec-head"><h2 id="ovFeedTitle">最近动态</h2><p class="sec-note">研究相关的运行、对照实验与研究记录；软件自检与辅助运行不列出。</p></div>`;
  const more = hidden ? html`另有 ${hidden} 次软件自检运行（只用合成数据或硬件替身），<a class="textlink" href="#dev/runs">在开发者工具中查看</a>。` : '';
  if (!list.length) return html`${head}<div class="panel">${emptyState('尚无研究动态', '')}${more ? html`<p class="note ov-feed-more is-empty">${more}</p>` : ''}</div>`;
  return html`${head}<div class="panel ov-feed"><ol class="ov-feed-list">${list.map(feedRow)}</ol>${more ? html`<p class="note ov-feed-more">${more}</p>` : ''}</div>`;
}

/* ---------------------------------------------------------------- 取数、签名、按区块重绘 */
async function load() {
  const soft = p => p.catch(e => ({__err: e}));
  const evoP = soft(api.get('evolution'));
  const d = await api.get('summary');
  const taskId = (d.headline && d.headline.task && d.headline.task.task_id) || 'T0';
  const [lab, evo] = await Promise.all([soft(api.get(`lab/${encodeURIComponent(taskId)}`)), evoP]);
  return {d, lab, evo};
}
function sigOf({d, lab, evo}) {
  const J = JSON.stringify, h = d.headline || null;
  const labOk = !failed(lab), evoOk = !failed(evo);
  const targets = labOk ? (lab.targets || []).map(t => [t.target_id, t.role, t.status, t.plan, t.template]) : 'x';
  const audit = evoOk ? J(evo.audit || null) : 'x';
  const twins = evoOk ? (evo.twins || []).map(t => [t.template, t.head && t.head.version, (t.versions || []).map(v => `${v.origin}${v.is_head ? '*' : ''}`).join()]) : 'x';
  const subj = d.subjects || [];
  return {
    intro: J([d.has_runs, subj.map(s => [s.class, s.status, s.name]), !!h, d.as_of]),
    result: J([h, d.code, targets, audit, subj.map(s => [s.class, s.status])]),
    status: J([subj, d.progress && d.progress.map(p => [p.title, p.counts, p.total]), (d.tasks || []).map(t => [t.task_id, t.status, t.runnable, t.blocked_by]),
      labOk ? [lab.task, lab.split_evals] : (lab && lab.__err ? lab.__err.status : null), targets, audit, h && h.target]),
    cmp: J([h && [h.run_id, h.before && h.before.bundle, h.after && h.after.bundle, h.target, h.task && h.task.status, h.created_at],
      labOk ? (lab.pairs || []).filter(p => h && p.run_id === h.run_id).map(p => [p.before && (p.before.episodes || []).length, p.after && (p.after.episodes || []).length]) : 'x',
      labOk && h && h.target ? (lab.kinematics || {})[h.target.template] || null : 'x', labOk && lab.task ? lab.task.scoring_window_s || null : 'x',
      d.replay && [d.replay.run_id, d.replay.fixture_lineage, d.replay.task_id]]),
    prog: J([d.progress, (d.pending || []).length]),
    change: J([h && [h.fit, h.model, h.controllers, h.before && [h.before.n_valid, h.before.mean_lag_ms], h.after && [h.after.n_valid, h.after.mean_lag_ms], h.target], twins]),
    feed: J([(d.activity || []).map(a => [a.id, a.ts, a.kind, a.run && [a.run.status, a.run.metrics], a.memory && [a.memory.status, a.memory.title, a.memory.evidence_status], a.experiment && [a.experiment.phase, a.experiment.result, a.experiment.staleness, a.experiment.untraceable]]), d.activity_counts]),
  };
}
const RENDER = {intro: introHTML, result: resultHTML, status: statusHTML, cmp: cmpHTML, prog: progHTML, change: changeHTML, feed: feedHTML};
function paint(keys, {keepEpisode} = {}) {
  keys.forEach(k => {
    const el = S.root.querySelector(`[data-sec="${k}"]`);
    if (!el) return;
    if (k === 'cmp') destroyCmp();
    const out = RENDER[k](S.data);
    setHTML(el, out);
    el.hidden = !String(out).trim();
    if (k === 'cmp' && S.data.d.headline) mountCmp(keepEpisode);
  });
}
/** 重绘前记下：展开的折叠、键盘焦点（按区块内的位置）；重绘后还原 */
function captureUi(keys) {
  const ui = {open: new Map(), focus: null};
  S.root.querySelectorAll('details[data-k]').forEach(x => ui.open.set(x.dataset.k, x.open));
  const a = document.activeElement, sec = a && a.closest ? a.closest('[data-sec]') : null;
  if (sec && S.root.contains(sec) && keys.includes(sec.dataset.sec)) {
    ui.focus = {sec: sec.dataset.sec, i: [...sec.querySelectorAll(FOCUSABLE)].indexOf(a), id: a.id || ''};
  }
  return ui;
}
function restoreUi(ui) {
  S.root.querySelectorAll('details[data-k]').forEach(x => { if (ui.open.has(x.dataset.k)) x.open = ui.open.get(x.dataset.k); });
  if (!ui.focus) return;
  const sec = S.root.querySelector(`[data-sec="${ui.focus.sec}"]`);
  if (!sec) return;
  const el = (ui.focus.id && document.getElementById(ui.focus.id)) || (ui.focus.i >= 0 ? sec.querySelectorAll(FOCUSABLE)[ui.focus.i] : null) || sec.querySelector('h2');
  if (el) { if (!el.matches(FOCUSABLE) && !el.hasAttribute('tabindex')) el.setAttribute('tabindex', '-1'); el.focus({preventScroll: true}); }
}
async function refresh() {
  const s = S;
  if (!s || !s.root) return;                           // 首次渲染还没完成
  const seq = ++s.seq;
  let D;
  try { D = await load(); } catch (e) { return; }      // 后台刷新失败：保留当前内容
  if (s !== S || seq !== s.seq) return;
  const next = sigOf(D);
  const keys = SECTIONS.filter(k => next[k] !== s.sig[k]);
  s.data = D;
  if (!keys.length) return;                            // 数据没变：不重绘
  const y = window.scrollY;
  const ui = captureUi(keys);
  const keepEpisode = keys.includes('cmp') && s.rp ? s.rp.episode : undefined;
  paint(keys, {keepEpisode});
  restoreUi(ui);
  s.sig = next;
  window.scrollTo(0, y);
}
/** 页内跳转：滚到目标标题并把焦点移过去 */
function jump(id) {
  const el = document.getElementById(id);
  if (!el) return;
  el.scrollIntoView({behavior: reducedMotion() ? 'auto' : 'smooth', block: 'start'});
  el.focus({preventScroll: true});
}

async function render(root) {
  destroy();
  const s = S = {root: null, data: null, sig: {}, rp: null, timer: 0, seq: 0};
  let D;
  try { D = await load(); } catch (e) { if (S === s) S = null; throw e; }
  if (S !== s) return;
  s.data = D;
  // DOM 顺序：页头 → 最新结果 → 研究对象与完成情况 → 前后对比回放（读屏与手机都先读到结论）；宽屏用网格把回放放在左列主位
  setHTML(root, html`<div class="ov"><div class="ov-top">
      <header class="ov-intro" data-sec="intro"></header>
      <article class="panel ov-result" data-sec="result" aria-labelledby="ovResultTitle"></article>
      <section class="ov-status" data-sec="status" id="ovStatusTitle" tabindex="-1" aria-label="研究对象、完成度与评测覆盖"></section>
      <article class="panel ov-cmp" data-sec="cmp" aria-labelledby="ovCmpTitle"></article>
    </div>
    <section class="sec" data-sec="prog" aria-labelledby="ovProgTitle"></section>
    <section class="sec" data-sec="change" aria-labelledby="ovChangeTitle"></section>
    <section class="sec" data-sec="feed" aria-labelledby="ovFeedTitle"></section></div>`);
  s.root = root.querySelector('.ov');
  s.root.addEventListener('click', e => {
    const b = e.target.closest && e.target.closest('[data-jump]');
    if (b) { e.preventDefault(); jump(b.dataset.jump); }
  });
  paint(SECTIONS);
  s.sig = sigOf(D);
}
function destroy() {
  if (!S) return;
  clearTimeout(S.timer);
  destroyCmp();
  S = null;
}

export default {
  render,
  onEvents(evs) {
    // 任何运行结束都可能改变主结果、研究对象的运行数或动态；先取数比较签名，没变就不重绘
    if (!S || !evs.some(e => e.type === 'run.finished')) return;
    clearTimeout(S.timer);
    S.timer = setTimeout(() => { refresh().catch(e => console.error(e)); }, 800);
  },
  destroy,
};
