import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import _env
from cyberstudio import __version__
from cyberstudio.mcp_server import TOOLS_SCHEMA

PLUGIN = _env.ROOT
REPO = PLUGIN.parent


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def launches():
    """How each client starts the MCP server, as (client, command, args, working directory or None, env).
    Claude Code, Gemini CLI and Agent Plugins clients substitute their own root variable. Codex substitutes nothing
    and resolves `cwd` against the plugin folder."""
    root = str(PLUGIN)
    out = []
    for client, path, variable in (
        ("agent-plugins", PLUGIN / "mcp.json", "${PLUGIN_ROOT}"),
        ("claude-code", PLUGIN / ".claude-plugin" / "plugin.json", "${CLAUDE_PLUGIN_ROOT}"),
        ("gemini-cli", PLUGIN / "gemini-extension.json", "${extensionPath}"),
    ):
        server = load(path)["mcpServers"]["cyberstudio"]
        args = [a.replace(variable, root).replace("${/}", os.sep) for a in server["args"]]
        out.append((client, server["command"], args, None, server.get("env") or {}))
    manifest = load(PLUGIN / ".codex-plugin" / "plugin.json")
    server = load(PLUGIN / manifest["mcpServers"])["mcpServers"]["cyberstudio"]
    out.append(("codex", server["command"], list(server["args"]), PLUGIN / server["cwd"], server.get("env") or {}))
    return out


