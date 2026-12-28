"""Temporal ownership of an object, inferred from same-hand evidence."""

import numpy as np

from .interaction import ramp


def spans(mask):
    edges = np.diff(np.r_[False, mask, False].astype(int))
    return list(
        zip(np.flatnonzero(edges > 0), np.flatnonzero(edges < 0) - 1, strict=True)
    )


def contact_windows(c, sensors, k):
    """Start with joint transport and split only confirmed changes of owner.

    Missing gloves or annotation edges alone never authorize transfer of a
    load. A sustained interval must have an observed recipient and withdrawal
    of the giver, or explicit transfer semantics with a receiving load.
    """
    a, b = c["timeline"][k]
    n = int(c["n"])
    if a < 0:
        return {}, set()
    if not c["rest"][k, 0]:
        a = 0
    if not c["rest"][k, 1]:
        b = n - 1
    t = np.arange(n)
    active = (t >= a) & (t <= b)
    edges = (c["edges"][:, k, :] > 0) & active[:, None]
    on = edges & sensors["on"]
    hands = np.flatnonzero(on.any(axis=0))
    whole = {h: [(a, b)] for h in hands}
    if len(hands) != 2:
        return whole, set(hands)
    # Suppress brief holes caused by missing timestamps or edge sampling.
    hold = max(4, int(round(0.36 / float(c["dt"]))))
    for h in hands:
        for u, v in spans(~edges[:, h]):
            if u > a and v < b and v - u + 1 < hold:
                edges[u : v + 1, h] = True
    explicit = np.isin(c["verbs"], ["transfer", "handover", "pass"])
    solo = set()
    retained = active[:, None] & np.ones((1, 2), bool)
    palm = c["hand21_world_m"][:, :, [4, 8, 12], :].mean(2)
    reach = np.linalg.norm(palm - c["target"][:, k, None, :3], axis=2)
    separation = max(0.12, 0.5 * np.linalg.norm(c["extent"][k, :2]) + 0.04)
    for h in hands:
        for u, v in spans(edges[:, h] & ~edges[:, 1 - h]):
            if v - u + 1 < hold:
                continue
            span = slice(u, v + 1)
            if on[span, h].sum() < 3:
                continue
            far = np.sum(reach[span, 1 - h] > separation)
            if far < 0.4 * (v - u + 1) and not explicit.any():
                continue
            solo.add(h)
            retained[span, 1 - h] = False
    if not solo:
        return whole, solo
    windows = {h: spans(retained[:, h]) for h in hands}
    return windows, solo


def distance(t, windows):
    return np.minimum.reduce(
        [np.maximum(np.maximum(a - t, t - b), 0) for a, b in windows]
    )


def presence(t, windows):
    return 1 - ramp(distance(t, windows) / 2)


def first_touch(c, sensors, k, h, a):
    """Preserve a leading hand's contact before a jointly loaded pickup."""
    if a <= 0:
        return a
    loaded = (c["edges"][: a + 1, k] > 0) & sensors["on"][: a + 1]
    if not loaded[a].all() or loaded[:a, 1 - h].any():
        return a
    # Work backwards from pickup. A separate, earlier touch is not a hold.
    gap = max(1, round(0.10 / float(c["dt"])))
    touch = a
    for t in np.flatnonzero(loaded[:a, h])[::-1]:
        if touch - t > gap + 1:
            break
        touch = int(t)
    return touch


def retime(c, grips, events, strength, *, on=None, release_only=False):
    """Align an existing grasp boundary with the measured change on that hand.

    A change in load during transport is not authorization to drop the part.
    Leave all poses and all unobserved or missing boundaries alone.
    """
    updates = {}
    n = int(c["n"])
    for g in grips:
        k, h = g.k, g.h
        start, end = c["timeline"][k]
        held = c.get("steady", {}).get((k, h))
        spans = g.info.get("windows", [(start, end)])
        if held is not None and len(spans) == 1:
            spans = [(spans[0][0], held)]
        new = []
        for a, b in spans:
            ends = [a, b]
            for i, phase in enumerate(("rise", "fall")):
                if release_only and phase == "rise":
                    continue
                candidates = [
                    e
                    for e in events
                    if e["handIndex"] == h
                    and e["transition"] == phase
                    and e["sim"] is not None
                    and abs(e["sim"] - ends[i]) <= 6
                ]
                if not candidates or ends[i] in (0, n - 1):
                    continue
                event = min(candidates, key=lambda e: abs(e["sim"] - ends[i]))
                error = event["frame"] - event["sim"]
                if abs(error) <= 3 or (release_only and error < 0):
                    continue
                shift = round(strength * error)
                if phase == "rise" and shift > 0 and on is not None:
                    # An increase in pressure can follow first contact. Do not
                    # postpone the reach past a hand already carrying weight.
                    loaded = np.flatnonzero(on[a : a + shift, h])
                    if loaded.size:
                        shift = int(loaded[0])
                ends[i] += shift
            new.append((max(0, ends[0]), min(n - 2, ends[1]) if b < n - 1 else b))
        if (
            new != spans
            and all(b - a >= 4 for a, b in new)
            and all(prev[1] < curr[0] for prev, curr in zip(new, new[1:]))
        ):
            updates[k, h] = new
    return updates


