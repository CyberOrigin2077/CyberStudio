"""
Step 5b of the chain: fit the physical parameters of the simulation to the recording.

The replay of step 4 uses the hand model's fingertip friction and an assumed object mass. Neither was measured.
What the recording does say is that the person carried the piece: the glove reports held contact from the lift to
the release, on three pads. So the simulation is run again over a grid of fingertip friction and object mass, from
a few slightly different starts, and each cell is scored on two things the recording can check:

  carried     the piece is lifted, stays with the hand until the release and is set down where the recording says
  agreement   simulated contact agrees with glove contact, site by site, on the same clock

The result is the part of the grid in which the recording is reproduced, and the lowest fingertip friction that
carries the piece at the assumed mass. It is a fit in simulation to one recording. Nothing is measured on hardware.

    python identify.py            # needs out/ref_<episode>.npz from run.py
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Dict

import numpy as np

import simenv

PAD_FRICTION = (0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0, 1.2, 1.5, 2.0)
MASS_KG = (0.002, 0.005, 0.01, 0.02, 0.035, 0.05, 0.07, 0.1)
STARTS = tuple((dx, dy) for dx in (0.0, 0.002, -0.002) for dy in (0.0, 0.002, -0.002))     # object start offsets, metres
OBJECT_FRICTION_CHECK = (0.3, 0.8, 1.6)
MODEL_PAD_FRICTION = 0.3


def cell(env: simenv.HandObjectEnv, pad: float, mass: float, mu: float = simenv.OBJECT_MU) -> Dict[str, float]:
    runs = [simenv.rollout(env, sc=simenv.Scenario(dxy=s, mass=mass, mu=mu, tip_mu=pad)) for s in STARTS]
    return {
        "carried_share": float(np.mean([r["success"] for r in runs])),
        "lifted_share": float(np.mean([r["lifted"] for r in runs])),
        "agreement": float(np.mean([r["contact_agreement"] for r in runs])),
        "object_error_mm": float(np.mean([r["object_error_mm"]["mean_while_held"] for r in runs])),
        "release_error_mm": float(np.mean([r["object_error_mm"]["at_release"] for r in runs])),
    }


def fit(env: simenv.HandObjectEnv) -> dict:
    clock = time.time()
    grid = [[cell(env, pad, mass) for pad in PAD_FRICTION] for mass in MASS_KG]             # rows: mass, columns: friction
    layer = lambda key, digits: [[round(c[key], digits) for c in row] for row in grid]
    carried = np.array(layer("carried_share", 2))

    def needed(row: np.ndarray):
        """Lowest friction from which most starts are carried, at that value and at every higher one tried."""
        ok = row > 0.5
        for i in range(len(ok)):
            if ok[i:].all():
                return PAD_FRICTION[i]
        return None

    needs = {str(m): needed(carried[i]) for i, m in enumerate(MASS_KG)}
    i_mass = MASS_KG.index(simenv.OBJECT_MASS)
    pad = needs[str(simenv.OBJECT_MASS)]
    base = cell(env, MODEL_PAD_FRICTION, simenv.OBJECT_MASS)
    fitted = None
    if pad is not None:
        fitted = {"pad_friction": pad, "mass_kg": simenv.OBJECT_MASS,
                  **{k: round(v, 3) for k, v in grid[i_mass][PAD_FRICTION.index(pad)].items()},
                  "rule": "the lowest fingertip friction on the grid from which most starts are carried, at the assumed mass"}
    # Object friction: the hand's contact geoms take priority in the model, so the object's own value should not matter.
    check = [{"object_friction": mu, **{k: round(v, 3) for k, v in cell(env, pad or MODEL_PAD_FRICTION, simenv.OBJECT_MASS, mu).items()}}
             for mu in OBJECT_FRICTION_CHECK]
    spread = max(c["agreement"] for c in check) - min(c["agreement"] for c in check)
    cells = len(PAD_FRICTION) * len(MASS_KG)
    return {
        "schema": "cyberstudio.physics_fit/v1",
        "episode": env.meta.get("episode"), "hand": env.side,
        "evidence": "fit in simulation to one recording",
        "what": ("CPU MuJoCo, zero residual. The reference is replayed over a grid of fingertip friction and object mass, "
                 "from %d starts each, and scored on what the recording can check: the piece is carried, and simulated "
                 "contact agrees with the glove." % len(STARTS)),
        "parameters": [
            {"id": "pad_friction", "name": "Fingertip friction", "unit": "", "model_value": MODEL_PAD_FRICTION,
             "model_source": "the hand model's value", "fitted": pad,
             "identified": "lower bound" if pad is not None else "not found on the grid",
             "note": "the lowest value that carries the piece; any higher value on the grid carries it too"},
            {"id": "object_mass", "name": "Object mass", "unit": "kg", "model_value": simenv.OBJECT_MASS,
             "model_source": "assumed, the piece was not weighed; the policy for the same grasp, step 8, was trained at 15 g", "fitted": None,
             "identified": "only together with friction",
             "note": "a lighter piece mostly needs less friction; the recording cannot tell the two apart"},
            {"id": "object_friction", "name": "Object friction", "unit": "", "model_value": simenv.OBJECT_MU,
             "model_source": "assumed", "fitted": None,
             "identified": "no effect" if spread < 0.02 else "weak",
             "note": "the hand's contact geoms take priority in the model, so the pair uses the hand's friction"},
        ],
        "grid": {"pad_friction": list(PAD_FRICTION), "mass_kg": list(MASS_KG), "starts": len(STARTS),
                 "start_offsets_mm": [[round(x * 1000, 1) for x in s] for s in STARTS],
                 "carried_share": layer("carried_share", 2), "lifted_share": layer("lifted_share", 2),
                 "agreement": layer("agreement", 3), "object_error_mm": layer("object_error_mm", 1)},
        "needed_pad_friction": needs,
        "baseline": {"pad_friction": MODEL_PAD_FRICTION, "mass_kg": simenv.OBJECT_MASS, **{k: round(v, 3) for k, v in base.items()}},
        "fitted": fitted,
        "object_friction_check": check,
        "rollouts": (cells + 1 + len(OBJECT_FRICTION_CHECK)) * len(STARTS),
        "seconds": round(time.time() - clock, 1),
        "limits": [
            "A fit in simulation to one recording of a person. The friction of the real CyberDex pads was not measured.",
            "The glove is not calibrated to force, so the fit rests on when the pads touch and on the piece staying in the hand.",
            "Friction and mass trade off against each other. The fit gives a lower bound on friction at the assumed mass.",
            "No policy: the hand follows the reference. A policy may carry the piece with less friction.",
        ],
    }


def main() -> None:
    here = Path(__file__).resolve().parent
    path = sorted((here / "out").glob("ref_*.npz"))[-1]
    ref = dict(np.load(path, allow_pickle=True)); meta = json.loads(str(ref["meta"]))
    env = simenv.HandObjectEnv(ref, meta, meta["contact_hands"][0])
    doc = fit(env)
    g = doc["grid"]
    print("mass \\ friction " + " ".join(f"{p:>5}" for p in g["pad_friction"]))
    for m, row, agree in zip(g["mass_kg"], g["carried_share"], g["agreement"]):
        print(f"{m:>15} " + " ".join(f"{c:>5.1f}" for c in row) + "   | " + " ".join(f"{a:.2f}" for a in agree))
    print(json.dumps({k: doc[k] for k in ("needed_pad_friction", "baseline", "fitted", "object_friction_check", "rollouts", "seconds")}, indent=1))


if __name__ == "__main__":
    main()
