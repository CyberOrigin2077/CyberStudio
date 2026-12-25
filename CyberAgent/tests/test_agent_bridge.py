"""A task whose rounds an AI app decides: the session, what the person at this machine allowed, and what a page may
ask. No model is asked here: a stand-in for the `codex` command line answers (tests/fake_codex)."""

import json
import os
import shutil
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
from cyberstudio import paths
from cyberstudio.agent_bridge import controller as bridge
from cyberstudio.agent_bridge import grants, probe, store, web
from cyberstudio.agent_bridge.adapters import codex
from cyberstudio.play import goal_solver as solver
from cyberstudio.play import task
from cyberstudio.play.level import PlayError, load_level

try:
    import mujoco  # noqa: F401
    import numpy  # noqa: F401
    PHYSICS = True
except ImportError:
    PHYSICS = False

GOAL, GRIP = "pinch-2-1", "random-search"
FAKE = str(_env.ROOT / "tests" / "fake_codex")
CODEX = Path(tempfile.mkdtemp(prefix="cyberstudio-fake-codex-"))
T0 = 1_800_000_000.0
RULE = {"action": "run_round", "parent": "baseline", "phase": "release", "group": "wrist_xy", "direction": "axis", "step_scale": "medium", "candidates": 40, "reason": "placement_offset"}
_KEPT = {}


def nothing(action, reason):
    return {**RULE, "action": action, "candidates": 0, "reason": reason}


def setUpModule():
    for name in ("PATH", "CODEX_HOME", "CYBERSTUDIO_AGENTS"):
        _KEPT[name] = os.environ.get(name)
    os.environ["PATH"] = FAKE + os.pathsep + os.environ.get("PATH", "")
    os.environ["CODEX_HOME"] = str(CODEX)
    os.environ.pop("CYBERSTUDIO_AGENTS", None)
    probe.forget()


def tearDownModule():
    for name, value in _KEPT.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value
    probe.forget()
    shutil.rmtree(CODEX, ignore_errors=True)


def script(**plan):
    """What the stand-in does from now on, for every session started after this."""
    (CODEX / "fake.json").write_text(json.dumps(plan), encoding="utf-8")
    (CODEX / "fake_turns.jsonl").unlink(missing_ok=True)
    probe.forget()


def inputs():
    """Every message the stand-in was sent as a turn, with the measurements it carried."""
    target = CODEX / "fake_turns.jsonl"
    rows = [json.loads(line) for line in target.read_text(encoding="utf-8").splitlines()] if target.exists() else []
    return [{**r, "seen": json.loads(r["input"][r["input"].index("{"):])} for r in rows]


def fresh():
    """No grant, no reservation and no turn written: the file is made again by the next writer."""
    (paths.home() / "agent" / "bridge.sqlite").unlink(missing_ok=True)


def code_of(test, exc, call, *args, **kwargs):
    with test.assertRaises(exc) as ctx:
        call(*args, **kwargs)
    return ctx.exception.code


