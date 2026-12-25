"""
Policies for a physics level.

A policy maps what the hand senses at one control step (the observation, 18 numbers) to a residual on every joint
target (the action, one number per joint, each cut to [-1, 1] and scaled by the level). There are two ways to write
one:

  as data   a `cyberstudio.policy/v1` JSON document. It is read, never executed, so it can be scored by anyone,
            sent over MCP and entered on a board.
  as code   a Python file that defines `policy(observation)`. It runs on the machine of whoever wrote it and is
            never loaded from a board, a certificate or a tool call.

Checking a document needs the standard library only. Turning it into a function needs numpy.
"""

import hashlib
import json
import math
from typing import Any, Callable, Dict, List, Optional, Sequence

from .level import PlayError

POLICY_SCHEMA = "cyberstudio.policy/v1"
MAX_BYTES = 256 * 1024
MAX_KNOTS = 64
MAX_LAYERS = 4
MAX_WIDTH = 64
MAX_PARTS = 4
DIGITS = 6

KINDS = {
    "schedule": ("Open loop. `knots` is a list of {\"step\": control step, \"action\": values}; the action is interpolated "
                 "linearly between knots and held before the first and after the last. `action` is a list with one "
                 "number per joint, or an object {joint name: number} in which joints left out are 0."),
    "linear": ("Feedback. action = weights x observation + bias. `weights` has one row per joint and one column per "
               "observation entry; `bias` has one number per joint. Either may be left out and is then zero."),
    "mlp": ("Feedback. `layers` is a list of {\"weights\", \"bias\"}; tanh between layers, none after the last. The first "
            "layer takes the observation and the last returns one number per joint."),
    "sum": "`parts` is a list of policies of the kinds above. Their actions are added.",
}


