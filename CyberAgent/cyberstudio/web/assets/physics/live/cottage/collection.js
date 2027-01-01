import things from './src/objects/index.js';
const base='/assets/physics/live/cottage/';
const groups={'工具':'Tools','摆件':'Decor','蜡烛和灯':'Candles & lights','餐具点心':'Tableware & treats','礼盒':'Gifts','树和花草':'Plants & trees','家具':'Furniture'};
const names=[
  'Utility lighter','Glue gun','Santa jar','Snowman','Remote control','Hardback books','Vintage phone','Christmas boot','White reindeer','Little angel','David bust',
  'Short white candlestick','Tall white candlestick','Short oak candle','Medium oak candle','Tall oak candle','Small lantern','Crystal candle stand','Globe floor lamp',
  'Teacup and saucer','Dessert plate','South dinner plate','North dinner plate','Fruit basket','Dessert stand',
  'Red and gold gift','Forest green gift','White gift 1','White gift 2','White gift 3','White gift 4','Plaid gift, gold ribbon','Floral gift','Kraft gift, black ribbon','Dark green gift','Red tartan gift','Burgundy gift','Kraft gift, red ribbon','Plaid gift, red ribbon','Gift tower','Gift box with lift-off lid',
  'Christmas tree','Mini pine','Pine with bow','Snow tree on stand','Snowy pine','Tall plant','Vase of daisies',
  'Sofa','Leather armchair','Cream loveseat','Rattan chair','Walnut table','Crochet table','Glass cabinet','Iron screen'
];
export const records=things.map(({key,name,group},i)=>({
  id:key,zh:name,name:names[i],group,aliases:key==='gift-box'?'盒盖 盒身 盒体 礼盒盖 打开盒盖 合上盒盖 蝴蝶结 box lid box base':'',
  slug:'xmas-'+key,thumb:base+'assets/thumbs/'+key+'.jpg',
  mesh:base+'assets/objects/'+(key==='dinner-n'?'dinner-s':key)+'.glb'
}));
const $=id=>document.getElementById(id);
const lexicon={'Model type':'模型类型','Source':'来源','Christmas Cottage':'圣诞小屋','Browse Christmas Cottage':'浏览圣诞小屋','All objects':'全部物体','All categories':'全部分类','Physics models':'物理模型','Cottage':'圣诞小屋'};
for(const [zh,en] of Object.entries(groups))lexicon[en]=zh;
for(const r of records){
  lexicon[r.name]=r.zh;
  Object.assign(r,{key:r.slug,short:r.name,kind:groups[r.group],scenes:[],routes:[],cottage:true});
}
StudioLocale.register({enToZh:lexicon});
export function categories(apply){
  const select=$('cottageCategory');
  for(const [zh,en] of Object.entries(groups))select.append(new Option(en,zh));
  const buttons=document.querySelectorAll('#collections button');
  function choose(group){
    for(const b of buttons)b.setAttribute('aria-pressed',String(b.dataset.set===group));
    select.value='';select.hidden=group!=='cottage';apply();
  }
  for(const b of buttons)b.onclick=()=>choose(b.dataset.set);
  select.onchange=apply;
  return choose;
}
export function present(item){
  document.body.classList.toggle('cottage-entry',!!item.cottage);
}
export async function spec(item){
  const model=(await import('./src/objects/'+item.id+'.js')).default;
  return {...model,url:item.mesh};
}
