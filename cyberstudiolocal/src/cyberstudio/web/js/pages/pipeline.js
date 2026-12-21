/* 研发管线：A、B 两条管线代表运行实际执行的步骤——按阶段从左到右分列，连线来自运行记录里的依赖关系；
   选中步骤看人话说明（做什么、输入输出、方法与版本、已知局限、负责团队、全部指标、关键配置、耗时）。
   数字全部来自 /api（pipeline-view、tasks、targets、twins、algorithms、runs）；没有记录就如实写“尚无 / 未执行”。
   评测的回合间离散度、终止原因、评测代码版本和控制器参数都取自 pipeline-view 本身，代表运行换了也照样显示。 */
import {api, chip, delta, DOMAIN, DOMAIN_HELP, emptyState, errorBox, EVIDENCE, evidence, fmt, fmtMetric, html, icon, IMPL, metricInfo,
  NODE_STATE, OP_NAME, OWNER, ownerText, pageHead, PIPELINE_NAME, plainText, protocol, raw, RUN_STATUS, runStatus, setHTML, SPLIT,
  STEP_NAME, stepName, stepState, subject, targetName, TERMINAL, thresholdText, tip, trace} from '../core.js';

const isNum = fmt.isNum;

/* ---------------------------------------------------------------- 管线结构（阶段 = 图中的列；行位置让依赖连线尽量走直线） */
const LINES = {
  B: {
    label: PIPELINE_NAME.B,
    lede: '在目标环境上测量，校准仿真模型参数，再分别用校准前、后的模型整定控制器，在同一目标环境上评测。',
    stages: [
      {title: '设计探测', ids: ['probes', 'holdout_probes'], stages: ['probe_design']},
      {title: '测量', ids: ['source_obs', 'hidden_obs', 'holdout_obs'], stages: ['probe']},
      {title: '对比与校准', ids: ['compare', 'fit'], stages: ['diagnose', 'fit']},
      {title: '模型检验', ids: ['holdout'], stages: ['validate']},
      {title: '整定控制器', ids: ['ctrl_nominal', 'ctrl_fit'], stages: ['train']},
      {title: '目标环境评测', ids: ['eval_nominal', 'eval_fit'], stages: ['evaluate']},
      {title: '冻结与演练', ids: ['freeze', 'mock'], stages: ['freeze', 'mock', 'report']},
      {title: '尚未接入', ids: ['audit', 'real'], stages: ['audit', 'real'], pending: true},
    ],
    rows: {probes: 0, holdout_probes: 2, source_obs: 0, hidden_obs: 1, holdout_obs: 2, compare: 0, fit: 1, holdout: 2,
      ctrl_nominal: 0, ctrl_fit: 1, eval_nominal: 0, eval_fit: 1, mock: 0, freeze: 2, real: 0, audit: 2},
  },
  A: {
    label: PIPELINE_NAME.A,
    lede: '从人手示范出发：重定向成机器人参考动作，训练跟踪控制器，在开发仿真中执行、评测，并登记为技能。',
    stages: [
      {title: '人类示范', ids: ['episode'], stages: ['data']},
      {title: '理解与重定向', ids: ['interaction', 'reference'], stages: ['interaction', 'reference']},
      {title: '可行性检查', ids: ['replay'], stages: ['reference_check']},
      {title: '训练控制器', ids: ['train'], stages: ['train']},
      {title: '仿真执行', ids: ['execute'], stages: ['execute']},
      {title: '评测与登记', ids: ['score', 'evaluate', 'register'], stages: ['evaluate', 'report']},
    ],
    rows: {episode: 1, interaction: 0, reference: 1, replay: 0, train: 1, execute: 1, evaluate: 0, score: 1, register: 2},
  },
};
/** 全部已知阶段的先后（未知阶段按它在这里的位置归入最近的列） */
const STAGE_ORDER = ['data', 'interaction', 'reference', 'reference_check', 'probe_design', 'probe', 'diagnose', 'fit',
  'validate', 'train', 'execute', 'evaluate', 'report', 'freeze', 'mock', 'audit', 'real'];
/** 详情放在右侧的宽度（与 pipeline.css 的断点一致）；更窄时结果摘要放在流程图上方、详情放在流程图下方 */
const WIDE_Q = {n8: '(min-width: 1560px)', n6: '(min-width: 1440px)'};

/* ---------------------------------------------------------------- 登记原文 → 主视图用语 */
/* 算法登记的说明、已知局限、待确认事项、目标与模型版本的备注一律交给共享的 plainText（术语、算法登记里的整句改写、
   内部引用、日期写法与中文之间的空格都在共享术语表里），本页不另留改写规则 */
/** 负责团队：接口的 owner 键查共享的 OWNER，登记里的其他写法交给 ownerText */
const teamText = k => (k && Object.hasOwn(OWNER, k) ? OWNER[k] : ownerText(k)) || '—';
/** 待确认事项统一写“等待 <负责人>：<事项>”；选择题“A/B/C？”写成“A、B 还是 C？”，其余斜杠写顿号 */
function pendingText(p) {
  const who = ownerText(p.owner) || '负责人';
  const q = plainText(p.question || '')
    .replace(/([^？。；，\s/（）]+(?:\/[^？。；，\s/（）]+)+)？/g, m => { const xs = m.slice(0, -1).split('/'); return `${xs.slice(0, -1).join('、')}还是${xs[xs.length - 1]}？`; })
    .replace(/\s*\/\s*/g, '、');
  return `等待 ${who}：${q}`;
}
/** 卡片与状态里的到机时间（数字与年月之间用不换行空格，窄卡片上不会断成“1 / 月”）；正文里的日期写法交给 plainText */
const etaOf = s => { const m = String(s || '').match(/预计\s*(\d{4})-(\d{1,2})(?!\d)/); return m ? `预计 ${m[1]}\u00a0年\u00a0${+m[2]}\u00a0月` : ''; };
/** 秒 → 整数毫秒（用共享的 fmt.ms） */
const ms0 = s => fmt.ms(s * 1000, 0);
const quoteList = xs => { const q = xs.map(x => `“${x}”`); return q.length > 1 ? `${q.slice(0, -1).join('、')}和${q[q.length - 1]}` : q.join(''); };
const TRF_HELP = 'TRF：信赖域反射法（Trust Region Reflective），一种在参数上下界内求解非线性最小二乘的优化方法';

/* ---------------------------------------------------------------- 人话词典 */
/** 产物类型 → 人话（排在前面的更重要） */
const KIND = [
  ['EvaluationReport', '评测报告'], ['Trajectory', '关节轨迹'], ['RenderFrames', '渲染画面'], ['TwinSpec', '校准候选'],
  ['FitReport', '拟合报告'], ['HoldoutReport', '模型检验报告（留出探测）'], ['ControllerPackage', '控制器'], ['RobotReference', '机器人参考动作'],
  ['HumanEpisode', '人手示范片段'], ['InteractionSpec', '接触阶段划分'], ['ReplayReport', '回放报告'], ['ProbeSet', '探测动作集'],
  ['ObservationSet', '测量数据（关节读数）'], ['ResponseComparison', '响应对比'], ['Residuals', '逐时刻差异'], ['FreezeManifest', '冻结候选清单'],
  ['MockLog', '通信演练日志'], ['SkillPackage', '技能库记录'], ['FailureReport', '失败报告'], ['TrajectoryBundle', '逐回合轨迹'],
  ['RobotTransition', '仿真运动记录'], ['AuditReport', '验收报告'], ['AuditDetail', '验收明细'],
];
const KIND_MAP = new Map(KIND);
const KIND_RANK = new Map(KIND.map(([k], i) => [k, i]));
/** 输入名 → 人话（模型与测量数据按上游来源另行说明） */
const INPUT = {episode: '人手示范片段', interaction: '接触阶段划分', reference: '机器人参考动作', controller: '控制器', trajectory: '关节轨迹',
  evaluation: '评测报告', probes: '探测动作集', observations: '测量数据', holdout_obs: '留出探测的测量数据',
  holdout: '模型检验报告（留出探测）', candidate: '冻结候选', twin_candidate: '校准候选'};
/** 按算法：这一步做什么、输入（接口没给实际接入的输入时才用）。步骤名用共享的 stepName / OP_NAME */
const OP_DESC = {
  'fixture.human_episode': {what: '提供一段人手动作示范（关节角与触觉读数）。目前是合成数据，代替尚未接入的真实第一视角人手数据。', in: '无（直接生成）'},
  'mock.interaction': {what: '把示范切分成接触 / 未接触等阶段，供重定向使用。占位实现：按触觉读数的均值阈值切分。', in: '人手示范片段'},
  'mock.retarget': {what: '把人手动作映射成机器人手指能执行的参考动作。占位实现：按比例映射人手关节角，再平滑、补缺帧、限位；等待重定向团队交付正式算法。', in: '人手示范片段、接触阶段划分'},
  'builtin.reference.replay': {what: '在仿真中让手指直接回放参考动作，检查它在物理上能否做到，并保存实际运动。', in: '机器人参考动作、仿真模型'},
  'mock.mimic.train': {what: '得到一个让手指跟住参考动作的控制器。占位实现：在开发仿真上数值整定预瞄前馈控制器（不是强化学习训练）；等待跟踪控制团队交付。', in: '机器人参考动作、仿真模型'},
  'builtin.policy.execute': {what: '在开发仿真中用控制器跟踪参考动作，记录关节轨迹并渲染画面；执行前先检查控制器与手指的动作维度、频率和观测是否匹配。', in: '控制器、机器人参考动作'},
  'builtin.bench.score': {what: '按任务的判定规则判定这一次执行是否通过：计分窗内跟踪误差、响应滞后、最大误差都低于阈值，且关节不越界。', in: '关节轨迹'},
  'builtin.skill.register': {what: '把控制器和评测结果写入技能库。登记依据的是草案评测标准，未经独立验收。', in: '控制器、评测报告'},
  'builtin.bench.evaluate': {what: '用多个随机种子、每个种子多个回合评测控制器，统计通过数与平均误差。', in: '控制器'},
  'builtin.probe.design': {what: '设计一组用来测量手指动态响应的动作指令。', in: '无（从探测动作库生成）'},
  'builtin.target.probe': {what: '执行探测动作并记录关节响应。目标环境按预算扣次数，且只返回关节编码器读数。', in: '探测动作集'},
  'builtin.sysid.compare': {what: '比较仿真模型与目标环境在同样动作下的运动差异，看模型哪里不准。', in: '两组测量数据'},
  'builtin.sysid.fit': {what: '用目标环境的测量数据拟合仿真模型的物理参数（刚度、阻尼、时延等），得到一个校准候选。', in: '目标环境的测量数据、校准前模型'},
  'builtin.sysid.active_fit': {what: '边探测边挑选信息量最大的下一条探测动作，再校准模型参数。', in: '校准前模型'},
  'builtin.sysid.holdout': {what: '用从未参与拟合的探测动作（留出探测）检验模型：分别用校准前、后的模型预测这些动作，与目标环境返回的读数比较。这是对模型的检验，不是对控制器的评测。', in: '留出探测的测量数据、校准前后的模型'},
  'builtin.controller.tune': {what: '在仿真模型上数值整定平台的基础跟踪控制器，用来检验“模型变准 → 控制变好”。', in: '仿真模型'},
  'builtin.candidate.freeze': {what: '把校准后的模型、控制器和评测结果打包冻结，作为提交独立验收的候选。', in: '校准候选、控制器、评测报告、模型检验报告'},
  'builtin.mock.rehearsal': {what: '在硬件替身上演练控制器与硬件之间的通信协议：能力发现、单位与频率校验、超时、中止、日志。这只是通信协议演练，不涉及真机，也不产生任务通过率。', in: '控制器'},
  'builtin.audit.evaluate': {what: '在独立保留的验收环境中执行冻结候选，只返回汇总结果，作为正式验收成绩。', in: '冻结候选'},
};
/** 按步骤：同一算法在不同位置的具体含义 */
const STEP_DESC = {
  probes: '从探测动作库中选出一组用于校准的探测动作。',
  holdout_probes: '另设计一组只用于检验的探测动作（留出探测）。它们从不参与拟合，用来检验校准后的模型能否预测没参与拟合的动作。',
  source_obs: '在开发仿真（参数公开的模型）上执行探测动作，记录响应。',
  hidden_obs: '在目标环境上执行同样的探测动作；每条探测扣一次预算，只返回关节编码器读数。',
  holdout_obs: '在目标环境上执行留出探测动作并记录读数，留给“模型检验（留出探测）”使用。',
  ctrl_nominal: '用校准前模型（名义模型：按设计参数、未经校准）整定控制器，作为对照。',
  ctrl_fit: '用这次得到的校准候选（校准后的模型）整定控制器。',
  eval_nominal: '在目标环境上评测用校准前模型整定的控制器。',
  eval_fit: '在目标环境上评测用校准后模型整定的控制器。',
};
/** 节点卡上的关键指标（按优先级取第一个存在的） */
const CARD_METRICS = [
  ['model.holdout_rmse_rad', '模型预测误差（留出探测）', 'model.holdout_rmse_base_rad'],
  ['model.fit_rmse_after_rad', '拟合误差', 'model.fit_rmse_before_rad'],
  ['control.mean_rmse_rad', '跟踪误差'], ['control.rmse_rad', '跟踪误差'],
  ['model.response_rmse_rad', '运动差异'], ['mimic.train_rmse_rad', '整定误差（仿真内）'], ['reference.replay_rmse_rad', '回放误差'],
  ['cost.hidden_probes', '目标环境探测'], ['cost.source_probes', '开发仿真探测'],
  ['skill.registered', '技能库'], ['mock.interface_ok', '通信协议演练'],
];
/** 详情里改用的指标名（其余用共享的 metricInfo） */
const METRIC_LABEL = {'model.holdout_rmse_rad': '模型预测误差（留出探测，校准后）', 'control.mean_rmse_rad': '平均跟踪误差',
  'control.mean_lag_ms': '平均响应滞后', 'skill.registered': '登记结果',
  'mock.interface_ok': '通信协议演练（硬件替身）'};
