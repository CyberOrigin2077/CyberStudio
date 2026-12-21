/* CyberStudio 研发控制中心 · 基础层：取数、格式化、文案词典、组件与路由工具。
   规则：所有数字来自 /api；没有记录就显示“未评测 / 尚无 / 等待接入”，不补任何数值。 */

/* ---------------------------------------------------------------- DOM 与安全模板 */
export const $ = (s, r = document) => r.querySelector(s);
export const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
const ESC = {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'};
export const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ESC[c]);
class Raw { constructor(s) { this.s = s; } toString() { return this.s; } }
/** 已是安全 HTML 的片段（只用于本文件生成的标记，不要包外部字符串） */
export const raw = s => (s instanceof Raw ? s : new Raw(String(s ?? '')));
function piece(v) {
  if (v === null || v === undefined || v === false) return '';
  if (v instanceof Raw) return v.s;
  if (Array.isArray(v)) return v.map(piece).join('');
  return esc(v);
}
/** 标签模板：插值一律转义，数组拼接，raw() 原样 */
export function html(strings, ...vals) {
  let out = strings[0];
  for (let i = 0; i < vals.length; i++) out += piece(vals[i]) + strings[i + 1];
  return new Raw(out);
}
export function setHTML(el, h) { if (el) el.innerHTML = String(h); return el; }

/* ---------------------------------------------------------------- 图标（线性，16px） */
const ICONS = {
  check: '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
  x: '<path d="M6 6l12 12M18 6 6 18"/>',
  alert: '<path d="M12 3.5 2.8 20h18.4zM12 10v4.5m0 2.8h.01"/>',
  clock: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
  dot: '<circle cx="12" cy="12" r="3.5" fill="currentColor" stroke="none"/>',
  ring: '<circle cx="12" cy="12" r="5"/>',
  minus: '<path d="M6 12h12"/>',
  play: '<path d="M8 5.5v13l10.5-6.5z" fill="currentColor" stroke="none"/>',
  pause: '<path d="M7.5 5.5h3v13h-3zm6 0h3v13h-3z" fill="currentColor" stroke="none"/>',
  info: '<circle cx="12" cy="12" r="8.5"/><path d="M12 11v5.5m0-9h.01"/>',
  chevron: '<path d="m9 6 6 6-6 6"/>',
  chevronDown: '<path d="m6 9 6 6 6-6"/>',
  back: '<path d="M15 6 9 12l6 6"/>',
  copy: '<rect x="8.5" y="8.5" width="11" height="11" rx="2"/><path d="M15.5 8.5V5a1 1 0 0 0-1-1H5a1 1 0 0 0-1 1v9.5a1 1 0 0 0 1 1h3.5"/>',
  link: '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
  external: '<path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/>',
  table: '<rect x="3.5" y="5" width="17" height="14" rx="1.5"/><path d="M3.5 10h17M3.5 14.5h17M9.5 5v14"/>',
  chart: '<path d="M4 19h16M6 15l4-5 3.5 3L19 6"/>',
  home: '<path d="M4 11 12 4l8 7M6 9.5V20h12V9.5"/>',
  flask: '<path d="M9.5 3.5h5M10.5 3.5v6L5 19a1.3 1.3 0 0 0 1.1 2h11.8a1.3 1.3 0 0 0 1.1-2l-5.5-9.5v-6"/><path d="M7.5 15h9"/>',
  route: '<circle cx="5.5" cy="6" r="2"/><circle cx="18.5" cy="18" r="2"/><path d="M7.5 6H15a3 3 0 0 1 0 6H9a3 3 0 0 0 0 6h7.5"/>',
  trend: '<path d="M4 18 9.5 12l3.5 3.5L20 8"/><path d="M15 8h5v5"/>',
  spark: '<path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5 18 18M6 18l2.5-2.5M15.5 8.5 18 6"/>',
  code: '<path d="m8.5 7-5 5 5 5M15.5 7l5 5-5 5"/>',
  cube: '<path d="m12 3 8 4.5v9L12 21l-8-4.5v-9zM4 7.5l8 4.5 8-4.5M12 12v9"/>',
  hand: '<path d="M8 11V5.5a1.5 1.5 0 0 1 3 0V11m0-1.5V4a1.5 1.5 0 0 1 3 0v6.5m0-4a1.5 1.5 0 0 1 3 0V14a7 7 0 0 1-7 7h-.5A6.5 6.5 0 0 1 5 17l-1.8-3.4a1.5 1.5 0 0 1 2.6-1.5L8 15"/>',
  lock: '<rect x="5" y="10.5" width="14" height="10" rx="2"/><path d="M8.5 10.5V7.5a3.5 3.5 0 0 1 7 0v3"/>',
  doc: '<path d="M6 3h8l4 4v14H6zM14 3v4h4M9 12h6M9 16h4"/>',
  users: '<circle cx="9" cy="8" r="3.5"/><path d="M3 20a6 6 0 0 1 12 0M16 4.5a3.5 3.5 0 0 1 0 7M21 20a6 6 0 0 0-4-5.6"/>',
  shield: '<path d="M12 3 5 6v6c0 4.5 3 7.5 7 9 4-1.5 7-4.5 7-9V6z"/>',
  search: '<circle cx="11" cy="11" r="6.5"/><path d="m16 16 4.5 4.5"/>',
  layers: '<path d="m12 3 9 5-9 5-9-5zM3 12.5l9 5 9-5M3 17l9 5 9-5"/>',
  reset: '<path d="M4.5 10a8 8 0 1 1 1.3 6.5M4.5 4.5V10H10"/>',
};
export function icon(name, cls = '') {
  return raw(`<svg class="i ${cls}" viewBox="0 0 24 24" aria-hidden="true" focusable="false">${ICONS[name] || ''}</svg>`);
}

/* ---------------------------------------------------------------- 取数 */
class ApiError extends Error { constructor(msg, status, body) { super(msg); this.status = status; this.body = body; } }
const seriesCache = new Map();
export const api = {
  async get(path, {signal} = {}) {
    let r;
    try { r = await fetch('/api/' + path, {cache: 'no-store', signal}); }
    catch (e) { if (e.name === 'AbortError') throw e; throw new ApiError('无法连接实验库服务', 0, null); }
    let j = null;
    try { j = await r.json(); } catch { j = {error: r.statusText}; }
    if (!r.ok) throw new ApiError((j && j.error) || r.statusText, r.status, j);
    return j;
  },
  async post(path) {
    const r = await fetch('/api/' + path, {method: 'POST', headers: {'X-CyberStudio': '1'}});
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new ApiError(j.error || r.statusText, r.status, j);
    return j;
  },
  /** 数组产物的时间序列（同一产物在会话内缓存，最多 40 个） */
  series(aid, max = 900) {
    const k = aid + '@' + max;
    if (!seriesCache.has(k)) {
      const p = api.get(`artifacts/${encodeURIComponent(aid)}/series?max=${max}`).catch(e => { seriesCache.delete(k); throw e; });
      seriesCache.set(k, p);
      if (seriesCache.size > 40) seriesCache.delete(seriesCache.keys().next().value);
    }
    return seriesCache.get(k);
  },
};

