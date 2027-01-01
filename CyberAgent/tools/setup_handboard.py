#!/usr/bin/env python3
"""Qualify a local CyberHand-Bench worker. See CyberAgent/docs/handboard.md."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cyberstudio.hand_runner import docker, env, hb, load, require, sha, verify_release

METADATA = "661a5371ff7bef763a7a7ab16f830f0e1920506c6f6d127fef6d2ad55f3597d4"


def verify_inputs(snapshot):
    """Verify the install scripts before running any code from the snapshot."""
    root = snapshot / "evaluation"
    catalog = snapshot / "metadata/evaluation.json"
    require(sha(catalog) == METADATA, f"Expected metadata/evaluation.json from {hb.VERSION}")
    manifest = root / "SHA256SUMS"
    require(sha(manifest) == hb.MANIFEST, f"Expected evaluation/ from {hb.VERSION}")
    for line in manifest.read_text().splitlines():
        digest, name = line.split("  ", 1)
        if name.endswith((".mjb", ".npy", ".npz")):
            continue  # prepare.py extracts these and verifies them against assets.json
        f = root / name
        require(not f.is_symlink() and sha(f) == digest, f"Invalid release file: {f}")
    return load(catalog)["tasks"]


def install(cfg, wheels):
    """Use the pinned upstream installer in an offline container."""
    require(wheels.is_dir(), "Supply a directory of Linux amd64 wheels")
    cmd = ["docker"]
    if cfg.get("socket"):
        cmd += ["--host", "unix://" + cfg["socket"]]
    cmd += ["run", "--rm", "--platform", "linux/amd64", "--pull", "never",
            "--network", "none", "--user", f"{os.getuid()}:{os.getgid()}",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "-v", cfg["evaluation"] + ":/bench:rw", "-v", cfg["runtime"] + ":/runtime:rw",
            "-v", f"{wheels}:/wheels:ro", "-w", "/bench", "-e", "HOME=/tmp",
            "-e", "CYBERDEX_RUNTIME=/runtime", "-e", "PIP_NO_INDEX=1", "-e", "PIP_FIND_LINKS=/wheels",
            cfg["image"], "bash", "install.sh"]
    sp.run(cmd, check=True, env=env(cfg))
    # install.sh uses mktemp -d (0700). The isolated policy mounts just this directory.
    (Path(cfg["runtime"]) / "base").chmod(0o755)


def check_samples(root, checks, tasks):
    expected = {r["episode_id"]: r for r in map(json.loads, (root / "verification/replay.jsonl").read_text().splitlines())}
    samples = {}
    for task in hb.TASKS:
        case = tasks[task]["example"]
        reference = expected[case]
        row = load(checks / (case + ".jsonl"))
        replay = row["replay"]
        fields = ("protocol", "task_id", "episode_id", "model_sha256", "reset_sha256",
                  "applied_ctrl_sha256", "ticks", "budget", "dt_s", "mujoco", "gates")
        require(row["success"] is True and row["failed"] == [] and replay["passed"] is True
                and all(row[k] == reference[k] for k in fields)
                and replay["checks"] == reference["replay"]["checks"]
                and replay["blocks"] == reference["replay"]["blocks"],
                f"Failed reference replay: {case}")
        samples[task] = case
    return samples


def setup(args):
    home = args.home.expanduser().resolve()
    snapshot = args.snapshot.expanduser().resolve()
    root = snapshot / "evaluation"
    tasks = verify_inputs(snapshot)
    profile = home / "handbench"
    target = profile / "operator.json"
    require(args.replace or not target.exists(), f"{target} already exists. Use --replace to reconfigure.")
    cfg = {"revision": hb.VERSION, "evaluation": str(root), "validation": "local-preview",
           "store": str(profile / "runs")}
    if args.docker_config:
        cfg["docker_config"] = str(args.docker_config.expanduser().resolve())
    cli = ["docker"]
    if args.socket:
        cfg["socket"] = str(args.socket.expanduser().resolve())
        cli += ["--host", "unix://" + cfg["socket"]]
    image = json.loads(sp.check_output(cli + ["image", "inspect", args.image], env=env(cfg)))[0]
    require((image["Os"], image["Architecture"]) == ("linux", "amd64"), "Expected linux/amd64 image")
    cfg["image"] = image["Id"]
    profile.mkdir(parents=True, exist_ok=True)
    if args.runtime:
        cfg["runtime"] = str(args.runtime.expanduser().resolve())
        require((Path(cfg["runtime"]) / "python").is_file(), "Expected a preinstalled runtime")
    else:
        cfg["runtime"] = tempfile.mkdtemp(dir=profile, prefix="runtime-")
        install(cfg, args.wheels.expanduser().resolve())
    verify_release(root, "all")

    def run(command, mounts=(), role="worker"):
        sp.run(docker(cfg, role, mounts, command), env=env(cfg), stdin=sp.DEVNULL, check=True)

    run(["bash", "test.sh", "rank"])
    run(["bash", "test.sh", "host"])
    run(["python3", "-BP", "-c", "import numpy; print(numpy.__version__)"], role="policy")
    if args.checks:
        checks = args.checks.expanduser().resolve()
    else:
        dataset = (args.dataset or snapshot).expanduser().resolve()
        for spec in tasks.values():
            require((dataset / spec["parquet"]).is_file(), f"Missing {spec['parquet']} under {dataset}")
        out = Path(tempfile.mkdtemp(dir=profile, prefix="validation-"))
        run(["bash", "test.sh", "qualify", "/dataset", "/out/checks"],
            [(dataset, "/dataset:ro"), (out, "/out:rw")])
        checks = out / "checks"
    cfg.update(verified_samples=check_samples(root, checks, tasks), checks=str(checks),
               checked=True, a4_math=True, reused_checks=bool(args.checks))
    Path(cfg["store"]).mkdir(mode=0o700, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=profile, delete=False, encoding="utf8") as temp:
        json.dump(cfg, temp, indent=2)
        temp.write("\n")
    os.replace(temp.name, target)
    print(f"Local known-layout profile: {target}")
    print("Validated five saved replays." if args.checks else "Replayed five reference layouts.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path, help=f"Local snapshot of 4agi/CyberHand-Bench at {hb.VERSION}")
    parser.add_argument("--home", type=Path, default=hb.HOME, help="Same CYBERSTUDIO_HOME as the web server")
    parser.add_argument("--image", default="cyberdex-worker:1.0.0", help="An existing local linux/amd64 image")
    parser.add_argument("--socket", type=Path, help="Local Docker Unix socket for a non-default engine")
    parser.add_argument("--docker-config", type=Path, help="Docker client configuration directory")
    parser.add_argument("--dataset", type=Path, help="Directory containing data/A1/ through data/A5/")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--wheels", type=Path, help="Install from a local directory of CPython 3.11 Linux wheels")
    source.add_argument("--runtime", type=Path, help="Reuse an installed /runtime directory")
    parser.add_argument("--checks", type=Path, help="Validate trusted replay files from the same worker instead of replaying")
    parser.add_argument("--replace", action="store_true", help="Replace the operator profile only after successful checks")
    try:
        setup(parser.parse_args())
    except (OSError, ValueError, TypeError, KeyError, IndexError, sp.SubprocessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
