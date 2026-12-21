"""F501 frozen acceptance criteria (protocol v4), the v2 demonstration kit and the kinematic seed reference.

The criteria tests drive lab_physics.Judge with constructed per-substep forces and displacements, so they
need no private data. Tests on real arrays use CYBERSTUDIO_TEST_FRESH_KIT (a prepared v2 kit) and
CYBERSTUDIO_TEST_F501_SOURCE (the colleague's Studio_F501 directory, read only) and skip without them.
"""
import json
import os
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from studio_session import fresh_assets as A, lab_physics as P, recipes

DT = P.DT


# ---------- synthetic episodes ----------

def fake(task):
    d = SimpleNamespace(time=0., qpos=np.zeros(96), qvel=np.zeros(93), xmat=np.zeros((108, 9)))
    d.xmat[106, 8] = 1.
    ep = SimpleNamespace(chair=task == "02_chair", task=task, d=d, m=None, touched={}, light=[], gun_z=0.,
                         start=np.zeros(3), direction=np.array([1., 0.]), chair_dof=87)
    judge = P.Judge(ep)
    ep.judge = judge
    judge.reset(False)
    return ep, judge


def chair(rule=None, seconds=8.2, start=0., from_state=False):
    """Default run passes: grasp, pull to 0.36 m in 5 s with 5 N per hand, release, 1.2 s still."""
    ep, j = fake("02_chair")
    j.reset(from_state)
    for i in range(int(round(start / DT)) + 1, int(round(seconds / DT)) + 1):
        t = i * DT
        disp = float(np.clip((t - 1.5) / 5. * .36, 0, .36))
        hold = 1. <= t < 7.
        row = dict(disp=disp, left=5. if hold else 0., right=5. if hold else 0., nonhand=0., back=0.,
                   neighbour=0., speed=0., upright=1.)
        if rule:
            rule(t, row)
        ep.d.time = t
        ep.d.qpos[89] = row["disp"]
        ep.d.qvel[87] = row["speed"]
        ep.d.xmat[106, 8] = row["upright"]
        z = np.zeros(14)
        z[0], z[1], z[2], z[3], z[12] = row["left"], row["right"], row["nonhand"], row["back"], row["neighbour"]
        z[4] = row.get("hand", row["left"] + row["right"])
        j.substep(ep.d, z)
    return ep, j


def states(j, end, full=True):
    steps, first, acceptance, _ = j.funnel(end, full)
    return {s["event"]: s for s in steps}, first, acceptance


def test_chair_reference_run_passes_and_stops_after_one_second():
    ep, j = chair()
    assert j.complete()
    got, first, acceptance = states(j, "success")
    assert acceptance == "pass" and first is None
    assert all(s["state"] == "pass" for s in got.values())
    assert got["chair_moved"]["at_s"] == pytest.approx(1.5 + .01 / .36 * 5, abs=2e-3)
    assert got["chair_pulled_upright"]["at_s"] == pytest.approx(1.5 + .35 / .36 * 5, abs=2e-3)
    _, j = chair(seconds=7.9)  # only 0.9 s after release
    assert not j.complete()
    from studio_session import attempts
    steps = j.funnel("limit", True)[0]
    attempts._check(dict(result=dict(funnel=steps)))  # the funnel goes into attempt records unchanged
    assert {s["state"] for s in steps} <= set(attempts.STATES)


def test_chair_load_uses_every_substep_not_the_window_peak():
    # One 1 ms dip to 0.9 N inside the pull. A 20 ms window maximum would still read 5 N.
    ep, j = chair(lambda t, r: r.update(left=.9) if abs(t - 4.) < DT / 2 else None)
    got, first, acceptance = states(j, "limit")
    assert got["both_armrests_loaded"]["state"] == "fail" and first == "both_armrests_loaded"
    assert got["both_armrests_loaded"]["at_s"] == pytest.approx(4., abs=1e-6)
    assert got["both_armrests_loaded"]["value"] == pytest.approx(.9)
    assert not j.complete() and acceptance == "fail"
    # Exactly 1 N is not above 1 N.
    _, j = chair(lambda t, r: r.update(right=1.) if abs(t - 3.) < DT / 2 else None)
    assert states(j, "limit")[1] == "both_armrests_loaded"


