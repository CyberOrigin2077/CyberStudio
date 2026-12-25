/* The inspector follows the selected simulation body, including newly separated pieces. */
(()=>{
  'use strict';
  const $=id=>document.getElementById(id);
  const label=(tag,value)=>{
    const el=document.createElement(tag);
    el.textContent=value;
    return el;
  };
  const scroller=$('benchIdentity').querySelector('.propertyScroll');
  const details=$('benchDetails');
  details.addEventListener('toggle',()=>{
    if(details.open)scroller.scrollTop=scroller.scrollHeight;
  });
  let current;
  window.updateBenchPanel=(lab,origins)=>{
    const profile=benchProfile(lab);
    Materials.select(lab.profile,lab.id);
    if(current!==lab.id) {
      current=lab.id;
      details.open=false;
      scroller.scrollTop=0;
    }
    $('profileNote').textContent=profile.note;
    $('material').textContent=profile.material;
    $('benchDrawing').innerHTML=profile.svg;
    $('benchDrawing').setAttribute('aria-label',$('choice').selectedOptions[0].text+' · Model dimensions in millimeters');
    $('benchValues').replaceChildren(...profile.metrics.map(([name,value,unit],i)=>{
      const block=document.createElement('div'),number=document.createElement('div');
      const caption=label('span',name),source=origins[i];
      if(source){
        const mark=document.createElement('i');
        mark.className='k-'+source.kind;
        mark.title=source.description;mark.setAttribute('aria-label',source.description);
        caption.append(mark);
      }
      number.append(label('b',value),' ',label('small',unit));
      block.append(caption,number);
      return block;
    }));
    $('benchRows').replaceChildren(...profile.rows.flatMap(([name,value])=>[label('dt',name),label('dd',value)]));
    $('runState').textContent=lab.liquid?'Fluid estimate':lab.soft?'Deformation':'Rigid contact';
  };
})();
