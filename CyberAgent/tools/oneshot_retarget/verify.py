"""Independent, post-seal replay. No imports from this scorer by the controllers.

Use the original observation masks, mechanism requirements and hand screen only
after all commands and physical traces have been sealed. Report task evidence
separately. A repeated simulation alone cannot establish that a task was done.
"""

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from copy import copy
from pathlib import Path

import mujoco as mj
import numpy as np

from . import arm_limits as arm
from . import cyberhand as native
from . import motion_screen as motion
from .calibration import (
    BENCHMARK,
    DIGEST,
    FUSED_DIGEST,
    NATIVE_DIGEST,
    calibration,
)
from .common import STRIDE, plain, read, require, save, sha
from .freeze import arrays, code, hashes
from .gates import GROUPS, TASK_FLAGS
from .goal_metrics import edges, event_totals
from .material import Application, powered_interval
from .mechanisms import SeatingObserver, stack_evidence, switch_evidence
from .metrics import score, velocities
from .rollout import rollout
from .tactile import tactile_metrics

BASIC = set.union(*GROUPS.values()) - TASK_FLAGS - {"closed_loop_completion"}


def check_arrays(file, values):
    saved = arrays(file)
    require(saved.keys() == values.keys(), "Different result layout")
    for k, x in saved.items():
        np.testing.assert_array_equal(x, values[k], err_msg=k)


def compare(ref, joint, events, result):
    measured = dict(
        target=np.asarray(joint["targetRelative"]),
        mask=np.asarray(joint["used"], bool),
        denom=np.asarray(joint["tactile"]["loadP95"]),
    )
    metrics, sim = tactile_metrics(measured, result["normal"])
    loads = result["digit_mean"].sum(-1)
    on = ref["glove_on"]
    use = measured["mask"]
    require(not (on & ~use).any(), "Unverified glove positive")
    return dict(
        positive=on.sum(),
        hits=(on & (loads >= 0.05)).sum(),
        covered=use.sum(),
        error=np.abs(sim[use] - measured["target"][use]).sum(),
        details=metrics,
        events=edges(events, loads),
    )


