"""Static handoff checks. No model loads, package script execution or CUDA."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import zipfile

import numpy as np
import pytest

from studio_session import gpu_job as job


def test_plan_does_not_start_work(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(job, "_inventory", lambda root: {"fixture": "metadata"})
    monkeypatch.setattr(job, "_environment", lambda: {"ready": False, "blockers": ["fixture"]})
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: pytest.fail("unexpected process"))
    dest = tmp_path / "新 输出"
    for action in ("check", "eval", "train-base", "train-contact"):
        argv = [action, "--root", str(tmp_path), "--out", str(dest)]
        assert job.main(argv) == 0
        assert json.loads(capsys.readouterr().out)["executed"] is False
        assert job.main(argv + ["--execute"]) == 2
        assert job.main(argv + ["--execute", "--authorized", "--gpu", "0"]) == 2
        assert not dest.exists()


def test_no_write_into_material_or_reused_output(tmp_path):
    src = tmp_path / "Training"
    src.mkdir()
    for bad in [src, src / "job", tmp_path]:
        with pytest.raises(ValueError):
            job._check_layout(bad, src)
    with pytest.raises(ValueError):
        job.build(src, src / "handoff")
    with pytest.raises(ValueError):
        job.build(src, tmp_path / "new")
    assert not (tmp_path / "new").exists()


def test_modified_source_is_rejected_before_import(tmp_path, monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: pytest.fail("unexpected process"))
    path = tmp_path / job.SCENE
    path.parent.mkdir(parents=True)
    path.write_text("fixture")
    with pytest.raises(ValueError, match="XML"):
        job._inventory(tmp_path)


def test_recheck_binds_receipt_to_its_checkpoint_and_log(tmp_path):
    root = tmp_path / "单次训练"
    fit = root / "fit"
    fit.mkdir(parents=True)
    model, log = fit / "model_500.pt", fit / "log.jsonl"
    model.write_bytes(b"fixture bytes only")
    log.write_text("{}\n")
    receipt = root / job.DIGEST_FILE
    receipt.write_bytes(job._compact(dict(schema="T2aJob.v1", id="fixture", action="train-base",
        status="completed", bundle=job.BUNDLE, training=job.TRAIN, runner_sha256=job._sha(job.__file__),
        checkpoint_sha256=job._sha(model), log_sha256=job._sha(log))))
    sha = job._sha(receipt)
    assert job._validate_recheck(root, sha)[0] == model
    with pytest.raises(ValueError, match="摘要"):
        job._validate_recheck(root, "0" * 64)
    model.write_bytes(b"stale")
    with pytest.raises(ValueError, match="不一致"):
        job._validate_recheck(root, sha)


def test_device_allocation_cannot_be_expanded(monkeypatch):
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "3")
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: pytest.fail("unallocated device queried"))
    for gpu in ("", "1", "-1", "2,3"):
        with pytest.raises(ValueError):
            job._device(gpu)


def test_synthetic_receipt_masks_termination_and_invalid_samples(tmp_path):
    n, steps = job.EVAL["episodes"], job.EVAL["T"] - 1
    model, ref = tmp_path / "fake.pt", tmp_path / "ref.npz"
    frames = np.arange(steps + 1)
    np.savez(ref, phase=np.full(steps + 1, "trigger"), frames=frames)
    q = np.zeros((n, steps, 89), dtype="f4")
    c = np.zeros((n, steps, 12), dtype="f4")
    h = np.zeros((n, steps))
    h[:3] = .15
    c[:3, :, :3] = 1
    c[:3, :, 6] = 1
    q[:3, 9, 88] = .0041
    q[2, 4, 0] = np.nan
    success = np.arange(n) < 3
    np.savez(tmp_path / "eval.npz", qpos=q, contacts=c, h=h, success=success, frames=frames[1:])
    (tmp_path / "eval.json").write_text(json.dumps(dict(ckpt=str(model), n=n, T=steps+1,
            first_termination=[-1, 9] + [-1]*(n-2), success_ids=[0, 1, 2])))
    metrics = job._metrics(tmp_path, model, ref)
    assert metrics["original_success"] == 3
    assert metrics["invalid_pretermination"] == 1
    assert metrics["index_press_while_held"] == metrics["combined"] == 1


@pytest.mark.skipif(not os.environ.get("F501_TRAINING_ROOT"), reason="外部训练素材不随平台发行")
def test_release_checked_without_imports(tmp_path):
    root = Path(os.environ["F501_TRAINING_ROOT"]).resolve()
    dest = tmp_path / "训练 交接"
    record = job.build(root, dest)
    assert record["assets"] == 123 and not record["executed"]
    with zipfile.ZipFile(record["path"]) as archive:
        assert set(archive.namelist()) == {"README.md", "manifest.json", "SHA256SUMS", "run_t2a.py"}
        assert all(str(root).encode() not in archive.read(name) for name in archive.namelist())
        for line in archive.read("SHA256SUMS").decode().splitlines():
            digest, file = line.split()
            assert hashlib.sha256(archive.read(file)).hexdigest() == digest
        archive.extractall(dest)
    cmd = [sys.executable, "-I", "-B", str(dest / "run_t2a.py"), "check", "--root", str(root)]
    completed = subprocess.run(cmd, text=True, capture_output=True, check=True)
    assert json.loads(completed.stdout)["executed"] is False
