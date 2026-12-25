"""The interactive session, what the one-shot commands print on a terminal, `doctor` and `completion`."""

import io
import json
import os
import re
import select
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import _env
from cyberstudio import arena, term, tui
from cyberstudio.engine import CYBERHUB_SKILLS, TASK_ID, run_cem_practice
from cyberstudio.report import build_report
from cyberstudio.skillpack import load_hub
from cyberstudio.workspace import PhysicalWorkspace

ESC = "\x1b"
HAS_PTY = hasattr(os, "openpty") and sys.platform != "win32"


def session(script: str, body: str, **options):
    """Run a session in this process on a script of input lines. Returns (exit code, what it printed, the session)."""
    out = io.StringIO()
    s = tui.Session(body=body, stdin=io.StringIO(script), stdout=out, **options)
    return s.run(), out.getvalue(), s


def shell(script: str, *args, home: Path = _env.HOME, **extra) -> subprocess.CompletedProcess:
    """`cyberstudio shell` in another process, with the script on its standard input."""
    return subprocess.run([sys.executable, "-m", "cyberstudio", "shell", *args], input=script, cwd=_env.ROOT,
                          env=_env.child_env(home, **extra), capture_output=True, text=True, timeout=180)


def on_terminal(args, steps=(), home: Path = _env.HOME, timeout: float = 60.0, **extra):
    """Run the CLI on a pseudo-terminal. Each step is (text to wait for, keys to type then). Returns (exit code, output)."""
    import fcntl
    import pty
    import struct
    import termios
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 120, 0, 0))
    env = _env.child_env(home, **dict({"TERM": "xterm-256color"}, **extra))
    if "NO_COLOR" not in extra:
        env.pop("NO_COLOR", None)
    proc = subprocess.Popen([sys.executable, "-m", "cyberstudio", *args], cwd=_env.ROOT, env=env,
                            stdin=slave, stdout=slave, stderr=slave, close_fds=True)
    out, seen, pending = b"", 0, list(steps)

    def read(wait: float) -> bytes:
        if not select.select([master], [], [], wait)[0]:
            return b""
        try:
            return os.read(master, 65536)
        except OSError:
            return b""

    try:
        deadline = time.time() + timeout
        while time.time() < deadline:
            chunk = read(0.1)
            out += chunk
            if not chunk and proc.poll() is not None:
                break
            if pending and pending[0][0] in term.strip_ansi(out[seen:].decode("utf-8", "replace")):
                seen = len(out)
                os.write(master, pending.pop(0)[1].encode("utf-8"))
        # The slave end stays open here until the output has been read, so nothing written just before the exit is lost.
        while True:
            chunk = read(0.1)
            if not chunk:
                break
            out += chunk
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        os.close(slave)
        os.close(master)
    return proc.returncode, out.decode("utf-8", "replace")


class ParseTests(unittest.TestCase):
    def test_slash_commands_chat_and_empty_lines(self):
        self.assertEqual(tui.parse_line(""), ("empty", "", []))
        self.assertEqual(tui.parse_line("   \n"), ("empty", "", []))
        self.assertEqual(tui.parse_line("  /status \n"), ("command", "status", []))
        self.assertEqual(tui.parse_line("/practice cut-tape --seed 7 --rounds 3"),
                         ("command", "practice", ["cut-tape", "--seed", "7", "--rounds", "3"]))
        self.assertEqual(tui.parse_line("/arena submit chain --author 'Ada L'"), ("command", "arena", ["submit", "chain", "--author", "Ada L"]))
        self.assertEqual(tui.parse_line("where did it break?"), ("chat", "where did it break?", []))
        self.assertEqual(tui.parse_line(" practice open-box "), ("chat", "practice open-box", []))

    def test_aliases_case_and_a_bare_slash(self):
        self.assertEqual(tui.parse_line("/?"), ("command", "help", []))
        self.assertEqual(tui.parse_line("/"), ("command", "help", []))
        self.assertEqual(tui.parse_line("/q"), ("command", "quit", []))
        self.assertEqual(tui.parse_line("/EXIT"), ("command", "quit", []))
        self.assertEqual(tui.parse_line("/Skills"), ("command", "skills", []))

    def test_an_open_quote_is_a_message_not_a_crash(self):
        with self.assertRaises(tui.CommandError):
            tui.parse_line("/verify 'unfinished")

    def test_every_listed_command_has_a_handler(self):
        s = tui.Session(body="ParseBody", stdin=io.StringIO(""), stdout=io.StringIO())
        self.assertEqual(sorted(s._handlers), sorted(name for name, _, _ in tui.COMMANDS))
        for target in tui.ALIASES.values():
            self.assertIn(target, s._handlers)


