/* 二维运动学示意（共享）：侧视三节手指，由当前时刻的仿真关节角 q_obs(mcp, pip, dip) 驱动。
   正角度向掌侧弯曲（图中向下）。校准前灰色、校准后亮绿；目标只规定 MCP/PIP，用虚线画前两节。
   这是由读数驱动的示意，不是仿真画面——目标环境不提供画面。
   用法：const sk = makeSketch(host, kin, tpl, episodes, {labels}); new Replay(..., {onSeek: (t, i, rp) => sk.update(t, rp)}) */
import {fmt, html, raw, setHTML} from './core.js';
import {C} from './replay.js';

const SK_W = 320, SK_H = 232;     // 画布（像素坐标）
const nearest = (arr, v) => {
  let lo = 0, hi = (arr || []).length - 1;
  if (hi < 0) return -1;
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (arr[m] < v) lo = m; else hi = m; }
  return Math.abs(arr[lo] - v) <= Math.abs(arr[hi] - v) ? lo : hi;
};

/**
 * host：容器（建议带 .kin 类）；kin：{links_m: [L1, L2, L3]}（来自 /api/lab 的 kinematics[模板]）；tpl：模板名（无几何时用于说明）；
 * episodes：pairEpisodes() 的结果（用于在标题里写“种子 · 回合”）；opts.labels：{before, after} 图例文字；opts.compact：省去读数表。
 */
