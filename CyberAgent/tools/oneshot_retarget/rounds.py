"""Plan one command by adapting forecasts to observed motion and contact errors."""

from argparse import ArgumentParser
from pathlib import Path

import numpy as np

from . import cyberhand as native
from . import exchange
from .common import plain, require
from .event_match import RADIUS, match
from .execution import run
from .force import (
    clear_withdrawal,
    hold_until_supported,
    maintain_load,
    modulate,
)
from .grip import button
from .interaction import transport_phase
from .kinematics import Layout
from .metrics import score
from .motion_screen import THRESHOLDS, _approach, measure
from .roles import retime, support_grasps, support_until
from .rollout import rollout
from .sequence import flight, loss_frames, passive_contacts
from .tactile import tactile_metrics
from .transport import candidates, landing, propose

INITIAL_FORECASTS = 6

MAX_FORECASTS = 10


def timing(changes, loads):
    events = [
        dict(handIndex=h, frame=i, transition="rise" if changes[i, h] > 0 else "fall")
        for i, h in np.argwhere(changes)
    ]
    for event, t in zip(events, match(events, loads), strict=True):
        event["sim"] = t
    return events


def timing_cost(events):
    return sum(
        abs(e["frame"] - e["sim"]) if e["sim"] is not None else RADIUS for e in events
    )


def lost_reach(c, ref, on, actual):
    """Protect the source reach into loaded movement when timing a squeeze."""
    working = on & transport_phase(c["verbs"])[:, None]
    lost = []
    for h in range(2):
        reach = _approach(
            ref["wrist"][:, h, :3],
            actual[:, h, :3],
            ref["valid"][:, h],
            working[:, h],
            float(c["dt"]),
        )
        if reach["status"] != "measured":
            continue
        angle = reach["medianDirectionDeg"]
        if (angle is not None and angle > THRESHOLDS["approachOpposedDeg"]) or reach[
            "travelRatio"
        ] < THRESHOLDS["minimumApproachTravelRatio"]:
            lost.append(h)
    return lost


