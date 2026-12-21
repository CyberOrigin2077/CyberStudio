/* 资产库：登记过的机器人手、录像……。代理用 asset_register 登记的会自己出现在这里。数据：GET /api/library */
import {$$, api, chip, emptyState, errorBox, fmt, html, icon, pageHead, section, setHTML, toast} from '../core.js';

const LEDE = '登记过的机器人与素材。算法与评测不用动，换一个名字，就换了一只手、换了一段录像。';
const S = {seq: 0};
const file = id => `/api/artifacts/${encodeURIComponent(id)}/file`;

/** 这份资产的要点：有什么说什么，不补 */
export function facts(x) {
  const s = x.summary || {};
  return [s.hand && (s.hand === 'left' ? '左手' : '右手'), s.joints && `${s.joints} 个关节`, s.tendons ? '绳驱' : '', s.fingers && `${s.fingers.length} 根手指`,
    s.hand_length_mm && `手长 ${s.hand_length_mm} 毫米`, x.runs ? `${x.runs} 次运行用过` : '还没有用过'].filter(Boolean);
}

function card(x) {
  const video = String(x.media_type || '').startsWith('video/'), who = String(x.by || '').split('@')[1] || x.by, ref = `ref:${x.ref}`;
  const picture = video ? html`<video src="${file(x.artifact_id)}" controls muted preload="metadata"></video>`
    : x.picture ? html`<img src="${file(x.picture)}" alt="${x.name} 的预览图" loading="lazy">` : html`<span class="dim">没有图</span>`;
  return html`<article class="lb-card">
    <div class="lb-pic">${picture}</div>
    <header><h3>${(x.summary || {}).title || x.name}</h3>${x.shared ? chip('neutral', '公共') : chip('info', `${who} 登记`)}</header>
    <div class="lb-ref"><code>${ref}</code><button type="button" class="icon-btn" data-copy="${ref}" aria-label="复制引用">${icon('copy')}</button></div>
    <p>${facts(x).join(' · ')}</p>
    <p class="dim">${x.source ? html`来源：${x.source}；` : ''}许可：${x.license || '没有写'}；第 ${x.version} 版，${fmt.date(x.at)}</p></article>`;
}

export default {
  async render(root) {
    const seq = ++S.seq;
    let d;
    try { d = await api.get('library'); } catch (e) { if (seq === S.seq) setHTML(root, html`${pageHead('资产库', LEDE)}${errorBox(e)}`); return; }
    if (seq !== S.seq) return;
    const parts = d.kinds.map(k => section(k.title,
      k.items.length ? html`<div class="lb-cards">${k.items.map(card)}</div>` : emptyState('还没有', k.what),
      {note: `${k.items.length} 份。要加自己的，让代理登记：${k.what}`}));
    setHTML(root, html`${pageHead('资产库', LEDE)}${parts.length ? parts : emptyState('还没有可以登记的资产', '先取一份内容，见“开始”。')}`);
    $$('[data-copy]', root).forEach(b => b.addEventListener('click', async () => {
      try { await navigator.clipboard.writeText(b.dataset.copy); toast('已复制'); } catch { toast('复制失败，请手动选择文本'); }
    }));
  },
  destroy() { S.seq++; },
};
