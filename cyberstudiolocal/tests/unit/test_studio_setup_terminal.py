"""The host choice enters CyberStudio setup. Only the last confirmation launches."""
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import time

import pytest

pty = pytest.importorskip("pty")
termios = pytest.importorskip("termios")

_CHILD = r"""
import json, sys
from studio_session import launcher, env, gpu_remote


def deny(*args, **kwargs):
    raise AssertionError("No real host, network, viewer or training in this test")


def guard(name, args):
    if name in ("socket.connect", "socket.bind", "subprocess.Popen", "os.system", "os.exec", "os.posix_spawn"):
        deny()


def fake_launch(host, prompt, setup=None):
    assert (env.home() / 'confirmed').is_file(), 'Host invoked before final confirmation'
    saved = env.read(env.home() / "selections" / (setup["id"] + ".json"))
    assert saved == setup and not saved["active_run"] and not saved["project_id"]
    assert saved['approved'] is True and saved.get('approved_at')
    assert len(list((env.home() / "selections").glob("*.json"))) == 1
    print("HOST_STUB=" + json.dumps([host, prompt, setup]), flush=True)
    return 0


sys.addaudithook(guard)
env.write(env.home() / "room.json", {"assets": {"dynamics": "artifact:demo",
          "release":"artifact:release", "chair":"artifact:chair",
          "01_ignite":"artifact:a", "02_chair":"artifact:b"}, "port":4361})
env.write(env.home() / "training-host.json", gpu_remote.validate("fuwuqi", "/my/root", "/my/jobs", "/my/python", "7"))
(env.home() / "t2a.zip").touch()
launcher._room = env.settings
launcher._launch = fake_launch
launcher._viewer = deny
launcher.webbrowser.open = deny
gpu_remote.submit = deny
gpu_remote._ssh = deny
print("SETUP_EXIT=" + str(launcher.main([])), flush=True)
"""


@pytest.fixture
def terminal(tmp_path):
    # No inherited user paths, login settings, tokens, GPU or SSH agent.
    root = tmp_path / "room"
    tools = tmp_path / "bin"
    tools.mkdir()
    for name in ("claude", "codex"):
        binary = tools / name
        binary.write_text("#!/bin/sh\nexit 99\n")
        binary.chmod(0o700)
    env = dict(CYBERSTUDIO_ROOM=str(root), HOME=str(tmp_path), TMPDIR=str(tmp_path), PATH=str(tools),
               PYTHONPATH=str(Path(__file__).resolve().parents[2] / "src"), PYTHONUTF8="1",
               TERM="xterm-256color", CYBERSTUDIO_MOTION="0", CUDA_VISIBLE_DEVICES="")
    master, slave = pty.openpty()
    proc = None
    try:
        termios.tcsetwinsize(slave, (24, 80))
        proc = subprocess.Popen([sys.executable, "-B", "-u", "-c", _CHILD], cwd=tmp_path, env=env,
                                stdin=slave, stdout=slave, stderr=slave, start_new_session=True)
        buffer = bytearray()

        def send(keys, label):
            """Wait for the next occurrence only, even if two screens arrived together."""
            if label == 'HOST_STUB=':
                assert not list((root / "selections").glob("*.json"))
                (root / 'confirmed').touch()
            if keys:
                os.write(master, keys)
            marker = label.encode()
            deadline = time.monotonic() + 5
            while marker not in buffer and time.monotonic() < deadline:
                if select.select([master], [], [], .04)[0]:
                    chunk = os.read(master, 65536)
                    if not chunk:
                        break
                    buffer.extend(chunk)
                elif proc.poll() is not None:
                    break
            assert marker in buffer, (label, buffer[-700:].decode(errors="replace"))
            end = buffer.index(marker) + len(marker)
            text = buffer[:end].decode(errors="replace")
            del buffer[:end]
            assert "HOST_STUB=" not in text or label == "HOST_STUB="
            return text

        send(b"", "[4]")
        send(b"2", "选择实验任务")
        yield send
        send(b"q", "SETUP_EXIT=0")
        assert proc.wait(timeout=2) == 0
        assert not (root / "sessions").exists() and not (root / "remote-jobs").exists()
        if not (root / "confirmed").exists():
            assert not list((root / "selections").glob("*.json"))
    finally:
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait(timeout=2)
        os.close(slave)
        os.close(master)


@pytest.mark.parametrize("key,recipe,title,iterations", [
    (b"1", "pickup", "取枪与按压", None),
    (b"2", "press", "在手承托与扣压", 6),
    (b"3", "release", "放回工具并松手", 3),
    (b"4", "chair", "双手拉椅并撤手", 2),
])
def test_task_then_single_confirmation(terminal, key, recipe, title, iterations):
    remote = recipe == "pickup"
    card = terminal(key, "开始自主研究").split("确认条件")[-1]
    assert title in card and "Apollo" in card and "CyberHand" in card
    assert ("fuwuqi" if remote else "本机") in card
    terminal(b"\r", "HOST_STUB=")
    host, prompt, setup = json.loads(terminal(b"", "\n"))
    assert host == "codex"
    expected = dict(host="Codex", scene="F501", robot="Apollo", hand="CyberHand", recipe=recipe,
                    scope="gpu" if remote else "dynamics", device="server" if remote else "local",
                    task="02_chair" if recipe == "chair" else "01_ignite", iterations=iterations,
                    server="fuwuqi" if remote else None, gpu="7" if remote else None, approved=True)
    assert {k: setup[k] for k in expected} == expected
    mission = setup["mission"]
    assert mission["recipe"] == recipe
    for field in ("goal", "criteria", "budget"):
        assert mission[field] and mission[field] in prompt
    terminal(b"", "研究工作区")


def test_back_and_cancel_without_host(terminal):
    terminal(b"3", "开始自主研究")
    terminal(b"\x1b", "选择实验任务")


def test_quit_before_gpu_grant(terminal):
    terminal(b"1", "开始自主研究")


def test_open_details_and_return_without_launch(terminal):
    terminal(b"1", "开始自主研究")
    terminal(b"2", "返回确认页")
    terminal(b"\r", "开始自主研究")


def test_gpu_grant_is_time_not_iterations(terminal):
    terminal(b"1", "训练条件")
    terminal(b"4", "起始权重")
    terminal(b"2", "GPU 授权分钟数")
    terminal(b"360\r", "起始权重")
    terminal(b"1", "GPU 授权 6 小时")
    terminal(b"\r", "HOST_STUB=")
    _, prompt, setup = json.loads(terminal(b"", "\n"))
    assert setup["gpu_seconds"] == 21600
    assert setup["iterations"] is None and "500 轮" not in prompt
    assert setup["imported"] is None
    terminal(b"", "研究工作区")