def evaluate(m, c, ref, sensors, layout, cmd):
    names = [m.body(int(i)).name for i in layout.objects]
    state = dict(names=names, n=int(c["n"]), digit_fit=True, event_objects=True)
    cmd = native.complete(m, cmd)
    result, signal, audit = rollout(m, state, cmd)
    metrics, checks, cost = score(result, c["target"])
    checks.update(
        clock=audit["finite"] and audit["complete_clock"] and not audit["warnings"],
        hingeLimits=audit["max_joint_limit_overstep_rad"] <= np.deg2rad(0.5),
        control=audit["max_ctrl_limit_overstep_rad"] <= 1.0e-10,
        torque=audit["max_actuator_torque_limit_ratio"] <= 1 + 1.0e-10,
        contactForce=signal["step"].max() <= 80,
        forearm=signal["forearm"].max() < 0.05,
    )
    # Sensor timestamps and source edges only. Do not open earlier scores.
    motion = measure(m, c, ref, cmd, result)
    loads = result["digit_mean"].sum(-1)
    use = sensors["mask"]
    _, signal_fit = tactile_metrics(sensors, result["normal"])
    mae = np.abs(signal_fit - sensors["target"])[use].mean() if use.any() else 0.0
    missing = (sensors["on"] & (loads < 0.05)).sum() / max(1, sensors["on"].sum())
    n = len(loads)
    separation = np.linalg.norm(
        result["object_pose"][..., :3] - c["target"][..., :3], axis=2
    )
    err = separation.max(1)
    overlap = result["penetration_mm"].reshape(n, -1).max(1)
    exceed = overlap > 1.5
    high = signal["step"].max((1, 2)) > 80.0
    first = int(np.flatnonzero(np.r_[(err > 0.020) | exceed | high, True])[0])
    active = np.where(c["timeline"][:, 0] >= 0)[0]
    a = int(c["timeline"][active, 0].min())
    if first < n:
        # A held workpiece need not share the pickup time of a second tool.
        affected = active[separation[first, active].argmax()]
        a = int(c["timeline"][affected, 0])
    problem = "approach" if first < a else "slip"
    if first < n and (exceed[first] or high[first]) and first >= a:
        problem = "collision"
    if first == n:
        problem = "posture" if not motion["passed"] else "load"
    physical = all(checks.values())
    lever = {}
    if "handle" in c:
        from .lever import application, spring

        for k in active:
            if np.any(c["handle"][k]) and (j := spring(layout, k)) is not None:
                stroke = result["qpos"][:, m.jnt_qposadr[j]] / m.jnt_range[j, 1]
                working = np.isin(c["verbs"], ["squeeze", "apply"])
                lever = dict(
                    peak=stroke[:first].max(initial=0.0),
                    pressedFrames=(working[:first] & (stroke[:first] > 0.3)).sum(),
                )
                if physical:
                    lever.update(application(c, m, layout, k, stroke, result))
    feature = button(layout)
    goal = not lever or lever.get("touchFrames", 0) >= 3
    if feature:
        slide = feature[0]
        displacement = result["qpos"][:, m.jnt_qposadr[slide]]
        travel = m.jnt_range[slide, 1]
        goal = (displacement > 0.70 * travel).sum() >= 2 and displacement[
            -1
        ] < 0.2 * travel
    if "fit" in c["verbs"] and len(layout.objects) == 2:
        x = result["object_pose"][-5:, :, :2]
        goal = (
            np.linalg.norm(x[:, 0] - x[:, 1], axis=1).max() < 0.005
            and loads[-4:].max() < 0.01
        )
    lost = loss_frames(m, c, layout, cmd, result["qpos"])
    landing = [
        t
        for t in lost
        if any((a + b) / 2 <= t <= b + 2 for a, b in c["timeline"] if a >= 0)
    ]
    # Pressure timing can improve simply because a withdrawing hand brushes
    # another layer. Never credit this as a successful transfer of the load.
    touched = passive_contacts(c, result)
    goal = goal and not lost and not touched
    if touched:
        problem = "collision"
    settlement = {}
    if lost:
        problem = "support"
        for k, (u, v) in enumerate(c["timeline"]):
            if u < 0:
                continue
            # Estimate the sag from the loaded, still airborne approach.
            span = slice(max(u, v - 35), max(u + 1, v - 18))
            planned = flight(c["target"][:, k], u, v, float(c["dt"]))
            drift = planned[span, 2] - result["object_pose"][span, k, 2]
            settlement[int(k)] = float(np.clip(np.median(drift), 0, 0.005))
    rank = (
        int(physical and motion["passed"] and goal),
        int(physical),
        int(physical and goal),
        int(checks["clock"]),
        int(motion["passed"]),
        first / n,
        sum(checks.values()),
        -len(landing),
        -len(lost),
        -2.0 * missing - mae - motion["cost"] - 0.03 * cost,
    )
    return (
        plain(
            dict(
                rank=rank,
                forecastPhysics=physical,
                lever=lever,
                warnings=audit["warnings"],
                forecastInteraction=goal,
                forecastMotion=motion["passed"],
                passiveContacts=touched,
                unsupportedFrames=lost,
                landingLoss=landing,
                atPickup=bool(problem == "slip" and first <= a + 8 and a > 4),
                sagM=settlement,
                missed=missing,
                mae=mae,
                gloveTiming=timing(sensors["changes"], loads),
                lostReach=lost_reach(
                    c, ref, sensors["on"], result["qpos"][:, layout.base]
                ),
                firstDeviation=first,
                reason=problem,
                peakN=signal["step"].max(),
                loadedPeakN=signal["step"][:first].max(initial=0.0),
                loadedOverlapMm=overlap[:first].max(initial=0.0),
                failed=[k for k, v in checks.items() if not v],
                motionReasons=[r["reasons"] for r in motion["hands"]],
                sourceFrames=n,
                positionRMSE=metrics["position_rmse_mm"],
                maxOverlapMm=metrics["peak_penetration_mm"],
            )
        ),
        signal_fit,
        result,
    )


