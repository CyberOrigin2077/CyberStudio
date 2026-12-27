"""Live hinge-control correction using only the integrated state at this tick.

The feedback changes servo targets. Passive bodies, clock, wrist motion,
joint limits, force limits, and all model constants remain untouched.
"""

import mujoco as mj
import numpy as np

from .grip import button
from .interaction import ramp


def follow(m, layout, cmd, c, grips):
    feature = button(layout)
    if feature is None:
        return {}
    slider, g = feature
    group = [x for x in grips if x.k == layout.object[g]]
    if len(group) != 1:
        return {}
    grip = group[0]
    travel = grip.info["travel"]
    a, b = c["timeline"][grip.k]
    h = grip.h
    channels = slice(h * 21, (h + 1) * 21)
    ctrl = cmd["ctrl"]
    lo, hi = m.actuator_ctrlrange[channels].T
    axis = grip.axis @ grip.jac[0]
    direction = -axis / max(1e-6, axis @ axis)
    stride = cmd["stride"]
    d = mj.MjData(m)
    d.qpos[layout.q] = cmd["initial"].reshape(2, 21)
    offset = peak = 0.0
    count = 0
    for step in range(len(ctrl)):
        t = step / stride
        d.qpos[layout.base] = cmd["wrist"][step]
        d.qvel[layout.dof[:, :6]] = cmd["velocity"][step]
        # Regulate the depression with an integral limited to a fraction of
        # one stroke. A blocked cap cannot drive prolonged extra compression.
        active = ramp(min(t - a, b - t) / 1.5)
        measured = d.qpos[m.jnt_qposadr[slider]]
        error = 0.86 * travel - measured
        offset = np.clip(offset + 0.035 * error, -0.55 * travel, 0.55 * travel) * active
        if offset:
            ctrl[step, channels] = np.clip(
                ctrl[step, channels] + direction * offset, lo + 0.01, hi - 0.01
            )
            peak = max(peak, abs(offset))
            count += 1
        d.ctrl[:42] = ctrl[step]
        mj.mj_step(m, d)
    return dict(
        kind="spring_displacement",
        ticks=count,
        maximumCorrectionM=peak,
        finalTime=d.time,
    )
