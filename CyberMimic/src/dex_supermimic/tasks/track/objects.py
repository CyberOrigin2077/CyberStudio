"""Route A object adapters: the only place that knows an object. Each adapter gives the scene entity, the tracked
state (a small vector, compared with the reference obj_state), an observation of its internal state, its reset
position, how to place it, and how to restore its internal state at a reference start."""
from __future__ import annotations

import math

import torch
from mjlab.managers.event_manager import requires_model_fields

from dex_supermimic.tasks.unbox import cut_mdp as cm
from dex_supermimic.tasks.unbox import mdp as um


class CartonTape:
    """Carton with a cuttable tape seam (cut_mdp): state = cut fraction, internal = tape cell bitmap."""
    entity = "carton"

    @staticmethod
    def state(env):
        return cm.cut_fraction(env).unsqueeze(-1)

    @staticmethod
    def obs(env):
        return cm.tape_obs(env)

    @staticmethod
    def start_pos(env):
        return env._carton_start  # written by unbox.mdp.reset_carton (env frame)

    @staticmethod
    def set_pose(env, env_ids, root_w, pos_env):
        env.scene["carton"].write_root_state_to_sim(root_w, env_ids=env_ids)
        env._carton_start[env_ids] = pos_env

    @staticmethod
    def restore(env, env_ids, internal):
        cm._init(env)
        env._tape[env_ids] = internal > 0.5  # reset_tape left _tape_fresh = 3: no cutting on the first steps


class CartonFlaps:
    """Carton with four hinged top flaps (unbox.mdp): state = openness of each flap, angle / 90 deg clipped to [0, 1]
    (user 2026-12-09: open = 90 deg, beyond does not matter); internal = the four hinge angles (rad)."""
    entity = "carton"
    OPEN = math.pi / 2

    @staticmethod
    def state_of(angles):
        return (angles / CartonFlaps.OPEN).clamp(0.0, 1.0)

    @staticmethod
    def state(env):
        return CartonFlaps.state_of(um.flap_angles(env))

    @staticmethod
    def obs(env):
        return um.flap_angles(env)

    start_pos = CartonTape.start_pos
    set_pose = CartonTape.set_pose

    @staticmethod
    def restore(env, env_ids, internal):
        ids = um._flap_ids(env)
        env.scene["carton"].write_joint_state_to_sim(internal, torch.zeros_like(internal), joint_ids=ids, env_ids=env_ids)


