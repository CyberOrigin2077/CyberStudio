"""Physical regression checks for the Wuji 2.2 left-hand grasp families."""
import unittest

import _env
from cyberstudio.play.level import physics_ready


@unittest.skipUnless(physics_ready()[0], "Requires NumPy and MuJoCo")
class WujiGrasps(unittest.TestCase):
    def test_pads_face_each_other_across_the_requested_width(self):
        import mujoco as mj
        import numpy as np
        from cyberstudio.attributes import shapes, spec

        hand = shapes.Hand()
        self.assertEqual(hand.m.nu, 26)
        self.assertEqual(hand.jids.shape, (20,))
        # In the manufacturer's left model, DIP flexion is around -X and
        # the fingertip extends down -Z. A positive bend must face the pad.
        digits = hand.jids.reshape(5, 4)
        for j, b in zip(digits[:, -1], hand.distal):
            self.assertEqual(hand.m.jnt_bodyid[j], b)
            flex = np.cross(hand.m.jnt_axis[j], [0., 0., -1.])
            self.assertGreater(float(flex @ shapes.NORMAL), .5)

        for name, shape in spec.SHAPES.items():
            fingers = shape["fingers"]
            poses = shapes.family(hand, name)
            self.assertEqual(len(poses), len(shapes.WIDTHS))
            for target, pose in zip(shapes.WIDTHS, poses):
                with self.subTest(shape=name, width=target):
                    q = pose["q"]
                    self.assertTrue(np.all((q >= hand.lo) & (q <= hand.hi)))
                    _, frame = hand.frame(q, fingers)
                    self.assertAlmostEqual(float(np.linalg.det(frame)), 1., places=6)
                    self.assertLess(pose["off"], .001)
                    self.assertGreater(float(hand.normals[0] @ frame[:, 0]), .7)
                    self.assertTrue(np.all(hand.normals[fingers] @ frame[:, 0] < -.7))
                    mj.mj_forward(hand.m, hand.d)
                    for contact in hand.d.contact:
                        # Only check links of the hand here. The test rig's
                        # unloaded wrist is centred on the world origin.
                        if np.all(hand.s.geom_finger[contact.geom] >= 0):
                            self.assertGreaterEqual(contact.dist, -.0001)


if __name__ == "__main__":
    unittest.main()
