"""Pin the measured targets and static model before any proposed controller runs."""

import argparse
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from . import cyberhand as native
from .common import read, require, save, sha
from .paths import INPUTS as WORK
from .paths import module_hashes as code
from .reference import make_reference
from .scene import estimate, read_window, scene
from .source import inputs
from .stack import expand


def arrays(path):
    with np.load(path, allow_pickle=False) as z:
        return dict(z)


def write_arrays(path, values):
    require(all(not np.asarray(v).dtype.hasobject for v in values.values()), str(path))
    with path.open("xb") as f:
        np.savez_compressed(f, **values)


def hashes(folder):
    return {
        p.relative_to(folder).as_posix(): sha(p)
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    }


def guard(allowed):
    """Reject Python-side reads from earlier runs, even when imported indirectly."""
    workspace = WORK.resolve()
    evaluations = (WORK / "evaluation").resolve()
    sources = tuple(d.resolve() for d in allowed)

    def watch(event, args):
        if event == "open" and isinstance(args[0], (bytes, str)):
            file = args[0]
            p = Path(file.decode() if isinstance(file, bytes) else file).resolve()
            if p.is_relative_to(evaluations) or (
                p.is_relative_to(workspace)
                and not any(p == d or p.is_relative_to(d) for d in sources)
            ):
                raise PermissionError(str(p))

    sys.addaudithook(watch)


def prepare(job):
    raw, output, row = job
    folder = output / row["track"]
    folder.mkdir()
    names, c = read_window(raw, row)
    target, contact, fits = estimate(c)
    target, fits = expand(names, c, target, contact, fits)
    unconstrained = target.copy()
    m = scene(folder, names, c, target, fits)
    ref = make_reference(m, c, (True, True))
    ref["glove_on"] = contact["on"]
    contact.update(changes=c["changes"], sustained=c["sustained"])
    write_arrays(folder / "reference.npz", ref)
    write_arrays(folder / "sensor.npz", contact)
    write_arrays(
        folder / "observed.npz",
        {
            k: c[k]
            for k in (
                "n",
                "dt",
                "cam",
                "source_frame",
                "timestamps_ns",
                "first",
                "glove",
                "extent",
                "center",
                "edges",
                "verbs",
                "hand21_world_m",
            )
        }
        | {
            key: c[key]
            for key in ("source_edges", "payloads", "rim", "handle")
            if key in c
        }
        | {
            "target": target,
            "unconstrained": unconstrained,
            "timeline": np.array(
                [[f.get("first", -1), f.get("last", -1)] for f in fits]
            ),
            "rest": np.array(
                [
                    [f.get("restingAtStart", False), f.get("placementEvidence", False)]
                    for f in fits
                ]
            ),
        },
    )
    info = dict(names=names, frames=c["n"], fits=fits, handModel=native.MODEL)
    if c["motion_reference"] == "fused":
        info["motionReference"] = "fused"
    if "phases" in c:
        info["stackRegistration"] = dict(
            schema="christmas_four_body_stack_v1",
            phases=c["phases"],
            bodyMassKg=[float(m.body_subtreemass[m.body(name).id]) for name in names],
            gravityMps2=m.opt.gravity.tolist(),
        )
    save(folder / "scene.json", info)
    print("SCENE", row["track"], c["n"], flush=True)
    return hashes(folder)


def freeze(raw, dest, jobs):
    out = dest.resolve()
    out.mkdir()
    raw = raw.resolve()
    ledger = read(raw / "inputs.json")
    ready = read(raw / "ready.json")
    require(
        ready["inputs"] == sha(raw / "inputs.json")
        and ready["body"] == hashes(raw / "footing"),
        "Source changed",
    )
    require(ledger.get("handModel") == native.MODEL, "Expected Apollo CyberHand inputs")
    require(
        inputs(ledger.get("motionReference", "optical")) == ledger["inputs"],
        "Input hashes changed",
    )
    modules = code()
    require(
        modules == ledger["code"],
        "Different source code",
    )
    clips = ledger["clips"]
    # The only project data admitted after this point are the new raw export,
    # the source measurements, and native static asset files.
    guard([raw, out] + [WORK / k for k in ledger["inputs"]])
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        frozen = list(pool.map(prepare, ((raw, out, r) for r in clips)))
    require(modules == code(), "Code changed during preparation")
    # Share identical mesh bytes only inside the new snapshot before sealing.
    # Distinct source recordings, controllers and previous releases are never linked.
    meshes = {}
    for row, files in zip(clips, frozen, strict=True):
        folder = out / row["track"]
        for item, digest in files.items():
            if not item.startswith("meshes/"):
                continue
            path = folder / item
            other = meshes.setdefault(digest, path)
            if other != path:
                same = path.with_suffix(path.suffix + ".link")
                os.link(other, same)
                same.replace(path)
        require(files == hashes(folder), "Changed scene asset")
    save(
        out / "ready.json",
        dict(
            raw=sha(raw / "ready.json"),
            code=modules,
            windows=dict(zip([r["track"] for r in clips], frozen, strict=True)),
        ),
    )
    print("FROZEN", len(frozen), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raw", type=Path)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--jobs", type=int, default=3)
    a = parser.parse_args()
    freeze(a.raw, a.dest, a.jobs)
