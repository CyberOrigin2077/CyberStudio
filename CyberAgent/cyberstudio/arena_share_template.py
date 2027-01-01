"""Static inline viewer included with Python packages and source checkouts."""

TEMPLATE = r'''<!doctype html>
<html lang="@LANG@">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; base-uri 'none'; form-action 'none'; script-src 'sha256-@SCRIPT_HASH@' blob:; style-src 'unsafe-inline'; img-src data: blob:; connect-src blob: data:">
<title>CyberStudio · Wuji Hand 2.2</title>
<style>
*{box-sizing:border-box} [hidden]{display:none!important}
:root{color-scheme:dark;--ink:#f0f7f3;--muted:#9bb2aa;--green:#72efb3;--border:#243a34}
body{margin:0;color:var(--ink);background:radial-gradient(ellipse at 25% 0%,#0d231b,#060d0b 60%);font:15px/1.48 system-ui,sans-serif;min-height:100vh}
main{width:min(1100px,94%);margin:auto;padding:clamp(12px,3vh,30px) 0 30px}
header,.bar,.intro,.strip,.controls,.summary,.links,.meta{display:flex;align-items:center;gap:12px}
header,.intro,.strip,.bar{justify-content:space-between}
header{padding:2px 0 17px;border-bottom:1px solid var(--border)}
header strong{font-size:18px;letter-spacing:-.6px}
header strong:before{content:"";display:inline-block;height:12px;width:12px;vertical-align:baseline;border-radius:50%;background:var(--green);box-shadow:0 0 16px #67f5a666;margin-right:10px}
h1,h2,p{margin:0}h1{font-size:clamp(22px,3vw,34px);letter-spacing:-.035em}
.intro{padding:17px 0;gap:16px;flex-wrap:wrap}
.intro div{min-width:0}#author{color:var(--muted);overflow-wrap:anywhere;font-size:14px}
.meta{font-size:13px;color:var(--muted);flex-wrap:wrap}
button,a{cursor:pointer;font:inherit;color:inherit;text-decoration:none;border:1px solid var(--border);background:#11241d;display:inline-flex;align-items:center;justify-content:center;padding:8px 16px;border-radius:9px}
button:hover,a:hover{border-color:var(--green)}#download{background:var(--green);color:#002315;font-weight:650}
#lang,#play{padding:6px 11px}#lang{font-size:13px}
article{border:1px solid #314840;border-radius:18px;overflow:hidden;background:#0a1512;box-shadow:0 14px 36px #0003}
.stage{position:relative}#view{height:clamp(300px,54vh,660px);width:100%}
#loading{position:absolute;inset:0;display:grid;place-content:center;color:var(--muted);padding:20px}
.strip{position:absolute;top:0;left:0;right:0;align-items:flex-start;pointer-events:none;padding:14px}
#badge,#condition{border:1px solid #ffffff12;background:#07120fd9;padding:6px 12px;border-radius:12px;font-size:13px;backdrop-filter:blur(8px)}
#condition{color:#c5dbd2;line-height:1.7}
#badge{font-weight:650;flex-shrink:0}
.controls{border-block:1px solid var(--border);padding:10px 16px}
#play{width:40px;height:36px;color:var(--green);flex-shrink:0}
#seek{flex:1;min-width:20px;accent-color:var(--green);cursor:pointer}
time{font:13px ui-monospace,monospace;color:#cde1d7}
#tip{font-size:12px;color:var(--muted)}
.summary{gap:0;display:grid;grid-template-columns:repeat(4,1fr);padding:17px 0}
.summary div{text-align:center;border-right:1px solid var(--border)}.summary div:last-child{border:none}
.summary b,.summary span{display:block}.summary b{font-size:clamp(18px,2.4vw,26px);font-variant-numeric:tabular-nums;letter-spacing:-.03em}
.summary span,footer{color:var(--muted);font-size:13px}
.summary .focus b{color:var(--green)}
footer{margin-top:16px}summary{cursor:pointer;padding:4px 0} pre{max-height:320px;overflow:auto;background:#0a1512;padding:18px;border:1px solid var(--border);border-radius:12px;tab-size:4;font:13px/1.6 ui-monospace,monospace;color:#cee9da;direction:ltr}
#licenses{white-space:pre-wrap;overflow-wrap:anywhere}#source{margin-top:16px}#hint{margin-top:6px}
@media(max-width:680px){body{font-size:14px}main{width:94%}header strong{font-size:16px}header .meta{gap:6px;font-size:11px}#tip{display:none}
.intro{padding:13px 0;gap:8px}.links{gap:8px}.links>*{padding:7px 12px}#condition,#badge{font-size:11px;padding:4px 8px}.strip{gap:5px;padding:8px}
.summary{grid-template-columns:repeat(2,1fr);row-gap:16px}.summary div:nth-child(2){border:none}
.controls{padding:8px;gap:8px}time{font-size:11px}#view{height:clamp(280px,43vh,440px)}}
</style>
<main>
<header><strong>CyberStudio</strong><div class="meta">Wuji Hand 2.2 <button id="lang">EN</button></div></header>
<section class="intro"><div><h1 id="title"></h1><p id="author"></p></div>
<div class="links"><button id="open" aria-expanded="false" aria-controls="source"></button><a id="download" download="policy.py"></a></div></section>
<article>
<div class="stage"><div id="view"></div><div id="loading" role="status"></div>
<div class="strip"><span id="condition"></span><span id="badge"></span></div></div>
<div class="controls">
<button id="play" disabled><svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor"><path id="icon" d="M5 3L21 12L5 21Z"/></svg></button>
<time id="clock">0.0 s</time><input type="range" step="0.01" value="0" min="0" max="4" id="seek" disabled><span id="tip"></span>
</div>
<div class="summary" id="summary"></div>
</article>
<section id="source" hidden><pre id="code"></pre></section>
<footer><p id="hint"></p><details><summary id="credit"></summary><pre id="licenses"></pre></details></footer>
</main>
<script type="application/json" id="modules">@MODULES@</script>
<script type="application/json" id="files">@ASSETS@</script>
<script type="application/octet-stream" id="record">@RECORD@</script>
<script>
'use strict';
const $=id=>document.getElementById(id);
const bytes=x=>Uint8Array.from(atob(x),c=>c.charCodeAt(0));
const decode=x=>new TextDecoder().decode(bytes(x));
const rec=JSON.parse(decode($('record').textContent)),trial=rec.test;
const files=JSON.parse($('files').textContent);
window.clipAsset=key=>bytes(files[key]);
let zh=document.documentElement.lang==='zh',player=null,playing=false,started=0,frame=0,pos=0;
const duration=trial.stopped_s!=null?Math.max(0,Math.floor((Math.round(trial.stopped_s*100)-1)/4)*.04):4;
const t=(a,b)=>zh?a:b;
const put=(key,value)=>{$(key).textContent=value};
const name=(el,s)=>{el.title=s;el.setAttribute('aria-label',s)};
function label(){
  const end=pos>=duration;
  name($('play'),playing?t('暂停','Pause'):end?t('重播','Replay'):t('播放','Play'));
  $('icon').setAttribute('d',playing?'M5 3H10V21H5ZM14 3H19V21H14Z':end?'M12 3a9 9 0 1 1-8.8 11h3.1A6 6 0 1 0 8 7.5l3 3H2V1.5l3.8 3.8A9 9 0 0 1 12 3Z':'M5 3L21 12L5 21Z');
}
function language(){
  document.documentElement.lang=zh?'zh':'en';
  const thing=t(rec.obj.name_zh,rec.obj.name);
  document.title=thing+' · CyberStudio';
  put('lang',zh?'EN':'中文');
  put('title',t(thing+' · 抓取挑战',thing+' · Grasp challenge'));
  const author=rec.kind==='baseline'?t('入门示例','Starter policy'):
    rec.kind==='reference'?t('Codex · 四指托握','Codex · Four-finger grip'):rec.name;
  put('author',author+' · '+t('仿真回放','Simulation replay'));
  put('open',$('source').hidden?t('查看程序','View code'):t('收起程序','Hide code'));
  put('download',t('下载程序 ↓','Download code ↓'));
  put('condition',t('摩擦系数 ','Friction ')+trial.pad_friction+' · '+t('质量 ','Mass ')+(trial.mass??1)+'× · '+t('偏移 ','Offset ')+trial.start_mm.join(', ')+' mm');
  const outcome={'lost while lifting':t('抬升时脱手','Dropped'),'table contact':t('触桌','Touched table'),'low lift':t('抬升不足','Low lift'),'moves in the hand':t('手中滑移','Slipped'),'unstable':t('仿真中断','Interrupted')};
  put('badge',trial.held?t('持稳','Held'):outcome[trial.stage]||t('未抓住','Missed'));
  $('badge').style.color=trial.held?'#72efb3':'#ffb998';
  name($('seek'),t('回放进度','Seek'));
  put('tip',t('拖动旋转 · 滚轮缩放','Drag to orbit · Scroll to zoom'));
  const count=s=>s?s.held+' / '+s.trials:'—';
  const stats=[[t('程序大小','Program size'),new TextEncoder().encode(rec.source).length.toLocaleString('en-US')+' B'],
    rec.transfer?[t('此物体持稳','Holds on this object'),count(rec.transfer),true]:
      [t('常规持稳','Standard holds'),count(rec.score),!rec.stress],
    rec.transfer?[t('本次最高抬升','Peak lift this trial'),Number.isFinite(trial.peak_mm)?trial.peak_mm.toFixed(1)+' mm':'—']:
      [t('变质量持稳','Variable mass'),count(rec.robust),rec.stress],
    [t('通过物体','Objects passed'),rec.coverage?rec.coverage.cleared+' / '+rec.coverage.objects:'—']];
  $('summary').replaceChildren(...stats.map(([k,v,f])=>{
    const box=document.createElement('div'),b=document.createElement('b'),s=document.createElement('span');
    b.textContent=v;s.textContent=k;if(f)box.className='focus';box.append(b,s);return box;
  }));
  put('credit',t('来源和许可','Credits and licenses'));
  const series=rec.transfer?t('多物体测试','Object coverage'):rec.stress?t('变质量','Variable mass'):t('常规','Standard');
  put('hint',series+t(' · 第 ',' · Trial ')+rec.number+(rec.transfer?
    t(' 次。4 次中至少持稳 3 次，算通过这个物体。',' · Hold at least 3 of 4 times to pass this object.'):
    t(' 次。拿起物体，离开桌面持稳 1 秒。',' · Lift and hold clear of the table for one second.')));
  if(!player)put('loading',t('加载三维回放…','Loading 3D replay…'));
  label();
}
$('lang').onclick=()=>{zh=!zh;language()};
$('open').onclick=()=>{
  $('source').hidden=!$('source').hidden;
  $('open').setAttribute('aria-expanded',String(!$('source').hidden));
  language();
  if(!$('source').hidden)$('source').scrollIntoView({block:'nearest'});
};
put('code',rec.source);put('licenses','CyberStudio, by CyberOrigin · https://github.com/CyberOrigin2077/CyberStudio\n\n'+rec.notices);
$('download').href=URL.createObjectURL(new Blob([rec.source],{type:'application/octet-stream'}));
function seek(seconds){
  pos=Math.min(duration,Math.max(0,seconds));
  $('seek').value=pos;
  put('clock',pos.toFixed(1)+' / '+duration.toFixed(1)+' s');
  player.seek(pos);
}
function tick(now){
  if(!playing)return;
  const seconds=(now-started)/1000;
  if(seconds-pos>=.039||seconds>=duration)seek(seconds);
  if(pos>=duration)toggle(false);else frame=requestAnimationFrame(tick);
}
function toggle(on){
  cancelAnimationFrame(frame);
  playing=on;
  if(on){if(pos>=duration)seek(0);started=performance.now()-pos*1000;frame=requestAnimationFrame(tick)}
  label();
}
$('play').onclick=()=>toggle(!playing);
$('seek').oninput=()=>{toggle(false);seek(+$('seek').value);label()};
document.addEventListener('visibilitychange',()=>{if(document.hidden)toggle(false)});
language();
async function load(){
  const modules=JSON.parse($('modules').textContent),urls={};
  for(const [file,source] of Object.entries(modules)){
    const base=new URL(file,'https://offline.invalid/');
    const code=decode(source).replace(/'(\.\.?\/[^'\n]+\.js)'/g,(literal,p)=>{
      const resolved=urls[new URL(p,base).pathname.slice(1)];
      if(!resolved)throw Error('Missing module');
      return "'"+resolved+"'";
    });
    urls[file]=URL.createObjectURL(new Blob([code],{type:'text/javascript'}));
  }
  const replay=await import(urls['grasp-replay.js']);
  const state=new Uint8Array(20*101*33*4);
  state.set(bytes(rec.clip));
  async function mount(software){
    player?.dispose();
    player=await replay.createReplay($('view'),software);
    await player.setTrial(rec.obj,{base:rec.base,axis:rec.axis},0,state.buffer);
  }
  try{await mount(false)}catch{await mount(true)}
  $('loading').hidden=true;
  $('play').disabled=$('seek').disabled=false;
  $('seek').max=duration;
  const reduced=matchMedia('(prefers-reduced-motion: reduce)').matches;
  seek(reduced?duration:0);toggle(!reduced);
}
load().catch(()=>{put('loading',t('无法打开回放，仍可下载程序。','Replay unavailable. You can still download the code.'))});
</script>
</html>
'''
