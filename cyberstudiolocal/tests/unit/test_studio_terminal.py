"""Exercise the real terminal line discipline without launching the selection."""
import os
import select
import subprocess
import sys
import time

import pytest

pty = pytest.importorskip("pty")
termios = pytest.importorskip("termios")

_CHILD = """
import fcntl, termios
from studio_session.launcher import _menu

# Make this PTY the child's controlling terminal so Ctrl+C targets only it.
fcntl.ioctl(0, termios.TIOCSCTTY, 0)
before = termios.tcgetattr(0)
try:
    result = _menu()
except KeyboardInterrupt:
    result = None
# macOS can set PENDIN while restoring canonical mode, until the next read.
after = termios.tcgetattr(0)
for state in (before, after):
    state[3] &= ~getattr(termios, 'PENDIN', 0)
assert after == before
print('MENU_RESULT=' + str(result), flush=True)
"""


@pytest.mark.parametrize("width, motion, keys, expected", [
    (80, 1, b"\r", "claude"),
    (80, 1, b"\x1b[C\r", "codex"),
    (80, 0, b"\x1b[B\r", "demo"),
    (80, 0, b"\x1bOC\x1bOB\r", "web"),
    (80, 1, b"\x1b[B\x1b[C\x1b[A\r", "codex"),
    (80, 1, b"\x1bOC\x1bOD\r", "claude"),
    (60, 0, b"\x1b[B\r", "codex"),
    (80, 0, b"\x1b[1;2C\r", "codex"),
    (80, 1, b"\x1b[C\x1b[D\x12\x1b[B\r", "demo"),
    (80, 0, b"\x1b[200~3\r\x1b[201~q", "None"),
    (80, 1, b"1", "claude"),
    (80, 0, b"2", "codex"),
    (80, 0, b"3", "demo"),
    (80, 1, b"4", "web"),
    (80, 0, b"q", "None"),
    (80, 1, b"\x03", "None"),
])
def test_terminal_keys_and_restore(width, motion, keys, expected):
    master, slave = pty.openpty()
    proc = None
    try:
        termios.tcsetwinsize(slave, (24 if width == 80 else 20, width))
        env = dict(os.environ, TERM="xterm-256color", CYBERSTUDIO_MOTION=str(motion))
        for k in ("LINES", "COLUMNS", "NO_COLOR"):
            env.pop(k, None)
        proc = subprocess.Popen([sys.executable, "-B", "-u", "-c", _CHILD], env=env,
                                stdin=slave, stdout=slave, stderr=slave, start_new_session=True)
        output = bytearray()
        deadline = time.monotonic() + 6
        sent = False
        while time.monotonic() < deadline:
            if select.select([master], [], [], .03)[0]:
                data = os.read(master, 65536)
                if not data:
                    break
                output.extend(data)
            elif proc.poll() is not None:
                break
            if not sent and b"[4]" in output and not termios.tcgetattr(slave)[3] & termios.ICANON:
                os.write(master, keys)
                sent = True
        assert sent and proc.wait(timeout=1) == 0, output[-300:]
        assert b"MENU_RESULT=" + expected.encode() in output, output[-300:]
        assert b"^[[" not in output and b"^[O" not in output and b"^R" not in output
    finally:
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait(timeout=2)
        os.close(slave)
        os.close(master)