/** 均值旁的回合间标准差：指标 → episode_stats 字段与格式 */
const SPREAD = {'control.mean_rmse_rad': ['rmse_rad', v => fmt.deg(v)], 'control.mean_lag_ms': ['lag_ms', v => fmt.ms(v)],
  'control.mean_max_err_rad': ['max_err_rad', v => fmt.deg(v)]};
const DONE = new Set(['succeeded', 'cache_hit', 'resumed']);
const SET_TEXT = {library: '探测动作库', holdout: '留出探测组（从不参与拟合）', custom: '自定义探测动作'};
const STRATEGY = {fixed: '预定探测动作顺序', dopt: 'D-optimal 逐条选择'};
const CTRL_KIND = {preview_ff: '预瞄前馈控制器', servo: '伺服控制器'};
/** 图例：“已跑通（…）”的含义（按算法的实现性质） */
const STUB_LEGEND = {mock: '链路能跑通，但算法是临时替身，结果不作为研究结论',
  fixture: '用合成数据代替尚未接入的真实数据，只验证链路，结果不作为研究结论'};

/* ---------------------------------------------------------------- 状态 */
const S = {root: null, line: 'B', step: null, D: null, M: null, sig: '', wide: null, alive: false, ro: null, timer: 0, full: false,
  raf: 0, seq: 0, onClick: null, onResize: null};

function parse(parts) {
  const L = String(parts[0] || 'B').toUpperCase();
  return {line: LINES[L] ? L : 'B', step: parts[1] || null};
}

const SOURCES = ['pipeline-view', 'tasks', 'targets', 'twins', 'algorithms', 'runs?limit=1000'];
async function load() {
  const res = await Promise.allSettled(SOURCES.map(n => api.get(n)));
  const val = i => (res[i].status === 'fulfilled' ? res[i].value : null);
  const err = i => (res[i].status === 'rejected' ? res[i].reason : null);
  if (err(0)) throw err(0);
  return {
    pv: val(0) || {},
    tasks: val(1) ? val(1).tasks || [] : null,
    targets: val(2) ? val(2).targets || [] : null,
    twins: val(3) ? val(3).twins || [] : null, twinsErr: err(3),
    algos: val(4) ? val(4).algorithms || [] : null,
    runs: val(5) ? val(5).runs || [] : null,
  };
}
/** 数据签名：没变就不重绘（实时刷新时用） */
const sigOf = D => JSON.stringify([D.pv, (D.tasks || []).map(t => [t.task_id, t.status, t.version]),
  (D.twins || []).map(t => [t.template, t.head && t.head.version, (t.versions || []).map(v => [v.artifact_id, v.is_head])]),
  (D.targets || []).map(t => [t.target_id, t.status]), (D.runs || []).map(r => [r.run_id, r.status]), !!D.algos]);
/** 两条线的代表运行（换了新的完整运行，或代表运行状态变了，才与本页有关） */
const repSig = pv => JSON.stringify(['A', 'B'].map(L => { const r = ((pv || {})[L] || {}).run; return r ? [r.run_id, r.status] : null; }));

/* ---------------------------------------------------------------- 模型：把代表运行的步骤放进阶段列 */
/** 步骤人话名用共享的 stepName()（先按步骤键，再按算法；都没收录时显示步骤键）；“尚未接入”的计划项自带 name。
    卡片上保留“|”断行点（配合 word-break: keep-all，避免把词拆开） */
const rawName = it => it.name || stepName(it, {breaks: true}) || it.id;
const nameOf = it => it.name || stepName(it) || it.id;
const breakable = s => String(s || '').split('|').map((seg, i) => (i ? html`<wbr>${seg}` : seg));
/** 卡片上状态词的断行点：“（”前、“复用”后（窄卡片上分两行，不把词拆开） */
const statusParts = t => String(t).split(/(?=（)|(?<=^复用)/);
const kindOf = k => String(k || '').split('|')[0];
const outputsOf = it => Object.values(it.outputs || {}).map(kindOf)
  .sort((a, b) => (KIND_RANK.get(a) ?? 99) - (KIND_RANK.get(b) ?? 99)).map(k => KIND_MAP.get(k)).filter(Boolean);
const produces = (n, kind) => Object.values(n.outputs || {}).some(k => kindOf(k) === kind);
const producing = (nodes, kind) => nodes.find(n => produces(n, kind));
const isStub = it => it.kind !== 'plan' && ['mock', 'fixture'].includes(it.namespace);
const isLive = r => !!r && (r.status === 'running' || r.status === 'submitted');

function nearestCol(n, cfg, colOf, lastWork) {
  const gi = STAGE_ORDER.indexOf(n.stage);
  if (gi >= 0) {
    let best = -1, bd = Infinity;
    cfg.stages.forEach((s, i) => {
      if (s.pending) return;
      s.stages.forEach(st => { const j = STAGE_ORDER.indexOf(st); if (j >= 0 && Math.abs(j - gi) < bd) { bd = Math.abs(j - gi); best = i; } });
    });
    if (best >= 0) return best;
  }
  const dc = (n.deps || []).map(d => colOf.get(d)).filter(c => c !== undefined);
  return dc.length ? Math.min(Math.max(...dc) + 1, lastWork) : 0;
}

function buildModel(line, D) {
  const cfg = LINES[line], P = (D.pv || {})[line] || {};
  const run = P.run || null;
  const nodes = (P.nodes || []).map(n => ({...n, kind: 'step'}));
  const evaluations = P.evaluations || [];
  const pendingCol = cfg.stages.findIndex(s => s.pending);
  const lastWork = pendingCol >= 0 ? pendingCol - 1 : cfg.stages.length - 1;
  const colOf = new Map();
  const later = [];
  nodes.forEach(n => {
    let c = cfg.stages.findIndex(s => s.ids.includes(n.id));
    if (c < 0) c = cfg.stages.findIndex(s => s.stages.includes(n.stage));
    if (c >= 0) colOf.set(n.id, c); else later.push(n);
  });
  later.forEach(n => colOf.set(n.id, nearestCol(n, cfg, colOf, lastWork)));
  nodes.forEach(n => { n.col = colOf.get(n.id); });

  const taskId = (nodes.find(n => n.config && n.config.task) || {config: {}}).config.task
    || (evaluations[0] && evaluations[0].task_id) || null;
  const task = taskId && D.tasks ? D.tasks.find(t => t.task_id === taskId) || null : null;
  const algo = ref => (D.algos || []).find(a => a.algo_ref === ref || a.algorithm_id === ref) || null;
  // 模型版本：这次运行用的模板、主版本、这次运行校准出的候选
  const tw = run && D.twins ? D.twins.find(t => t.template === run.template) || null : null;
  const vs = (tw && tw.versions) || [];
  const head = vs.find(v => v.is_head) || null;
  const fitVersion = run ? vs.find(v => v.run_id === run.run_id && v.origin === 'fit') || null : null;
  // 评测（含逐回合统计 episode_stats、终止原因 terminal_counts、评测代码版本 code_version）与控制器参数（节点的 controller）
  // 都来自 pipeline-view 本身
  const M = {line, cfg, P, run, nodes, evaluations, runs: P.runs, D, task, taskId, algo, tw, head, fitVersion,
    headV: tw && tw.head ? tw.head.version : null,
    headUsed: !!(head && run && (head.downstream || []).some(d => d.run_id === run.run_id)),
    parentV: fitVersion ? vs.find(v => v.artifact_id === fitVersion.parent) || head : head,
    paramSpecs: (tw && tw.param_specs) || [],
    stubbed: nodes.some(isStub),
    evalOf: id => evaluations.find(e => e.node === id) || null};

  const items = nodes.slice();
  if (run && pendingCol >= 0) {
    if (!nodes.some(n => n.algorithm_id === 'builtin.audit.evaluate' || n.stage === 'audit')) items.push(auditItem(M, pendingCol));
    if (!nodes.some(n => n.stage === 'real')) items.push(realItem(M, pendingCol));
  }
  // 行：先放有预设位置的，再把其余的放进本列第一个空位；最后去掉整行为空的行
  const occ = new Set();
  const place = it => {
    let r = cfg.rows[it.id];
    if (r === undefined || occ.has(it.col + ':' + r)) { r = 0; while (occ.has(it.col + ':' + r)) r++; }
    occ.add(it.col + ':' + r); it.row = r;
  };
  items.filter(i => cfg.rows[i.id] !== undefined).forEach(place);
  items.filter(i => cfg.rows[i.id] === undefined).forEach(place);
  const used = [...new Set(items.map(i => i.row))].sort((a, b) => a - b);
  items.forEach(i => { i.row = used.indexOf(i.row); });
  M.items = items;
  M.nRows = used.length;
  M.byId = new Map(items.map(i => [i.id, i]));
  M.edges = [];
  items.forEach(i => (i.deps || []).forEach(d => { if (M.byId.has(d) && d !== i.id) M.edges.push({u: d, v: i.id, plan: i.kind === 'plan'}); }));
  M.downs = id => items.filter(x => (x.deps || []).includes(id));
  return M;
}

