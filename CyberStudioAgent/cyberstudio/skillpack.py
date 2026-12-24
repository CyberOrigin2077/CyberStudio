"""
Skill packages: the one format shared by teacher production, training, replay and the agent workspace.

A package is a folder with a `skill.json` manifest and, optionally, a teacher reference (`.npz`) and a policy file.
Everything here is standard library only, including the `.npz` reader, so a package can be validated and replayed
on a machine that has neither NumPy nor a simulator.
"""

import ast
import hashlib
import json
import struct
import zipfile
from array import array
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCHEMA = "cyberstudio.skill/v1"
REF_FORMAT = "cyberstudio.ref/v1"

# What a number or a motion is evidence of, from weakest to strongest. Never report one level as another.
EVIDENCE_LEVELS = {
    "keyframe_preview": "Scripted keyframes for illustration. No physics.",
    "surrogate": "Parametric stand-in for practice. No physics. Numbers are synthetic.",
    "kinematic_reference": "A person's recorded motion moved onto the robot hand. No physics: nothing has checked that the object follows.",
    "teacher_replay": "States recorded from a scripted or teacher controller in a physics simulation. Not a trained policy.",
    "physics_rollout": "A policy anyone supplies, run in a CPU physics simulation of one recorded grasp and re-run by whoever checks it. Simulation only.",
    "policy_evaluation": "A trained policy run on its own in a physics simulation.",
    "real_hardware": "Measured on a physical robot.",
}

KINDS = ("task", "policy")
PACKAGE_ROOT = Path(__file__).resolve().parent
HUB_ROOT = PACKAGE_ROOT / "hub"

# Arrays every reference carries, with the trailing shape after the step axis (None = any width).
REF_REQUIRED = {"t": (), "obj_pose": (7,), "obj_state": (None,), "obj_internal": (None,)}
REF_PER_HAND = {"q_{h}": (None,), "qs_{h}": (None,), "wrist_{c}": (7,), "tips_{c}": (5, 3), "contact_{c}": (5,)}

_NPY_CODES = {"<f4": "f", "<f8": "d", "<i4": "i", "<i8": "q", "|b1": "B", "|u1": "B", "|i1": "b"}


class SkillPackageError(ValueError):
    pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _read_npy(fh) -> Tuple[Tuple[int, ...], str, bytes]:
    if fh.read(6) != b"\x93NUMPY":
        raise SkillPackageError("not an .npy array")
    major = fh.read(2)[0]
    (hlen,) = struct.unpack("<H" if major == 1 else "<I", fh.read(2 if major == 1 else 4))
    header = ast.literal_eval(fh.read(hlen).decode("latin1"))
    if header.get("fortran_order"):
        raise SkillPackageError("Fortran-ordered arrays are not supported")
    return tuple(header["shape"]), header["descr"], fh.read()


