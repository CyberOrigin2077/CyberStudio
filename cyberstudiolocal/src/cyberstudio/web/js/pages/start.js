/* 开始：新用户的第一页。取一份能直接跑的内容 → 接上代理 → 说一句话；下面是最近的研究与现在能做什么。数据：GET /api/start */
import {$, $$, api, chip, emptyState, errorBox, fmt, html, icon, pageHead, section, setHTML, toast} from '../core.js';

const LEDE = '真实的机器人算法、仿真与素材，在这里都是代理能调用的能力。接上 Claude Code 或 Codex，说一句话，看它做研究。';
const HOST = {codex: 'Codex', 'claude-code': 'Claude Code', antigravity: 'Antigravity'};
const S = {root: null, data: null, client: 'claude-code', seq: 0};

const copyable = (text, kind = '') => html`<div class="st-copy ${kind}"><code>${text}</code><button type="button" class="icon-btn" data-copy="${text}" aria-label="复制">${icon('copy')}</button></div>`;
const step = (n, done, title, body) => html`<li class="st-step${done ? ' done' : ''}"><span class="st-n">${done ? icon('check') : n}</span><div><h2>${title}</h2>${body}</div></li>`;

function providers(d) {
  return d.providers.map(p => html`<article class="st-card"><header><h3>${p.title || p.name}</h3>${p.ready ? chip('ok', '就绪') : chip('off', '还缺东西')}</header>
    <p>${p.summary || p.error || ''}</p>${p.ready || !p.todo.length ? '' : html`<p class="dim">还缺：${p.todo.map(t => t.name).join('、')}</p>${copyable(p.todo[0].hint)}`}</article>`);
}
function connect(d) {
  const c = d.clients.find(x => x.client === S.client) || d.clients[0];
  return html`<div class="seg-ctl" role="group" aria-label="哪一家">${d.clients.map(x => html`<button type="button" data-client="${x.client}" aria-pressed="${x.client === c.client}">${x.title}</button>`)}</div>
    ${c.add_command ? html`<p>在终端里执行一次：</p>${copyable(c.add_command)}` : html`<p>写进 ${c.file}：</p>${copyable(c.snippet, 'block')}`}
    ${d.seen.length ? html`<ul class="st-seen">${d.seen.map(s => html`<li>${icon('check')} ${HOST[s.host] || s.host_client || '没有报名字的客户端'}：${s.calls} 次调用，最近 ${fmt.ago(s.last)}</li>`)}</ul>` : html`<p class="dim">还没有代理来过。</p>`}`;
}
function draw() {
  const d = S.data, ready = d.providers.filter(p => p.ready), say = (ready.find(p => p.try) || d.providers.find(p => p.try) || {}).try;
  const stages = d.stages.map(s => ({...s, capabilities: s.capabilities.filter(c => c.id)})).filter(s => s.capabilities.length);
  setHTML(S.root, html`<div class="st-page">${pageHead('从这里开始', LEDE)}
    <ol class="st-steps">
      ${step(1, ready.length, '取一份能直接跑的内容', html`<div class="st-cards">${providers(d)}</div>`)}
      ${step(2, d.seen.length, '接上你的代理', connect(d))}
      ${step(3, d.segments.length, '说一句话', say ? html`<p>在代理里说，例如：</p>${copyable(say, 'say')}<p class="dim">它会自己找能力、提假设、做对照、下结论；在<a class="textlink" href="#process">科研过程</a>里看得见每一步。</p>` : html`<p class="dim">取好内容之后，这里会给一句可以直接说的话。</p>`)}
    </ol>
    ${d.segments.length ? section('最近的研究', html`<ul class="st-recent">${d.segments.map(s => html`<li><a href="#process/${encodeURIComponent(s.id)}"><b>${s.who.split('@')[1] || s.who}</b>${s.live ? chip('live', '进行中') : ''}<span class="dim">${fmt.date(s.first)} · ${s.calls} 次调用 · ${s.runs} 次运行 · ${s.comparisons} 次对照</span>${icon('chevron')}</a></li>`)}</ul>`) : ''}
    ${section('现在能做什么', stages.length ? html`<div class="st-stages">${stages.map(s => html`<div><h3>${s.name}</h3>${s.capabilities.map(c => html`<div class="st-cap"><b>${c.name}</b><ul>${c.providers.map(p => html`<li class="${p.ready ? '' : 'dim'}" title="${p.summary}"><code>${p.id}</code>${p.ready ? '' : ' 环境未就绪'}</li>`)}</ul></div>`)}</div>`)}</div>` : emptyState('还没有可用的能力', '先取一份内容。'), {note: '已登记的能力与它的实现，按从真实到仿真（R2S）、仿真里（S2S）、从仿真到真实（S2R）分'})}</div>`);
  $$('[data-copy]', S.root).forEach(b => b.addEventListener('click', async () => {
    try { await navigator.clipboard.writeText(b.dataset.copy); toast('已复制'); } catch { toast('复制失败，请手动选择文本'); }
  }));
  $$('[data-client]', S.root).forEach(b => b.addEventListener('click', () => { S.client = b.dataset.client; draw(); $(`[data-client="${S.client}"]`, S.root).focus(); }));
}

export default {
  async render(root) {
    const seq = ++S.seq;
    S.root = root;
    try { S.data = await api.get('start'); } catch (e) { if (seq === S.seq) setHTML(root, html`${pageHead('从这里开始', LEDE)}${errorBox(e)}`); return; }
    if (seq === S.seq) draw();
  },
  destroy() { S.seq++; S.root = null; },
};
