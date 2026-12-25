"""What an agent may do on a challenge: seven intents, one grant, one connection that is checked step by step."""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

import _env
from cyberstudio import __version__, connect, intent, mcp_server
from cyberstudio.play import attempts, challenge, task
from cyberstudio.play.level import load_level
from cyberstudio.server import route_natural_chat
from cyberstudio.workspace import PhysicalWorkspace

try:
    import mujoco  # noqa: F401
    import numpy  # noqa: F401
    PHYSICS = True
except ImportError:
    PHYSICS = False

# One request sent twice carries the same word, so the second one starts nothing.
SAME_MCP, SAME_HTTP = "mcp-task-0001", "http-task-0001"
KNOWN = ("tape", "open-box", "christmas", "chain", "whole task")


def han(*codes):
    """Text in another script, written as code points so that this file holds none."""
    return "".join(chr(c) for c in codes)


def done(level, tid, seconds=90.0):
    deadline = time.time() + seconds
    while time.time() < deadline:
        doc = task.get(level, tid)
        if doc["state"] != "running":
            return doc
        time.sleep(0.1)
    raise AssertionError(f"task {tid} did not end")


class IntentTests(unittest.TestCase):
    """Reading a message. Nothing here runs anything."""

    def test_seven_intents_and_nothing_else(self):
        self.assertEqual(intent.INTENTS, ("reproduce", "explain", "improve", "compare", "keep", "undo", "stop"))
        said = {"reproduce it": "reproduce", "run it again please": "reproduce", "why did it fall?": "explain", "what went wrong": "explain",
                "improve it": "improve", "can you do better": "improve", "compare the two": "compare", "the new one vs the old": "compare",
                "keep the new version": "keep", "undo that": "undo", "go back": "undo", "stop": "stop", "cancel the task": "stop",
                "stop trying to improve it": "stop",          # a message that says both stops
                "play this challenge": None, "try the other grip": None, "nonstop": None, "practice overnight": None, "make me a coffee": None}
        for message, want in said.items():
            self.assertEqual(intent.parse(message)["intent"], want, message)
        # A button names its intent itself, whatever its label says, and anything else it sends is ignored.
        self.assertEqual((intent.parse("Let my agent try", preset="improve")["intent"], intent.parse("x", preset="improve")["preset"]), ("improve", True))
        self.assertEqual((intent.parse("hello", preset="launch")["intent"], intent.parse("hello", preset="launch")["preset"]), (None, False))

    def test_limits_are_read_and_never_assumed(self):
        none = {"rollouts": None, "candidates": None, "circle_mm": None}
        self.assertEqual(intent.parse("improve it")["constraints"], none)
        self.assertEqual(intent.parse("improve with at most 600 simulations")["constraints"], {**none, "rollouts": 600})
        self.assertEqual(intent.parse("improve it, budget 300, 5 candidates, inside a 20 mm circle")["constraints"], {"rollouts": 300, "candidates": 5, "circle_mm": 20.0})
        self.assertEqual(intent.parse("improve with 600 rollouts", grant={"rollouts": 1500})["constraints"]["rollouts"], 1500)   # the button wins over the text
        self.assertEqual(intent.parse("improve pinch-2-1")["constraints"], none)   # the numbers of a reference are not a budget

    def test_what_a_message_says_not_to_do_is_taken_out(self):
        for message, kept, negated in (
                ("don't submit to the real robot", "", ["submit to the real robot"]),
                ("Do not submit it. Practice open-box", "practice open-box", ["submit it"]),
                ("practice open-box but never send the report", "practice open-box but", ["send the report"]),
                ("practice without glove demos", "practice", ["glove demos"]),
                ("practice open-box, then submit a real eval", "practice open-box, then submit a real eval", [])):
            got = intent.parse(message)
            self.assertEqual((got["text"].strip(" ."), got["negated"]), (kept, negated), message)
        self.assertIsNone(intent.parse("don't stop")["intent"])

    def test_another_language_and_an_unknown_task_are_told_apart_from_a_known_one(self):
        self.assertFalse(intent.parse(han(0x5b66, 0x8f6c, 0x7b14))["english"])
        self.assertFalse(intent.parse("practice " + han(0x5723, 0x8bde))["english"])
        self.assertTrue(intent.parse("practise the caf\u00e9 chain")["english"])   # accents are Latin letters
        for message, unknown in (("learn pen spinning", "pen spinning"), ("teach it to juggle", "juggle"), ("train the hand to fold laundry", "fold laundry"),
                                 ("practice open-box", None), ("practice Assembling Christmas overnight", None), ("practice again", None),
                                 ("practice the whole task overnight with a CyberGlove demo", None), ("train harder", None), ("where does it break?", None)):
            self.assertEqual(intent.unknown_task(intent.parse(message)["text"], KNOWN), unknown, message)


