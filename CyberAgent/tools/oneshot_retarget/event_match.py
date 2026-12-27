"""Match ordered glove transitions to simulated contact events."""

from .events import simulator_events

RADIUS = 30


def match(events, loads):
    """Maximum-cardinality ordered edge matching, then minimum total lag."""
    assigned = [None] * len(events)
    for h in (0, 1):
        ids = [i for i, e in enumerate(events) if e["handIndex"] == h]
        edges = simulator_events(loads[:, h])
        scores = [(0, 0, ()) for _ in range(len(edges) + 1)]
        for i in ids:
            row = [(0, 0, ())]
            for j, (t, kind) in enumerate(edges):
                best = max(row[-1], scores[j + 1])
                lag = t - events[i]["frame"]
                if kind == events[i]["transition"] and abs(lag) <= RADIUS:
                    count, neg_error, pairs = scores[j]
                    best = max(
                        best, (count + 1, neg_error - abs(lag), pairs + ((i, t),))
                    )
                row.append(best)
            scores = row
        for i, t in scores[-1][2]:
            assigned[i] = t
    return assigned