class ManifestTests(unittest.TestCase):
    MANIFESTS = ("plugin.json", ".claude-plugin/plugin.json", ".codex-plugin/plugin.json", "gemini-extension.json")

    def test_every_manifest_names_the_plugin_and_this_version(self):
        for rel in self.MANIFESTS:
            doc = load(PLUGIN / rel)
            self.assertEqual((doc["name"], doc["version"]), ("cyberstudio", __version__), rel)
            self.assertIn("23-DoF", doc["description"], rel)
            self.assertIn("Runs in simulation, on the way to a real robot.", doc["description"], rel)
        self.assertIn(f'version = "{__version__}"', (PLUGIN / "pyproject.toml").read_text(encoding="utf-8"))

    def test_every_client_is_told_to_start_the_same_server_in_plugin_mode(self):
        found = launches()
        self.assertEqual([c for c, *_ in found], ["agent-plugins", "claude-code", "gemini-cli", "codex"])
        for client, command, args, cwd, env in found:
            self.assertEqual(command, "python3", client)
            self.assertEqual(args[-1], "mcp", client)
            script = Path(args[0]) if cwd is None else Path(cwd) / args[0]
            self.assertEqual(script.resolve(), (PLUGIN / "run.py").resolve(), client)
            self.assertEqual(env, {"CYBERSTUDIO_PLUGIN": "1"}, client)
            self.assertFalse(any("${" in a for a in args), client)

    def test_marketplaces_point_at_the_plugin_folder(self):
        claude = load(REPO / ".claude-plugin" / "marketplace.json")
        self.assertEqual([p["name"] for p in claude["plugins"]], ["cyberstudio"])
        self.assertTrue((REPO / claude["plugins"][0]["source"] / ".claude-plugin" / "plugin.json").is_file())
        codex = load(REPO / ".agents" / "plugins" / "marketplace.json")
        self.assertEqual([p["name"] for p in codex["plugins"]], ["cyberstudio"])
        self.assertTrue((REPO / codex["plugins"][0]["source"]["path"] / ".codex-plugin" / "plugin.json").is_file())

    def test_skill_file_lists_every_tool_and_keeps_the_honesty_rules(self):
        text = (PLUGIN / "skills" / "cyberstudio" / "SKILL.md").read_text(encoding="utf-8")
        front = re.match(r"---\n(.*?)\n---\n", text, re.S)
        self.assertIsNotNone(front)
        self.assertIn("name: cyberstudio", front.group(1))
        self.assertIn("description:", front.group(1))
        for tool in TOOLS_SCHEMA:
            self.assertIn(f"`{tool['name']}(", text, tool["name"])
        self.assertEqual(len(re.findall(r"^\d+\. `\w+\(", text, re.M)), len(TOOLS_SCHEMA))
        for phrase in ("today everything runs in simulation", "declared, not checked", "never calibrated forces", "LOCAL_TICKET_ONLY", "tests the pipeline"):
            self.assertIn(phrase, text)
        self.assertNotIn("21-DoF", text)

    def test_the_hand_skill_is_one_file_for_an_agent_with_a_shell(self):
        from cyberstudio import cli
        folder = PLUGIN / "skills" / "cyberstudio-hand"
        self.assertEqual([p.name for p in folder.iterdir()], ["SKILL.md"])
        text = (folder / "SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(text.isascii())
        front = re.match(r"---\n(.*?)\n---\n", text, re.S)
        fields = dict(line.split(": ", 1) for line in front.group(1).splitlines())
        self.assertEqual(fields["name"], folder.name)                                   # the name of a skill is the name of its folder
        self.assertLess(len(fields["description"]), 160)
        self.assertIn("in simulation on the way to a real hand", fields["description"])
        self.assertEqual(sorted(fields), ["description", "name"])                       # nothing in it belongs to one agent product
        # every command the skill names is one the command line has
        source = (PLUGIN / "cyberstudio" / "cli.py").read_text(encoding="utf-8")
        actions = set(re.search(r'"action", nargs="\?", default="info", choices=\[(.*?)\]', source).group(1).replace('"', "").split(", "))
        named = set(re.findall(r"cyberstudio play (\w+)", text))
        self.assertTrue({"info", "run", "search", "clip"} <= named <= actions, named)
        flags = set(re.findall(r"(?<![\w-])(--[a-z][a-z-]*)", text))
        self.assertEqual(sorted(flag for flag in flags if f'"{flag}"' not in source), [])
        self.assertTrue({"--json", "--grams", "--friction", "--start"} <= flags, flags)
        self.assertTrue(callable(cli.main))
        for phrase in ("The hand runs in simulation today", "It is not a score", "report it as a simulation result", "assumed, not measured",
                       "Never state a score you did not get back", "your own memory", "your own scheduler", "with the `caption`"):
            self.assertIn(phrase, text)
        for tool in ("get_physics_level", "run_physics_policy", "record_physics_clip"):
            self.assertIn(tool, [t["name"] for t in TOOLS_SCHEMA])
            self.assertIn(f"`{tool}`", text)


class PluginRunTests(unittest.TestCase):
    def setUp(self):
        self.user_home = Path(tempfile.mkdtemp(prefix="cyberstudio-user-"))
        self.elsewhere = Path(tempfile.mkdtemp(prefix="cyberstudio-cwd-"))

    def env(self, **extra):
        env = {k: v for k, v in os.environ.items() if not k.startswith("CYBERSTUDIO_") and k != "PYTHONPATH"}
        env.update(HOME=str(self.user_home), USERPROFILE=str(self.user_home))
        env.update(extra)
        return env

    def home_of(self, **extra):
        code = "from cyberstudio.paths import HOME; print(HOME)"
        run = subprocess.run([sys.executable, "-c", code], cwd=PLUGIN, env=self.env(**extra), capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)
        return Path(run.stdout.strip()).resolve()

    def test_a_plugin_copy_keeps_bodies_in_the_user_home_not_in_itself(self):
        self.assertEqual(self.home_of(CYBERSTUDIO_PLUGIN="1"), (self.user_home / ".cyberstudio").resolve())
        self.assertEqual(self.home_of(), PLUGIN.resolve())
        self.assertEqual(self.home_of(CYBERSTUDIO_PLUGIN="1", CYBERSTUDIO_HOME=str(self.elsewhere)), self.elsewhere.resolve())

    def test_the_server_starts_the_way_each_client_starts_it(self):
        for client, command, args, cwd, env in launches():
            with self.subTest(client=client):
                requests = [
                    {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": client, "version": "1"}}},
                    {"jsonrpc": "2.0", "method": "notifications/initialized"},
                    {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                    {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "adopt_body", "arguments": {"name": "Plug"}}},
                ]
                run = subprocess.run([sys.executable, *args], cwd=cwd or self.elsewhere, env=self.env(**env), capture_output=True, text=True,
                                     input="".join(json.dumps(r) + "\n" for r in requests), timeout=120)
                self.assertEqual(run.returncode, 0, run.stderr)
                replies = [json.loads(line) for line in run.stdout.splitlines()]
                self.assertEqual([r["id"] for r in replies], [1, 2, 3])
                self.assertEqual(replies[0]["result"]["serverInfo"], {"name": "cyberstudio", "version": __version__})
                self.assertEqual(len(replies[1]["result"]["tools"]), len(TOOLS_SCHEMA))
                adopted = json.loads(replies[2]["result"]["content"][0]["text"])
                self.assertTrue(Path(adopted["workspace_dir"]).resolve().is_relative_to((self.user_home / ".cyberstudio").resolve()), adopted)


if __name__ == "__main__":
    unittest.main()
