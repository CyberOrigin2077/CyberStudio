"""Regression tests for sealing, source boundaries, and the local player."""

import json
from hashlib import sha256
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from threading import Thread

import pytest

from oneshot_retarget import calibration, common, cyberhand, paths, server, view
from oneshot_retarget.__main__ import execute, options


def test_failed_stage_stops_before_publication(tmp_path, monkeypatch):
    import subprocess

    dest = tmp_path / "result"
    inputs = tmp_path / "inputs"
    evaluation = inputs / "evaluation"
    evaluation.mkdir(parents=True)
    for name in ["f501_observed_evaluation.json", "f501_cyberhand_reference.json"]:
        (evaluation / name).touch()
    called = []

    def run(cmd, **kw):
        mod = cmd[cmd.index("-m") + 1]
        called.append(mod)
        assert kw["cwd"] == dest / "experiment" and kw["check"]
        assert kw["env"]["PYTHONPATH"] == str(paths.PACKAGE.parent)
        if mod.endswith(".freeze"):
            raise subprocess.CalledProcessError(1, cmd)

    monkeypatch.setattr(subprocess, "run", run)
    original = paths.checked
    monkeypatch.setattr(paths, "checked", lambda name: original(name, inputs))
    opt = options(
        ["run", "--output", str(dest), "--inputs", str(inputs), "--with-review"]
    )
    with pytest.raises(subprocess.CalledProcessError):
        execute(opt)
    assert called == ["oneshot_retarget.source", "oneshot_retarget.freeze"]
    assert (dest / "experiment/start.json").is_file()
    assert not (dest / "experiment/ready.json").exists()
    assert not (dest / "review").exists()


def test_score_protocol_cannot_be_replaced_by_synthetic_intervals(
    tmp_path, monkeypatch
):
    protocol = tmp_path / "protocol.json"
    common.save(protocol, dict(schema="f501_observed_evaluation_v1", windows={}))
    monkeypatch.setattr(calibration, "BENCHMARK", protocol)
    calibration.capture.cache_clear()
    with pytest.raises(ValueError, match="protocol"):
        calibration.capture()


def test_incomplete_or_changed_experiment_never_opens(tmp_path):
    common.save(tmp_path / "ready.json", dict(files={"report.json": "invalid"}))
    with pytest.raises(ValueError, match="cohort"):
        view.cohort(tmp_path)


def review(folder):
    names = [f"{i:02d}_sample" for i in range(1, 23)]
    index = dict(
        schema="f501_observed_review_v1",
        receipt="dummy",
        counts=dict(n=22),
        handModel=cyberhand.review_model("1" * 64, cyberhand.XML_SHA),
        entries=[dict(track=name) for name in names],
    )
    common.save(folder / "index.json", index)
    ledger = {"index.json": common.sha(folder / "index.json")}
    for key in names:
        for ext, content in [(".json", b"{}"), (".bin", b"synthetic")]:
            file = folder / (key + ext)
            file.write_bytes(content)
            ledger[file.name] = common.sha(file)
    common.save(folder / "ready.json", dict(files=ledger, receipt=index["receipt"]))
    return ledger


def test_no_extra_file_or_escaping_path_can_create_a_browser_route(tmp_path):
    ledger = review(tmp_path)
    private = tmp_path / "private.npz"
    private.write_bytes(b"test")
    routes = server.replay_paths(tmp_path)
    assert len(routes) == 45 and "/replay/private.npz" not in routes
    marker = tmp_path / "ready.json"
    first = tmp_path / "01_sample.bin"
    first.unlink()
    first.symlink_to(private)
    with pytest.raises(ValueError):
        server.replay_paths(tmp_path)
    first.unlink()
    first.write_bytes(b"synthetic")
    ledger[private.name] = common.sha(private)
    marker.write_text(json.dumps(dict(files=ledger, receipt="dummy")))
    with pytest.raises(ValueError):
        server.replay_paths(tmp_path)