class TermTests(unittest.TestCase):
    plain = term.Style(tty=True, color=False)
    colour = term.Style(tty=True, color=True)

    def test_colour_is_off_unless_the_stream_is_a_terminal(self):
        st = term.Style.detect(io.StringIO())
        self.assertFalse(st.tty)
        self.assertFalse(st.color)
        self.assertEqual(st.paint("x", "red", "bold"), "x")
        self.assertEqual(self.colour.paint("x", "red"), ESC + "[31mx" + ESC + "[0m")
        self.assertEqual(term.strip_ansi(self.colour.bold("x") + self.colour.dim("y")), "xy")

    def test_width_counts_wide_characters_and_skips_colour_codes(self):
        self.assertEqual(term.display_width("abc"), 3)
        self.assertEqual(term.display_width("\U0001F332\U0001F381"), 4)
        self.assertEqual(term.display_width(self.colour.ok("\U0001F332\U0001F381 ok")), 7)

    def test_table_columns_line_up_with_and_without_colour(self):
        rows = [[("cut-tape", "bold"), "7", "\U0001F332\U0001F381"], ["assembling-christmas", "128", ("x", "red")]]
        plain = term.table(self.plain, ["Skill", "Runs", "Name"], rows, right=(1,))
        self.assertEqual([term.strip_ansi(line) for line in term.table(self.colour, ["Skill", "Runs", "Name"], rows, right=(1,))], plain)
        self.assertEqual(plain[0], "  Skill                 Runs  Name")
        self.assertEqual(plain[1], "  cut-tape                 7  \U0001F332\U0001F381")
        self.assertEqual(plain[2], "  assembling-christmas   128  x")

    def test_bar_keeps_its_width(self):
        for st in (self.plain, self.colour, term.Style(unicode=False)):
            for fraction in (-1, 0, 0.004, 0.33, 0.5, 0.999, 1, 2):
                self.assertEqual(term.display_width(term.bar(st, fraction)), 16, (fraction, st.unicode))
        self.assertEqual(term.bar(term.Style(unicode=False), 0.5, cells=8), "####....")
        self.assertEqual(term.bar(self.plain, 1.0, cells=4), "████")

    def test_wrap_stays_inside_the_width(self):
        text = ("Practice numbers are surrogate. " + "\U0001F332" * 16 + " and no real-hardware results exist. ") * 3
        lines = term.wrap(text, 40, "  ")
        self.assertGreater(len(lines), 3)
        for line in lines:
            self.assertLessEqual(term.display_width(line), 40)
            self.assertTrue(line.startswith("  "))


