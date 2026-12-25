"""What the build script puts in the packages, and how the installer script behaves before it installs anything."""

import gzip
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

import _env
from cyberstudio import __version__
from cyberstudio.mcp_server import TOOLS_SCHEMA

PACKAGING = _env.ROOT / "packaging"
spec = importlib.util.spec_from_file_location("cyberstudio_packaging_build", PACKAGING / "build.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)


class BundleTests(unittest.TestCase):
    def test_the_bundle_manifest_starts_this_version_and_lists_every_tool(self):
        m = build.mcpb_manifest()
        self.assertEqual((m["manifest_version"], m["name"], m["version"], m["author"]), ("0.3", "cyberstudio", __version__, {"name": "CyberOrigin"}))
        self.assertIn("23-DoF", m["description"])
        self.assertIn("Runs in simulation, on the way to a real robot.", m["description"])
        self.assertIn("surrogate", m["long_description"])
        self.assertNotIn("21-DoF", str(m))
        self.assertEqual([t["name"] for t in m["tools"]], [t["name"] for t in TOOLS_SCHEMA])
        for tool in m["tools"]:
            self.assertRegex(tool["description"], r"^\S.{15,}\.$", tool["name"])
        server = m["server"]
        self.assertEqual((server["type"], server["entry_point"]), ("python", "server/run.py"))
        self.assertEqual(server["mcp_config"]["args"], ["${__dirname}/server/run.py", "mcp"])
        self.assertEqual(server["mcp_config"]["env"], {"CYBERSTUDIO_PLUGIN": "1"})
        self.assertTrue((PACKAGING / m["icon"]).read_bytes().startswith(b"\x89PNG"))

    def test_archives_repeat_byte_for_byte_and_keep_the_executable_bit(self):
        tmp = Path(tempfile.mkdtemp(prefix="cyberstudio-zip-"))
        (tmp / "a.sh").write_text("echo a\n", encoding="utf-8")
        (tmp / "b.txt").write_text("b\n", encoding="utf-8")
        files = {"pkg/b.txt": tmp / "b.txt", "pkg/a.sh": tmp / "a.sh"}
        build._zip(tmp / "one.zip", files, executable=["pkg/a.sh"])
        os.utime(tmp / "a.sh", (0, 0))
        build._zip(tmp / "two.zip", dict(reversed(list(files.items()))), executable=["pkg/a.sh"])
        self.assertEqual((tmp / "one.zip").read_bytes(), (tmp / "two.zip").read_bytes())
        with zipfile.ZipFile(tmp / "one.zip") as z:
            modes = {i.filename: (i.external_attr >> 16) & 0o777 for i in z.infolist()}
        self.assertEqual(modes, {"pkg/a.sh": 0o755, "pkg/b.txt": 0o644})

    def test_every_package_file_is_named_by_the_wheel_patterns(self):
        """A file the patterns in pyproject.toml miss is in the checkout and absent from every package built from it."""
        text = (_env.ROOT / "pyproject.toml").read_text(encoding="utf-8")
        start = text.index("cyberstudio = [", text.index("[tool.setuptools.package-data]"))
        patterns = [p.strip().strip('"') for p in text[start + len("cyberstudio = ["):text.index("]", start)].split(",")]
        package = _env.ROOT / "cyberstudio"
        shipped = {p for pattern in patterns for p in package.glob(pattern) if p.is_file()}
        data = {p for p in package.rglob("*") if p.is_file() and p.suffix not in (".py", ".pyc") and p.name != ".DS_Store"}
        self.assertEqual(sorted(str(p.relative_to(package)) for p in data - shipped), [])

    def test_the_install_guide_covers_every_app(self):
        guide = (PACKAGING / "INSTALL.md").read_text(encoding="utf-8")
        for needle in ("sh install.sh", "--uninstall", "connect claude", "connect chatgpt", "connect claude-code", "connect all",
                       "connect chatgpt-web", ".mcpb", "surrogate", "Python 3.9", "It runs in simulation today", "the real robot are the steps after it", "has not been tested"):
            self.assertIn(needle, guide)
        for wrong in ("21-DoF", "CyberHand"):
            self.assertNotIn(wrong, guide)


@unittest.skipIf(sys.platform == "win32" or not shutil.which("sh"), "the installer is a POSIX shell script")
class InstallerScriptTests(unittest.TestCase):
    def run_installer(self, *args, **extra):
        home = Path(tempfile.mkdtemp(prefix="cyberstudio-install-"))
        env = {"HOME": str(home), "PATH": os.environ.get("PATH", "/usr/bin:/bin")}
        env.update(extra)
        run = subprocess.run(["sh", str(PACKAGING / "install.sh"), *args], env=env, capture_output=True, text=True, timeout=120)
        return home, run

    def test_both_scripts_parse(self):
        for name in ("install.sh", "Install CyberStudio.command"):
            run = subprocess.run(["sh", "-n", str(PACKAGING / name)], capture_output=True, text=True, timeout=30)
            self.assertEqual((run.returncode, run.stderr), (0, ""), name)
            self.assertTrue(os.access(PACKAGING / name, os.X_OK), name)

    def test_it_stops_before_touching_anything_when_it_cannot_install(self):
        home, run = self.run_installer("--frobnicate")
        self.assertEqual(run.returncode, 1)
        self.assertIn("unknown option", run.stderr)
        self.assertEqual(list(home.iterdir()), [])
        home, run = self.run_installer()   # the wheel is not next to the script in a checkout
        self.assertEqual(run.returncode, 1)
        self.assertIn("no cyberstudio-*.whl next to this script", run.stderr)
        self.assertEqual(list(home.iterdir()), [])
        home, run = self.run_installer(CYBERSTUDIO_PYTHON="/usr/bin/false")
        self.assertEqual(run.returncode, 1)
        self.assertIn("is not a Python 3.9 or newer", run.stderr)

    def test_uninstall_removes_only_what_the_installer_made(self):
        home, run = self.run_installer("--uninstall")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("No install found", run.stdout)
        prefix = home / ".cyberstudio"
        (prefix / "venv" / "bin").mkdir(parents=True)
        (prefix / "venv" / "pyvenv.cfg").write_text("home = /nowhere\n", encoding="utf-8")
        (prefix / "workspaces" / "adam").mkdir(parents=True)
        (prefix / "workspaces" / "adam" / "MEMORY.md").write_text("kept\n", encoding="utf-8")
        (home / ".local" / "bin").mkdir(parents=True)
        os.symlink(prefix / "venv" / "bin" / "cyberstudio", home / ".local" / "bin" / "cyberstudio")
        run = subprocess.run(["sh", str(PACKAGING / "install.sh"), "--uninstall"], env={"HOME": str(home), "PATH": "/usr/bin:/bin"}, capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertFalse((prefix / "venv").exists())
        self.assertFalse(os.path.lexists(home / ".local" / "bin" / "cyberstudio"))
        self.assertEqual((prefix / "workspaces" / "adam" / "MEMORY.md").read_text(encoding="utf-8"), "kept\n")
        self.assertIn("Your bodies are still in", run.stdout)


class EnglishOnlyTests(unittest.TestCase):
    """The system is English only: no Chinese text in any file that is kept in the repository or packaged."""

    SKIPPED = {"workspaces", "build", "dist", "__pycache__", "real_eval_queue", ".ref", "out", ".git"}
    TEXT = {".py", ".js", ".json", ".html", ".css", ".md", ".txt", ".toml", ".sh", ".command", ".svg", ".gz"}
    BLOCKS = ((0x2E80, 0x9FFF), (0xF900, 0xFAFF), (0xFF00, 0xFFEF), (0x20000, 0x2FA1F))   # CJK scripts, their punctuation and full-width forms

    def test_no_file_holds_chinese_text(self):
        written = re.compile("[" + "".join(f"{chr(a)}-{chr(b)}" for a, b in self.BLOCKS) + "]")
        escaped = re.compile(r"\\u(?:2[eE][89a-fA-F][0-9a-fA-F]|2[fF][0-9a-fA-F]{2}|[3-9][0-9a-fA-F]{3}|[fF](?:9|[aA]|[fF])[0-9a-fA-F]{2})")   # the same blocks, written as escapes
        found = []
        for path in sorted(_env.ROOT.rglob("*")):
            rel = path.relative_to(_env.ROOT)
            if path.suffix not in self.TEXT or self.SKIPPED & set(rel.parts) or rel.parts[0] == "arena" or any(p.endswith(".egg-info") for p in rel.parts) or not path.is_file():
                continue
            raw = path.read_bytes()
            try:
                text = (gzip.decompress(raw) if path.suffix == ".gz" else raw).decode("utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            for number, line in enumerate(text.split("\n"), 1):
                if written.search(line) or escaped.search(line):
                    found.append(f"{rel}:{number}")
                    break
        self.assertEqual(found, [])

    def test_no_second_language_field_is_left(self):
        from cyberstudio import arena, engine
        data = json.dumps([arena.RULES, arena.LIMITS, arena.load_season(arena.DEFAULT_SEASON), arena.units(), engine.task_meta()], default=str)
        for name in ("name_cn", "label_cn", "title_cn", "residual_cn", '"cn"', '"zh"'):
            self.assertNotIn(name, data)


if __name__ == "__main__":
    unittest.main()