/* ---------------------------------------------------------------- 格式化 */
export const RAD2DEG = 180 / Math.PI;
const MINUS = '−';
const isNum = v => typeof v === 'number' && Number.isFinite(v);
/** 取整后为 0 的负数（“-0.00”）去掉负号，其余负号换成 U+2212 */
const minus = s => (/^-0(?:\.0*)?$/.test(s) ? s.slice(1) : s.replace('-', MINUS));
export const fmt = {
  isNum,
  /** 有效数字友好显示：大数一位小数，小数保留 d 位有效数字 */
  n(v, d = 3) {
    if (!isNum(v)) return '—';
    if (Number.isInteger(v)) return String(v).replace('-', MINUS);
    const a = Math.abs(v);
    let s;
    if (a >= 1000) s = v.toFixed(0);
    else if (a >= 100) s = v.toFixed(1);
    // 只去掉小数部分末尾的 0（d=1 时 9.73 → "10"，不能把整数位的 0 也去掉）
    else if (a >= 1) s = v.toFixed(Math.max(0, d - 1)).replace(/\.(\d*?)0+$/, (_, k) => (k ? '.' + k : ''));
    else s = Number(v.toPrecision(d)).toString();
    return s.replace('-', MINUS);
  },
  fixed(v, d = 2) { return isNum(v) ? minus(v.toFixed(d)) : '—'; },
  /** 固定 n 位有效数字并保留末尾 0（同一列可比，如 0.04830）。整数原样显示；≥ 10⁴ 取整并加千分位（不用科学计数）；
      小于 10⁻⁶ 用科学计数；负号（含指数里的）用 U+2212 */
  sig(v, n = 4) {
    if (!isNum(v)) return '—';
    const a = Math.abs(v), p = Math.min(100, Math.max(1, Math.trunc(n) || 4));
    let s;
    if (Number.isInteger(v) && a < 1e4) s = String(a);
    else if (a >= 1e4) s = Math.round(a).toLocaleString('en-US');
    else if (a >= 1e-6) { s = a.toPrecision(p); if (s.includes('e')) s = Math.round(a).toLocaleString('en-US'); }
    else s = a.toExponential(p - 1);
    return (v < 0 ? MINUS : '') + s.replace(/-/g, MINUS);
  },
  pct(v, d = 0) { return isNum(v) ? minus((v * 100).toFixed(d)) + '%' : '—'; },
  frac(a, b) { return isNum(a) && isNum(b) ? `${a}/${b}` : '—'; },
  /** 弧度 → 度（精确换算），默认两位小数 */
  deg(rad, d = 2) { return isNum(rad) ? minus((rad * RAD2DEG).toFixed(d)) + '°' : '—'; },
  degNum(rad) { return isNum(rad) ? rad * RAD2DEG : null; },
  ms(v, d = 1) { return isNum(v) ? minus(v.toFixed(d)) + ' ms' : '—'; },
  /** 相对变化 (b − a)/|a| */
  change(a, b) { return isNum(a) && isNum(b) && a !== 0 ? (b - a) / Math.abs(a) : null; },
  signedPct(x, d = 0) { if (!isNum(x)) return '—'; const s = (Math.abs(x) * 100).toFixed(d) + '%'; return x > 0 ? '+' + s : x < 0 ? MINUS + s : s; },
  /** 带符号的数：d 为有效数字位数（同 fmt.n），也可以传格式函数（收到绝对值，返回不带符号的文字） */
  signed(v, d = 3) {
    if (!isNum(v)) return '—';
    const s = typeof d === 'function' ? String(d(Math.abs(v))) : fmt.n(Math.abs(v), d);
    if (!/[1-9]/.test(s)) return s;                    // 取整后为 0（“0.00 个百分点”）：不带符号
    return v > 0 ? '+' + s : v < 0 ? MINUS + s : s;
  },
  date(ts) {
    if (!ts) return '—';
    const d = new Date(ts);
    return `${d.getMonth() + 1}月${d.getDate()}日 ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
  },
  dateShort(ts) { if (!ts) return '—'; const d = new Date(ts); return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`; },
  time(ts) { if (!ts) return '—'; const d = new Date(ts); return d.toLocaleTimeString('zh-CN', {hour12: false}); },
  ago(ts) {
    if (!ts) return '—';
    const s = (Date.now() - new Date(ts).getTime()) / 1000;
    if (s < 45) return '刚刚';
    if (s < 3600) return Math.round(s / 60) + ' 分钟前';
    if (s < 86400) return Math.round(s / 3600) + ' 小时前';
    if (s < 86400 * 30) return Math.round(s / 86400) + ' 天前';
    return fmt.date(ts);
  },
  /** 时长（秒）→ 人话：10 秒内一位小数，1 分钟内取整秒，1 小时内取整分钟，再往上是小时 / 天（一位小数，去掉末尾的 0） */
  span(sec) {
    if (!isNum(sec)) return '';
    const s = Math.abs(sec);
    if (s < 10) return `${s.toFixed(1)} 秒`;
    if (s < 60) return `${Math.round(s)} 秒`;
    if (s < 3600) return `${Math.round(s / 60)} 分钟`;
    if (s < 86400) return `${+(s / 3600).toFixed(1)} 小时`;
    return `${+(s / 86400).toFixed(1)} 天`;
  },
  dur(a, b) {
    if (!a) return '—';
    const s = ((b ? new Date(b) : new Date()) - new Date(a)) / 1000;
    return s < 60 ? s.toFixed(1) + ' 秒' : s < 3600 ? (s / 60).toFixed(1) + ' 分钟' : (s / 3600).toFixed(1) + ' 小时';
  },
  bytes(n) { return !isNum(n) ? '—' : n < 1024 ? n + ' B' : n < 1048576 ? (n / 1024).toFixed(1) + ' KB' : (n / 1048576).toFixed(1) + ' MB'; },
  shortId(id, n = 10) { return !id ? '—' : id.length > n + 4 ? id.slice(0, n) + '…' : id; },
};

/* ---------------------------------------------------------------- 文案词典（主视图用人话；开发者区保留原始键） */
export const EVIDENCE = {sim: '仿真', human: '真人数据', fixture: '合成数据', mock: '硬件替身', real: '真机'};
export const SOURCES = {H: '真人数据（H）', V: '仿真执行（V）', R: '真机执行（R）'};
export const EVIDENCE_HELP = {
  sim: '在 MuJoCo 物理仿真中执行得到（不是真机）',
  human: '真人的录像，或由它估计、重定向出来的；没有在仿真或真机上执行过',
  fixture: '合成数据：只用于验证软件流程，不能作为研究结论',
  mock: '硬件替身：只验证通信协议，不涉及真机，不产生任务通过率',
  real: '真实硬件上测得',
};
export const SUBJECT = {reference: '参考模型', synthetic: '合成测试模型', public: '公开多指绳驱手模型',
  cyberhand_sim: 'CyberHand 仿真', cyberhand_real: '真实 CyberHand'};
export const SUBJECT_HELP = {
  reference: '我们搭建的参数化单指模型，用于软件回归与系统辨识测试；它的结果不代表 CyberHand 的性能',
  synthetic: '解析式替身，只验证软件流程（合成数据）',
  public: '公开的多指绳驱手模型，用来验证系统能否支持真实存在的多指手',
  cyberhand_sim: '公司 CyberHand 的仿真模型（等待 URDF）',
  cyberhand_real: '公司 CyberHand 真机',
};
export const RUN_STATUS = {succeeded: '已完成', failed: '失败', running: '运行中', submitted: '排队中', cancelled: '已取消',
  interrupted: '中断', lost: '失联', unknown: '状态未知', cancelling: '还没确认停下'};      // 后四个是尝试的状态
export const NODE_STATE = {succeeded: '已完成', cache_hit: '复用已有结果', resumed: '中断后恢复', pinned: '固定输入',
  failed: '失败', cancelled: '已取消', running: '运行中', pending: '未执行', skipped: '跳过', lost: '失联', unknown: '状态未知', cancelling: '还没确认停下'};