def test_chair_window_runs_from_one_centimetre_to_035_m():
    # Single-hand contact before the chair has moved 1 cm, and after it reached 0.35 m, is outside the window.
    def edges(t, r):
        if r["disp"] <= .01 and t > 1.:
            r.update(right=0.)
        if r["disp"] >= .35 and t > 6.4:
            r.update(left=0.)
    _, j = chair(edges)
    got, first, acceptance = states(j, "success")
    assert got["both_armrests_loaded"]["state"] == "pass" and acceptance == "pass"
    # One hand dragging the chair as soon as it has moved past 1 cm fails.
    _, j = chair(lambda t, r: r.update(right=0.) if r["disp"] > .01 and r["disp"] < .02 else None)
    assert states(j, "limit")[1] == "both_armrests_loaded"


def test_chair_pull_must_reach_035_m():
    # Letting go before 0.35 m is a load failure at that moment.
    _, j = chair(lambda t, r: r.update(disp=min(r["disp"], .3499)), seconds=40.)
    got, first, _ = states(j, "limit", full=True)
    assert first == "both_armrests_loaded" and got["both_armrests_loaded"]["at_s"] == pytest.approx(7., abs=2e-3)
    # Holding on but stopping 0.1 mm short: the pull fails at the formal time limit.
    short = lambda t, r: r.update(disp=min(r["disp"], .3499), **({"left": 5., "right": 5.} if t >= 1. else {}))
    _, j = chair(short, seconds=40.)
    got, first, acceptance = states(j, "limit", full=True)
    assert got["chair_pulled_upright"]["state"] == "fail" and first == "chair_pulled_upright"
    for k in ("both_armrests_loaded", "hands_released", "chair_stable"):
        assert got[k]["state"] == "not_reached"
    # The same run cut short by an exploration episode length is not a failure yet.
    got, first, acceptance = states(j, "limit", full=False)
    assert got["chair_pulled_upright"]["state"] == "not_reached" and first is None and acceptance == "not_reached"


def test_chair_last_second_without_hand_contact():
    late = lambda t, r: r.update(hand=.2) if 7.6 <= t < 7.601 else None
    _, j = chair(late, seconds=8.2)
    assert not j.complete()
    got, first, _ = states(j, "limit")
    assert got["hands_released"]["state"] == "fail" and got["hands_released"]["at_s"] == pytest.approx(7.6, abs=2e-3)
    early = lambda t, r: r.update(hand=.2) if 7.0 <= t < 7.1 else None
    _, j = chair(early, seconds=8.2)
    assert j.complete() and states(j, "success")[2] == "pass"


def test_chair_must_be_still_and_upright_at_the_end():
    _, j = chair(lambda t, r: r.update(speed=.011) if t > 8.1 else None)
    got, first, _ = states(j, "limit")
    assert got["chair_stable"]["state"] == "fail" and got["hands_released"]["state"] == "pass"
    _, j = chair(lambda t, r: r.update(upright=.95) if 3. <= t < 3.01 else None)
    assert states(j, "limit")[1] == "chair_pulled_upright"


def test_chair_first_failure_is_the_earliest_and_later_stages_are_not_reached():
    def both(t, r):
        if 2. <= t < 2.001:
            r.update(back=3.)
        if 3. <= t < 3.001:
            r.update(left=0.)
    _, j = chair(both)
    assert states(j, "limit")[1] == "no_backrest_contact"
    # Fall before the chair moves: stages are not reached, they are not failures.
    ep, j = chair(seconds=.5)
    j.violate("no_fall", .5, .4)
    got, first, acceptance = states(j, "fall")
    assert first == "no_fall" and acceptance == "fail"
    assert all(got[k]["state"] == "not_reached" for k in P.STAGES["02_chair"])
    # Still running: nothing is decided yet.
    _, j = chair(seconds=3.)
    got, first, acceptance = states(j, "running")
    assert acceptance == "not_reached" and first is None and got["chair_moved"]["state"] == "pass"
    assert got["both_armrests_loaded"]["state"] == "not_reached"


def test_chair_saved_state_start_cannot_pass_unobserved_stages():
    _, j = chair(start=3., from_state=True)
    assert j.complete()  # exploration may still stop once the rest of the task is done
    got, first, acceptance = states(j, "success")
    assert got["chair_moved"]["state"] == "not_reached" and "未观测" in got["chair_moved"]["note"]
    assert got["both_armrests_loaded"]["state"] == "not_reached" and acceptance == "not_reached"


