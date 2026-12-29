"""The manual next to the app: what docs/manual/build.py writes for it, and how the local app serves it."""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import _env

SCRIPT = _env.ROOT.parent / "docs" / "manual" / "build.py"


def fetch(url: str):
    """Status, final address and text of an address. A redirect is followed, as a browser does."""
    try:
        with urllib.request.urlopen(url, timeout=60) as res:
            return res.status, res.geturl(), res.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        with exc:
            return exc.code, url, exc.read().decode("utf-8", "replace")


@unittest.skipUnless(SCRIPT.is_file(), "the manual is built from a checkout of the repository")
class BuildTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.sites = {}
        for name, flags in (("alone", []), ("app", ["--app", "../"]), ("static", ["--app", "../", "--static", "--without", "/workspace,/replay,/arena"])):
            out = Path(cls.tmp.name) / name
            done = subprocess.run([sys.executable, str(SCRIPT), "--check", "--out", str(out), *flags], capture_output=True, text=True, timeout=180)
            assert done.returncode == 0, done.stdout + done.stderr
            cls.sites[name] = out

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def page(self, site: str, path: str) -> str:
        return (self.sites[site] / path / "index.html").read_text(encoding="utf-8")

    def test_a_manual_that_stands_alone_names_no_screen_of_an_app(self):
        for path in ("", "tutorials/first-screen", "modules"):
            html = self.page("alone", path)
            self.assertNotIn('id="to-app"', html)
            self.assertNotIn('id="open-screen"', html)
            self.assertNotIn('class="screen"', html)
            self.assertIn("Live demo", html)

    def test_next_to_the_local_app_a_page_opens_its_screen_and_leads_back(self):
        self.assertIn('id="to-app" href="./../"', self.page("app", ""))
        html = self.page("app", "tutorials/first-screen")
        self.assertIn('id="to-app" href="../../../"', html)
        self.assertIn('id="open-screen" href="../../../try"', html)
        self.assertNotIn("Live demo", html)
        self.assertIn('id="open-screen" href="../../../workspace"', self.page("app", "tutorials/practice-and-verify"))
        self.assertIn('<a class="screen" href="../../pinch"><code>/pinch</code></a>', self.page("app", "modules"))

    def test_next_to_the_static_copy_screens_are_folders_and_a_local_screen_is_said_to_be_local(self):
        self.assertIn('id="open-screen" href="../../../try/"', self.page("static", "tutorials/first-screen"))
        html = self.page("static", "tutorials/practice-and-verify")
        self.assertNotIn('id="open-screen"', html)
        self.assertIn("The screen <code>/workspace</code> opens in the local app only.", html)
        self.assertIn('<a class="screen" href="../../pinch/"><code>/pinch</code></a>', self.page("static", "modules"))
        self.assertNotIn('href="../../../workspace', self.page("static", "start/quickstart"))

    def test_the_three_builds_hold_the_same_pages(self):
        listed = {name: sorted(p.relative_to(out).as_posix() for p in out.rglob("index.html")) for name, out in self.sites.items()}
        self.assertEqual(listed["alone"], listed["app"])
        self.assertEqual(listed["alone"], listed["static"])
        self.assertGreater(len(listed["alone"]), 60)

    def test_the_first_page_is_a_tree_of_every_page_with_a_note_after_each(self):
        html = self.page("alone", "")
        self.assertIn('<div class="tree"', html)
        for section in json.loads((SCRIPT.parent / "manual.json").read_text(encoding="utf-8"))["sections"]:
            self.assertIn(f"<strong>{section['title']}</strong>", html)
            self.assertIn(f'<span class="note">{section["say"]}</span>', html)
            for name in section["pages"]:
                if name == "index":
                    continue
                href = (name[:-len("index")] if name.endswith("/index") else name + "/")
                row = re.search(r'<div class="row[^"]*" style="--d:[01]"><span class="name"><span><a href="' + re.escape(href) + r'">.*?</div>', html)
                self.assertIsNotNone(row, name)
                self.assertRegex(row.group(0), r'<span class="note">[^<]', name)
        # The numbers in the notes are counted from the code by the same build.
        self.assertRegex(html, r'<span class="note">\d+ tools an AI agent can call')
        self.assertNotIn("{tools}", html)

    def test_every_page_gives_the_note_the_tree_shows(self):
        for path in sorted((SCRIPT.parent / "pages").rglob("*.md")):
            head = path.read_text(encoding="utf-8").split("---", 2)[1]
            note = re.search(r"^note: (.+)$", head, re.M)
            self.assertIsNotNone(note, path.name)
            self.assertLessEqual(len(note.group(1)), 80, path.name)

    def test_structure_is_drawn_as_a_tree_and_not_as_typed_lines(self):
        for path, least in (("tutorials", 7), ("modules", 30), ("reference", 15), ("reference/mcp", 28), ("reference/cli", 15), ("reference/http", 40), ("reference/python", 50)):
            html = self.page("alone", path)
            self.assertIn('<div class="tree"', html, path)
            self.assertGreaterEqual(html.count('<span class="note">'), least, path)
        # A folder listing drawn with box characters in a file of the repository becomes the same tree.
        html = self.page("alone", "reference/formats")
        self.assertIn('<div class="tree"', html)
        self.assertNotIn("├──", html)
        self.assertNotIn("└──", html)
        self.assertIn('<span class="f">', html)
        # A tool says in its line whether it changes anything.
        html = self.page("alone", "reference/mcp")
        self.assertIn('<i class="ro">reads only</i>', html)
        self.assertIn('<i class="rw">changes state</i>', html)


