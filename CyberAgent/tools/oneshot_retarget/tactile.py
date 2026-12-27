"""Normalize observed pressure and measure relative simulated load errors."""

import numpy as np


def measurements(c):
    # A missing or stale glove record never becomes evidence for zero force.
    tick = np.arange(c["n"])
    a, b = c["windows"]
    phase = (tick >= a) & (tick <= b)
    age = c["ageMs"]
    valid = ((age >= 0) & (age <= 50)).all(2)
    owner = c["weights"].max(axis=1)
    load = c["relative_load"]
    valid &= np.isfinite(load)
    fitting = valid & phase[:, None] & (owner > 0.04)
    target = np.zeros_like(load)
    denom = np.zeros(2)
    for h in range(2):
        used = fitting[:, h]
        if used.sum() < 4:
            fitting[:, h] = False
            continue
        denom[h] = np.percentile(load[used, h], 95)
        if denom[h] < 1e-5:
            fitting[:, h] = False
            continue
        target[valid[:, h], h] = np.clip(load[valid[:, h], h] / denom[h], 0, 1)
    return dict(target=target, mask=fitting, denom=denom, owner=owner, valid=valid)


def tactile_metrics(meas, mean):
    target = meas["target"]
    mask = meas["mask"]
    sim = np.zeros_like(mean)
    errors = []
    corr = []
    denom = []
    timing = []
    for h in range(2):
        use = mask[:, h]
        if not use.any():
            errors.append(None)
            corr.append(None)
            denom.append(None)
            timing.append(None)
            continue
        y = target[use, h]
        ref = max(float(np.percentile(mean[use, h], 95)), 0.05)
        denom.append(ref)
        sim[:, h] = np.clip(mean[:, h] / ref, 0, 1)
        z = sim[use, h]
        errors.append(float(np.mean(abs(z - y))))
        corr.append(
            float(np.corrcoef(y, z)[0, 1]) if min(y.std(), z.std()) > 1e-6 else None
        )
        # Only score missed clear load excursions; a low signal is ambiguous.
        high = y >= 0.5
        timing.append(float(np.mean(mean[use, h][high] < 0.05)) if high.any() else None)
    return dict(
        normalMAE=errors,
        correlation=corr,
        coverage=mask.sum(0).tolist(),
        loadP95=meas["denom"].tolist(),
        normalP95N=denom,
        missedHighLoad=timing,
    ), sim