FAR = 1.


def lighter(ep):
    """Lights through the real per-substep rule (P.ignition); the tip-to-wick distances are given directly."""
    ep.dwell = np.zeros(3, int)
    def step(t, stroke, pressed, near=(), dist=None):
        P.ignition(ep, stroke, pressed, dist or {w: (.02 if w in near else FAR) for w in (1, 2, 3)}, t)
    return step


def ignite(rule=None, seconds=7.5, order=(3, 2, 1)):
    """Trigger held from 2 s; the tip stays within 50 mm of each wick so that its 100 ms dwell completes at 3, 4, 5 s."""
    ep, j = fake("01_ignite")
    light = lighter(ep)
    times = dict(zip(order, (3., 4., 5.)))
    for i in range(1, int(round(seconds / DT)) + 1):
        t = i * DT
        grip = 1. <= t < 6.3
        row = dict(lift=float(np.clip((t - 1.) * .05, 0, .05)), thumb=2. if grip else 0., fingers=2. if grip else 0.,
                   index=1. if 2. <= t < 6.3 else 0., right=0., table=3. if t >= 6. else 0., neighbour=0., speed=0.,
                   stroke=.005 if 2. <= t < 5.5 else 0.)
        row["left"] = row["thumb"] + row["fingers"] + row["index"]
        if rule:
            rule(t, row)
        ep.d.time = t
        ep.d.qpos[83] = row["lift"]
        ep.d.qvel[80] = row["speed"]
        near = [w for w, at in times.items() if round(at / DT) - P.DWELL < i <= round(at / DT) + 50]
        light(t, row["stroke"], row["index"] > 0, near)
        z = np.zeros(14)
        z[5], z[6], z[7], z[8], z[9], z[12], z[13] = (row[k] for k in
            ("left", "thumb", "fingers", "index", "table", "neighbour", "right"))
        j.substep(ep.d, z)
    return ep, j


def test_ignite_reference_run_passes():
    ep, j = ignite()
    assert j.complete()
    got, first, acceptance = states(j, "success")
    assert acceptance == "pass" and first is None, got
    assert [got[f"wick{w}"]["at_s"] for w in (3, 2, 1)] == [3., 4., 5.]
    assert got["left_lift"]["at_s"] == pytest.approx(1.4, abs=2e-3)


def test_ignite_order_grip_and_release():
    _, j = ignite(order=(2, 3, 1))
    got, first, _ = states(j, "limit")
    assert first == "wick3" and got["wick3"]["note"] == "先点亮了 2"
    assert got["wick1"]["state"] == "not_reached" and got["table_support"]["state"] == "not_reached"
    # Grip broken for 1 ms while carrying.
    _, j = ignite(lambda t, r: r.update(thumb=0.) if 5.5 <= t < 5.501 else None)
    got, first, _ = states(j, "limit")
    assert first == "carried" and got["carried"]["at_s"] == pytest.approx(5.5, abs=2e-3)
    # Lifted without a grip does not count as the left-hand lift.
    _, j = ignite(lambda t, r: r.update(fingers=0.) if t < 2. else None)
    assert states(j, "success")[0]["left_lift"]["at_s"] == pytest.approx(2.001, abs=2e-3)
    # Touching the gun in the last second, or the right hand touching it at all.
    _, j = ignite(lambda t, r: r.update(left=.1) if 7. <= t < 7.001 else None)
    assert states(j, "limit")[0]["release"]["state"] == "fail"
    _, j = ignite(lambda t, r: r.update(right=.1) if 3.5 <= t < 3.501 else None)
    assert states(j, "limit")[1] == "left_hand_only"
    _, j = ignite(lambda t, r: r.update(table=0.) if t > 7.4 else None)
    assert states(j, "limit")[0]["stable"]["state"] == "fail"


def dwell_run(steps, start=1):
    """steps: list of (count, stroke, pressed, near). Returns the episode, judge and the substep index reached."""
    ep, j = fake("01_ignite")
    light = lighter(ep)
    i = start
    for count, stroke, pressed, near in steps:
        for _ in range(count):
            light(i * DT, stroke, pressed, near)
            i += 1
    return ep, j, i


