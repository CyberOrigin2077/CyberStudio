// 碎花红带礼盒: 20 cm wide and nearly as tall, flowered cream paper, red satin with long tails.
import { gift, sweepAt, tailAt } from '../kit/gift.js';

export default gift({
  key: 'gift-floral', name: '碎花红带礼盒', paper: 'matt', ribbon: 'satin',
  tips: {
    hold: '手从上面落下来，把几个红色带圈拢在手里提起来',
    pinch: '捏住搭在盒沿外的丝带尾巴，把高高的盒子吊起来',
    touch: '顺着一朵朵小花摸过去，碰到丝带时手指会轻轻抬高',
  },
  scale: .2,
  view: { yaw: -.3, pitch: .31, dist: .93, target: [0, .105, 0] },
  lifted: { yaw: -.3, pitch: .16, dist: 1.29, target: [0, .23, 0] },
  body: { com: [0, .072, 0] },
  grips: [
    sweepAt({ at: [0, .206, -.006], from: 20, up: 25, open: 18, lift: .13, hz: 1.2, damp: .4 }),
    tailAt({ strip: 'Tail_R', row: 15, at: [.036, .199, .078], from: 175, hang: .084, lift: .168, hz: .6, damp: .3 }),
  ],
});
