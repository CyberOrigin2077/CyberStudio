"""
A challenge package: one result on one challenge, as one file that another machine can check.

A link opens a challenge that ships with the screens. A result made on this machine is in no other copy, so it is
handed on as a file. The file is a zip with five JSON documents and nothing else:

  manifest.json      what the package claims, what it was made with, and the hash of every other file
  challenge.json     the conditions: the cell of the level, the checks, the circle
  policy.json        the policy, in the one restricted form a policy has as data (cyberstudio.policy/v1)
  certificate.json   the score on the whole grid of the level, as the machine that packed it measured it
  explain.json       which check fails first, where, and what is only a guess

Checking a package reads it in memory, compares every hash, and then plays the policy again under the conditions
the package names. Nothing in a package is executed: a policy is numbers, and a package that holds anything else
is refused. Making a package writes a file here and sends nothing.

Reading and comparing need the standard library only. Playing the policy again needs numpy and mujoco.
"""

import base64
import binascii
import hashlib
import io
import json
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from .. import __version__
from ..paths import HOME
from . import attempts
from . import challenge as challenges
from . import explain as explaining
from . import policy as policies
from . import software
from .level import EVIDENCE, Level, PlayError, list_levels, load_level, physics_ready

SCHEMA = "cyberstudio.challenge-pack/v1"
CHECK_SCHEMA = "cyberstudio.challenge-pack-check/v1"
SUFFIX = ".challenge.zip"
MAX_BYTES = 2 * 1024 * 1024       # the whole file
MAX_MEMBER = 1024 * 1024          # one document, unpacked
FILES = {
    "manifest.json": "what the package claims, what it was made with, and the hash of every other file",
    "challenge.json": "the conditions: the cell of the level, the checks, the circle",
    "policy.json": "the policy as data. It is read and never executed",
    "certificate.json": "the score on the whole grid of the level, as the machine that packed it measured it",
    "explain.json": "which check fails first, where, and what is only a guess",
}
MEASURED = ("lift_mm", "error_max_mm", "turn_max_deg", "final_xy_mm", "final_speed_mm_s")
NOTE = ("Made on one machine and sent nowhere by CyberStudio: whoever has the file hands it on. Check it with `cyberstudio verify <file>`, "
        "which plays the policy again. Nothing in a package is executed.")


def _json(doc: Any) -> bytes:
    return (json.dumps(doc, indent=1, sort_keys=True) + "\n").encode("utf-8")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _conditions(level: Level, at: Dict[str, Any], circle_mm: float) -> Dict[str, Any]:
    spec = level.doc["score"]
    official = spec["checks"]["placed"]["final_xy_max_m"] * 1000.0
    return {
        "schema": challenges.SCHEMA, "id": at["id"], "ref": at["ref"], "level": level.id, "level_sha256": level.fingerprint(), "version": challenges.version(level),
        "question": "Can you get this piece inside the circle?", "task": level.doc["task"],
        "condition": {"rung": at["rung"], "pad_friction": at["pad_friction"], "start": at["start"], "start_mm": at["start_mm"], "object": level.doc["object"]},
        "success": spec["checks"], "circle_mm": circle_mm, "official_mm": official,
        "may_change": "the policy only. The conditions and the checks are those of the level.",
    }