export const MODULE_STATUS = {implemented: '已实现', partial: '部分实现', mock: '占位实现', interface: '仅定义接口',
  external: '外部团队交付', not_started: '未开始'};
export const IMPL = {builtin: '平台实现', mock: '占位实现', fixture: '合成数据', ext: '外部团队', research: '科研候选'};
export const DOMAIN = {source: '开发仿真', hidden: '目标环境', audit: '独立验收', mock: '硬件替身', real: '真实硬件'};
export const DOMAIN_HELP = {
  source: '参数公开、可修改的仿真模型；可以渲染画面',
  hidden: '参数对研究方保密的仿真，代替尚未到位的真机，不是真机：按预算探测，只返回关节编码器读数',
  audit: '只接受冻结的候选，独立执行并只返回汇总',
  mock: '模拟硬件通信协议，验证握手、单位、超时与日志；不涉及真机，不产生任务通过率',
  real: '真实 CyberHand；需现场标定与安全验收后接入',
};
export const SPLIT = {dev: '开发集', human: '人类示范', heldout_unseen: '未见参考轨迹', dynamics_perturbed: '动力学扰动',
  train: '整定用', zero_shot_real: '真机零样本', few_shot_adaptation: '少量适配', object_generalization: '物体泛化'};
export const TERMINAL = {goal_reached: '通过', lag_exceeded: '滞后超限', tracking_rmse_exceeded: '跟踪误差超限',
  max_error_exceeded: '最大误差超限', joint_limit_violation: '关节越界', contact_lost: '接触丢失', slip_exceeded: '滑移超限',
  target_not_reached: '未到达目标', off_axis_exceeded: '偏轴超限'};
export const PROTOCOL = {draft: '评测标准待确认（草案）', frozen: '评测标准已冻结'};
export const MEMORY_KIND = {hypothesis: '假设', finding: '发现', failure: '失败记录', knowledge: '知识', procedure: '流程',
  question: '待解问题', note: '笔记'};
export const MEMORY_STATUS = {observed: '已观察', hypothesis: '待验证', supported: '经对照支持', refuted: '被对照否定',
  inconclusive: '无定论', open: '开放问题', superseded: '已被取代'};
export const PRINCIPAL = s => {
  if (!s) return '—';
  if (s === 'platform' || s.startsWith('platform@')) return '平台组';
  if (s.startsWith('researcher@')) { const n = s.slice(11); return n ? `科研会话「${n}」` : '科研会话'; }
  if (s.startsWith('auditor')) return '独立评测';
  if (s.startsWith('viewer')) return '面板（只读）';
  return s;
};
/** 负责团队（接口记录里的 owner 键 → 人话；未收录的键由调用方原样显示） */
export const OWNER = {platform: '平台组', bench: '评测组', data: '数据与触觉团队', retarget: '重定向团队', mimic: '跟踪控制团队'};

/* ---------------------------------------------------------------- 管线步骤：人话名与状态（研发管线、开发者工具共用这一套） */
/** 名称里的“|”是可断行处（窄卡片配合 word-break: keep-all 用）；导出的词典与 stepName() 默认不带它 */
const STEP_NAME_BR = {
  probes: '设计|探测动作', holdout_probes: '设计|留出探测动作', source_obs: '在开发仿真上|测量', hidden_obs: '在目标环境上|测量',
  holdout_obs: '测量|留出探测动作', ctrl_nominal: '整定控制器|（校准前模型）', ctrl_fit: '整定控制器|（校准后模型）',
  eval_nominal: '校准前|控制器评测', eval_fit: '校准后|控制器评测',
};
const OP_NAME_BR = {
  'fixture.human_episode': '人类示范|数据', 'mock.interaction': '接触阶段|切分', 'mock.retarget': '动作|重定向',
  'builtin.reference.replay': '参考动作|可行性检查', 'mock.mimic.train': '训练|跟踪控制器', 'builtin.policy.execute': '仿真执行',
  'builtin.bench.score': '单条动作|判定', 'builtin.skill.register': '技能登记', 'builtin.bench.evaluate': '多种子|评测',
  'builtin.probe.design': '设计|探测动作', 'builtin.target.probe': '执行探测', 'builtin.sysid.compare': '对比响应',
  'builtin.sysid.fit': '校准|模型参数', 'builtin.sysid.active_fit': '主动探测|并校准', 'builtin.sysid.holdout': '模型检验|（留出探测）',
  'builtin.controller.tune': '整定|控制器', 'builtin.candidate.freeze': '冻结候选', 'builtin.mock.rehearsal': '硬件通信|演练',
  'builtin.audit.evaluate': '独立验收',
};
const unbreak = o => Object.fromEntries(Object.entries(o).map(([k, v]) => [k, v.replace(/\|/g, '')]));
/** 按步骤键：同一算法在管线里不同位置的叫法（先查这里） */
export const STEP_NAME = unbreak(STEP_NAME_BR);
/** 按算法（op 引用去掉 @版本） */
export const OP_NAME = unbreak(OP_NAME_BR);
const opId = n => String((n && (n.algorithm_id || n.op)) || '').split('@')[0];
/** 步骤人话名：先按步骤键，再按算法；都没有收录时返回 null（页面自行显示原始键）。
    breaks: true 时保留“|”断行标记 */
export function stepName(node, {breaks = false} = {}) {
  const n = node || {};
  const s = (n.id && Object.hasOwn(STEP_NAME_BR, n.id) ? STEP_NAME_BR[n.id] : null)
    || (Object.hasOwn(OP_NAME_BR, opId(n)) ? OP_NAME_BR[opId(n)] : null);
  if (!s) return null;
  return breaks ? s : s.replace(/\|/g, '');
}
const STEP_STATE = {
  cache_hit: ['done', '复用已有结果', '输入与代码都没变，直接沿用之前运行的输出，这次没有重新计算'],
  resumed: ['done', '已完成（中断后恢复）', '运行中断前这一步已经完成，恢复运行时沿用了它的输出'],
  pinned: ['neutral', '固定输入（沿用基线输出）', '复跑时这一步不重新执行，直接使用基线运行的输出'],
  failed: ['bad', '失败', ''], running: ['live', '运行中', ''], pending: ['off', '未执行', ''],
  skipped: ['off', '跳过', '这次运行按计划跳过了这一步'], cancelled: ['off', '已取消', ''],
  lost: ['bad', '失联', '连不上它所在的主机，作业可能还在跑，所以没有重新提交'],
  unknown: ['bad', '状态未知', '主机连得上，但认不清它的作业怎么样了，所以没有重新提交'],
  cancelling: ['warn', '还没确认停下', '已经请求取消，还没确认作业停下来'],
};
/** 步骤状态 → 状态标记 {kind, text, help}（给 chip(kind, text, help) 用）。node 只需 {state, algorithm_id 或 op}。
    过程完成用中性 done（不暗示结果好坏）；占位实现（mock.*）与合成数据（fixture.*）的步骤完成后写“已跑通（…）”（warn），
    复用或恢复得到的输出也一样——它仍是占位产物；这时 reused 为 'cache' / 'resume'，页面可另加“复用已有结果”标记 */
