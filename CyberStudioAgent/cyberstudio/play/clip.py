"""
A short video of one rollout, as a file an agent can send to the person it works for.

With a policy the picture has two halves: on the left the recorded grasp with nothing added, on the right the same
start, the same fingertip friction and the same piece with the policy. Each half is one rollout of `sim.py`, the
code that scores, drawn by MuJoCo's own renderer. The verdict on screen is the one `run.judge` gives that rollout.
Nothing here decides a score, so this file is not part of the fingerprint of a level.

Needs numpy and mujoco, and an OpenGL context that opens without a window. ffmpeg writes the video when it is
installed. Without it the clip is an animated PNG, which needs nothing.
"""

import importlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

import mujoco as mj
import numpy as np

from ..paths import HOME
from . import policy as policies
from . import run, sim
from .level import EVIDENCE, Level, PlayError

PANEL = 540                         # pixels: one rollout is drawn in a square of this size
EVERY = 2                           # control steps per frame: 20 ms steps give 25 frames a second, so a clip runs in real time
LEAD, HOLD = 0.4, 1.6               # seconds on the first frame, and on the last one with the verdict
FORMATS = ("mp4", "gif", "apng")
KEEP = {"mp4": (1, 1), "gif": (2, 3), "apng": (1, 2)}      # the part of the drawn size a format keeps: the two without video compression are made smaller
CAMERA = (155.0, -20.0)             # azimuth and elevation in degrees: from the side the fingers close on
INK, DIM, GREEN, AMBER, RED, DARK = (0.953, 0.949, 0.925), (0.56, 0.61, 0.58), (0.216, 0.839, 0.478), (0.94, 0.765, 0.353), (1.0, 0.45, 0.38), (0.024, 0.047, 0.039)
# What to do when no OpenGL context opens, off a Mac and on one. On a Mac the system always has OpenGL, so a refusal comes from where the command runs.
NO_CONTEXT = ("On Linux without a screen install EGL or OSMesa, for example `apt install libegl1 libosmesa6`.",
              "On a Mac that is what a sandbox does when it keeps a command away from the display, as the command sandbox of a coding agent does. "
              "Run this one command outside the sandbox, or ask the `cyberstudio` MCP server for the clip with `record_physics_clip`: a server your client started runs outside it.")


def clips_dir(level_id: str) -> Path:
    return HOME / "play" / level_id / "clips"


