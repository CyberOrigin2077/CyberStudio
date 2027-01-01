window.CottagePlayer = (() => {
 const path={
  play:'M7 4L20 12L7 20Z',pause:'M8 5V19 M16 5V19',next:'M5 5L15 12L5 19Z M19 5V19',prev:'M19 5L9 12L19 19Z M5 5V19',
  swap:'M3 8h17l-5-5M21 16H4l5 5',full:'M4 9V4h5m6 0h5v5M4 15v5h5m6 0h5v-5',
  exit:'M9 4v5H4m11-5v5h5M9 20v-5H4m11 5v-5h5',close:'M5 5l14 14M5 19L19 5',
  loop:'M4 10V8a3 3 0 013-3h13l-3-3m3 3-3 3M20 14v2a3 3 0 01-3 3H4l3-3m-3 3 3 3',
  list:'M3 6h17M3 12h17M3 18h9m4-3 4 3-4 3',resize:'M5 12a7 7 0 1 1 2 5M5 6v6h6'
 };
 const icon=n=>'<svg aria-hidden="true" viewBox="0 0 24 24" fill="'+(['play','prev','next'].includes(n)?'currentColor':'none')+'" stroke="currentColor" stroke-width="'+(n==='pause'?4:1.9)+'" stroke-linejoin="round" stroke-linecap="round"><path d="'+path[n]+'"/></svg>';
 const locale=(zh,en)=>StudioLocale.lang==='zh'?zh:en;
 const stamp=v=>{const ticks=Math.round(v*10);return Math.floor(ticks/600)+':'+String(Math.floor(ticks/10)%60).padStart(2,'0')+'.'+ticks%10};
 function control(button,n,zh,en){
   const label=locale(zh,en);button.innerHTML=icon(n);button.title=label;button.setAttribute('aria-label',label);
 }
 function create(root, api){
  const bar=document.createElement('div');
  bar.className='transport-c';bar.dataset.noI18n='';
  bar.innerHTML='<button type="button" data-op="prev"></button><button type="button" data-op="play"></button><button type="button" data-op="next"></button><input type="range" min="0" max="10000" step="1" value="0"><output></output><button type="button" data-op="rate">1×</button><button type="button" data-op="full"></button>';
  root.append(bar);
  const btn=k=>bar.querySelector('[data-op="'+k+'"]'),slider=bar.querySelector('input'),clock=bar.querySelector('output');
  let rate=1, timer, pressed=false, wasPlaying=false;
  const show=()=>{root.classList.add('awake');clearTimeout(timer);timer=setTimeout(()=>root.classList.remove('awake'),2200)};
  const fullscreen=()=>document.fullscreenElement===root||root.classList.contains('expanded');
  const translate=()=>{
    control(btn('prev'),'prev','上一段','Previous clip');control(btn('next'),'next','下一段','Next clip');
    control(btn('full'),fullscreen()?'exit':'full',fullscreen()?'退出全屏':'全屏',fullscreen()?'Exit fullscreen':'Fullscreen');
    const on=api.playing();control(btn('play'),on?'pause':'play',on?'暂停':'播放',on?'Pause':'Play');
    btn('rate').title=locale('播放速度','Playback speed');btn('rate').setAttribute('aria-label',btn('rate').title);slider.setAttribute('aria-label',locale('播放进度','Playback position'));
    root.classList.toggle('paused',!on);
  };
  const toggle=()=>{api.play(!api.playing());translate();show()};
  btn('play').onclick=toggle;
  btn('prev').onclick=()=>api.step(-1);btn('next').onclick=()=>api.step(1);
  if(api.rates){
    const menu=document.createElement('select');
    menu.dataset.op='rate';
    for(const value of api.rates)menu.add(new Option(value+'×',value));
    menu.value=String(api.initialRate||1);
    menu.onchange=()=>{api.rate(Number(menu.value));show()};
    btn('rate').replaceWith(menu);
  }else btn('rate').onclick=()=>{rate=rate===1?.5:rate===.5?.25:rate===.25?2:1;api.rate(rate);btn('rate').textContent=rate+'×'};
  btn('full').onclick=async()=>{
    try{if(document.fullscreenElement)await document.exitFullscreen();else if(root.requestFullscreen&&!root.classList.contains('expanded'))await root.requestFullscreen();else root.classList.toggle('expanded')}
    catch{root.classList.toggle('expanded')}
    translate();show()
  };
  const events=new AbortController();const opts={signal:events.signal};
  document.addEventListener('fullscreenchange',translate,opts);
  const start=()=>{if(pressed)return;pressed=true;wasPlaying=api.playing();api.play(false);translate()};
  slider.addEventListener('pointerdown',start);
  slider.oninput=()=>{show();api.seek(+slider.value/10000)};
  function finish(){if(!pressed)return;pressed=false;if(wasPlaying)api.play(true);translate()}
  for(const ev of ['pointerup','pointercancel','lostpointercapture','blur'])slider.addEventListener(ev,finish);
  root.addEventListener('pointermove',show);root.addEventListener('pointerdown',show);
  root.addEventListener('keydown',e=>{
    if(e.key==='Escape'){root.classList.remove('expanded');translate()}
    if(e.target.closest('button,input,select')||e.defaultPrevented)return;
    if(e.code==='Space'){e.preventDefault();toggle()}
    if(e.key==='ArrowLeft'||e.key==='ArrowRight'){e.preventDefault();api.step(e.key==='ArrowLeft'?-1:1)}
  });
  function update(now,max){
    if(!Number.isFinite(max)||!max)return;
    if(!pressed)slider.value=Math.round(10000*now/max);
    const text=stamp(now)+' / '+stamp(max);
    if(clock.textContent!==text){clock.textContent=text;slider.setAttribute('aria-valuetext',text)}
    slider.style.setProperty('--played',(slider.value/100)+'%');
    if(root.classList.contains('paused')===api.playing())translate();
  }
  window.addEventListener('studio-language',translate,opts);translate();show();
  return {update,translate,toggle,show,dispose(){events.abort();clearTimeout(timer)}}
 }
 return {create,stamp,icon,locale,control}
})();