def _number(value: Any, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise PlayError(f"{where} must be a finite number.")
    return round(float(value), DIGITS)


def _vector(values: Any, size: int, where: str) -> List[float]:
    if not isinstance(values, (list, tuple)) or len(values) != size:
        raise PlayError(f"{where} must be a list of {size} numbers.")
    return [_number(v, where) for v in values]


def _matrix(rows: Any, n_rows: int, n_cols: int, where: str) -> List[List[float]]:
    if not isinstance(rows, (list, tuple)) or len(rows) != n_rows:
        raise PlayError(f"{where} must have {n_rows} rows.")
    return [_vector(row, n_cols, f"{where}[{i}]") for i, row in enumerate(rows)]


def _action(value: Any, joints: Sequence[str], where: str) -> List[float]:
    if isinstance(value, dict):
        unknown = [name for name in value if name not in joints]
        if unknown:
            raise PlayError(f"{where} names joints the hand does not have: {', '.join(map(str, unknown[:4]))}.")
        return [_number(value.get(name, 0.0), f"{where}.{name}") for name in joints]
    return _vector(value, len(joints), where)


def _normalize(doc: Any, joints: Sequence[str], n_obs: int, steps: int, depth: int = 0) -> Dict[str, Any]:
    if not isinstance(doc, dict):
        raise PlayError("A policy is a JSON object.")
    kind = doc.get("kind")
    n = len(joints)
    if kind == "schedule":
        knots = doc.get("knots")
        if not isinstance(knots, list) or not 1 <= len(knots) <= MAX_KNOTS:
            raise PlayError(f"A schedule needs between 1 and {MAX_KNOTS} knots.")
        out = []
        for i, knot in enumerate(knots):
            if not isinstance(knot, dict):
                raise PlayError(f"knots[{i}] must be an object with 'step' and 'action'.")
            step = knot.get("step")
            if isinstance(step, bool) or not isinstance(step, int) or not 0 <= step < steps:
                raise PlayError(f"knots[{i}].step must be a whole number from 0 to {steps - 1}.")
            out.append({"step": step, "action": _action(knot.get("action"), joints, f"knots[{i}].action")})
        out.sort(key=lambda k: k["step"])
        if len({k["step"] for k in out}) != len(out):
            raise PlayError("Two knots of a schedule share a step.")
        return {"kind": "schedule", "knots": out}
    if kind == "linear":
        weights, bias = doc.get("weights"), doc.get("bias")
        return {
            "kind": "linear",
            "weights": [[0.0] * n_obs for _ in range(n)] if weights is None else _matrix(weights, n, n_obs, "weights"),
            "bias": [0.0] * n if bias is None else _vector(bias, n, "bias"),
        }
    if kind == "mlp":
        layers = doc.get("layers")
        if not isinstance(layers, list) or not 1 <= len(layers) <= MAX_LAYERS:
            raise PlayError(f"An mlp needs between 1 and {MAX_LAYERS} layers.")
        out, width = [], n_obs
        for i, layer in enumerate(layers):
            if not isinstance(layer, dict) or not isinstance(layer.get("bias"), list):
                raise PlayError(f"layers[{i}] must be an object with 'weights' and 'bias'.")
            size = len(layer["bias"])
            if not 1 <= size <= MAX_WIDTH:
                raise PlayError(f"layers[{i}] must have between 1 and {MAX_WIDTH} units.")
            out.append({"weights": _matrix(layer.get("weights"), size, width, f"layers[{i}].weights"),
                        "bias": _vector(layer["bias"], size, f"layers[{i}].bias")})
            width = size
        if width != n:
            raise PlayError(f"The last layer of an mlp must return {n} numbers, one per joint.")
        return {"kind": "mlp", "layers": out}
    if kind == "sum":
        parts = doc.get("parts")
        if depth or not isinstance(parts, list) or not 1 <= len(parts) <= MAX_PARTS:
            raise PlayError(f"A sum needs between 1 and {MAX_PARTS} parts, none of which is itself a sum.")
        return {"kind": "sum", "parts": [_normalize(part, joints, n_obs, steps, depth + 1) for part in parts]}
    raise PlayError(f"Unknown policy kind '{kind}'. Kinds: {', '.join(KINDS)}.")


def normalize(doc: Any, joints: Sequence[str], n_obs: int, steps: int) -> Dict[str, Any]:
    """The policy in the one form it is scored and hashed in. Raises PlayError with the reason if it cannot be used."""
    if isinstance(doc, dict) and doc.get("schema") not in (None, POLICY_SCHEMA):
        raise PlayError(f"Not a {POLICY_SCHEMA} document.")
    try:
        size = len(json.dumps(doc))
    except (TypeError, ValueError):
        raise PlayError("A policy must be plain JSON.") from None
    if size > MAX_BYTES:
        raise PlayError(f"The policy is larger than {MAX_BYTES // 1024} KB.")
    out = {"schema": POLICY_SCHEMA, **_normalize(doc, joints, n_obs, steps)}
    if isinstance(doc.get("note"), str):
        out["note"] = doc["note"][:240]
    return out


def canonical(doc: Dict[str, Any]) -> str:
    """The text a normalized policy is hashed as. The note is left out: it does not change what the hand does."""
    return json.dumps({k: v for k, v in doc.items() if k != "note"}, sort_keys=True, separators=(",", ":"))


def sha256(doc: Dict[str, Any]) -> str:
    return hashlib.sha256(canonical(doc).encode("utf-8")).hexdigest()


def zero(joints: Sequence[str]) -> Dict[str, Any]:
    """The policy that adds nothing: the hand follows the reference as it is."""
    return {"schema": POLICY_SCHEMA, "kind": "schedule", "knots": [{"step": 0, "action": [0.0] * len(joints)}]}


def compile_policy(doc: Dict[str, Any], steps: int) -> Callable[[Any], Any]:
    """A function of the observation from a normalized policy. One function plays one rollout: a schedule counts the
    steps it has been called, so make a new one for every rollout."""
    import numpy as np

    kind = doc["kind"]
    if kind == "schedule":
        at = np.array([k["step"] for k in doc["knots"]], float)
        values = np.array([k["action"] for k in doc["knots"]], float)
        table = np.stack([np.interp(np.arange(steps), at, values[:, j]) for j in range(values.shape[1])], axis=1)
        clock = iter(range(steps))
        return lambda obs: table[next(clock)]
    if kind == "linear":
        weights, bias = np.array(doc["weights"], float), np.array(doc["bias"], float)
        return lambda obs: weights @ obs + bias
    if kind == "mlp":
        layers = [(np.array(layer["weights"], float), np.array(layer["bias"], float)) for layer in doc["layers"]]

        def run(obs):
            x = obs
            for i, (w, b) in enumerate(layers):
                x = w @ x + b
                if i < len(layers) - 1:
                    x = np.tanh(x)
            return x
        return run
    parts = [compile_policy(part, steps) for part in doc["parts"]]
    return lambda obs: sum(part(obs) for part in parts)


def load_python(path: str, info: Optional[Dict[str, Any]] = None) -> Callable[[], Callable[[Any], Any]]:
    """A factory of policy functions from a Python file. The file defines `policy(observation)`, or
    `make_policy(level)` that returns such a function and is called once per rollout with the level's summary.

    This executes the file. Only call it on a file the user of this machine named."""
    with open(path, encoding="utf-8") as handle:
        source = handle.read()
    scope: Dict[str, Any] = {"__name__": "cyberstudio_policy", "__file__": str(path)}
    try:
        exec(compile(source, str(path), "exec"), scope)
    except Exception as exc:
        raise PlayError(f"{path} could not be loaded: {type(exc).__name__}: {exc}") from exc
    if callable(scope.get("make_policy")):
        return lambda: scope["make_policy"](info or {})
    if callable(scope.get("policy")):
        return lambda: scope["policy"]
    raise PlayError(f"{path} defines neither policy(observation) nor make_policy(level).")