class ChatGuardTests(unittest.TestCase):
    """The three ways a message must not start the task of this chat."""

    @classmethod
    def setUpClass(cls):
        cls.ws = PhysicalWorkspace("guarded")
        cls.ws.ensure_initialized()

    def untouched(self, before):
        after = self.ws.load_state()
        for key in ("last_report", "active_skill", "practice_runs", "total_sim_trials", "budget_used_usd", "real_eval_tickets"):
            self.assertEqual(after.get(key), before.get(key), key)
        self.assertEqual(sorted(p.name for p in (self.ws.dir / "real_eval_queue").glob("*")) if (self.ws.dir / "real_eval_queue").is_dir() else [], [])

    def test_a_task_this_copy_does_not_have_is_refused_and_not_replaced(self):
        before = self.ws.load_state()
        out = route_natural_chat(self.ws, "learn pen spinning")
        self.assertEqual(out["action"], {"type": "refused", "reason": "unknown_task", "asked": "pen spinning"})
        self.assertIn("nothing was run", out["reply"])
        self.assertIn("did not start Assembling Christmas in its place", out["reply"])
        self.untouched(before)

    def test_a_message_in_another_language_runs_nothing(self):
        before = self.ws.load_state()
        for message in (han(0x5b66, 0x8f6c, 0x7b14), han(0x7ec3, 0x4e60) + " practice overnight", han(0x522b, 0x63d0, 0x4ea4, 0x771f, 0x673a)):
            out = route_natural_chat(self.ws, message)
            self.assertEqual(out["action"], {"type": "refused", "reason": "language"}, message)
            self.assertIn("Nothing was run.", out["reply"])
        self.untouched(before)

    def test_a_request_not_to_submit_makes_no_ticket(self):
        before = self.ws.load_state()
        out = route_natural_chat(self.ws, "don't submit to the real robot")
        self.assertIsNone(out["action"])
        self.assertIn("nothing was run", out["reply"])
        self.assertIn("You said not to: submit to the real robot. That was not done.", out["reply"])
        self.untouched(before)
        # The same words without the negation do make one: the guard is the negation, not the topic.
        self.assertEqual(route_natural_chat(self.ws, "submit to the real robot")["action"]["type"], "real_eval")

    def test_mentioning_a_glove_adds_nothing_to_the_score(self):
        real, seen = PhysicalWorkspace.practice, []

        def spy(ws, **kw):
            seen.append(kw)
            return real(ws, **kw)

        with mock.patch.object(PhysicalWorkspace, "practice", spy):
            out = route_natural_chat(self.ws, "practice open-box again with a CyberGlove demo")
        self.assertEqual(out["action"]["type"], "practice")
        self.assertEqual([kw["human_demo_boost"] for kw in seen], [0.0])
        self.assertIn("so the word changed no number", out["reply"])
        self.assertNotIn("with a CyberGlove recovery demo", out["reply"])


