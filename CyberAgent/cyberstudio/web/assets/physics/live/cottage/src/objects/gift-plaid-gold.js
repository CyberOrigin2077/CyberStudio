// 格纹金带礼盒: 21 cm wide, cream check and a big loose gold bow.
import { gift, hookAt, loopAt } from '../kit/gift.js';

export default gift({
  key: 'gift-plaid-gold', name: '格纹金带礼盒', paper: 'matt', ribbon: 'gold',
  tips: {
    hold: '两根手指勾起金色丝带，盒子斜斜地挂在手上',
    pinch: '食指钩进右边的金色带圈，拇指压住，看它一点点绷直',
    touch: '摸摸奶油色的格子纸，再压一压大大的金色蝴蝶结',
  },
  scale: .18,
  view: { yaw: .32, pitch: .31, dist: .83, target: [0, .086, 0] },
  lifted: { yaw: .3, pitch: .16, dist: 1.09, target: [0, .21, 0] },
  body: { com: [0, .06, 0] },
  grips: [
    hookAt({ lid: .1299, edge: .1025, at: .068, fingers: 2, lift: .154, hz: 1.3, damp: .4 }),
    loopAt({ strip: 'Loop_R', at: [.0528, .1599, -.0235], axis: [-.43, -.88, 0], dir: [.2, 0, .95], hang: .073, lift: .14, hz: .7, damp: .3 }),
  ],
});