def test_local_http_seeking_and_replay_hashes(tmp_path):
    ledger = review(tmp_path)
    routes = server.replay_paths(tmp_path)
    video = tmp_path / "left.mp4"
    video.write_bytes(b"0123456789")
    with ThreadingHTTPServer(("127.0.0.1", 0), server.handler(routes, video)) as http:
        worker = Thread(target=http.serve_forever, daemon=True)
        worker.start()
        client = HTTPConnection("127.0.0.1", http.server_port, timeout=5)

        def request(method, path, **headers):
            client.request(method, path, headers=headers)
            response = client.getresponse()
            return response, response.read()

        try:
            resp, body = request("HEAD", "/left.mp4")
            assert (
                resp.status == 200
                and not body
                and resp.headers["Content-Length"] == "10"
            )
            resp, body = request("GET", "/left.mp4", Range="bytes=3-6")
            assert (
                resp.status == 206
                and body == b"3456"
                and resp.headers["Content-Range"] == "bytes 3-6/10"
            )
            resp, body = request("GET", "/left.mp4", Range="bytes=-2")
            assert resp.status == 206 and body == b"89"
            assert request("GET", "/left.mp4", Range="bytes=12-")[0].status == 416
            assert request("GET", "/../input.json")[0].status == 404
            resp, body = request("GET", "/replay/01_sample.bin")
            assert (
                resp.status == 200
                and resp.headers["X-F501-Index"] == ledger["index.json"]
            )
            assert sha256(body).hexdigest() == ledger["01_sample.bin"]
            (tmp_path / "01_sample.bin").write_bytes(b"tampered")
            assert request("GET", "/replay/01_sample.bin")[0].status == 409
        finally:
            client.close()
            http.shutdown()
            worker.join(timeout=5)


@pytest.mark.parametrize(
    "value",
    ["bytes=0-1,3-4", "bytes=-0", "bytes=8-4", "bytes=-", "bytes=9-", "bytes=q-"],
)
def test_malformed_or_unsatisfiable_video_ranges(value):
    with pytest.raises(ValueError):
        server.byte_range(value, 9)


@pytest.mark.parametrize(
    "change",
    [
        None,
        {"motorsPerHand": 21},
        {"fingerContacts": False},
        {"robotSha256": "0" * 64},
        {"handMeshesSha256": "0" * 64},
        {"scenesSha256": "missing"},
    ],
)
def test_replay_requires_the_native_model_even_with_valid_hashes(tmp_path, change):
    ledger = review(tmp_path)
    p = tmp_path / "index.json"
    index = json.loads(p.read_bytes())
    if change is None:
        index.pop("handModel")
    else:
        index["handModel"].update(change)
    p.write_text(json.dumps(index))
    ledger[p.name] = common.sha(p)
    (tmp_path / "ready.json").write_text(
        json.dumps(dict(files=ledger, receipt="dummy"))
    )
    with pytest.raises(ValueError, match="CyberHand"):
        server.replay_paths(tmp_path)


def test_missing_hand_reference_stops_before_solving(tmp_path, monkeypatch):
    inputs = tmp_path / "inputs"
    evaluation = inputs / "evaluation"
    evaluation.mkdir(parents=True)
    (evaluation / "f501_observed_evaluation.json").touch()
    original = paths.checked
    monkeypatch.setattr(paths, "checked", lambda name: original(name, inputs))
    dest = tmp_path / "trial"
    with pytest.raises(FileNotFoundError, match="cyberhand_reference"):
        execute(options(["run", "--inputs", str(inputs), "--output", str(dest)]))
    assert not dest.exists()


def test_review_identifies_the_exact_robot_export():
    for digest in (cyberhand.XML_SHA, cyberhand.LABELED_XML_SHA):
        model = cyberhand.review_model("7" * 64, digest)
        assert model["robotSha256"] == digest
        assert model["handMeshesSha256"] == cyberhand.MESH_SHA
        assert model["motorsPerHand"] == 23 and model["fingerContacts"] is True
