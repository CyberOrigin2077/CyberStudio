// CyberDex object-space poses. Metres, Y up, origin at the centre of the footprint.
// The web preview carries a complete assembly. Its mass already includes the initial fill.
import { wrapAt, pinchAt, clawAt } from './grips.js';

const mm = v => v.map(x => x / 1000);
// For very flat pieces the nominal palm placement sits above the real pinch point.
// Keep both the pointer target and the rigid-body pivot at the physical contact.
const anchor = (grip, at) => ({ ...grip, at });
const away = { middle: [7, -2, 16, -9], ring: [12, -5, 12, -7], little: [18, -9, 10, -6] };
const pinch = (at, axis, dir, width, extra = {}) =>
  pinchAt({ at, axis, dir, width, others: away, hover: .038, ...extra });
const barrel = (x, h, r) =>
  wrapAt({ at: [x, h, 0], axis: [0, 1, 0], palm: [.18, 0, 1], radius: r });
const neck = (x, h, d) => pinch([x, h, 0], [1, 0, 0], [0, -1, .14], d, { tripod: true });

// Mass centres from each archived initial pose, transformed by the first rigid
// node's source_local_to_glb matrix. Values are in mm in the displayed GLB frame.
const centre = {
  board: [-.60189, 5.95, .41325], bottle: [1.62801, 79.58079, .85044],
  bowl: [0, 19.72398, 0], box: [0, 29.73134, 0], cooking: [-12.2379, 80.73325, -.52962],
  plum: [-6.116, 54.3175, -.49928], dispenser: [-4.39359, 114.93713, 0],
  phones: [-3.5315, 14.26483, -.0261], tray: [0, 21.00059, 0],
  chopstick: [2.63892, 3.74855, 0], keys: [-2.15952, 10.44, -.05729],
};

function grasp(entry, x, y) {
  const a = x / 2;
  switch (entry.id) {
    case 'board':
      return {
        frame: [2.49, .69, .94], lift: .095, present: [9, -8, -5],
        tips: ['Grip the short edge and lift the board.', 'Pinch the bamboo between the hanging hole and the edge.', 'Trace the grain and rounded corners.'],
        grips: [
          anchor(wrapAt({ at: [-a + .006, y + .012, 0], axis: [0, 0, 1], palm: [-.5, -.866, 0], radius: .028 }), [-a + .013, y, 0]),
          anchor(pinch([.131, .0201, -.07957], [-.9613, -.14137, .23646], [-.0786, -.95329, -.29163], .01903), [a - .008, y - .002, -.085]),
        ],
      };
    case 'box':
      return {
        frame: [2.56, .51, .64], lift: .077, present: [6, -8, -4],
        tips: ['Cup the end of the closed box.', 'Pinch the raised lip beneath the lid.', 'Trace the ridge around the lid.'],
        grips: [
          wrapAt({ at: [-a + .006, .054, 0], axis: [-.342, 0, .9397], palm: [-.46985, -.866, -.17101], radius: .02 }),
          anchor(pinch([-.09541, .05029, .05056], [.4497, -.47773, .75468], [.05651, -.99788, -.03233], .01018), [-a + .005, .052, .039]),
        ],
      };
    case 'bowl':
    case 'tray': {
      const bowl = entry.id === 'bowl';
      return {
        frame: bowl ? [2.15, .65, .595] : [2.68, .74, .63], lift: .072, present: [7, -9, -4],
        tips: [bowl ? 'Wrap your fingers around the end of the bowl.' : 'Lift the tray by its short rim.', 'Pinch the thin wall just below the rim.', 'Follow the inside curve and the rolled rim.'],
        grips: [
          wrapAt({ at: [-a + .009, y - .013, 0], axis: [0, 0, 1], palm: [.12, -1, 0], radius: .013 }),
          pinch([-a + .007, y - .012, .008], [1, .22, 0], [.22, -1, .04], .007),
        ],
      };
    }
    case 'bottle':
      return {
        frame: [-.645, .23, .84], lift: .068, present: [0, -14, -3],
        tips: ['Wrap your hand around the insulated body.', 'Pinch the top of the cap.', 'Trace the powder coat and the cap seam.'],
        grips: [barrel(.00127, .123, .0342), neck(.00127, .236, .055)],
      };
    case 'cooking':
      return {
        frame: [-.77, .215, .86], lift: .066, present: [0, 12, -2],
        tips: ['Grip the bottle around the label.', 'Pinch the neck below the yellow cap.', 'Follow the glass shoulder up to the cap.'],
        grips: [barrel(-.01119, .105, .0278), neck(-.01119, .208, .031)],
      };
    case 'plum':
      return {
        frame: [-.27, .27, .657], lift: .065, present: [0, 12, 2],
        tips: ['Wrap your hand around the rounded glass body.', 'Pinch the narrow neck below the lip.', 'Trace the curved shoulder and glass rim.'],
        grips: [barrel(0, .079, .0374), neck(0, .161, .029)],
      };
    case 'dispenser':
      return {
        frame: [-.33, .32, .667], lift: .064, present: [0, -11, 2],
        tips: ['Wrap your hand around the reservoir.', 'Pinch the outer rail of the handle.', 'Trace the handle and the top of the carafe.'],
        grips: [barrel(-.01543, .078, .0304), pinch([a - .006, .139, 0], [0, 0, 1], [-1, -.25, 0], .018)],
      };
    case 'phones':
      return {
        frame: [-.45, .65, .237], lift: .057, present: [10, -9, 4],
        tips: ['Cup the case in your palm.', 'Pinch the sides of the charging case.', 'Trace the seam of the lid.'],
        grips: [
          anchor(clawAt({ at: [0, .03, 0], palm: [-.40958, -.86603, .28679], fingers: [.57358, 0, .81915], radius: .034 }), [-.0036, .017, .009]),
          pinch([-.0036, .022, 0], [.46985, -.34202, .8138], [.35898, -.91727, -.17249], .05, { tripod: true }),
        ],
      };
    case 'chopstick':
      return {
        frame: [-.6, .72, .472], lift: .062, present: [-3, 8, -9],
        tips: ['Close your hand around the shaft.', 'Pinch the shaft near its thicker end.', 'Slide a fingertip along the taper.'],
        grips: [
          anchor(wrapAt({ at: [0, .03755, .0132], axis: [-.99846, -.05544, .00058], palm: [.04979, -.90106, -.43082], radius: .01782 }), [0, y / 2, 0]),
          anchor(pinch([.03, .01389, .00643], [-.26762, -.22442, .93702], [-.42887, -.89803, -.09807], .01458), [.029, y / 2, 0]),
        ],
      };
    case 'keys':
      return {
        frame: [-.54, .62, .24], lift: .069, present: [7, -10, -15],
        tips: ['Gather the keys at their heads.', 'Pinch the top of the split ring.', 'Trace the blades and the nickel ring.'],
        grips: [
          anchor(clawAt({ at: [-.00378, .04369, -.00319], palm: [-.22513, -.9715, -.07413], fingers: [-.30825, .03751, .95057], radius: .02681 }), [-.017, y / 2, 0]),
          anchor(pinch([-.02895, .025, 0], [0, -.34202, .93969], [.39713, -.91727, .03011], .002, { tripod: true }), [-.02895, y - .001, 0]),
        ],
      };
    default: throw new Error('Missing CyberDex grip for ' + entry.id);
  }
}