def support_until(c, sensors):
    """A part can stop moving before the hand stops steadying it.

    Extend only the existing grasp, while a second part is still being
    placed. Require the same hand, same object and measured load throughout,
    allowing brief sensor gaps. A later isolated touch is a new action.
    """
    result = {}
    ends = c["timeline"][:, 1]
    gap = max(1, round(0.10 / float(c["dt"])))
    for k, (a, b) in enumerate(c["timeline"]):
        if a < 0 or b >= ends.max() or not c["rest"][k, 1]:
            continue
        same = c["edges"][:, k] > 0
        active = same & sensors["on"]
        sustain = active | (same & sensors.get("sustained", False))
        for h in np.flatnonzero(active[max(a, b - gap) : b + 1].any(0)):
            end = b
            for t in np.flatnonzero(sustain[b + 1 :, h]) + b + 1:
                if t - end > gap or t >= int(c["n"]) - 2 * gap - 1:
                    break
                end = t
            if end - b >= gap:
                result[(int(k), int(h))] = int(end)
    return result


def clearance_cost(layout, c, grips, frames=(0,)):
    """Two otherwise feasible pinches must fit at the same time."""
    from .grip import move

    if len(grips) != 2:
        return 0.0
    q = np.vstack([g.q for g in grips])
    hands = layout.hand
    overlap = 0.0
    for t in frames:
        pose = c["target"][t]
        w = np.vstack([move(g.wrist, pose[g.k]) for g in grips])
        layout.set(pose, w, q)
        for row in layout.d.contact:
            a, b = row.geom
            x, y = hands[row.geom]
            if (
                (x >= 0 and y >= 0 and x != y)
                or (x >= 0 and layout.object[b] >= 0 and grips[x].k != layout.object[b])
                or (y >= 0 and layout.object[a] >= 0 and grips[y].k != layout.object[a])
            ):
                overlap = max(overlap, 0.002 - row.dist)
    return 60000.0 * overlap


def support_grasps(layout, c, ranked, support):
    """Rank simultaneous grips over the interval where the parts converge."""
    a = min(c["timeline"][k, 1] for k, h in support)
    b = min(max(support.values()), c["timeline"][:, 1].max())
    frames = np.unique(np.linspace(a, b, 9, dtype=int))

    def cost(i):
        score, grips = ranked[i]
        return score + clearance_cost(layout, c, grips, frames)

    return sorted(range(len(ranked)), key=cost)


def exchange_cost(c, ref, g):
    """Retain the measured height of each grasp during a vertical handoff."""
    from .kinematics import rotation

    k, h = g.k, g.h
    extent = c["extent"][k]
    if extent[2] < 1.5 * max(extent[:2]) or not g.patches:
        return 0.0
    use = (c["edges"][:, k] > 0).all(1) & ref["valid"].all(1)
    if use.sum() < 4:
        return 0.0
    pose = c["target"][use, k]
    hand = c["hand21_world_m"][use, h]
    midpoint = 0.5 * (hand[:, 4] + hand[:, [8, 12, 16]].mean(1))
    z = rotation(pose[:, 3:]).inv().apply(midpoint - pose[:, :3])[:, 2]
    height = np.mean([p.point[2] for p in g.patches])
    return float(((height - np.median(z)) / (0.09 * extent[2])) ** 2)


def share(layout, c, group, sensors, gain):
    """Exchange the load as the receiving fingers close on the material."""
    from .force import forces

    lone = [g for g in group if g.info.get("solo")]
    if len(group) < 2 or not lone:
        return forces(layout, c, group, sensors, gain)
    torque, cost = forces(layout, c, group, sensors, gain)
    for g in lone:
        one, score = forces(layout, c, [g], sensors, gain)
        cost += score
        if sensors is None or g.h not in one:
            continue
        other = next(q for q in group if q is not g)
        t = np.arange(c["n"])
        overlap = presence(t, other.info["windows"])
        w = ramp((overlap - 0.05) / 0.95)[:, None]
        torque[g.h] = w * torque[g.h] + (1.0 - w) * one[g.h]
    return torque, cost
