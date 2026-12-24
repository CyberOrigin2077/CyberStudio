"""
What is tried, and how it is scored. Everything in this file decides a number of the matrix, so it is part of
the fingerprint the shipped matrix carries. Standard library only.

An attribute is one named way for a hand to act on an object. Layer 1 is `pick`: take the object from a table,
lift it and hold it. A pick attribute has four parts:

  shape      which fingers close on the object, as one family of postures over the opening width
  approach   where the hand comes from: `top`, down onto the object, or `side`, in along the table
  axis       which width of the object the fingers close across: its `narrow` or its `wide` one
  region     where on the object: at its `centre` of mass, or near one `end`

`hands` is how many hands the attribute needs. Every attribute of this layer needs one.
"""

import itertools
from typing import Any, Dict, List, Tuple

SCHEMA = "cyberstudio.hand-attributes/v1"
LAYER = "pick"
# The fingers that oppose the thumb, counted from the index (1) to the little finger (4).
SHAPES: Dict[str, Dict[str, Any]] = {
    "pinch2": {"title": "Pinch 2", "fingers": [1], "what": "thumb and index"},
    "tripod": {"title": "Tripod", "fingers": [1, 2], "what": "thumb, index, middle"},
    "pinch5": {"title": "Pinch 5", "fingers": [1, 2, 3, 4], "what": "thumb and four fingers"},
}
APPROACHES = ("top", "side")
AXES = ("narrow", "wide")
REGIONS = ("centre", "end")
ATTRIBUTES: List[Dict[str, Any]] = [
    {"id": f"{shape}.{approach}.{axis}.{region}", "hands": 1, "shape": shape, "approach": approach, "axis": axis, "region": region}
    for shape, approach, axis, region in itertools.product(SHAPES, APPROACHES, AXES, REGIONS)]

# One entry per distinct rigid object of the scenes that ship in the package: (scene, body). The same container,
# lid and tray appear in two scenes, and the three key blades differ by grams, so each is tried once.
OBJECTS: Tuple[Tuple[str, str], ...] = (
    ("bottle", "bottle"), ("bottle", "cap"), ("box", "container"), ("box", "lid"), ("key", "blade_a"), ("key", "wire_ring"),
    ("onset", "basin"), ("onset", "flask"), ("onset", "closure"), ("onset", "protector"), ("onset", "tube"), ("plate", "plate"),
    ("pour", "tray"), ("pour", "dispenser"), ("scoop", "ladle"), ("spatula", "spatula"))


def object_id(scene: str, body: str) -> str:
    return body if scene == body else f"{scene}-{body}"


OBJECT_IDS: Tuple[str, ...] = tuple(object_id(scene, body) for scene, body in OBJECTS)

# The grasp, in metres.
DEPTH = 0.025            # how far past the first surface the fingertips go
SQUEEZE = 0.012          # how far past the surface each side is asked to close; the servo turns this into force
TIP_FLOOR = 0.007        # lowest the middle of a fingertip may be above the table
CLEAR = 0.012            # opening left on each side before closing
BACK = 0.08              # the approach starts this far back along its direction
LIFT = 0.12
# The rollout: control step in seconds, simulation steps in it (as in the physics level), and the phases in control steps.
STEP_S, SUBSTEPS = 0.02, 4
PHASES = (("settle", 10), ("approach", 40), ("pause", 5), ("close", 30), ("squeeze", 15), ("lift", 50), ("hold", 50))
# Held: the object rose by this share of the lift, is off the table, and in the hold moved less than DRIFT in the
# hand and slower than SPEED at its end. Clean: held, and turned by no more than TURN degrees.
RISE_SHARE, DRIFT, SPEED, TURN = 0.8, 0.010, 0.02, 30.0

# The score of a cell: every pad friction with every scored start. The search for a setting sees other starts.
PAD_FRICTION = (0.3, 0.5, 0.7, 1.0)
SEARCH_STARTS_MM = ((0, 0), (5, 0), (-5, 0), (0, 5), (0, -5))
SCORE_STARTS_MM = ((3, 3), (-3, 3), (3, -3), (-3, -3), (7, 0))
DEFAULT = (DEPTH, SQUEEZE)
SETTINGS = tuple((depth, squeeze) for depth in (0.015, 0.025, 0.035) for squeeze in (0.005, 0.012, 0.020))
# How a rollout can end, from best to worst.
STAGES = ("held", "moves in the hand", "lost while lifting", "no grip after closing", "knocked on the way in")
# Why an attribute cannot be tried on an object.
REASONS = {
    "wide": "Wider than the hand opens",
    "table": "The hand would be in the table",
    "flat": "Too flat for the fingers to close on",
    "inside": "The open hand would start inside the object",
    "other": "Nothing to close on at that place",
}
