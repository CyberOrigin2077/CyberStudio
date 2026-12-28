"""Rebuild observations, plan once, run MuJoCo and replay the sealed controls."""

import argparse
import os
import subprocess
import sys
from pathlib import Path

from .prepare import STAGES, prepare


def options(argv=None):
    parser = argparse.ArgumentParser(
        prog="python -m oneshot_retarget", description=__doc__
    )
    subs = parser.add_subparsers(dest="command", required=True)
    prep = subs.add_parser(
        "prepare", help="derive measurements from external source files"
    )
    run = subs.add_parser(
        "run", help="fit hands, register objects, plan, execute and verify"
    )
    verify = subs.add_parser(
        "verify", help="independently re-integrate a sealed experiment"
    )
    review = subs.add_parser(
        "review", help="export a local replay from a sealed experiment"
    )
    serve = subs.add_parser("serve", help="view the exported replay on localhost")
    for cmd in (prep, run, verify, review, serve):
        cmd.add_argument(
            "--inputs", required=True, type=Path, help="external F501 input root"
        )
    for cmd in (prep, run):
        cmd.add_argument(
            "--motion-reference",
            choices=("optical", "fused"),
            default="optical",
            help="Use the capture-side SMPL-X body and hands (fused) or the original optical hand inputs (default)",
        )
    prep.add_argument(
        "--only",
        nargs="+",
        choices=STAGES,
        help="build only these new archives (existing media is reused by default)",
    )
    for cmd in (run, verify, review):
        cmd.add_argument(
            "--jobs", type=int, default=4, help="number of worker processes"
        )
        cmd.add_argument(
            "--output",
            required=True,
            type=Path,
            help="new directory" if cmd != verify else "new JSON report file",
        )
    for cmd in (verify, review):
        cmd.add_argument(
            "--experiment",
            type=Path,
            required=True,
            help="existing experiment directory",
        )
    for cmd in (serve, run):
        cmd.add_argument("--port", type=int, default=8046)
    run.add_argument(
        "--with-review", action="store_true", help="export the replay in OUTPUT/review"
    )
    run.add_argument(
        "--preview", action="store_true", help="also export and serve until interrupted"
    )
    review.add_argument(
        "--repeat", type=Path, help="second independent, identical experiment"
    )
    serve.add_argument(
        "--review", type=Path, required=True, help="existing review directory"
    )
    opt = parser.parse_args(argv)
    if getattr(opt, "jobs", 1) < 1:
        parser.error("--jobs must be positive")
    if not 1 <= getattr(opt, "port", 1) <= 65535:
        parser.error("invalid TCP port")
    if not opt.inputs.is_dir():
        parser.error("missing input directory")
    opt.inputs = opt.inputs.resolve()
    if hasattr(opt, "output"):
        if opt.output.exists() or opt.output.is_symlink():
            parser.error("output already exists")
        opt.output = opt.output.resolve()
        if opt.output.is_relative_to(opt.inputs):
            parser.error("keep new results outside the input root")
    return opt


def execute(opt):
    """Each stage has a fresh interpreter, its own directory scope and a receipt."""
    from .common import read, require, save, sha

    # Check that the operator supplied the scoring protocol before a long run.
    # Its contents are first read by the verifier after execution has finished.
    from .paths import PACKAGE, checked, module_hashes

    checked("evaluation/f501_observed_evaluation.json")
    if opt.motion_reference == "fused":
        checked("evaluation/f501_fused_reference.json")
    else:
        checked("evaluation/f501_cyberhand_reference.json")
    folder = opt.output / "experiment"
    opt.output.mkdir(parents=True, exist_ok=False)
    folder.mkdir()
    steps = [
        ("source", ["raw", "--motion-reference", opt.motion_reference]),
        ("freeze", ["raw", "scenes"]),
        ("rounds", ["raw", "scenes", "run"]),
        ("verify", ["scenes", "run", "report.json"]),
    ]
    code = module_hashes()
    save(folder / "start.json", dict(steps=steps, jobs=opt.jobs, code=code))
    for name, args in steps:
        require(module_hashes() == code, "Source changed during run")
        print(f"Starting {name}", flush=True)
        cmd = [
            sys.executable,
            "-B",
            "-u",
            "-m",
            f"{__package__}.{name}",
            *args,
            "--jobs",
            str(opt.jobs),
        ]
        subprocess.run(
            cmd,
            cwd=folder,
            env=dict(os.environ, PYTHONPATH=str(PACKAGE.parent), PYTHONSAFEPATH="1"),
            check=True,
        )
    report = read(folder / "report.json")
    require(
        report.get("motionReference", "optical") == opt.motion_reference,
        "Verification used a different motion reference",
    )
    counts = report["counts"]
    require(
        code == module_hashes() == report["code"], "Source changed during verification"
    )
    require(counts["n"] == len(report["rows"]) == 22, "Incomplete experiment")
    files = {
        name: sha(folder / name)
        for name in (
            "start.json",
            "raw/ready.json",
            "scenes/ready.json",
            "run/ready.json",
            "report.json",
        )
    }
    save(folder / "ready.json", dict(files=files, counts=counts))
    print(
        f"Motion and common physics {counts['handAndCommon']}/{counts['n']}. "
        f"Including mechanisms {counts['joint']}/{counts['n']}. "
        f"Relative pressure MAE {counts['mae']:.4f}."
    )
    print("Report", folder / "report.json", flush=True)
    return folder


def export(experiment, out, jobs, repeat=None):
    from .view import export as write_review

    write_review(experiment, out, jobs, repeat=repeat)
    print("Replay", out / "ready.json", flush=True)


def main(argv=None):
    opt = options(argv)
    os.environ.update(
        ONESHOT_INPUTS=str(opt.inputs),
        OPENBLAS_NUM_THREADS="1",
        OMP_NUM_THREADS="1",
        MKL_NUM_THREADS="1",
    )
    if opt.command == "prepare":
        prepare(opt.only, motion_reference=opt.motion_reference)
    elif opt.command == "run":
        experiment = execute(opt)
        if opt.with_review or opt.preview:
            export(experiment, opt.output / "review", opt.jobs)
        if opt.preview:
            from .server import serve

            serve(opt.output / "review", opt.port)
    elif opt.command == "verify":
        from . import verify
        from .common import read, require
        from .view import cohort

        original = cohort(opt.experiment)
        verify.main(
            opt.experiment / "scenes", opt.experiment / "run", opt.output, opt.jobs
        )
        replay = read(opt.output)
        require(
            replay.get("motionReference", "optical")
            == original.get("motionReference", "optical")
            and replay.get("version") == original.get("version"),
            "Independent report uses a different motion reference",
        )
        for key in (
            "run",
            "benchmarkSha256",
            "handReferenceSha256",
            "counts",
            "rows",
            "switchClock",
        ):
            require(
                replay[key] == original[key], f"Independent report differs in {key}"
            )
        print("Independent replay agrees with the sealed report", flush=True)
    elif opt.command == "review":
        export(opt.experiment, opt.output, opt.jobs, opt.repeat)
    else:
        from .server import serve

        serve(opt.review, opt.port)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