@unittest.skipUnless(PHYSICS, "needs numpy and mujoco")
class ChatSevenTests(unittest.TestCase):
    """The things the chat does on a challenge that the page carried here. Keeping a version is in test_explain."""

    @classmethod
    def setUpClass(cls):
        cls.level = load_level()
        cls.ws = PhysicalWorkspace("six")
        cls.ws.ensure_initialized()
        cls.c = next(c for c in challenge.builtin()["challenges"] if c["pair"])
        cls.ref = cls.c["ref"]
        # Its own index and task folder: other tests score and improve the same challenge.
        cls.home = Path(tempfile.mkdtemp(prefix="cyberstudio-six-"))
        cls.patches = [mock.patch.object(attempts, "HOME", cls.home), mock.patch.object(task, "HOME", cls.home)]
        for p in cls.patches:
            p.start()

    @classmethod
    def tearDownClass(cls):
        for p in cls.patches:
            p.stop()

    def ask(self, message, **more):
        return route_natural_chat(self.ws, message, challenge=self.ref, **more)

    def test_explain_and_compare_read_what_was_measured_and_run_nothing(self):
        rows = len(attempts.attempts(self.level, challenge=self.c["id"]))
        out = self.ask("why did it fail?")
        act = out["action"]
        self.assertEqual((act["type"], act["intent"], act["challenge"], act["simulations"], act["task"]), ("physics", "explain", self.ref, 0, None))
        self.assertRegex(out["reply"], r"First check that fails: \*\*(Lifted|Carried|Placed)\*\*")
        self.assertIn("A guess, not a finding", out["reply"])
        self.assertIn("Nothing was run for this answer", out["reply"])
        out = self.ask("compare the two")
        self.assertEqual((out["action"]["intent"], out["action"]["before"], out["action"]["after"]), ("compare", self.c["pair"]["first"], self.c["pair"]["other"]))
        self.assertIn("Only the policy differs", out["reply"])
        self.assertIn("recorded when the level was made, not computed now", out["reply"])
        self.assertEqual(len(attempts.attempts(self.level, challenge=self.c["id"])), rows)

    def test_improve_asks_for_a_budget_and_a_button_and_a_sentence_start_the_same_task(self):
        before = self.ws.load_state()
        out = self.ask("improve it")
        act = out["action"]
        self.assertEqual((act["intent"], act["needs"], act["task"], act["plan"]["grant"]["rollouts"]), ("improve", "grant", None, None))
        self.assertIn("I need a budget from you first. Nothing was run.", out["reply"])
        self.assertEqual(task.tasks(self.level, challenge=self.c["id"]), [])
        out = self.ask("improve it with a budget of 50 simulations")   # too small a budget is refused, not rounded up
        self.assertEqual((out["action"]["error"], out["action"]["task"]), ("refused", None))
        self.assertIn("Nothing was started", out["reply"])
        # The button: its label is not read for a number, its grant is.
        out = self.ask("Allow 300 simulations and start", intent="improve", grant={"rollouts": 300, "candidates": 2}, key="chat-button-0001")
        first = out["action"]["task"]
        self.assertEqual((out["action"]["intent"], out["action"]["deduped"], out["action"]["state"]), ("improve", False, "running"))
        self.assertIn(f"Started task `{first}`", out["reply"])
        again = self.ask("Allow 300 simulations and start", intent="improve", grant={"rollouts": 300, "candidates": 2}, key="chat-button-0001")
        self.assertEqual((again["action"]["task"], again["action"]["deduped"]), (first, True))
        self.assertEqual(self.ask("stop")["action"]["task"], first)
        a = done(self.level, first)
        # The sentence: the same request typed.
        out = self.ask("improve with at most 300 simulations and 2 candidates")
        b = done(self.level, out["action"]["task"])
        self.assertNotEqual(a["id"], b["id"])
        for key in ("challenge", "goal", "grant", "start", "may_change"):
            self.assertEqual({k: v for k, v in a[key].items() if k != "given_utc"} if isinstance(a[key], dict) else a[key],
                             {k: v for k, v in b[key].items() if k != "given_utc"} if isinstance(b[key], dict) else b[key], key)
        self.assertEqual((b["exit"], b["source"]["client"]), ("candidates_tried", "web-workspace-chat"))
        out = self.ask("stop")
        self.assertEqual(out["action"]["task"], None)
        self.assertIn("No task is running", out["reply"])
        # None of this touched the task of this chat.
        after = self.ws.load_state()
        for key in ("last_report", "practice_runs", "total_sim_trials"):
            self.assertEqual(after.get(key), before.get(key), key)

    def test_reproduce_scores_the_kept_version_and_undo_goes_back_one(self):
        out = self.ask("reproduce it")
        act = out["action"]
        self.assertEqual((act["intent"], act["simulations"]), ("reproduce", 63))
        row = attempts.get(self.level, act["attempt"])
        self.assertEqual((row["challenge"], row["policy"]["run"], row["role"], row["source"]["client"]), (self.c["id"], act["run"], "single", "web-workspace-chat"))
        self.assertIn("63 simulations on this machine, just now", out["reply"])
        out = self.ask("undo")
        self.assertEqual((out["action"]["changed"], out["action"]["kept"]), (False, "reference"))
        self.assertIn("Nothing to undo", out["reply"])
        attempts.keep(self.level, self.c["id"], self.c["pair"]["other"])
        out = self.ask("go back to the previous version")
        self.assertEqual((out["action"]["changed"], out["action"]["kept"]), (True, "reference"))
        self.assertIn("was not deleted", out["reply"])

    def test_anything_else_on_a_challenge_is_named_and_not_run(self):
        out = self.ask("try the other grip on this piece")
        self.assertEqual(out["action"]["type"], "unsupported")
        self.assertIn("seven things and no others", out["reply"])
        out = route_natural_chat(self.ws, "improve the physics level")   # no challenge was carried or named
        self.assertEqual((out["action"]["type"], out["action"]["challenge"]), ("unsupported", None))
        self.assertIn("Which challenge?", out["reply"])