class SessionTests(unittest.TestCase):
    def test_header_and_status_say_what_the_numbers_are(self):
        code, out, _ = session("/status\n/quit\n", "TuiStatus")
        self.assertEqual(code, 0)
        self.assertNotIn(ESC, out)
        self.assertIn("interactive session", out)
        self.assertIn("TuiStatus · Virtual", out)
        self.assertIn("$0.00 of $30.00 practice budget used, $30.00 left", out)
        self.assertIn("No practice yet. Practice numbers are surrogate (practice model, not physics).", out)
        self.assertIn("Real-hardware results are the last step, and none exist yet.", out)
        self.assertIn(f"TuiStatus {TASK_ID} › /status", out)
        self.assertIn(f"Session skill  {TASK_ID}", out)

    def test_end_of_input_ends_the_session(self):
        code, out, _ = session("/backends\n", "TuiEof")
        self.assertEqual(code, 0)
        self.assertIn("surrogate", out)

    def test_practice_of_a_policy_is_the_engine_run_with_that_seed(self):
        code, out, s = session("/practice cut-tape --seed 7 --rounds 3\n/report\n/verify\n/status\n", "TuiPolicy")
        self.assertEqual(code, 0, out)
        rep = s.ws.load_state()["last_report"]
        self.assertEqual(rep["cert_sha256"], run_cem_practice("cut-tape", rounds=3, seed=7).cert_sha256)
        self.assertEqual(rep["agent"]["client"], "cyberstudio-cli")
        self.assertIn(rep["cert_sha256"], out)
        self.assertIn("Evidence surrogate (practice model, not physics)", out)
        self.assertIn("seed 7", out)
        for label in ("R1", "R2", "R3"):
            self.assertRegex(out, r"(?m)^  %s +\d+ +\d+\.\d%%" % label)
        self.assertNotRegex(out, r"(?m)^  R4 ")
        self.assertIn("One policy passing does not mean the chain passes.", out)
        self.assertIn(build_report(s.ws)["text"].split("\n")[0], out)
        self.assertIn("ok   The practice reproduces from its certificate.", out)
        self.assertIn("(declared, not checked)", out)
        self.assertIn("TuiPolicy cut-tape › /report", out)
        self.assertEqual(s.ws.load_state()["practice_runs"], 1)

    def test_chain_practice_shows_rounds_and_every_stage(self):
        code, out, s = session("/practice --seed 7\n", "TuiChain")
        self.assertEqual(code, 0, out)
        rep = s.ws.load_state()["last_report"]
        self.assertEqual(rep["skill_id"], TASK_ID)
        self.assertEqual(rep["cert_sha256"], run_cem_practice(TASK_ID, seed=7).cert_sha256)
        chain = rep["chain"]
        for r in chain["rounds"]:
            self.assertRegex(out, r"(?m)^  R%d +%s +%d/%d +%.1f%%" % (r["round_idx"], re.escape(r["label"]), r["chain_successes"], r["chain_runs"], r["success_rate"]))
        self.assertIn(f"Randomized start, after R{len(chain['rounds'])}", out)
        self.assertIn("Runs that got through each stage", out)
        last = chain["rounds"][-1]
        for i, label in enumerate(chain["stage_labels"]):
            self.assertRegex(out, r"(?m)^  %02d %s .* %d$" % (i + 1, re.escape(label), last["stage_done"][i]))
        self.assertEqual(len(chain["stage_labels"]), 12)

    def test_practice_options_reach_the_practice(self):
        code, out, s = session("/skill open-box\n/practice --rounds 2 --trials 60 --seed 5 --glove-demo --agent-model model-z\n", "TuiOptions")
        self.assertEqual(code, 0, out)
        rep = s.ws.load_state()["last_report"]
        self.assertEqual(rep["cert_sha256"], run_cem_practice("open-box", rounds=2, trials_per_round=60, human_demo_boost=0.6, seed=5).cert_sha256)
        self.assertEqual(rep["agent"]["model"], "model-z")

    def test_selecting_a_skill_changes_the_session_not_the_body(self):
        code, out, s = session("/skills\n/skill open-box\n/skills\n/plan\n", "TuiSkill")
        self.assertEqual(code, 0, out)
        for sid in CYBERHUB_SKILLS:
            self.assertRegex(out, r"(?m)^  [› ]  %s +(task|policy) +(installed|-) " % re.escape(sid))
        self.assertIn(f"  ›  {TASK_ID} ", out)
        self.assertIn("  ›  open-box ", out)
        self.assertIn("TuiSkill open-box › /skills", out)
        self.assertIn("Physics training plan for `open-box`", out)
        self.assertIn("nothing here is run on this machine", out)
        self.assertEqual(s.skill, "open-box")
        self.assertIsNone(s.ws.load_state().get("last_report"))
        self.assertEqual(s.ws.load_state()["practice_runs"], 0)

    def test_mistakes_are_one_line_and_the_session_goes_on(self):
        code, out, s = session("/stats\n/practice --rounds many\n/skill nope\n/verify\n/arena dance\n/verify 'x\n/status\n", "TuiErrors")
        self.assertEqual(code, 1)
        self.assertEqual(s.errors, 6)
        self.assertIn("error: Unknown command /stats. Did you mean /status? /help lists the commands.", out)
        self.assertIn("Usage: /practice [skill]", out)
        self.assertIn("error: Unknown skill 'nope'. Available: ", out)
        self.assertIn("error: No certificate at ", out)
        self.assertIn("error: Usage: /arena ", out)
        self.assertIn("error: Cannot read that command", out)
        self.assertNotIn("Traceback", out)
        self.assertIn("Session skill", out)

    def test_practice_the_body_cannot_pay_for_is_refused(self):
        ws = PhysicalWorkspace("TuiBudget")
        state = ws.ensure_initialized()
        state["budget_used_usd"] = 29.95
        ws.save_state(state)
        code, out, s = session("/practice --seed 1\n/status\n", "TuiBudget")
        self.assertEqual(code, 1)
        self.assertRegex(out, r"error: This practice needs about \$\d+\.\d\d, but only \$0\.05 of the \$30\.00 practice budget is left")
        self.assertEqual(s.ws.load_state()["budget_used_usd"], 29.95)
        self.assertIn("$29.95 of $30.00 practice budget used, $0.05 left", out)

    def test_plain_text_is_the_body_chat(self):
        code, out, s = session("hello\n/practice cut-tape --seed 3\npractice again\n", "TuiChat")
        self.assertEqual(code, 0, out)
        state = s.ws.load_state()
        texts = [(m["role"], m["text"]) for m in state["chat_log"]]
        self.assertIn(("user", "hello"), texts)
        self.assertIn(("user", "practice again"), texts)
        reply = state["chat_log"][texts.index(("user", "hello")) + 1]
        self.assertEqual(reply["role"], "agent")
        self.assertIn("23-DoF", reply["text"])
        self.assertIn("  " + reply["text"].split("\n")[0].replace("**", ""), out)
        self.assertNotIn("**", out)
        # The chat started a practice of its own: it is drawn like one and it spent budget.
        self.assertEqual(state["practice_runs"], 2)
        self.assertEqual(state["last_report"]["agent"]["client"], "web-workspace-chat")
        self.assertEqual(out.count("Evidence surrogate (practice model, not physics)"), 2)
        self.assertIn(state["last_report"]["cert_sha256"], out)

    def test_body_lists_switches_and_creates(self):
        code, out, s = session("/body TuiSecond\n/body\n/body TuiFirst\n", "TuiFirst")
        self.assertEqual(code, 0, out)
        self.assertIn("Created body 'TuiSecond'", out)
        self.assertIn(f"TuiSecond {TASK_ID} › /body", out)
        self.assertRegex(out, r"(?m)^  TuiFirst +- +0 +\$0\.00 of \$30\.00$")
        self.assertIn("Switched to body 'TuiFirst'", out)
        self.assertEqual(s.ws.load_state()["name"], "TuiFirst")

    def test_read_only_commands(self):
        code, out, _ = session("/help\n/arena\n/arena rules\n/backends\n/doctor\n/clear\n", "TuiRead")
        self.assertEqual(code, 0, out)
        for name, _, _ in tui.COMMANDS:
            self.assertIn(f"/{name}", out)
        season = arena.load_season()
        self.assertIn(season["title"], out)
        self.assertIn("Author and model are declared, not checked.", out)
        self.assertIn("Known limits", out)
        self.assertRegex(out, r"(?m)^  mimic +evidence ")
        self.assertIn("cyberstudio doctor", out)
        self.assertNotIn(ESC, out)

    def test_completion_candidates(self):
        s = tui.Session(body="TuiComplete", stdin=io.StringIO(""), stdout=io.StringIO())
        self.assertEqual(s.completions("/pr", "/pr"), ["/practice "])
        self.assertEqual(s.completions("/s", "/s"), ["/status ", "/skills ", "/skill "])
        self.assertEqual(s.completions("/skill cut", "cut"), ["cut-tape "])
        self.assertEqual(s.completions("/skill cut-tape ", ""), [])
        self.assertEqual(s.completions("/practice ", ""), [sid + " " for sid in CYBERHUB_SKILLS])
        self.assertEqual(s.completions("/practice cut-tape --s", "--s"), ["--seed "])
        self.assertEqual(s.completions("/arena ", ""), ["rules ", "board ", "submit "])
        self.assertIn("chain ", s.completions("/arena submit ", ""))
        self.assertEqual(s.completions("/arena submit chain --a", "--a"), ["--author ", "--agent-model "])
        self.assertEqual(s.completions("/plan ", ""), [sid + " " for sid, sk in CYBERHUB_SKILLS.items() if sk.get("training")])
        self.assertIn("tuicomplete ", s.completions("/body ", ""))
        self.assertEqual(s.completions("/web ", ""), ["open ", "stop "])
        self.assertEqual(s.completions("hello wor", "wor"), [])
        self.assertEqual(s.completions("", ""), [])

    def test_web_starts_the_page_without_blocking_and_stops_it(self):
        port = _env.free_port()
        out = io.StringIO()
        s = tui.Session(body="TuiWeb", port=port, stdin=io.StringIO(""), stdout=out)
        self.addCleanup(s._stop_web)
        self.assertTrue(s.handle("/web"))
        url = re.search(r"http://127\.0\.0\.1:\d+", out.getvalue()).group(0)
        status, meta = _env.http_json(url + "/api/meta")
        self.assertEqual(status, 200)
        self.assertIn("home_id", meta)
        self.assertTrue(s.handle("/status"))
        self.assertIn(f"3D page        {url}", out.getvalue())
        proc = s._web_proc
        self.assertTrue(s.handle("/web stop"))
        self.assertIn("Stopped the 3D workspace page.", out.getvalue())
        self.assertIsNotNone(proc.poll())
        self.assertEqual(s.errors, 0)


