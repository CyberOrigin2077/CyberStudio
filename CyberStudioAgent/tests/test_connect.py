"""`cyberstudio connect`: what it writes into each AI app's settings, and what it leaves alone."""

import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _env
from cyberstudio import connect

try:
    import tomllib
except ImportError:   # Python 3.9 and 3.10
    tomllib = None

CODEX_BEFORE = '''model = "some-model"

[mcp_servers.other]
command = "node"
args = ["server.js"]

[mcp_servers.cyberstudio]
command = "python3"
args = ["/old/run.py", "mcp"]

[mcp_servers.cyberstudio.env]
CYBERSTUDIO_PLUGIN = "1"

[projects."/tmp/x"]
trust_level = "trusted"
'''


class ConnectCase(unittest.TestCase):
    def setUp(self):
        self.user = Path(tempfile.mkdtemp(prefix="cyberstudio-connect-"))
        env = {"HOME": str(self.user), "USERPROFILE": str(self.user), "APPDATA": str(self.user / "AppData" / "Roaming"),
               "PATH": str(self.user / "bin")}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in ("CODEX_HOME", "CLAUDE_CONFIG_DIR", "XDG_CONFIG_HOME"):
            os.environ.pop(name, None)
        self.entry = connect.launch_entry()


class LaunchTests(ConnectCase):
    def test_the_entry_is_absolute_and_carries_the_chosen_home(self):
        self.assertTrue(Path(self.entry["command"]).is_absolute())
        self.assertEqual(self.entry["args"], [str(_env.ROOT / "run.py"), "mcp"])
        self.assertEqual(self.entry["env"], {"CYBERSTUDIO_HOME": str(_env.HOME.resolve())})
        self.assertEqual(connect.mcp_config(), {"mcpServers": {"cyberstudio": self.entry}})
        with mock.patch.dict(os.environ, {"CYBERSTUDIO_PLUGIN": "1"}):
            os.environ.pop("CYBERSTUDIO_HOME")
            self.assertEqual(connect.launch_entry().get("env"), {"CYBERSTUDIO_PLUGIN": "1"})
            os.environ.pop("CYBERSTUDIO_PLUGIN")
            self.assertNotIn("env", connect.launch_entry())

    def test_an_install_is_started_through_its_own_command(self):
        """`python -m cyberstudio` would load a folder named cyberstudio from wherever the app starts the server."""
        site = self.user / "venv" / "lib" / "site-packages" / "cyberstudio"
        bin_dir = self.user / "venv" / "bin"
        site.mkdir(parents=True)
        bin_dir.mkdir()
        python = bin_dir / "python"
        with mock.patch.object(connect, "PACKAGE_ROOT", site), mock.patch.object(sys, "executable", str(python)), \
                mock.patch.object(connect.sysconfig, "get_path", return_value=str(self.user / "nowhere")):
            self.assertEqual(connect.launch_command(), [str(python), "-m", "cyberstudio"])
            script = bin_dir / ("cyberstudio.exe" if sys.platform == "win32" else "cyberstudio")
            script.write_text("", encoding="utf-8")
            self.assertEqual(connect.launch_command(), [str(script)])
            self.assertEqual(connect.launch_entry()["args"], ["mcp"])
            self.assertEqual(connect.cli_name(), str(script))
            with mock.patch.dict(os.environ, {"PATH": str(bin_dir)}):
                script.chmod(0o755)
                self.assertEqual(connect.cli_name(), "cyberstudio")
    def test_unknown_app_is_refused_and_aliases_resolve(self):
        with self.assertRaises(ValueError):
            connect.connect("notepad")
        self.assertEqual(connect.connect("claude-desktop")["client"], "claude")
        self.assertEqual(connect.connect("codex")["client"], "chatgpt")

    def test_chatgpt_web_only_prints_steps(self):
        res = connect.connect("chatgpt-web", port=9001)
        text = "\n".join(res["lines"])
        self.assertEqual((res["ok"], res["changed"], res["path"]), (True, False, None))
        self.assertIn("http://127.0.0.1:9001/mcp", text)
        self.assertIn("no password", text)
        self.assertIn("not run end to end", text)
        self.assertEqual(list(self.user.iterdir()), [])