class ConnectionCheckTests(unittest.TestCase):
    """How far Claude Code is from running a task here: each step is read, and each gap has a next step."""

    def setUp(self):
        self.user = Path(tempfile.mkdtemp(prefix="cyberstudio-check-"))
        patcher = mock.patch.dict(os.environ, {"HOME": str(self.user), "PATH": str(self.user / "bin"), "CLAUDE_CONFIG_DIR": str(self.user / "claude")})
        patcher.start()
        self.addCleanup(patcher.stop)
        (self.user / "claude").mkdir()
        connect.clients_path().unlink(missing_ok=True)
        self.entry = connect.launch_entry()

    def claude(self, entry=None):
        (self.user / "bin").mkdir(exist_ok=True)
        script = self.user / "bin" / "claude"
        script.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        script.chmod(0o755)
        os.environ["PATH"] = f"{self.user / 'bin'}{os.pathsep}/usr/bin{os.pathsep}/bin"
        if entry is not None:
            connect.claude_code_config_path().write_text(json.dumps({"mcpServers": {"cyberstudio": {"type": "stdio", **entry}}}), encoding="utf-8")

    def states(self, got):
        return [s["state"] for s in got["steps"]]

    def test_not_installed_and_not_configured_each_say_the_next_step(self):
        got = connect.check("claude-code")
        self.assertEqual((got["state"], got["state_label"], got["can_execute"], got["verified"]), ("not_installed", "Not installed", False, True))
        self.assertEqual([s["id"] for s in got["steps"]], ["installed", "configured", "starts", "connected", "can_execute"])
        self.assertIn("Install Claude Code", got["next"]["say"])
        self.claude()
        got = connect.check("claude-code")
        self.assertEqual((got["state"], self.states(got)[:3]), ("not_configured", ["ok", "no", "skipped"]))
        self.assertTrue(got["next"]["command"].endswith("connect claude-code"))
        self.assertIn("does not mean a task succeeded", got["note"])

    @unittest.skipIf(sys.platform == "win32", "the stand-in for the claude command is a shell script")
    def test_an_entry_of_another_copy_is_never_started(self):
        marker = self.user / "started"
        self.claude({"command": "/bin/sh", "args": ["-c", f"touch {marker}"]})
        got = connect.check("claude-code")
        self.assertEqual((got["state"], got["state_label"], self.states(got)[1:3]), ("other_copy", "Configured for another copy", ["warn", "skipped"]))
        self.assertFalse(marker.exists())

    @unittest.skipIf(sys.platform == "win32", "the stand-in for the claude command is a shell script")
    def test_configured_connected_and_version_mismatch_are_three_different_things(self):
        self.claude(self.entry)
        got = connect.check("claude-code")   # starts this copy for real and asks it three things
        self.assertEqual((got["state"], got["state_label"], self.states(got)[:4]), ("configured", "Configured, not connected yet", ["ok", "ok", "ok", "no"]))
        self.assertIn(f"CyberStudio {__version__}", got["steps"][2]["say"])
        self.assertIn(f"{len(mcp_server.TOOLS_SCHEMA)} tools", got["steps"][2]["say"])
        self.assertEqual(connect.handshakes(), {})   # the check itself is not written down as an app that connected
        # The app says hello and asks for a revision this copy does not know: until it goes on, that is a mismatch.
        client = {}
        hello = mcp_server.handle_message({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                           "params": {"protocolVersion": "2099-01-01", "clientInfo": {"name": "claude-code", "version": "9.9.9"}}}, client)
        self.assertEqual(hello["result"]["protocolVersion"], mcp_server.PROTOCOL_VERSION)
        got = connect.check("claude-code", run_selftest=False)
        self.assertEqual((got["state"], got["steps"][3]["state"]), ("unknown", "mismatch"))   # `starts` was not run in this check
        got = connect.check("claude-code")
        self.assertEqual((got["state"], got["state_label"]), ("version_mismatch", "Version mismatch"))
        self.assertIn("did not go on", got["steps"][3]["say"])
        mcp_server.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"}, client)
        mcp_server.handle_message({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "get_arena", "arguments": {}}}, client)
        got = connect.check("claude-code")
        self.assertEqual(got["steps"][3]["state"], "ok")
        self.assertIn("it asked for 2099-01-01 and accepted this one", got["steps"][3]["say"])
        self.assertIn("1 tool call since; the last one was get_arena", got["steps"][3]["say"])
        self.assertEqual((got["state"], got["can_execute"]), ("can_execute", True) if PHYSICS else ("connected", False))
        # A session that started an older copy is a mismatch too.
        connect.note_handshake({"name": "claude-code", "version": "9.9.9"}, "2025-06-18", "2025-06-18", "stdio", "0.0.1")
        got = connect.check("claude-code", run_selftest=False)
        self.assertEqual(got["steps"][3]["state"], "mismatch")
        self.assertIn("last reached CyberStudio 0.0.1", got["steps"][3]["say"])

    def test_other_apps_are_not_claimed_to_be_checked(self):
        got = connect.check("claude")
        self.assertEqual((got["verified"], got["can_execute"], self.states(got)[2:]), (False, False, ["unknown"] * 3))
        with self.assertRaises(ValueError):
            connect.check("emacs")

    def test_the_command_line_prints_the_steps(self):
        res = _env.cli("connect", "claude-code", "--check", "--json", CLAUDE_CONFIG_DIR=str(self.user / "claude"), PATH=str(self.user / "bin"))
        got = json.loads(res.stdout)
        self.assertEqual((res.returncode, got["state"], len(got["steps"])), (1, "not_installed", 5))
        text = _env.cli("connect", "--check", CLAUDE_CONFIG_DIR=str(self.user / "claude"), PATH=str(self.user / "bin")).stdout
        for part in ("Claude Code", "Not installed", "Installed", "Can execute", "next: Install Claude Code"):
            self.assertIn(part, text)


