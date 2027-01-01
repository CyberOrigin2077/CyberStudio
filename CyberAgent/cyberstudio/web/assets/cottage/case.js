const names=['拿起电话听筒','点燃蜡烛','拉开椅子','搬运礼盒','开启胶枪','拉近礼盒','打开盒盖','取出底座','取出树身','取出树顶装饰','移开空盒','给树身涂胶','安装树顶装饰','对准底座','连接树身和底座','拿回礼盒','把小树放进盒中','合上盒盖','搬运装好的礼盒','双手交接酒瓶','放回点火枪','关闭胶枪']
const objectTypes={
 receiver:['电话听筒','Phone receiver',['receiver']],lighter:['点火枪','Lighter',['igniter','ig_trigger']],
 chair:['椅子','Chair',['chair0']],box:['礼盒','Gift box',['box2']],lid:['盒盖','Box lid',['lid']],
 glue:['胶枪','Glue gun',['gluegun_body','gg_trigger','power_switch']],tree:['树身','Tree',['green']],top:['树顶装饰','Topper',['small']],base:['底座','Base',['base']],wine:['酒瓶','Wine bottle',['bottle']]
}
// The box and its detachable lid share a single playable model.
const playable={receiver:'xmas-phone',lighter:'xmas-lighter',chair:'xmas-rattan-chair',glue:'xmas-glue',box:'xmas-gift-box',lid:'xmas-gift-box'}
const byStep=['receiver','lighter','chair','box lid','glue','box lid','lid','base','tree','top','box','tree glue','tree top','base glue','tree base','box','tree box','lid box','box lid','wine','lighter','glue']

function objectLink(k){
 const library=new URL('/physics/recordings?collection=cottage',location.href)
 if(playable[k])library.searchParams.set('object',playable[k])
 if(k==='box'||k==='lid')library.searchParams.set('part',k)
 library.searchParams.set('lang',StudioLocale.lang)
 return library.href
}
export {names,objectTypes,playable,byStep,objectLink}
