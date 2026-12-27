"""Conditional adhesive model for a recorded execution.

No original artifact or verdict is changed. The constitutive law is a bounded
zero-rest-length point spring plus dissipative relative-velocity damping. It is
an engineering hypothesis, not measured glue rheology or a load certification.
"""

import hashlib
import json
from dataclasses import asdict, dataclass

import mujoco as mj
import numpy as np


@dataclass(frozen=True)
class Parameters:
    assume_hot_adhesive: bool = False
    min_normal_n: float = 0.02
    nozzle_radius_m: float = 0.008
    trigger_fraction: float = 0.3
    deposit_dwell_s: float = 0.03
    patch_radius_m: float = 0.005
    matching_normal_cosine: float = 0.7071067811865476
    stable_speed_m_s: float = 0.02
    stable_angular_speed_rad_s: float = 0.35
    seating_dwell_s: float = 0.1
    stiffness_n_m: float = 300.0
    damping_ns_m: float = 0.5
    tensile_strength_n: float = 1.0
    shear_strength_n: float = 1.0
    force_cap_n: float = 1.0
    maximum_extension_m: float = 0.006

    def __post_init__(self):
        for key, value in asdict(self).items():
            if key != "assume_hot_adhesive" and (not np.isfinite(value) or value <= 0):
                raise ValueError(
                    "Engineering parameters must be positive and finite: " + key
                )
        if type(self.assume_hot_adhesive) is not bool:
            raise ValueError("Heating assumption must be explicit bool")
        if self.matching_normal_cosine > 1 or self.trigger_fraction >= 1:
            raise ValueError("Invalid fractional threshold")


def _owner(m, names):
    roots = {m.body(n).id: n for n in names}
    owner = np.full(m.nbody, -1, int)
    for b in range(1, m.nbody):
        owner[b] = b if b in roots else owner[m.body_parentid[b]]
    return roots, owner


def _local(d, body, point):
    return d.xmat[body].reshape(3, 3).T @ (point - d.xpos[body])


def geometry_key(m, name):
    """Hash local collision geometry, independently of per-clip world poses."""

    def rounded(values, decimals=9):
        values = np.round(values, decimals)
        values[values == 0] = 0.0
        return values

    d = mj.MjData(m)
    mj.mj_fwdPosition(m, d)
    body = m.body(name).id
    _, owner = _owner(m, [name])
    entries = []
    for g in np.flatnonzero((owner[m.geom_bodyid] == body) & (m.geom_contype == 1)):
        matrix = d.xmat[body].reshape(3, 3).T @ d.geom_xmat[g].reshape(3, 3)
        entry = dict(
            type=int(m.geom_type[g]),
            size=rounded(m.geom_size[g]).tolist(),
            pos=rounded(_local(d, body, d.geom_xpos[g])).tolist(),
            rot=rounded(matrix).tolist(),
        )
        if m.geom_type[g] == mj.mjtGeom.mjGEOM_MESH:
            mesh = int(m.geom_dataid[g])
            a, n = int(m.mesh_vertadr[mesh]), int(m.mesh_vertnum[mesh])
            # Use root-local vertices to remove MuJoCo's principal-axis frame.
            points = (
                m.mesh_vert[a : a + n] @ d.geom_xmat[g].reshape(3, 3).T + d.geom_xpos[g]
            )
            points = (points - d.xpos[body]) @ d.xmat[body].reshape(3, 3)
            points = rounded(points, 8)
            points = points[np.lexsort(points.T[::-1])]
            entry = dict(type=int(m.geom_type[g]), root_vertices=points.tolist())
        entries.append(entry)
    if not entries:
        raise ValueError("Missing dynamic collision geometry: " + name)
    return hashlib.sha256(json.dumps(entries, sort_keys=True).encode()).hexdigest()


