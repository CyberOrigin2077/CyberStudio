"""Offline native palm-contact partitions; sensor placement remains hypothetical."""

import re

import mujoco as mj
import numpy as np

from .common import require as _require


def _owners(m, names):
    roots = [int(m.body(name).id) for name in names]
    owner = np.full(m.nbody, -1, int)
    for b in range(m.nbody):
        p = b
        while p:
            if p in roots:
                owner[b] = roots.index(p)
                break
            p = int(m.body_parentid[p])
    return owner


def _palm_geoms(m):
    result = {}
    for g in np.flatnonzero(m.geom_contype == 4):
        body = int(m.geom_bodyid[g])
        name = m.body(body).name or ""
        _require(name.startswith(("left_", "right_")), "Unknown native hand owner")
        current = body
        finger = False
        while current:
            if re.fullmatch(
                r"(?:left|right)_finger[1-5]_link[1-5]", m.body(current).name or ""
            ):
                finger = True
                break
            current = int(m.body_parentid[current])
        label = (name + " " + (m.geom(int(g)).name or "")).lower()
        if finger or "wrist" in label or "forearm" in label:
            continue
        side = int(name.startswith("right_"))
        palm = mj.mj_name2id(
            m, mj.mjtObj.mjOBJ_BODY, ("left", "right")[side] + "_palm_link"
        )
        if palm >= 0 and name == ("left", "right")[side] + "_palm":
            # The free root is the forearm on a model with a separate palm.
            continue
        if palm < 0:
            _require(
                name == ("left", "right")[side] + "_palm" and "palm_link" in label,
                "Unknown legacy pure-palm geometry",
            )
            palm = body
        _require(body == palm, "Unknown pure-palm geometry frame")
        result[int(g)] = (side, palm)
    _require(
        {v[0] for v in result.values()} == {0, 1}, "Both native pure palms required"
    )
    return result


def _partition(m, palms, mapping):
    rows = mapping["channels"]
    ids = [f"tactile_{i:02d}" for i in range(5, 11)]
    _require(
        len({r["channel"] for r in rows}) == len(rows), "Duplicate mapping channels"
    )
    chosen = [next((r for r in rows if r["channel"] == key), None) for key in ids]
    _require(all(r is not None for r in chosen), "Missing palm mapping channels")
    data = mj.MjData(m)
    mj.mj_fwdPosition(m, data)
    parts = []
    for h, side in enumerate(("left", "right")):
        bodies = {body for which, body in palms.values() if which == h}
        _require(len(bodies) == 1, "Multiple native palm frames")
        body = bodies.pop()
        vertices = []
        for g, (which, _) in palms.items():
            if which != h:
                continue
            _require(
                m.geom_type[g] == mj.mjtGeom.mjGEOM_MESH, "Native palm mesh required"
            )
            mid = int(m.geom_dataid[g])
            a = int(m.mesh_vertadr[mid])
            n = int(m.mesh_vertnum[mid])
            world = (
                m.mesh_vert[a : a + n] @ data.geom_xmat[g].reshape(3, 3).T
                + data.geom_xpos[g]
            )
            vertices.append((world - data.xpos[body]) @ data.xmat[body].reshape(3, 3))
        # The palm X axis points distally. Detect which local Y direction
        # points toward the thumb from the index and little finger mounts.
        uv = np.concatenate(vertices)[:, [1, 0]]
        low = uv.min(0)
        span = uv.max(0) - low
        _require(
            np.isfinite(uv).all() and (span > 0.001).all(), "Degenerate palm bounds"
        )
        xy = np.asarray([r[side + "_render_xy"] for r in chosen], float)
        _require(
            xy.shape == (6, 2) and np.isfinite(xy).all(),
            "Invalid palm mapping coordinates",
        )
        extent = xy.max(0) - xy.min(0)
        _require((extent > 0).all(), "Degenerate mapping")
        seeds = (xy - xy.min(0)) / extent
        knuckles = [
            mj.mj_name2id(m, mj.mjtObj.mjOBJ_BODY, f"{side}_finger{f}_link1")
            for f in (2, 5)
        ]
        mirrored = (
            min(knuckles) >= 0
            and m.body_pos[knuckles[0], 1] < m.body_pos[knuckles[1], 1]
        )
        if (h == 1) != mirrored:
            seeds[:, 0] = 1 - seeds[:, 0]
        seeds[:, 1] = 1 - seeds[:, 1]
        parts.append(dict(body=body, low=low, span=span, seeds=seeds))
    return parts, chosen


def _region(part, local):
    uv = (np.asarray(local)[[1, 0]] - part["low"]) / part["span"]
    return int(np.argmin(np.sum((part["seeds"] - uv) ** 2, axis=1)))
