// Display-only contact corrections. All offsets use the original world frame.
// Decode once, then apply only to freshly decoded geometry or matrix data.
window.ReplayContact=(()=>{
  'use strict';
  function decode(buffer,info){
    const view=new DataView(buffer);
    if(view.byteLength<4)throw Error('Incomplete contact data');
    const size=view.getUint32(0,true),start=4+size;
    if(start>view.byteLength||size%4)throw Error('Invalid contact header');
    const head=JSON.parse(new TextDecoder().decode(new Uint8Array(buffer,4,size)));
    if(head.version!==1||head.n!==info.n||head.parts!==info.parts.length||head.bytes!==buffer.byteLength-start)
      throw Error('Contact data mismatch');
    const tracks=new Map();
    const unpack=(C,k,count)=>{
      if(!Number.isInteger(k)||k<0||!Number.isSafeInteger(count)||count<0)throw Error('Invalid contact range');
      return new C(buffer,start+k,count);
    };
    for(const row of head.tracks){
      const p=info.parts[row.index];
      if(!p||p.name!==row.name||tracks.has(p))throw Error('Contact part mismatch');
      const record={};
      if(row.orientation!==undefined)record.orientation=unpack(Float32Array,row.orientation,info.n*9);
      if(row.translation!==undefined)record.translation=unpack(Int16Array,row.translation,info.n*3);
      if(row.offsets!==undefined){
        if(row.count!==p.count)throw Error('Contact mesh mismatch');
        const offsets=record.offsets=unpack(Uint32Array,row.offsets,info.n+1);
        record.deltas=unpack(Int16Array,row.deltas,offsets[info.n]*4);
        for(let i=0;i<info.n;i++)if(offsets[i+1]<offsets[i])throw Error('Contact frame order');
        for(let j=0;j<record.deltas.length;j+=4)if(record.deltas[j]<0||record.deltas[j]>=p.count)throw Error('Contact vertex mismatch');
      }
      tracks.set(p,record);
    }
    const unit=.00001;
    function apply(p,i,v){
      const r=tracks.get(p);
      if(!r)return;
      const t=r.translation;
      if(t&&!p.m){
        const x=t[i*3]*unit,y=t[i*3+1]*unit,z=t[i*3+2]*unit;
        for(let j=0;j<v.length;j+=3){v[j]+=x;v[j+1]+=y;v[j+2]+=z;}
      }
      if(r.offsets){
        const d=r.deltas;
        for(let j=4*r.offsets[i],end=4*r.offsets[i+1];j<end;j+=4){
          const a=d[j]*3;
          v[a]+=d[j+1]*unit;v[a+1]+=d[j+2]*unit;v[a+2]+=d[j+3]*unit;
        }
      }
    }
    apply.matrix=(p,i,e)=>{
      const record=tracks.get(p);
      if(!record)return;
      const {orientation:r,translation:t}=record;
      if(r)for(let column=0;column<3;column++)for(let row=0;row<3;row++)
        e[4*column+row]=r[9*i+3*row+column];
      if(t){e[12]+=t[i*3]*unit;e[13]+=t[i*3+1]*unit;e[14]+=t[i*3+2]*unit;}
    };
    apply.source=head.source;
    return apply;
  }
  return {decode};
})();