def test_held_trigger_lights_three_wicks_in_turn():
    # The colleague's way: press once, keep it held, move the tip past wick 3, 2, 1 (old rising-edge rule: 0 lit).
    hold = (.005, True)
    steps = [(500, *hold, ()), (150, *hold, (3,)), (300, *hold, ()), (150, *hold, (2,)), (300, *hold, ()),
             (150, *hold, (1,)), (100, *hold, ())]
    ep, j, _ = dwell_run(steps)
    assert ep.light == [3, 2, 1] and not j.fail
    # Each latches on the substep its 100 ms completes.
    assert j.at["wick3"] == pytest.approx((501 + 99) * DT)
    assert j.at["wick2"] == pytest.approx((501 + 450 + 99) * DT)
    assert j.at["wick1"] == pytest.approx((501 + 900 + 99) * DT)
    # Latched once: staying near a lit wick never lights it again or fails anything.
    ep, j, _ = dwell_run([(150, *hold, (3,)), (2000, *hold, (3,))])
    assert ep.light == [3] and not j.fail


def test_dwell_needs_the_full_100_ms():
    ep, j, _ = dwell_run([(99, .005, True, (3,)), (50, .005, True, ())])
    assert ep.light == [] and "wick3" not in j.at
    ep, j, _ = dwell_run([(100, .005, True, (3,))])
    assert ep.light == [3]


def test_one_broken_substep_restarts_the_count():
    # The index finger off the slider for 1 ms in the middle.
    ep, j, _ = dwell_run([(60, .005, True, (3,)), (1, .005, False, (3,)), (99, .005, True, (3,))])
    assert ep.light == []
    ep, j, i = dwell_run([(60, .005, True, (3,)), (1, .005, False, (3,)), (100, .005, True, (3,))])
    assert ep.light == [3] and j.at["wick3"] == pytest.approx((i - 1) * DT)
    # Stroke dropping to 4 mm (not above) or the tip leaving 50 mm for one substep also restarts it.
    ep, _, _ = dwell_run([(60, .005, True, (3,)), (1, .004, True, (3,)), (99, .005, True, (3,))])
    assert ep.light == []
    ep, _, _ = dwell_run([(60, .005, True, (3,)), (1, .005, True, ()), (99, .005, True, (3,))])
    assert ep.light == []


def test_tip_near_without_enough_stroke_does_not_light():
    ep, j, _ = dwell_run([(1000, .004, True, (3, 2, 1))])
    assert ep.light == [] and not j.at
    # Exactly 50 mm counts as within range; 50.001 mm does not.
    ep, j = fake("01_ignite")
    light = lighter(ep)
    for i in range(1, 101):
        light(i * DT, .005, True, dist={3: .05, 2: .050001, 1: FAR})
    assert ep.light == [3]


def test_wrong_order_fails_the_wick_due():
    ep, j, _ = dwell_run([(100, .005, True, (2,))])
    assert ep.light == [2] and j.fail["wick3"][2] == "先点亮了 2" and "wick2" not in j.at
    # Wick 3 lit afterwards is recorded but does not pass: the funnel in a whole run is covered by
    # test_ignite_order_grip_and_release.
    for i in range(100):
        P.ignition(ep, .005, True, {3: .02, 2: FAR, 1: FAR}, 1. + i * DT)
    assert ep.light == [2, 3] and "wick3" not in j.at


def test_ignite_lights_carried_in_a_saved_state_are_not_observed():
    ep, j = fake("01_ignite")
    ep.light = [3]
    j.reset(True)
    got, _, acceptance = states(j, "running")
    assert got["wick3"]["state"] == "not_reached" and acceptance == "not_reached"


# ---------- protocol, texts and thresholds ----------

def test_protocol_only_tightens():
    assert P.PROTOCOL == "F501.whole-window.sim.v4"
    assert P.FORMAL_SECONDS["02_chair"] >= 40 and P.FORMAL_SECONDS["01_ignite"] >= 60
    # Previous v2: >= 5 double-loaded 20 ms windows, pull >= 0.30 m, upright > 0.95, drift < 1 mm per 20 ms.
    assert P.CHAIR["pull_m"] >= .35 and P.CHAIR["armrest_N"] >= 1. and P.CHAIR["directed_m"] >= .30
    assert P.CHAIR["upright"] >= .95 and P.CHAIR["still_mps"] <= .05 and P.CHAIR["hold_s"] >= 1.
    assert P.IGNITE["stroke_m"] >= .004 and P.IGNITE["wick_m"] <= .05 and P.IGNITE["order"] == (3, 2, 1)
    assert P.IGNITE["lift_m"] >= .02 and P.HOLD == 1000
    assert P.IGNITE["dwell_s"] == .1 and P.DWELL == round(.1 / P.DT) == 100
    assert set(range(93, 105)) <= set(P.NEIGHBOURS)


