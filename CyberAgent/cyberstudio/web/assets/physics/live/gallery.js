// Shared viewer chrome. Geometry and all motion are owned by the scene engines.
(()=>{
  'use strict';
  const $=id=>document.getElementById(id);
  const icons={
    out:'M5 19 19 5M6 5h13v13',
    grid:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
    search:'M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0ZM16 16l5 5',
    motion:'M2 12h4l3-8 5 16 3-8h5',
    down:'M6 9l6 6 6-6',
    prev:'M14.5 6 8.5 12l6 6',next:'M9.5 6l6 6-6 6',
    keys:'M3.5 5.5h17q1 0 1 1v11q0 1-1 1h-17q-1 0-1-1v-11q0-1 1-1ZM6 9h.15M10 9h.15M14 9h.15M18 9h.15M6 12h.15M10 12h.15M14 12h.15M18 12h.15M8 15h8',
    panel:'M4.5 4h15A1.5 1.5 0 0 1 21 5.5v13a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 18.5v-13A1.5 1.5 0 0 1 4.5 4ZM15 4v16',
    expand:'M3.5 9V3.5H9m6 0h5.5V9m0 6v5.5H15m-6 0H3.5V15',
    collapse:'M9 3.5V9H3.5m17 0H15V3.5m0 17V15h5.5m-17 0H9v5.5',
    cube:'M12 2.4 21 7.3v9.4l-9 4.9-9-4.9V7.3L12 2.4ZM3.3 7.4l8.7 4.8 8.7-4.8M12 12.2v9',
    play:'M7 4.7a.9.9 0 0 1 1.4-.8l11 7.35a.9.9 0 0 1 0 1.5l-11 7.35a.9.9 0 0 1-1.4-.8Z',
    target:'M3 9V4a1 1 0 0 1 1-1h5m6 0h5a1 1 0 0 1 1 1v5m0 6v5a1 1 0 0 1-1 1h-5m-6 0H4a1 1 0 0 1-1-1v-5M15.5 12a3.5 3.5 0 1 1-7 0 3.5 3.5 0 0 1 7 0',
    reset:'M3.5 10a8.5 8.5 0 1 1 1.9 7.5M3.5 4.5V10H9',
    lift:'M12 16V3.5m-5 5 5-5 5 5M4 18v1a1.4 1.4 0 0 0 1.5 1.5h13A1.4 1.4 0 0 0 20 19v-1',
    grasp:'M7 12V5.7a1.5 1.5 0 1 1 3 0V11 3.7a1.5 1.5 0 1 1 3 0V11 5a1.5 1.5 0 1 1 3 0v6.5V7.7a1.5 1.5 0 1 1 3 0v6.8a7 7 0 0 1-7 7c-2.6 0-4.1-.9-5.8-3.3l-3.6-5.3a1.6 1.6 0 0 1 2.5-2l2.7 3.2',
    touch:'M9 7.1a2 2 0 0 1 4 0v5l1-1a1.6 1.6 0 0 1 2.6.9 1.7 1.7 0 0 1 2.7.9l.3 3.3A5.5 5.5 0 0 1 14 22h-1.6a6 6 0 0 1-4.5-2L4 15.3a1.7 1.7 0 0 1 2.5-2.2L9 15.2ZM5 9.2a6.3 6.3 0 1 1 12 0',
    pinch:'M8.3 9.7 5.2 6.5a1.6 1.6 0 0 1 2.2-2.3L13 9.7l.3-1.7a1.55 1.55 0 0 1 3.1.2v1a1.7 1.7 0 0 1 3 1v4a7 7 0 0 1-7 7H11A6 6 0 0 1 6.5 19l-3.8-5a1.65 1.65 0 0 1 2.5-2.1L9 15.3M13.5 2v2M19.5 3.5l-1.6 1.7',
    info:'M21.5 12a9.5 9.5 0 1 1-19 0 9.5 9.5 0 1 1 19 0ZM12 11v5m0-9v.1',
    drop:'M12 2.5c-2 3-7 8.2-7 12a7 7 0 0 0 14 0c0-3.8-5-9-7-12ZM8.4 14.3a3.8 3.8 0 0 0 2.5 3.4',
    plus:'M5 12h14M12 5v14',x:'M6 6l12 12M6 18 18 6',
    download:'M12 3v12m-5-5 5 5 5-5M4 15v4c0 .8.7 1.5 1.5 1.5h13A1.5 1.5 0 0 0 20 19v-4',
    braces:'M9 3H8q-2 0-2 2v4c0 2-.7 3-3 3 2.3 0 3 1 3 3v4q0 2 2 2h1m6-18h1q2 0 2 2v4c0 2 .7 3 3 3-2.3 0-3 1-3 3v4q0 2-2 2h-1',
    layers:'m12 3 10 5-10 5L2 8Zm-10 9 10 5 10-5M2 16l10 5 10-5',
  };
  function icon(el,key){
    el.innerHTML='<svg aria-hidden="true" viewBox="0 0 24 24"><path d="'+icons[key]+'"/></svg>';
  }
  document.querySelectorAll('[data-icon]').forEach(el=>icon(el,el.dataset.icon));
  StudioLocale.register({enToZh:{
    'Follow the hand':'跟随手部','Stop following the hand':'停止跟随手部','The Pour':'倒酒特写',
    'Camera · Left eye':'实录 · 左眼','Camera · Right eye':'实录 · 右眼',
    'Camera · Left wrist':'实录 · 左腕','Camera · Right wrist':'实录 · 右腕',
    'All cameras + touch':'四路实录与触觉','Recording view':'实录视角','¼× repeat':'¼ 倍速回放',
    'Download':'下载','Downloads':'下载文件','Recording files':'本段实录','Model files':'物体模型',
    'Recorded action':'实录动作','Action file':'动作文件','Select object':'选择物体',
    'Recorded scene':'实录场景','Action project':'动作工程', 'Scene ZIP':'场景 ZIP', 'Press the oil sprayer':'按压喷洒'
  }});
  const embedded=document.documentElement.dataset.physPane==='recordings';
  if(embedded){
    // The fixed Physics frame already owns navigation, history and language.
    // Move the actual controls so the catalogue and viewer keep their handlers.
    const mast=document.querySelector('header.mast');
    const tools=document.createElement('div');
    tools.className='object-tools';
    tools.setAttribute('role','group');
    tools.setAttribute('aria-labelledby','catalogButton');
    const actions=document.createElement('div');
    actions.className='actions';
    // One row for choosing the object, mode and action. Keep the same nodes
    // when the mode changes so neither the camera nor the video is remounted.
    const title=document.querySelector('.workspace .title');
    const picker=$('catalogButton'), heading=$('heading'), name=document.createElement('span');
    name.textContent=heading.textContent;
    heading.removeAttribute('id');name.id='heading';
    picker.replaceChildren(picker.firstElementChild,name,$('total'),picker.lastElementChild);
    $('total').hidden=true;
    heading.replaceChildren(picker);
    title.append($('take'));
    const toggle=$('filesToggle'),files=$('objectFiles');
    toggle.hidden=false;
    const pour=document.createElement('a');
    pour.id='pourLink';pour.href='/physics/pour-study';pour.textContent='The Pour';
    actions.append($('objectChallenges'),pour,toggle,$('help'),$('focusMode'),$('fullscreen'));
    tools.append(title,actions);
    mast.replaceWith(tools);
    const group=(label,...nodes)=>{
      const section=document.createElement('section'),h=document.createElement('h3');
      h.textContent=label;
      section.append(h,...nodes);files.append(section);return section;
    };
    $('assetLinks').classList.add('product');
    $('benchLinks').classList.add('bench');
    $('caption').classList.add('bench');
    group('Recording files',$('sources'),$('caption')).id='captureFiles';
    group('Model files',$('assetLinks'),$('benchLinks'));
    // Native popover handles outside click, Escape, and keyboard focus.
    const place=()=>{
      const r=toggle.getBoundingClientRect();
      files.style.top=(r.bottom+6)+'px';
      files.style.right=Math.max(6,Math.min(innerWidth-r.right,innerWidth-336))+'px';
    };
    files.addEventListener('beforetoggle',e=>{if(e.newState==='open')place()});
    addEventListener('resize',()=>{if(files.matches(':popover-open'))place()});
    files.addEventListener('click',e=>{if(e.target.closest('a[download]'))files.hidePopover()});
    $('recordingFile').textContent='MP4';
    $('actionBlend').textContent='Blender';
    $('downloadScene').textContent='Scene ZIP';
  }else{
    const link=(parent,href,name,active,id,view)=>{
      const a=document.createElement('a');
      a.href=href; a.textContent=name;
      if(id) a.id=id;
      if(view) a.dataset.view=view;
      if(active){a.classList.add('on');a.setAttribute('aria-current','page');}
      parent.append(a);
    };
    const stages=document.querySelector('.stages');
    link(stages,'/','Pipeline');
    for (const stage of Flow.STAGES){
      link(stages,stage.href,stage.name.replace(/^Cyber/,''),stage.id==='physics','rail-'+stage.id);
      if(stage.id==='physics') for(const v of stage.views) if(!v.under) link($('views'),v.href,v.name,v.id==='recordings',null,v.id);
    }
    link(stages,'/manual/modules/cyberphysics/','Physics docs',false,'flow-docs');
    link(stages,'https://github.com/CyberOrigin2077/CyberStudio','GitHub',false,'repo-menu');
    const mast = document.querySelector('.mast');
    if (Flow.wireNavigation) Flow.wireNavigation('physics','recordings',mast,mast);
    else if (document.referrer) {
      const source = new URL(document.referrer);
      if (source.origin === location.origin && source.pathname !== location.pathname) {
        const back = $('flow-back');
        back.href = source.href;
        back.textContent = '← Back';
        back.title = 'Back to ' + source.pathname;
        back.setAttribute('aria-label', back.title);
      }
    }
    link($('views'),'/physics/pour-study','The Pour',false);
    const menu=on=>{$('directory').hidden=!on;$('switcher').setAttribute('aria-expanded',on);};
    $('switcher').onclick=()=>menu($('directory').hidden);
    document.addEventListener('pointerdown',e=>{if(!e.target.closest('.navigation'))menu(false);});
    document.addEventListener('focusin',e=>{if(!e.target.closest('.navigation'))menu(false);});
    document.addEventListener('keydown',e=>{if(e.key==='Escape')menu(false);});
  }
  const guide=$('guide');
  $('help').onclick=()=>guide.showModal();
  $('dismiss').onclick=()=>guide.close();
  guide.onclick=e=>{if(e.target===guide&&!e.target.closest('div')){const b=guide.getBoundingClientRect();
    if(e.clientX<b.x||e.clientX>b.right||e.clientY<b.y||e.clientY>b.bottom)guide.close();}};
  function label(el,txt) {el.title=txt;el.setAttribute('aria-label',txt);}
  $('focusMode').onclick=()=>{
    const hidden=document.body.classList.toggle('wide');
    $('focusMode').setAttribute('aria-pressed',hidden);label($('focusMode'),hidden?'Show properties':'Hide properties');
  };
  const full=$('fullscreen');
  if (!document.fullscreenEnabled) full.hidden=true;
  full.onclick=async()=>{try{if(document.fullscreenElement)await document.exitFullscreen();else await document.documentElement.requestFullscreen();}
    catch{if(!document.fullscreenElement)full.hidden=true;}};
  document.addEventListener('fullscreenchange',()=>{
    icon(full.firstElementChild,document.fullscreenElement?'collapse':'expand');
    label(full,document.fullscreenElement?'Exit full screen':'Full screen');
  });
  const strip=()=>document.querySelector('.strip:not([hidden])');
  function change(dir) {
    const links=[...strip().children].filter(a=>!a.hidden), at=links.findIndex(a=>a.getAttribute('aria-current')==='true');
    links[(at+dir+links.length)%links.length]?.click();
  }
  $('previous').onclick=()=>change(-1);
  $('next').onclick=()=>change(1);
  const goToItem=()=>{
    const list=strip(),current=list?.querySelector('[aria-current="true"]');
    if(!current)return;
    const a=current.getBoundingClientRect(), b=list.getBoundingClientRect();
    if (a.left<b.left || a.right>b.right) list.scrollLeft+=a.x+a.width/2-b.x-b.width/2;
  };
  new MutationObserver(goToItem).observe(document.querySelector('.collection'),{subtree:true,attributeFilter:['aria-current','hidden']});
  addEventListener('resize',goToItem);
  document.addEventListener('keydown',e=>{
    if(document.querySelector('dialog[open],#objectFiles:popover-open')||e.altKey||e.ctrlKey||e.metaKey||e.shiftKey||e.target.closest('select,input,video,textarea,[contenteditable]'))return;
    if(e.key==='ArrowRight'||e.key==='ArrowLeft'){e.preventDefault();change(e.key==='ArrowLeft'?-1:1);}
    if(e.key.toLowerCase()==='p'&&!$('focusMode').matches(':disabled')&&$('focusMode').offsetWidth) $('focusMode').click();
    if(e.key==='?')guide.showModal();
  });
  $('details').addEventListener('toggle',()=>{
    const box=$('details').closest('.propertyScroll');
    if ($('details').open && box.scrollHeight>box.clientHeight)box.scrollTo({top:box.scrollHeight});
  });
})();
