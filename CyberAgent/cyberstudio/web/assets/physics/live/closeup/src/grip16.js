// Kitchen models are Y-up, in metres. Reuse the fitted contact frames for
// repeat captures. Other poses aim at a physical handle, rim or knob.
import { partSpec } from './grips15.js';
import { makeSpec } from './captured.js';
import { wrapAt, pinchAt, clawAt } from './grips.js';

const m=a=>a.map(v=>v*.001);
const others={middle:[7,-2,16,-9],ring:[12,-5,12,-7],little:[18,-9,10,-6]};
const grab=(point,axis,palm,radius,at=point)=>({
  ...wrapAt({at:m(point),axis,palm,radius:radius*.001}),at:m(at),
});
const pinch=(point,axis,dir,width,at=point)=>({
  ...pinchAt({at:m(point),axis,dir,width:width*.001,others,hover:.037}),at:m(at),
});
const cup=(point,palm,fingers,radius,at=point)=>({
  ...clawAt({at:m(point),palm,fingers,radius:radius*.001}),at:m(at),
});

const common={cooking16:'cooking',bowl16:'bowl',waterbowl16:'bowl',board16:'board',chopstick16:'chopstick'};
const parts={spatula16:'spatula',plate16:'plate'};
const setup={
  soy16:{camera:[-.54,.255,.91],com:[-8.5,84,0],grips:()=>[
    grab([-8.5,103,0],[0,1,0],[.18,0,1],34),
    pinch([-8.5,209,0],[1,0,0],[0,-1,.13],29),
  ]},
  sprayer16:{camera:[.39,.27,.755],com:[-8,87,0],grips:()=>[
    grab([40,111,0],[0,1,0],[-.96,0,-.34],10),
    pinch([39,158,0],[0,0,-1],[0,-1,0],19),
  ]},
  pan16:{camera:[2.58,.66,1.05],com:[-42,35,0],grips:()=>[
    grab([150,72,0],[.975,.222,0],[.24,-.94,-.35],15),
    pinch([174,77,0],[0,0,1],[.22,-1,0],30),
  ]},
  panlid16:{camera:[2.62,.68,.73],com:[0,22,0],grips:()=>[
    cup([0,75,0],[-.26,-.91,.27],[.574,0,.819],28,[0,54,0]),
    pinch([0,62,0],[1,0,0],[0,-1,.1],50,[0,55,0]),
  ]},
  dish16:{camera:[2.46,.73,.55],com:[0,9,0],grips:()=>[
    grab([-69,23,0],[0,0,1],[.12,-1,0],13),
    pinch([-70,28,3],[.96,-.17,.12],[.11,-.98,-.23],15,[-70,23,3]),
  ]},
  funnel16:{camera:[-.62,.58,.29],com:[0,20,0],grips:()=>[
    cup([0,47,0],[-.26,-.91,.27],[.574,0,.819],30,[0,38,0]),
    pinch([0,44,0],[1,.1,0],[.1,-1,.15],13),
  ]},
  cookie16:{camera:[-.44,.81,.166],com:[0,5.5,0],grips:()=>[
    {...pinch([0,15,0],[-.35,.12,.93],[-.12,-1,.05],26,[0,5.5,0]),mode:'hold'},
    pinch([0,15,0],[1,.15,0],[.15,-1,.08],26,[0,5.5,0]),
  ]},
};
export function kitchenSpec(entry) {
  const id=entry.id;
  const [x,y,z]=entry.dimensions_mm;
  const scale=Math.hypot(x,y,z)*.0005, lift=Math.min(.12,.055+scale*.2);
  let spec;
  if(common[id])spec=makeSpec({...entry,id:common[id]});
  else if(parts[id])spec=partSpec({...entry,id:parts[id]});
  else{
    const cfg=setup[id];
    if(!cfg)throw Error('Missing kitchen contact frame for '+id);
    const [yaw,pitch,dist]=cfg.camera;
    spec={
      name:entry.name,scale,mass:entry.mass_kg,grips:cfg.grips(),snap:Math.min(.05,Math.max(.015,scale*.38)),
      rest:{euler:[0,0,0],at:[0,0]},
      body:{com:m(cfg.com),friction:entry.friction,bounce:.08,upright:y>x?7:5,steady:true},
      view:{yaw,pitch,dist,target:[0,y*.0005,0]},
      lifted:{yaw,pitch:pitch*.72,dist:Math.max(.5,dist*1.25),target:[-.012,y*.0005+lift+.018,0]},
      lift,present:y>x?[0,-12,2]:[7,-9,-4],liftTime:.84,hz:7.8,damp:.88,pull:11,speed:1.1,
      stroke:{smooth:Math.min(.022,scale*.16,Math.max(.002,y*.00038)),tilt:20,lean:[.91,-.38,.15]},
      soft:{grip:.00025,touch:.00038,press:.00032},
      tips:{hold:'Grasp and drag to move the object.',pinch:'Close the thumb and index finger on the grip.',touch:'Trace the surface with the fingertips.'}
    };
  }
  if(id==='waterbowl16'){
    spec.present=[1,-9,-1];
    spec.view={yaw:-.36,pitch:.855,dist:.62,target:[0,.025,0]};
    spec.lifted={yaw:-.36,pitch:.89,dist:.75,target:[0,.112,0]};
  }
  spec.body.com=entry.display_com_m??spec.body.com;
  spec.key='kitchen-'+id;
  spec.guardContacts=true;
  spec.openBeforeDrop=true;
  spec.collide=mesh=>mesh.userData.role!=='liquid'&&!/^liquid/i.test(mesh.name)&&!/^liquid/i.test(mesh.material?.name??'');
  if(entry.volume_ml>0)spec.liquid=entry;
  return spec;
}