def choose(ranked, history, best):
    """Respond to what failed in the strongest preceding forecast."""
    seen = {(a["geometry"], a["gain"], a["lift"]) for a in history}
    if not history:
        return 0, 1.0, 0.03
    g = best["geometry"]
    reason = best["reason"]
    trials = []
    if reason == "posture" and best.get("forecastPhysics"):
        # Preserve any hand already carrying its load. Look for a smaller
        # observed wrist displacement on the side that missed the motion.
        missed = {h for h, errors in enumerate(best["motionReasons"]) if errors}
        fixed = {id(p) for p in ranked[g][1] if p.h not in missed}
        options = []
        for j, (cost, grips) in enumerate(ranked):
            if not fixed.issubset(id(p) for p in grips):
                continue
            err = [p.info["motion"] for p in grips if p.h in missed]
            if err:
                options.append((max(e[0] for e in err) + 0.1 * cost, j))
        trials.extend((j, best["gain"], best["lift"]) for _, j in sorted(options))
    if reason == "approach":
        trials.extend([(g, 1.0, 0.085), (g, 1.0, 0.055)])
    if reason == "support":
        # Bracket touchdown on the scale of the residual descent per frame.
        trials.extend((g, 1.0, lift) for lift in (0.05, 0.044, 0.056, 0.038, 0.062))
    if reason == "slip":
        trials.append((g, 1.65, best["lift"]))
        # Continue a productive squeeze adjustment only while the same
        # material grip holds longer, without impact or excessive pressure.
        previous = [
            a
            for a in history
            if a["geometry"] == g
            and a["gain"] < best["gain"]
            and a["lift"] == best["lift"]
            and "firstDeviation" in a
        ]
        if (
            previous
            and best.get("loadedPeakN", best["peakN"]) < 50
            and best.get("loadedOverlapMm", best["maxOverlapMm"]) < 1.25
            and best["firstDeviation"]
            > max(x["firstDeviation"] for x in previous)
            + min(6, 0.05 * best["sourceFrames"])
        ):
            trials.extend(
                (g, gain, best["lift"])
                for gain in (2.25, 2.85, 3.5, 4.3, 5.25, 6.5, 8.0)
            )
    if reason == "load" and best["forecastPhysics"]:
        trials.append((g, 0.75, best["lift"]))
    used = {v[0] for v in seen}

    # Prioritize a different material contact on each hand. For two hands
    # this avoids wasting the entire budget on one bad contact pair.
    def merit(i):
        reused = sum(
            any(a is b for j in used for b in ranked[j][1]) for a in ranked[i][1]
        )
        return ranked[i][0] + 2.5 * reused

    fresh = sorted((i for i in range(len(ranked)) if i not in used), key=merit)
    # An approach that already cleared the table is worth retaining when
    # the next problem appears later during transport.
    height = max(0.065, best["lift"]) if reason == "approach" else best["lift"]
    trials.extend((i, 1.0, height) for i in fresh)
    trials.extend(
        (g, gain, lift) for lift in (0.05, 0.085) for gain in (0.85, 1.0, 1.45)
    )
    return next((v for v in trials if v not in seen), None)


def reach_plan(plan, row):
    """Correct the reach without disturbing a load already tracking its path."""
    repaired = dict(plan, recoverReach=True)
    if {"position_rmse_25mm", "path_50mm", "endpoint_20mm"}.intersection(row["failed"]):
        repaired["balanceWrists"] = True
    return repaired


def late_placement(c, row):
    """Only retry placement when the complete transport was inside tolerance."""
    # The same post-release wobble can fail both final and peak displacement.
    # Both checks still apply to every fresh rollout.
    failures = set(row["failed"])
    return (
        bool(failures)
        and failures <= {"endpoint_20mm", "path_50mm"}
        and row["firstDeviation"] >= c["timeline"][:, 1].max()
    )