class ClaudeDesktopTests(ConnectCase):
    def setUp(self):
        super().setUp()
        self.path = connect.claude_desktop_config_path()
        self.assertTrue(self.path.is_relative_to(self.user), self.path)

    def test_without_the_app_nothing_is_created(self):
        res = connect.connect("claude")
        self.assertEqual((res["ok"], res["changed"]), (False, False))
        self.assertIn("was not found", res["lines"][0])
        self.assertFalse(self.path.parent.exists())

    def test_the_server_is_added_next_to_what_was_there_and_the_old_file_is_kept(self):
        self.path.parent.mkdir(parents=True)
        before = json.dumps({"preferences": {"theme": "dark"}, "mcpServers": {"other": {"command": "node", "args": ["x.js"]}}})
        self.path.write_text(before, encoding="utf-8")
        os.chmod(self.path, 0o600)
        dry = connect.connect("claude", dry_run=True)
        self.assertEqual((dry["ok"], dry["changed"]), (True, False))
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)

        res = connect.connect("claude")
        self.assertEqual((res["ok"], res["changed"], res["path"]), (True, True, str(self.path)))
        doc = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(doc["preferences"], {"theme": "dark"})
        self.assertEqual(doc["mcpServers"], {"other": {"command": "node", "args": ["x.js"]}, "cyberstudio": self.entry})
        self.assertEqual(Path(res["backup"]).read_text(encoding="utf-8"), before)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertIn("Quit the Claude desktop app", res["lines"][-1])
        self.assertEqual(sorted(p.name for p in self.path.parent.iterdir()), [self.path.name, self.path.name + ".before-cyberstudio"])

        again = connect.connect("claude")
        self.assertEqual((again["ok"], again["changed"]), (True, False))
        self.assertIn("Already connected", again["lines"][0])

        gone = connect.connect("claude", remove=True)
        self.assertTrue(gone["changed"])
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["mcpServers"], {"other": {"command": "node", "args": ["x.js"]}})
        self.assertFalse(connect.connect("claude", remove=True)["changed"])

    def test_an_empty_folder_gets_a_new_file_and_a_broken_file_is_left_alone(self):
        self.path.parent.mkdir(parents=True)
        res = connect.connect("claude")
        self.assertEqual((res["changed"], res["backup"]), (True, None))
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), {"mcpServers": {"cyberstudio": self.entry}})
        self.path.write_text("{ not json", encoding="utf-8")
        with self.assertRaises(ValueError) as caught:
            connect.connect("claude")
        self.assertIn("left untouched", str(caught.exception))
        self.assertEqual(self.path.read_text(encoding="utf-8"), "{ not json")


class ChatGptTests(ConnectCase):
    def setUp(self):
        super().setUp()
        self.path = connect.codex_config_path()
        self.assertEqual(self.path, self.user / ".codex" / "config.toml")

    def parse(self):
        return tomllib.loads(self.path.read_text(encoding="utf-8"))

    def test_without_the_app_nothing_is_created(self):
        res = connect.connect("chatgpt")
        self.assertEqual((res["ok"], res["changed"]), (False, False))
        self.assertFalse(self.path.parent.exists())

    def test_an_old_entry_is_replaced_and_every_other_table_survives(self):
        self.path.parent.mkdir()
        self.path.write_text(CODEX_BEFORE, encoding="utf-8")
        res = connect.connect("chatgpt")
        self.assertEqual((res["ok"], res["changed"]), (True, True))
        text = self.path.read_text(encoding="utf-8")
        self.assertEqual(text.count("[mcp_servers.cyberstudio]"), 1)
        self.assertNotIn("/old/run.py", text)
        self.assertNotIn("CYBERSTUDIO_PLUGIN", text)
        for kept in ('model = "some-model"', '[mcp_servers.other]', 'args = ["server.js"]', '[projects."/tmp/x"]', 'trust_level = "trusted"'):
            self.assertIn(kept, text)
        self.assertEqual(Path(res["backup"]).read_text(encoding="utf-8"), CODEX_BEFORE)
        if tomllib:
            doc = self.parse()
            self.assertEqual(doc["mcp_servers"], {"other": {"command": "node", "args": ["server.js"]}, "cyberstudio": self.entry})
            self.assertEqual((doc["model"], doc["projects"]), ("some-model", {"/tmp/x": {"trust_level": "trusted"}}))

        again = connect.connect("chatgpt")
        self.assertEqual((again["changed"], self.path.read_text(encoding="utf-8")), (False, text))

        gone = connect.connect("chatgpt", remove=True)
        self.assertTrue(gone["changed"])
        after = self.path.read_text(encoding="utf-8")
        self.assertNotIn("cyberstudio", after)
        self.assertIn('[projects."/tmp/x"]', after)
        self.assertFalse(connect.connect("chatgpt", remove=True)["changed"])

    def test_a_path_with_quotes_and_backslashes_stays_valid(self):
        entry = {"command": 'C:\\Program Files\\Py "3"\\python.exe', "args": ["-m", "cyberstudio", "mcp"], "env": {"CYBERSTUDIO_HOME": "/tmp/café dir"}}
        block = connect._codex_block(entry)
        self.assertEqual(connect._without_codex_block("a = 1\n\n" + block + "\n[z]\nb = 2\n"), ("a = 1\n\n[z]\nb = 2\n", True))
        if tomllib:
            self.assertEqual(tomllib.loads(block)["mcp_servers"]["cyberstudio"], entry)

    @unittest.skipUnless(tomllib, "needs Python 3.11 or newer to check the result as TOML")
    def test_a_file_that_would_end_up_broken_is_left_alone(self):
        self.path.parent.mkdir()
        for broken in ('model = \n', 'mcp_servers.cyberstudio.command = "python3"\n'):
            self.path.write_text(broken, encoding="utf-8")
            with self.assertRaises(ValueError) as caught:
                connect.connect("chatgpt")
            self.assertIn("left untouched", str(caught.exception))
            self.assertEqual(self.path.read_text(encoding="utf-8"), broken)
            self.assertEqual([p.name for p in self.path.parent.iterdir()], ["config.toml"])