def test_research_texts_state_the_colleague_standard_without_prescribing_a_method():
    chair, ignite = recipes.BY_ID["full-chair"], recipes.BY_ID["full-ignite"]
    for t in (chair, ignite):
        assert P.PROTOCOL in t.criteria and "not_reached" in t.criteria
        assert "训练全窗口策略" not in t.criteria + t.goal + t.limits and t.modes == ()
    assert "0.35 m" in chair.criteria and "1 N" in chair.criteria and "1 cm" in chair.criteria and "40 s" in chair.limits
    assert "4 mm" in ignite.criteria and "50 mm" in ignite.criteria and "3、2、1" in ignite.criteria and "60 s" in ignite.limits
    text = recipes.mission(dict(fresh=True, mission=dict(goal="目标")))
    assert "强化学习" in text and "策略搜索" in text and "空闲" in text and "冻结" in text


# ---------- v2 kit ----------

def kit(tmp_path, schema=A.KIT, working=("T_task_object", "press_hint"), seed=(1175, 81), extra=None, notes=A.NOTES):
    root = tmp_path / "kit"
    root.mkdir(parents=True)
    (root / "scene.xml").write_text("<mujoco/>")
    (root / "tasks.json").write_text("{}")
    arrays = {k: np.zeros(1) for k in A.FIELDS}
    arrays["raw_ik"] = np.zeros((1175, 81))
    if seed:
        arrays["robot_seed"] = np.zeros(seed)
    for k in working:
        arrays[k] = np.zeros(A.WORKING[k])
    arrays.update(extra or {})
    np.savez(root / "source.npz", **arrays)
    for n in notes:
        (root / n).write_text("# notes")
    files = {n: A.E.sha(root / n) for n in ("scene.xml", "tasks.json", "source.npz", *notes)}
    meta = dict(schema=schema, files=files, digest=A.digest(files), media={}, working=list(working))
    (root / "kit.json").write_text(json.dumps(meta))
    return root


def test_v2_kit_verifies_and_v1_still_does(tmp_path):
    assert A.verify(kit(tmp_path))["schema"] == A.KIT
    v1 = kit(tmp_path / "v1", schema=A.V1, working=(), seed=None, notes=())
    assert A.verify(v1)["schema"] == A.V1


@pytest.mark.parametrize("change", [
    dict(notes=("DATA.md",)),                       # data notes missing from the allowlist
    dict(extra={"policy": np.zeros(3)}),             # anything that is not a registered field
    dict(seed=(1174, 81)),                            # seed not on the demonstration frames
    dict(seed=None),                                  # v2 without the seed
    dict(working=("T_task_object",), extra={"press_hint": np.zeros((1175, 2))}),  # unregistered working field
])
def test_v2_kit_rejects(tmp_path, change):
    with pytest.raises(ValueError):
        A.verify(kit(tmp_path, **change))


def test_v2_kit_detects_changed_notes(tmp_path):
    root = kit(tmp_path)
    (root / "DATA.md").write_text("# changed")
    with pytest.raises(ValueError):
        A.verify(root)


# ---------- real arrays ----------

SOURCE = Path(os.getenv("CYBERSTUDIO_TEST_F501_SOURCE", "/Volumes/meow/CyberStudio/111/Studio_F501"))
KIT = Path(os.getenv("CYBERSTUDIO_TEST_FRESH_KIT", "not-installed"))