# -- the scene: the model of the level with lights, a ground to cast shadows on and the piece of the recording --------
def _dressed(level: Level, width: int, height: int) -> str:
    """The model of the level as a picture: the same bodies and joints, so a state of the simulation fits it."""
    root = ET.fromstring(level.model_xml())
    section = lambda tag: root.find(tag) if root.find(tag) is not None else ET.SubElement(root, tag)
    visual, asset, world = section("visual"), section("asset"), root.find("worldbody")
    ET.SubElement(visual, "global", offwidth=str(width), offheight=str(height))
    ET.SubElement(visual, "quality", shadowsize="4096", offsamples="8")
    ET.SubElement(visual, "headlight", ambient="0.42 0.44 0.43", diffuse="0.26 0.26 0.26", specular="0 0 0")
    ET.SubElement(visual, "map", znear="0.02")
    ET.SubElement(visual, "rgba", haze="0.03 0.06 0.05 1")
    ET.SubElement(asset, "texture", type="skybox", builtin="gradient", rgb1="0.05 0.1 0.08", rgb2="0.012 0.024 0.02", width="64", height="384")
    ET.SubElement(asset, "texture", name="clip_grid", type="2d", builtin="checker", rgb1="0.1 0.155 0.135", rgb2="0.1 0.155 0.135",
                  mark="edge", markrgb="0.22 0.34 0.29", width="256", height="256")
    ET.SubElement(asset, "material", name="clip_table", texture="clip_grid", texuniform="true", texrepeat="25 25", reflectance="0.05")
    piece, top = None, [0.0, 0.0, 0.0]
    for g in root.iter("geom"):
        if g.get("name") == "table":
            # The table is drawn as a floor without an edge at the height of its top, so no horizon cuts the picture.
            top = [float(v) for v in g.get("pos").split()]
            top[2] += float(g.get("size").split()[2])
            g.set("rgba", "0 0 0 0")
            ET.SubElement(world, "geom", name="clip_floor", type="plane", size="0 0 1", pos=" ".join(f"{v:.6g}" for v in top),
                          material="clip_table", contype="0", conaffinity="0")
            # Shadows and clipping planes are sized by the extent of the model, which is far from its origin.
            ET.SubElement(root, "statistic", center=" ".join(f"{v:.6g}" for v in top), extent="0.5")
        elif g.get("name") == "object":
            piece = g
            g.set("rgba", "0.98 0.45 0.38 1")
        elif "forearm" in (g.get("name") or ""):
            g.set("rgba", "0.5 0.56 0.6 0.22")      # the arm is there, and the picture is about the fingers
        else:
            light = float((g.get("rgba") or "1").split()[0]) > 0.8      # the model has two greys: keep them apart
            g.set("rgba", "0.87 0.9 0.94 1" if light else "0.56 0.62 0.7 1")
    # Where the recording has the piece, a little larger than the piece so that the two do not flicker when they agree.
    shape = {k: v for k, v in piece.attrib.items() if k in ("type", "mesh", "size", "fromto")}
    if "mesh" in shape:
        source = next(m for m in asset.iter("mesh") if m.get("name") == shape["mesh"])
        ET.SubElement(asset, "mesh", {**source.attrib, "name": "clip_ghost", "scale": "1.04 1.04 1.04"})
        shape["mesh"] = "clip_ghost"
    ghost = ET.SubElement(world, "body", name="clip_ghost", mocap="true")
    ET.SubElement(ghost, "geom", {**shape, "contype": "0", "conaffinity": "0", "rgba": "0.216 0.839 0.478 0.24"})
    ET.SubElement(world, "light", name="clip_key", directional="true", castshadow="true", pos=f"{top[0] - 0.12:.6g} {top[1] + 0.17:.6g} {top[2] + 0.5:.6g}",
                  dir="0.25 -0.35 -1", diffuse="0.8 0.8 0.76", specular="0.25 0.25 0.25")
    return ET.tostring(root, encoding="unicode")


def _open_gl(width: int, height: int):
    """An OpenGL context without a window: the one MuJoCo picks for this machine, then the two that need no screen."""
    tried = []
    for name in ("", "egl", "osmesa"):
        kept = os.environ.get("PYOPENGL_PLATFORM")
        try:
            maker = getattr(mj, "GLContext") if not name else importlib.import_module(f"mujoco.{name}").GLContext
            gl = maker(width, height)
            gl.make_current()
            return gl
        except Exception as exc:               # each backend fails in its own way when its library is missing
            tried.append(f"{name or 'default'}: {type(exc).__name__}: {str(exc)[:120]}")
            # a backend that failed leaves its name here, and the next one refuses to load over it
            os.environ.pop("PYOPENGL_PLATFORM", None) if kept is None else os.environ.update(PYOPENGL_PLATFORM=kept)
    raise PlayError("A clip is drawn with OpenGL, and no context could be opened here (" + "; ".join(tried) + "). " + NO_CONTEXT[sys.platform == "darwin"] + " The score does not need this.")


