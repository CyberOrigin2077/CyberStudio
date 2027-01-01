"""The static copy of the Studio screens: what packaging/pages.py writes for a host that only hands out files."""

import importlib.util
import json
import re
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

import _env
from cyberstudio.paths import WEB_ROOT
from cyberstudio.server import PHYSICS_COMPONENTS

spec = importlib.util.spec_from_file_location("cyberstudio_packaging_pages", _env.ROOT / "packaging" / "pages.py")
pages = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pages)

BASE = "/CyberStudio"


class PageReferences(HTMLParser):
    """Read HTML attributes, including templates, without treating JS string fragments as filenames."""

    def __init__(self):
        super().__init__()
        self.addresses = []
        self.scripts = []

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if key in ("href", "src", "poster") and value and value.startswith("/"):
                self.addresses.append(value)
                if tag == "script" and key == "src":
                    self.scripts.append(value)


class RewriteTests(unittest.TestCase):
    def test_addresses_get_the_base_and_screens_become_folders(self):
        rewrite = pages.rewriter(BASE)
        self.assertEqual(rewrite('<link href="/assets/flow.css"><a href="/">'), '<link href="/CyberStudio/assets/flow.css"><a href="/CyberStudio/">')
        self.assertEqual(rewrite("fetch('/api/flow'); v.src = '/media/ego_full.mp4'"), "fetch('/CyberStudio/api/flow'); v.src = '/CyberStudio/media/ego_full.mp4'")
        self.assertEqual(rewrite("href: '/physics/recordings?scene=' + id"), "href: '/CyberStudio/physics/recordings/?scene=' + id")
        self.assertEqual(rewrite('{"to": "/mimic#pinch", "from": "/physics"}'), '{"to": "/CyberStudio/mimic/#pinch", "from": "/CyberStudio/physics/"}')
        self.assertEqual(rewrite("src: url(/assets/fonts/a.woff2)"), "src: url(/CyberStudio/assets/fonts/a.woff2)")
        self.assertEqual(rewrite("import * as T from '/assets/salon/three.js';"), "import * as T from '/CyberStudio/assets/salon/three.js';")
        self.assertEqual(rewrite("href: '/manual/' + doc, <a href=\"/manual/start/install/\">"), "href: '/CyberStudio/manual/' + doc, <a href=\"/CyberStudio/manual/start/install/\">")

    def test_what_is_not_an_address_of_the_app_stays(self):
        rewrite = pages.rewriter(BASE)
        for text in ('FS.mkdir("/home/web_user")', "a / b", "'/float'", 'href="https://example.com/pinch"', "the '/workspace' bench"):
            self.assertEqual(rewrite(text), text)

    def test_at_the_root_of_a_host_only_the_folders_change(self):
        rewrite = pages.rewriter("")
        self.assertEqual(rewrite('<a href="/pinch"><img src="/assets/a.svg"><a href="/">'), '<a href="/pinch/"><img src="/assets/a.svg"><a href="/">')


class CopyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = Path(cls.tmp.name) / "site"
        cls.count = pages.build(cls.out, BASE, link=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def file_of(self, address: str) -> Path:
        """The file a static host hands out for an address, with the same rules as pages_static.js."""
        self.assertTrue(address.startswith(BASE + "/"), address)
        path, _, query = address[len(BASE):].partition("#")[0].partition("?")
        fields = dict(part.split("=", 1) for part in query.split("&") if "=" in part)
        if path == "/api/physics/parameters":
            path = "/assets/physics/" + (fields["scene"] + "-parameters.json" if "scene" in fields else "physics-parameters.zip")
        elif path == "/api/physics/objects":
            path = "/assets/physics/live/downloads/" + fields["scene"] + ("-" + fields["body"] if "body" in fields else "") + ".zip"
        elif path.startswith("/api/"):
            path += ".json"
        return self.out / (path.lstrip("/") + ("index.html" if path.endswith("/") else ""))

    def test_every_screen_of_the_flow_is_a_folder_and_the_practice_screens_are_left_out(self):
        routes = pages.routes()
        self.assertEqual(self.count["screens"], len(routes))
        for route in ("/", "/data", "/scene", "/scribe", "/pinch", "/fit", "/slide", "/physics", "/physics/recordings", "/attributes", "/mimic", "/mimic/bench", "/measure", "/memory", "/play", "/try", "/challenges", "/objects/challenge"):
            self.assertIn(route, routes)
            html = (self.out / route.strip("/") / "index.html").read_text(encoding="utf-8")
            self.assertEqual(html.count("const BASE = '/CyberStudio', EVENTS = '';"), 1, route)
            self.assertLess(html.index("const BASE ="), html.index("<link"), route)   # the lines run before anything is asked for
        for route in ("/workspace", "/replay", "/arena"):
            self.assertNotIn(route, routes)
            self.assertFalse((self.out / route.strip("/")).exists(), route)
        self.assertIn('href="/CyberStudio/"', (self.out / "404.html").read_text(encoding="utf-8"))

    def test_physics_routes_share_the_shell_and_load_a_real_nested_page(self):
        # Public deep links always get the workspace. The same-origin frame
        # address must resolve to its own page, never recursively to the shell.
        shell = self.file_of(BASE + "/try/").read_text(encoding="utf-8")
        self.assertIn(f'src="{BASE}/assets/physics-desk.js"', shell)
        self.assertIn('<template id="trial-template">', shell)
        self.assertFalse((self.out / "_physics" / "try").exists())
        desk = self.file_of(BASE + "/assets/physics-desk.js").read_text(encoding="utf-8")
        self.assertIn("base+'/_physics'", desk)
        self.assertIn("keyPath(u.pathname)", desk)
        for route in ("/pinch", "/cyberphysics", "/fit", "/slide", "/play", "/physics",
                      "/physics/recordings", "/attributes", "/objects/challenge"):
            with self.subTest(route=route):
                self.assertIn("'" + BASE + route + "/':", desk)
                self.assertEqual(self.file_of(BASE + route + "/").read_text(encoding="utf-8"), shell)
                pane = self.file_of(BASE + "/_physics" + route + "/").read_text(encoding="utf-8")
                self.assertIn(f'src="{BASE}/assets/physics-pane.js"', pane)
                self.assertIn(f'href="{BASE}/assets/physics-pane.css"', pane)
                self.assertEqual(pane.count("const BASE = '/CyberStudio', EVENTS = '';"), 1)
                self.assertNotIn("physics-desk.js", pane)
        for name in ("three.bundle", "studio", "vocab", "twin", "challenge", "events", "pinch-ui",
                     "codex-journey", "physics-try"):
            self.assertIn("'" + name + "'", desk)
            self.assertTrue(self.file_of(f"{BASE}/assets/{name}.js").is_file(), name)

    def test_object_examples_are_read_only_and_contain_no_local_results(self):
        bundle = json.loads(self.file_of(BASE + "/api/object-trial").read_text(encoding="utf-8"))
        self.assertEqual(set(bundle), set(pages.OBJECTS))
        self.assertTrue({"bottle-cap","pet-bottle","spatula","funnel","biscuit"} <= set(bundle))
        for slug, item in bundle.items():
            self.assertEqual(item["object"], slug)
            self.assertEqual(item["rules"]["trials"], 20)
            self.assertEqual(item["hand"],"Wuji Hand 2.2")
            self.assertTrue(item["library"])
            self.assertTrue(self.file_of(item["thumb"]).is_file(), item["thumb"])
            self.assertFalse(set(item) & {"board", "trials", "run", "result", "archive"})
        self.assertFalse(list((self.out / "assets/attributes").glob("clip-*.mp4")))
        self.assertFalse(list((self.out / "assets/attributes").glob("cell-*.jpg")))
        self.assertEqual(json.loads(self.file_of(BASE + "/api/codex-play").read_text(encoding="utf-8")), {"job": None})
        self.assertFalse((self.out / "bench-files").exists())
        page = self.file_of(BASE + "/mimic/bench/").read_text(encoding="utf-8")
        self.assertNotIn('href="/bench-files/', page)

    def test_no_address_is_left_at_the_root_of_the_host(self):
        names = "|".join(sorted((re.escape(r.strip("/")) for r in pages.routes() if r != "/"), key=len, reverse=True))
        left = re.compile(r"""["'`(]/(?:assets|api|media|manual)/|["'`]/(?:%s)["'`#?]|href\s*[:=]\s*["']/["']""" % names)
        lines = pages.static_lines(BASE, apart=pages.stored_apart())
        manual = self.out / "manual"   # its pages quote addresses of the app as text, and link with relative addresses only
        for path in self.out.rglob("*"):
            if path.suffix in pages.TEXT and "vendor" not in path.parts and manual not in path.parents and path.stat().st_size <= pages.MAX_TEXT:
                text = path.read_text(encoding="utf-8").replace(lines, "")
                self.assertIsNone(left.search(text), f"{path.relative_to(self.out)}: {left.search(text)}")

    def test_every_screen_leads_back_to_the_repository(self):
        repo = "https://github.com/CyberOrigin2077/CyberStudio"
        flow = (self.out / "assets" / "flow.js").read_text(encoding="utf-8")
        self.assertIn(f"const REPO = '{repo}';", flow)
        self.assertIn("id: 'flow-repo', href: REPO", flow)   # the title bar that most screens share
        for route in pages.routes():
            html = (self.out / route.strip("/") / "index.html").read_text(encoding="utf-8")
            if f'href="{repo}"' in html:
                continue
            # The workbench creates its header in the script actually loaded
            # by the page. An unrelated file elsewhere in assets is not enough.
            references = PageReferences()
            references.feed(html)
            scripts = references.scripts
            self.assertIn(f"{BASE}/assets/flow.js", scripts, route)
            external = (self.file_of(src).read_text(encoding="utf-8") for src in scripts
                        if src.startswith(BASE + "/assets/") and src.endswith(".js"))
            self.assertTrue("Flow.header(" in html or any("Flow.header(" in js for js in external), route)

    def test_third_party_code_is_copied_untouched(self):
        for path in (WEB_ROOT / "assets").rglob("vendor/*.js"):
            self.assertEqual((self.out / "assets" / path.relative_to(WEB_ROOT / "assets")).read_bytes(), path.read_bytes(), path.name)

    def test_what_a_screen_names_is_in_the_copy(self):
        seen = 0
        for page in self.out.rglob("index.html"):
            references = PageReferences()
            references.feed(page.read_text(encoding="utf-8"))
            for address in references.addresses:
                self.assertTrue(self.file_of(address).is_file(), f"{page.relative_to(self.out)} names {address}")
                seen += 1
        self.assertGreater(seen, 60)

    def test_the_answers_of_the_app_are_files(self):
        flow = json.loads((self.out / "api" / "flow.json").read_text(encoding="utf-8"))
        self.assertEqual(set(flow["stages"]), {"data", "scribe", "mimic", "physics", "memory"})
        for side in flow["loop"].values():
            for key in ("from", "to"):
                self.assertTrue(self.file_of(side[key]).is_file(), side[key])
        memory = json.loads((self.out / "api" / "memory.json").read_text(encoding="utf-8"))
        self.assertTrue(memory["chains"])
        for address in re.findall(r'"(/[a-z][^"\s]*)"', json.dumps(memory)):
            self.assertTrue(self.file_of(address).is_file(), address)
        media = json.loads((self.out / "api" / "media.json").read_text(encoding="utf-8"))
        self.assertIn("ego_full.mp4", media["files"])
        for name in media["files"]:
            self.assertTrue((self.out / "media" / name).is_file(), name)

    def test_the_first_screen_reads_its_challenges_from_a_file_of_the_copy(self):
        listed = json.loads((self.out / "api" / "play" / "challenge.json").read_text(encoding="utf-8"))
        self.assertTrue(listed["default"])
        self.assertTrue(any(c["pair"] for c in listed["challenges"]))
        for c in listed["challenges"]:
            public = "https://cyberorigin2077.github.io/CyberStudio"
            self.assertEqual(c["links"], {"try": f"{BASE}/try/?c={c['ref']}", "play": f"{BASE}/play/?c={c['ref']}",   # no workspace: the copy has none
                                          "public": f"{public}/try/?c={c['ref']}", "public_list": f"{public}/api/play/challenge.json"})
            for address in (c["links"]["try"], c["links"]["play"], *(r["replay"] for r in c["runs"])):
                self.assertTrue(self.file_of(address).is_file(), address)
        page = (self.out / "try" / "index.html").read_text(encoding="utf-8")
        default = next(c for c in listed["challenges"] if c["id"] == listed["default"])
        self.assertEqual(default["question"], "Can you get this piece inside the circle?")
        trial = self.file_of(BASE + "/assets/physics-try.js").read_text(encoding="utf-8")
        self.assertIn("Challenge.list()", trial)
        self.assertIn("Lift the Christmas tree base and set it down inside the circle.", trial)
        self.assertIn('id="task"', page)
        self.assertNotIn('href="/workspace"', page)
        self.assertIn(f'<a href="{BASE}/" id="nav-how">', page)
        self.assertTrue((self.out / "assets" / "challenge.js").is_file())
        self.assertTrue((self.out / "assets" / "events.js").is_file())
        self.assertNotIn("to-workspace", (self.out / "api" / "play" / "challenge.json").read_text(encoding="utf-8"))

    @unittest.skipUnless(pages.MANUAL.is_file(), "the manual is built from a checkout of the repository")
    def test_the_manual_is_in_the_copy_and_the_two_lead_to_each_other(self):
        self.assertGreater(self.count["manual"], 60)
        page = self.file_of(BASE + "/try/").read_text(encoding="utf-8")
        self.assertIn(f'src="{BASE}/assets/flow.js"', page)
        self.assertIn(f'src="{BASE}/assets/physics-desk.js"', page)
        flow = self.file_of(BASE + "/assets/flow.js").read_text(encoding="utf-8")
        desk = self.file_of(BASE + "/assets/physics-desk.js").read_text(encoding="utf-8")
        self.assertIn(f"id: 'flow-docs', href: '{BASE}/manual/' + doc", flow)
        self.assertIn("text: 'Docs'", flow)
        self.assertIn("by('flow-docs')", desk)
        self.assertIn(f"docs.href='{BASE}/manual/'", desk)
        self.assertIn("try:'tutorials/first-screen/'", desk)
        self.assertTrue(self.file_of(BASE + "/manual/tutorials/first-screen/").is_file())
        for page in ("modules/cyberdata", "modules/cyberphysics", "tutorials/first-policy", "tutorials/attributes", "start/install"):   # what the screens of the copy name
            self.assertTrue((self.out / "manual" / page / "index.html").is_file(), page)
        tutorial = (self.out / "manual" / "tutorials" / "first-screen" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="to-app" href="../../../"', tutorial)
        self.assertIn('id="open-screen" href="../../../try/"', tutorial)
        local = (self.out / "manual" / "tutorials" / "practice-and-verify" / "index.html").read_text(encoding="utf-8")
        self.assertNotIn('id="open-screen"', local)
        for html in (self.out / "manual").rglob("index.html"):   # every screen a page of the manual opens is a folder of the copy
            text = html.read_text(encoding="utf-8")
            self.assertIsNone(re.search(r'(?:href|src)="/(?!/)', text), html.relative_to(self.out))   # nothing points at the root of the host
            for href in re.findall(r'<a (?:class="screen"|id="open-screen") href="([^"]+)"', text):
                self.assertTrue((html.parent / href / "index.html").resolve().is_file(), f"{html.relative_to(self.out)} -> {href}")

    def test_the_pictures_for_a_browser_without_3d_are_in_the_copy(self):
        listed = json.loads((self.out / "api" / "play" / "challenge.json").read_text(encoding="utf-8"))
        first = next(c for c in listed["challenges"] if c["id"] == listed["default"])
        self.assertTrue(first["frames"].startswith(BASE + "/assets/play/frames/"))
        doc = json.loads(self.file_of(first["frames"]).read_text(encoding="utf-8"))
        self.assertEqual(doc["level_sha256"], listed["level_sha256"])
        for run in doc["runs"].values():
            for name in run["files"]:
                self.assertTrue(self.file_of(name).is_file(), name)

    def test_a_copy_sends_events_only_when_it_is_built_with_a_receiver(self):
        page = (self.out / "try" / "index.html").read_text(encoding="utf-8")
        self.assertIn("EVENTS = '';", page)   # this copy was built without one
        with_one = pages.static_lines(BASE, " https://events.example/in ")
        self.assertIn("EVENTS = 'https://events.example/in';", with_one)
        self.assertIn("if (EVENTS) document.documentElement.dataset.events = EVENTS;", with_one)
        for bad in ("javascript:alert(1)", "https://a.example/'; alert(1); '", "//a.example", "events.example", "https://a.example/?q=<script>"):
            with self.assertRaises(SystemExit, msg=bad):
                pages.static_lines(BASE, bad)

    def test_what_git_lfs_holds_is_left_out_and_its_links_go_to_where_it_is_handed_out(self):
        apart = pages.stored_apart()
        self.assertEqual(self.count["apart"], len(apart))
        self.assertIn("/assets/physics/live/kitchen/collection.zip", apart)
        self.assertIn("/assets/physics/live/kitchen/action/164907.blend", apart)
        for address in apart:
            self.assertTrue((WEB_ROOT / address.lstrip("/")).is_file(), address)
            self.assertFalse((self.out / address.lstrip("/")).exists(), address)
        # What plays on a screen is an ordinary file, and it is in the copy.
        self.assertNotIn("/assets/physics/live/kitchen/video/164907.mp4", apart)
        self.assertTrue((self.out / "assets/physics/live/kitchen/video/164907.mp4").is_file())
        for path in self.out.rglob("*"):   # no note of Git LFS is handed out in place of a file
            if path.is_file() and path.stat().st_size < 1024:
                self.assertFalse(path.read_bytes().startswith(pages.LFS_NOTE), path)
        page = (self.out / "physics" / "recordings" / "index.html").read_text(encoding="utf-8")
        self.assertIn(f"const MEDIA = '{pages.MEDIA}', APART = new Set([", page)
        self.assertIn(json.dumps("/assets/physics/live/kitchen/collection.zip"), page)
        self.assertIn("MEDIA = 'https://files.example/web', APART = new Set([\"/assets/a.zip\"]);", pages.static_lines(BASE, "", " https://files.example/web/ ", ["/assets/a.zip"]))
        for bad in ("javascript:alert(1)", "https://a.example/'; alert(1); '", "//a.example"):
            with self.assertRaises(SystemExit, msg=bad):
                pages.static_lines(BASE, "", bad)

    def test_every_physics_download_has_its_file(self):
        self.assertTrue(self.file_of(BASE + "/api/physics/parameters").is_file())
        for scene, bodies in PHYSICS_COMPONENTS.items():
            records = json.loads(self.file_of(f"{BASE}/api/physics/parameters?scene={scene}").read_text(encoding="utf-8"))["records"]
            self.assertTrue(records, scene)
            self.assertTrue(self.file_of(f"{BASE}/api/physics/objects?scene={scene}").is_file(), scene)
            for body in bodies:
                self.assertTrue(self.file_of(f"{BASE}/api/physics/objects?scene={scene}&body={body}").is_file(), f"{scene} {body}")


if __name__ == "__main__":
    unittest.main()