export function makeSketch(host, kin, tpl, episodes, {labels = {before: '校准前控制器', after: '校准后控制器'}, compact = false} = {}) {
  const L = (kin && kin.links_m) || [];
  const labelOf = new Map((episodes || []).map(e => [e.key, e.label]));
  const joint = (k, cls) => `<circle class="${cls}" data-k="${k}" r="${cls === 'kin-jr' ? 3.2 : 2.4}" visibility="hidden"/>`;
  const svg = `<svg class="kin-svg" viewBox="0 0 ${SK_W} ${SK_H}" role="img" aria-label="侧视三节手指示意：虚线为目标姿态（只含 MCP 与 PIP），灰色为${labels.before}，亮绿为${labels.after}">
    <rect class="kin-base" rx="4" visibility="hidden"/>
    <polyline class="kin-limb" data-k="b" stroke="${C.before}" stroke-width="10"/>
    <polyline class="kin-limb" data-k="a" stroke="${C.after}" stroke-width="5"/>
    ${joint('b', 'kin-j')}${joint('b', 'kin-j')}${joint('a', 'kin-j')}${joint('a', 'kin-j')}
    <polyline class="kin-ref" stroke="${C.target}" stroke-width="2" stroke-dasharray="5 4"/>
    ${joint('r', 'kin-jr')}${joint('r', 'kin-jr')}
    <circle class="kin-root" r="4.5" visibility="hidden"/></svg>`;
  host.classList.add('kin');
  setHTML(host, html`
    <div class="kin-head"><h3>二维运动学示意</h3><output class="kin-when"></output></div>
    <ul class="legend kin-legend">
      <li><i class="key dash" style="--c:${C.target}"></i>目标（只规定 MCP/PIP）</li>
      <li><i class="key" style="--c:${C.before}"></i>${labels.before}</li>
      <li><i class="key" style="--c:${C.after}"></i>${labels.after}</li>
    </ul>
    <div class="kin-stage">${raw(svg)}<p class="kin-msg">${kin ? '载入轨迹…' : `没有 ${tpl || '这个模型'} 的几何参数，无法画示意。`}</p></div>
    ${compact ? '' : html`<table class="kin-read">
      <caption class="sr-only">当前时刻的关节角（度）</caption>
      <thead><tr><th scope="col"><span class="sr-only">姿态</span></th><th scope="col">MCP</th><th scope="col">PIP</th><th scope="col">DIP</th></tr></thead>
      <tbody>
        <tr data-k="r"><th scope="row"><i class="key dash" style="--c:${C.target}"></i>目标</th><td>—</td><td>—</td><td title="参考轨迹没有 DIP">—</td></tr>
        <tr data-k="b"><th scope="row"><i class="key" style="--c:${C.before}"></i>校准前</th><td>—</td><td>—</td><td>—</td></tr>
        <tr data-k="a"><th scope="row"><i class="key" style="--c:${C.after}"></i>校准后</th><td>—</td><td>—</td><td>—</td></tr>
      </tbody></table>`}
    <p class="note kin-cap">由仿真关节角驱动的示意，不是仿真画面；目标环境不提供画面。侧视，角度为正时手指向掌侧弯曲（图中向下）；目标只规定 MCP 和 PIP，参考轨迹不含 DIP。</p>`);
  const el = host.querySelector('svg');
  const stage = host.querySelector('.kin-stage'), msg = host.querySelector('.kin-msg'), when = host.querySelector('.kin-when');
  const limb = {b: el.querySelector('.kin-limb[data-k="b"]'), a: el.querySelector('.kin-limb[data-k="a"]'), r: el.querySelector('.kin-ref')};
  const joints = {b: [...el.querySelectorAll('.kin-j[data-k="b"]')], a: [...el.querySelectorAll('.kin-j[data-k="a"]')], r: [...el.querySelectorAll('.kin-jr')]};
  const cells = {r: [...host.querySelectorAll('tr[data-k="r"] td')], b: [...host.querySelectorAll('tr[data-k="b"] td')], a: [...host.querySelectorAll('tr[data-k="a"] td')]};
  const base = el.querySelector('.kin-base'), root = el.querySelector('.kin-root');
  let cur = null, dead = !kin || L.length < 2;
  stage.classList.add('is-empty');

  // 正向运动学（米；x 向右、y 向下）：逐节累加关节角
  const chain = q => {
    const pts = [[0, 0]];
    let ang = 0, x = 0, y = 0;
    for (let i = 0; i < L.length && i < q.length; i++) {
      if (!fmt.isNum(q[i])) break;
      ang += q[i]; x += L[i] * Math.cos(ang); y += L[i] * Math.sin(ang); pts.push([x, y]);
    }
    return pts;
  };
  const pick = (g, key) => ['mcp', 'pip', 'dip'].map(ch => { const s = g && (g.series || []).find(x => x.key === key && x.channel === ch); return s ? s.values : null; });
  function prepare(g) {
    if (cur && cur.gb === g.before && cur.ga === g.after) return cur;
    const B = pick(g.before, 'q_obs'), A = pick(g.after, 'q_obs');
    let R = pick(g.before, 'reference'), rg = g.before;
    if (!R[0] && !R[1]) { R = pick(g.after, 'reference'); rg = g.after; }
    R = [R[0], R[1]];                                              // 目标只规定 MCP/PIP
    const L1 = L[0];
    let x0 = -0.6 * L1, x1 = 0.2 * L1, y0 = -0.3 * L1, y1 = 0.3 * L1;   // 掌（示意块）
    const grow = q => chain(q).forEach(([x, y]) => { x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y); });
    [[B, g.before], [A, g.after], [R, rg]].forEach(([Q, grp]) => { if (grp && grp.t) for (let i = 0; i < grp.t.length; i++) grow(Q.map(v => (v ? v[i] : null))); });
    const pad = 16, w = x1 - x0, h = y1 - y0;
    const s = Math.min((SK_W - 2 * pad) / w, (SK_H - 2 * pad) / h);
    const ox = pad + (SK_W - 2 * pad - w * s) / 2 - x0 * s, oy = pad + (SK_H - 2 * pad - h * s) / 2 - y0 * s;
    const map = ([x, y]) => [ox + x * s, oy + y * s];
    const [bx, by] = map([-0.6 * L1, -0.22 * L1]);
    base.setAttribute('x', bx.toFixed(1)); base.setAttribute('y', by.toFixed(1));
    base.setAttribute('width', (0.6 * L1 * s).toFixed(1)); base.setAttribute('height', (0.44 * L1 * s).toFixed(1));
    const [rx, ry] = map([0, 0]);
    root.setAttribute('cx', rx.toFixed(1)); root.setAttribute('cy', ry.toFixed(1));
    base.setAttribute('visibility', 'visible'); root.setAttribute('visibility', 'visible');
    cur = {gb: g.before, ga: g.after, rg, B, A, R, map};
    return cur;
  }
  const draw = (k, pts) => {
    const px = pts.map(cur.map);
    limb[k].setAttribute('points', px.length > 1 ? px.map(p => p[0].toFixed(1) + ',' + p[1].toFixed(1)).join(' ') : '');
    joints[k].forEach((c, j) => {
      // 手指：只在中间关节（PIP、DIP）画点；目标：标出 PIP 与第二节末端
      const p = px[j + 1], interior = k === 'r' ? !!p : px.length > j + 2;
      if (p && interior) { c.setAttribute('cx', p[0].toFixed(1)); c.setAttribute('cy', p[1].toFixed(1)); c.setAttribute('visibility', 'visible'); }
      else c.setAttribute('visibility', 'hidden');
    });
  };
  const show = (k, q) => (cells[k] || []).forEach((td, j) => { if (k === 'r' && j === 2) return; td.textContent = fmt.isNum(q[j]) ? fmt.deg(q[j], 1) : '—'; });
  return {
    update(tv, rp) {
      if (dead) return;
      const g = rp && rp.groups ? rp.groups() : null;
      if (!g || !g.before || !g.after) return;
      const c = prepare(g);
      const ib = nearest(g.before.t, tv), ia = nearest(g.after.t, tv), ir = c.rg === g.after ? ia : ib;
      const qb = c.B.map(v => (v ? v[ib] : null)), qa = c.A.map(v => (v ? v[ia] : null)), qr = c.R.map(v => (v ? v[ir] : null));
      draw('b', chain(qb)); draw('a', chain(qa)); draw('r', chain(qr));
      show('b', qb); show('a', qa); show('r', qr);
      when.textContent = [labelOf.get(g.episode), `t = ${fmt.isNum(tv) ? tv.toFixed(2) : '—'} s`].filter(Boolean).join(' · ');
      if (stage.classList.contains('is-empty')) { stage.classList.remove('is-empty'); msg.hidden = true; }
    },
    message(text) { if (!stage.classList.contains('is-empty') && !dead) return; dead = true; msg.textContent = text; msg.hidden = false; stage.classList.add('is-empty'); },
  };
}