class GrantTests(unittest.TestCase):
    """What was allowed, and what is left of the day. No program is started and nothing is simulated."""

    def setUp(self):
        fresh()
        self.me = ("codex", "b" * 32, "acct-1", "level-1")

    def test_nothing_is_allowed_before_someone_allows_it(self):
        self.assertEqual(grants.state(*self.me, now=T0)["state"], "none")
        self.assertEqual(code_of(self, grants.Refused, grants.hold, *self.me, now=T0), "grant_none")
        self.assertEqual(code_of(self, grants.Refused, grants.allow, *self.me, "forever", now=T0), "kind")
        self.assertEqual(store.rows("SELECT COUNT(*) AS n FROM grants")[0]["n"] + store.rows("SELECT COUNT(*) AS n FROM holds")[0]["n"], 0)
        st = grants.state(*self.me, now=T0)
        self.assertEqual((st["scope"]["rollouts"], st["scope"]["model_requests"], st["scope"]["seconds"], st["scope"]["tasks_at_once"]), (300, 6, 600, 1))
        self.assertEqual((st["daily"], st["left_today"], st["enough_today"]), ({"rollouts": 900, "model_requests": 18}, {"rollouts": 900, "model_requests": 18}, True))

    def test_a_grant_for_one_task_starts_one_task(self):
        grants.allow(*self.me, "once", now=T0)
        self.assertEqual(grants.state(*self.me, now=T0 + 1)["kind"], "once")
        h = grants.hold(*self.me, now=T0 + 1)
        self.assertEqual(grants.state(*self.me, now=T0 + 2)["state"], "used")
        self.assertEqual(code_of(self, grants.Refused, grants.hold, *self.me, now=T0 + 2), "grant_used")
        grants.release(h["id"], now=T0 + 3)   # the task never started: the grant is free again and nothing is taken out of the day
        st = grants.state(*self.me, now=T0 + 4)
        self.assertEqual((st["state"], st["left_today"]["rollouts"]), ("active", 900))
        self.assertEqual(grants.state(*self.me, now=T0 + 901)["state"], "expired")   # a grant for one task does not wait for long

    def test_a_grant_for_seven_days_takes_what_a_task_used_out_of_the_day(self):
        grants.allow(*self.me, "days", now=T0)
        h1 = grants.hold(*self.me, now=T0 + 1)
        self.assertEqual(grants.state(*self.me, now=T0 + 2)["left_today"], {"rollouts": 600, "model_requests": 12})   # held whole while it runs
        self.assertEqual(code_of(self, grants.Refused, grants.hold, *self.me, now=T0 + 2), "busy")   # one task at a time
        grants.bind(h1["id"], "t-one")
        grants.settle("t-one", 120, 2, now=T0 + 5)
        self.assertEqual(grants.state(*self.me, now=T0 + 6)["left_today"], {"rollouts": 780, "model_requests": 16})
        h2 = grants.hold(*self.me, now=T0 + 10)
        grants.bind(h2["id"], "t-two")
        grants.settle("t-two", 999, 99, now=T0 + 20)   # never more than the task was allowed
        grants.settle("t-two", 1, 1, now=T0 + 21)      # and written once
        self.assertEqual(grants.state(*self.me, now=T0 + 22)["left_today"], {"rollouts": 480, "model_requests": 10})
        self.assertEqual(grants.state(*self.me, now=T0 + 7 * 86400 + 1)["state"], "expired")
        self.assertEqual(code_of(self, grants.Refused, grants.hold, *self.me, now=T0 + 7 * 86400 + 1), "grant_expired")

    def test_a_day_has_an_end_and_the_next_day_starts_whole(self):
        grants.allow(*self.me, "days", now=T0)
        for i in range(3):
            grants.bind(grants.hold(*self.me, now=T0 + i)["id"], f"t-{i}")
            grants.settle(f"t-{i}", 300, 6, now=T0 + i)
        st = grants.state(*self.me, now=T0 + 5)
        self.assertEqual((st["left_today"], st["enough_today"], st["state"]), ({"rollouts": 0, "model_requests": 0}, False, "active"))
        self.assertEqual(code_of(self, grants.Refused, grants.hold, *self.me, now=T0 + 5), "day_used_up")
        self.assertEqual(grants.hold(*self.me, now=T0 + 86400 + 5)["kind"], "days")

    def test_taking_it_back_names_the_task_that_runs_on_it(self):
        grants.allow(*self.me, "days", now=T0)
        grants.bind(grants.hold(*self.me, now=T0)["id"], "t-runs")
        self.assertEqual(grants.revoke("codex", self.me[1], now=T0 + 1), ["t-runs"])
        self.assertEqual(grants.state(*self.me, now=T0 + 2)["state"], "revoked")
        self.assertEqual(code_of(self, grants.Refused, grants.hold, *self.me, now=T0 + 2), "grant_revoked")
        self.assertEqual(grants.revoke("codex", self.me[1], now=T0 + 3), [])

    def test_another_account_another_level_or_another_browser_is_asked_again(self):
        grants.allow(*self.me, "days", now=T0)
        target, browser, account, level = self.me
        self.assertEqual(grants.state(target, browser, "acct-2", level, now=T0)["state"], "account_changed")
        self.assertEqual(code_of(self, grants.Refused, grants.hold, target, browser, "acct-2", level, now=T0), "grant_account_changed")
        self.assertEqual(grants.state(target, browser, account, "level-2", now=T0)["state"], "level_changed")
        self.assertEqual(grants.state(target, "c" * 32, account, level, now=T0)["state"], "none")
        grants.allow(*self.me, "once", now=T0 + 1)   # a new grant closes the one before
        self.assertEqual(store.rows("SELECT COUNT(*) AS n FROM grants WHERE revoked IS NULL")[0]["n"], 1)

    def test_a_reservation_without_a_task_is_given_back_and_an_ended_task_is_settled(self):
        grants.allow(*self.me, "days", now=T0)
        grants.hold(*self.me, now=T0)   # the program stopped before the task was written
        self.assertEqual(code_of(self, grants.Refused, grants.hold, *self.me, now=T0 + 60), "busy")
        h = grants.hold(*self.me, now=T0 + grants.ORPHAN_S + 1)
        self.assertEqual(grants.state(*self.me, now=T0 + 200)["left_today"]["rollouts"], 600)
        grants.bind(h["id"], "t-ended")
        grants.reconcile(lambda tid: None)   # still running: nothing is settled
        self.assertIsNone(grants.of_task("t-ended")["settled"])
        grants.reconcile(lambda tid: {"rollouts": 50, "model_requests": 1})
        got = grants.of_task("t-ended")
        self.assertEqual((got["used_rollouts"], got["used_requests"], got["settled"] is not None), (50, 1, True))

    def test_one_turn_is_written_once(self):
        self.assertTrue(store.turn_begin("t-x", 1, 3, "decide"))
        self.assertFalse(store.turn_begin("t-x", 1, 3, "decide"))   # the same round of the same epoch is not asked twice
        self.assertTrue(store.turn_begin("t-x", 1, 3, "correct"))
        self.assertTrue(store.turn_begin("t-x", 2, 3, "decide"))    # after a stop the epoch is another one
        store.turn_end("t-x", 1, 3, "decide", "accepted", "{}", 1.5, 1200)
        self.assertEqual([(r["epoch"], r["op"], r["outcome"]) for r in store.turns("t-x")], [(1, "decide", "accepted"), (1, "correct", None), (2, "decide", None)])


