"""Route A object adapters: the only place that knows an object. Each adapter gives the scene entity, the tracked
state (a small vector, compared with the reference obj_state), an observation of its internal state, its reset
position, how to place it, and how to restore its internal state at a reference start."""
from __future__ import annotations

import torch

from dex_supermimic.tasks.unbox import cut_mdp as cm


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


_ADAPTERS = {"carton_tape": CartonTape}


def get(name: str):
    return _ADAPTERS[name]
