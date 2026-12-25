// Conservative interior sections in object-local mm. Profiles are [height,
// radius] or [height, half-width, half-depth, superellipse exponent].
// Tested at the same 48 sides used to close the WebGL volume.
import { LatheGeometry, Vector2 } from '/assets/salon/three.js';

export const cavity17 = {
  "soy16": {
    center: [-8.5, 0],
    profile: [
      [4,29], [7,31], [16,31.7], [110,31.7],
      [129,31], [142,29.25], [152,25.8], [168.5,18.35],
      [181.5,14.1], [190.5,12.9], [210.5,11.3], [222,10.6],
      [225,9.6], [227,10], [231,9.8], [236,7.1],
      [248.5,7.1],
    ],
  },
  "sprayer16": {
    center: [-17.5, 0],
    profile: [
      [4,27.8], [8,29.8], [14,30.1], [98,30.1],
      [102,29.6], [107.5,26.8], [109,25], [112,23.65],
      [116,20.15], [118,19.7], [122,19.35], [141,18.6],
      [145,17.2], [147.8,9.15], [152,7.55], [153.5,5.45],
      [156,5.45], [161,5.95], [168,6.6], [173,7.75],
      [175,13.6], [178,20.4], [181,25.8],
    ],
  },
  "waterbowl16": {
    center: [0, 0],
    profile: [
      [4.25,76.71,39.49,4.25], [5.6,78.29,41.01,4.25], [8.5,79.96,42.59,4.25], [14,80.91,43.49,4.25],
      [24,82.65,45.14,4.25], [36,84.73,47.11,4.25], [42.5,85.84,48.17,4.25], [45.5,86.64,48.95,4.25],
      [47.25,87.96,50.21,4.25], [47.85,88.85,51.05,4.25],
      [48.65,88.85,51.05,4.25], // Above the crest of the rolled rim.
    ],
  },
  "cooking": {
    center: [-11.19, 0],
    profile: [
      [6.4,22,22,4.3], [8,23.7,23.7,4.15], [143,23.9,23.9,4.05], [149,24.85,24.85,3.12],
      [154,24.3,24.3,2.36], [160,19.65], [167,17.4], [175,15.7],
      [186,13], [202,11.4], [214,10.4], [234,9.6],
      [236,5.1], [241,5.1],
    ],
  },
  "part-dispenser": {
    center: [17.25, 0],
    profile: [
      [3.5,24.6], [6,26.85], [91.8,26.85], [96.8,26],
      [100,26.4], [137,26.4], [137.8,26.25], [139.95,5.2],
      [140,5],
    ],
  },
  "part-bottle": {
    center: [0, 0],
    profile: [
      [5.55,26.8], [6,27], [13,28.5], [25,29],
      [29,27.5], [32,28.9], [104,28.9], [107,27.3],
      [109,28.9], [116,28.6], [119,27.3], [122,28.7],
      [127,28.8], [132,28.2], [138,27], [143,25.2],
      [147,23.2], [155,19.2], [164,13.1], [171,11.6],
      [188.5,11.4],
    ],
  },
};
cavity17.cooking16 = cavity17.cooking;

// The decorative tamper band in this GLB is a capped drum. Its two hidden
// disks cross the bottle bore. For the viewer, use an annular band with the
// same bevels and leave the source asset and the load-bearing neck intact.
export function prepareVessel(id, root) {
  if (id !== 'soy16') return;
  root.traverse(mesh => {
    if (!mesh.isMesh || !/^Safety[ _]band$/i.test(mesh.name)) return;
    const g = mesh.geometry;
    if (g.attributes.position.count !== 386) return;
    const path = [
      [14.68,219.349], [15.90,219.349], [16.25,219.496], [16.4,219.851],
      [16.4,224.061], [16.25,224.416], [15.9,224.562], [14.68,224.562],
      [14.68,219.349],
    ].map(([r,y]) => new Vector2(r*.001, y*.001));
    mesh.geometry = new LatheGeometry(path,64).translate(-.008488,0,0);
    g.dispose();
  });
}
