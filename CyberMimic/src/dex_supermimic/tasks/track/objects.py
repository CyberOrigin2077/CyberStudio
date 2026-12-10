"""Route A object adapters: the only place that knows an object. Each adapter gives the scene entity, the tracked
state (a small vector, compared with the reference obj_state), an observation of its internal state, its reset
position, how to place it, and how to restore its internal state at a reference start."""
from __future__ import annotations

import math

import torch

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


_ADAPTERS = {"carton_tape": CartonTape, "carton_flaps": CartonFlaps}


def get(name: str):
    return _ADAPTERS[name]