class ClaudeCodeTests(ConnectCase):
    def fake_claude(self, remove_exit=1, add_exit=0):
        bin_dir = self.user / "bin"
        bin_dir.mkdir()
        log = self.user / "calls.log"
        script = bin_dir / "claude"
        script.write_text(f'#!/bin/sh\nprintf \'%s\\n\' "$*" >> "{log}"\nif [ "$2" = remove ]; then exit {remove_exit}; fi\necho "refused" >&2\nexit {add_exit}\n', encoding="utf-8")
        script.chmod(0o755)
        os.environ["PATH"] = f"{bin_dir}{os.pathsep}/usr/bin{os.pathsep}/bin"
        return log

    def test_without_the_command_the_line_to_run_by_hand_is_printed(self):
        res = connect.connect("claude-code")
        self.assertEqual((res["ok"], res["changed"]), (False, False))
        self.assertIn("claude mcp add-json --scope user cyberstudio", res["lines"][1])

    @unittest.skipIf(sys.platform == "win32", "the stand-in for the claude command is a shell script")
    def test_the_change_goes_through_claudes_own_command(self):
        log = self.fake_claude()
        self.assertFalse(connect.connect("claude-code", dry_run=True)["changed"])
        self.assertFalse(log.exists())
        res = connect.connect("claude-code")
        self.assertEqual((res["ok"], res["changed"]), (True, True))
        calls = log.read_text(encoding="utf-8").splitlines()
        self.assertEqual(calls[0], "mcp remove --scope user cyberstudio")
        self.assertTrue(calls[1].startswith("mcp add-json --scope user cyberstudio {"))
        self.assertEqual(json.loads(calls[1].split(" cyberstudio ", 1)[1]), {"type": "stdio", **self.entry})
        self.assertFalse(connect.connect("claude-code", remove=True)["changed"])

    @unittest.skipIf(sys.platform == "win32", "the stand-in for the claude command is a shell script")
    def test_a_refusal_from_claude_is_reported_not_hidden(self):
        self.fake_claude(add_exit=3)
        res = connect.connect("claude-code")
        self.assertEqual((res["ok"], res["changed"]), (False, False))
        self.assertIn("refused", res["lines"][0])


class StatusTests(ConnectCase):
    def test_status_tells_missing_connected_and_another_copy_apart(self):
        state = lambda: {r["client"]: r["state"] for r in connect.status()}
        self.assertEqual(state(), {"claude": "not found", "chatgpt": "not found", "claude-code": "not found", "chatgpt-web": "needs a public URL"})
        connect.claude_desktop_config_path().parent.mkdir(parents=True)
        connect.codex_config_path().parent.mkdir()
        self.assertEqual((state()["claude"], state()["chatgpt"]), ("not connected", "not connected"))
        connect.connect("claude")
        connect.connect("chatgpt")
        self.assertEqual((state()["claude"], state()["chatgpt"]), ("connected", "connected"))
        connect.codex_config_path().write_text(CODEX_BEFORE, encoding="utf-8")
        self.assertEqual(state()["chatgpt"], "connected to another copy")
        self.assertEqual(sorted(p.name for p in self.user.iterdir()), [".codex", "Library"] if sys.platform == "darwin" else sorted(p.name for p in self.user.iterdir()))

    def test_the_command_line_lists_and_connects(self):
        connect.codex_config_path().parent.mkdir()
        env = {"HOME": str(self.user), "PATH": "/usr/bin:/bin"}
        listed = _env.cli("connect", **env)
        self.assertEqual(listed.returncode, 0, listed.stderr)
        self.assertRegex(listed.stdout, r"chatgpt\s+ChatGPT desktop app and Codex\s+not connected")
        self.assertRegex(listed.stdout, r"claude\s+Claude desktop app\s+not found")
        self.assertFalse(connect.codex_config_path().exists())
        done = _env.cli("connect", "all", "--json", **env)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([(r["client"], r["changed"]) for r in json.loads(done.stdout)], [("chatgpt", True)])
        self.assertIn("[mcp_servers.cyberstudio]", connect.codex_config_path().read_text(encoding="utf-8"))
        self.assertEqual(_env.cli("connect", "claude", **env).returncode, 1)
        self.assertEqual(_env.cli("connect", "notepad", **env).returncode, 2)


if __name__ == "__main__":
    unittest.main()
