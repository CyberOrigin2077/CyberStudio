import numpy as np


def plan(obs):
    # Approach the near end, close all five fingers, then lift by 20 cm.
    width, length, height = obs["size_mm"]
    target = np.array(obs["origin_world"]) - obs["wrist_base_world"][:3]
    target -= np.array(obs["y_axis"]) * min(.073, length / 4000)
    # Keep broad rims and tall objects clear of the palm.
    depth = max(.024, height / 1000 - .009) if width > 90 or height > 120 else max(.016, height / 3000)
    target += [.04081, -.05595, .10155 + depth]
    wrist = [1.100, .633, .432]
    opened = [.654,-1.484,.850,.936, .229,.698,.617,1.293, .229,.638,1.036,.852,
              .208,.476,1.055,.789, .319,.348,.654,1.018]
    closed = [1.074,-.657,1.256,-.257, .584,.153,2.048,-.373, .926,.027,1.771,-.467,
              .918,.068,1.616,-.317, .929,.162,1.320,-.007]
    ready = np.concatenate([target, wrist, opened])
    grip = np.concatenate([target, wrist, closed])
    high = grip.copy()
    high[2] += .2
    hover = ready.copy()
    hover[:3] += [-.00708, -.01945, .07728]
    above = hover.copy()
    above[2] = min(hover[2] + .15, max(hover[2], -.012))
    keys = [(0, np.array(obs["q0"])), (39, above), (51, hover), (70, ready),
            (74, ready), (95, grip), (100, grip), (144, high), (200, high)]
    motion = []
    for (i, a), (j, b) in zip(keys, keys[1:]):
        u = np.arange(1, j - i + 1)[:, None] / (j - i)
        motion.append(a + (b - a) * u * u * (3 - 2 * u))
    return np.vstack(motion).tolist()
