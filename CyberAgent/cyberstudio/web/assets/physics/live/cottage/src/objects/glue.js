// F501 housing and trigger, lying on one side. All positions are in metres.
import {wrapAt,pinchAt} from '../grips.js';

export default {
  key:'glue',name:'胶枪',url:'assets/objects/glue.glb',
  tips:{hold:'握住手柄提起胶枪，继续按住扣动扳机。',pinch:'捏住枪身前端提起胶枪。',touch:'移动手指触摸枪身。'},
  mass:.156,scale:.135,snap:.042,
  view:{yaw:3.15,pitch:.55,dist:.45,target:[.01,.035,0]},
  lifted:{yaw:2.52,pitch:.59,dist:.54,target:[.004,.105,0]},
  body:{com:[.003,0,.006],upright:7},
  present:[-39,-8,0],
  grips:[
    wrapAt({at:[0,0,.002],axis:[.17,0,1],palm:[.25,-1,0],radius:.018,
      wrist:[-4,-14],hover:.048,lift:.092,hz:8,seat:.003,
      squeeze:{finger:'middle',depth:.003,after:.72,time:.34}}),
    pinchAt({at:[.043,0,.044],axis:[0,0,-1],dir:[0,-1,0],width:.033,
      hover:.04,lift:.095,wrist:[0,-10],present:[12,16,24],hz:4,damp:.6})
  ],
  stroke:{smooth:.01,tilt:19},
  build({root}){
    const trigger=root.getObjectByName('Trigger');
    return {update(dt,play){
      const before=trigger.rotation.y;
      // Hinge axis and centre from scene.xml. Use the excursion in the clip.
      const target=(play.state==='hold'?play.squeeze:0)*14.23*Math.PI/180;
      trigger.rotation.y+=(target-before)*(1-Math.exp(-32*dt));
      return Math.abs(trigger.rotation.y-before)>.00001;
    }};
  }
};
