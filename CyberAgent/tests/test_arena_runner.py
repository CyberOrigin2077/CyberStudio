"""Exercise the local Arena process boundary, including the shipped controls."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import _env
from cyberstudio import arena_runner as runner

READY = sys.platform == "darwin" and os.access(runner._SANDBOX, os.X_OK) and importlib.util.find_spec("numpy")


class RunnerContract(unittest.TestCase):
    def test_count_entire_utf8_source(self):
        source = "# 拇指\r\n\ndef plan(obs): return [[0]*26]*200\n"
        self.assertEqual(runner.code_bytes(source), len(source.encode("utf-8")))
        self.assertEqual(runner.code_bytes("x"*32768), 32768)
        for bad in ["", None, "\0", "\ud800", " ", "x"*32769, "手"*11000]:
            with self.subTest(source=repr(bad)[:20]), self.assertRaises(runner.RunnerError):
                runner.code_bytes(bad)

    def test_missing_sandbox_never_runs_policy(self):
        with patch.object(runner, "_SANDBOX", "/nonexistent"), patch.object(subprocess, "Popen") as create:
            with self.assertRaises(runner.RunnerError) as ctx:
                runner.run_policy("def plan(obs): return [[0]*26]*200", {})
            self.assertEqual(ctx.exception.kind, "sandbox")
            create.assert_not_called()

    def test_reject_invalid_observation_before_spawn(self):
        with patch.object(subprocess, "Popen") as create:
            for obs in [[], {"x": float("nan")}, {"x": "x"*runner._MAX_INPUT}]:
                with self.assertRaises(runner.RunnerError):
                    runner.run_policy("def plan(obs): return [[0]*26]*200", obs)
            create.assert_not_called()


@unittest.skipUnless(READY, "Requires macOS, Seatbelt and NumPy")
class MacSandbox(unittest.TestCase):
    def test_isolation_independent_of_python_filter(self):
        # Use the exact production profile with a fixed diagnostic command in place of the worker.
        cmd = runner._sandbox()[:-2]
        probe = """
import ctypes, os, sys
check = ctypes.CDLL('/usr/lib/libsandbox.1.dylib').sandbox_check
for kind in [b'file-write-data', b'network-outbound', b'process-fork']:
    assert check(os.getpid(), kind, 0) == 1
assert not os.access(sys.argv[1], os.R_OK)
assert not os.access(sys.argv[1], os.W_OK)
assert not os.access(os.path.dirname(sys.argv[1]), os.W_OK)
"""
        with tempfile.TemporaryDirectory() as tmp:
            private = Path(tmp)/"sample"
            private.write_text("fixture")
            subprocess.run(cmd+["-c",probe,str(private)], env={}, cwd="/",
                           stdin=subprocess.DEVNULL, check=True, timeout=5)

    def test_single_file_math_numpy_and_loops(self):
        source = """
import math
import numpy as np
from numpy.linalg import norm

def vec(x):
    return np.ones(26) * (math.sqrt(x)+norm([3,4]))

def plan(obs):
    cells = []
    for i in range(200):
        cells.append(vec(obs["square"]) * i)
    return np.vstack(cells)
"""
        values = runner.run_policy(source, {"square": 4, "padding":"a"*100000})
        self.assertEqual(len(values),200)
        self.assertEqual(values[8], [56.0]*26)
        self.assertEqual(len(values[-1]),26)

    def test_unsupported_access(self):
        for statement in ["import os", "from pathlib import Path", "open('sample')", "np.load('sample')",
                          "obs.__class__", "getattr(obs,'abc')", "np.save('sample', 0)", "import socket"]:
            with self.subTest(statement=statement), self.assertRaises(runner.RunnerError) as ctx:
                runner.run_policy("def plan(obs):\n    "+statement+"\n    return np.zeros((200,26))", {})
            self.assertEqual(ctx.exception.kind, "permission")
            self.assertEqual(ctx.exception.line, 2)
            self.assertIn("第 2 行", ctx.exception.zh)

    def test_numeric_output_only(self):
        for expr in ["None", "[[0]*25]*200", "[[False]*26]*200", "np.full((200,26),float('nan'))",
                     "[[0j]*26]*200", "np.ones((201,26))"]:
            with self.subTest(expr=expr), self.assertRaises(runner.RunnerError) as ctx:
                runner.run_policy("def plan(obs): return "+expr, {})
            self.assertEqual(ctx.exception.kind,"shape")

    def test_errors_have_no_raw_traceback(self):
        for source, expected in [("x=2","entry"), ("def plan(obs): !","syntax"),
                                 ("def plan(obs): return obs['private_key']", "failed")]:
            with self.assertRaises(runner.RunnerError) as ctx:
                runner.run_policy(source,{})
            self.assertEqual(ctx.exception.kind,expected)
            self.assertNotIn("private_key",ctx.exception.en)

    def test_worker_stopped_and_slot_released(self):
        with patch.object(runner, "_TIMEOUT", .45):
            with self.assertRaises(runner.RunnerError) as ctx:
                runner.run_policy("def plan(obs):\n    while True: pass", {})
            self.assertEqual(ctx.exception.kind, "timeout")
        with patch.object(runner, "_MAX_RSS", 1):
            with self.assertRaises(runner.RunnerError) as ctx:
                runner.run_policy("def plan(obs): return [[0]*26]*200",{})
            self.assertEqual(ctx.exception.kind, "memory")
        values = runner.run_policy("plan=lambda obs:[[1]*26]*200",{})
        self.assertEqual(values[0],[1.0]*26)

    def test_shipped_programs(self):
        obs = dict(size_mm=[80,260,43], origin_world=[0,0,0], wrist_base_world=[0,.085,.315],
                   y_axis=[0,1,0], q0=[0.]*26)
        for name in ["arena_ladle.py","arena_baseline.py"]:
            src = Path(runner.__file__).with_name(name).read_text()
            result = runner.run_policy(src,obs)
            self.assertEqual(len(result),200)
            self.assertEqual(len(result[-1]),26)
            json.dumps(result,allow_nan=False)