def build(level: Level, challenge: Any, run: Any = None, circle_mm: Any = None, source: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Pack one version of a challenge. `run` is what `run.policy_of` takes; without it the version that is kept.
    A version that has no score on this machine yet is scored first, which needs physics. Returns the bytes of the
    file and what it holds; nothing is written and nothing is sent."""
    from . import run as play_run
    at = attempts.where(level, challenge)
    name = str(run or attempts.kept(level, at["id"])["run"])
    lim = explaining.limits(level, explaining.circle_of(level, circle_mm))
    raw = play_run.policy_of(level, name)   # a policy written as code is refused here: it has no name as data
    policy = play_run.normalize(level, raw if raw is not None else policies.zero(level.doc["control"]["joints"]))
    rid = policies.sha256(policy)[:12]
    simulations, cert = 0, None
    kept = play_run._named(play_run.runs_dir(level.id), rid)
    if kept:
        try:
            cert = json.loads(kept.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cert = None
    if not cert or cert.get("level_sha256") != level.fingerprint():
        ready, missing = physics_ready()
        if not ready:
            raise PlayError(f"This version has no score on this machine yet, and a package holds one. {missing}")
        got = attempts.scored(level, policy, source=source, challenge=at["id"])
        cert, simulations = got["certificate"], got["score"]["rollouts"]
    why = explaining.for_run(level, at["id"], name, lim["circle_mm"])
    simulations += why["simulations"]
    cell = why["cell"]
    files = {
        "challenge.json": _json(_conditions(level, at, lim["circle_mm"])),
        "policy.json": _json(policy),
        "certificate.json": _json(cert),
        "explain.json": _json({k: v for k, v in why.items() if k != "data"}),
    }
    manifest = {
        "schema": SCHEMA, "made_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "level": level.id, "level_sha256": level.fingerprint(),
        "version": challenges.version(level), "challenge": at["ref"], "run": rid, "named": name,
        "claims": {"circle_mm": lim["circle_mm"], "official_mm": lim["official_mm"], "verdict": why["verdict"], "cell": cell,
                   "first_violation": why["first_violation"]["check"] if why["first_violation"] else None,
                   "points": cert["score"]["points"], "of": cert["score"]["of"], "grid": cert["score"]["grid"]},
        "made_with": {**(cert.get("made_with") or {}), "cyberstudio": __version__},
        "evidence": [
            {"kind": EVIDENCE, "file": "certificate.json", "what": "the whole grid of the level, played on the machine that packed it"},
            {"kind": EVIDENCE, "file": "explain.json", "what": "one rollout of the cell of the challenge, read step by step" if why["frame"] or why["simulations"] else "the cell of the challenge as it was measured"},
        ],
        "evidence_meaning": level.doc["evidence_meaning"],
        "files": [{"name": n, "sha256": _sha(data), "bytes": len(data), "what": FILES[n]} for n, data in files.items()],
        "holds_code": False, "note": NOTE,
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for n, data in [("manifest.json", _json(manifest)), *files.items()]:
            info = zipfile.ZipInfo(n, date_time=(1980, 1, 1, 0, 0, 0))   # no clock of this machine in the container
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, data)
    data = buf.getvalue()
    verdict = "passes" if why["verdict"]["ok"] else "fails"
    return {
        "name": f"{at['id']}.{rid}{SUFFIX}", "data": data, "bytes": len(data), "sha256": _sha(data), "manifest": manifest, "simulations": simulations,
        "say": (f"A package of run {rid} on {at['ref']}: it {verdict} under the {lim['circle_mm']:g} mm circle, {cert['score']['points']} of {cert['score']['of']} on the grid. "
                "It is a file on this machine. Nothing was sent: hand it on yourself, and whoever gets it checks it with `cyberstudio verify`."),
    }


def packs_dir(level_id: str) -> Path:
    """Where a package goes when nobody names a place: next to the runs of the level, in the home folder."""
    return HOME / "play" / level_id / "packs"


def write(level: Level, challenge: Any, run: Any = None, circle_mm: Any = None, out: Optional[str] = None, source: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Pack and write the file. `out` is a file or a folder; without it the file goes to the home folder."""
    got = build(level, challenge, run, circle_mm, source)
    target = Path(out).expanduser() if out else packs_dir(level.id)
    if not out:
        target.mkdir(parents=True, exist_ok=True)
    if target.is_dir():
        target = target / got["name"]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(got.pop("data"))
    return {**got, "file": str(target)}


def is_package(path: Any) -> bool:
    """Whether a file is a zip, which a certificate never is. Reads four bytes."""
    try:
        with open(str(path), "rb") as fh:
            return fh.read(4) == b"PK\x03\x04"
    except OSError:
        return False


def check_file(path: Any, rerun: bool = True, source: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Check a package that lies on this machine. No more of the file is read than a package can be long."""
    target = Path(str(path)).expanduser()
    try:
        with target.open("rb") as fh:
            data = fh.read(MAX_BYTES + 1)
    except OSError as exc:
        raise PlayError(f"The package cannot be read: {exc.strerror or exc}: {target}") from exc
    return {**check(data, rerun, source), "file": str(target)}


# -- checking a package ----------------------------------------------------------------------------------------------
class Refused(PlayError):
    """A file that is not a package this copy can check. `reason` is a short name; the message says what is wrong."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


def from_base64(text: Any) -> bytes:
    """The bytes of a package that came as base64 text, as a page or an agent sends it. Text that is not base64 is refused."""
    try:
        return base64.b64decode(str(text or ""), validate=True)
    except (binascii.Error, ValueError):
        raise Refused("not_a_package", "The file did not arrive whole, so it was not read.") from None


def read(data: bytes) -> Dict[str, Any]:
    """The documents of a package, after the container, the list of files and every hash were checked. Nothing is
    written to disk and nothing is run."""
    if len(data) > MAX_BYTES:
        raise Refused("too_large", f"The file is larger than {MAX_BYTES // (1024 * 1024)} MB. A package is a few kilobytes.")
    if not zipfile.is_zipfile(io.BytesIO(data)):
        raise Refused("not_a_package", f"This is not a challenge package. One is a zip file whose name ends in {SUFFIX}, made by `cyberstudio play pack`.")
    docs: Dict[str, Any] = {}
    raw: Dict[str, bytes] = {}
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = [i.filename for i in z.infolist()]
            extra = sorted(set(names) - set(FILES))
            if extra or len(names) != len(set(names)):
                raise Refused("unexpected_file", "The package holds a file a package never holds: " + ", ".join(n[:60] for n in extra[:4] or names[:4])
                              + ". It was not opened. A package holds five JSON documents and no code.")
            missing = [n for n in FILES if n not in names]
            if missing:
                raise Refused("missing_file", f"The package is incomplete: {', '.join(missing)} {'is' if len(missing) == 1 else 'are'} missing. Ask for the file again.")
            for info in z.infolist():
                if info.file_size > MAX_MEMBER:
                    raise Refused("too_large", f"{info.filename} is larger than a document of a package can be.")
                with z.open(info) as fh:
                    raw[info.filename] = fh.read(MAX_MEMBER + 1)
                if len(raw[info.filename]) > MAX_MEMBER:
                    raise Refused("too_large", f"{info.filename} is larger than a document of a package can be.")
    except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError) as exc:
        raise Refused("not_a_package", f"The file is damaged and cannot be read as a package: {exc}") from exc
    for n, blob in raw.items():
        try:
            docs[n] = json.loads(blob.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise Refused("not_a_package", f"{n} in the package is not JSON.") from None
        if not isinstance(docs[n], dict):
            raise Refused("not_a_package", f"{n} in the package is not a JSON object.")
    manifest = docs["manifest.json"]
    if manifest.get("schema") != SCHEMA:
        raise Refused("format", f"The package was written in a format this copy does not read ({str(manifest.get('schema'))[:60]}). This copy reads {SCHEMA}.")
    listed = {f.get("name"): f.get("sha256") for f in manifest.get("files") or [] if isinstance(f, dict)}
    changed = [n for n in FILES if n != "manifest.json" and listed.get(n) != _sha(raw[n])]
    if changed:
        raise Refused("edited", f"{', '.join(changed)} {'does' if len(changed) == 1 else 'do'} not match the hash in the manifest: the package was changed after it was packed.")
    return docs


def _step(steps: List[Dict[str, Any]], name: str, ok: Optional[bool], say: str) -> None:
    steps.append({"id": name, "ok": ok, "say": say})


def check(data: Any, rerun: bool = True, source: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Check a package on this machine. The answer has one `state`:

      reproduced    the policy was played again here, and it ends as the package says
      differs       it was played again here, and it ends differently; `reason` says which of the two it is likely to be
      not_checked   the package is whole and names this version of the level, and nothing was played (`rerun` false, or no physics here)
      refused       the file is not a package this copy can check; `reason` says why

    `steps` lists what was looked at, in order. Nothing in the package is executed."""
    steps: List[Dict[str, Any]] = []
    out: Dict[str, Any] = {"schema": CHECK_SCHEMA, "state": "refused", "ok": False, "reason": None, "say": "", "steps": steps, "simulations": 0, "evidence": EVIDENCE}

    def refuse(reason: str, say: str) -> Dict[str, Any]:
        _step(steps, reason, False, say)
        return {**out, "reason": reason, "say": say + " Nothing was run."}

    try:
        docs = read(from_base64(data) if isinstance(data, str) else data)
    except Refused as exc:
        return refuse(exc.reason, str(exc))
    manifest, claims = docs["manifest.json"], docs["manifest.json"].get("claims") or {}
    _step(steps, "files", True, "The five documents are there and each matches its hash.")
    out.update(challenge=str(manifest.get("challenge"))[:80], run=str(manifest.get("run"))[:40], made_with=manifest.get("made_with"), claimed=claims)
    doc = docs["policy.json"]
    if doc.get("form") == "python" or "source" in doc or doc.get("schema") != policies.POLICY_SCHEMA:
        return refuse("code", "The policy in the package is not a policy written as data. A package never holds code, and this copy runs none from a file it was given.")
    level_id = str(manifest.get("level"))
    if level_id not in list_levels():
        return refuse("level", f"The package is for a level named {level_id[:40]}, and this copy has: {', '.join(list_levels())}.")
    level = load_level(level_id)
    here = level.fingerprint()
    if manifest.get("level_sha256") != here:
        return refuse("version", f"The package was made with version {str(manifest.get('level_sha256'))[:challenges.VERSION_DIGITS]} of the level {level.id}. This copy has version "
                                 f"{challenges.version(level)}, so the conditions and the scores may differ and the two cannot be compared. "
                                 "Use the copy it was made with, or ask for a package made with this version.")
    _step(steps, "version", True, f"Same version of the level: {challenges.version(level)}.")
    try:
        from . import run as play_run
        at = attempts.where(level, manifest.get("challenge"))
        policy = play_run.normalize(level, doc)
        circle = explaining.circle_of(level, claims.get("circle_mm"))
    except PlayError as exc:
        return refuse("policy", f"The package cannot be used: {exc}")
    lim = explaining.limits(level, circle)
    want = _conditions(level, at, lim["circle_mm"])
    got = docs["challenge.json"]
    if any(got.get(k) != want[k] for k in ("id", "condition", "success", "circle_mm", "official_mm", "level_sha256")) or policies.sha256(policy)[:12] != manifest.get("run"):
        return refuse("conditions", "The conditions in the package are not those of this cell of the level, or the policy is not the one the manifest names. The package was put together by hand.")
    _step(steps, "conditions", True, f"The conditions are those of {at['id']}: fingertip friction {at['pad_friction']:g}, start {at['start'] + 1}, the checks of the level, a {lim['circle_mm']:g} mm circle.")
    _step(steps, "policy", True, f"The policy is data ({policy['kind']}). It is read, not executed.")
    out.update(challenge=at["ref"], run=policies.sha256(policy)[:12], circle_mm=lim["circle_mm"])
    claimed_ok = bool((claims.get("verdict") or {}).get("ok"))
    ready, missing = physics_ready()
    if not rerun or not ready:
        why = "Nothing was played yet." if not rerun else missing
        _step(steps, "rerun", None, why)
        return {**out, "state": "not_checked", "ok": None, "reason": "not_asked" if not rerun else "physics_missing",
                "say": f"The package is whole and says the piece {'ends inside' if claimed_ok else 'does not end inside'} the {lim['circle_mm']:g} mm circle. "
                       f"That was not checked here. {why}"}
    try:
        scored = attempts.scored(level, policy, source=source, challenge=at["id"])
    except (PlayError, ImportError) as exc:
        # The simulator here did not get through the level. That says nothing about the package, so it is not a verdict.
        told = software.not_played(exc, (manifest.get("made_with") or {}).get("mujoco"))
        _step(steps, "rerun", None, told["say"])
        return {**out, "state": "not_checked", "ok": None, "reason": told["reason"],
                "say": f"The package is whole and says the piece {'ends inside' if claimed_ok else 'does not end inside'} the {lim['circle_mm']:g} mm circle. "
                       f"That could not be checked here. {told['say']}"}
    cell = attempts.cell_of(scored["score"], at)
    verdict = challenges.judge(cell, level.doc["score"]["checks"], lim["circle_mm"])
    stated = claims.get("cell") or {}
    diff = [{"field": k, "package": stated.get(k), "here": cell[k]} for k in MEASURED if stated.get(k) != cell[k]]
    same_grid = claims.get("grid") == scored["score"]["grid"]
    same_verdict = (claims.get("verdict") or {}) == verdict
    made, mine = manifest.get("made_with") or {}, {**play_run.made_with(), "cyberstudio": __version__}
    other = sorted(k for k in ("mujoco", "numpy", "python", "platform", "cyberstudio") if made.get(k) != mine[k])
    tail = f"?c={at['ref']}&run={scored['run']}" + (f"&circle={lim['circle_mm']:g}" if lim["circle_mm"] != lim["official_mm"] else "")
    out.update(simulations=scored["score"]["rollouts"], here={"verdict": verdict, "cell": cell, "points": scored["score"]["points"], "of": scored["score"]["of"]},
               differences=diff, same_grid=same_grid, same_verdict=same_verdict, checked_with=mine, software_differs=other,
               attempt=scored["attempt"]["id"], watch=f"/try{tail}", certificate=scored["file"])
    word = lambda ok: "ends inside" if ok else "does not end inside"
    if same_verdict and same_grid:
        close = "with the same numbers" if not diff else "with numbers that differ in " + ", ".join(d["field"] for d in diff)
        say = (f"Reproduced: played again here, the piece {word(verdict['ok'])} the {lim['circle_mm']:g} mm circle, as the package says, {close}. "
               f"Grid {scored['score']['points']} of {scored['score']['of']}, as stated. "
               + ("A run that fails is a result too: it fails here the same way." if not verdict["ok"] else ""))
        _step(steps, "rerun", True, say)
        return {**out, "state": "reproduced", "ok": True, "reason": None, "say": say.strip()}
    reason = "software" if other else "not_reproduced"
    what = (f"the package says the piece {word(claimed_ok)} the circle and here it {word(verdict['ok'])} it" if not same_verdict
            else f"the cell ends the same way, and the grid differs ({claims.get('points')} stated, {scored['score']['points']} here)")
    why = (f"It was made with other software than this machine has ({', '.join(f'{k} {made.get(k)} there, {mine[k]} here' for k in other)}), and contacts can resolve differently. "
           "That is a difference between machines, not a finding about the hand."
           + (f" To compare like with like, install the release it was made with: `{software.pin(str(made['mujoco']))}`." if "mujoco" in other and made.get("mujoco") else "") if other
           else "The software is the same on both sides, so the numbers in the package were not made by this policy under these conditions.")
    say = f"Not reproduced: {what}. {why}"
    _step(steps, "rerun", False, say)
    return {**out, "state": "differs", "ok": False, "reason": reason, "say": say}