class Reference:
    """A teacher reference read from an `.npz` file. Arrays are flat, row-major, with their shape kept alongside."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.shapes: Dict[str, Tuple[int, ...]] = {}
        self._data: Dict[str, array] = {}
        self.meta: Dict[str, Any] = {}
        with zipfile.ZipFile(self.path) as zf:
            for name in zf.namelist():
                key = name[:-4] if name.endswith(".npy") else name
                with zf.open(name) as fh:
                    shape, descr, raw = _read_npy(fh)
                if key == "meta":
                    if not descr.startswith("<U"):
                        raise SkillPackageError("reference meta must be a little-endian unicode string")
                    self.meta = json.loads(raw.decode("utf-32-le").rstrip("\x00"))
                    continue
                code = _NPY_CODES.get(descr)
                if code is None:
                    raise SkillPackageError(f"array '{key}' has unsupported dtype {descr}")
                values = array(code)
                values.frombytes(raw)
                self.shapes[key] = shape
                self._data[key] = values

    @property
    def steps(self) -> int:
        return self.shapes["t"][0]

    @property
    def dt(self) -> float:
        t = self._data["t"]
        return round(t[1] - t[0], 6) if len(t) > 1 else 0.0

    @property
    def duration_s(self) -> float:
        return round(self.steps * self.dt, 3)

    @property
    def hands(self) -> List[str]:
        return [h for h in ("left", "right") if f"q_{h}" in self.shapes]

    def width(self, key: str) -> int:
        n = 1
        for d in self.shapes[key][1:]:
            n *= d
        return n

    def row(self, key: str, k: int) -> List[float]:
        w = self.width(key)
        return list(self._data[key][k * w:(k + 1) * w])

    def validate(self) -> List[str]:
        """Problems that make the file unusable as a reference. Empty when it is fine."""
        problems: List[str] = []
        if "t" not in self.shapes:
            return ["missing array 't'"]
        steps = self.steps
        expected = dict(REF_REQUIRED)
        if not self.hands:
            problems.append("no hand found (expected q_left and/or q_right)")
        for hand in self.hands:
            for pattern, tail in REF_PER_HAND.items():
                expected[pattern.format(h=hand, c=hand[0])] = tail
        for key, tail in expected.items():
            shape = self.shapes.get(key)
            if shape is None:
                problems.append(f"missing array '{key}'")
                continue
            if shape[0] != steps:
                problems.append(f"'{key}' has {shape[0]} steps, 't' has {steps}")
            if len(shape) - 1 != len(tail) or any(want is not None and got != want for got, want in zip(shape[1:], tail)):
                problems.append(f"'{key}' has shape {shape}, expected (steps, {', '.join('*' if w is None else str(w) for w in tail)})")
        if "object" not in self.meta:
            problems.append("meta has no 'object' (the object adapter the tracker should use)")
        names = self.meta.get("obj_state")
        if names is not None and "obj_state" in self.shapes and len(names) != self.width("obj_state"):
            problems.append("meta 'obj_state' names do not match the obj_state width")
        if self.meta.get("tool_pts") and "tool_pts" not in self.shapes:
            problems.append("meta names tool points but there is no 'tool_pts' array")
        return problems

    def summary(self) -> Dict[str, Any]:
        return {
            "steps": self.steps, "dt": self.dt, "duration_s": self.duration_s, "hands": self.hands,
            "joints_per_hand": {h: self.width(f"q_{h}") for h in self.hands},
            "object": self.meta.get("object"), "object_state": self.meta.get("obj_state"),
            "tool": self.meta.get("tool"), "source": self.meta.get("source"),
        }

    def frames(self, stride: int = 2, digits: int = 4, keys: Optional[List[str]] = None) -> Dict[str, Any]:
        """Replay data for a viewer: every `stride`-th step, rounded, as plain lists."""
        stride = max(1, int(stride))
        if keys is None:
            keys = [k for k in self.shapes if k not in ("q_left", "q_right")]  # joint states (qs_*) are what was reached
        keys = [k for k in keys if k in self.shapes and self.width(k)]   # an empty array (no tool points) is left out
        idx = list(range(0, self.steps, stride))
        if idx[-1] != self.steps - 1:
            idx.append(self.steps - 1)
        out: Dict[str, Any] = {"steps": len(idx), "dt": round(self.dt * stride, 6), "widths": {k: self.width(k) for k in keys}}
        for key in keys:
            rows = []
            for k in idx:
                r = self.row(key, k)
                rows.append([int(v) for v in r] if self._data[key].typecode in "Bbiq" else [round(v, digits) for v in r])
            out[key] = rows
        return out


def _need(doc: Dict[str, Any], key: str, kind, problems: List[str], where: str = "") -> Any:
    val = doc.get(key)
    if val is None or not isinstance(val, kind) or (isinstance(val, (str, list)) and not val and kind is not list):
        problems.append(f"{where}'{key}' is missing or not a {getattr(kind, '__name__', kind)}")
        return None
    return val


class SkillPackage:
    def __init__(self, directory: Path) -> None:
        self.dir = Path(directory)
        manifest = self.dir / "skill.json"
        if not manifest.exists():
            raise SkillPackageError(f"{self.dir} has no skill.json")
        try:
            self.manifest: Dict[str, Any] = json.loads(manifest.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise SkillPackageError(f"{manifest}: {exc}") from exc
        self._reference: Optional[Reference] = None

    @property
    def id(self) -> str:
        return str(self.manifest.get("id", self.dir.name))

    @property
    def reference_path(self) -> Optional[Path]:
        ref = self.manifest.get("reference")
        return (self.dir / ref["path"]).resolve() if isinstance(ref, dict) and ref.get("path") else None

    def reference(self) -> Reference:
        if self._reference is None:
            path = self.reference_path
            if path is None:
                raise SkillPackageError(f"skill '{self.id}' has no teacher reference")
            self._reference = Reference(path)
        return self._reference

    def validate(self, deep: bool = True) -> List[str]:
        """Problems with the package. `deep` also opens the reference and checks its hash and arrays."""
        m, problems = self.manifest, []
        if m.get("schema") != SCHEMA:
            problems.append(f"'schema' must be '{SCHEMA}'")
        sid = _need(m, "id", str, problems)
        if sid and sid != self.dir.name:
            problems.append(f"id '{sid}' does not match folder name '{self.dir.name}'")
        if m.get("kind") not in KINDS:
            problems.append(f"'kind' must be one of {KINDS}")
        for key in ("name", "description"):
            _need(m, key, str, problems)
        emb = _need(m, "embodiment", dict, problems)
        if emb is not None:
            _need(emb, "robot", str, problems, "embodiment.")
            hands = emb.get("hands")
            if not isinstance(hands, list) or not hands or any(h not in ("left", "right") for h in hands):
                problems.append("embodiment.'hands' must list 'left' and/or 'right'")
        if not isinstance(m.get("failure_modes", []), list):
            problems.append("'failure_modes' must be a list")
        if m.get("kind") == "task" and not (isinstance(m.get("policies"), list) and m["policies"]):
            problems.append("a task must list its 'policies' in execution order")
        author = m.get("author")
        if author is not None and not (isinstance(author, dict) and isinstance(author.get("name"), str) and author["name"].strip()):
            problems.append("'author' must be an object with a 'name'")

        ref = m.get("reference")
        if ref is not None:
            if not isinstance(ref, dict):
                problems.append("'reference' must be an object")
            else:
                if ref.get("format") != REF_FORMAT:
                    problems.append(f"reference.'format' must be '{REF_FORMAT}'")
                if ref.get("evidence") not in EVIDENCE_LEVELS:
                    problems.append(f"reference.'evidence' must be one of {list(EVIDENCE_LEVELS)}")
                path = self.reference_path
                if path is None or not path.exists():
                    problems.append("reference.'path' does not point to a file")
                elif self.dir.resolve() not in path.parents:
                    problems.append("reference.'path' must stay inside the package")
                elif deep:
                    if ref.get("sha256") != sha256_file(path):
                        problems.append("reference.'sha256' does not match the file")
                    try:
                        problems += [f"reference: {p}" for p in self.reference().validate()]
                    except (SkillPackageError, zipfile.BadZipFile, KeyError) as exc:
                        problems.append(f"reference: {exc}")

        train = m.get("training")
        if train is not None:
            if not isinstance(train, dict) or not train.get("backend") or not train.get("task_id"):
                problems.append("'training' needs 'backend' and 'task_id'")
        sur = m.get("surrogate")
        if sur is not None:
            params = sur.get("target_params") if isinstance(sur, dict) else None
            if not (isinstance(params, list) and len(params) == 6 and all(isinstance(p, (int, float)) for p in params)):
                problems.append("surrogate.'target_params' must be six numbers")
        if ref is None and train is None and sur is None:
            problems.append("a skill needs at least one of 'reference', 'training' or 'surrogate'")
        return problems

    def evidence(self) -> List[str]:
        """Evidence levels this package can back, strongest last."""
        m, levels = self.manifest, []
        if m.get("stages"):
            levels.append("keyframe_preview")
        if m.get("surrogate"):
            levels.append("surrogate")
        if isinstance(m.get("reference"), dict):
            levels.append(m["reference"].get("evidence", "teacher_replay"))
        return levels


def load_hub(root: Optional[Path] = None) -> Dict[str, SkillPackage]:
    """All packages in a hub folder, in the order its `index.json` lists them."""
    root = Path(root or HUB_ROOT)
    index = json.loads((root / "index.json").read_text(encoding="utf-8"))
    if index.get("schema") != "cyberstudio.hub/v1":
        raise SkillPackageError(f"{root / 'index.json'}: 'schema' must be 'cyberstudio.hub/v1'")
    hub: Dict[str, SkillPackage] = {}
    for sid in index["skills"]:
        pkg = SkillPackage(root / sid)
        if pkg.id != sid:
            raise SkillPackageError(f"hub index lists '{sid}' but the package calls itself '{pkg.id}'")
        hub[sid] = pkg
    return hub


def hub_fingerprint(root: Optional[Path] = None) -> str:
    """One hash over every manifest in the hub, so a certificate can say which skill definitions it was run against."""
    root = Path(root or HUB_ROOT)
    h = hashlib.sha256()
    for path in sorted(root.glob("*/skill.json")) + [root / "index.json"]:
        h.update(path.relative_to(root).as_posix().encode())
        h.update(path.read_bytes())
    return h.hexdigest()