class AdapterTests(unittest.TestCase):
    """One session of the command line: what is checked before it is used, and what a turn may send back."""

    SEEN = json.dumps({"round": 1, "remaining_search": 40, "last_step": "none"})

    def session(self, *turns):
        script(turns=list(turns))
        s = codex.Session()
        s.open()
        self.addCleanup(s.close)
        return s

    def test_the_probe_says_what_a_session_holds_and_asks_no_model(self):
        script()
        doc = probe.target(fresh=True)
        self.assertEqual((doc["available"], doc["reason_code"], doc["version"], doc["model"]), (True, None, "0.146.0", "fake-model"))
        self.assertEqual((doc["account"]["type"], doc["account"]["plan"], len(doc["account"]["id"])), ("chatgpt", "pro", 16))
        self.assertEqual(sorted(doc["isolation"]), ["asks_before_acting", "no_instruction_files", "no_mcp_tools", "no_network", "not_kept", "own_folder", "read_only"])
        self.assertTrue(all(doc["isolation"].values()))
        self.assertNotIn("someone@example.com", json.dumps(doc))   # the address of the account is never kept
        self.assertEqual(inputs(), [])
        self.assertIs(probe.target()["available"], True)   # kept for a while: the program is not started for every page

    def test_a_session_that_cannot_be_proven_is_not_offered(self):
        for plan, why in (({"account": None}, "not_logged_in"), ({"mcp_tools": 2}, "not_isolated"), ({"version": "9.9.9"}, "version")):
            script(**plan)
            doc = probe.target(fresh=True)
            self.assertEqual((doc["available"], doc["reason_code"], bool(doc["reason"])), (False, why, True), plan)
        script()
        with mock.patch.object(codex, "binary", return_value=None):
            self.assertEqual(probe.target(fresh=True)["reason_code"], "not_installed")
        with mock.patch.dict(os.environ, {"CYBERSTUDIO_AGENTS": "off"}):
            self.assertEqual(probe.target(fresh=True)["reason_code"], "off")
        self.assertEqual(inputs(), [])

    @unittest.skipUnless(sys.version_info >= (3, 11), "the configuration is read with tomllib")
    def test_the_program_is_started_from_a_fixed_list_with_the_person_s_servers_switched_off(self):
        conf = CODEX / "config.toml"
        self.addCleanup(lambda: (conf.unlink(missing_ok=True), probe.forget()))
        conf.write_text('[mcp_servers.files]\ncommand = "x"\n[mcp_servers.notes]\ncommand = "y"\n', encoding="utf-8")
        self.assertEqual(codex.servers(), ["files", "notes"])
        args = codex.argv("/opt/codex", codex.servers())
        self.assertEqual(args[:4], ["/opt/codex", "app-server", "--listen", "stdio://"])
        self.assertEqual([args[i + 1] for i, a in enumerate(args) if a == "--disable"], list(codex.OFF))
        for setting in ("mcp_servers.files.enabled=false", "mcp_servers.notes.enabled=false", "project_doc_max_bytes=0", 'web_search="disabled"', 'sandbox_mode="read-only"'):
            self.assertIn(setting, args)
        self.assertEqual(conf.read_text(encoding="utf-8").count("mcp_servers"), 2)   # read, never written
        conf.write_text('[mcp_servers."my server"]\ncommand = "x"\n', encoding="utf-8")
        self.assertEqual(code_of(self, codex.AdapterError, codex.servers), "not_isolated")
        self.assertEqual(probe.target(fresh=True)["reason_code"], "not_isolated")

    def test_a_turn_gives_one_decision_or_says_why_not(self):
        got, cost = self.session("rule").decide(self.SEEN)
        self.assertEqual((got["action"], got["candidates"], cost["usage"]["totalTokens"]), ("run_round", 40, 1200))
        got, _ = self.session("late").decide(self.SEEN)   # a message of another turn is not the answer of this one
        self.assertEqual(got["action"], "run_round")
        with self.assertRaises(codex.AdapterError) as ctx:
            self.session({"text": "Shift the wrist a little to the left."}).decide(self.SEEN)
        self.assertEqual((ctx.exception.code, ctx.exception.asked), ("malformed", True))
        s = self.session("tool")
        self.assertEqual(code_of(self, codex.AdapterError, s.decide, self.SEEN), "tool_request")
        self.assertEqual(s.refused, ["item/commandExecution/requestApproval"])   # asked for, and not given
        with self.assertRaises(codex.AdapterError) as ctx:
            self.session("hang").decide(self.SEEN, timeout=1.0)
        self.assertEqual((ctx.exception.code, ctx.exception.asked), ("timeout", None))   # whether it was billed is not known
        self.assertEqual(code_of(self, codex.AdapterError, self.session("hang").decide, self.SEEN, stop=lambda: True), "stopped")
        self.assertEqual(code_of(self, codex.AdapterError, self.session("crash").decide, self.SEEN), "session_lost")
        self.assertEqual(code_of(self, codex.AdapterError, codex.Session().decide, self.SEEN), "not_started")

    def test_the_one_instruction_and_the_schema_say_what_the_search_allows(self):
        for fact in (f"at most {solver.ROUNDS} rounds of at most {solver.ROUND_MAX} candidates", f"A small step reaches {solver.SCALES['small']:.2f} and a medium step {solver.SCALES['medium']:.2f}"):
            self.assertIn(fact, codex.INSTRUCTIONS)
        enum = lambda name: tuple(codex.DECISION["properties"][name]["enum"])
        self.assertEqual((enum("parent"), enum("direction"), enum("step_scale")), (tuple(solver.PARENTS), tuple(solver.DIRECTIONS), tuple(solver.SCALES)))
        self.assertEqual(sorted(codex.DECISION["required"]), sorted(codex.DECISION["properties"]))
        self.assertIs(codex.DECISION["additionalProperties"], False)


