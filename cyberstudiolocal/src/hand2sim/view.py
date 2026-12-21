"""一只手的画面：手心朝镜头、手指朝上，与录像里的姿势一致，大小按手长取。回放与登记机器人时的预览都用它。"""
from __future__ import annotations

import mujoco
import numpy as np

from .hand import Hand

COLORS = {"thumb": (.95, .45, .2, 1), "index": (.2, .65, .95, 1), "middle": (.35, .8, .4, 1), "ring": (.85, .4, .85, 1),
          "little": (.95, .8, .25, 1)}


class Stage:
    def __init__(self, hand: Hand, size: int):
        s = hand.spec()
        s.visual.headlight.ambient[:] = .45
        s.visual.headlight.diffuse[:] = .7
        s.add_texture(name="sky", type=mujoco.mjtTexture.mjTEXTURE_SKYBOX, builtin=mujoco.mjtBuiltin.mjBUILTIN_GRADIENT,
                      rgb1=[.93, .95, .97], rgb2=[.78, .82, .87], width=256, height=256)
        self.hand, self.model = hand, s.compile()
        self.data, self.view = mujoco.MjData(self.model), mujoco.Renderer(self.model, size, size)
        self.look = mujoco.MjvOption()
        # 碰撞体多半在第 2 组以后，与外观的网格重在一起；外观在第几组各家不一样：哪一组有不参与碰撞的几何体，就只画哪几组
        shown = {int(g) for g, c in zip(self.model.geom_group, self.model.geom_contype | self.model.geom_conaffinity) if not c}
        if shown:
            self.look.geomgroup[:] = [int(i in shown) for i in range(6)]

    def frame(self, q: np.ndarray, marks: dict[str, np.ndarray] | None = None) -> np.ndarray:
        """q 是关节角；marks 是要画的小球：手指 → 手腕坐标系里的位置。返回 RGB。"""
        d = self.data
        d.qpos[:] = q
        mujoco.mj_forward(self.model, d)
        self.view.update_scene(d, "palm", self.look)
        origin, frame = d.site("wrist").xpos, d.site("wrist").xmat.reshape(3, 3)
        scene, radius = self.view.scene, .033 * self.hand.info["hand_length"]
        for name, p in (marks or {}).items():
            mujoco.mjv_initGeom(scene.geoms[scene.ngeom], mujoco.mjtGeom.mjGEOM_SPHERE, [radius, 0, 0], origin + frame @ p,
                                np.eye(3).ravel(), np.array(COLORS[name], np.float32))
            scene.ngeom += 1
        return self.view.render()