class _Painter:
    def __init__(self, level: Level, env: Any, panels: int) -> None:
        self.env, self.panels = env, panels
        self.width, self.height = PANEL * panels, PANEL
        self.gl = _open_gl(self.width, self.height)
        self.model = mj.MjModel.from_xml_string(_dressed(level, self.width, self.height))
        self.data = mj.MjData(self.model)
        self.con = mj.MjrContext(self.model, mj.mjtFontScale.mjFONTSCALE_150)
        mj.mjr_setBuffer(mj.mjtFramebuffer.mjFB_OFFSCREEN, self.con)
        self.scene, self.option, self.camera = mj.MjvScene(self.model, 400), mj.MjvOption(), mj.MjvCamera()
        self.ghost = self.model.body_mocapid[self.model.body("clip_ghost").id]
        self.camera.azimuth, self.camera.elevation = CAMERA
        self.rgb = np.zeros((self.height, self.width, 3), np.uint8)

    def frame(self, rollouts: List[np.ndarray]) -> None:
        """Point the camera once, so that the fingers and the piece stay in the picture through every rollout shown."""
        m, d = self.model, self.data
        solid = [g for g in range(m.ngeom) if m.geom_rgba[g, 3] > 0.5 and m.geom_type[g] != mj.mjtGeom.mjGEOM_PLANE]     # not the arm, the floor or the ghost
        path, seen = self.env.obj_ref[:, :3], []
        for states in rollouts:
            for k in range(0, len(states), 8):
                d.qpos[:] = states[k]
                mj.mj_kinematics(m, d)
                seen.append(d.geom_xpos[solid].copy())
        # A piece that is thrown off the table must not shrink the rest of the picture to a dot.
        points = np.clip(np.concatenate(seen + [path]), path.min(0) - 0.15, path.max(0) + 0.15)
        lo, hi = points.min(0), points.max(0)
        self.camera.lookat[:] = 0.5 * (lo + hi)
        self.camera.distance = 0.85 * (0.5 * float(np.linalg.norm(hi - lo)) + 0.03) / np.sin(np.radians(0.5 * float(m.vis.global_.fovy)))

    def close(self) -> None:
        self.con.free()
        self.gl.free()

    def _width(self, text: str, big: bool) -> int:
        table = self.con.charWidthBig if big else self.con.charWidth
        return int(sum(table[min(ord(ch), 126)] for ch in text))

    def _chip(self, left: int, bottom: int, text: str, ink, fill=DARK, alpha: float = 0.78, big: bool = False, pad: int = 9) -> int:
        """A label with its lower left corner at (left, bottom). Returns the x just right of it."""
        high = int(self.con.charHeightBig if big else self.con.charHeight) + (12 if big else 8)
        wide = self._width(text, big) + 2 * pad
        mj.mjr_label(mj.MjrRect(left, bottom, wide, high), mj.mjtFont.mjFONT_BIG if big else mj.mjtFont.mjFONT_NORMAL, text,
                     fill[0], fill[1], fill[2], alpha, ink[0], ink[1], ink[2], self.con)
        return left + wide

    def draw(self, i: int, qpos: np.ndarray, ghost: np.ndarray, title: str, foot: str, phase: str, verdict: Optional[Tuple[str, bool]], what_if: bool = False) -> None:
        d, x0 = self.data, i * PANEL
        d.qpos[:] = qpos
        d.mocap_pos[self.ghost], d.mocap_quat[self.ghost] = ghost[:3], ghost[3:]
        mj.mj_forward(self.model, d)
        view = mj.MjrRect(x0, 0, PANEL, PANEL)
        mj.mjv_updateScene(self.model, d, self.option, None, self.camera, mj.mjtCatBit.mjCAT_ALL, self.scene)
        mj.mjr_render(view, self.scene, self.con)
        top = PANEL - 14 - int(self.con.charHeight) - 8
        x = self._chip(x0 + 14, top, "SIMULATION", AMBER)
        self._chip(x + 6, top, title, INK)
        if what_if:
            self._chip(x0 + 14, top - int(self.con.charHeight) - 14, "WHAT-IF, NOT A SCORE", AMBER)
        self._chip(x0 + 14, 14, foot, DIM, alpha=0.6)
        if phase:
            self._chip(x0 + PANEL - 14 - self._width(phase, False) - 18, 14, phase, INK, alpha=0.6)
        if verdict:
            text, ok = verdict
            x = self._chip(x0 + 14, 52, "PASS" if ok else "FAIL", DARK if ok else INK, fill=GREEN if ok else (0.62, 0.17, 0.13), alpha=0.94, big=True, pad=14)
            self._chip(x + 8, 52 + (int(self.con.charHeightBig) - int(self.con.charHeight)) // 2 + 2, text, INK)

    def read(self) -> np.ndarray:
        mj.mjr_readPixels(self.rgb, None, mj.MjrRect(0, 0, self.width, self.height), self.con)
        out = self.rgb[::-1].copy()
        for i in range(1, self.panels):
            out[:, i * PANEL - 1:i * PANEL + 1] = (30, 46, 40)
        return out


# -- one rollout, kept as the state at every control step -------------------------------------------------------------
def _states(level: Level, factory: Optional[Callable[[], Callable[[Any], Any]]], scenario: Any) -> Tuple[Dict[str, Any], np.ndarray]:
    """What `sim.rollout` reports for one rollout, and the joint positions before every step and after the last."""
    env = run._env(level)
    inner = factory() if factory is not None else None
    zero, seen = np.zeros(len(env.joint_names)), []

    def watched(observation):
        seen.append(env.data.qpos.copy())
        return inner(observation) if inner else zero       # a residual of zero is the reference as it is

    with run._LOCK:
        raw = sim.rollout(env, watched, scenario)
        seen.append(env.data.qpos.copy())
    return raw, np.stack(seen)


def _words(cell: Dict[str, Any], checks: Dict[str, Any]) -> Tuple[str, str]:
    """The verdict of one rollout: as it stands on the picture, and as part of a sentence."""
    carried, placed = checks["carried"], checks["placed"]
    if cell["ok"]:
        return "CARRIED AND SET DOWN", "is lifted, carried and set down"
    if not cell["lifted"]:
        return "NOT LIFTED", "is not lifted"
    if not cell["carried"]:
        if cell["error_max_mm"] <= carried["error_max_m"] * 1000:
            return "TURNED IN THE FINGERS", f"is lifted and stays with the hand, but turns {cell['turn_max_deg']:.0f} degrees in the fingers (the limit is {carried['turn_max_deg']:.0f})"
        return "NOT CARRIED", "is lifted but does not stay with the hand"
    # A piece can end in place and still fail the last check: it has to lie still as well.
    if cell["final_xy_mm"] <= placed["final_xy_max_m"] * 1000 and cell["final_speed_mm_s"] > placed["final_speed_max_m_s"] * 1000:
        return "NOT AT REST AT THE END", f"is carried and ends in place, but still moves at {cell['final_speed_mm_s']:.0f} mm/s (the limit is {placed['final_speed_max_m_s'] * 1000:.0f} mm/s)"
    return "NOT SET DOWN IN PLACE", "is carried but not set down in place"


def _phase(level: Level, k: int) -> str:
    t = level.doc["timeline"]
    return "reach" if k < t["first_touch_step"] else "grasp" if k < t["unpin_step"] else "carry" if k < t["release_step"] else "let go" if k < t["reference_steps"] else "hold"


def pick_cell(level: Level, grid: Optional[List[List[int]]], pad_friction: Optional[float], start: Optional[int]) -> Tuple[float, int]:
    """The rollout worth showing among those the caller leaves open: the most slippery one the policy holds and the
    reference does not, then the most slippery one the policy holds, then the grippiest friction of the level."""
    spec = level.doc["score"]
    ladder, base = [float(f) for f in spec["pad_friction"]], level.doc["baseline"]["grid"]
    rows = list(range(len(ladder)))[::-1] if pad_friction is None else [ladder.index(float(pad_friction))] if float(pad_friction) in ladder else []
    cols = list(range(len(spec["starts_mm"]))) if start is None else [int(start)]
    for gained in (True, False):
        for r in rows:
            for c in cols:
                if grid and 0 <= c < len(grid[r]) and grid[r][c] and not (gained and base[r][c]):
                    return ladder[r], c
    return (ladder[0] if pad_friction is None else float(pad_friction)), cols[0]


# -- writing the file -------------------------------------------------------------------------------------------------
def _kept(size: Tuple[int, int], fmt: str) -> Tuple[int, int]:
    return size[0] * KEEP[fmt][0] // KEEP[fmt][1], size[1] * KEEP[fmt][0] // KEEP[fmt][1]


def _write_ffmpeg(path: Path, frames: Iterator[np.ndarray], size: Tuple[int, int], fps: int, fmt: str) -> None:
    how = (["-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "21", "-movflags", "+faststart"] if fmt == "mp4" else
           ["-filter_complex", f"[0:v]fps=12.5,scale={_kept(size, fmt)[0]}:{_kept(size, fmt)[1]}:flags=lanczos,split[a][b];[a]palettegen=stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=4"])
    proc = subprocess.Popen([shutil.which("ffmpeg"), "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{size[0]}x{size[1]}",
                             "-r", str(fps), "-i", "-", *how, str(path)], stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        try:
            for frame in frames:
                proc.stdin.write(frame.tobytes())
            proc.stdin.close()
        except BrokenPipeError:
            pass
        problem = proc.stderr.read().decode("utf-8", "replace").strip()
        if proc.wait() != 0:
            raise PlayError(f"ffmpeg could not write the clip: {problem[-300:]}")
    except BaseException:
        proc.kill()
        proc.wait()
        path.unlink(missing_ok=True)            # half a video is worse than none: nobody should send it
        raise
    finally:
        proc.stderr.close()


def _chunk(tag: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)


def _packed(frame: np.ndarray) -> bytes:
    height, width = frame.shape[:2]
    return zlib.compress(np.concatenate([np.zeros((height, 1), np.uint8), frame.reshape(height, width * 3)], axis=1).tobytes(), 6)


def _png_head(width: int, height: int) -> bytes:
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))


def _write_png(path: Path, frame: np.ndarray) -> None:
    path.write_bytes(_png_head(frame.shape[1], frame.shape[0]) + _chunk(b"IDAT", _packed(frame)) + _chunk(b"IEND", b""))


def _write_apng(path: Path, frames: Iterator[np.ndarray], size: Tuple[int, int], fps: int) -> None:
    """An animated PNG, written with the standard library alone. Every second frame at half the size: PNG stores
    every frame whole, and a chat does not take a file of many megabytes."""
    width, height = _kept(size, "apng")
    parts, sequence, count = [], 0, 0
    for i, frame in enumerate(frames):
        if i % 2:
            continue
        frame = frame[:height * 2, :width * 2].reshape(height, 2, width, 2, 3).mean((1, 3)).astype(np.uint8)
        parts.append(_chunk(b"fcTL", struct.pack(">IIIIIHHBB", sequence, width, height, 0, 0, 2, fps, 0, 0)))
        sequence += 1
        if count:
            parts.append(_chunk(b"fdAT", struct.pack(">I", sequence) + _packed(frame)))
            sequence += 1
        else:
            parts.append(_chunk(b"IDAT", _packed(frame)))
        count += 1
    path.write_bytes(_png_head(width, height) + _chunk(b"acTL", struct.pack(">II", count, 0)) + b"".join(parts) + _chunk(b"IEND", b""))


def known_grid(level: Level, doc: Dict[str, Any]) -> Optional[List[List[int]]]:
    """The grid of a policy that was already scored on this machine and on this version of the level, from its
    certificate. Saves scoring it again just to choose which rollout to show."""
    try:
        cert = json.loads((run.runs_dir(level.id) / f"{policies.sha256(doc)[:12]}.json").read_text(encoding="utf-8"))
        if cert["level_sha256"] == level.fingerprint() and cert["policy"]["sha256"] == policies.sha256(doc):
            return [[int(bool(ok)) for ok in row] for row in cert["score"]["grid"]]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


# -- the clip ---------------------------------------------------------------------------------------------------------
def record(level: Level, doc: Optional[Dict[str, Any]] = None, python_file: Optional[str] = None, name: str = "",
           grid: Optional[List[List[int]]] = None, pad_friction: Optional[float] = None, start: Optional[int] = None,
           mass_kg: Optional[float] = None, compare: bool = True, out: Optional[str] = None, fmt: Optional[str] = None) -> Dict[str, Any]:
    """Record one rollout of a policy and write it as a video. `doc` is a policy as data, `python_file` one as code;
    with neither the reference is recorded as it is.

    What `pad_friction` and `start` leave open is chosen from the grid of the policy, which is scored first when
    `grid` is not given and no certificate of it is kept here. `mass_kg`, or a friction the level does not score, makes the clip a what-if: something to look at, and
    not a cell of any score."""
    spec = level.doc["score"]
    if fmt not in (None, *FORMATS):
        raise PlayError(f"A clip is written as {', '.join(FORMATS)}.")
    if fmt in ("mp4", "gif") and not shutil.which("ffmpeg"):
        raise PlayError(f"Writing {fmt} needs ffmpeg on this machine. Without it ask for apng, which needs nothing.")
    _open_gl(64, 64).free()                         # asked first: scoring a grid takes seconds that are wasted when nothing can be drawn
    factory = None
    if python_file:
        factory, name = policies.load_python(python_file, level.summary()), name or Path(python_file).stem
    elif doc is not None:
        doc = run.normalize(level, doc)
        factory, name = run._factory(level, doc), name or policies.sha256(doc)[:12]
    if factory is not None and grid is None and (start is None or pad_friction is None):
        grid = (known_grid(level, doc) if doc is not None else None) or run.evaluate(level, factory)["grid"]
    pad, col = pick_cell(level, grid if factory is not None else level.doc["baseline"]["grid"], pad_friction, start)
    if not 0 <= col < len(spec["starts_mm"]):
        raise PlayError(f"The level has {len(spec['starts_mm'])} starts, counted from 0.")
    if not 0.01 <= pad <= 5.0:
        raise PlayError("The fingertip friction must be between 0.01 and 5.")
    mass0 = float(level.doc["object"]["mass_kg"])
    if mass_kg is not None and not 0.001 <= float(mass_kg) <= 2.0:
        raise PlayError("The piece must weigh between 1 g and 2 kg.")
    mass = None if mass_kg is None or abs(float(mass_kg) - mass0) < 1e-9 else float(mass_kg)
    what_if = mass is not None or pad not in [float(f) for f in spec["pad_friction"]]
    scenario = sim.Scenario(dxy=(spec["starts_mm"][col][0] / 1000.0, spec["starts_mm"][col][1] / 1000.0), pad_friction=pad, mass=mass)

    shown = []                                      # (title, the cell as the score would report it, the states)
    for title, made in ([("THE RECORDING ALONE", None)] if factory is None or compare else []) + ([("WITH THE POLICY", factory)] if factory is not None else []):
        raw, states = _states(level, made, scenario)
        shown.append((title, run._cell(raw, run.judge(raw, spec["checks"]), pad, col), states))

    env = run._env(level)
    n, fps = env.steps, round(1.0 / (EVERY * float(level.doc["control"]["step_s"])))
    foot = f"friction {pad:.2f}   start {col + 1} of {len(spec['starts_mm'])}" + (f"   piece {mass * 1000:.0f} g" if mass is not None else "")
    ghost = lambda k: np.concatenate([env.obj_ref[min(k, env.K - 1), :3] + np.r_[scenario.dxy, 0.0], env.obj_ref[min(k, env.K - 1), 3:]])

    end = []                                        # the last picture, kept as a still image next to the clip

    painter = _Painter(level, env, len(shown))      # opened before a file is begun: without a context nothing is written
    painter.frame([states for _, _, states in shown])

    def frames() -> Iterator[np.ndarray]:
        def picture(k: int, final: bool) -> np.ndarray:
            for i, (title, cell, states) in enumerate(shown):
                painter.draw(i, states[k], ghost(k), title, foot, "" if final else _phase(level, k),
                             (_words(cell, spec["checks"])[0], cell["ok"]) if final else None, what_if)
            return painter.read()
        first = picture(0, False)
        for _ in range(round(LEAD * fps)):
            yield first
        for k in range(0, n, EVERY):
            yield picture(k, False)
        end[:] = [picture(n, True)]
        for _ in range(round(HOLD * fps)):
            yield end[0]

    size = (PANEL * len(shown), PANEL)
    kind = next((known for known in FORMATS if known == fmt), None) or ("mp4" if shutil.which("ffmpeg") else "apng")
    stem = f"{re.sub(r'[^A-Za-z0-9_-]+', '-', name)[:40] or 'reference'}-f{round(pad * 100):03d}-s{col + 1}" + (f"-m{mass * 1000:.0f}g" if mass is not None else "")
    path = Path(out) if out else clips_dir(level.id) / f"{stem}.{'png' if kind == 'apng' else kind}"
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        try:
            if kind == "apng":
                _write_apng(path, frames(), size, fps)
            else:
                _write_ffmpeg(path, frames(), size, fps, kind)
        except PlayError:
            if fmt:
                raise
            kind, path = "apng", path.with_suffix(".png")       # an ffmpeg without this encoder: the clip is still written
            _write_apng(path, frames(), size, fps)
    finally:
        painter.close()
    still = path.with_name(path.stem + ".end.png")
    _write_png(still, end[0])

    cells = {("policy" if title == "WITH THE POLICY" else "reference"): cell for title, cell, _ in shown}
    where = f"fingertip friction {pad:.2f}, start {col + 1} of {len(spec['starts_mm'])}" + (f", a piece of {mass * 1000:.0f} g instead of {mass0 * 1000:.0f} g" if mass is not None else "")
    verdicts = {who: _words(cell, spec["checks"])[0] for who, cell in cells.items()}
    words = lambda who: _words(cells[who], spec["checks"])[1]
    told = [f"with the recorded grasp alone the piece {words('reference')}"] if "reference" in cells else []
    if "policy" in cells:
        told.append(f"with the policy it {words('policy')}" if told else f"with the policy the piece {words('policy')}")
    return {
        "file": str(path), "still": str(still), "format": kind, "seconds": round(LEAD + HOLD + n * float(level.doc["control"]["step_s"]), 1),
        "width": _kept(size, kind)[0], "height": _kept(size, kind)[1], "bytes": path.stat().st_size,
        "level": level.id, "rollout": where, "pad_friction": pad, "start": col, "mass_kg": mass if mass is not None else mass0, "what_if": what_if,
        "cells": cells, "verdicts": verdicts, "evidence": EVIDENCE,
        "caption": "Simulation. One rollout, " + where + ": " + "; ".join(told) + "." + (" A what-if, not a score." if what_if else ""),
        "say": ("Send the file with the caption, and keep the word simulation with it. The still is the last picture of the clip, for a chat that wants a cover image. " +
                ("This is a what-if: the level does not score this piece or this friction, so it is not part of any score."
                 if what_if else "One rollout is one cell of the grid. The score is the whole grid, from a run.")),
        "legend": "Left: the recorded grasp with nothing added. Right: the same rollout with the policy. The green shape is where the recording has the piece."
                  if len(shown) == 2 else "The green shape is where the recording has the piece.",
    }