export function stepState(node) {
  const n = node || {}, st = String(n.state || '');
  const ns = opId(n).split('.')[0];
  const reused = st === 'cache_hit' ? 'cache' : st === 'resumed' ? 'resume' : '';
  if ((st === 'succeeded' || reused) && (ns === 'mock' || ns === 'fixture')) {
    const via = reused === 'cache' ? '（这次复用了之前运行的输出）' : reused === 'resume' ? '（中断前已完成，恢复时沿用）' : '';
    return ns === 'mock'
      ? {kind: 'warn', text: '已跑通（占位实现）', help: `占位实现：链路能跑通，但算法是临时替身，不代表算法能力${via}`, reused}
      : {kind: 'warn', text: '已跑通（合成数据）', help: `合成数据：只用于验证软件流程，不能作为研究结论${via}`, reused};
  }
  if (st === 'succeeded') return {kind: 'done', text: '已完成', help: '步骤已执行，不代表结果好坏', reused};
  const [kind, text, help] = Object.hasOwn(STEP_STATE, st) ? STEP_STATE[st] : ['neutral', st || '—', ''];
  return {kind, text, help, reused};
}

/** 对照实验各组：主名按探测方式（总览、性能演进、科研中心一致），组别写在括注里 */
export const ARM_NAME = {fixed: '固定探测', active: '主动探测', dopt: '主动探测'};
export const ARM_ROLE = {control: '对照组', treatment: '处理组'};
/** 两条研发管线的统一叫法（所有工作区一致） */
export const PIPELINE_NAME = {A: 'A 线：人类示范 → 机器人技能', B: 'B 线：测量 → 校准模型 → 验证控制改善'};
export const PIPELINE_SHORT = {A: 'A 线', B: 'B 线'};
/** 目标 ID → 主视图叫法（不出现 hidden/ 之类的内部前缀） */
export function targetName(id) {
  if (!id) return '目标环境';
  const s = String(id);
  if (s === 'source') return '开发仿真';
  const cut = s.indexOf('/');
  const role = cut >= 0 ? s.slice(0, cut) : '', name = cut >= 0 ? s.slice(cut + 1) : s;
  const label = {hidden: '目标环境', audit: '独立验收环境', mock: '硬件替身', real: '真实硬件'}[role] || '';
  if (/fixture/.test(name)) return `${label || '目标环境'}（合成测试目标）`;
  if (/perturbed/.test(name)) return `${label || '目标环境'} ${name.replace(/-perturbed$/, '')}（动力学扰动版）`;
  return label ? `${label} ${name}` : name;
}
/** 末尾的括注改成“ · ”接在后面，放进另一对括号时不出现嵌套括号（“目标环境（合成测试目标）”→“目标环境 · 合成测试目标”） */
const unparen = s => String(s).replace(/（([^（）]+)）$/, ' · $1');
/** 运行标题 → 主视图叫法：管线运行按管线与对象命名；实验子运行保留实验标题，只把 seed 写成“种子”。
    记录里没有 pipeline 字段时（如模型版本的 run_title）按标题前缀“管线 A / 管线 B”判断 */
export function runTitle(r) {
  const t = String((r && (r.title || r.run_title)) || '');
  const tail = t.split(' · ').pop();
  const pl = (r && r.pipeline) || (/^管线\s*([AB])(?=\s|·|$)/.exec(t) || [])[1];
  if (pl === 'A' && /^管线\s*A/.test(t)) return `${PIPELINE_NAME.A}（${/fixture/.test(tail) ? '合成测试模型' : '参考模型 ' + tail}）`;
  if (pl === 'B' && /^管线\s*B/.test(t)) return `${PIPELINE_NAME.B}（${unparen(targetName(tail))}）`;
  if (/^共享留出观测/.test(t)) return `准备共享的留出探测数据（${unparen(targetName(tail))}）`;
  return t.replace(/ · seed (\d+)$/, ' · 种子 $1') || '运行';
}
/** 中文字符与全角标点（去空格规则用） */
const HAN = '\\u3400-\\u4dbf\\u4e00-\\u9fff\\uf900-\\ufaff';
const FW = '，。、；：？！（）「」『』“”‘’《》【】…—';
/** 正文日期：“12/10”→“12月10日”只在日期语境里换（前面是“预计 / 交付 / 截止”等，或后面跟“之前 / 交付 / 到机”等），
    不碰“3/3 个种子”“14/15”这类分数；月、日越界时不换。“2027-01”→“2027 年 1 月” */
