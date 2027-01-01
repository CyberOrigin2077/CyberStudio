/* Shared by the challenge overview and the isolated object tester. A viewer
   slug names a library object, never an Attributes archive row. */
const GraspPicker=(()=>{
 const t=(zh,en)=>StudioLocale.lang==='zh'?zh:en
 const fallback=[
  ['bottle-cap','Bottle cap','瓶盖','cap'],
  ['pet-bottle','PET water bottle','PET 水瓶','bottle'],
  ['spatula','Spatula','锅铲','spatula']
 ].map(([slug,name,name_zh,id])=>({slug,name,name_zh,thumb:'/assets/physics/live/entries/thumbs/'+id+'.webp'}))
 const label=o=>o?.asset_id==='cooking16'?t('料酒瓶 · 炒锅场景','Cooking wine · wok'):o?t(o.name_zh||StudioLocale.t(o.name,'zh'),o.name):t('物体不可用','Object unavailable')
 const reason=o=>t(o?.reason,o?.reason_en)||t('此物体暂时没有可运行的抓法。','No grasp test is available for this object yet.')
 const choose=(slug,items,title=false)=>{
  const options=[]
  if(title||!items.some(o=>o.slug===slug))options.push(Flow.el('option',{value:'',text:slug?t('选择其他物体','Choose another object'):t('选择物体','Choose an object'),disabled:true}))
  for(const supported of [true,false]){
   const rows=items.filter(o=>(o.available!==false)===supported)
   if(rows.length)options.push(Flow.el('optgroup',{label:supported?t('独立刚体','Rigid models'):t('暂不可测','Unavailable')},
     rows.map(o=>new Option(label(o),o.slug))))
  }
  return options
 }
 function fill(select,slug,items,title=false){
  select.replaceChildren(...choose(slug,items,title))
  select.value=items.some(o=>o.slug===slug)?slug:''
  select.setAttribute('aria-label',t('选择物体','Choose an object'))
 }
 function image(item){
  if(!item?.thumb)return null
  return Flow.el('img',{src:item.thumb,alt:'',onerror:e=>{e.target.hidden=true}})
 }
 function url(slug){return '/objects/challenge?object='+encodeURIComponent(slug)}
 function follow(href){
  const desk=window.parent===window?null:window.parent.PhysicsDesk
  if(desk)desk.follow(window,new URL(href,location.href).href)
  else location.assign(href)
 }
 const fromLibrary=()=>fetch('/api/grasp-library',{cache:'no-store'}).then(r=>{
  if(!r.ok)throw Error('Object library unavailable')
  return r.json()
 }).then(d=>d.library===true&&d.hand==='Wuji Hand 2.2'&&d.objects?.length?d.objects:[])
 const message=(e,key='error')=>t(e?.[key],e?.[key+'_en'])||t('回放不可用，请重试。','Replay unavailable. Try again.')
 function replay(object,run,index,area){
  const hint=Flow.el('p',{class:'replay-error',role:'status'})
  const watch=Flow.el('button',{class:'oc-watch',type:'button',text:t('回看本次抓取','Replay this grasp')})
  area.append(watch,hint)
  watch.onclick=async()=>{
   if(watch.disabled)return
   watch.disabled=true
   watch.textContent=t('正在按原条件复测…','Replaying the same conditions…')
   hint.textContent=''
   function fail(error){
    watch.hidden=false;watch.disabled=false
    watch.textContent=t('重新生成回放','Retry replay')
    hint.textContent=message(error)
   }
   try{
    const response=await fetch('/api/object-trial',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({action:'replay',object,run,index})})
    const data=await response.json()
    if(!watch.isConnected)return
    if(!response.ok||data.error)throw data
    const link=new URL(data.url,location.origin),q=link.searchParams
    if(link.origin!==location.origin||link.pathname!=='/api/object-trial/replay'||q.get('object')!==object||
       q.get('run')!==run||q.get('index')!==String(index))throw Error('Wrong trial')
    const video=Flow.el('video',{controls:'',playsinline:'',muted:'',preload:'metadata','aria-label':t('选中条件下的抓取回放','Selected grasp replay')})
    video.onerror=()=>{if(video.isConnected){video.remove();fail()}}
    video.muted=true;video.src=link.href
    area.append(video);watch.hidden=true
    if(!area.offsetParent)return
    video.addEventListener('loadedmetadata',()=>{ if(video.isConnected)video.scrollIntoView({block:'center'}) },{once:true})
    video.play().catch(()=>{})
   }catch(e){if(watch.isConnected)fail(e)}
  }
 }
 return {t,fallback,label,reason,fill,image,url,follow,fromLibrary,replay}
})()
