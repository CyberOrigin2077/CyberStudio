// Neutral poses in the individual model's Y-up display frame. Positions below
// are in mm. The runtime closes each joint against the selected object's mesh.
import { wrapAt, pinchAt, clawAt } from './grips.js';

const m = v => v.map(a => a / 1000);
const open = { middle: [7, -2, 16, -9], ring: [12, -5, 12, -7], little: [18, -9, 10, -6] };
const grab = (at, axis, palm, r, grip = at) => ({
  ...wrapAt({ at: m(at), axis, palm, radius: r / 1000 }), at: m(grip),
});
const pinch = (at, axis, dir, w, grip = at, tripod = false) => ({
  ...pinchAt({ at: m(at), axis, dir, width: w / 1000, others: open, hover: .036, tripod }), at: m(grip),
});
const cup = (at, palm, fingers, r, grip = at) => ({
  ...clawAt({ at: m(at), palm, fingers, radius: r / 1000 }), at: m(grip),
});

// Initial shell centres of mass from the simulation reports, transformed
// into each model's display axes. A report may supply the filled centre.
const centers = {
  bottle: [.06, 78.3, .2], cap: [0, 9.17, .24], container: [0, 21, 0], lid: [0, 5.03, 0],
  blade_a: [-7.91, 1, .09], blade_b: [-7.93, 1, .09], blade_c: [-7.91, 1, .09],
  wire_ring: [0,.84,0], basin: [0,35.74,0], flask: [0,82.53,0], closure: [1.55,11.98,0],
  protector: [0,13.2,0], tube: [0,3.5,0], tray: [0,25.61,0], ladle: [-21.8,59.49,0],
  dispenser: [5.79,105.05,0], plate: [0,5.89,0], spatula: [47.04,90.44,.03],
};
const views = {
  bottle: [1.15,.27,.694], flask: [-.51,.26,.687], dispenser: [2.85,.28,.654],
  cap: [-.44,.74,.183], closure: [-.63,.64,.305], protector: [-.43,.72,.277],
  wire_ring: [-.38,.91,.14], blade: [2.58,.9,.213], tube: [-.65,.72,.393],
  tray: [2.66,.66,.642], basin: [2.46,.62,1.14], container: [2.68,.74,.635],
  lid: [2.52,.71,.572], plate: [2.46,.69,.591], ladle: [2.72,.48,.79], spatula: [2.77,.46,.93],
};