const md = (m, a, b) => (+a >= 1 && +a <= 12 && +b >= 1 && +b <= 31 ? `${+a}月${+b}日` : m);
const ym = (m, y, mo) => (+mo >= 1 && +mo <= 12 ? `${y} 年 ${+mo} 月` : m);
const NOT_COUNT = '(?!\\s*(?:个|次|的|组|段|项|条|名|种子|回合|轮|例|份|成|倍|%))';
const DATE_RULES = [
  [new RegExp(`(?<![\\d-])(\\d{4})-(\\d{1,2})(?![\\d-])(?:\\s+(?=[${HAN}]))?`, 'g'), ym],
  [new RegExp(`(?<=(?:预计|交付日?|截止(?:日期)?|截至|定于|最早|最晚|到件)\\s*)(\\d{1,2})/(\\d{1,2})(?![\\d/])${NOT_COUNT}`, 'g'), md],
  [new RegExp(`(?<![\\d/.])(\\d{1,2})/(\\d{1,2})(?=\\s*(?:之前|以前|交付|到件|到机|截止|前(?![者面述半两一二三四五六七八九十几\\d])))`, 'g'), md],
];
/** 弧度数值（文字）→ 度：1° 以上一位小数（与阈值的写法一致），以下两位有效数字 */
const radText = v => { const d = Number(v) * RAD2DEG; return `${d >= 1 ? d.toFixed(1) : String(Number(d.toPrecision(2)))}°`; };
/** 待确认事项等登记原文 → 主视图用语（只替换术语与内部引用，不改句意）。顺序有讲究：具体写法在通用写法之前 */
const GLOSSARY = [
  // 登记原文里的 Markdown 行内代码标记（接口一般已去掉；直接读 PENDING.md 时还在）
  [/`([^`\n]+)`/g, '$1'],
  // 计划与日期的旧写法（“会话预计”在日期改写之前；“计划见 xx.md §n”在通用的 .md 删除之前，否则只剩“计划”）
  [/会话预计/g, '初步预计'],
  [/计划见\s*`?(?:docs\/)?[\w.-]+\.md`?(?:\s*§\s*[\d.]+)?/g, '接入计划已写好'],
  // 环境名（Source / Hidden / Audit）：组合写法在单词之前
  [/Hidden Target\s*\/\s*Independent Audit/g, '目标环境与独立验收'], [/\bHidden\s*\/\s*Audit\b/g, '目标环境与独立验收'],
  [/Hidden Target/g, '目标环境'], [/Independent Audit/g, '独立验收'],
  [/\bHidden\s*[：:]/g, '目标环境：'], [/\bSource\s*Twin\b/g, '开发仿真模型'], [/\bSource\s*域/g, '开发仿真'],
  [/\bSource\s*[：:]/g, '开发仿真：'], [/\bSource\b/g, '开发仿真模型'], [/隐藏目标/g, '目标环境'],
  // 单独出现的 Hidden / Audit（组合写法已在上面换掉）；只去掉与中文相邻一侧的空格，“Audit 环境”不重复“环境”
  [new RegExp(`(?:(?<=[${HAN}${FW}])\\s+)?\\bHidden\\b(?:\\s*环境)?(?:\\s+(?=[${HAN}${FW}]))?`, 'g'), '目标环境'],
  [new RegExp(`(?:(?<=[${HAN}${FW}])\\s+)?\\bAudit\\b(?:\\s*环境)?(?:\\s+(?=[${HAN}${FW}]))?`, 'g'), '独立验收环境'],
  // 团队与数据
  [/真实 Ego 数据/g, '真实第一视角人手数据'], [/\bEgo\b/g, '第一视角人手'], [/\bRetarget\b/g, '重定向'],
  [/非\s*SuperMimic\s*\/\s*PPO/g, '不是 SuperMimic 或 PPO 强化学习训练'],
  [/\bMimic\s*(?=通用)/g, ''],                       // “Mimic 通用跟踪控制器”→“通用跟踪控制器”（在 Mimic 规则之前）
  [/\bMimic\b/g, '跟踪控制'], [/\bMJCF\b/g, '仿真模型文件'], [/\bShared\b/g, '共享基础设施'], [/tracking controller/gi, '跟踪控制器'],
  [/Real 适配器\s*unavailable/g, '真机接口暂不可用'], [/Mock 协议演练/g, '硬件替身协议演练'], [/\bunavailable\b/g, '不可用'],
  // 单独出现的 Mock / Real（组合写法在上面）
  [/\bMock\s+Hardware\b/g, '硬件替身'],
  [new RegExp(`(?:(?<=[${HAN}${FW}])\\s+)?\\bMock\\b(?:\\s+(?=[${HAN}${FW}]))?`, 'g'), '硬件替身'],
  [new RegExp(`(?:(?<=[${HAN}${FW}])\\s+)?\\bReal\\b(?:\\s+(?=[${HAN}${FW}]))?`, 'g'), '真实硬件'],
  [/机械组/g, '机械团队'], [/追踪/g, '跟踪'], [/未见参考族/g, '未见参考轨迹族'],
  // 大写的 Episode 是人手示范数据（HumanEpisode），不是评测回合
  [/\bEpisode\b/g, '示范片段'],
  // episode → 回合：与中文（含全角标点）相邻一侧的空格一起去掉（“每种子 episode 数”→“每种子回合数”），
  // 数字、符号后保留空格（“5 回合”“× 回合”）
  [new RegExp(`(?:(?<=[${HAN}${FW}])\\s+)?\\bepisodes?\\b(?:\\s+(?=[${HAN}${FW}]))?`, 'gi'), '回合'],
  // 平台用语
  [/管线\s*A\s*\/\s*B(?![\w/])/g, 'A 线 / B 线'], [/管线\s*([AB])(?![\w])/g, '$1 线'],
  [/已冻结协议/g, '已冻结的评测标准'], [/科研端/g, '科研方'], [/\btwin\s*主版本/gi, '主版本'],
  [/需留出验证与负责人批准/g, '需通过留出探测检验并经负责人批准'],   // 在“留出验证”之前
  [/留出验证/g, '留出探测检验'],
  // 探测与模型检验的旧称（科研智能体的假设与各组说明常用）
  [/共享留出观测/g, '共享的留出探测数据'], [/留出观测/g, '留出探测数据'], [/留出激励/g, '留出探测动作'], [/激励/g, '探测动作'],
  [/留出\s*RMSE/g, '模型预测误差（留出探测）'], [/预注册/g, '实验前登记'], [/零增益/g, '没有差别'],
  [/\s+vs\.?\s+(?=[^，。；（）()]*，\s*建议)/gi, '还是'],        // 二选一的待定事项（“A vs B，建议 B”）
  [/\s+vs\.?\s+/gi, '对比'],
  [/(?<!响应)滞后(?=\s*[<≤>≥])/g, '响应滞后'],                    // 阈值写法与任务判定规则一致（“滞后<20 ms”）
  // 算法登记的说明与局限
  [/真实数值优化/g, '实际的数值优化'], [/实际仿真转移/g, '实际仿真运动记录'], [/实际转移/g, '实际运动记录'],
  [/判断参考物理可行性/g, '判断参考动作在物理上能否做到'], [/^占位训练[：:]\s*/, '占位训练，'],
  [/训练→导出→执行→评测/g, '“训练 → 导出 → 执行 → 评测”'],
  // 角度阈值：主视图以度显示（“RMSE<0.035 rad”→“跟踪误差<2.0°”）；不碰 rad/s 这类复合单位
  [/\bRMSE\s*([<≤>≥])\s*(\d+(?:\.\d+)?)\s*rad\b(?!\s*\/)/g, (m, op, v) => `跟踪误差${op}${radText(v)}`],
  [/(\d+(?:\.\d+)?)\s*rad\b(?!\s*\/)/g, (m, v) => radText(v)],
  // 内部引用：计划编号（E10/E11）、文档路径与章节
  [/[（(]\s*E\d+(?:\s*[/、,，]\s*E\d+)*\s*[）)]/g, ''],
  [/（?见?\s*`?(docs\/)?[A-Z_]+\.md`?(\s*§\s*[\d.]+)?）?/g, ''], [/按\s*CONTRACTS\s*§\s*\d+\s*/g, '按接入契约'],
  [/CONTRACTS\s*§\s*\d+/g, '接入契约'],
  // 日期写法：“2027-01”→“2027 年 1 月”，“12/10”→“12月10日”
  ...DATE_RULES,
  // 收尾：标点与空格
  [/[：:]{2,}/g, '：'], [/；\s*；/g, '；'], [/\s{2,}/g, ' '], [/^[；，、\s]+|[；，、\s]+$/g, ''],
  [new RegExp(`([${HAN}${FW}])[ \\t\\u00a0]+(?=[${HAN}${FW}])`, 'g'), '$1'],
];
/** 研究问题：实验登记的陈述句 → 问句（科研中心、性能演进共用；问题不等于已被支持的假设）。陈述句 → 问句：最后一个分句里的“更低 / 更准……”前加“是否”（有“比”字时加在“比”前）；认不出时问“是否成立” */
export function asQuestion(s) {
  const t = String(s || '').trim().replace(/[。．.！!]+$/, '');
  if (!t) return '';
  if (/[？?]$/.test(t)) return t.replace(/\?$/, '？');
  const cut = Math.max(t.lastIndexOf('，'), t.lastIndexOf('；'), t.lastIndexOf(','));
  const head = t.slice(0, cut + 1), last = t.slice(cut + 1);
  const hits = [...last.matchAll(/更(?:低|高|准|好|小|大|少|多|快|慢|稳|短|长)/g)];
  if (hits.length === 1) {
    const i = hits[0].index, bi = last.lastIndexOf('比', i);
    const at = bi > 0 && !/[对相类正反]/.test(last[bi - 1]) ? bi : i;
    return `${head}${last.slice(0, at)}是否${last.slice(at)}？`;
  }
  return `${t}——是否成立？`;
}
export function plainText(s) { let out = String(s ?? ''); GLOSSARY.forEach(([re, to]) => { out = out.replace(re, to); }); return out.trim(); }
/** 负责人登记写法 → 主视图叫法（整串对照，空格与 “/”“+” 两侧的空格不计）；未收录的按 plainText 只换术语 */
const OWNER_TEXT = Object.fromEntries(Object.entries({
  '评测/Shared 负责人': '评测与共享基础设施负责人', '评测/Shared': '共享基础设施负责人', 'Shared': '共享基础设施负责人',
  '数据/触觉团队': '数据与触觉团队', '机械 + 仿真负责人（待定）': '机械与仿真负责人（人选待定）', '硬件 + 现场负责人': '硬件与现场负责人',
  '评测 + R/M': '评测、重定向与跟踪控制负责人', '平台 + 硬件': '平台组与硬件负责人', 'Codex / 负责人': '设计评审（Codex）与项目负责人',
  'Retarget 团队': '重定向团队', 'Mimic 团队': '跟踪控制团队', 'Retarget 负责人': '重定向负责人', 'Mimic 负责人': '跟踪控制负责人',
  '平台': '平台组', '负责人': '项目负责人', '数据团队': '数据与触觉团队',
}).map(([k, v]) => [ownerKey(k), v]));
function ownerKey(s) { return String(s || '').trim().replace(/\s*([/+])\s*/g, '$1').replace(/\s+/g, ' '); }
export function ownerText(s) {
  const k = ownerKey(s);
  return Object.hasOwn(OWNER_TEXT, k) ? OWNER_TEXT[k] : plainText(s);
}

/** 指标：标签、单位（deg 表示主视图按度显示）、方向（+1 越大越好） */
export const METRICS = {
  'control.success_rate': {label: '任务通过率', unit: 'ratio', sense: 1},
  'control.mean_rmse_rad': {label: '跟踪误差', unit: 'deg', sense: -1, help: 'MCP 与 PIP 关节角与参考轨迹之差的均方根（计分时段内，各回合平均）'},
  'control.rmse_rad': {label: '跟踪误差', unit: 'deg', sense: -1},
  'control.mean_lag_ms': {label: '响应滞后', unit: 'ms', sense: -1, help: '仿真关节角相对参考轨迹的时间滞后（互相关估计，各回合平均；阈值按单个回合判定）'},
  'control.lag_ms': {label: '响应滞后', unit: 'ms', sense: -1},
  'control.mean_max_err_rad': {label: '最大误差', unit: 'deg', sense: -1},
  'control.n_valid': {label: '有效测试次数', unit: 'count', sense: 0},
  'control.tip_error_mm_mean': {label: '指尖误差', unit: 'mm', sense: -1, help: '仿真里机器人的指尖离人手的指尖多远，折算成人手的尺度'},
  'control.curl_error_deg_mean': {label: '手指弯曲的误差', unit: 'degree', sense: -1},
  'control.reference_error_mm_mean': {label: '指尖误差（不经过物理）', unit: 'mm', sense: -1},
  'control.pinch_error_mm_mean': {label: '捏合间距误差', unit: 'mm', sense: -1},
  'control.self_collision_rate': {label: '手指互碰的时间占比', unit: 'ratio', sense: -1},
  'control.audit_success_rate': {label: '独立验收通过率', unit: 'ratio', sense: 1},
  'model.holdout_rmse_rad': {label: '模型预测误差（留出探测）', unit: 'deg', sense: -1, help: '用从未参与拟合的探测动作（留出探测）检验模型：仿真预测的关节角与目标环境返回的读数之差的均方根。这是对模型的检验，不是对控制器的评测'},
  'model.holdout_rmse_base_rad': {label: '模型预测误差（留出探测，校准前）', unit: 'deg', sense: -1},
  'model.holdout_improvement': {label: '相对校准前模型的误差降幅', unit: 'ratio', sense: 1},
  'model.response_rmse_rad': {label: '仿真模型与目标环境的运动差异', unit: 'deg', sense: -1},
  'model.fit_rmse_before_rad': {label: '拟合前误差', unit: 'deg', sense: -1},
  'model.fit_rmse_after_rad': {label: '拟合后误差', unit: 'deg', sense: -1},
  'model.residual_scale': {label: '剩余误差与传感噪声之比', unit: 'x', sense: -1, help: '约等于 1 表示拟合误差已降到传感噪声水平'},
  'cost.hidden_probes': {label: '目标环境探测次数', unit: 'count', sense: -1},
  'cost.hidden_episodes': {label: '目标环境测试回合', unit: 'count', sense: -1},
  'cost.source_probes': {label: '开发仿真探测次数', unit: 'count', sense: -1},
  'mimic.train_rmse_rad': {label: '控制器整定误差', unit: 'deg', sense: -1,
    help: '在整定所用的仿真模型上跑参考轨迹得到的跟踪误差，用来检查整定是否收敛；不是目标环境上的评测结果'},
  'reference.replay_rmse_rad': {label: '参考动作回放误差', unit: 'deg', sense: -1},
  'skill.registered': {label: '已写入技能库', unit: 'bool', sense: 0},
  'mock.interface_ok': {label: '通信演练全部检查通过（硬件替身）', unit: 'bool', sense: 0},
};
export function metricInfo(key) {
  const k = String(key || '').split('/').pop();
  return METRICS[k] || {label: k, unit: '', sense: 0};
}
/** 按指标单位格式化（主视图）：角度 → 度，比例 → %，滞后 → ms */
export function fmtMetric(key, v) {
  const m = metricInfo(key);
  if (v === null || v === undefined) return '未评测';
  if (typeof v === 'boolean') return v ? '是' : '否';
  if (!isNum(v)) return String(v);
  switch (m.unit) {
    case 'deg': return fmt.deg(v);
    case 'ratio': return fmt.pct(v, v > 0 && v < 0.1 ? 1 : 0);
    case 'ms': return fmt.ms(v);
    case 'mm': return fmt.n(v) + ' mm';
    case 'degree': return fmt.n(v) + '°';
    case 'count': return String(Math.round(v));
    case 'x': return fmt.n(v, 3) + ' 倍';
    default: return fmt.n(v);
  }
}

/* ---------------------------------------------------------------- 组件（返回 html 片段） */
/** 状态标记：图标 + 文字（颜色从不单独表达含义） */
/* 颜色语义：ok（亮绿）只表达“结果好 / 通过 / 校准后”；done（中性）表达“过程已完成”，不暗示结果好坏 */
const CHIP_ICON = {ok: 'check', done: 'check', warn: 'clock', bad: 'alert', plan: 'ring', off: 'minus', live: 'dot', neutral: null, info: 'info'};
/** wrap: true 时文字可换行（窄容器用，样式见 base.css .chip.wrap） */
export function chip(kind, text, title = '', {wrap = false} = {}) {
  const ic = CHIP_ICON[kind];
  return html`<span class="chip chip-${kind}${wrap ? ' wrap' : ''}" ${title ? raw(`title="${esc(title)}"`) : ''}>${ic ? icon(ic) : ''}<span>${text}</span></span>`;
}
/** 证据标记。lineage：上游用到了合成数据——证据本身已含“合成数据”时不再另挂，同一处不出现两个合成标记。
    labels：按证据类型替换标记文字（如 {mock: '硬件替身 · 仅通信协议演练'}）；empty：没有登记证据时的文字（默认“证据未登记”） */
export function evidence(kind, lineage = false, {labels = {}, empty = ''} = {}) {
  const parts = String(kind || '').split('+').filter(Boolean);
  const main = parts.length
    ? parts.map(k => html`<span class="ev ev-${k}" title="${EVIDENCE_HELP[k] || ''}">${(labels && labels[k]) || EVIDENCE[k] || k}</span>`)
    : html`<span class="ev ev-none">${empty || '证据未登记'}</span>`;
  const lin = !!lineage && !parts.includes('fixture');
  return html`<span class="evs">${main}${lin ? html`<span class="ev ev-lineage" title="这条结果的上游用到了合成数据，不能作为研究结论">上游含合成数据</span>` : ''}</span>`;
}
export function subject(cls, name = '') {
  const label = SUBJECT[cls] || cls;
  return html`<span class="subj subj-${cls}" title="${SUBJECT_HELP[cls] || ''}"><i aria-hidden="true"></i><span>${label}${name ? html`<b>${name}</b>` : ''}</span></span>`;
}
/** 协议状态。short: true 用于表格等窄处，只写“草案 / 已冻结”，完整说法放在悬停提示；
    短版不替缺失的状态下结论（没有状态显示“—”），完整版保持原行为（非 frozen 一律按草案） */
export function protocol(status, {short = false} = {}) {
  if (short) {
    if (status === 'frozen') return chip('ok', '已冻结', PROTOCOL.frozen);
    if (status === 'draft') return chip('warn', '草案', `${PROTOCOL.draft}：结果仅供开发参考，不算验收成绩`);
    return status ? chip('neutral', status) : html`<span class="dim" title="没有记录评测标准状态">—</span>`;
  }
  return status === 'frozen' ? chip('ok', PROTOCOL.frozen) : chip('warn', PROTOCOL.draft, '评测标准尚未冻结：结果仅供开发参考，不算验收成绩');
}
export function runStatus(s) {
  const kind = {succeeded: 'done', failed: 'bad', running: 'live', submitted: 'warn', cancelled: 'off', interrupted: 'bad',
    lost: 'bad', unknown: 'bad', cancelling: 'warn'}[s] || 'neutral';
  return chip(kind, RUN_STATUS[s] || s || '—');
}
/** 子系统状态：色块与进度条、图例同色（各状态颜色见 base.css .seg-*），文字用中性色 */
export function moduleChip(s) {
  return html`<span class="chip chip-mod"><i class="sw seg-${s}" aria-hidden="true"></i><span>${MODULE_STATUS[s] || s}</span></span>`;
}
export function emptyState(title, body = '', kind = 'info') {
  return html`<div class="empty empty-${kind}">${icon(kind === 'wait' ? 'clock' : kind === 'bad' ? 'alert' : 'info')}<div><b>${title}</b>${body ? html`<p>${body}</p>` : ''}</div></div>`;
}
export function errorBox(e, what = '读取失败') {
  const missing = e && e.status === 410;
  return html`<div class="errbox">${icon('alert')}<div><b>${missing ? '实验文件缺失或损坏' : what}</b><p>${(e && e.message) || String(e)}</p></div></div>`;
}
/** 说明气泡：点击或聚焦显示（全局委托，见 bindTips） */
export function tip(text, label = '说明') {
  return html`<button type="button" class="tip" aria-label="${label}" data-tip="${text}">${icon('info')}</button>`;
}
/** 追溯入口：主视图不显示 ID，点击进入开发者区 */
export function trace(href, label = '追溯') {
  return html`<a class="trace" href="${href}" title="在开发者工具中查看原始记录">${icon('code')}<span>${label}</span></a>`;
}
/* 过期与依据：作废、命名版本前移、不可追溯是三回事，说法分开，不混成一个“过期” */
/** 一条原因 → 一句话。ids：写出产物编号（开发者区；主视图不写编号） */
export function staleReason(r, ids = false) {
  if (r.type === 'invalidated') return `${r.self ? '本身' : `上游产物${ids ? ` ${r.artifact_id} ` : ''}`}已作废：${r.reason || '没有写理由'}`;
  if (r.type === 'ref_advanced') return `命名版本 ${r.ref} 已从 v${r.used_version} 前移到 v${r.head_version}（没有作废）`;
  return r.reason || '';
}
/** 一份报告或产物 → 状态标记 [{kind, text, help}]（交给 markChip），没有过期时是空的 */
export function staleMarks({staleness, untraceable} = {}, ids = false) {
  const why = t => [...new Set((staleness || []).filter(r => r.type === t).map(r => staleReason(r, ids)))].join('；');
  const dead = why('invalidated'), moved = why('ref_advanced');
  return [dead && {kind: 'bad', text: '已作废', help: dead},
    untraceable && {kind: 'warn', text: '不可追溯', help: '报告没有登记上游血缘：它用到的产物作废了，也传不到这里'},
    moved && {kind: 'info', text: '命名版本前移', help: moved}].filter(Boolean);
}
/** 研究记录的依据 → 状态标记 {kind, text, help}：待复核、不可追溯、依据有新版本；没有依据，或者都有效时是 null。
    只说依据，条目原来的状态与结论照常显示 */
export function evidenceMark(st) {
  const kind = {needs_review: 'bad', untraceable: 'warn', newer_version: 'info'}[(st || {}).status];
  if (!kind) return null;
  const why = (st.details || []).filter(d => !d.replaced).flatMap(d => (d.reasons || []).map(r => staleReason(r)));
  return {kind, text: st.label, help: [...new Set(why)].join('；')};
}
export const markChip = k => (k ? chip(k.kind, k.text, k.help) : '');
/** 前后对比数字：a → b（相对变化按方向着色，并附文字“降低 / 提高”） */
export function delta(a, b, sense = -1, {pctDigits = 0} = {}) {
  const c = fmt.change(a, b);
  if (c === null) return html`<span class="delta delta-none">—</span>`;
  const good = sense === 0 || c === 0 ? null : sense * c > 0;
  const word = c < 0 ? '降低' : c > 0 ? '提高' : '持平';
  return html`<span class="delta ${good === null ? '' : good ? 'delta-good' : 'delta-bad'}">${word} ${fmt.pct(Math.abs(c), pctDigits)}</span>`;
}
/** 细分段条（总数中各状态占比），附图例 */
export function segBar(parts, {total, label = ''} = {}) {
  const sum = total ?? parts.reduce((s, p) => s + (p.value || 0), 0);
  if (!sum) return html`<div class="segbar empty" aria-label="${label}：无数据"></div>`;
  const segs = parts.filter(p => p.value > 0).map(p => html`<span class="seg seg-${p.key}" style="flex:${p.value} 1 0" title="${p.label} ${p.value}/${sum}"></span>`);
  const aria = parts.filter(p => p.value > 0).map(p => `${p.label} ${p.value}`).join('，');
  return html`<div class="segbar" role="img" aria-label="${label}：${aria}，共 ${sum}">${segs}</div>`;
}
export function meter(used, total, {warnAt = 0.8} = {}) {
  if (!isNum(used) || !isNum(total) || total <= 0) return html`<div class="meter"></div>`;
  const r = Math.min(1, used / total);
  return html`<div class="meter ${r >= 1 ? 'meter-full' : r >= warnAt ? 'meter-warn' : ''}" role="img" aria-label="已用 ${used} / ${total}"><b style="width:${(r * 100).toFixed(1)}%"></b></div>`;
}

/* ---------------------------------------------------------------- 浮层：说明气泡、抽屉、提示 */
let tipEl = null;
export function bindTips() {
  if (tipEl) return;
  tipEl = document.createElement('div');
  tipEl.className = 'tip-pop';
  tipEl.id = 'tipPop';
  tipEl.setAttribute('role', 'tooltip');
  tipEl.hidden = true;
  document.body.appendChild(tipEl);
  const show = b => {
    tipEl.textContent = b.dataset.tip || '';
    tipEl.hidden = false;
    const r = b.getBoundingClientRect(), w = Math.min(320, window.innerWidth - 24);
    tipEl.style.maxWidth = w + 'px';
    const tw = tipEl.offsetWidth, th = tipEl.offsetHeight;
    let x = r.left + r.width / 2 - tw / 2, y = r.bottom + 8;
    x = Math.max(12, Math.min(window.innerWidth - tw - 12, x));
    if (y + th > window.innerHeight - 8) y = r.top - th - 8;
    tipEl.style.left = x + 'px'; tipEl.style.top = (y + window.scrollY) + 'px';
    b.setAttribute('aria-expanded', 'true');
    b.setAttribute('aria-describedby', 'tipPop');
  };
  const hide = () => {
    tipEl.hidden = true;
    $$('.tip[aria-expanded="true"]').forEach(b => { b.setAttribute('aria-expanded', 'false'); b.removeAttribute('aria-describedby'); });
  };
  document.addEventListener('click', e => {
    const b = e.target.closest('.tip');
    if (b) { e.preventDefault(); if (b.getAttribute('aria-expanded') === 'true') hide(); else { hide(); show(b); } return; }
    if (!e.target.closest('.tip-pop')) hide();
  });
  // 聚焦即显示只给键盘用户：Chrome 里鼠标按下会先让按钮获得焦点，若这时就显示，紧接着的 click 会把气泡收起，
  // 鼠标点一次反而看不到内容。鼠标交给上面的 click 切换（第一次点显示，再点收起）
  const viaKeyboard = el => { try { return el.matches(':focus-visible'); } catch { return true; } };
  document.addEventListener('focusin', e => { const b = e.target.closest && e.target.closest('.tip'); if (b && viaKeyboard(b)) show(b); });
  document.addEventListener('focusout', e => { if (e.target.closest && e.target.closest('.tip')) hide(); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') hide(); });
  window.addEventListener('scroll', hide, {passive: true});
}

/** 同一时间只有一个抽屉：再次打开时替换上一个（先移除它的 Esc 监听）。
    被替换的抽屉，其 close() 不再生效，免得关掉新抽屉。 */
let drawerCur = null;   // {onKey, prev}
export function openDrawer(title, body, {wide = false} = {}) {
  const root = $('#drawerRoot');
  let prev = document.activeElement;
  if (drawerCur) {
    document.removeEventListener('keydown', drawerCur.onKey);
    if (drawerCur.onRoute) window.removeEventListener('hashchange', drawerCur.onRoute);
    if (drawerCur.restore) drawerCur.restore();
    // 焦点在被替换的抽屉里（或已丢失）：关闭新抽屉时回到上一个抽屉打开前的位置
    if (!prev || prev === document.body || root.contains(prev)) prev = drawerCur.prev;
    drawerCur = null;
  }
  root.innerHTML = String(html`<div class="scrim" data-close></div><aside class="drawer ${wide ? 'wide' : ''}" role="dialog" aria-modal="true" aria-labelledby="drawerTitle">
    <header><h2 id="drawerTitle">${title}</h2><button class="icon-btn" data-close aria-label="关闭">${icon('x')}</button></header><div class="drawer-body"></div></aside>`);
  const bodyEl = $('.drawer-body', root);
  setHTML(bodyEl, body);
  const me = {prev, onKey: null};
  // 打开期间背景不可交互（读屏与 Tab 都进不去），页面不随滚轮滚动
  const bg = ['.top', '#main', 'footer.foot'].map(q => $(q)).filter(Boolean);
  bg.forEach(el => el.setAttribute('inert', ''));
  document.documentElement.classList.add('drawer-open');
  const restore = () => { bg.forEach(el => el.removeAttribute('inert')); document.documentElement.classList.remove('drawer-open'); };
  const close = () => {
    if (drawerCur !== me) return;   // 已关闭，或已被新抽屉替换
    drawerCur = null;
    root.innerHTML = '';
    document.removeEventListener('keydown', onKey);
    window.removeEventListener('hashchange', onRoute);
    restore();
    if (prev && prev.focus && prev.isConnected) prev.focus();
  };
  // Esc 关闭；Tab 在抽屉内循环（焦点陷阱）
  const onKey = e => {
    if (e.key === 'Escape') { close(); return; }
    if (e.key !== 'Tab') return;
    const box = $('.drawer', root);
    const f = box ? $$('a[href], button:not([disabled]), input, select, textarea, [tabindex]:not([tabindex="-1"])', box).filter(x => x.offsetParent !== null) : [];
    if (!f.length) return;
    const first = f[0], last = f[f.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  };
  const onRoute = () => close();     // 后退或切换工作区时关闭，避免旧抽屉盖在新页面上
  me.onKey = onKey; me.onRoute = onRoute; me.restore = restore; me.close = close;
  drawerCur = me;
  document.addEventListener('keydown', onKey);
  window.addEventListener('hashchange', onRoute);
  $$('[data-close]', root).forEach(x => x.addEventListener('click', close));
  $('.drawer [data-close]', root).focus();
  return {body: bodyEl, close};
}

/** 关闭当前抽屉（没有打开时什么也不做），焦点回到打开前的位置。app.js 在每次路由开始时先调用它：
    页面重绘前抽屉已关、背景已恢复，页面按自己的规则安放焦点（不必各自再写一遍“先关抽屉”） */
export function closeDrawer() { if (drawerCur && drawerCur.close) drawerCur.close(); }

let toastT = 0;
export function toast(msg) {
  const t = $('#toast');
  t.textContent = msg; t.classList.add('show');
  clearTimeout(toastT); toastT = setTimeout(() => t.classList.remove('show'), 2600);
}

/* ---------------------------------------------------------------- 杂项 */
export const reducedMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;
/** 页面头：一句话说明本页回答什么 */
export function pageHead(title, lede, extra = '') {
  return html`<header class="page-head"><div><h1>${title}</h1>${lede ? html`<p class="lede">${lede}</p>` : ''}</div>${extra ? html`<div class="page-head-extra">${extra}</div>` : ''}</header>`;
}
export function section(title, body, {id = '', note = '', actions = ''} = {}) {
  return html`<section class="sec" ${id ? raw(`id="${esc(id)}"`) : ''}><div class="sec-head"><h2>${title}</h2>${note ? html`<p class="sec-note">${note}</p>` : ''}${actions ? html`<div class="sec-actions">${actions}</div>` : ''}</div>${body}</section>`;
}
/** 任务阻塞原因 → 人话（取第一条主要原因） */
export function blockedText(t) {
  const b = (t && t.blocked_by) || [];
  if (!b.length) return '';
  if (b.some(x => /多指|URDF|灵巧手/.test(x))) return '等待多指手模型接入';
  if (b.some(x => /控制器|Mimic/.test(x))) return '等待控制器接入';
  if (b.some(x => /观测|位姿|接触/.test(x))) return '等待观测接入';
  return '等待前置条件';
}
/** 阈值行 → 人话（含接触类任务的草案指标）。弧度按度显示；ms / s / mm / deg 换成符号，count、bool、ratio 不写单位，
    其他单位原样附在数值后；未收录的指标保留原键；没有数值时只写“—”，不补数 */
const THRESHOLD_NAME = {rmse_rad: '跟踪误差', lag_ms: '响应滞后', max_err_rad: '最大误差', limit_violations: '关节越界次数',
  hold_s: '保持时长', slip_mm: '滑移距离', drop: '掉落', final_pos_err_mm: '末态位置误差', rotation_deg: '转角', off_axis_deg: '轴外偏差'};
export const THRESHOLD_OP = {'<': '<', '<=': '≤', '>': '>', '>=': '≥', '==': '='};
const THRESHOLD_UNIT = {ms: ' ms', s: ' s', mm: ' mm', deg: '°', count: '', bool: '', ratio: ''};
/** 阈值的运算符与数值部分（“< 2.0°”“< 20 ms”），不带指标名；弧度按度、一位小数 */
export function thresholdValue(h) {
  if (!h) return '';
  const op = THRESHOLD_OP[h.op] || h.op || '';
  let v;
  if (!isNum(h.value)) v = '—';
  else if (h.unit === 'rad') v = fmt.deg(h.value, 1);
  else v = fmt.n(h.value) + (Object.hasOwn(THRESHOLD_UNIT, h.unit) ? THRESHOLD_UNIT[h.unit] : h.unit ? ' ' + h.unit : '');
  return `${op} ${v}`;
}
export function thresholdText(h) {
  if (!h) return '';
  if (h.metric === 'drop' && h.op === '==' && h.value === 0) return '不掉落';
  return `${THRESHOLD_NAME[h.metric] || h.metric} ${thresholdValue(h)}`;
}
