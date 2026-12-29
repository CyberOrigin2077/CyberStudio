// Technical references are available for inspection without putting IDs in titles or scores.
window.PhysicsDetails = (() => {
  const rowStyle='display:grid;grid-template-columns:minmax(0,1fr) auto;gap:4px 9px;margin:9px 0 13px;align-items:center';
  function details(title, pairs) {
    const make=Flow.el;
    const box=make('details',{class:'fold study-details'},[make('summary',{text:title,style:'cursor:pointer'})]);
    for (const [name, raw] of pairs) {
      if(raw==null||raw==='')continue;
      const value=String(raw);
      const snippet=make('code',{text:value,dir:'ltr',style:'display:block;overflow-wrap:anywhere;white-space:pre-wrap;user-select:all;text-transform:none;letter-spacing:0;color:var(--ink);font:12px/1.45 var(--mono)'});
      const copy=make('button',{type:'button',class:'btn',style:'padding:4px 9px;font-size:11px;min-width:53px',text:'Copy',title:'Copy this value'});
      let timer;
      copy.onclick=async()=>{
        clearTimeout(timer);
        try{
          await navigator.clipboard.writeText(value);
          copy.textContent='Copied';
        }catch{
          const selection=getSelection(),range=document.createRange();
          range.selectNodeContents(snippet);selection.removeAllRanges();selection.addRange(range);
          copy.textContent='Press Ctrl or ⌘ + C';
        }
        timer=setTimeout(()=>{copy.textContent='Copy'},2200);
      };
      box.append(make('div',{style:rowStyle},[make('span',{text:name,style:'grid-column:1/-1;color:var(--ink-3);font-size:12px'}),snippet,copy]));
    }
    return box;
  }
  return details;
})();