export function makeSpec(entry) {
  const size = entry.size ?? mm(entry.dimensions_mm);
  const [x, y, z] = size;
  const { frame: [yaw, pitch, dist], tips: [hold, pinch, touch], grips, lift, present } = grasp(entry, x, y);
  const tall = y > x;
  // A wider smoothing kernel would average opposite sides of the 7.5 mm shaft.
  // The two shallow vessels need a steeper wrist to clear their far wall.
  const stroke = {
    bowl: { smooth: .022, tilt: 36, lean: [.65, -.7, .3] },
    tray: { smooth: .022, tilt: 44, lean: [.15, -.9, .4] },
    dispenser: { smooth: .022, tilt: 28, lean: [.15, -.9, .4] },
    chopstick: { smooth: .0028, tilt: 28, lean: [.91, -.38, .15] },
  }[entry.id];
  const scale = Math.hypot(x, y, z) / 2;
  return {
    key: entry.id, name: entry.name, tips: { hold, pinch, touch }, grips,
    mass: entry.mass_kg, scale, snap: Math.min(.05, Math.max(.017, scale * .38)),
    rest: { euler: [0, 0, 0], at: [0, 0] },
    body: { com: mm(centre[entry.id]), friction: entry.friction, bounce: .09, upright: tall ? 7 : 5, steady: true },
    view: { yaw, pitch, dist, target: [0, y * .51, 0] },
    lifted: { yaw, pitch: pitch * .72, dist: Math.max(.72, dist * 1.23), target: [-.022, y * .5 + lift + .018, 0] },
    thumb: { yaw, pitch, room: 1.18 },
    lift, present, liftTime: .84, hz: tall ? 7.8 : 7, damp: .88, pull: 11, speed: 1.1,
    stroke: stroke ?? { smooth: Math.min(.026, scale * .21), tilt: 18, lean: [.91, -.38, .15] },
    soft: { grip: .00025, touch: .00038, press: .00032 },
    collide: mesh => mesh.userData.role !== 'liquid' && !/^Liquid\b/i.test(mesh.material?.name ?? ''),
  };
}
