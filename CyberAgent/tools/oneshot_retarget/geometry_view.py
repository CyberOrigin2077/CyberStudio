"""Pack the simulated rigid meshes and poses for local browser playback."""

import mujoco as mj
import numpy as np

from .common import DT, require
from .mechanisms import scene_support_ids

SCENE_SCHEMA = "christmas_series_v6_view_v1"

TYPES = {
    int(getattr(mj.mjtGeom, "mjGEOM_" + name.upper())): name
    for name in ("box", "sphere", "capsule", "cylinder", "mesh")
}


def pack(binary, values, dtype):
    binary.extend(bytes(-len(binary) % 4))
    offset = len(binary)
    binary.extend(np.asarray(values, dtype=dtype).tobytes())
    return offset


def body(model, name):
    index = mj.mj_name2id(model, mj.mjtObj.mjOBJ_BODY, name)
    require(index > 0, "Missing body " + name)
    return index


def geometry(model, states, targets, names, labels, scene_supports=None):
    """Export world FK for the native articulated hierarchy without retargeting it."""
    count = len(states)
    require(states.shape == (count, model.nq), "Wrong state width")
    require(targets.shape == (count, len(names), 7), "Wrong target shape")
    require(np.isfinite(states).all() and np.isfinite(targets).all(), "Nonfinite poses")
    roots = [body(model, name) for name in names]
    hands = [body(model, side + "_palm") for side in ("left", "right")]
    owner = np.full(model.nbody, -1, int)
    hand_owner = np.full(model.nbody, -1, int)
    owner[roots] = np.arange(len(roots))
    hand_owner[hands] = np.arange(2)
    for b in range(1, model.nbody):
        parent = model.body_parentid[b]
        if owner[b] < 0:
            owner[b] = owner[parent]
        if hand_owner[b] < 0:
            hand_owner[b] = hand_owner[parent]
    require(
        not np.any((owner >= 0) & (hand_owner >= 0)), "Object and hand roots overlap"
    )
    support_ids = (
        set(map(int, scene_support_ids(model, scene_supports)))
        if scene_supports is not None
        else set()
    )
    support_bounds = []
    binary, geoms, meshes = bytearray(), [], {}
    for g in range(model.ngeom):
        is_support = g in support_ids
        if not is_support and (
            model.geom_group[g] not in (0, 1) or model.geom_rgba[g, 3] <= 0
        ):
            continue
        b = int(model.geom_bodyid[g])
        # Object collision envelopes and invisible collision meshes are omitted.
        if (
            not is_support
            and model.geom_group[g] == 0
            and (owner[b] >= 0 or model.geom_type[g] == mj.mjtGeom.mjGEOM_MESH)
        ):
            continue
        kind = TYPES.get(int(model.geom_type[g]))
        require(kind is not None, "Unsupported visible geometry")
        material = int(model.geom_matid[g])
        color = (
            model.mat_rgba[material] if material >= 0 else model.geom_rgba[g]
        ).copy()
        if is_support:
            # Collision-only support groups still need an identifiable surface.
            # Preserve all physical dimensions, applying visibility only here.
            color[:3] = np.maximum(color[:3], [0.16, 0.20, 0.18])
            color[3] = 1.0
            if model.geom(g).name != "floor":
                size = model.geom_size[g]
                extent = (
                    np.array([size[0], size[0], size[1]])
                    if kind == "cylinder"
                    else np.full(3, size[0])
                    if kind == "sphere"
                    else np.array([size[0], size[0], size[1] + size[0]])
                    if kind == "capsule"
                    else size
                    if kind == "box"
                    else np.full(3, model.geom_rbound[g])
                )
                turn = np.empty(9)
                mj.mju_quat2Mat(turn, model.geom_quat[g])
                span = np.abs(turn.reshape(3, 3)) @ extent
                support_bounds.extend(
                    [model.geom_pos[g] - span, model.geom_pos[g] + span]
                )
        item = dict(
            id=g,
            body=b,
            bodyName=model.body(b).name,
            name=model.geom(g).name or model.body(b).name,
            type=kind,
            size=model.geom_size[g].tolist(),
            pos=model.geom_pos[g].tolist(),
            quat=np.roll(model.geom_quat[g], -1).tolist(),
            rgba=color.tolist(),
            hand=int(hand_owner[b]) if hand_owner[b] >= 0 else None,
            object=int(owner[b]),
        )
        if is_support:
            item["sceneSupport"] = True
        if kind == "mesh":
            mesh = int(model.geom_dataid[g])
            if mesh not in meshes:
                v, f = int(model.mesh_vertadr[mesh]), int(model.mesh_faceadr[mesh])
                nv, nf = int(model.mesh_vertnum[mesh]), int(model.mesh_facenum[mesh])
                faces = model.mesh_face[f : f + nf]
                require(
                    nv > 0 and nf > 0 and faces.min() >= 0 and faces.max() < nv,
                    "Invalid mesh topology",
                )
                small = nv < 65536
                meshes[mesh] = dict(
                    name=model.mesh(mesh).name,
                    count=nv,
                    faces=nf,
                    vertices=pack(binary, model.mesh_vert[v : v + nv], "<f4"),
                    indices=pack(binary, faces, "<u2" if small else "<u4"),
                    indexType="u16" if small else "u32",
                )
            item["mesh"] = meshes[mesh]
        geoms.append(item)
    skeleton, tipids = [], []
    for side, root in zip(("left", "right"), hands, strict=True):
        palm = mj.mj_name2id(model, mj.mjtObj.mjOBJ_BODY, side + "_palm_link")
        palm = palm if palm > 0 else root
        fingers = [
            [
                body(model, f"{side}_finger{digit}_link{j}")
                for j in range(1, 6 if digit == 1 else 5)
            ]
            for digit in range(1, 6)
        ]
        for chain in fingers:
            require(
                all(model.body_parentid[b] == a for a, b in zip(chain, chain[1:])),
                "Broken articulated finger chain",
            )
        skeleton.append(dict(palm=int(palm), root=int(root), fingers=fingers))
        tips = [
            mj.mj_name2id(model, mj.mjtObj.mjOBJ_SITE, f"{side}_finger{digit}_tip")
            for digit in range(1, 6)
        ]
        require(min(tips) >= 0, "Missing fingertip site")
        tipids.append(tips)
    data = mj.MjData(model)
    poses = np.empty((count, model.nbody, 7))
    tips = np.empty((count, 2, 5, 3))
    for i, qpos in enumerate(states):
        data.qpos[:] = qpos
        mj.mj_kinematics(model, data)
        poses[i] = np.c_[data.xpos, np.roll(data.xquat, -1, axis=1)]
        tips[i] = data.site_xpos[tipids]
    objects = poses[:, roots]
    cloud = np.r_[targets[:, :, :3].reshape(-1, 3), tips.reshape(-1, 3)]
    lo, hi = np.percentile(cloud, [1, 99], axis=0)
    if support_bounds:
        lo = np.minimum(lo, np.min(support_bounds, axis=0))
        hi = np.maximum(hi, np.max(support_bounds, axis=0))
    description = dict(
        schema=SCENE_SCHEMA,
        frames=count,
        dt=DT,
        bodyCount=model.nbody,
        geoms=geoms,
        objects=[
            dict(
                name=name,
                label=label,
                body=b,
                bodies=np.flatnonzero(owner == k).tolist(),
            )
            for k, (name, label, b) in enumerate(zip(names, labels, roots, strict=True))
        ],
        skeleton=skeleton,
        posesOffset=pack(binary, poses, "<f4"),
        tipsOffset=pack(binary, tips, "<f4"),
        targetOffset=pack(binary, targets[:, :, [0, 1, 2, 4, 5, 6, 3]], "<f4"),
        bounds=dict(
            center=((lo + hi) / 2).tolist(),
            radius=max(0.2, float(np.linalg.norm(hi - lo)) * 0.60),
        ),
        bytes=len(binary),
        handModel="Articulated CyberDex",
        handRootFrame="Native forearm",
    )
    if scene_supports is not None:
        description["sceneSupports"] = scene_supports
    return description, binary, objects