def test_dwell_count_survives_save_and_restore(tmp_path):
    if not (SOURCE / "assets/scene.xml").is_file():
        pytest.skip("colleague Studio_F501 package required")
    import mujoco as mj
    m = mj.MjModel.from_xml_path(str(SOURCE / "assets/scene.xml"))
    def episode():
        e = object.__new__(P.Episode)  # only the state fields; no reference or controller needed
        e.m, e.d, e.task, e.light, e.dwell = m, mj.MjData(m), "01_ignite", [], np.zeros(3, int)
        e.judge = P.Judge(SimpleNamespace(chair=False, task="01_ignite", d=e.d, light=e.light))
        e.judge.reset(False)
        return e
    e = episode()
    e.d.time = .2
    for i in range(60):
        P.ignition(e, .005, True, {3: .02, 2: FAR, 1: FAR}, .2 + i * DT)
    assert e.light == [] and e.dwell.tolist() == [0, 0, 60]
    path = tmp_path / "mid.npz"
    e.save_state(path)
    g = episode()
    g._restore(path)
    assert g.dwell.tolist() == [0, 0, 60]
    g.judge = P.Judge(SimpleNamespace(chair=False, task="01_ignite", d=g.d, light=g.light))
    g.judge.reset(True)
    for i in range(40):
        P.ignition(g, .005, True, {3: .02, 2: FAR, 1: FAR}, .26 + i * DT)
    assert g.light == [3] and g.judge.at["wick3"] == pytest.approx(.26 + 39 * DT)
    # A v3 state file has last_trigger and no dwell: the count starts from 0 and last_trigger is ignored.
    with np.load(path) as z:
        old = {k: z[k] for k in z.files if k != "dwell"} | {"last_trigger": np.array(True)}
    h = episode()
    h._restore(old)
    assert h.dwell.tolist() == [0, 0, 0]


def test_colleague_seed_first_frames_equal_task_keyframes():
    if not (SOURCE / "reference/robot_seed.npz").is_file():
        pytest.skip("colleague Studio_F501 package required")
    with np.load(SOURCE / "reference/robot_seed.npz", allow_pickle=False) as z:
        gap = A.keyframe_gap(SOURCE / "assets/scene.xml", z["apollo_qpos"], z["frame"])
    assert max(gap.values()) <= A.SEED_TOLERANCE, gap


@pytest.fixture
def v2():
    if not (KIT / "kit.json").is_file() or A.verify(KIT)["schema"] != A.KIT:
        pytest.skip("prepared v2 kit required (CYBERSTUDIO_TEST_FRESH_KIT)")
    return KIT


def test_reference_defaults_to_seed_matching_keyframes(v2):
    for task in ("01_ignite", "02_chair"):
        m, spec, q = P.reference(v2, task, [])
        assert spec["reference_source"] == "robot_seed" and spec["reference_evidence"] == "kinematic"
        assert P.keyframe_gap(m, spec, q) <= 1e-9  # same tolerance as the kit build check
        _, raw, r = P.reference(v2, task, [], source="raw_ik")
        assert raw["reference_source"] == "raw_ik" and P.keyframe_gap(m, raw, r) > .03
    with pytest.raises(ValueError):
        P.reference(v2, "02_chair", [], source="archive")


def test_episode_clock_formal_and_exploration(v2):
    from studio_session.lab_tools import Config
    m, spec, q = P.reference(v2, "02_chair", [])
    cfg = Config().model_dump(mode="json")
    e = P.Episode(m, spec, q, cfg | dict(episode_seconds=2.))
    assert e.limit == 100 and not e.full
    f = P.Episode(m, spec, q, cfg | dict(episode_seconds=2.), formal=True)
    assert f.limit == 2000 and f.full and f.cap_s == 40.
    slow = P.Episode(m, spec, q, cfg | dict(retime=.5))
    assert slow.duration == pytest.approx(2 * e.duration) and slow.frame(slow.duration) == 280
    with pytest.raises(ValueError):
        P.Episode(m, spec, q, cfg | dict(retime=[{"last": 1200, "speed": 9}]))
    for _ in range(5):
        e.step(np.zeros(74))
    saved = e.save_state()
    g = P.Episode(m, spec, q, cfg)
    g.reset(state=saved)
    assert g.d.time == pytest.approx(.1) and g.count == 5 and g.judge.from_state and not g.full
    with pytest.raises(ValueError):
        f.reset(state=saved)
    g.step(np.zeros(74))
    assert "no_external_force" not in g.judge.fail
    g.d.qpos[89] += .01  # moving the chair outside the physics step
    g.step(np.zeros(74))
    assert g.judge.fail["no_external_force"][0] == pytest.approx(.12)
    rep = g.report()
    assert rep["protocol"] == P.PROTOCOL and rep["task_success"] is False and rep["first_failure"] == "no_external_force"
    assert {"both_loaded_windows", "directed_pull_m", "stable_after_release", "complete_window"} <= set(rep)
