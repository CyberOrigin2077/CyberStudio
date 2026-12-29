(() => {
  'use strict';
  const key='studio.language.v1', doc=document, query=new URLSearchParams(location.search);
  const supported=l=>l==='zh'||l==='en';
  const load=()=>{try{return localStorage.getItem(key)}catch{return null}};
  const save=l=>{try{localStorage.setItem(key,l)}catch{}};
  let lang=supported(query.get('lang'))?query.get('lang'):load();
  if(!supported(lang))lang='zh';
  if(supported(query.get('lang')))save(lang);
  doc.documentElement.lang=lang==='zh'?'zh-CN':'en';
  const exact={zh:new Map(),en:new Map()}, patterns={zh:[],en:[]},known=new WeakMap(),attrs=new WeakMap();
  const cache={zh:new Map(),en:new Map()};
  const translatable=['title','aria-label','placeholder','alt','aria-description','aria-valuetext','data-tooltip','data-wait','data-tip'];
  const skip='script,style,noscript,template,code,pre,textarea,kbd,samp,[contenteditable=true],[data-no-i18n],[translate="no"]';
  const normalize=x=>x.replace(/\s+/gu,' ').trim();
  let picker,started=false;
  function register(d){
    for(const [k,v] of Object.entries(d.enToZh||{}))exact.zh.set(normalize(k),v);
    for(const [k,v] of Object.entries(d.zhToEn||{}))exact.en.set(normalize(k),v);
    patterns.zh.unshift(...(d.rules||[]));patterns.en.unshift(...(d.enRules||[]));
    cache.zh.clear();cache.en.clear();
    if(started)refresh();
  }
  function translate(s,to=lang){
    if(typeof s!=='string'||!s||!/[a-zA-Z\u3400-\u9fff]/.test(s))return s;
    if(to==='en'&&!/[\u3400-\u9fff]/.test(s))return s;
    const trimmed=s.trim(),norm=normalize(s);
    if(!norm||norm.length>7000)return s;
    const map=cache[to],entries=exact[to];
    let answer=map.get(norm);
    if(answer===undefined){
      answer=entries.get(norm);
      if(answer===undefined&&to==='zh'&&norm===norm.toUpperCase())answer=entries.get(norm[0]+norm.slice(1).toLowerCase());
      if(answer===undefined) {
        for(const [rx,repl] of patterns[to]){
          rx.lastIndex=0;
          if(rx.test(norm)){
            rx.lastIndex=0;
            const changed=norm.replace(rx,repl);
            if(changed!==norm){answer=changed;break;}
          }
        }
      }
      if(answer===undefined)answer=norm;
      if(map.size>5000)map.clear();
      map.set(norm,answer);
    }
    if(answer===norm)return s;
    return s.slice(0,s.indexOf(trimmed))+answer+s.slice(s.indexOf(trimmed)+trimmed.length);
  }
  function setText(n){
    const e=n.parentElement;if(!e||e.closest(skip))return;
    const old=known.get(n),now=n.data;
    if(!now || !now.trim())return;
    const source=old&&old.last===now?old.src:now;
    let last=translate(source);
    if(lang==='zh'){
      const term=source.trim();
      if(term==='Play'&&e.closest('a[data-view=play], a[href^="/play"]'))last='Play · 评测';
      if(/^(CyberStudio|CyberOrigin|CyberData|CyberScribe|CyberPhysics|CyberMimic|CyberMemory|CyberHand-Bench|CyberDex|Pinch|MuJoCo|Codex|MCP|Agent|Policy)$/.test(term))last=source;
      if(e.closest('header.top .stages')&&/^(Pipeline|Data|Scribe|Physics|Mimic|Memory|Deploy)$/.test(term))last=source;
      if(e.id==='question'&&term==='Pinch')last='Pinch · 三指捏取';
    }
    if(last!==now){
      if(e.tagName==='OPTION'&&!e.hasAttribute('value'))e.setAttribute('value',e.value);
      n.data=last;
    }
    if(last!==source||old)known.set(n,{src:source,last});
  }
  function attribute(e,key){
    const s=e.getAttribute(key);if(!s||e.matches('code,pre,kbd,samp,script,style')||e.closest('[data-no-i18n],[translate="no"]'))return;
    const a=attrs.get(e)||{},old=a[key];
    const src=old&&s===old.last?old.src:s;
    const last=translate(src);
    if(last!==s)e.setAttribute(key,last);
    if(src!==last||old){a[key]={src,last};attrs.set(e,a)}
  }
  function scan(root){
    if(!root?.isConnected)return;
    if(root.nodeType===3){setText(root);return}
    if(root.nodeType!==1)return;
    if(root.closest(skip))return;
    function visit(e){
      if(e.nodeType===3){setText(e);return}
      for(const k of translatable)if(e.hasAttribute(k))attribute(e,k);
    }
    visit(root);
    const walk=doc.createTreeWalker(root,NodeFilter.SHOW_ELEMENT|NodeFilter.SHOW_TEXT,{acceptNode(n){
      if(n.nodeType===1&&n.matches(skip))return NodeFilter.FILTER_REJECT;
      return NodeFilter.FILTER_ACCEPT;
    }});
    while(walk.nextNode())visit(walk.currentNode);
  }
  function paintPicker(){
    if(!picker)return;
    for(const b of picker.children)b.setAttribute('aria-pressed',String(b.dataset.lang===lang));
  }
  function mount(){
    if(doc.documentElement.dataset.physPane)return;
    if(picker?.isConnected)return;
    const parent=doc.querySelector('header.top .right,header.mast .actions,body[data-root] header.top,.own .head-tools');
    if(!parent)return;
    picker=doc.createElement('div');picker.className='studio-language';picker.dataset.noI18n='';picker.setAttribute('translate','no');picker.setAttribute('role','group');picker.setAttribute('aria-label','界面语言 / Language');
    for(const [l,label,title] of [['zh','中文','简体中文'],['en','EN','English']]){
      const b=doc.createElement('button');b.type='button';b.dataset.lang=l;b.lang=l==='zh'?'zh-CN':'en';b.textContent=label;
      b.setAttribute('aria-label',title);b.title=title;b.onclick=()=>change(l,true);picker.append(b);
    }
    if(doc.body.hasAttribute('data-root'))parent.insertBefore(picker,doc.getElementById('to-app')||parent.lastElementChild);
    else parent.prepend(picker);
    paintPicker();
  }
  function refresh(){scan(doc.querySelector('title'));scan(doc.body);mount();paintPicker()}
  function change(next,persist=true){
    if(!supported(next))return;
    if(persist)save(next);
    const u=new URL(location.href);
    if(u.searchParams.has('lang')&&u.searchParams.get('lang')!==next){u.searchParams.set('lang',next);history.replaceState(history.state,'',u.pathname+u.search+u.hash)}
    if(next===lang)return;
    lang=next;
    doc.documentElement.lang=next==='zh'?'zh-CN':'en';
    refresh();
    window.dispatchEvent(new CustomEvent('studio-language',{detail:{lang}}));
    requestAnimationFrame(()=>{refresh();window.dispatchEvent(new Event('resize'))});
  }
  window.StudioLocale={get lang(){return lang},t:translate,register,refresh,set:change};
  const observe=new MutationObserver(batch=>{
    const pending=new Set();
    for(const m of batch){
      if(m.type==='attributes')attribute(m.target,m.attributeName);
      else if(m.type==='characterData')pending.add(m.target);
      else for(const child of m.addedNodes)pending.add(child);
    }
    for(const n of pending)if(!pending.has(n.parentNode))scan(n);
    if(!picker?.isConnected)mount();
  });
  observe.observe(doc.documentElement,{childList:true,subtree:true,characterData:true,attributes:true,attributeFilter:translatable});
  doc.addEventListener('DOMContentLoaded',()=>{started=true;refresh()},{once:true});
  addEventListener('storage',e=>{if(e.key===key&&supported(e.newValue))change(e.newValue,false)});
  addEventListener('pageshow',e=>{if(e.persisted&&supported(load()))change(load(),false)});
})();