def instrument(m, cmd, expected, observer):
    """An additional continuous replay with a substep observer."""
    bases = np.array([m.joint(side + "_base_free").id for side in ("left", "right")])
    q = m.jnt_qposadr[bases, None] + np.arange(7)
    v = m.jnt_dofadr[bases, None] + np.arange(6)
    d = mj.MjData(m)
    d.qpos[m.jnt_qposadr[m.actuator_trnid[:, 0]]] = cmd["initial"]
    stride = int(cmd["stride"])
    for i in range(len(cmd["ctrl"])):
        d.qpos[q] = cmd["wrist"][i]
        d.qvel[v] = cmd["velocity"][i]
        d.ctrl[:] = cmd["ctrl"][i]
        if i % stride == 0:
            np.testing.assert_array_equal(d.qpos, expected[i // stride])
        mj.mj_step(m, d)
        observer.step(m, d)
    require(observer.count == len(expected) * stride, "Incomplete instrumented replay")
    return observer.summary()


def mechanisms(key, m, info, cmd, result, needed, checks):
    """Dispatch only in the scorer, to the original per-task validation."""
    number = int(key.split("_", 1)[0])
    verified = {}
    evidence = {}
    if (
        "power_state_modelled" in needed
        and mj.mj_name2id(m, mj.mjtObj.mjOBJ_JOINT, "v115_power_press") >= 0
    ):
        packet = switch_evidence(m, dict(number=number, names=info["names"]), cmd)
        checks["motion_needs_contact"] = packet["motionNeedsContact"]
        verified["power_state_modelled"] = packet["powerStateModelled"]
        evidence["switch"] = packet
    if (
        "adhesive_or_assembly_modelled" in needed
        and number in (13, 15)
        and mj.mj_name2id(m, mj.mjtObj.mjOBJ_GEOM, "v10_observed_worktable") >= 0
    ):
        seat = SeatingObserver(m, number, info["names"], use_mass_centers=True)
        packet = instrument(m, cmd, result["qpos"], seat)
        verified["adhesive_or_assembly_modelled"] = packet["complete"]
        evidence["seating"] = packet
    return verified, evidence


def verdict(common, verified, missing, evidence):
    """Keep the original verdict separate from conditional material evidence."""
    established = bool(common and all(verified.values()))
    original = established and not missing
    hot = (
        established
        and missing == ["adhesive_or_assembly_modelled"]
        and evidence.get("dispensing", {}).get("hotModelPassed") is True
    )
    return original, original or hot


def verify(job):
    scenes, runs, key, scene_hash, run_hash = job
    a, b = scenes / key, runs / key
    require(
        hashes(a) == scene_hash and hashes(b) == run_hash, "Scene or sealed run changed"
    )
    info = read(a / "scene.json")
    m = mj.MjModel.from_xml_path(str(a / "scene.xml"))
    c = dict(names=info["names"], n=info["frames"], event_objects=True, digit_fit=True)
    cmd = arrays(b / "command.npz")
    dense = arrays(b / "dense.npz")
    body = arm.audit(dense, actual_wrist=cmd["wrist"], dt=m.opt.timestep)
    obs = arrays(a / "observed.npz")
    target = obs["target"]
    require(
        m.neq == m.ntendon == m.nmocap == 0
        and info.get("handModel") == native.MODEL
        and int(cmd["stride"]) == STRIDE
        and m.opt.timestep * STRIDE == float(obs["dt"]),
        "Different model or clock",
    )
    np.testing.assert_array_equal(
        cmd["velocity"], velocities(cmd["wrist"], m.opt.timestep)
    )
    result, signal, audit = rollout(m, c, cmd)
    check_arrays(b / "result.npz", result)
    check_arrays(b / "signal.npz", signal)
    require(plain(audit) == read(b / "audit.json"), "Different audit")
    without, _, control = rollout(m, c, cmd, disabled=True)
    error = np.linalg.norm(
        without["object_pose"][:, :, :3] - target[:, :, :3], axis=-1
    ).max()
    metrics, checks, _ = score(result, target)
    checks.update(
        full_clock=audit["complete_clock"]
        and audit["finite"]
        and not audit["warnings"],
        native_joint_excursion_under_0_5deg=audit["max_joint_limit_overstep_rad"]
        <= np.deg2rad(0.5),
        limited_control=audit["max_ctrl_limit_overstep_rad"] <= 1e-10,
        native_torque=audit["max_actuator_torque_limit_ratio"] <= 1 + 1e-10,
        no_forearm_support=signal["forearm"].max() < 0.05,
        step_hand_force_80n=signal["step"].max() <= 80,
        motion_needs_contact=control["finite"]
        and control["complete_clock"]
        and not control["warnings"]
        and without["normal"].max() == 0
        and error > 0.05,
        independent_replay=True,
    )
    require(set(checks) == BASIC and len(BASIC) == 19, "Missing dynamics gate")
    ref, joint, events, needed = calibration(key, arrays(a / "reference.npz"), info)
    sensor = arrays(a / "sensor.npz")
    if "changes" in sensor:
        changes = np.zeros((info["frames"], 2), np.int8)
        for event in events:
            changes[event["frame"], event["handIndex"]] = (
                1 if event["transition"] == "rise" else -1
            )
        np.testing.assert_array_equal(sensor["changes"], changes)
    hand = motion.measure(m, obs, ref, cmd, result)
    tactile = compare(ref, joint, events, result)
    verified, evidence = mechanisms(key, m, info, cmd, result, needed, checks)
    if "four_body_stack_action" in needed and "stackRegistration" in info:
        reference = arrays(b / "post_steps.npz")["qpos"]
        packet = stack_evidence(
            m,
            dict(c, target=target, stackRegistration=info["stackRegistration"]),
            cmd,
            reference,
            np.arange(info["frames"]),
        )
        verified["four_body_stack_action"] = packet["passed"]
        verified["four_body_stack_independent_replay"] = packet["checks"][
            "exact_independent_replay"
        ]
        evidence["stack"] = packet
    missing = sorted(needed - verified.keys())
    if "adhesive_or_assembly_modelled" in missing and "handle" in obs:
        recipients = np.flatnonzero(~np.any(obs["handle"], axis=1))
        require(len(info["names"]) == 2 and len(recipients) == 1, "Ambiguous workpiece")
        args = (
            info["names"][recipients.item()],
            obs["verbs"],
            sensor["on"],
            int(cmd["stride"]),
        )
        packet = instrument(m, cmd, result["qpos"], Application(m, *args))
        # Repeat the native collision ablation without mutating the instrumented
        # model. Match its independent object states at every source exposure.
        free = copy(m)
        free.geom_conaffinity[free.geom_contype == 1] &= ~4
        free.geom_conaffinity[free.geom_contype == 4] &= ~1
        dry = instrument(free, cmd, without["qpos"], Application(free, *args))
        packet["handContactDisabled"] = dict(
            steps=dry["steps"],
            traceSha256=dry["traceSha256"],
            triggerN=dry["maxTriggerNormalN"],
            feedUl=dry["nominal"]["totalFeedUl"],
            retainedUl=dry["nominal"]["retainedUl"],
        )
        packet["hotModelPassed"] = bool(
            packet["hotModelPassed"]
            and not dry["hotModelPassed"]
            and dry["maxTriggerNormalN"]
            == dry["nominal"]["totalFeedUl"]
            == dry["nominal"]["retainedUl"]
            == 0
        )
        evidence["dispensing"] = packet
    common = all(checks.values()) and body["passed"]
    checks.update(verified)
    dynamics, modelled = verdict(common, verified, missing, evidence)
    print("REPLAY", key, audit["steps"], flush=True)
    return plain(
        dict(
            track=key,
            handModel=native.MODEL,
            sourceStartS=float(obs["first"] * obs["dt"]),
            steps=audit["steps"],
            hand=hand,
            bodyPassed=body["passed"],
            tactile=tactile,
            metrics=metrics,
            controlMaxMm=1000 * error,
            overlap=audit["max_overlap_mm"],
            maxHandForce=signal["step"].max(),
            jointOvershootDeg=np.rad2deg(audit["max_joint_limit_overstep_rad"]),
            checks=checks,
            unverifiedMechanisms=missing,
            mechanismEvidence=evidence,
            commonDynamics=common,
            applicableDynamics=dynamics,
            handAndDynamics=dynamics and hand["passed"],
            dynamicsWithMoltenAdhesive=modelled,
            jointWithMoltenAdhesive=modelled and hand["passed"],
            closedLoopCompletion=None,
        )
    )


def main(scenes, runs, out, jobs):
    frozen = read(scenes / "ready.json")
    done = read(runs / "ready.json")
    plan = read(runs / "start.json")
    windows = frozen["windows"]
    require(
        len(windows) == 22
        and windows.keys() == done["windows"].keys()
        and done["start"] == sha(runs / "start.json")
        and plan["scenes"] == sha(scenes / "ready.json")
        and plan["version"] == mj.__version__,
        "Incomplete or different generation",
    )
    sources = {
        read(scenes / key / "scene.json").get("motionReference", "optical")
        for key in windows
    }
    require(
        len(sources) == 1 and sources <= {"fused", "optical"},
        "Mixed or unknown motion references",
    )
    paired = sources == {"fused"}
    modules = code()
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        rows = list(
            pool.map(
                verify,
                ((scenes, runs, k, v, done["windows"][k]) for k, v in windows.items()),
            )
        )
    require(
        modules == code() and sha(BENCHMARK) == DIGEST, "Changed verification protocol"
    )
    tactile = [r["tactile"] for r in rows]

    def total(k):
        return sum(t[k] for t in tactile)

    counts = dict(
        n=len(rows),
        steps=sum(r["steps"] for r in rows),
        hand=sum(r["hand"]["passed"] for r in rows),
        body=sum(r["bodyPassed"] for r in rows),
        common=sum(r["commonDynamics"] for r in rows),
        handAndCommon=sum(r["commonDynamics"] and r["hand"]["passed"] for r in rows),
        applicable=sum(r["applicableDynamics"] for r in rows),
        joint=sum(r["handAndDynamics"] for r in rows),
        jointWithMoltenAdhesive=sum(r["jointWithMoltenAdhesive"] for r in rows),
        conditionalTracks=[
            r["track"]
            for r in rows
            if r["jointWithMoltenAdhesive"] and not r["handAndDynamics"]
        ],
        contacts=total("hits"),
        positive=total("positive"),
        mae=total("error") / total("covered"),
        events=event_totals([v for t in tactile for v in t["events"].values()]),
        failed=Counter(k for r in rows for k, ok in r["checks"].items() if not ok),
    )
    save(
        out,
        plain(
            dict(
                run=sha(runs / "ready.json"),
                benchmarkSha256=DIGEST,
                **(dict(motionReference="fused", version="V12.16") if paired else {}),
                handReferenceSha256=FUSED_DIGEST if paired else NATIVE_DIGEST,
                code=modules,
                counts=counts,
                rows=rows,
                switchClock=powered_interval(rows),
            )
        ),
    )
    print(counts, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("scenes", "runs", "out"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    main(**vars(args))