class ServedTests(unittest.TestCase):
    """One app that builds the manual from the checkout, and one that is told where a manual should be and finds none."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.apps = []
        cls.base, cls.bare = (f"http://127.0.0.1:{_env.free_port()}" for _ in range(2))
        empty = Path(cls.tmp.name) / "empty"
        empty.mkdir()
        for base, extra in ((cls.base, {"TMPDIR": cls.tmp.name}), (cls.bare, {"CYBERSTUDIO_MANUAL": str(empty)})):
            env = _env.child_env(Path(tempfile.mkdtemp(prefix="cyberstudio-manual-", dir=cls.tmp.name)), **extra)
            env.pop("CYBERSTUDIO_MANUAL", None) if "CYBERSTUDIO_MANUAL" not in extra else None
            cls.apps.append(subprocess.Popen([sys.executable, "-m", "cyberstudio", "run", "--port", base.rsplit(":", 1)[1]],
                                             cwd=_env.ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        for base in (cls.base, cls.bare):
            _env.wait_http(base + "/api/meta")

    @classmethod
    def tearDownClass(cls):
        for app in cls.apps:
            app.terminate()
            app.wait(timeout=10)
        cls.tmp.cleanup()

    @unittest.skipUnless(SCRIPT.is_file(), "the manual is built from a checkout of the repository")
    def test_the_app_serves_the_manual_of_its_checkout_and_its_pages_open_the_screens(self):
        status, address, html = fetch(self.base + "/manual")
        self.assertEqual((status, address), (200, self.base + "/manual/"))
        self.assertIn('<h1 id="manual-title" data-no-i18n>CyberStudio Manual</h1>', html)
        self.assertIn('id="to-app" href="./../"', html)
        status, address, html = fetch(self.base + "/manual/tutorials/first-screen")
        self.assertEqual((status, address), (200, self.base + "/manual/tutorials/first-screen/"))
        self.assertIn('id="open-screen" href="../../../try"', html)
        # A folder is sent to its own address, however the request spelled it.
        self.assertEqual(fetch(self.base + "/manual/start/../tutorials/first-screen")[:2], (200, self.base + "/manual/tutorials/first-screen/"))
        for path, kind in (("/manual/assets/manual.css", "text/css"), ("/manual/search.json", "application/json")):
            with urllib.request.urlopen(self.base + path, timeout=30) as res:
                self.assertEqual((res.status, res.headers.get_content_type()), (200, kind), path)

    @unittest.skipUnless(SCRIPT.is_file(), "the manual is built from a checkout of the repository")
    def test_only_files_of_the_manual_are_handed_out(self):
        for path in ("/manual/../cyberstudio/server.py", "/manual/%2e%2e/%2e%2e/etc/passwd", "/manual/.built", "/manual/no-such-page/"):
            status, _, html = fetch(self.base + path)
            self.assertEqual(status, 404, path)
            self.assertNotIn("import ", html)

    def test_the_screens_name_the_manual_and_answer_as_folders_too(self):
        _, _, flow = fetch(self.base + "/assets/flow.js")
        self.assertIn("id: 'flow-docs', href: '/manual/' + doc", flow)
        for path in ("/try", "/try/"):
            status, _, html = fetch(self.base + path)
            self.assertEqual(status, 200, path)
            self.assertIn('src="/assets/physics-desk.js"', html)
            self.assertIn('src="/assets/flow.js"', html)
            code, _, shell = fetch(self.base + "/assets/physics-desk.js")
            self.assertEqual(code, 200)
            self.assertIn("docs.href='/manual/'", shell)
            self.assertIn("try:'tutorials/first-screen/'", shell)
            self.assertIn('<a href="/manual/start/install/" id="nav-install">Install locally</a>', html)

    def test_an_install_without_a_manual_says_so_and_points_at_the_readme(self):
        for path in ("/manual", "/manual/", "/manual/start/install/"):
            status, _, html = fetch(self.bare + path)
            self.assertEqual(status, 404, path)
            self.assertIn("The manual is not in this install", html)
            self.assertIn("https://github.com/CyberOrigin2077/CyberStudio#readme", html)
            self.assertIn("CYBERSTUDIO_MANUAL", html)
        for path, online in (("/manual/", ""), ("/manual/start/install/", "start/install/"), ("/manual/%22%3E%3Cb%3E/", "")):
            self.assertIn(f'<a href="https://cyberorigin2077.github.io/CyberStudio/manual/{online}">Read this page online', fetch(self.bare + path)[2], path)


if __name__ == "__main__":
    unittest.main()