@unittest.skipUnless(PHYSICS, "needs numpy and mujoco")
class McpTaskTests(unittest.TestCase):
    """The task tools an agent gets: the same task the page starts."""

    @classmethod
    def setUpClass(cls):
        cls.level = load_level()
        cls.client = {"name": "test-agent", "version": "1.0"}

    def call(self, name, **args):
        return mcp_server.execute_tool(name, args, self.client)

    def test_an_agent_starts_reads_and_stops_a_task_inside_a_grant(self):
        self.assertEqual({t["name"] for t in mcp_server.TOOLS_SCHEMA} >= set(mcp_server.TASK_TOOLS), True)
        with self.assertRaises(Exception) as ctx:
            self.call("start_physics_task", challenge="pinch-4-4")   # no budget: the agent may not choose one
        self.assertIn("needs a budget", str(ctx.exception))
        self.assertEqual(self.call("stop_physics_task")["asked"], False)
        got = self.call("start_physics_task", challenge="pinch-4-4", rollouts=300, candidates=2, agent_model="model-x", key=SAME_MCP)
        self.assertEqual((got["state"], got["deduped"], got["grant"]["rollouts"], got["challenge"]), ("running", False, 300, "pinch-4-4"))
        self.assertEqual(self.call("start_physics_task", challenge="pinch-4-4", rollouts=900)["id"], got["id"])
        self.assertEqual(self.call("get_physics_task")["id"], got["id"])   # with nothing named: the one that runs
        end = done(self.level, got["id"])
        read = self.call("get_physics_task", task=got["id"])
        self.assertEqual((read["state"], read["exit"], read["spent"], read["result"]["keep"]), (end["state"], "candidates_tried", end["spent"], "original"))
        self.assertEqual(read["baseline"]["goal_met"], end["baseline"]["verdict"]["ok"])
        self.assertIn("A task never keeps a version", read["note"])
        self.assertEqual(self.call("get_physics_task", challenge="pinch-4-4")["id"], got["id"])
        self.assertEqual(task.get(self.level, got["id"])["source"], {"via": "mcp", "client": "test-agent", "client_version": "1.0", "model": "model-x", "declared": True})
        self.assertEqual(self.call("stop_physics_task", task=got["id"])["asked"], False)   # it already ended

    def test_a_score_for_a_challenge_is_filed_under_it(self):
        got = self.call("run_physics_policy", challenge="pinch-5-5", body="Eve")
        row = attempts.get(self.level, got["attempt"])
        self.assertEqual((got["challenge"], row["challenge"], row["body"], row["source"]["via"]), ("pinch-5-5", "pinch-5-5", "Eve", "mcp"))
        self.assertIn("friction", got["challenge_cell"])
        self.assertEqual([a["id"] for a in attempts.attempts(self.level, challenge="pinch-5-5", body="Eve")], [got["attempt"]])
        with self.assertRaises(Exception):
            self.call("run_physics_policy", challenge="spin-0-0")   # refused before anything is simulated


