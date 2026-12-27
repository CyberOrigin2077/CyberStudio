"""Detect relative glove changes and persistent simulated contact transitions."""

import numpy as np


def detect_events(signal, valid, low=0.03, high=0.06, sustain=4, smooth_frames=3):
    """Causal median and Schmitt transitions, retaining every rejected candidate.

    Events are threshold-defined relative glove activity transitions. Initial
    high segments are left-censored, never invented as contact onset. Missing
    samples reset state, and pending candidates are audited at gaps and tails.
    """
    x = np.asarray(signal, float)
    ok = np.asarray(valid, bool) & np.isfinite(x)
    if (
        x.ndim != 1
        or ok.shape != x.shape
        or not 0 <= low < high
        or sustain < 1
        or smooth_frames < 1
    ):
        raise ValueError("Invalid transition detector inputs")
    y = np.full(len(x), np.nan)
    accepted = []
    audit = []
    start = 0
    while start < len(x):
        if not ok[start]:
            stop = start + 1
            while stop < len(x) and not ok[stop]:
                stop += 1
            audit.append(
                dict(
                    kind="missing",
                    frame=start,
                    end_frame=stop,
                    reason="invalid_or_stale_glove_samples",
                )
            )
            start = stop
            continue
        stop = start + 1
        while stop < len(x) and ok[stop]:
            stop += 1
        for i in range(start, stop):
            y[i] = np.median(x[max(start, i - smooth_frames + 1) : i + 1])
        state = None
        pending = None
        run = 0
        for i in range(start, stop):
            level = 1 if y[i] >= high else 0 if y[i] <= low else None
            if state is None:
                if level is None:
                    pending = None
                    run = 0
                    continue
                if pending is None or pending["destination"] != level:
                    pending = dict(frame=i, destination=level)
                    run = 1
                else:
                    run += 1
                if run >= sustain:
                    state = level
                    audit.append(
                        dict(
                            kind="boundary",
                            frame=pending["frame"],
                            end_frame=i + 1,
                            reason="left_censored_high"
                            if level
                            else "initial_low_baseline",
                        )
                    )
                    pending = None
                    run = 0
                continue
            direction = 1 - state
            if level == direction:
                if pending is None:
                    pending = dict(frame=i, destination=direction)
                    run = 1
                else:
                    run += 1
                if run >= sustain:
                    frame = pending["frame"]
                    before = (
                        float(np.median(y[max(start, frame - sustain) : frame]))
                        if frame > start
                        else float(y[frame])
                    )
                    after = float(np.median(y[frame : i + 1]))
                    accepted.append(
                        dict(
                            kind="event",
                            transition="rise" if direction else "fall",
                            frame=frame,
                            confirmation=i,
                            before=before,
                            after=after,
                            delta=after - before,
                        )
                    )
                    state = direction
                    pending = None
                    run = 0
            elif pending is not None:
                audit.append(
                    dict(
                        kind="rejected",
                        frame=pending["frame"],
                        end_frame=i,
                        transition="rise" if direction else "fall",
                        reason="hairpin_or_insufficient_persistence",
                    )
                )
                pending = None
                run = 0
        if pending is not None:
            audit.append(
                dict(
                    kind="rejected",
                    frame=pending["frame"],
                    end_frame=stop,
                    transition="rise" if pending["destination"] else "fall",
                    reason="right_censored_at_gap"
                    if stop < len(x)
                    else "right_censored_at_recording_end",
                )
            )
        if state == 1:
            audit.append(
                dict(
                    kind="boundary",
                    frame=stop - 1,
                    end_frame=stop,
                    reason="high_activity_at_segment_end",
                )
            )
        start = stop
    return accepted, audit, y


def simulator_events(load, threshold=0.05, persist=3):
    events = []
    on = np.asarray(load) >= threshold
    for i in range(1, len(on)):
        if (
            on[i] != on[i - 1]
            and i + persist <= len(on)
            and np.all(on[i : i + persist] == on[i])
        ):
            events.append((i, "rise" if on[i] else "fall"))
    return events