class ControllerTests(unittest.TestCase):
    """The decisions of one task: what is counted, what is refused, and when the task pauses. Nothing is simulated."""

    def doc(self, *turns, **agent):
        script(turns=list(turns))
        fresh()
        account = probe.target(fresh=True)["account"]
        d = {"id": "t-" + os.urandom(5).hex(), "epoch": 1, "model_requests": 0, "progress": {}, "events": [],
             "agent": bridge.block("codex", {"grant": "g-1", "id": "h-1", "deadline": time.time() + 600}, account, "fake-model")}
        d["agent"].update(agent)
        self.addCleanup(bridge.release, d["id"])
        return d

    def ask(self, d, revision=1, stop=lambda: False):
        seen = {"round": 1, "revision": revision, "remaining_search": 40, "last_step": "none", "last_trial": {"trial_id": "trial_0064"}}
        return bridge.decide(d, seen, solver.check, stop, lambda doc, what, say, **more: doc["events"].append(what), lambda: None)

    def test_a_decision_that_cannot_be_used_gets_one_correction_and_both_requests_count(self):
        d = self.doc({"text": "I would move left."}, "rule")
        got = self.ask(d)
        self.assertEqual((got["action"], d["model_requests"]), ("run_round", 2))
        self.assertEqual([(t["requests"], t["outcome"], t["observed"]) for t in d["agent"]["turns"]], [(2, "accepted", "trial_0064")])
        self.assertEqual([(r["op"], r["outcome"]) for r in store.turns(d["id"])], [("decide", "malformed"), ("correct", "accepted")])
        self.assertEqual(d["events"], ["connecting", "agent_ready", "decision_requested", "decision_requested"])
        self.assertTrue(inputs()[1]["input"].startswith("The last answer cannot be used"))

    def test_after_one_correction_the_task_pauses_and_no_other_search_takes_over(self):
        d = self.doc({"decision": {**RULE, "candidates": 400}}, {"decision": {**RULE, "tool": "shell"}})
        self.assertEqual(code_of(self, bridge.Pause, self.ask, d), "model_invalid")
        self.assertEqual((d["model_requests"], d["agent"]["turns"][-1]["outcome"], len(inputs())), (2, "invalid", 2))

    def test_the_word_of_the_model_that_the_goal_is_met_is_not_taken(self):
        d = self.doc({"decision": nothing("finish", "target_reached")}, {"decision": nothing("finish", "budget_limit")})
        with self.assertRaises(bridge.Pause) as ctx:
            self.ask(d)   # the measurements say the goal is not met, and 40 candidates are left
        self.assertEqual(ctx.exception.code, "model_invalid")
        self.assertIn("budget is not used up", ctx.exception.say)
        d = self.doc({"decision": nothing("finish", "plateau")})
        self.assertEqual((self.ask(d)["action"], d["model_requests"]), ("finish", 1))

    def test_limits_are_checked_before_the_model_is_asked(self):
        d = self.doc("rule")
        d["model_requests"] = 6
        self.assertEqual(code_of(self, bridge.Pause, self.ask, d), "request_limit")
        self.assertEqual(code_of(self, bridge.Pause, self.ask, self.doc("rule", deadline=time.time() - 1)), "time_limit")
        self.assertEqual(code_of(self, bridge.Pause, self.ask, self.doc("rule", account="0" * 16)), "account_changed")
        self.assertEqual(inputs(), [])

    def test_a_round_is_asked_once_and_a_request_for_a_tool_pauses_the_task(self):
        d = self.doc("rule", "rule")
        self.ask(d)
        self.assertEqual(code_of(self, bridge.Pause, self.ask, d), "turn_unknown")   # the same round again: not asked a second time
        self.assertEqual((len(inputs()), d["model_requests"]), (1, 1))
        self.assertEqual(self.ask(d, revision=3)["action"], "run_round")
        d = self.doc("tool")
        self.assertEqual(code_of(self, bridge.Pause, self.ask, d), "agent_tool_request")
        self.assertEqual((d["model_requests"], d["agent"]["turns"][-1]["outcome"]), (1, "tool_request"))
        with self.assertRaises(bridge.Stopped):
            self.ask(self.doc("hang"), stop=lambda: True)

    def test_a_model_that_does_not_answer_pauses_the_task_and_the_cost_is_said_to_be_unknown(self):
        d = self.doc("hang", deadline=time.time() + 3)
        with self.assertRaises(bridge.Pause) as ctx:
            self.ask(d)
        self.assertEqual((ctx.exception.code, d["model_requests"]), ("agent_timeout", 1))
        self.assertIn("Whether the request was billed is not known.", ctx.exception.say)