def post(url, payload, headers=None):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=120) as res:
            return res.status, json.loads(res.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        with exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))


@unittest.skipUnless(PHYSICS, "needs numpy and mujoco")
class HttpTaskTests(unittest.TestCase):
    """What the page calls: one grant, progress that survives a refresh, stop, go on, keep, go back."""

    @classmethod
    def setUpClass(cls):
        cls.home = Path(tempfile.mkdtemp(prefix="cyberstudio-http-task-"))
        cls.base = f"http://127.0.0.1:{_env.free_port()}"
        cls.proc = subprocess.Popen([sys.executable, "-m", "cyberstudio", "run", "--port", cls.base.rsplit(":", 1)[1]], cwd=_env.ROOT,
                                    env=_env.child_env(cls.home, CLAUDE_CONFIG_DIR=str(cls.home / "claude")), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        _env.wait_http(cls.base + "/api/meta")

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=10)

    def get(self, path):
        return _env.http_json(self.base + path)

    def wait(self, tid, until, seconds=90.0):
        deadline = time.time() + seconds
        while time.time() < deadline:
            doc = self.get(f"/api/play/task?id={tid}")[1]["task"]
            if until(doc):
                return doc
            time.sleep(0.1)
        raise AssertionError(f"task {tid} never got there")

    def test_one_grant_from_start_to_keep(self):
        c = "pinch-2-1"
        status, first = self.get(f"/api/play/task?c={c}")
        self.assertEqual((status, first["task"], first["running"], first["kept"]["run"], first["physics"]), (200, None, None, "reference", True))
        status, plan = self.get(f"/api/play/task/plan?c={c}&rollouts=400")
        self.assertEqual((status, plan["grant"]["rollouts"]), (200, 400))
        self.assertIn("at most 400 simulations", plan["say"])
        # No budget, a budget that is too small, a page of another site, a challenge that is none: each is refused and nothing starts.
        for payload, headers, want in (({"c": c}, None, 400), ({"c": c, "rollouts": 20}, None, 400), ({"c": "spin-0-0", "rollouts": 400}, None, 400),
                                       ({"c": c, "rollouts": 400}, {"Origin": "https://example.com"}, 403)):
            status, out = post(self.base + "/api/play/task", payload, headers)
            self.assertEqual(status, want, payload)
            self.assertIn("error", out)
        self.assertIsNone(self.get(f"/api/play/task?c={c}")[1]["task"])
        status, out = post(self.base + "/api/play/task", {"c": c, "rollouts": 400, "key": SAME_HTTP}, {"Origin": self.base})
        tid = out["task"]["id"]
        self.assertEqual((status, out["ok"], out["task"]["state"], out["task"]["deduped"]), (200, True, "running", False))
        # A double click, and the same request from a second tab, get the same task. Another challenge is told to wait.
        self.assertEqual(post(self.base + "/api/play/task", {"c": c, "rollouts": 400, "key": SAME_HTTP})[1]["task"]["deduped"], True)
        self.assertEqual(post(self.base + "/api/play/task", {"c": c, "rollouts": 900})[1]["task"]["id"], tid)
        status, busy = post(self.base + "/api/play/task", {"c": "pinch-3-1", "rollouts": 400})
        self.assertEqual((status, busy["busy"]), (409, tid))
        # A page that is opened again finds the task by its challenge.
        again = self.get(f"/api/play/task?c={c}")[1]
        self.assertEqual((again["task"]["id"], again["running"], again["task"]["state"]), (tid, {"id": tid, "challenge": c}, "running"))
        self.assertNotIn("owner", again["task"])
        # A page of another circle is handed the task that runs too, so it can be watched and stopped from there.
        other = self.get(f"/api/play/task?c={c}&circle_mm=10")[1]
        self.assertEqual((other["task"]["id"], other["task"]["goal"]["circle_mm"], other["others"]), (tid, 40.0, []))
        self.wait(tid, lambda d: d["progress"]["candidates"] >= 3)
        self.assertEqual(post(self.base + "/api/play/task/stop", {"id": tid})[1]["task"]["asked"], True)
        stopped = self.wait(tid, lambda d: d["state"] != "running")
        self.assertEqual((stopped["state"], stopped["exit"], stopped["can_resume"]), ("stopped", "stopped", True))
        self.assertEqual(stopped["left"], 400 - stopped["spent"]["rollouts"])
        status, out = post(self.base + "/api/play/task/resume", {"id": tid})
        self.assertEqual((status, out["task"]["state"], out["task"]["resumes"]), (200, "running", 1))
        end = self.wait(tid, lambda d: d["state"] != "running")
        self.assertEqual((end["state"], end["exit"], end["result"]["keep"]), ("completed", "goal_reached", "new"))
        self.assertLessEqual(end["spent"]["rollouts"], 400)
        self.assertEqual(post(self.base + "/api/play/task/resume", {"id": tid})[0], 400)   # an ended task needs a new grant
        # Both scores can be found and watched again, and the task kept nothing by itself.
        status, index = self.get(f"/api/play/attempts?c={c}")
        self.assertEqual((status, [a["role"] for a in index["attempts"]], index["kept"]["run"]), (200, ["recheck", "baseline"], "reference"))
        status, replay = self.get(end["best"]["replay"])
        self.assertEqual((status, replay["verdict"]["ok"], replay["cell"]["final_xy_mm"]), (200, True, end["best"]["cell"]["final_xy_mm"]))
        status, out = post(self.base + "/api/play/keep", {"c": c, "run": end["best"]["run"], "task": tid})
        self.assertEqual((status, out["kept"]["run"], out["kept"]["previous"], out["kept"]["changed"]), (200, end["best"]["run"], "reference", True))
        self.assertEqual(self.get(f"/api/play/task?c={c}")[1]["kept"]["run"], end["best"]["run"])
        self.assertEqual(post(self.base + "/api/play/keep", {"c": c, "run": "0123456789ab"})[0], 400)
        status, out = post(self.base + "/api/play/undo", {"c": c})
        self.assertEqual((status, out["kept"]["run"], out["kept"]["left"]), (200, "reference", end["best"]["run"]))
        self.assertEqual(post(self.base + "/api/play/undo", {"c": c}, {"Origin": "https://example.com"})[0], 403)
        # Once it has ended, a page gets the task of its own circle. The task of another goal is named in a list, not shown.
        same = self.get(f"/api/play/task?c={c}&circle_mm=40")[1]
        self.assertEqual((same["task"]["id"], same["others"], same["kept"]["run"]), (tid, [], "reference"))
        strict = self.get(f"/api/play/task?c={c}&circle_mm=10")[1]
        self.assertEqual((strict["task"], [(o["id"], o["circle_mm"], o["met"], o["open"]) for o in strict["others"]], strict["kept"]["run"]),
                         (None, [(tid, 40.0, True, end["open"])], "reference"))
        self.assertEqual(self.get(f"/api/play/task?c={c}&id={tid}&circle_mm=10")[1]["others"], [])   # a task asked for by its id is the one shown
        self.assertEqual(self.get(f"/api/play/task?c={c}&circle_mm=wide")[0], 400)

    def test_a_score_from_the_page_is_in_the_index(self):
        status, out = post(self.base + "/api/play/run", {"run": "random-search", "c": "pinch-6-6"})
        self.assertEqual(status, 200)
        index = self.get("/api/play/attempts?c=pinch-6-6")[1]
        self.assertEqual(([a["id"] for a in index["attempts"]], index["best"], index["attempts"][0]["source"]["client"]), ([out["attempt"]], out["attempt"], "web-play"))

    def test_the_chat_and_the_connection_check_are_reachable_from_the_page(self):
        ref = next(c for c in challenge.builtin()["challenges"] if c["id"] == "pinch-2-1")["ref"]
        status, out = post(self.base + "/api/chat", {"body": "http-agent", "message": "Explain", "challenge": ref, "intent": "explain"})
        self.assertEqual((status, out["action"]["type"], out["action"]["intent"], out["action"]["challenge"]), (200, "physics", "explain", ref))
        status, got = self.get("/api/connect/check?client=claude-code")
        self.assertEqual((status, got["client"], [s["id"] for s in got["steps"]]), (200, "claude-code", ["installed", "configured", "starts", "connected", "can_execute"]))
        self.assertFalse(got["can_execute"])   # nothing is configured in the settings this server reads
        self.assertEqual(self.get("/api/connect/check?client=emacs")[0], 400)


if __name__ == "__main__":
    unittest.main()