class PipedShellTests(unittest.TestCase):
    def test_commands_from_a_pipe_run_plain_and_exit_zero(self):
        run = shell("/status\n/quit\n", "--body", "PipeBody")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stderr, "")
        self.assertNotIn(ESC, run.stdout)
        self.assertIn("PipeBody", run.stdout)
        self.assertIn("Session skill", run.stdout)
        self.assertTrue(run.stdout.rstrip().endswith("› /quit"), run.stdout[-200:])

    def test_a_pipe_that_ends_without_quit_and_one_with_a_mistake(self):
        self.assertEqual(shell("/skills\n", "--body", "PipeBody").returncode, 0)
        run = shell("/nope\n/skills\n", "--body", "PipeBody")
        self.assertEqual(run.returncode, 1)
        self.assertIn("error: Unknown command /nope.", run.stdout)
        self.assertIn("cut-tape", run.stdout)
        self.assertNotIn("Traceback", run.stderr)

    def test_forced_colour_settings_do_not_colour_a_pipe(self):
        for extra in ({"TERM": "xterm-256color", "CLICOLOR_FORCE": "1"}, {"NO_COLOR": "1"}):
            run = shell("/help\n/skills\n", "--body", "PipeBody", **extra)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertNotIn(ESC, run.stdout)

    def test_arena_entry_from_the_session(self):
        home = Path(tempfile.mkdtemp(prefix="cyberstudio-shell-"))
        self.addCleanup(shutil.rmtree, home, True)
        early = shell("/arena submit cut-tape\n", home=home)
        self.assertEqual(early.returncode, 1)
        self.assertIn("error: ", early.stdout)
        run = shell("/practice cut-tape --seed 7\n/arena submit cut-tape --author alice --agent-model model-x\n/arena board cut-tape\n/quit\n", home=home)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("Entered `cut-tape` as entry ", run.stdout)
        self.assertIn("alice (declared, not checked)", run.stdout)
        self.assertIn("model-x (declared, not checked)", run.stdout)
        self.assertRegex(run.stdout, r"(?m)^ +\d+ +\d+\.\d% +±\S+ +\d+/\d+ +\S+ +alice +model-x")
        board = json.loads(_env.cli("arena", "board", "--unit", "cut-tape", "--json", home=home).stdout)
        self.assertIn("alice", [r["author"] for r in board["boards"]["surrogate"]["cut-tape"]])

    def test_a_killed_session_takes_its_page_down(self):
        port = _env.free_port()
        proc = subprocess.Popen([sys.executable, "-m", "cyberstudio", "shell", "--body", "PipeWeb", "--port", str(port)], cwd=_env.ROOT,
                                env=_env.child_env(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        try:
            proc.stdin.write("/web\n")
            proc.stdin.flush()
            url = None
            while url is None:
                line = proc.stdout.readline()
                self.assertTrue(line, "the session ended before it named the page")
                found = re.search(r"http://127\.0\.0\.1:\d+", line)
                url = found.group(0) if found else None
            self.assertEqual(_env.http_json(url + "/api/meta")[0], 200)
            proc.terminate()
            self.assertEqual(proc.wait(timeout=20), 128 + 15)
            with self.assertRaises(OSError):
                _env.http_json(url + "/api/meta")
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.stdin.close()
            proc.stdout.close()

    def test_without_a_command_and_without_a_terminal_the_help_is_printed(self):
        run = subprocess.run([sys.executable, "-m", "cyberstudio"], cwd=_env.ROOT, env=_env.child_env(), stdin=subprocess.DEVNULL,
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0)
        self.assertTrue(run.stdout.startswith("usage: cyberstudio"))
        self.assertIn("shell", run.stdout)


class OneShotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ws = PhysicalWorkspace("OneShot")
        cls.ws.ensure_initialized()
        cls.ws.practice("cut-tape", seed=7)
        cls.cert = cls.ws.skills_dir / "cut-tape" / "eval_cert.json"

    def test_report_json_is_the_report(self):
        run = _env.cli("report", "--body", "OneShot", "--json")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout), build_report(self.ws))
        self.assertEqual(_env.cli("report", "--body", "OneShot", "--json", "--no-color").stdout, run.stdout)
        self.assertEqual(_env.cli("--no-color", "report", "--body", "OneShot", "--json").stdout, run.stdout)

    def test_report_text_in_a_pipe_is_the_plain_report(self):
        rep = build_report(self.ws)
        expected = "\n".join([rep["text"]] + [f"[{a['kind']}] {a['path']}" for a in rep["attachments"]]) + "\n"
        self.assertEqual(_env.cli("report", "--body", "OneShot").stdout, expected)

    def test_skill_list_in_a_pipe_keeps_its_format(self):
        expected = "".join(
            f"{sid:22s} {pkg.manifest['kind']:6s} evidence: {', '.join(pkg.evidence()):42s} physics task: {(pkg.manifest.get('training') or {}).get('task_id', '-')}\n"
            for sid, pkg in load_hub().items())
        run = _env.cli("skill", "list")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout, expected)
        self.assertEqual(_env.cli("skill", "list", "--no-color").stdout, expected)

    def test_arena_board_json_is_the_board(self):
        run = _env.cli("arena", "board", "--json")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout), json.loads(json.dumps(arena.board())))
        self.assertNotIn(ESC, _env.cli("arena", "board").stdout)

    def test_practice_and_verify_json_are_unchanged(self):
        run = _env.cli("practice", "--skill", "cut-tape", "--seed", "7", "--body", "OneShotJson", "--json", "--no-color")
        self.assertEqual(run.returncode, 0, run.stderr)
        doc = json.loads(run.stdout)
        self.assertEqual(doc["cert_sha256"], run_cem_practice("cut-tape", seed=7).cert_sha256)
        self.assertEqual(sorted(doc), sorted(PhysicalWorkspace("OneShotJson").load_state()["last_report"]))
        for args in (("verify", str(self.cert)), ("verify", str(self.cert), "--json")):
            out = json.loads(_env.cli(*args).stdout)
            self.assertTrue(out["ok"])
            self.assertEqual(out["skill_id"], "cut-tape")

    def test_errors_are_one_clear_line_and_a_failing_exit_code(self):
        for args, message in ((("skill", "info", "nope"), "cyberstudio: Unknown skill 'nope'. Available: "),
                              (("verify", str(_env.HOME / "no-such-cert.json")), "cyberstudio: "),
                              (("plan", "nope"), "cyberstudio: ")):
            run = _env.cli(*args)
            self.assertEqual(run.returncode, 1, args)
            self.assertTrue(run.stderr.startswith(message), run.stderr)
            self.assertEqual(run.stderr.count("\n"), 1, run.stderr)
            self.assertNotIn(ESC, run.stderr)
            self.assertEqual(run.stdout, "")