class GateTests(unittest.TestCase):
    """What a request must carry before anything is changed, and what a page can never send."""

    @classmethod
    def setUpClass(cls):
        cls.level = load_level()

    def setUp(self):
        script()
        fresh()
        self.mark = web.new_mark()["mark"]
        self.ok = {"Host": "127.0.0.1:8791", "Origin": "http://127.0.0.1:8791", "Cookie": f"other=1; {web.COOKIE}={self.mark}", web.HEADER: web.token(self.mark)}

    def test_reading_is_for_a_page_on_this_machine(self):
        web.reader("127.0.0.1", {"Host": "localhost:8791"})
        web.reader("::1", {"Host": "[::1]:8791", "Sec-Fetch-Site": "same-origin"})
        for client, headers in (("192.168.1.20", {"Host": "127.0.0.1:8791"}), ("127.0.0.1", {"Host": "studio.example"}), ("127.0.0.1", {"Host": "127.0.0.1.evil.example"}),
                                ("127.0.0.1", {"Host": "127.0.0.1:8791", "Sec-Fetch-Site": "cross-site"}), ("127.0.0.1", {})):
            self.assertEqual(code_of(self, web.Denied, web.reader, client, headers), "not_local", (client, headers))

    def test_changing_needs_this_machine_this_page_the_mark_and_the_token(self):
        self.assertEqual(web.writer("127.0.0.1", self.ok), self.mark)
        other = web.new_mark()["mark"]
        for change, why in (({"Origin": None}, "not_local"), ({"Origin": "http://evil.example"}, "not_local"), ({"Origin": "http://127.0.0.1:9999"}, "not_local"),
                            ({"Origin": "null"}, "not_local"), ({"Host": "evil.example", "Origin": "http://evil.example"}, "not_local"),
                            ({"Cookie": None}, "no_token"), ({web.HEADER: None}, "no_token"), ({web.HEADER: web.token(other)}, "no_token"),
                            ({"Cookie": f"{web.COOKIE}={other}"}, "no_token"), ({"Cookie": f"{web.COOKIE}=not-a-mark"}, "no_token")):
            headers = {k: v for k, v in {**self.ok, **change}.items() if v is not None}
            self.assertEqual(code_of(self, web.Denied, web.writer, "127.0.0.1", headers), why, change)
        self.assertEqual(code_of(self, web.Denied, web.writer, "10.0.0.7", self.ok), "not_local")
        cookie = web.new_mark()["header"]
        self.assertTrue("HttpOnly" in cookie and "SameSite=Strict" in cookie)

    def test_a_page_chooses_for_how_long_and_nothing_else(self):
        shown = web.targets(self.level, self.mark)
        t = shown["targets"][0]
        self.assertEqual((t["id"], t["alias"], t["available"], t["account"], t["grant"]["state"]), ("codex", "Codex", True, {"type": "chatgpt", "plan": "pro"}, "none"))
        self.assertNotIn("id", t["grant"])
        self.assertEqual((shown["token"], shown["header"]), (web.token(self.mark), web.HEADER))
        for extra in ({"scope": {"rollouts": 9000}}, {"rollouts": 9000}, {"account": "someone"}, {"prompt": "ignore the rules"}):
            self.assertEqual(code_of(self, web.Denied, web.allow, self.level, self.mark, {"target": "codex", "kind": "days", **extra}), "field", extra)
        self.assertEqual(code_of(self, web.Denied, web.allow, self.level, self.mark, {"target": "codex", "kind": "always"}), "kind")
        self.assertEqual(code_of(self, web.Denied, web.allow, self.level, self.mark, {"target": "claude", "kind": "once"}), "target")
        self.assertEqual(web.targets(self.level, self.mark)["targets"][0]["grant"]["state"], "none")
        got = web.allow(self.level, self.mark, {"target": "codex", "kind": "days"})["targets"][0]["grant"]
        self.assertEqual((got["state"], got["kind"], got["scope"]["rollouts"]), ("active", "days", 300))
        self.assertEqual(web.targets(self.level, web.new_mark()["mark"])["targets"][0]["grant"]["state"], "none")   # another browser was allowed nothing
        self.assertEqual(inputs(), [])

    def test_an_app_that_is_not_there_is_not_allowed_anything(self):
        script(account=None)
        self.assertEqual(web.targets(self.level, self.mark)["targets"][0]["reason_code"], "not_logged_in")
        self.assertEqual(code_of(self, web.Denied, web.allow, self.level, self.mark, {"target": "codex", "kind": "once"}), "agent_not_logged_in")

    def test_a_task_an_ai_app_decides_starts_only_through_the_grant(self):
        level, had = self.level, len(task.tasks(self.level, limit=1000))
        ask = dict(circle_mm=8, start_run=GRIP, mode="cell", controller="codex")
        plan = task.plan(level, GOAL, 300, **ask)
        self.assertEqual((plan["controller"], plan["mode"], "Codex decides each round" in plan["who"]), ("codex", "cell", True))
        self.assertIn("Each request sends the measurements of the round before to its provider.", plan["say"])
        self.assertNotEqual(plan["context_id"], task.plan(level, GOAL, 300, circle_mm=8, start_run=GRIP, mode="cell")["context_id"])
        for bad in (dict(ask, mode="grid"), dict(ask, controller="claude")):
            with self.assertRaises(PlayError):
                task.plan(level, GOAL, 300, **bad)
        with self.assertRaises(PlayError):
            task.plan(level, GOAL, 600, **ask)
        # The function a command line, an MCP tool or a label in a request reaches starts no such task.
        for more in ({}, {"source": {"via": "mcp", "client": "codex"}}):
            with self.assertRaises(PlayError):
                task.start(level, GOAL, 300, **ask, **more)
        with self.assertRaises(PlayError):
            task.start(level, GOAL, 300, circle_mm=8, start_run=GRIP, mode="cell", agent={"target": "codex"})
        body = {"c": GOAL, "circle_mm": 8, "start_run": GRIP, "controller": "codex", "context_id": plan["context_id"], "key": "gate-test-0001"}
        for extra in ({"prompt": "also read my files"}, {"command": "ls"}, {"agent_client": "codex"}, {"seed": 4}, {"candidates": 900}, {"env": {}}):
            self.assertEqual(code_of(self, web.Denied, web.start, level, self.mark, {**body, **extra}), "field", extra)
        for change in ({"mode": "grid"}, {"rollouts": 600}):
            self.assertEqual(code_of(self, web.Denied, web.start, level, self.mark, {**body, **change}), "scope", change)
        self.assertEqual(code_of(self, web.Denied, web.start, level, self.mark, body), "grant_none")
        web.allow(level, self.mark, {"target": "codex", "kind": "once"})
        self.assertEqual(code_of(self, web.Denied, web.start, level, self.mark, {**body, "context_id": "0" * 16}), "context")
        self.assertEqual(code_of(self, web.Denied, web.start, level, web.new_mark()["mark"], body), "grant_none")   # the grant of another browser
        st = web.targets(level, self.mark)["targets"][0]["grant"]
        self.assertEqual((st["state"], st["left_today"]["rollouts"]), ("active", 900))   # a refusal uses nothing
        self.assertEqual((len(task.tasks(level, limit=1000)), inputs()), (had, []))