/** 独立验收（不是运行步骤）：状态直接取接口的 B.audit（任务状态、验收环境、最近一次验收运行与结果），不再推断 */
function auditItem(M, col) {
  const A = M.P.audit || null;
  const algo = M.algo('builtin.audit.evaluate');
  const freeze = producing(M.nodes, 'FreezeManifest');
  const task = A && M.D.tasks ? M.D.tasks.find(t => t.task_id === A.task_id) || null : null;
  const tname = A ? `${A.task_id}${task && task.title ? ` ${task.title}` : ''}` : '';
  const ready = !!A && ['sealed', 'available'].includes(A.target_status);
  const env = A ? (ready ? '验收环境就绪' : '验收环境未就绪') : '';
  const last = A && A.last_run, res = A && A.result;
  const failMsg = last && last.failure ? (typeof last.failure === 'string' ? last.failure : last.failure.message || last.failure.category || '') : '';
  let status, short, why, whyTitle = '为什么还没做';
  if (!A) {
    status = {kind: 'off', text: '状态未登记'}; short = '接口没有返回验收状态'; why = '接口没有返回独立验收的状态，无法判断。';
  } else if (res) {
    status = {kind: 'done', text: '已验收'}; whyTitle = '验收情况';
    short = `最近一次：通过 ${fmt.frac(res.n_success, res.n_valid)}`;
    why = `最近一条公开的验收结果来自 ${fmt.date(res.created_at)} 的运行（${SPLIT[res.split] || res.split || '划分未登记'}），通过 ${fmt.frac(res.n_success, res.n_valid)}。`;
  } else if (last && isLive(last)) {
    status = {kind: 'live', text: '验收进行中'}; whyTitle = '验收情况';
    short = `${fmt.date(last.created_at)} 开始`; why = '独立验收正在进行，结果出来后显示在这里。';
  } else if (last && last.status === 'failed') {
    status = {kind: 'bad', text: '验收未完成'};
    short = '最近一次验收运行失败';
    why = `最近一次验收运行（${fmt.date(last.created_at)}）失败${failMsg ? `：${failMsg}` : ''}；还没有验收成绩。`;
  } else if (A.task_status !== 'frozen') {
    status = {kind: 'warn', text: '尚未验收', full: `${env} · 尚未验收`};
    short = `等待 ${A.task_id} 评测标准冻结`;
    why = `${tname}的评测标准仍是草案${isNum(A.task_version) ? `（第 ${A.task_version} 版）` : ''}；独立验收只接受冻结的评测标准和冻结候选。`
      + (freeze && DONE.has(freeze.state) ? '这次运行已经产生冻结候选，评测标准冻结后即可提交。' : '');
  } else {
    status = {kind: 'plan', text: '尚未验收', full: `${env} · 尚未验收`};
    short = '评测标准已冻结，尚未提交';
    why = `${tname}的评测标准已冻结；还没有提交独立验收，也没有验收成绩。`;
  }
  const tgt = A && (M.D.targets || []).find(t => t.target_id === A.target_id);
  const rows = [];
  if (algo && algo.changelog) rows.push(['方法', plainText(algo.changelog)]);
  if (algo && algo.owner) rows.push(['负责团队', teamText(algo.owner)]);
  if (A) {
    rows.push(['验收环境', `${ready ? '已就绪' : '未就绪'}（${targetName(A.target_id)}${tgt && tgt.notes ? `：${plainText(tgt.notes)}` : ''}）`]);
    rows.push(['评测标准', html`${tname}${isNum(A.task_version) ? `（第 ${A.task_version} 版）` : ''} ${protocol(A.task_status)}`]);
    rows.push(['最近一次验收运行', last ? html`${fmt.date(last.created_at)} · ${RUN_STATUS[last.status] || last.status || '—'} ${trace(`#dev/runs/${encodeURIComponent(last.run_id)}`)}` : '还没有']);
    rows.push(['验收结果', res ? `通过 ${fmt.frac(res.n_success, res.n_valid)}（${SPLIT[res.split] || res.split || '划分未登记'}）` : '尚无']);
  }
  return {id: 'audit', kind: 'plan', col, name: '独立验收', deps: freeze ? [freeze.id] : [], status, short, whyTitle,
    impl: env, what: OP_DESC['builtin.audit.evaluate'].what, why, rows};
}

/** 真实 CyberHand（不是运行步骤）：状态与接入计划直接取接口的 real 字段 */
function realItem(M, col) {
  const R = M.P.real || null;
  const mock = producing(M.nodes, 'MockLog');
  const reserved = ((M.task || {}).splits || []).filter(s => s.status === 'reserved' && ['domain', 'adaptation'].includes(s.dimension));
  const eta = R ? etaOf(R.plan) : '';
  let status;
  if (!R) status = {kind: 'off', text: '未登记'};
  else if (R.status === 'unavailable') status = {kind: 'plan', text: '未到机', full: eta ? `未到机（${eta}）` : '未到机'};
  else if (R.status === 'available') status = {kind: 'done', text: '已接入'};
  else status = {kind: 'off', text: '未接入'};
  const rows = [];
  if (R && R.plan) rows.push(['接入计划', plainText(R.plan)]);
  if (R && R.notes) rows.push(['目标登记', R.notes]);
  if (reserved.length) rows.push(['预留的评测', `${reserved.map(s => SPLIT[s.name] || s.description || s.name).join('、')}（${M.task.task_id} 已预留，真机到位后启用）`]);
  if (mock) rows.push(['通信协议演练', DONE.has(mock.state) ? '这次运行已在硬件替身上演练通信协议（只验证通信，不涉及真机，也不产生任务通过率）' : `硬件通信演练：${NODE_STATE[mock.state] || '未执行'}`]);
  return {id: 'real', kind: 'plan', col, name: '真实 CyberHand', deps: mock ? [mock.id] : [], status,
    short: R && R.status === 'unavailable' ? (eta ? `${eta}到机` : (R.notes || '真机尚未到位')) : '',
    impl: DOMAIN.real, what: '把冻结的控制器部署到真实 CyberHand 上评测。',
    why: R && R.status === 'unavailable' ? `真实 CyberHand 尚未到位${eta ? `（${eta}到机）` : ''}。在此之前，控制器与硬件之间的通信协议先在硬件替身上演练。` : '见目标登记。',
    rows};
}

/* ---------------------------------------------------------------- 状态词、证据、指标、配置 */
/** 步骤状态用共享的 stepState()：平台实现的步骤写中性“已完成”，占位实现写“已跑通（占位实现）”，合成数据写“已跑通（合成数据）”；
    “尚未接入”的计划项用自己的状态 */
const nodeStatus = it => (it.kind === 'plan' ? it.status : stepState(it));
/** 占位或合成数据的步骤复用了之前运行的输出：状态仍写“已跑通（…）”，另加“复用已有结果”（平台实现的步骤，状态本身就写“复用已有结果”） */
const reusedStub = (it, st) => it.kind !== 'plan' && st.reused === 'cache' && st.kind === 'warn';
const statusChip = st => {
  const p = statusParts(st.text);
  return chip(st.kind, breakable(p.join('|')), st.help || '', {wrap: p.length > 1});
};
/** 产出报告的步骤按代码内容编号（与仿真实验、性能演进、科研中心的“评测代码 / 模型检验代码第 N 版”同一编号）；
    登记的语义版本（v1.0.0）不随代码内容变，主视图不放在卡片上，只在详情里注明 */
const CODE_WORD = {'builtin.bench.evaluate': '评测代码', 'builtin.bench.score': '评测代码', 'builtin.sysid.holdout': '模型检验代码',
  'builtin.audit.evaluate': '验收代码'};
const codeText = it => (it && isNum(it.code_version)
  ? `${CODE_WORD[it.algorithm_id] || '代码'}第 ${it.code_version} 版${it.code_current === true ? '（当前）' : it.code_current === false ? '（不是当前登记的代码）' : ''}` : '');
const CODE_HELP = '按代码内容在公开报告里首次出现的先后编号：同一个登记版本（如 v1.0.0）下，代码改过就记为新的一版。不同版本代码得到的结果不当作同一设置下的波动。';
/** 卡片上的实现说明：产出报告的步骤写代码版本（短写法，实现性质与“当前”在详情里），其余写实现性质 */
const implText = it => (it.kind === 'plan' ? it.impl
  : isNum(it.code_version) ? `${CODE_WORD[it.algorithm_id] || '代码'}第 ${it.code_version} 版` : (IMPL[it.namespace] || it.namespace));

/** 证据标记用共享的 evidence()，只换两处文字：硬件替身写明“仅通信协议演练”（这次运行的证据含硬件替身，
    但它只演练通信协议；悬停说明仍是共享的 EVIDENCE_HELP）；运行中还没登记证据时写“运行中，证据待登记” */
const EV_LABELS = {mock: `${EVIDENCE.mock} · 仅通信协议演练`};
const evBadges = (kind, lineage = false, {live = false} = {}) =>
  evidence(kind, lineage, {labels: EV_LABELS, empty: live ? '运行中，证据待登记' : ''});

function keyMetric(it, M) {
  const m = it.metrics || {};
  for (const [k, label, before] of CARD_METRICS) {
    const v = m[k];
    if (v === undefined || v === null) continue;
    if (before && isNum(m[before]) && isNum(v)) return {label, pair: [fmtMetric(before, m[before]), fmtMetric(k, v)]};
    let text;
    if (metricInfo(k).unit === 'count' && isNum(v)) text = `${Math.round(v)} 次`;
    else if (k === 'skill.registered') text = v ? '已写入（未经验证）' : '未写入';
    else if (k === 'mock.interface_ok') return {label, text: v ? '全部检查通过' : '有检查未通过', sub: '在硬件替身上，无真机'};
    else text = fmtMetric(k, v);
    const ev = /^control\./.test(k) ? M.evalOf(it.id) : null;
    return {label, text, sub: ev && isNum(ev.n_valid) ? `通过 ${fmt.frac(ev.n_success, ev.n_valid)}` : ''};
  }
  const keys = Object.keys(m);
  if (keys.length) return {label: metricInfo(keys[0]).label, text: fmtMetric(keys[0], m[keys[0]])};
  if (DONE.has(it.state)) { const o = outputsOf(it).slice(0, 2).join('、'); if (o) return {label: '产出', text: o}; }
  return null;
}

/** 测试环境的写法：目标环境第一次出现（运行信息条）带完整说明，之后只写“目标环境” */
const envFull = id => (/^hidden\//.test(String(id)) && !/fixture/.test(String(id))
  ? `${targetName(id)}（参数保密的仿真，代替尚未到位的真机，不是真机）` : targetName(id));
/** 上游步骤里“在目标环境上”探测的段数（拟合与留出探测检验的样本量） */
const upstreamProbes = (it, M) => (it.deps || []).map(d => M.byId.get(d)).filter(u => u && isNum((u.metrics || {})['cost.hidden_probes']));

/** 输入：以这次运行实际接上的输入为准（inputs_wired），模型与测量数据写明来源；清单里没接上的可选输入单独列出 */
function inputsOf(it, M) {
  if (!Array.isArray(it.inputs_wired)) return null;
  const decl = it.inputs || {};
  const ups = (it.deps || []).map(d => M.byId.get(d)).filter(Boolean);
  const taken = new Set();
  const headText = `模型主版本${isNum(M.headV) ? ` v${M.headV}` : ''}${M.head && M.head.origin === 'nominal' ? '（名义参数，未经校准）' : ''}`;
  const label = n => {
    const k = kindOf(decl[n]);
    if (k === 'TwinSpec') {
      if (n === 'twin_base') return M.headUsed ? `校准前模型（模型主版本${isNum(M.headV) ? ` v${M.headV}` : ''}）` : '校准前模型';
      if (n === 'twin_candidate' || ups.some(u => produces(u, 'TwinSpec'))) return '校准候选';
      return M.headUsed ? headText : '仿真模型（来自模型库）';
    }
    if (k === 'ObservationSet') {
      const p = ups.find(u => !taken.has(u.id) && produces(u, k));
      if (p) { taken.add(p.id); const t = (p.config || {}).target; return `${INPUT[n] || '测量数据'}（${t ? targetName(t) : nameOf(p)}）`; }
    }
    return INPUT[n] || KIND_MAP.get(k) || n;
  };
  return {labels: it.inputs_wired.map(label),
    optional: (it.optional_inputs || []).filter(n => !it.inputs_wired.includes(n))
      .map(n => (kindOf(decl[n]) === 'TwinSpec' ? '仿真模型' : INPUT[n] || KIND_MAP.get(kindOf(decl[n])) || n))};
}

function configRows(it, M) {
  const c = it.config || {}, rows = [];
  if (c.target) rows.push(['测试环境', targetName(c.target)]);
  else if (c.domain) rows.push(['测试环境', DOMAIN[c.domain] || c.domain]);
  if (c.split) rows.push(['划分', SPLIT[c.split] || c.split]);
  if (c.task) {
    const t = (M.D.tasks || []).find(x => x.task_id === c.task);
    rows.push(['任务', t ? html`${t.task_id} ${t.title} ${protocol(t.status)}` : c.task]);
  }
  if (c.set) rows.push(['探测集', SET_TEXT[c.set] || c.set]);
  if (Array.isArray(c.params)) {
    const specs = M.paramSpecs;
    const def = specs.filter(p => p.fit_default);
    rows.push(['拟合参数', c.params.map(p => (p === 'default'
      ? (def.length ? `模型模板默认的 ${def.length} 个拟合参数` : '模型模板默认的拟合参数') : ((specs.find(s => s.name === p) || {}).description || p))).join('、')]);
  }
  if (c.strategy) rows.push(['探测策略', STRATEGY[c.strategy] || c.strategy]);
  return rows;
}

const lagThreshold = task => ((task && task.thresholds) || []).find(h => h.metric === 'lag_ms') || null;
/** 平均响应滞后与阈值相差不到 10% 时的说明：阈值按单个回合判定，给出逐回合范围与滞后超限的回合数（评测带逐回合统计时） */
function lagNote(ev, task) {
  const th = lagThreshold(task);
  if (!ev || !th || !isNum(ev.mean_lag_ms) || !isNum(th.value) || th.value <= 0) return '';
  const diff = ev.mean_lag_ms - th.value;
  if (Math.abs(diff) > 0.1 * th.value) return '';
  const rel = diff > 0 ? '略高于' : diff < 0 ? '略低于' : '正好等于';
  const s = ev.episode_stats && ev.episode_stats.lag_ms;
  const range = s && isNum(s.min) && isNum(s.max) ? `（各回合 ${fmt.ms(s.min)} 至 ${fmt.ms(s.max)}）` : '';
  const tc = ev.terminal_counts;
  const over = tc && isNum(tc.lag_exceeded) && isNum(ev.n_valid) ? `：${ev.n_valid} 个回合中 ${tc.lag_exceeded} 个滞后超限` : '';
  return `平均响应滞后为 ${fmt.ms(ev.mean_lag_ms)}${range}，${rel} ${fmt.n(th.value)} ms 的单回合阈值${task.status === 'frozen' ? '' : '（草案）'}${over}，所以通过数对滞后很敏感。`;
}
const termText = tc => Object.entries(tc)
  .sort((a, b) => (a[0] === 'goal_reached' ? -1 : b[0] === 'goal_reached' ? 1 : b[1] - a[1]))
  .map(([k, n]) => `${TERMINAL[k] || k} ${n}`).join('、');
/** 均值旁的回合间标准差（评测的 episode_stats；只有 1 个回合时没有标准差，不写） */
const spreadOf = (k, ev) => { const s = SPREAD[k]; const e = s && ev && ev.episode_stats && ev.episode_stats[s[0]]; return e && isNum(e.std) ? s[1](e.std) : ''; };
/** 评测所用控制器的参数：被评测步骤上游的整定步骤带 controller（kind、lead_s 等） */
const ctrlOf = (M, it) => { const u = it && (it.deps || []).map(d => M.byId.get(d)).find(n => n && n.controller); return u ? u.controller : null; };
/** 校准前（名义）与这次校准后的“指令到执行的时延”（秒） */
function delayOf(M) {
  const fitted = M.fitVersion && ((M.fitVersion.fit_summary || {}).fitted || M.fitVersion.fitted);
  const base = M.parentV && M.parentV.params ? M.parentV.params.delay : null;
  const spec = M.paramSpecs.find(p => p.name === 'delay');
  return fitted && isNum(fitted.delay) && isNum(base) && (!spec || spec.unit === 's') ? {base, fit: fitted.delay} : null;
}

/** 详情“这一步的指标”：[名称, 数值, 说明]。评测类把通过数合成一行，均值配回合间标准差；整定步骤写控制器类型与预瞄提前量 */
function metricRows(it, M) {
  const ev = M.evalOf(it.id);
  const rows = [];
  if (it.algorithm_id === 'builtin.sysid.holdout') {
    const ups = upstreamProbes(it, M);
    if (ups.length) rows.push(['样本', `1 次校准，在 ${ups.reduce((s, u) => s + u.metrics['cost.hidden_probes'], 0)} 段留出探测动作上`, '']);
  }
  if (ev && isNum(ev.n_valid)) rows.push(['任务判定', `通过 ${fmt.frac(ev.n_success, ev.n_valid)}${isNum(ev.success_rate) ? `（${fmtMetric('control.success_rate', ev.success_rate)}）` : ''}`, '']);
  Object.entries(it.metrics || {}).forEach(([k, v]) => {
    if (ev && (k === 'control.success_rate' || k === 'control.n_valid')) return;   // 已并入“任务判定”
    const info = metricInfo(k);
    let text = fmtMetric(k, v);
    if (k === 'skill.registered') text = v ? (M.stubbed ? '已写入技能库（占位链路产物，未经验证）' : '已写入技能库（依据草案评测标准，未经独立验收）') : '未写入技能库';
    if (k === 'mock.interface_ok') text = v ? '全部检查通过（只验证通信协议，无真机）' : '有检查未通过（只验证通信协议，无真机）';
    const sd = spreadOf(k, ev);
    // “4.1 ± 1.5 ms”：两边单位相同（ms）时只写一次，与总览一致；角度照常写“0.29° ± 0.04°”
    const pm = sd ? (/ ms$/.test(text) && / ms$/.test(sd) ? `${text.slice(0, -3)} ± ${sd}` : `${text} ± ${sd}`) : text;
    rows.push([METRIC_LABEL[k] || info.label, pm, info.help || '']);
  });
  if (ev && ev.terminal_counts && Object.keys(ev.terminal_counts).length) rows.push(['逐回合判定', termText(ev.terminal_counts), '']);
  const c = it.controller;
  if (c && c.kind) rows.push(['控制器类型', CTRL_KIND[c.kind] || c.kind, '']);
  if (c && isNum(c.lead_s)) rows.push(['预瞄提前量', ms0(c.lead_s), '控制器按参考轨迹提前这么久下发指令，用来抵消指令到执行的时延']);
  return rows;
}

const stepLink = (M, it, extra = '') => html`<a class="pl-steplink" href="#pipeline/${M.line}/${encodeURIComponent(it.id)}">${nameOf(it)}${extra}</a>`;

/* ---------------------------------------------------------------- 渲染：运行背景条 */
/** 代表运行的设置：管线、模型模板、测试环境与运行模式，取它在运行列表里的那一项（template / target 与其他运行同一取法）；
    列表里没有它时退回 pipeline-view 的记录。模型模板取不到时无法判断“同样设置”，返回 null */
function runScope(D, line) {
  const run = ((D.pv || {})[line] || {}).run;
  if (!run) return null;
  const me = (D.runs || []).find(r => r.run_id === run.run_id) || {pipeline: line, template: run.template, target: run.target, mode: 'full'};
  return me.template ? {pipeline: me.pipeline || line, template: me.template, target: me.target ?? null, mode: me.mode || 'full'} : null;
}
/** 运行按用途分组（运行背景条的计数与“两条管线怎么衔接”的核对共用）。“同样设置”= 与代表运行同一管线、模型模板、
    测试环境与运行模式（运行列表的 pipeline / template / target / mode，不比较运行标题）；科研实验分组运行与准备共享留出探测数据的
    运行先单独计（后者在运行列表里没有用途字段，按标题前缀认，与共享的 runTitle 同一认法） */
function runGroup(r, scope) {
  if (r.experiment_id) return 'exp';
  if (/^共享留出观测/.test(r.title || '')) return 'shared';
  if (r.pipeline === scope.pipeline && (r.mode || 'full') === scope.mode && r.template === scope.template
    && (r.target ?? null) === scope.target) return 'same';
  if (/fixture/.test(r.title || '') || /fixture/.test(r.evidence_kind || '')) return 'synth';
  if (r.mode === 'replay') return 'replay';
  return 'other';
}
/** 这条管线的运行按用途拆开计数（运行列表与接口总数对不上、或认不出代表运行的设置时不拆） */
function runBreakdown(M) {
  const all = (M.D.runs || []).filter(r => r.pipeline === M.line);
  const scope = runScope(M.D, M.line);
  if (!M.D.runs || !scope || !isNum(M.runs) || all.length !== M.runs) return null;
  const g = {same: 0, exp: 0, shared: 0, synth: 0, replay: 0, other: 0};
  all.forEach(r => { g[runGroup(r, scope)]++; });
  return g.same ? g : null;   // 代表运行自己一定算“同样设置”；一个都没有说明列表与代表运行对不上，不拆
}

function runBar(M) {
  const r = M.run;
  const live = isLive(r);
  const cur = r.current_node && M.byId.get(r.current_node);
  const tplCls = /^fixture/.test(r.template || '') ? 'synthetic' : 'reference';
  const domains = [...new Set(M.nodes.map(n => (n.config || {}).domain).filter(Boolean))];
  const f = r.failure;
  const fNode = f && f.node && M.byId.get(f.node);
  const dom = !r.target && domains.length === 1 && DOMAIN[domains[0]] ? domains[0] : null;
  const g = runBreakdown(M);
  const rest = g ? M.runs - g.same : 0;
  const kinds = g ? [['exp', '科研实验分组运行'], ['shared', '准备共享留出探测数据'], ['synth', '合成测试模型自检'], ['replay', '回放复用'], ['other', '其他']]
    .filter(([k]) => g[k]) : [];
  // 计数的细节在手机上收起（说明气泡里有完整拆分），把首屏留给结果
  const more = g ? `（同样设置共 ${g.same} 次完整运行${rest > 0 ? `；这条管线另有 ${rest} 次运行不在图中：${kinds.map(([, t]) => t).join('、')}` : ''}）`
    : isNum(M.runs) ? `（这条管线共 ${M.runs} 次运行，含实验与辅助运行）` : '';
  const parts = g ? [`同样设置（同一模型与测试环境）的完整运行 ${g.same} 次`, ...kinds.map(([k, t]) => `${t} ${g[k]} 次`)] : [];
  const noteTip = `代表运行的选法：这条管线最近一次完整运行，不含科研实验分组运行与辅助运行；有正在进行的完整运行时显示它。${parts.length ? `这条管线共 ${M.runs} 次运行：${parts.join('、')}。` : ''}其余运行在开发者工具中查看。`;
  return html`<div class="pl-run" role="group" aria-label="图中这次运行的背景">
    <span class="pl-run-i"><span class="pl-k">运行创建</span><span>${fmt.date(r.created_at)}</span></span>
    <span class="pl-run-i">${subject(tplCls, r.template || '')}</span>
    ${r.target ? html`<span class="pl-run-i"><span class="pl-k">测试环境</span><span>${envFull(r.target)}</span></span>`
      : dom ? html`<span class="pl-run-i"><span class="pl-k">测试环境</span><span>${DOMAIN[dom]}</span>${DOMAIN_HELP[dom] ? tip(DOMAIN_HELP[dom], `${DOMAIN[dom]}的说明`) : ''}</span>` : ''}
    <span class="pl-run-i"><span class="pl-k">证据</span>${evBadges(r.evidence_kind, false, {live})}</span>
    ${M.task ? html`<span class="pl-run-i">${protocol(M.task.status)}</span>` : ''}
    <span class="pl-run-i">${runStatus(r.status)}${live ? html`<span class="pl-run-prog">进度 ${fmt.pct(r.progress)}${cur ? html`，当前步骤 ${stepLink(M, cur)}` : ''}</span>` : ''}</span>
    ${r.status === 'failed' && f ? html`<span class="pl-run-i pl-run-fail">${fNode ? html`失败在 ${stepLink(M, fNode)}：` : '失败原因：'}${typeof f === 'string' ? f : f.message || f.category || ''}</span>` : ''}
    <span class="pl-run-i pl-run-note"><span>${live ? '图中为正在进行的完整运行' : '图中为最近一次完整运行'}${more ? html`<span class="pl-run-more">${more}</span>` : ''}</span>${tip(noteTip, '代表运行选法的说明')}</span>
    <span class="pl-run-trace">${trace(`#dev/runs/${encodeURIComponent(r.run_id)}`)}</span>
  </div>`;
}

/* ---------------------------------------------------------------- 渲染：流程图 */
function cardHTML(M, it) {
  const sel = S.step === it.id;
  const href = `#pipeline/${M.line}/${encodeURIComponent(it.id)}`;
  const st = nodeStatus(it);
  const plan = it.kind === 'plan';
  const ups = (it.deps || []).map(d => M.byId.get(d)).filter(Boolean);
  const km = plan ? null : keyMetric(it, M);
  const reuse = reusedStub(it, st);
  const cls = `pl-node${plan ? ' is-plan' : ''}${isStub(it) ? ' is-stub' : ''}${it.state === 'failed' ? ' is-failed' : ''}`;
  return html`<a class="${cls}" href="${href}" data-id="${it.id}" data-c="${it.col}" data-r="${it.row}" style="--c:${it.col + 1};--r:${it.row + 2}" ${sel ? raw('aria-current="true"') : ''}>
    <span class="pl-node-name">${breakable(rawName(it))}</span>
    ${implText(it) ? html`<span class="pl-node-impl">${implText(it)}</span>` : ''}
    <span class="pl-node-st">${statusChip(st)}</span>
    ${reuse ? html`<span class="pl-node-note">复用已有结果</span>` : ''}
    ${km ? html`<span class="pl-m"><small>${km.label}</small>${km.pair
      ? html`<b><span class="pl-m-a">${km.pair[0]}</span><span class="pl-m-arrow" aria-hidden="true">→</span><span class="pl-m-b">${km.pair[1]}</span></b>`
      : html`<b>${km.text}</b>`}${km.sub ? html`<small class="pl-m-sub">${km.sub}</small>` : ''}</span>` : ''}
    ${plan && it.short ? html`<span class="pl-node-note">${it.short}</span>` : ''}
    ${ups.length ? html`<span class="sr-only">，${plan ? '计划接在' : '接在'}${quoteList(ups.map(nameOf))}之后</span>` : ''}
  </a>`;
}

function flowHTML(M) {
  const n = M.cfg.stages.length;
  const stages = M.cfg.stages.map((s, c) => {
    const its = M.items.filter(i => i.col === c).sort((a, b) => a.row - b.row);
    const hasSteps = its.some(i => i.kind === 'step');
    const title = s.pending && hasSteps ? '独立验收与真机' : s.title;
    return html`<div class="pl-stage${s.pending ? ' is-pending' : ''}">
      <h3 class="pl-col-head" data-c="${c}" style="--c:${c + 1}"><span class="pl-col-n">${c + 1}</span><span>${title}</span></h3>
      ${its.length ? its.map(i => cardHTML(M, i)) : html`<p class="pl-col-empty" style="--c:${c + 1};--r:2">这次运行没有这一阶段的步骤</p>`}
    </div>`;
  });
  const hasPlan = M.items.some(i => i.kind === 'plan');
  // 图例只列这次运行里出现的“已跑通（…）”状态（文字取自共享的 stepState，与卡片一致）
  const stubs = new Map();
  M.items.filter(isStub).sort((a, b) => (a.namespace === 'mock' ? 0 : 1) - (b.namespace === 'mock' ? 0 : 1)).forEach(i => {
    const s = nodeStatus(i);
    if (s.kind === 'warn' && !stubs.has(s.text)) stubs.set(s.text, STUB_LEGEND[i.namespace] || STUB_LEGEND.mock);
  });
  return html`<section class="panel pl-flow-panel${M.stubbed ? ' is-selftest' : ''}" aria-labelledby="plFlowTitle">
    <h2 class="sr-only" id="plFlowTitle">${M.line} 线这次运行的步骤，按阶段从左到右</h2>
    <div class="pl-flow-scroll">
      <div class="pl-flow" style="--pl-n:${n}">
        <svg class="pl-edges" aria-hidden="true" focusable="false"></svg>
        <div class="pl-grid" style="--pl-n:${n}">${stages}</div>
      </div>
    </div>
    <ul class="pl-legend">
      <li class="pl-wide-only"><i class="pl-ln" aria-hidden="true"></i>实线：这次运行中实际的依赖关系，箭头指向使用结果的步骤</li>
      <li class="pl-narrow-only">按阶段从上到下排列；点开步骤可以看到它接在哪些步骤之后</li>
      ${hasPlan ? html`<li><i class="pl-ln dash" aria-hidden="true"></i>虚线框：尚未接入，不是这次运行的步骤</li>` : ''}
      <li>${chip('done', '已完成')}<span>步骤已执行，不代表结果好坏</span></li>
      ${[...stubs].map(([text, note]) => html`<li>${chip('warn', text)}<span>${note}</span></li>`)}
    </ul>
  </section>`;
}

/* ---------------------------------------------------------------- 渲染：结果摘要与详情 */
function resultRow(M, it, label, a, b, fmtFn, sense, note) {
  // 亮绿只给“校准后”的值；单个数值用正文色
  return html`<li>
    <div class="pl-res-top"><a class="pl-res-name" href="#pipeline/${M.line}/${encodeURIComponent(it.id)}">${label}</a>
      <span class="pl-res-vals">${a !== null ? html`<span class="a">${fmtFn(a)}</span><span class="pl-m-arrow" aria-hidden="true">→</span>` : ''}<span class="${a !== null ? 'b' : 'v'}">${fmtFn(b)}</span></span></div>
    ${sense !== null || note ? html`<div class="pl-res-sub">${sense !== null ? delta(a, b, sense) : ''}${note ? html`<span>${note}</span>` : ''}</div>` : ''}
  </li>`;
}

/** 机理（数据齐全时才写）：预瞄前馈控制器在校准后的模型上整定，提前量变大，补偿了校准出的指令时延。
    控制器参数取自被评测的两个控制器各自的整定步骤（节点的 controller） */
function mechanism(M, en, ef, e0, e1) {
  const c0 = ctrlOf(M, en), c1 = ctrlOf(M, ef);
  const d = delayOf(M);
  if (!c0 || !c1 || c0.kind !== 'preview_ff' || c1.kind !== 'preview_ff' || !isNum(c0.lead_s) || !isNum(c1.lead_s) || !(c1.lead_s > c0.lead_s)) return '';
  if (!d || !(d.fit > d.base) || !e0 || !e1 || !isNum(e0.mean_lag_ms) || !isNum(e1.mean_lag_ms)) return '';
  return `控制器带预瞄前馈。在校准后的模型上整定时，预瞄提前量从 ${ms0(c0.lead_s)} 增加到 ${ms0(c1.lead_s)}，补偿了模型里多出来的指令时延（“指令到执行的时延”校准前 ${ms0(d.base)}，校准后约 ${ms0(d.fit)}），所以目标环境上的平均响应滞后从 ${fmt.ms(e0.mean_lag_ms)} 降到 ${fmt.ms(e1.mean_lag_ms)}。`;
}

function summaryB(M) {
  const ho = M.items.find(i => i.kind === 'step' && isNum((i.metrics || {})['model.holdout_rmse_rad']));
  const en = M.byId.get('eval_nominal'), ef = M.byId.get('eval_fit');
  const e0 = en && M.evalOf(en.id), e1 = ef && M.evalOf(ef.id);
  const rows = [];
  if (ho) {
    const hm = ho.metrics, base = isNum(hm['model.holdout_rmse_base_rad']) ? hm['model.holdout_rmse_base_rad'] : null;
    const ups = upstreamProbes(ho, M);
    const n = ups.reduce((s, u) => s + u.metrics['cost.hidden_probes'], 0);
    rows.push(resultRow(M, ho, metricInfo('model.holdout_rmse_rad').label, base, hm['model.holdout_rmse_rad'], v => fmt.deg(v), base !== null ? -1 : null,
      ups.length ? `模型检验：1 次校准，在 ${n} 段留出探测动作上` : '模型检验（留出探测）'));
  }
  if (e0 && e1) {
    const sd = [e0, e1].map(e => spreadOf('control.mean_rmse_rad', e));
    const n = e0.n_valid === e1.n_valid ? `每个控制器 ${e1.n_valid} 次测试` : `${e0.n_valid} / ${e1.n_valid} 次测试`;
    rows.push(resultRow(M, ef, '跟踪误差', e0.mean_rmse_rad, e1.mean_rmse_rad, v => fmt.deg(v), -1,
      `控制器评测：目标环境 · ${SPLIT[e1.split] || e1.split || '划分未登记'} · ${n}${sd[0] && sd[1] ? `；回合间标准差：校准前 ${sd[0]}，校准后 ${sd[1]}` : ''}`));
    const note = lagNote(e0, M.task);
    rows.push(resultRow(M, ef, '通过数', fmt.frac(e0.n_success, e0.n_valid), fmt.frac(e1.n_success, e1.n_valid), v => v, null,
      note ? `校准前控制器的${note}` : ''));
  }
  const mech = mechanism(M, en, ef, e0, e1);
  const ev = e1 || e0;
  const live = isLive(M.run);
  const ctrlMissing = (en || ef) && !(e0 && e1);
  return html`
    <p class="pl-d-lede">${M.cfg.lede}</p>
    ${rows.length ? html`<h3 class="pl-d-h">这次运行的结果<span class="pl-d-hnote">校准前 → 校准后</span></h3><ul class="pl-res">${rows}</ul>
      ${ctrlMissing ? html`<p class="pl-d-note">${icon('clock')}<span>${live ? '校准前、后的控制器评测还在进行，结果出来后显示在这里。' : '这次运行没有完成校准前、后的控制器评测。'}</span></p>` : ''}
      ${mech ? html`<p class="pl-d-mech"><span class="dim">机理：</span>${mech}</p>` : ''}
      <div class="pl-d-badges">${ev ? evBadges(ev.evidence_kind, ev.fixture_lineage) : evBadges(M.run.evidence_kind, false, {live})}${M.task ? protocol(M.task.status) : ''}</div>`
      : emptyState('这次运行还没有可比较的结果', isLive(M.run) ? '运行仍在进行：留出探测检验或校准前后的评测尚未完成。' : '这次运行没有留出探测检验或校准前后的评测结果。', 'wait')}`;
}

function summaryA(M) {
  const steps = M.items.filter(i => i.kind === 'step');
  const stubs = steps.filter(isStub);
  const rows = [];
  const evNodes = steps.filter(i => M.evalOf(i.id)).sort((a, b) => (M.evalOf(b.id).n_valid || 0) - (M.evalOf(a.id).n_valid || 0));
  evNodes.forEach(i => {
    const e = M.evalOf(i.id);
    const where = [DOMAIN[e.domain] || '', SPLIT[e.split] || ''].filter(Boolean).join(' · ');
    rows.push(html`<li><div class="pl-res-top"><a class="pl-res-name" href="#pipeline/${M.line}/${encodeURIComponent(i.id)}">${nameOf(i)}</a>
      <span class="pl-res-vals"><span class="v">通过 ${fmt.frac(e.n_success, e.n_valid)}</span></span></div>
      <div class="pl-res-sub"><span>跟踪误差 ${fmt.deg(e.mean_rmse_rad)}，响应滞后 ${fmt.ms(e.mean_lag_ms)}${where ? `；${where}` : ''}</span></div></li>`);
  });
  const rp = steps.find(i => isNum((i.metrics || {})['reference.replay_rmse_rad']));
  if (rp) rows.push(resultRow(M, rp, metricInfo('reference.replay_rmse_rad').label, null, rp.metrics['reference.replay_rmse_rad'], v => fmt.deg(v), null, '参考动作直接回放与参考之差'));
  const reg = steps.find(i => (i.metrics || {})['skill.registered'] !== undefined);
  if (reg) rows.push(html`<li><div class="pl-res-top"><a class="pl-res-name" href="#pipeline/${M.line}/${encodeURIComponent(reg.id)}">${nameOf(reg)}</a>
    <span class="pl-res-vals"><span class="v">${reg.metrics['skill.registered'] ? '已写入技能库' : '未写入'}</span></span></div>
    <div class="pl-res-sub"><span>${stubs.length ? '占位链路产物，未经验证' : '依据草案评测标准，未经独立验收'}</span></div></li>`);
  const ev = evNodes.length ? M.evalOf(evNodes[0].id) : null;
  return html`
    <p class="pl-d-lede">${M.cfg.lede}${stubs.length ? `这次运行的 ${steps.length} 步中有 ${stubs.length} 步使用占位实现或合成数据，结果只说明软件链路已打通，不作为研究结论。` : ''}</p>
    ${rows.length ? html`<h3 class="pl-d-h">${stubs.length ? '链路自检结果' : '这次运行的结果'}</h3>
      ${stubs.length ? html`<p class="pl-d-caveat">${icon('alert')}<span>链路含占位实现与合成数据：下面的数字只说明链路能跑通，不是研究结果。</span></p>` : ''}
      <ul class="pl-res${stubs.length ? ' is-quiet' : ''}">${rows}</ul>
      <div class="pl-d-badges">${ev ? evBadges(ev.evidence_kind, ev.fixture_lineage) : ''}${M.task ? protocol(M.task.status) : ''}</div>`
      : emptyState('这次运行还没有评测结果', isLive(M.run) ? '运行仍在进行，评测步骤尚未完成。' : '评测步骤没有结果。', 'wait')}`;
}

function summaryHTML(M) {
  return html`<header class="pl-d-head"><p class="pl-d-stage">${M.cfg.label}</p>
      <h2 class="pl-d-title" id="plSumTitle" tabindex="-1">这次运行做了什么</h2></header>
    <div class="pl-d-body pl-d-summary">${M.line === 'B' ? summaryB(M) : summaryA(M)}</div>
    <p class="pl-d-hint">${icon('info')}<span>点击流程图中的任一步骤，查看它做什么、用什么方法、做到哪、结果如何。</span></p>`;
}

function evalBlock(M, it) {
  const ev = M.evalOf(it.id);
  if (!ev) return '';
  const task = M.task && M.task.task_id === ev.task_id ? M.task : (M.D.tasks || []).find(t => t.task_id === ev.task_id);
  const th = (task && task.thresholds) || [];
  const note = lagNote(ev, task);
  // 校准前 / 后两条评测是否同设置（同任务、同划分、同目标）
  const twin = it.id === 'eval_fit' ? M.byId.get('eval_nominal') : it.id === 'eval_nominal' ? M.byId.get('eval_fit') : null;
  const same = twin && ['task', 'split', 'target', 'domain'].every(k => ((twin.config || {})[k] ?? null) === ((it.config || {})[k] ?? null));
  return html`<div class="pl-d-eval">
    <div class="pl-d-badges">${evBadges(ev.evidence_kind, ev.fixture_lineage)}${task ? protocol(task.status) : ''}</div>
    ${th.length ? html`<p class="pl-d-rule"><span class="dim">判定规则${task.status === 'frozen' ? '' : '（草案）'}，按单个回合判定：</span>${th.map(thresholdText).join('；')}</p>` : ''}
    ${note ? html`<p class="pl-d-note">${icon('info')}<span>${note}</span></p>` : ''}
    ${same ? html`<p class="pl-d-note">${icon('info')}<span>与${stepLink(M, twin)}使用相同的任务、划分和目标环境，可以直接对比。</span></p>` : ''}
  </div>`;
}

/** 校准步骤的方法要点：拟合对象（参数个数与约束）与拟合数据（段数与来源） */
function fitFacts(it, M) {
  if (!/^builtin\.sysid\.(active_)?fit$/.test(it.algorithm_id || '')) return '';
  const fitted = M.fitVersion && ((M.fitVersion.fit_summary || {}).fitted || M.fitVersion.fitted);
  const nFit = fitted ? Object.keys(fitted).length : M.paramSpecs.filter(p => p.fit_default).length;
  const ups = upstreamProbes(it, M);
  const out = [];
  if (nFit) out.push(html`<dt>拟合对象</dt><dd>${nFit} 个模型参数，各自限定在登记的参数范围内</dd>`);
  if (ups.length) out.push(html`<dt>拟合数据</dt><dd>目标环境的 ${ups.reduce((s, u) => s + u.metrics['cost.hidden_probes'], 0)} 段探测<span class="pl-io-from">来自 ${ups.map(u => stepLink(M, u))}</span></dd>`);
  return out;
}

/** 校准步骤的结果：每个参数的校准前取值 → 校准后取值（± 拟合给出的标准差），默认收起 */
function fitParams(it, M) {
  const v = M.fitVersion;
  if (!v || !produces(it, 'TwinSpec')) return '';
  const fitted = (v.fit_summary || {}).fitted || v.fitted || {};
  const sd = (v.fit_summary || {}).std || {};
  const base = (M.parentV && M.parentV.params) || {};
  const specs = M.paramSpecs;
  const names = [...specs.map(p => p.name).filter(n => n in fitted), ...Object.keys(fitted).filter(n => !specs.some(p => p.name === n))];
  if (!names.length) return '';
  // 时延按 ms 显示；校准值保留 3 位有效数字、标准差 2 位；单位每行只写一次
  const val = (x, unit, p = 3) => (!isNum(x) ? '—' : fmt.sig(unit === 's' ? x * 1000 : x, p));
  const unitOf = u => (u === 's' ? ' ms' : u && u !== '-' ? ` ${u}` : '');
  return html`<section class="pl-d-sec"><h3 class="pl-d-h">拟合结果</h3>
    <details class="pl-d-more" data-k="fit-params"><summary>${names.length} 个参数的校准前、后取值</summary>
      <ul class="pl-params">${names.map(n => {
        const s = specs.find(p => p.name === n) || {};
        return html`<li><span class="pl-pa-name">${s.description || n}</span>
          <span class="pl-pa-vals num"><span class="sr-only">校准前</span>${val(base[n], s.unit)}<span class="pl-m-arrow" aria-hidden="true"> → </span><span class="sr-only">校准后</span><b>${val(fitted[n], s.unit)}</b>${isNum(sd[n]) ? ` ± ${val(sd[n], s.unit, 2)}` : ''}${unitOf(s.unit)}</span></li>`;
      })}</ul>
      <p class="pl-d-note">校准前取自${M.parentV && M.parentV.is_head ? `模型主版本${isNum(M.headV) ? ` v${M.headV}` : ''}` : '拟合所用的模型版本'}；± 后为拟合给出的标准差。</p>
    </details></section>`;
}

function detailHTML(M, it) {
  if (it.kind === 'plan') return planDetail(M, it);
  const op = OP_DESC[it.algorithm_id] || {}, what = STEP_DESC[it.id] || '';
  // 同一算法在这个位置另有叫法时（如“校准后控制器评测”用的是“多种子评测”），补一句算法本身做什么
  const algoName = what && op.what && OP_NAME[it.algorithm_id] !== STEP_NAME[it.id] ? OP_NAME[it.algorithm_id] : '';
  const st = nodeStatus(it);
  const stage = M.cfg.stages[it.col];
  const ups = (it.deps || []).map(d => M.byId.get(d)).filter(Boolean);
  const downs = M.downs(it.id);
  const outs = outputsOf(it);
  const reg = M.algo(it.op) || {};
  const pend = (Array.isArray(it.pending) ? it.pending : reg.pending || []).filter(p => !['resolved', 'closed'].includes(p.status));
  const mrows = metricRows(it, M);
  const spread = mrows.some(([, v]) => / ± /.test(String(v)));
  const cfgRows = configRows(it, M);
  const limits = (it.known_limits || reg.known_limits || []).map(x => plainText(x)).filter(Boolean);
  const method = plainText(it.changelog || reg.changelog || '');
  const ins = inputsOf(it, M);
  const err = it.error ? (typeof it.error === 'string' ? it.error : it.error.message || it.error.category || '') : '';
  const done = DONE.has(it.state);
  const es = (M.evalOf(it.id) || {}).episode_stats;
  const n = es ? (Object.values(es)[0] || {}).n : null;
  const dur = !it.started_at ? '尚未执行'
    : it.state === 'cache_hit' ? html`复用已有结果，这次没有重新计算${it.reused_from ? html` · ${trace(`#dev/runs/${encodeURIComponent(it.reused_from)}`, '查看原运行')}` : ''}`
    : html`${fmt.dur(it.started_at, it.ended_at)}${it.state === 'running' ? '（进行中）' : ''}<span class="dim"> · ${fmt.date(it.started_at)} 开始</span>`;
  return html`<header class="pl-d-head">
      <p class="pl-d-stage">第 ${it.col + 1} 阶段 · ${stage ? stage.title : ''}</p>
      <h2 class="pl-d-title" id="plDetailTitle" tabindex="-1">${nameOf(it)}</h2>
      <div class="pl-d-badges">${chip(st.kind, st.text, st.help || '')}${reusedStub(it, st) ? chip('neutral', NODE_STATE.cache_hit) : ''}</div>
    </header>
    <div class="pl-d-body">
      <section class="pl-d-sec"><h3 class="pl-d-h">这一步做什么</h3><p>${what || op.what || '登记中没有这一步的说明。'}</p>
        ${algoName ? html`<p class="pl-d-algo">所用算法（${algoName}）：${op.what}</p>` : ''}</section>
      <section class="pl-d-sec"><h3 class="pl-d-h">输入 → 输出</h3>
        <dl class="pl-kv">
          <dt>输入</dt><dd>${ins ? (ins.labels.length ? ins.labels.join('、') : '无') : (op.in || '—')}${ups.length
            ? html`<span class="pl-io-from">来自 ${ups.map(u => stepLink(M, u))}</span>` : html`<span class="pl-io-from dim">不依赖这次运行的其他步骤</span>`}${ins && ins.optional.length
            ? html`<span class="pl-io-opt">可选输入（这次没有接）：${ins.optional.join('、')}</span>` : ''}</dd>
          <dt>输出</dt><dd>${outs.length ? outs.join('、') : '—'}</dd>
          <dt>交给</dt><dd>${downs.length ? html`<span class="pl-io-from">${downs.map(d => stepLink(M, d, d.kind === 'plan' ? '（尚未接入）' : ''))}</span>` : html`<span class="dim">这次运行中没有后续步骤使用它的输出</span>`}</dd>
        </dl></section>
      <section class="pl-d-sec"><h3 class="pl-d-h">算法</h3>
        <dl class="pl-kv">
          <dt>方法</dt><dd>${method ? html`${method}${/\bTRF\b/.test(method) ? tip(TRF_HELP, 'TRF 的说明') : ''}`
            : html`<span class="dim">登记中没有方法说明</span> ${trace('#dev/registry', '查看算法登记')}`}</dd>
          ${fitFacts(it, M)}
          <dt>实现</dt><dd>${IMPL[it.namespace] || it.namespace}${it.version ? html`<span class="dim">（登记版本 v${it.version}）</span>` : ''}</dd>
          ${codeText(it) ? html`<dt>代码版本${tip(CODE_HELP, '代码版本的说明')}</dt><dd>${codeText(it)}</dd>` : ''}
          <dt>已知局限</dt><dd>${limits.length ? html`<ul class="pl-list">${limits.map(x => html`<li>${x}</li>`)}</ul>` : html`<span class="dim">未登记</span>`}</dd>
          <dt>负责团队</dt><dd>${teamText(it.owner || reg.owner)}</dd>
          ${pend.length ? html`<dt>待确认</dt><dd><ul class="pl-list">${pend.map(p => html`<li>${pendingText(p)}</li>`)}</ul></dd>` : ''}
        </dl></section>
      <section class="pl-d-sec"><h3 class="pl-d-h">这一步的指标</h3>
        ${mrows.length ? html`<dl class="pl-kv pl-metrics">${mrows.map(([k, v, help]) => html`<dt>${k}${help ? tip(help, `${k}的说明`) : ''}</dt><dd class="num">${v}</dd>`)}</dl>
            ${spread ? html`<p class="pl-d-note">± 后为${isNum(n) ? ` ${n} 个` : ''}回合之间的标准差。</p>` : ''}${evalBlock(M, it)}`
          : html`<p class="dim">${done ? `这一步不产生数值指标${outs.length ? `，产出是${outs.slice(0, 2).join('、')}` : ''}。` : '尚未执行，还没有指标。'}</p>`}</section>
      ${fitParams(it, M)}
      ${cfgRows.length ? html`<section class="pl-d-sec"><h3 class="pl-d-h">关键配置</h3><dl class="pl-kv">${cfgRows.map(([k, v]) => html`<dt>${k}</dt><dd>${v}</dd>`)}</dl></section>` : ''}
      <section class="pl-d-sec"><h3 class="pl-d-h">耗时</h3><p>${dur}</p></section>
      ${err ? html`<section class="pl-d-sec"><h3 class="pl-d-h">失败信息</h3><p class="pl-d-err">${err}</p></section>` : ''}
    </div>
    ${detailFoot(M)}`;
}

function planDetail(M, it) {
  const ups = (it.deps || []).map(d => M.byId.get(d)).filter(Boolean);
  return html`<header class="pl-d-head">
      <p class="pl-d-stage">尚未接入 · 不是这次运行的步骤</p>
      <h2 class="pl-d-title" id="plDetailTitle" tabindex="-1">${it.name}</h2>
      <div class="pl-d-badges">${chip(it.status.kind, it.status.full || it.status.text)}</div>
    </header>
    <div class="pl-d-body">
      <section class="pl-d-sec"><h3 class="pl-d-h">这一步做什么</h3><p>${it.what}</p>
        ${ups.length ? html`<p class="pl-io-from">计划接在 ${ups.map(u => stepLink(M, u))} 之后</p>` : ''}</section>
      <section class="pl-d-sec"><h3 class="pl-d-h">${it.whyTitle || '为什么还没做'}</h3><p>${it.why}</p></section>
      ${it.rows.length ? html`<section class="pl-d-sec"><h3 class="pl-d-h">登记信息</h3><dl class="pl-kv">${it.rows.map(([k, v]) => html`<dt>${k}</dt><dd>${v}</dd>`)}</dl></section>` : ''}
    </div>
    ${detailFoot(M, false)}`;
}

function detailFoot(M, withTrace = true) {
  return html`<footer class="pl-d-foot">
    ${withTrace ? trace(`#dev/runs/${encodeURIComponent(M.run.run_id)}`, '在开发者工具中查看原始记录') : ''}
    <a class="textlink" href="#pipeline/${M.line}">回到这次运行的结果</a>
    <button type="button" class="btn ghost pl-back" data-act="back">${icon('back')}回到流程图</button>
  </footer>`;
}

/* ---------------------------------------------------------------- 渲染：两条管线怎么衔接 */
function bridgeHTML(D) {
  const pv = D.pv || {};
  const A = (pv.A || {}).run, B = (pv.B || {}).run;
  let body;
  if (!D.twins) body = errorBox(D.twinsErr || new Error('模型版本读取失败'), '模型版本读取失败');
  else {
    const tpl = (B && B.template) || (A && A.template);
    const tw = D.twins.find(t => t.template === tpl) || D.twins[0];
    if (!tw) body = emptyState('尚无模型版本记录', '实验库里还没有登记的仿真模型。');
    else body = bridgeBody(tw, A, B, D);
  }
  return html`<section class="sec" aria-labelledby="plBridgeTitle">
    <div class="sec-head"><h2 id="plBridgeTitle">两条管线怎么衔接</h2><p class="sec-note">B 线负责把仿真模型校准得更像目标环境${S.line === 'A' ? '（参数保密的仿真，代替尚未到位的真机，不是真机）' : ''}；A 线在开发仿真上训练和执行技能。</p></div>
    <div class="panel pad pl-bridge">${body}</div></section>`;
}

function bridgeBody(tw, A, B, D) {
  const vs = tw.versions || [];
  const head = vs.find(v => v.is_head) || null;
  const headV = tw.head && tw.head.version;
  const hv = isNum(headV) ? `v${headV}` : '—';
  const cands = vs.filter(v => v.origin === 'fit' && !v.is_head);
  const promoted = !!(head && head.origin === 'fit');
  const nominal = !!(head && head.origin === 'nominal');
  const fromExp = cands.filter(v => v.experiment_id), fromRuns = cands.filter(v => !v.experiment_id);
  const nExp = new Set(fromExp.map(v => v.experiment_id)).size;
  const bCand = B && vs.find(v => v.run_id === B.run_id && v.origin === 'fit');
  const aOnHead = !!(A && head && (head.downstream || []).some(d => d.run_id === A.run_id));
  const hold = (((D.pv || {}).B || {}).nodes || []).find(n => isNum((n.metrics || {})['model.holdout_improvement']));
  const impr = hold ? hold.metrics['model.holdout_improvement'] : null;
  // “每次完整运行都校准出一个候选”只在计数核对一致时才这样写：已完成的同样设置完整运行（与运行背景条同一分组，见 runGroup）
  // 与无实验归属的候选按运行一一对上
  const scope = B && D.runs ? runScope(D, 'B') : null;
  const done = scope ? D.runs.filter(r => r.status === 'succeeded' && runGroup(r, scope) === 'same') : null;
  const candRuns = new Set(fromRuns.map(v => v.run_id));
  const each = !!(done && done.length && done.length === fromRuns.length && done.every(r => candRuns.has(r.run_id)));
  const rule = plainText(String((cands.find(v => v.notes && /晋升/.test(v.notes)) || {}).notes || '').split('；').filter(s => /晋升/.test(s)).join('；'));
  const headNote = head && head.notes ? plainText(head.notes) : '';
  const text = [
    each ? `B 线每次完整运行都会用目标环境的测量数据得到一个校准候选（已完成 ${done.length} 次完整运行，产出 ${fromRuns.length} 个）`
      : `B 线的完整运行共产出 ${fromRuns.length} 个校准候选`,
    nExp ? `；另有 ${nExp} 个科研实验的分组运行产出 ${fromExp.length} 个。` : '。',
    promoted ? `${tw.template} 的主版本 ${hv} 来自一次拟合校准；另有 ${cands.length} 个校准候选未晋升。`
      : `目前 ${tw.template} 共有 ${cands.length} 个校准候选，都没有晋升为主版本${bCand && !bCand.is_head
        ? `，包括本页这次 B 线运行的候选${isNum(impr) ? `（留出探测上的模型预测误差降低 ${fmt.pct(impr)}）` : ''}` : ''}；主版本仍是 ${hv}${nominal ? '（名义参数，未经校准）' : ''}。`,
    `A 线在开发仿真上训练和执行${aOnHead ? `，最近一次完整运行用的就是主版本 ${hv}` : ''}。`,
    promoted ? '' : `所以 B 线校准出的模型还没有被 A 线使用${rule ? `；按模型登记规则，${rule}` : ''}。`,
  ].join('');
  return html`
    <ol class="pl-br-flow" aria-label="模型在两条管线之间的流向">
      <li class="pl-br-box"><b>B 线 · 校准模型</b><small>${each ? '每次完整运行产出一个校准候选' : '完整运行产出校准候选'}</small></li>
      <li class="pl-br-link ${promoted ? '' : 'is-cut'}"><span class="pl-br-line" aria-hidden="true"></span><span>${promoted ? '已晋升' : `${cands.length} 个候选 · 均未晋升`}</span></li>
      <li class="pl-br-box is-head" title="${headNote}"><b>模型主版本 ${hv}</b><small>${nominal ? '名义参数，未经校准' : promoted ? '拟合校准' : ''}</small></li>
      <li class="pl-br-link"><span class="pl-br-line" aria-hidden="true"></span><span>${aOnHead ? 'A 线最近一次运行用的是它' : '开发仿真使用主版本'}</span></li>
      <li class="pl-br-box"><b>A 线 · 训练与执行</b><small>开发仿真</small></li>
    </ol>
    <p class="pl-br-text">${text}</p>`;
}

/* ---------------------------------------------------------------- 连线：布局后按元素位置计算（窗口缩放时重算） */
const CARD_MIN = 112, COL_GAP = 28;
/** 面板放得下所有阶段列时用“左 → 右”分列图，否则按阶段竖排（窄屏、平板上的 B 线 8 列） */
function applyMode() {
  const panel = S.root && S.root.querySelector('.pl-flow-panel');
  if (!panel || !S.M) return false;
  const n = S.M.cfg.stages.length;
  const graph = panel.clientWidth - 28 >= n * CARD_MIN + (n - 1) * COL_GAP + 8;
  panel.classList.toggle('is-graph', graph);
  return graph;
}
function layoutEdges() {
  S.raf = 0;
  const flow = S.root && S.root.querySelector('.pl-flow');
  const svg = flow && flow.querySelector('.pl-edges');
  if (!svg || !S.M) return;
  if (!applyMode() || getComputedStyle(svg).display === 'none') { svg.innerHTML = ''; return; }
  const base = flow.getBoundingClientRect();
  const W = flow.offsetWidth, H = flow.offsetHeight;
  svg.setAttribute('width', W); svg.setAttribute('height', H); svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
  const box = el => {
    const r = el.getBoundingClientRect();
    const b = {l: r.left - base.left, r: r.right - base.left, t: r.top - base.top, b: r.bottom - base.top};
    b.cx = (b.l + b.r) / 2; b.cy = (b.t + b.b) / 2;
    return b;
  };
  const cols = [];
  flow.querySelectorAll('.pl-col-head').forEach(h => { cols[+h.dataset.c] = box(h); });
  const cards = new Map();
  flow.querySelectorAll('.pl-node').forEach(el => cards.set(el.dataset.id, {...box(el), col: +el.dataset.c, row: +el.dataset.r}));
  if (!cards.size) { svg.innerHTML = ''; return; }
  const rows = [];
  cards.forEach(c => { const r = rows[c.row] || (rows[c.row] = {t: Infinity, b: -Infinity}); r.t = Math.min(r.t, c.t); r.b = Math.max(r.b, c.b); });
  rows.forEach(r => { r.cy = (r.t + r.b) / 2; });
  const R = rows.filter(Boolean);
  const headB = Math.max(...cols.filter(Boolean).map(c => c.b));
  const byCol = new Map();
  cards.forEach(c => { if (!byCol.has(c.col)) byCol.set(c.col, []); byCol.get(c.col).push(c); });
  const M = 7; // 线与卡片的最小间距
  const free = (c, y) => (byCol.get(c) || []).every(k => y < k.t - M || y > k.b + M);
  const areaTop = headB + 3, areaBot = H - 3;
  /** 某列中可走线的空档：窄缝（两张卡之间）只走中线并加罚分；宽空档优先对齐行中线，其次离卡片留出余量 */
  const pick = (c, yPrev, yEnd) => {
    if (free(c, yPrev)) return yPrev;
    const ks = (byCol.get(c) || []).slice().sort((p, q) => p.t - q.t);
    const iv = [];
    let a = areaTop;
    ks.forEach(k => { if (k.t - M > a) iv.push([a, k.t - M]); a = Math.max(a, k.b + M); });
    if (areaBot > a) iv.push([a, areaBot]);
    let best = yPrev, bc = Infinity;
    const consider = (y, pen) => { const cost = Math.abs(y - yPrev) + Math.abs(y - yEnd) + pen; if (cost < bc) { bc = cost; best = y; } };
    iv.forEach(([lo, hi]) => {
      if (hi - lo < 60) { consider((lo + hi) / 2, 40); return; }
      R.forEach(r => { if (r.cy >= lo + 18 && r.cy <= hi - 18) consider(r.cy, 0); });
      consider(Math.min(hi - 18, Math.max(lo + 18, yPrev)), 1);
      consider(Math.min(hi - 18, Math.max(lo + 18, yEnd)), 1);
    });
    return best;
  };
  const used = new Map(); // 列 → 已占用的通道 y
  const claim = (c, y) => {
    const u = used.get(c) || [];
    let out = y;
    for (const off of [0, 5, -5, 10, -10, 15, -15]) {
      const t = y + off;
      if (free(c, t) && u.every(v => Math.abs(v - t) >= 4)) { out = t; break; }
    }
    u.push(out); used.set(c, u);
    return out;
  };
  const bend = (x1, y1, x2, y2) => (Math.abs(y1 - y2) < 0.5 ? ` L${x2.toFixed(1)},${y2.toFixed(1)}`
    : ` C${((x1 + x2) / 2).toFixed(1)},${y1.toFixed(1)} ${((x1 + x2) / 2).toFixed(1)},${y2.toFixed(1)} ${x2.toFixed(1)},${y2.toFixed(1)}`);
  const paths = [];
  S.M.edges.forEach(e => {
    const U = cards.get(e.u), V = cards.get(e.v);
    if (!U || !V) return;
    let d;
    if (U.col < V.col) {
      let x = U.r, y = U.cy;
      d = `M${x.toFixed(1)},${y.toFixed(1)}`;
      for (let c = U.col + 1; c < V.col; c++) {
        const col = cols[c];
        if (!col) continue;
        const yc = claim(c, pick(c, y, V.cy));
        d += bend(x, y, col.l, yc) + ` L${col.r.toFixed(1)},${yc.toFixed(1)}`;
        x = col.r; y = yc;
      }
      d += bend(x, y, V.l - 1.5, V.cy);
    } else if (U.col === V.col) {
      const between = (byCol.get(U.col) || []).some(k => k !== U && k !== V && k.t > Math.min(U.b, V.b) && k.b < Math.max(U.t, V.t));
      if (!between && V.t > U.b) d = `M${U.cx.toFixed(1)},${U.b.toFixed(1)} L${U.cx.toFixed(1)},${(V.t - 1.5).toFixed(1)}`;
      else if (!between && U.t > V.b) d = `M${U.cx.toFixed(1)},${U.t.toFixed(1)} L${U.cx.toFixed(1)},${(V.b + 1.5).toFixed(1)}`;
      else { const xg = U.l - 12; d = `M${U.l.toFixed(1)},${U.cy.toFixed(1)} C${xg},${U.cy.toFixed(1)} ${xg},${V.cy.toFixed(1)} ${(V.l - 1.5).toFixed(1)},${V.cy.toFixed(1)}`; }
    } else {
      d = `M${U.r.toFixed(1)},${U.cy.toFixed(1)} C${(U.r + 40).toFixed(1)},${U.cy.toFixed(1)} ${(V.l - 40).toFixed(1)},${V.cy.toFixed(1)} ${(V.l - 1.5).toFixed(1)},${V.cy.toFixed(1)}`;
    }
    paths.push({d, e});
  });
  const mk = (id, cls) => html`<marker id="${id}" class="${cls}" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="8" markerHeight="8" markerUnits="userSpaceOnUse" orient="auto"><path d="M0.5,0.8 L7.5,4 L0.5,7.2 z"/></marker>`;
  setHTML(svg, html`<defs>${mk('plArrow', 'pl-mk')}${mk('plArrowOn', 'pl-mk is-on')}${mk('plArrowPlan', 'pl-mk is-plan')}</defs>
    ${paths.map(p => html`<path class="pl-edge${p.e.plan ? ' is-plan' : ''}" d="${p.d}" data-u="${p.e.u}" data-v="${p.e.v}"/>`)}`);
  markEdges();
}
function markEdges() {
  const svg = S.root && S.root.querySelector('.pl-edges');
  if (!svg) return;
  const sel = S.step;
  svg.classList.toggle('has-sel', !!sel);
  const on = [], off = [];
  svg.querySelectorAll('.pl-edge').forEach(p => {
    const hit = !!sel && (p.dataset.u === sel || p.dataset.v === sel);
    p.classList.toggle('is-on', hit);
    (hit ? on : off).push(p);
  });
  on.forEach(p => svg.appendChild(p)); // 高亮的线画在最上层
}
function scheduleEdges() { if (!S.raf) S.raf = requestAnimationFrame(layoutEdges); }

/* ---------------------------------------------------------------- 页面 */
function shell() {
  return html`<div class="pl-page">${pageHead('研发管线', '两条研发管线实际执行的步骤：每一步用什么方法、做到哪、结果如何。图中是每条管线最近一次完整运行。')}
    <nav class="seg-ctl pl-switch" aria-label="选择研发管线">
      ${['B', 'A'].map(L => html`<a href="#pipeline/${L}" data-line="${L}" ${S.line === L ? raw('aria-current="page"') : ''}>${LINES[L].label}</a>`)}
    </nav>
    <div id="plBody"></div></div>`;
}

/** 宽屏：详情在流程图右侧（未选步骤时放结果摘要）；较窄：结果摘要放在流程图上方（首屏先看到结论），详情放在流程图下方 */
const isWide = () => !!S.M && window.matchMedia(S.M.cfg.stages.length > 6 ? WIDE_Q.n8 : WIDE_Q.n6).matches;

function bodyHTML() {
  const M = S.M, D = S.D;
  if (!M.run) {
    return html`<div class="panel">${emptyState(`${M.line} 线还没有可作代表的完整运行`,
      `${isNum(M.runs) && M.runs ? `这条管线共有 ${M.runs} 次运行记录，但都是实验分组或辅助运行。` : '实验库里还没有这条管线的运行。'}提交一次完整运行后，这里会显示每一步的方法、状态和结果。`, 'wait')}</div>
      ${bridgeHTML(D)}`;
  }
  const nCls = M.cfg.stages.length > 6 ? 'pl-n8' : 'pl-n6';
  return html`${runBar(M)}
    <section class="panel pl-top" id="plTop" aria-labelledby="plSumTitle" hidden></section>
    <div class="pl-layout ${nCls}">
      ${flowHTML(M)}
      <aside class="panel pl-side" id="plDetail" hidden></aside>
    </div>
    ${bridgeHTML(D)}`;
}

/** 摘要与详情放到当前宽度对应的位置（同一时刻只渲染一份摘要，标题 id 不重复） */
function renderSide() {
  const M = S.M, root = S.root;
  const top = root.querySelector('#plTop'), side = root.querySelector('#plDetail');
  if (!top || !side) return;
  const wide = isWide();
  S.wide = wide;
  const it = S.step && M.byId.get(S.step);
  setHTML(top, wide ? '' : summaryHTML(M));
  top.hidden = wide;
  setHTML(side, it ? detailHTML(M, it) : wide ? summaryHTML(M) : '');
  side.hidden = !it && !wide;
  side.setAttribute('aria-labelledby', it ? 'plDetailTitle' : 'plSumTitle');
}

function renderBody() {
  S.M = buildModel(S.line, S.D);
  if (S.step && !S.M.byId.has(S.step)) S.step = null;
  S.root.querySelectorAll('.pl-switch a').forEach(a => { if (a.dataset.line === S.line) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current'); });
  const body = S.root.querySelector('#plBody');
  setHTML(body, bodyHTML());
  if (S.M.run) renderSide();
  if (S.ro) S.ro.disconnect();
  const panel = body.querySelector('.pl-flow-panel'), flow = body.querySelector('.pl-flow');
  if (panel && 'ResizeObserver' in window) { S.ro = new ResizeObserver(scheduleEdges); S.ro.observe(panel); S.ro.observe(flow); }
  layoutEdges();
}

/** 选中步骤后把焦点移到详情标题（回到结果时移到摘要标题）。较窄布局把标题滚到视口上方；
    宽屏详情在右侧随页面吸顶，标题在视口上方时尽量带回视口，但不把刚点的卡片挤出视口 */
function focusTitle() {
  const h = S.root.querySelector(S.step ? '#plDetailTitle' : '#plSumTitle');
  if (!h) return;
  h.focus({preventScroll: true});
  if (!S.wide) { h.scrollIntoView({block: 'start'}); return; }
  const bar = document.querySelector('header.top');
  const minTop = (bar ? bar.getBoundingClientRect().bottom : 0) + 12;
  const t = h.getBoundingClientRect().top;
  if (t >= minTop) return;
  let dy = minTop - t;
  const card = S.step && [...S.root.querySelectorAll('.pl-node')].find(a => a.dataset.id === S.step);
  if (card) dy = Math.min(dy, Math.max(0, window.innerHeight - 12 - card.getBoundingClientRect().bottom));
  if (dy > 0) window.scrollBy(0, -dy);
}

function select(step, {focus = false} = {}) {
  S.step = step && S.M && S.M.byId.has(step) ? step : null;
  S.root.querySelectorAll('.pl-node').forEach(a => { if (a.dataset.id === S.step) a.setAttribute('aria-current', 'true'); else a.removeAttribute('aria-current'); });
  markEdges();
  if (S.M && S.M.run) renderSide();
  scheduleEdges();
  if (focus) focusTitle();
}

function onClick(e) {
  const b = e.target.closest && e.target.closest('[data-act="back"]');
  if (!b || !S.root.contains(b)) return;
  const card = S.step && [...S.root.querySelectorAll('.pl-node')].find(a => a.dataset.id === S.step);
  const target = card || S.root.querySelector('.pl-flow-panel');
  if (target) { target.scrollIntoView({block: 'center'}); if (card) card.focus({preventScroll: true}); }
}
function onResize() {
  scheduleEdges();
  if (S.M && S.M.run && S.wide !== null && isWide() !== S.wide) renderSide();   // 跨过断点：摘要换位置
}

/** 记下焦点所在元素的“身份”，重绘后据此找回 */
function focusKey(el) {
  if (!el || !S.root.contains(el) || el === S.root) return null;
  if (el.id) return ['id', el.id];
  const d = el.closest('[data-id]');
  if (d) return ['data-id', d.dataset.id];
  if (el.tagName === 'SUMMARY' && el.parentElement && el.parentElement.dataset.k) return ['summary', el.parentElement.dataset.k];
  for (const a of ['href', 'data-act', 'aria-label']) if (el.getAttribute(a)) return [a, el.getAttribute(a)];
  return null;
}
function findKey(k) {
  if (!k) return null;
  const [a, v] = k;
  if (a === 'id') return S.root.querySelector('#' + CSS.escape(v));
  if (a === 'summary') return [...S.root.querySelectorAll('details[data-k]')].find(d => d.dataset.k === v)?.querySelector('summary') || null;
  return [...S.root.querySelectorAll(`[${a}]`)].find(x => x.getAttribute(a) === v) || null;
}

/** 实时刷新：probe 时只取 pipeline-view 看代表运行有没有换（新的完整运行）或状态变了，没变就什么都不做；
    需要重绘时先比较数据签名，签名不变不重绘；重绘后恢复选中、焦点、展开的折叠与滚动位置 */
async function refresh({probe = false} = {}) {
  if (!S.alive || !S.D) return;
  const seq = ++S.seq;
  if (probe) {
    let pv;
    try { pv = await api.get('pipeline-view'); } catch { return; }
    if (!S.alive || seq !== S.seq) return;
    if (repSig(pv) === repSig(S.D.pv)) return;
  }
  let D;
  try { D = await load(); } catch { return; } // 暂时连不上：保留当前画面，等下一批事件
  if (!S.alive || seq !== S.seq) return;
  const sig = sigOf(D);
  if (sig === S.sig) return;
  const key = focusKey(document.activeElement);
  const open = [...S.root.querySelectorAll('details[data-k]')].filter(d => d.open).map(d => d.dataset.k);
  const sc = S.root.querySelector('.pl-flow-scroll');
  const sx = sc ? sc.scrollLeft : 0, x = window.scrollX, y = window.scrollY;
  S.D = D; S.sig = sig;
  renderBody();
  S.root.querySelectorAll('details[data-k]').forEach(d => { if (open.includes(d.dataset.k)) d.open = true; });
  const sc2 = S.root.querySelector('.pl-flow-scroll');
  if (sc2) sc2.scrollLeft = sx;
  window.scrollTo(x, y);
  const el = findKey(key);
  if (el) el.focus({preventScroll: true});
}

async function render(root, parts) {
  S.root = root; S.alive = true;
  const p = parse(parts);
  S.line = p.line; S.step = p.step;
  const seq = ++S.seq;
  let D;
  try { D = await load(); } catch (e) {
    if (seq !== S.seq) return;
    setHTML(root, html`${pageHead('研发管线', '两条研发管线实际执行的步骤：每一步用什么方法、做到哪、结果如何。')}${errorBox(e, '研发管线读取失败')}`);
    return;
  }
  if (!S.alive || seq !== S.seq) return;
  S.D = D; S.sig = sigOf(D);
  setHTML(root, shell());
  renderBody();
  if (S.onClick) root.removeEventListener('click', S.onClick);
  if (S.onResize) window.removeEventListener('resize', S.onResize);
  S.onClick = onClick; root.addEventListener('click', S.onClick);
  S.onResize = onResize; window.addEventListener('resize', S.onResize);
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => { if (S.alive) scheduleEdges(); });
}

export default {
  render,
  update(parts) {
    if (!S.D) return render(S.root || document.getElementById('main'), parts);
    const p = parse(parts);
    if (p.line !== S.line) { S.line = p.line; S.step = p.step; renderBody(); if (p.step) focusTitle(); return; }
    if (p.step !== S.step) select(p.step, {focus: true});
  },
  /** 只响应代表运行的事件；其他运行的生命周期事件只用来发现“新的完整运行”（见 refresh 的 probe） */
  onEvents(evs) {
    if (!S.D || !S.alive) return;
    const reps = new Set(['A', 'B'].map(L => ((S.D.pv[L] || {}).run || {}).run_id).filter(Boolean));
    const mine = evs.some(e => e.run_id && reps.has(e.run_id) && /^(run|node|attempt|train)\./.test(e.type));
    const other = evs.some(e => e.run_id && !reps.has(e.run_id) && /^run\./.test(e.type));
    if (!mine && !other) return;
    S.full = S.full || mine;
    clearTimeout(S.timer);
    S.timer = setTimeout(() => { const full = S.full; S.full = false; refresh({probe: !full}); }, 900);
  },
  destroy() {
    S.alive = false; S.seq++;
    clearTimeout(S.timer);
    S.full = false;
    if (S.raf) cancelAnimationFrame(S.raf);
    S.raf = 0;
    if (S.ro) S.ro.disconnect();
    S.ro = null;
    if (S.root && S.onClick) S.root.removeEventListener('click', S.onClick);
    if (S.onResize) window.removeEventListener('resize', S.onResize);
    S.onClick = S.onResize = null;
    S.D = S.M = null; S.sig = ''; S.wide = null;
  },
};