class DoctorTests(unittest.TestCase):
    STATUSES = {"ok", "warn", "missing", "fail"}

    def test_doctor_reports_each_check_and_exits_zero(self):
        port = _env.free_port()
        run = _env.cli("doctor", "--port", str(port))
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertNotIn(ESC, run.stdout)
        for name in ("Python", "Home", "Skill hub", "CyberMimic", "lark-cli", "Chrome", f"Port {port}"):
            self.assertRegex(run.stdout, r"(?m)^  (ok|warn|missing) +%s " % re.escape(name))
        self.assertRegex(run.stdout, r"(?m)^  ok +Port %d +free" % port)
        self.assertIn("The CLI is ready.", run.stdout)

    def test_doctor_json(self):
        run = _env.cli("doctor", "--port", str(_env.free_port()), "--json")
        self.assertEqual(run.returncode, 0, run.stderr)
        doc = json.loads(run.stdout)
        self.assertIs(doc["ok"], True)
        self.assertGreaterEqual(len(doc["checks"]), 8)
        for check in doc["checks"]:
            self.assertEqual(sorted(check), ["detail", "hint", "name", "status"])
            self.assertIn(check["status"], self.STATUSES)

    def test_doctor_creates_nothing(self):
        parent = Path(tempfile.mkdtemp(prefix="cyberstudio-doctor-"))
        self.addCleanup(shutil.rmtree, parent, True)
        home = parent / "not-created"
        run = _env.cli("doctor", "--port", str(_env.free_port()), home=home)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertRegex(run.stdout, r"(?m)^  warn +Home .*does not exist yet")
        self.assertEqual(list(parent.iterdir()), [])

    def test_doctor_recognises_a_cyberstudio_page_on_the_port(self):
        from cyberstudio.doctor import port_state
        port = _env.free_port()
        self.assertEqual(port_state(port), {"state": "free"})
        proc = subprocess.Popen([sys.executable, "-m", "cyberstudio", "run", "--port", str(port)], cwd=_env.ROOT, env=_env.child_env(),
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            _env.wait_http(f"http://127.0.0.1:{port}/api/meta")
            self.assertEqual(port_state(port)["state"], "ours")
            run = _env.cli("doctor", "--port", str(port))
            self.assertRegex(run.stdout, r"(?m)^  ok +Port %d +already serving CyberStudio \S+ for this home" % port)
            busy = _env.cli("run", "--port", str(port))
            self.assertEqual(busy.returncode, 1)
            self.assertTrue(busy.stderr.startswith(f"cyberstudio: Port {port} is already in use."), busy.stderr)
        finally:
            proc.terminate()
            proc.wait(timeout=10)


class CompletionTests(unittest.TestCase):
    def script(self, shell_name: str) -> str:
        run = _env.cli("completion", shell_name)
        self.assertEqual(run.returncode, 0, run.stderr)
        return run.stdout

    def test_scripts_name_every_command_and_skill(self):
        from cyberstudio.cli import build_parser
        commands = next(a for a in build_parser()._actions if getattr(a, "choices", None) and "practice" in a.choices).choices
        for shell_name in ("bash", "zsh"):
            text = self.script(shell_name)
            for word in list(commands) + list(CYBERHUB_SKILLS) + ["--seed", "--glove-demo", "--no-color", "chain"]:
                self.assertIn(word, text, (shell_name, word))
            self.assertNotIn("@", text.replace("$@", ""))
        self.assertEqual(_env.cli("completion", "fish").returncode, 2)

    def test_scripts_parse_in_their_shell(self):
        for shell_name in ("bash", "zsh"):
            binary = shutil.which(shell_name)
            if not binary:
                continue
            run = subprocess.run([binary, "-n"], input=self.script(shell_name), capture_output=True, text=True, timeout=60)
            self.assertEqual((run.returncode, run.stderr), (0, ""), shell_name)

    @unittest.skipUnless(shutil.which("bash"), "needs bash")
    def test_bash_completion_answers(self):
        cases = {
            "cyberstudio pr": "practice",
            "cyberstudio practice --skill cut": "cut-tape",
            "cyberstudio skill info ti": "tidy-up",
            "cyberstudio arena submit --unit ch": "chain",
            "cyberstudio completion z": "zsh",
            "cyberstudio --no-color do": "doctor",
        }
        lines = [self.script("bash")]
        for words in cases:
            lines.append(f"COMP_WORDS=({words}); COMP_CWORD=$((${{#COMP_WORDS[@]}}-1)); COMPREPLY=(); _cyberstudio; echo \"${{COMPREPLY[*]}}\"")
        run = subprocess.run([shutil.which("bash")], input="\n".join(lines) + "\n", capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout.split("\n")[:len(cases)], list(cases.values()))


@unittest.skipUnless(HAS_PTY, "needs a pseudo-terminal")
class TerminalTests(unittest.TestCase):
    def test_colour_only_on_a_terminal_and_never_when_turned_off(self):
        code, coloured = on_terminal(["skill", "list"])
        self.assertEqual(code, 0, coloured)
        self.assertIn(ESC + "[", coloured)
        plain = term.strip_ansi(coloured)
        self.assertRegex(plain, r"(?m)^  Skill +Kind +Evidence it can back +Physics task")
        for sid in CYBERHUB_SKILLS:
            self.assertRegex(plain, r"(?m)^  %s +(task|policy) " % re.escape(sid))
        for args, extra in ((["skill", "list"], {"NO_COLOR": "1"}), (["skill", "list", "--no-color"], {}), (["--no-color", "skill", "list"], {}),
                            (["skill", "list"], {"TERM": "dumb"})):
            code, out = on_terminal(args, **extra)
            self.assertEqual(code, 0, out)
            self.assertNotIn(ESC, out, (args, extra))
            self.assertEqual(out, plain)

    def test_json_on_a_terminal_is_still_json(self):
        PhysicalWorkspace("TtyJson").ensure_initialized()
        for args in (["report", "--body", "TtyJson", "--json"], ["arena", "board", "--json"]):
            code, out = on_terminal(args)
            self.assertEqual(code, 0, out)
            self.assertNotIn(ESC, out)
            self.assertIsInstance(json.loads(out), dict)

    def test_practice_and_error_on_a_terminal(self):
        code, out = on_terminal(["practice", "--skill", "cut-tape", "--seed", "7", "--body", "TtyPractice"])
        self.assertEqual(code, 0, out)
        plain = term.strip_ansi(out)
        self.assertIn("Evidence surrogate (practice model, not physics)", plain)
        self.assertIn(run_cem_practice("cut-tape", seed=7).cert_sha256, plain)
        self.assertRegex(plain, r"(?m)^  R4 +\d+ +\d+\.\d% +[█▏▎▍▌▋▊▉░]+")
        code, out = on_terminal(["skill", "info", "nope"])
        self.assertEqual(code, 1)
        self.assertTrue(out.startswith(ESC + "[31mcyberstudio:" + ESC + "[0m Unknown skill 'nope'."), out)

    def test_the_session_on_a_terminal(self):
        prompt = f"TtyShell {TASK_ID} "
        code, out = on_terminal(["shell", "--body", "TtyShell"], steps=[(prompt, "/status\r"), (prompt, "/quit\r")])
        self.assertEqual(code, 0, out)
        self.assertIn(ESC + "[1mCyberStudio", out)
        plain = term.strip_ansi(out)
        self.assertIn("Session skill", plain)
        self.assertIn("/quit", plain)
        code, out = on_terminal(["shell", "--body", "TtyShell", "--no-color"], steps=[(prompt, "/quit\r")])
        self.assertEqual(code, 0, out)
        self.assertNotIn(ESC + "[1m", out)
        self.assertNotIn(ESC + "[3", out)

    def test_without_a_command_a_terminal_gets_the_session(self):
        code, out = on_terminal([], steps=[(f"Adam {TASK_ID} ", "/quit\r")])
        self.assertEqual(code, 0, out)
        plain = term.strip_ansi(out)
        self.assertIn("interactive session", plain)
        self.assertNotIn("usage: cyberstudio", plain)


class WordingTests(unittest.TestCase):
    def test_the_new_modules_keep_to_the_house_wording(self):
        for name in ("tui.py", "term.py", "doctor.py", "completion.py"):
            source = (_env.ROOT / "cyberstudio" / name).read_text(encoding="utf-8")
            for banned in ("\u2014", "CyberHand", "21-DoF", "21 DoF"):
                self.assertNotIn(banned, source, (name, banned))


if __name__ == "__main__":
    unittest.main()