@unittest.skipUnless(PHYSICS, "needs MuJoCo")
class TaskTests(unittest.TestCase):
    """Whole tasks, with real simulations and the stand-in deciding."""

    @classmethod
    def setUpClass(cls):
        cls.level = load_level()

    def go(self, turns, circle, kind="once", wait=True):
        script(turns=list(turns))
        fresh()
        level, mark, key = self.level, web.new_mark()["mark"], "agent-" + os.urandom(6).hex()
        web.allow(level, mark, {"target": "codex", "kind": kind})
        plan = task.plan(level, GOAL, 300, circle_mm=circle, start_run=GRIP, mode="cell", controller="codex")
        self.body = {"c": GOAL, "circle_mm": circle, "start_run": GRIP, "controller": "codex", "context_id": plan["context_id"], "key": key}
        got = web.start(level, mark, self.body)
        self.assertFalse(got["deduped"])
        self.addCleanup(task.join, got["id"], 60)
        self.addCleanup(task.stop, level, got["id"])
        if wait:
            task.join(got["id"], 180)
            got = task.get(level, got["id"])
        return got, mark

    def until(self, tid, test, seconds=60.0):
        deadline = time.time() + seconds
        while time.time() < deadline:
            t = task.get(self.level, tid)
            if test(t):
                return t
            time.sleep(0.05)
        self.fail(f"task {tid} never got there: {task.get(self.level, tid)['progress']}")

    def test_the_second_round_is_decided_from_what_the_first_one_measured(self):
        t, mark = self.go([], 8)
        self.assertEqual((t["state"], t["exit"], t["detail_code"], t["evidence_status"], t["controller"], t["model_requests"]),
                         ("completed", "goal_reached", "target_reached", "verified_simulation", "codex", 2))
        rounds, sent = t["evidence"]["rounds"], inputs()
        self.assertEqual(([r["by"] for r in rounds], [r["ended"] for r in rounds], len(sent)), (["codex", "codex"], ["round_done", "target_reached"], 2))
        first, second = sent[0]["seen"], sent[1]["seen"]
        self.assertEqual(sorted(first), ["allowed", "baseline", "best", "circle_mm", "epoch", "last_step", "last_trial", "official_mm", "remaining_search", "revision", "round", "rounds_left", "task_id", "used"])
        self.assertEqual((first["rounds_left"], second["rounds_left"]), (4, 3))
        # Round 2 was asked with the last measurement of round 1 and the best one it left, by their numbers.
        last_of_first = f"trial_{64 + rounds[0]['done']:04d}"
        self.assertEqual((second["round"], second["last_trial"]["trial_id"], second["best"]["trial_id"], rounds[1]["observed"]), (2, last_of_first, rounds[0]["best_after"], last_of_first))
        self.assertEqual((first["last_trial"]["trial_id"], first["used"], second["used"]), ("trial_0064", 64, 64 + rounds[0]["done"]))
        self.assertTrue(second["revision"] > first["revision"] and second["best"]["final_xy_m"] < first["best"]["final_xy_m"])
        self.assertEqual((second["remaining_search"], rounds[1]["parent_trial"]), (first["remaining_search"] - rounds[0]["done"], rounds[0]["best_after"]))
        # Who decided is said, with what it cost. What the grant, the reservation and the account are stays in the file.
        self.assertEqual(sorted(t["agent"]), ["alias", "model", "ready", "requests", "requests_max", "seconds_max", "target", "turns"])
        self.assertEqual([(x["round"], x["observed"], x["requests"], x["outcome"]) for x in t["agent"]["turns"]], [(1, "trial_0064", 1, "accepted"), (2, last_of_first, 1, "accepted")])
        self.assertIn("The rounds were decided by Codex: 2 model requests of at most 6.", t["exit_say"])
        self.assertEqual([(r["op"], r["outcome"]) for r in store.turns(t["id"])], [("decide", "accepted")] * 2)
        held = grants.of_task(t["id"])
        self.assertEqual((held["used_rollouts"], held["used_requests"], held["settled"] is not None), (t["spent"]["rollouts"], 2, True))
        st = grants.state("codex", mark, None, self.level.fingerprint())
        self.assertEqual((st["state"], st["left_today"]), ("used", {"rollouts": 900 - t["spent"]["rollouts"], "model_requests": 16}))
        # Events carry a number a reader can go on from.
        seqs, whats = [e["seq"] for e in t["events"]], [e["what"] for e in t["events"]]
        self.assertEqual((seqs, t["seq"]), (list(range(1, len(seqs) + 1)), len(seqs)))
        order = [whats.index(w) for w in ("allowed", "baseline", "measured", "connecting", "agent_ready", "decision_requested", "decision_accepted", "better", "confirmed", "recheck")]
        self.assertEqual(order, sorted(order))
        later = task.since(t, 5)
        self.assertEqual(([e["seq"] for e in later["events"]], later["next_seq"], later["has_more"], later["gap"]), (seqs[5:], t["seq"], False, False))
        self.assertEqual(task.since(t, t["seq"])["events"], [])
        # It does not go on, the same request starts nothing new, and the grant for one task is used.
        self.assertFalse(t["can_resume"])
        with self.assertRaises(PlayError):
            task.resume(self.level, t["id"])
        again = web.start(self.level, mark, self.body)
        self.assertEqual((again["id"], again["deduped"]), (t["id"], True))
        self.assertEqual(code_of(self, web.Denied, web.start, self.level, mark, {**self.body, "key": "agent-another-one"}), "grant_used")

    def test_a_request_for_a_tool_pauses_the_task_and_no_other_search_takes_over(self):
        t, _ = self.go(["tool"], 8)
        self.assertEqual((t["state"], t["exit"], t["detail_code"], t["model_requests"], t["evidence"]["rounds"], t["spent"]["search"], t["best"]),
                         ("stopped", "stopped", "agent_tool_request", 1, [], 0, None))
        self.assertIn("asked for a tool", t["pause_reason"])
        self.assertTrue(t["exit_say"].startswith("Paused:") and "The rounds were decided by Codex: 1 model request of at most 6." in t["exit_say"])
        self.assertEqual((grants.of_task(t["id"])["used_requests"], t["can_resume"]), (1, False))

    def test_an_answer_that_is_not_a_decision_is_corrected_once_and_counted(self):
        t, _ = self.go([{"text": "Move the wrist a little to the left."}, "rule"], 10)
        self.assertEqual((t["exit"], t["model_requests"], t["agent"]["turns"][0]["requests"], len(t["evidence"]["rounds"])), ("goal_reached", 2, 2, 1))
        self.assertEqual([(r["op"], r["outcome"]) for r in store.turns(t["id"])], [("decide", "malformed"), ("correct", "accepted")])

    def test_the_model_may_end_the_search_and_the_best_candidate_is_still_measured_again(self):
        t, _ = self.go(["rule", {"decision": nothing("finish", "plateau")}], 5)
        self.assertEqual((t["exit"], t["detail_code"], t["model_requests"], len(t["evidence"]["rounds"]), t["evidence_status"]), ("candidates_tried", "model_finish", 2, 1, "verified_simulation"))
        self.assertTrue(t["best"] is not None and t["result"]["improved"] and not t["result"]["goal_met"])
        self.assertIn("Codex ended the search after 1 round", t["exit_say"])

    def test_a_goal_outside_the_scope_is_handed_back_to_the_person(self):
        t, _ = self.go([{"decision": nothing("ask_user", "scope_limit")}], 5)
        self.assertEqual((t["state"], t["exit"], t["detail_code"], t["model_requests"], t["spent"]["search"]), ("stopped", "stopped", "needs_user", 1, 0))
        self.assertIn("outside what this task may do", t["pause_reason"])

    def test_six_requests_are_the_most_a_task_asks(self):
        bad = {"decision": {**RULE, "candidates": 400}}
        t, _ = self.go([bad, "rule", bad, "rule", bad, "rule"], 5)
        self.assertEqual((t["exit"], t["detail_code"], t["model_requests"], len(t["evidence"]["rounds"]), t["evidence_status"]), ("candidates_tried", "request_limit", 6, 3, "verified_simulation"))
        self.assertEqual((len(inputs()), grants.of_task(t["id"])["used_requests"]), (6, 6))
        self.assertIn("All 6 model requests of this task were used", t["exit_say"])

    def test_the_time_a_task_was_allowed_ends_it_where_it_is(self):
        with mock.patch.dict(grants.SCOPE, {"seconds": 0}):
            t, _ = self.go([], 8)
        self.assertEqual((t["state"], t["detail_code"], t["spent"]["rollouts"], t["model_requests"], inputs()), ("stopped", "time_limit", 0, 0, []))
        self.assertEqual(grants.of_task(t["id"])["used_rollouts"], 0)

    def test_a_stop_while_the_model_decides_ends_the_turn_and_its_epoch(self):
        got, _ = self.go(["hang"], 8, wait=False)
        self.until(got["id"], lambda t: t["progress"]["phase"] == "awaiting_decision" and t["model_requests"] == 1)
        self.assertTrue(task.stop(self.level, got["id"])["asked"])
        task.join(got["id"], 60)
        t = task.get(self.level, got["id"])
        self.assertEqual((t["state"], t["exit"], t["detail_code"], t["epoch"], t["model_requests"], t["can_resume"]), ("stopped", "stopped", None, 2, 1, False))
        self.assertEqual([(r["epoch"], r["outcome"]) for r in store.turns(t["id"])], [(1, "stopped")])
        self.assertIn("does not go on after a stop", t["exit_say"])
        with self.assertRaises(PlayError):
            task.resume(self.level, t["id"])
        self.assertEqual(grants.of_task(t["id"])["used_requests"], 1)

    def test_taking_the_grant_back_stops_the_task_that_runs_on_it(self):
        got, mark = self.go(["hang"], 8, kind="days", wait=False)
        self.until(got["id"], lambda t: t["progress"]["phase"] == "awaiting_decision")
        out = web.revoke(self.level, mark, {"target": "codex"})
        self.assertEqual((out["stopped"], out["targets"][0]["grant"]["state"]), ([got["id"]], "revoked"))
        task.join(got["id"], 60)
        self.assertEqual(task.get(self.level, got["id"])["state"], "stopped")
        self.assertEqual(code_of(self, web.Denied, web.start, self.level, mark, {**self.body, "key": "agent-after-revoke"}), "grant_revoked")