def solve(m, c, ref, sensors):
    layout = Layout(m, margin=0.003)
    transfers = exchange.candidates(layout, c, ref, sensors)
    ranked = transfers or candidates(layout, c, ref, sensors)
    selected = None
    forecast = None
    withdrawal = None
    tuned = sensors
    incumbent = c
    best = None
    history = []
    previous = {}
    support = support_until(c, sensors) if not transfers else {}
    pairs = None

    def record():
        return (
            *selected[:2],
            dict(
                selected[2],
                forecasts=len(history),
                selected=best["round"],
                history=list(history),
                geometries=len(ranked),
            ),
        )

    def refine(plan, signal):
        cmd, dense, meta = propose(
            m,
            plan,
            ref,
            signal,
            layout,
            ranked[best["geometry"]][1],
            lift=0.05 if "sag" in plan else best["lift"],
            gain=best["gain"],
            previous=previous,
        )
        if withdrawal is not None:
            lo, hi = m.actuator_ctrlrange[:42].T
            cmd["ctrl"] = np.clip(cmd["ctrl"] + withdrawal, lo + 0.01, hi - 0.01)
        return cmd, dense, meta

    def settle(plan, source, result):
        if len(history) >= limit:
            return
        drift, offsets = landing(c, result)
        if not offsets:
            return
        adjusted = dict(plan, landing=offsets)
        trial = refine(adjusted, tuned)
        outcome, measured, simulation = evaluate(m, c, ref, sensors, layout, trial[0])
        after, _ = landing(c, simulation)
        row = dict(source, **outcome)
        row.update(
            round=len(history) + 1,
            landingFrom=source["round"],
            placementMm=[1000 * drift, 1000 * after],
        )
        history.append(row)
        return row, trial, simulation, adjusted, measured

    limit = MAX_FORECASTS
    for i in range(1, limit + 1):
        if (
            best
            and best is history[-1]
            and best["forecastMotion"]
            and best["forecastInteraction"]
            and late_placement(c, best)
        ):
            # A second strike during withdrawal calls for local clearance,
            # not a different grasp. It consumes a normal forecast slot.
            fix = clear_withdrawal(layout, c, sensors, selected[0], forecast)
            if fix is not None:
                trial, strike = fix
                outcome, measured, simulation = evaluate(
                    m, c, ref, sensors, layout, trial
                )
                row = dict(best, **outcome)
                row.update(round=i, withdrawalFrom=best["round"], strike=strike)
                history.append(row)
                if row["rank"][0] and row["missed"] <= best["missed"]:
                    withdrawal = trial["ctrl"] - selected[0]["ctrl"]
                    best, selected = row, (trial, *selected[1:])
                    trace, forecast = measured, simulation
                yield record()
                if best["rank"][0]:
                    break
                continue
            # Transfer drift can tilt a load before it touches the support.
            # Correct that measured offset on the way down, before spending
            # another forecast replacing a grip that held throughout flight.
            if "landingFrom" not in best and (
                fixed := settle(incumbent, best, forecast)
            ):
                row, trial, simulation, adjusted, measured = fixed
                before, after = row["placementMm"]
                if (
                    row["rank"][0]
                    and after < before
                    and row["missed"] <= best["missed"]
                ):
                    incumbent, selected, best = adjusted, trial, row
                    trace, forecast = measured, simulation
                yield record()
                if best["rank"][0]:
                    break
                continue
        depth = 0.0
        steady = {}
        if transfers:
            # Each pair is already force-balanced. A failed forecast calls
            # for another independent grasp, not a uniform gain increase.
            proposal = (i - 1, 1.0, 0.03) if i <= len(transfers) else None
        else:
            proposal = choose(ranked, history, best)
        signal = sensors
        if (
            best
            and best is history[-1]
            and not transfers
            and best["reason"] == "slip"
            and not best["forecastPhysics"]
            and (proposal is None or proposal[0] != best["geometry"])
            and "maintainFrom" not in best
        ):
            # Before replacing a grip, check for loss of pressure in flight.
            grips = ranked[best["geometry"]][1]
            hold = maintain_load(c, grips, sensors, forecast, best["firstDeviation"])
            if hold is not None:
                signal = hold
                proposal = best["geometry"], best["gain"], best["lift"]
        if support and best and best["rank"][0] and best["missed"] >= 0.10:
            # Compare against the already feasible transport. Never replace
            # it at the expense of a lost placement or a failed hand check.
            tried = {h["geometry"] for h in history if h["steady"]}
            if not tried:
                steady, proposal = (
                    support,
                    (best["geometry"], best["gain"], best["lift"]),
                )
            elif best["reason"] != "slip":
                if pairs is None:
                    pairs = support_grasps(layout, c, ranked, support)
                alt = next((p for p in pairs if p not in tried), None)
                if alt is not None:
                    steady, proposal = support, (alt, best["gain"], best["lift"])
        base = next(
            (
                h
                for h in history
                if h["forecastMotion"]
                and h["forecastPhysics"]
                and not h["pressM"]
                and "gapM" in h["lever"]
            ),
            None,
        )
        if base and not best["forecastInteraction"]:
            corrections = [h for h in history if h["pressM"]]
            if len(corrections) < 3:
                depth = (
                    base["lever"]["gapM"]
                    + (0.00035, 0.00075, 0.00125)[len(corrections)]
                )
                proposal = base["geometry"], base["gain"], base["lift"]
        # A missed wrist target can push an otherwise good grasp into the
        # support. Recover the reach with the same grip before replacing it.
        recover = (
            best
            and not transfers
            and best["reason"] == "collision"
            and best["maxArmErrorMm"] > 1.5
            and not best["forecastPhysics"]
            and not any(r.get("reachFrom") == best["round"] for r in history)
            and "reachFrom" not in best
        )
        if recover:
            proposal = best["geometry"], best["gain"], best["lift"]
        if proposal is None:
            break
        j, gain, lift = proposal
        plan = c
        restore = {
            h
            for row in history
            if row["forecastPhysics"]
            for h, reasons in enumerate(row["motionReasons"])
            if "opposed_approach_direction" in reasons
        }
        if restore:
            plan = dict(plan, restoreApproach=restore)
        if any(a.get("atPickup") for a in history):
            plan = dict(plan, softPickup=True)
        if transfers:
            plan = dict(
                plan,
                exchange=True,
                balanceWrists=True,
                softPickup=True,
                recoverReach=True,
            )
        if history and history[0]["sagM"]:
            sag = {int(k): v for k, v in history[0]["sagM"].items()}
            # A settled load keeps its successful approach when the
            # next independently held load still has a support gap.
            if len(history) > 1:
                for k in sag:
                    a, b = c["timeline"][k]
                    if any(
                        (a + b) / 2 <= t <= b + 2
                        for t in history[1]["unsupportedFrames"]
                    ):
                        sag[k] += 0.016 * (lift - 0.05)
            # Once the wrists carry their share, sag measured during a
            # drop is misleading. Start level, then measure it under load.
            if len(history) == 1:
                gain = 0.55
                sag = dict.fromkeys(sag, 0.0)
            elif history[1]["sagM"]:
                sag = {int(k): v for k, v in history[1]["sagM"].items()}
            plan = dict(plan, sag=sag, balanceWrists=True)
        if depth:
            from .lever import press_path

            plan = dict(plan, press=press_path(c, base["lever"], depth))
        if steady:
            plan = dict(plan, steady=steady)
        if recover:
            plan = reach_plan(incumbent, best)
        cmd, dense, meta = propose(
            m,
            plan,
            ref,
            signal,
            layout,
            ranked[j][1],
            lift=0.05 if "sag" in plan else lift,
            gain=gain,
            previous=previous,
        )
        outcome, measured, simulation = evaluate(m, c, ref, sensors, layout, cmd)
        row = dict(
            round=i,
            geometry=j,
            gain=gain,
            lift=lift,
            pressM=depth,
            maxArmErrorMm=meta["armErrorMm"][-1]
            if meta.get("armErrorMm") is not None
            else 0.0,
            steady=[dict(object=k, hand=h, end=t) for (k, h), t in steady.items()],
            **outcome,
        )
        if recover:
            row["reachFrom"] = best["round"]
        if signal is not sensors:
            row["maintainFrom"] = best["round"]
        if best is None or row["rank"] > best["rank"]:
            selected = (cmd, dense, meta)
            tuned = signal
            incumbent, trace, forecast = plan, measured, simulation
            best = row
        history.append(row)
        success = bool(best["rank"][0] and (transfers or best["missed"] < 0.10))
        closing = (
            best["forecastPhysics"]
            and best["forecastMotion"]
            and not best["forecastInteraction"]
            and "gapM" in best["lever"]
            and sum(h["pressM"] != 0.0 for h in history) < 3
        )
        yield record()
        if success or (
            i >= INITIAL_FORECASTS
            and not closing
            and (best["forecastPhysics"] or best["reason"] != "slip")
        ):
            break

    # The sealed geometry and wrist path remain identical during pressure
    # refinement. Spend the remaining budget only on a feasible grasp.
    if not (best and best["forecastPhysics"] and best["forecastMotion"]):
        return
    if transfers:
        return
    grips = ranked[best["geometry"]][1]
    # Keep room to move a boundary when a real pressure change was recorded.
    reserve = (
        2 if retime(incumbent, grips, best["gloveTiming"], 1.0, on=sensors["on"]) else 0
    )
    failed = False

    for attempt in range(min(5, limit - len(history) - reserve)):
        if not best["rank"][0] or button(layout) is not None:
            break
        if attempt >= 2 and best["mae"] < 0.045:
            break
        scale = modulate(tuned, trace, float(c["dt"]), conservative=failed)
        if np.max(np.abs(scale - tuned.get("squeeze", 1))) < 0.02:
            break
        trial = dict(sensors, squeeze=scale)
        cmd, dense, meta = refine(incumbent, trial)
        if np.array_equal(selected[0]["ctrl"], cmd["ctrl"]):
            break
        outcome, measured, simulation = evaluate(m, c, ref, sensors, layout, cmd)
        row = dict(best, **outcome)
        row.update(
            round=len(history) + 1,
            pressureFrom=best["round"],
            increaseOnly=failed,
            squeezeRange=[float(scale.min()), float(scale.max())],
        )
        history.append(row)
        failed = not (
            row["rank"] > best["rank"]
            and row["mae"] < best["mae"]
            and row["missed"] <= best["missed"]
            and (
                attempt < 2
                or timing_cost(row["gloveTiming"]) <= timing_cost(best["gloveTiming"])
            )
        )
        if not failed:
            best, selected, trace, tuned = row, (cmd, dense, meta), measured, trial
            forecast = simulation
        yield record()
        if failed and row["increaseOnly"]:
            break

    if (
        best["rank"][0]
        and best["missed"]
        and len(history) < limit
        and button(layout) is None
    ):
        cmd, dense, meta = selected
        delta = hold_until_supported(
            layout,
            incumbent,
            grips,
            sensors["on"],
            best["gloveTiming"],
            int(cmd["stride"]),
            forecast["qpos"],
        )
        lo, hi = m.actuator_ctrlrange[:42].T
        base = best
        for amount in (1.0, 0.5):
            if not delta.any() or len(history) >= limit or best["missed"] == 0:
                break
            trial = dict(
                cmd, ctrl=np.clip(cmd["ctrl"] + amount * delta, lo + 0.01, hi - 0.01)
            )
            outcome, _, simulation = evaluate(m, c, ref, sensors, layout, trial)
            row = dict(base, **outcome)
            row.update(
                round=len(history) + 1, holdFrom=base["round"], holdFraction=amount
            )
            history.append(row)
            if (
                row["rank"][0]
                and row["missed"] < best["missed"]
                and timing_cost(row["gloveTiming"]) <= timing_cost(best["gloveTiming"])
                and row["mae"] <= best["mae"] + best["missed"] - row["missed"]
            ):
                best, selected, forecast = row, (trial, dense, meta), simulation
            yield record()

    def stable(row):
        return (
            row["rank"][0]
            and row["placementMm"][1] < 20
            and not set(row["lostReach"]) - set(best["lostReach"])
            and row["missed"] <= best["missed"]
            and timing_cost(row["gloveTiming"]) <= timing_cost(best["gloveTiming"])
        )

    # Match changes in grip separately from amplitude. Reintegrate from the same
    # initial state, retaining the previous result if it was safer or closer.
    protect = set()
    tried = []
    retried = False
    for strength, release_only in (
        (1.0, False),
        (0.8, False),
        (0.5, False),
        (1.0, True),
        (0.5, True),
    ):
        if len(history) >= limit:
            break
        # A reach lost on one side should not discard a useful correction
        # on the other. Otherwise try a smaller change on both sides.
        free = [g for g in grips if g.h not in protect]
        adjusted = retime(
            incumbent,
            free,
            best["gloveTiming"],
            1.0 if protect else strength,
            on=sensors["on"],
            release_only=release_only,
        )
        if not adjusted or adjusted in tried:
            continue
        tried.append(adjusted)
        plan = dict(incumbent, retime=adjusted)
        cmd, dense, meta = refine(plan, tuned)
        outcome, _, simulation = evaluate(m, c, ref, sensors, layout, cmd)
        row = dict(best, **outcome)
        row.update(
            round=len(history) + 1,
            timingFrom=best["round"],
            revisedWindows=plain(
                [dict(object=k, hand=h, windows=v) for (k, h), v in adjusted.items()]
            ),
        )
        history.append(row)
        # Fix a late wobble independently of pickup timing. A promising handoff
        # can be lost if the only response to a failed placement is to undo it.
        if (
            not retried
            and late_placement(c, row)
            and timing_cost(row["gloveTiming"]) < timing_cost(best["gloveTiming"])
            and len(history) + 1 < limit
        ):
            yield record()
            fixed = settle(plan, row, simulation)
            if fixed is not None:
                retried = True
                row, (cmd, dense, meta), simulation, plan, _ = fixed
        delta = timing_cost(best["gloveTiming"]) - timing_cost(row["gloveTiming"])
        protect = set(row["lostReach"]) - set(best["lostReach"])
        better = (
            row["rank"][:5] >= best["rank"][:5]
            and ("landingFrom" not in row or stable(row))
            and not protect
            and len(row["landingLoss"]) <= len(best["landingLoss"])
            and len(row["unsupportedFrames"]) <= len(best["unsupportedFrames"])
            and row["missed"] <= best["missed"]
            and delta > 0
            and row["mae"] - best["mae"] < delta / len(trace)
        )
        if better:
            best, selected = row, (cmd, dense, meta)
            incumbent, forecast = plan, simulation
        yield record()
        if better:
            break

    if best["rank"][0] and "landingFrom" not in best:
        fixed = settle(incumbent, best, forecast)
        if fixed is not None:
            row, trial, *_ = fixed
            if stable(row):
                best, selected = row, trial
            yield record()


def plan(m, c, ref, sensors):
    selected = None
    for selected in solve(m, c, ref, sensors):
        pass
    require(selected is not None, "No viable grasp candidate")
    return selected


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    for key in ("raw", "scenes", "out"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    run(args.raw, args.scenes, args.out, args.jobs, policy=plan)
