"""Integrate the selected command once and seal its physical traces."""

from concurrent.futures import ProcessPoolExecutor

import mujoco as mj
import numpy as np

from . import arm_limits as arm
from . import body_observations as body
from . import cyberhand as native
from . import footing, fused
from .body_tracking import Tracking
from .common import plain, read, require, save, sha
from .freeze import arrays, code, guard, hashes, write_arrays
from .rollout import rollout


def context(raw, folder, expected):
    require(hashes(folder) == expected, "Different scene")
    info = read(folder / "scene.json")
    m = mj.MjModel.from_xml_path(str(folder / "scene.xml"))
    c = arrays(folder / "observed.npz")
    obs = body.load(raw, c)
    if info.get("motionReference") == "fused":
        require(
            not obs["metadata"]["wrist_diagnostic_only"]
            and np.array_equal(c["hand21_world_m"][:, :, 0], obs["joints"][:, 20:22]),
            "Disconnected fused wrist",
        )
        prior = fused.upper_body(obs)
    else:
        prior = footing.load(raw, c)
    c.update(upper_body_prior=prior, body_objective=Tracking(obs))
    ref = arrays(folder / "reference.npz")
    sensors = arrays(folder / "sensor.npz")
    return info, m, c, ref, sensors


def execute(job):
    raw, folder, expected, dest, policy = job
    info, m, c, ref, sensors = context(raw, folder, expected)
    plan = policy(m, c, ref, sensors)
    return seal(info, m, plan, dest)


def seal(info, m, plan, dest):
    dest.mkdir()
    cmd, dense, meta = plan
    cmd = native.complete(m, cmd)
    arms = arm.audit(dense, actual_wrist=cmd["wrist"], dt=m.opt.timestep)
    require(arms["passed"], "Unverified wrist motion")
    write_arrays(dest / "command.npz", cmd)
    write_arrays(dest / "dense.npz", dense)
    save(
        dest / "plan.json",
        plain(
            dict(policy=meta, arms={k: v for k, v in arms.items() if np.isscalar(v)})
        ),
    )
    print("PLAN", dest.name, flush=True)
    sim = dict(
        names=info["names"], n=info["frames"], digit_fit=True, event_objects=True
    )
    result, signal, audit = rollout(m, sim, cmd)
    if "stackRegistration" in info:
        from .sequence import integrated_positions

        write_arrays(
            dest / "post_steps.npz",
            dict(qpos=integrated_positions(m, cmd, result["qpos"])),
        )
    write_arrays(dest / "result.npz", result)
    write_arrays(dest / "signal.npz", signal)
    save(dest / "audit.json", plain(audit))
    print("EXECUTED", dest.name, audit["steps"], flush=True)
    return hashes(dest)


def run(raw, scenes, out, jobs, *, policy):
    raw, scenes, out = raw.resolve(), scenes.resolve(), out.resolve()
    ready = read(scenes / "ready.json")
    windows = ready["windows"]
    require(
        len(windows) == 22
        and ready["raw"] == sha(raw / "ready.json")
        and read(raw / "ready.json")["body"] == hashes(raw / "footing"),
        "Different inputs",
    )
    out.mkdir()
    modules = code()
    save(
        out / "start.json",
        dict(
            policy=policy.__name__,
            scenes=sha(scenes / "ready.json"),
            code=modules,
            version=mj.__version__,
        ),
    )
    guard([raw / "footing", scenes, out])
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        runs = list(
            pool.map(
                execute,
                (
                    (raw, scenes / key, value, out / key, policy)
                    for key, value in windows.items()
                ),
            )
        )
    require(modules == code(), "Changed execution code")
    save(
        out / "ready.json",
        dict(
            start=sha(out / "start.json"), windows=dict(zip(windows, runs, strict=True))
        ),
    )
    print("SEALED", len(runs), flush=True)