def loaded_contacts(m, d, owner, a, b, minimum):
    """Return actual solver-loaded contact points with A-outward normals."""
    wrench = np.zeros(6)
    result = []
    for i, con in enumerate(d.contact):
        ga, gb = map(int, con.geom)
        oa, ob = owner[m.geom_bodyid[ga]], owner[m.geom_bodyid[gb]]
        if {oa, ob} != {a, b} or con.dist > 0.0005:
            continue
        mj.mj_contactForce(m, d, i, wrench)
        normal = max(0.0, float(wrench[0]))
        if normal <= 1e-12:
            continue
        direction = np.asarray(con.frame[:3]).copy() * (1 if oa == a else -1)
        result.append((np.asarray(con.pos).copy(), direction, normal))
    return result if sum(v[2] for v in result) >= minimum else []


class Deposition:
    """Record local patches only after continuous loaded nozzle/trigger contact."""

    def __init__(self, m, workpiece, parameters=Parameters()):
        self.m, self.name, self.p = m, workpiece, parameters
        self.body = m.body(workpiece).id
        self.gun = m.body("gluegun_body").id
        _, self.owner = _owner(m, [workpiece, "gluegun_body"])
        self.nozzle = mj.mj_name2id(m, mj.mjtObj.mjOBJ_SITE, "nozzle")
        self.trigger = mj.mj_name2id(m, mj.mjtObj.mjOBJ_JOINT, "trigger_hinge")
        self.key = geometry_key(m, workpiece)
        self.dwell = 0.0
        self.anchor = None
        self.recorded = False
        self.patches = []
        self.peak_nozzle_n = 0.0
        self.peak_trigger_fraction = 0.0
        self.loaded_steps = 0

    def step(self, d, frame):
        if self.nozzle < 0 or self.trigger < 0:
            return
        lo, hi = self.m.jnt_range[self.trigger]
        fraction = float((d.qpos[self.m.jnt_qposadr[self.trigger]] - lo) / (hi - lo))
        self.peak_trigger_fraction = max(self.peak_trigger_fraction, fraction)
        contacts = loaded_contacts(
            self.m, d, self.owner, self.body, self.gun, self.p.min_normal_n
        )
        contacts = [
            v
            for v in contacts
            if np.linalg.norm(v[0] - d.site_xpos[self.nozzle]) <= self.p.nozzle_radius_m
        ]
        if (
            sum(v[2] for v in contacts) < self.p.min_normal_n
            or fraction < self.p.trigger_fraction
        ):
            self.dwell, self.anchor, self.recorded = 0.0, None, False
            return
        force = sum(v[2] for v in contacts)
        point = sum(v[2] * v[0] for v in contacts) / force
        normal = sum(v[2] * v[1] for v in contacts) / force
        normal /= np.linalg.norm(normal)
        local = _local(d, self.body, point)
        self.loaded_steps += 1
        self.peak_nozzle_n = max(self.peak_nozzle_n, force)
        if (
            self.anchor is None
            or np.linalg.norm(local - self.anchor) > self.p.patch_radius_m
        ):
            self.anchor, self.dwell, self.recorded = local.copy(), 0.0, False
        self.dwell += self.m.opt.timestep
        if self.dwell + 1e-12 < self.p.deposit_dwell_s or self.recorded:
            return
        self.recorded = True
        if any(
            np.linalg.norm(np.asarray(v["local_point_m"]) - local)
            <= self.p.patch_radius_m
            for v in self.patches
        ):
            return
        self.patches.append(
            dict(
                object=self.name,
                geometry_sha256=self.key,
                local_point_m=local.tolist(),
                local_normal=(d.xmat[self.body].reshape(3, 3).T @ normal).tolist(),
                frame=int(frame),
                time_s=float(d.time),
                continuous_loaded_dwell_s=float(self.dwell),
                normal_n=float(force),
                trigger_fraction=fraction,
                status="Conditional deposition candidate; adhesive presence and heat unmeasured",
            )
        )

    def report(self):
        reason = None
        if self.nozzle < 0 or self.trigger < 0:
            reason = "Missing physical nozzle site or passive trigger joint"
        elif not self.patches:
            reason = "No continuous loaded nozzle contact with sufficient actual trigger displacement"
        return dict(
            patches=self.patches,
            nontrigger_reason=reason,
            loaded_nozzle_trigger_substeps=self.loaded_steps,
            peak_nozzle_normal_n=self.peak_nozzle_n,
            peak_trigger_fraction=self.peak_trigger_fraction,
        )