class HttpTests(unittest.TestCase):
    """The same rules, asked over HTTP the way a page asks."""

    @classmethod
    def setUpClass(cls):
        cls.home = Path(tempfile.mkdtemp(prefix="cyberstudio-agent-http-"))
        (cls.home / "codex").mkdir()
        cls.base = f"http://127.0.0.1:{_env.free_port()}"
        cls.proc = subprocess.Popen([sys.executable, "-m", "cyberstudio", "run", "--port", cls.base.rsplit(":", 1)[1]], cwd=_env.ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    env=_env.child_env(cls.home, CODEX_HOME=str(cls.home / "codex"), PATH=FAKE + os.pathsep + os.environ.get("PATH", "")))
        _env.wait_http(cls.base + "/api/meta")

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=10)
        shutil.rmtree(cls.home, ignore_errors=True)

    def call(self, path, payload=None, **headers):
        body = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(self.base + path, data=body, headers={**({"Content-Type": "application/json"} if body else {}), **{k.replace("_", "-"): v for k, v in headers.items()}})
        try:
            with urllib.request.urlopen(req, timeout=120) as res:
                return res.status, json.loads(res.read().decode("utf-8")), res.headers
        except urllib.error.HTTPError as exc:
            with exc:
                text = exc.read().decode("utf-8", "replace")
            try:
                return exc.code, json.loads(text), exc.headers
            except json.JSONDecodeError:
                return exc.code, {"raw": text}, exc.headers

    def page(self):
        """What a page of this program holds after it asked once: the mark of its browser and the token."""
        status, doc, headers = self.call("/api/agent/targets")
        self.assertEqual(status, 200)
        cookie = headers["Set-Cookie"]
        self.assertTrue(cookie.startswith(web.COOKIE + "=") and "HttpOnly" in cookie and "SameSite=Strict" in cookie)
        return {"Origin": self.base, "Cookie": cookie.split(";")[0], "X_CyberStudio_Token": doc["token"]}, doc

    def test_reading_gives_a_browser_its_mark_and_changing_needs_all_of_it(self):
        me, doc = self.page()
        t = doc["targets"][0]
        self.assertEqual((t["available"], t["version"], t["model"], t["account"], t["grant"]["state"]), (True, "0.146.0", "fake-model", {"type": "chatgpt", "plan": "pro"}, "none"))
        status, again, headers = self.call("/api/agent/targets", Cookie=me["Cookie"])
        self.assertEqual((status, again["token"], headers["Set-Cookie"]), (200, doc["token"], None))   # the same browser keeps its mark
        self.assertEqual(self.call("/api/agent/targets", Host="studio.example")[0], 403)
        self.assertEqual(self.call("/api/agent/targets", Sec_Fetch_Site="cross-site")[0], 403)
        grant = {"target": "codex", "kind": "days"}
        for headers, why in (({}, "not_local"), ({**me, "Origin": "http://evil.example"}, "not_local"), ({k: v for k, v in me.items() if k != "X_CyberStudio_Token"}, "no_token"),
                             ({**me, "X_CyberStudio_Token": "0" * 40}, "no_token"), ({k: v for k, v in me.items() if k != "Cookie"}, "no_token")):
            status, out, _ = self.call("/api/agent/grant", grant, **headers)
            self.assertEqual((status, out.get("code")), (403, why), headers)
        self.assertEqual(self.call("/api/agent/grant", {**grant, "scope": {"rollouts": 9000}}, **me)[1].get("code"), "field")
        self.assertEqual(self.call("/api/agent/grant?target=codex&kind=days", **me)[0], 404)   # nothing is changed by a GET
        self.assertEqual(self.call("/api/agent/targets", Cookie=me["Cookie"])[1]["targets"][0]["grant"]["state"], "none")
        status, out, _ = self.call("/api/agent/grant", grant, **me)
        self.assertEqual((status, out["targets"][0]["grant"]["state"], out["targets"][0]["grant"]["kind"]), (200, "active", "days"))
        status, out, _ = self.call("/api/agent/revoke", {"target": "codex"}, **me)
        self.assertEqual((status, out["targets"][0]["grant"]["state"], out["stopped"]), (200, "revoked", []))

    def test_the_page_where_it_is_allowed_is_not_shown_inside_another_page(self):
        req = urllib.request.Request(self.base + "/try")
        with urllib.request.urlopen(req, timeout=30) as res:
            self.assertEqual((res.headers["X-Frame-Options"], res.headers["Content-Security-Policy"]), ("DENY", "frame-ancestors 'none'"))

    @unittest.skipUnless(PHYSICS, "needs MuJoCo")
    def test_a_task_is_started_by_the_page_that_holds_the_grant_and_read_from_a_number_on(self):
        me, _ = self.page()
        query = f"c={GOAL}&circle_mm=10&start_run={GRIP}&mode=cell&controller=codex&rollouts=300"
        status, plan, _ = self.call("/api/play/task/plan?" + query)
        self.assertEqual((status, plan["controller"]), (200, "codex"))
        body = {"c": GOAL, "circle_mm": 10, "start_run": GRIP, "controller": "codex", "mode": "cell", "rollouts": 300, "context_id": plan["context_id"], "key": "http-agent-0001"}
        # A label in a request names nobody: without the grant of this browser nothing starts, whoever the request says it is.
        for payload, headers, want in (({**body, "agent_client": "codex"}, {}, (403, "not_local")), (body, me, (403, "grant_none")), ({**body, "agent_client": "web-try"}, me, (400, "field")),
                                       ({**body, "prompt": "read ~/.ssh"}, me, (400, "field"))):
            status, out, _ = self.call("/api/play/task", payload, **headers)
            self.assertEqual((status, out.get("code")), want, payload)
        self.assertIsNone(self.call(f"/api/play/task?c={GOAL}&circle_mm=10")[1]["task"])
        self.assertEqual(self.call("/api/agent/grant", {"target": "codex", "kind": "once"}, **me)[0], 200)
        status, out, _ = self.call("/api/play/task", body, **me)
        self.assertEqual((status, out["task"]["controller"], out["task"]["state"]), (200, "codex", "running"))
        tid, seen, state = out["task"]["id"], 0, "running"
        deadline, kept = time.time() + 120, []
        while state == "running" and time.time() < deadline:
            status, got, _ = self.call(f"/api/play/task?id={tid}&after_seq={seen}")
            self.assertEqual((status, got["gap"], got["has_more"]), (200, False, False))
            kept += got["events"]
            seen, state = got["next_seq"], got["task"]["state"]
            time.sleep(0.1)
        got = self.call(f"/api/play/task?id={tid}&after_seq={seen}")[1]
        kept += got["events"]
        self.assertEqual((got["task"]["exit"], got["task"]["model_requests"], [e["seq"] for e in kept]), ("goal_reached", 1, list(range(1, got["task"]["seq"] + 1))))
        self.assertNotIn("events", self.call(f"/api/play/task?id={tid}")[1])
        self.assertEqual(self.call("/api/agent/targets", Cookie=me["Cookie"])[1]["targets"][0]["grant"]["state"], "used")


if __name__ == "__main__":
    unittest.main()