function poses(id, x, y) {
  switch (id) {
    case 'bottle':
    case 'flask': {
      const pet = id === 'bottle';
      return [
        grab([0,86,0],[0,1,0],[.18,0,1],pet ? 30 : 33),
        pet ? pinch([-.41,175.94,-.74],[.941077,.076719,-.329376],[-.076003,-.974482,-.211208],30.84)
          : pinch([0,177,0],[1,0,0],[0,-1,.14],55,undefined,true),
      ];
    }
    case 'dispenser':
      return [
        grab([17.25,81,0],[0,1,0],[.18,0,-1],30),
        pinch([-44,109,0],[0,0,1],[1,-.25,0],21),
      ];
    case 'basin':
    case 'tray':
    case 'container': {
      const a = x * -.5;
      return [
        id === 'container' ? grab([a+7,y-7,0],[0,0,1],[.49,-1,0],15)
          : grab([a+9,y-13,0],[0,0,1],[.12,-1,0],13),
        pinch([a+7,y-12,8],[1,.22,0],[.22,-1,.04],7),
      ];
    }
    case 'lid':
    case 'plate': {
      const a = x * -.5;
      return [
        grab([a+6,y+12,0],[0,0,1],[-.5,-.866,0],28,[a+13,y,0]),
        id === 'lid' ? pinch([73.62,7.35,-35.27],[-.684327,-.670815,.285839],[-.066527,-.988863,-.133135],17.56,[80,5,-38]) : pinch([a+8,y+6,3],[.96,-.17,.12],[.11,-.98,-.23],15,[a+8,y-2,3]),
      ];
    }
    case 'protector':
      return [
        grab([-2.82,27.81,2.48],[.978988,-.097409,-.179148],[-.048686,-.955754,-.290111],29.98,[0,13,0]),
        pinch([1.14,22.19,-1.72],[.217385,-.138655,-.966188],[.131573,-.990902,.028298],57.32,[1,15,-1]),
      ];
    case 'cap':
      return [
        cup([-10.4,43.55,1.25],[.308031,-.951122,.022008],[.140972,-.50498,-.851541],28.28,[0,9,0]),
        pinch([2.35,22.36,-6.25],[-.415857,-.342348,-.842532],[-.145037,-.987197,.066385],23.33,[2,12,-6]),
      ];
    case 'closure':
      return [
        cup([0,y+3,0],[-.26,-.91,.27],[.574,0,.819],x*.49,[0,y*.61,0]),
        pinch([0,y*.7+4,0],[1,0,0],[0,-1,.15],Math.min(58,x),[0,y*.63,0]),
      ];
    case 'ladle':
      return [
        grab([97,143,0],[.76,.65,0],[.62,-.75,.75],19),
        pinch([106,158,0],[0,0,1],[.32,-1,0],22),
      ];
    case 'spatula':
      return [
        grab([113,119,0],[.86,.5,0],[.42,-.82,-.37],13),
        pinch([143,140,0],[0,0,1],[.21,-1,0],25),
      ];
    case 'tube':
      return [
        grab([-22.95,44.19,2.79],[-.971625,-.190124,-.140706],[-.091191,-.879559,.466969],21.19,[-23,3.5,0]),
        pinch([-24.65,14.13,5.21],[.059904,-.142974,.987912],[-.588566,-.80593,.063775],8.64,[-24,3.5,0]),
      ];
    case 'wire_ring':
      return [
        grab([11.74,35.39,9.49],[-.193763,.159881,-.967933],[-.412937,-.905441,.098282],24.36,[0,.84,0]),
        pinch([-5.02,11.99,-8.51],[.003502,-.295375,-.955375],[.362909,-.931614,-.019813],5.89,[-5,.84,-8]),
      ];
    case 'blade':
      return [
        cup([-14.45,47.03,18.6],[.279077,-.953996,-.109578],[-.341929,-.139346,-.929337],15.26,[-14,1,0]),
        pinch([-16.96,11.54,8.42],[.813387,-.41056,-.412119],[.173043,-.942889,.284635],6.9,[-17,1,3]),
      ];
    default: throw Error('Missing CyberDex grip for '+id);
  }
}

export function partSpec(entry) {
  const id = entry.id, kind = id.startsWith('blade_') ? 'blade' : id;
  const [x,y,z] = entry.dimensions_mm, [yaw,pitch,dist] = views[kind];
  const tall = y > x, scale = Math.hypot(x,y,z) / 2000;
  const lift = Math.min(.095, .055 + scale * .18), name = entry.name || id;
  const tips = {hold: 'Grasp and drag the object to move it.', pinch: 'Pinch between the thumb and index finger.', touch: 'Trace the surface with the fingertips.'};
  return {
    guardContacts: true, key:'part-'+id, name, tips, grips: poses(kind,x,y), mass:entry.mass_kg, scale,
    snap: Math.min(.05, Math.max(.014, scale*.38)), rest: {euler:[0,0,0],at:[0,0]},
    body: {com:entry.display_com_m ?? m(centers[id]), friction:entry.friction, bounce:.09, upright:tall?7:5, steady:true},
    view: {yaw,pitch,dist,target:[0,y*.00051,0]},
    lifted: {yaw,pitch:pitch*.72,dist:Math.max(.48,dist*1.21),target:[-.015,y*.0005+lift+.018,0]},
    thumb: {yaw,pitch,room:1.18}, lift, present: tall?[0,-12,2]:[7,-9,-4],
    liftTime:.84, hz:kind === 'blade' ? 11 : tall ? 7.8 : 7, damp:.88, pull:11, speed:1.1,
    // Keep normal smoothing within the thinner walls and shaft.
    stroke: ({
      wire_ring: {smooth:.0011, tilt:19, lean:[-.9,-.55,.1]},
      tube: {smooth:.0028, tilt:44, lean:[.15,-.9,.4]},
      container: {smooth:.022, tilt:28, lean:[-.9,-.55,.1]},
    })[kind] ?? {smooth:Math.min(.022,scale*.18,Math.max(.0018,y*.00038)), tilt:26, lean:[.91,-.38,.15]},
    soft:{grip:.00025,touch:.00038,press:.00032},
    collide: mesh => mesh.userData.role !== 'liquid' && !/^liquid/i.test(mesh.name) && !/^liquid/i.test(mesh.material?.name ?? ''),
  };
}
