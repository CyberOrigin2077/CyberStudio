"""Read-only F501 metrics on the complete capture clock of one verified cohort."""

import numpy as np

from .common import require
from .event_match import match
from .events import simulator_events


def edges(events, loads):
    """Keep the original event order for one-to-one matching across polarities."""
    require(np.isfinite(loads).all() and np.all(loads >= 0), "Invalid digit loads")
    assigned = match(events, loads)
    simulated = [edge for h in range(2) for _, edge in simulator_events(loads[:, h])]
    result = {}
    for kind in ("rise", "fall"):
        lags = [
            None if t is None else int(t) - e["frame"]
            for e, t in zip(events, assigned, strict=True)
            if e["transition"] == kind
        ]
        result[kind] = (lags, simulated.count(kind))
    return result


def ratio(a, b):
    return a / b if b else None


def event_totals(channels):
    lags = [t for times, _ in channels for t in times]
    matched = [abs(t) for t in lags if t is not None]
    simulated = sum(count for _, count in channels)
    return dict(
        source=len(lags),
        simulated=simulated,
        matched=len(matched),
        recall=ratio(len(matched), len(lags)),
        precision=ratio(len(matched), simulated),
        withinThreeFrames=sum(t <= 3 for t in matched),
        meanAbsLagFrames=float(np.mean(matched)) if matched else None,
    )