class CartonTapeFlapsKnife:
    """phaseC (2026-12-10) cut -> flap: carton with the tape seam and four flaps, plus the knife entity welded to the right
    forearm while held. state = [cut fraction, openness of the four flaps]; internal = [tape cells (32), flap angles (4),
    knife held (1), knife pose in the env frame (7: pos, quat wxyz)]. step(): the knife weld follows the reference's
    held flag at the clock (release = the reference puts the knife down); the majors spring up to the measured rest
    angle once the tape is cut (FLAP_STIFFNESS is 0, so a small opening torque until the rest angle)."""
    entity = "carton"
    N_TAPE = 32
    POP_ANGLE = math.radians(45.0)   # user 2026-12-10: majors rise 45 deg after the cut
    POP_STEPS = 25                   # 0.5 s
    POP_CUT = 0.95

    @staticmethod
    def state(env):
        return torch.cat([cm.cut_fraction(env).unsqueeze(-1), CartonFlaps.state(env)], dim=-1)

    @staticmethod
    def obs(env):
        return torch.cat([cm.tape_obs(env), um.flap_angles(env)], dim=-1)

    start_pos = CartonTape.start_pos
    set_pose = CartonTape.set_pose

    @staticmethod
    def restore(env, env_ids, internal):
        T = CartonTapeFlapsKnife.N_TAPE
        CartonTape.restore(env, env_ids, internal[:, :T])
        CartonFlaps.restore(env, env_ids, internal[:, T:T + 4])
        pose = internal[:, T + 5:T + 12].clone(); pose[:, :2] += env._tr_dxy[env_ids]
        root = torch.zeros(len(env_ids), 13, device=env.device)
        root[:, :3] = pose[:, :3] + env.scene.env_origins[env_ids]; root[:, 3:7] = pose[:, 3:7]
        env.scene["knife"].write_root_state_to_sim(root, env_ids=env_ids)
        # majors already sprung up if the tape is (nearly) cut at this reference step
        if not hasattr(env, "_pop_done"):
            env._pop_done = torch.zeros(env.num_envs, dtype=torch.bool, device=env.device)
        # (2026-12-10: was "tape cut"; the spring-up now waits for the reference, so a reset between the cut and the
        # spring-up must still spring) -> done if the restored majors are already up
        maj = list(um.MAJORS)
        env._pop_done[env_ids] = (internal[:, T + torch.tensor(maj, device=env.device)] > math.radians(1.0)).all(1)  # already sprung (or springing)

    @staticmethod
    def step(env):
        T = CartonTapeFlapsKnife.N_TAPE
        ids = um._flap_ids(env); maj = list(um.MAJORS)
        ang = um.flap_angles(env)[:, maj]
        # one spring-up per episode: from the step the tape becomes cut until both majors reach the rest angle
        if not hasattr(env, "_pop_ref"):  # only when the reference has the spring-up (not in the cut-only reference)
            env._pop_ref = bool(env._tr["state"][:, 1:3].max() > 0.2)
        # ... and when the reference has them up at this step (2026-12-10: popping while the left hand still clamped the
        # end pinned a major under its fingers and the releasing hand swept it down to 17 deg)
        ref_up = env._tr["state"][env._tr_k, 1:3].min(1).values > 0.01
        popping = (cm.cut_fraction(env) >= CartonTapeFlapsKnife.POP_CUT) & ~env._pop_done & env._pop_ref & ref_up
        # done within 0.5 deg (2026-12-10 bug: a major sagging to 44.99 deg was never "done" and was pinned at 45 deg every
        # step for the rest of the episode; a mid-episode reset (done) let it sag -> recording and replay differed)
        env._pop_done |= popping & (ang >= CartonTapeFlapsKnife.POP_ANGLE - math.radians(0.5)).all(1)
        popping &= ~env._pop_done
        # (2026-12-10) a torque either did not beat the hinge friction (0.01 N m: 10 deg) or flung the light flap: the
        # spring-up is kinematic instead, POP_STEPS steps from where the major is to the rest angle
        if popping.any():
            e = popping.nonzero().flatten()
            # never pull back a major that is already past the rest angle
            new = torch.maximum(ang[e], (ang[e] + CartonTapeFlapsKnife.POP_ANGLE / CartonTapeFlapsKnife.POP_STEPS).clamp(max=CartonTapeFlapsKnife.POP_ANGLE))
            jid = [ids[i] for i in maj]
            env.scene["carton"].write_joint_state_to_sim(new, torch.zeros_like(new), joint_ids=jid, env_ids=e)


@requires_model_fields("actuator_gainprm", "actuator_biasprm")
def holding_stiffness(env, env_ids=None, scale: float = 10.0, hands: tuple = ("left", "right")):
    """phaseC step event (connect scene; G1: both hands, the right one grips the knife by contact): the finger servos are `scale` x stiffer (kv x sqrt) while the
    reference holds the knife (the cut: the clamp needs it to keep the carton still at 2 N), normal otherwise (the
    flap reference was recorded with normal servos; stiff fingers push a major open early). Mirrors the real hand
    gripping hard while cutting and relaxing to open the flaps."""
    if not hasattr(env, "_tr"):
        return
    m = env.sim.mj_model
    if not hasattr(env, "_hold_ctrl"):
        env._hold_ctrl = torch.tensor([i for i in range(m.nu) if any(m.actuator(i).name.startswith(f"{h}/{h}_finger") for h in hands)], device=env.device)
    T = CartonTapeFlapsKnife.N_TAPE
    strong = env._tr["internal"][env._tr_k, T + 4] > 0.5
    s = torch.where(strong, scale, 1.0).unsqueeze(1)
    c = env._hold_ctrl; g0 = env.sim.get_default_field("actuator_gainprm"); b0 = env.sim.get_default_field("actuator_biasprm")
    env.sim.model.actuator_gainprm[:, c, 0] = g0[c, 0] * s
    env.sim.model.actuator_biasprm[:, c, 1] = b0[c, 1] * s
    env.sim.model.actuator_biasprm[:, c, 2] = b0[c, 2] * s.sqrt()


_ADAPTERS = {"carton_tape": CartonTape, "carton_flaps": CartonFlaps, "carton_tape_flaps_knife": CartonTapeFlapsKnife}


def get(name: str):
    return _ADAPTERS[name]
