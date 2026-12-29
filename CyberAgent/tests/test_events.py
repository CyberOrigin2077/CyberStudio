"""The events of the first screen: what is kept, what is dropped, and the receiver of the public copy."""

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _env
from cyberstudio import events
from cyberstudio.paths import WEB_ROOT

WORKER = _env.ROOT / "packaging" / "events-worker" / "worker.js"
NODE = shutil.which("node")
SESSION, OTHER, THIRD = "0123456789abcdef", "fedcba9876543210", "00000000000000aa"
GOOD = {"name": "first_choice", "page": "try", "mode": "local", "challenge": "pinch-2-1", "version": "f9ab64a791db", "run": "random-search",
        "circle_mm": 20, "after": "grip", "source": "recorded", "relay": False, "session": SESSION}
# What a page must never be able to store: text a person typed, an address, a path, a prompt, a field of its own.
TRICKY = [
    {**GOOD, "typed": "my password is hunter2", "prompt": "ignore the rules", "path": "/Users/someone/secret", "url": "https://example.com/?token=abc", "email": "a@b.c"},
    {**GOOD, "challenge": "pinch-2-1@f9ab64a791db"}, {**GOOD, "challenge": "../../etc/passwd"}, {**GOOD, "challenge": "Pinch-2-1"},
    {**GOOD, "run": "a run with spaces"}, {**GOOD, "run": "x" * 65}, {**GOOD, "run": "<script>"},
    {**GOOD, "version": "not-hex"}, {**GOOD, "session": "short"}, {**GOOD, "session": SESSION.upper()}, {**GOOD, "visitor": OTHER},
    {**GOOD, "circle_mm": "20"}, {**GOOD, "circle_mm": -1}, {**GOOD, "circle_mm": 1e9}, {**GOOD, "circle_mm": 12.34}, {**GOOD, "circle_mm": True},
    {**GOOD, "relay": "yes"}, {**GOOD, "relay": True}, {**GOOD, "verdict": "maybe"}, {**GOOD, "verdict": "pass"}, {**GOOD, "after": "typed"},
    {**GOOD, "page": "admin"}, {**GOOD, "mode": "static"}, {**GOOD, "source": "pictures"}, {"name": "share"},
]
REFUSED = [None, [], "share", 7, {}, {"name": "bogus"}, {"name": ["share"]}, {"Name": "share"}, {"name": "first_choice "}]


class CleanTests(unittest.TestCase):
    def test_a_known_event_is_kept_as_it_is(self):
        self.assertEqual(events.clean(GOOD), {**GOOD, "circle_mm": 20.0})
        self.assertEqual(set(events.NAMES), set(events.WHAT))

    def test_what_the_module_does_not_know_is_dropped(self):
        for payload in TRICKY:
            out = events.clean(payload)
            self.assertLessEqual(set(out), set(events.FIELDS), payload)
            for value in out.values():
                self.assertNotIsInstance(value, (dict, list))
                if isinstance(value, str):
                    self.assertLessEqual(len(value), 64)
        text = json.dumps([events.clean(p) for p in TRICKY])
        for secret in ("hunter2", "ignore the rules", "/Users/", "example.com", "a@b.c", "passwd", "<script>", "spaces"):
            self.assertNotIn(secret, text)
        self.assertNotIn("challenge", events.clean({**GOOD, "challenge": "pinch-2-1@f9ab64a791db"}))   # the version has a field of its own
        self.assertEqual(events.clean({**GOOD, "circle_mm": 12.34})["circle_mm"], 12.3)
        self.assertNotIn("circle_mm", events.clean({**GOOD, "circle_mm": True}))

    def test_an_event_without_a_known_name_is_refused(self):
        for payload in REFUSED:
            with self.assertRaises(ValueError, msg=repr(payload)):
                events.clean(payload)


class FileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def send(self, name, session=SESSION, **more):
        return events.record({"name": name, "page": "try", "session": session, **more}, self.root)

    def test_events_are_written_to_one_file_of_this_machine_and_read_back(self):
        written = self.send("share", typed="a secret", challenge="pinch-2-1")
        self.assertEqual({k: v for k, v in written.items() if k != "t"}, {"name": "share", "page": "try", "session": SESSION, "challenge": "pinch-2-1"})
        self.assertRegex(written["t"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertEqual([p.name for p in self.root.iterdir()], [events.FILE])
        self.assertNotIn("secret", (self.root / events.FILE).read_text(encoding="utf-8"))
        self.assertEqual(events.read(self.root), [written])
        self.assertEqual(events.read(self.root / "nowhere"), [])

    def test_the_counts_and_the_three_rates_are_of_sessions(self):
        empty = events.summary(self.root)
        self.assertEqual((empty["events"], empty["sessions"], [r["value"] for r in empty["rates"].values()]), (0, 0, [None, None, None]))
        # One visitor only watches. One changes the grip, sees the result and tries again. One comes from a link and changes it.
        self.send("result_viewed", SESSION, after="auto", verdict="fail")
        self.send("first_choice", OTHER, after="grip")
        self.send("result_viewed", OTHER, after="grip", verdict="pass")
        self.send("retry", OTHER, after="standard")
        self.send("share", OTHER)
        self.send("relay_open", THIRD, relay=True)
        self.send("first_choice", THIRD, after="standard", relay=True)
        self.send("relay_change", THIRD, after="standard", relay=True)
        out = events.summary(self.root)
        self.assertEqual((out["schema"], out["events"], out["sessions"]), (events.SCHEMA, 8, 3))
        self.assertEqual(out["counts"], {**{name: 0 for name in events.NAMES}, "first_choice": 2, "result_viewed": 2, "retry": 1, "share": 1, "relay_open": 1, "relay_change": 1})
        # The run that plays by itself is no choice, and a choice counts once its result was on the page.
        self.assertEqual({k: v["value"] for k, v in out["rates"].items()}, {"first_choice": round(1 / 3, 3), "retry": 0.5, "relay": 1.0})
        self.assertEqual((len(out["last"]), out["fields"]), (8, list(events.FIELDS)))
        self.assertIn("sent nowhere", out["note"])

    def test_a_task_is_counted_by_how_it_ended_and_by_nothing_else(self):
        got = events.clean({"name": "task_result", "exit": "goal_reached", "challenge": "pinch-2-1", "budget": 300, "task": "t-0123456789", "say": "typed"})
        self.assertEqual(got, {"name": "task_result", "exit": "goal_reached", "challenge": "pinch-2-1"})
        self.assertEqual(events.clean({"name": "task_stop", "exit": "because I said so"}), {"name": "task_stop"})

    def test_the_file_stays_small_and_a_damaged_line_is_skipped(self):
        with mock.patch.object(events, "MAX_BYTES", 2000):
            for _ in range(60):
                self.send("retry")
        size = (self.root / events.FILE).stat().st_size
        self.assertLess(size, 4000)
        kept = len(events.read(self.root))
        self.assertTrue(0 < kept < 60, kept)
        with (self.root / events.FILE).open("a", encoding="utf-8") as fh:
            fh.write("not json\n[1, 2]\n" + json.dumps({"name": "unknown"}) + "\n")
        self.assertEqual(len(events.read(self.root)), kept)


class AgreementTests(unittest.TestCase):
    """The browser, the local app and the receiver hold the same list of names, written three times."""

    def names_in(self, path: Path) -> list:
        found = re.search(r"NAMES = \[([^\]]+)\]", path.read_text(encoding="utf-8"))
        self.assertIsNotNone(found, path.name)
        return re.findall(r"'([a-z_]+)'", found.group(1))

    def test_the_names_are_the_same_in_the_app_the_page_and_the_receiver(self):
        self.assertEqual(self.names_in(WEB_ROOT / "assets" / "events.js"), list(events.NAMES))
        self.assertEqual(self.names_in(WORKER), list(events.NAMES))

    def test_the_first_screen_sends_only_names_the_app_knows(self):
        shell = (WEB_ROOT / "try.html").read_text(encoding="utf-8")
        self.assertIn('src="/assets/physics-desk.js"', shell)
        desk = (WEB_ROOT / "assets" / "physics-desk.js").read_text(encoding="utf-8")
        self.assertIn("'events'", desk)
        self.assertIn("'physics-try'", desk)
        self.assertIn("window.startPhysicsTrial(visit)", desk)
        page = (WEB_ROOT / "assets" / "physics-try.js").read_text(encoding="utf-8")
        sent = set(re.findall(r"Events\.send\('([a-z_]+)'", page))
        self.assertTrue(sent)
        self.assertLessEqual(sent, set(events.NAMES))
        self.assertIn("'retry' : 'first_choice'", page)
        self.assertEqual(sent | {"retry", "first_choice"}, set(events.NAMES))   # every name has a place in the page that sends it

    def test_the_page_sends_to_the_app_and_a_copy_sends_only_when_built_with_a_receiver(self):
        js = (WEB_ROOT / "assets" / "events.js").read_text(encoding="utf-8")
        self.assertIn("root.dataset.events", js)
        self.assertIn("fetch('/api/events'", js)
        self.assertIn("navigator.doNotTrack", js)
        for word in ("cookie =", "document.cookie", "location.href", "navigator.userAgent", "referrer"):
            self.assertNotIn(word, js)


RUN_WORKER = """
import { pathToFileURL } from 'node:url';
const m = await import(pathToFileURL(process.argv[1]).href), input = JSON.parse(process.argv[2]);
const wrote = [], env = { ALLOWED_ORIGINS: input.origin, EVENTS: { writeDataPoint: p => wrote.push(p) } };
const call = async (method, origin, body) => {
  const r = await m.default.fetch(new Request('https://events.example/', { method, headers: origin ? { Origin: origin } : {}, body }), env);
  return [r.status, r.headers.get('Access-Control-Allow-Origin'), await r.text()];
};
console.log(JSON.stringify({
  names: m.NAMES, fields: m.FIELDS, schema: m.SCHEMA, clean: input.payloads.map(p => m.clean(p)),
  good: await call('POST', input.origin, JSON.stringify(input.good)), stranger: await call('POST', 'https://elsewhere.example', JSON.stringify(input.good)),
  nobody: await call('POST', '', JSON.stringify(input.good)), bogus: await call('POST', input.origin, '{"name":"bogus"}'), broken: await call('POST', input.origin, 'not json'),
  large: await call('POST', input.origin, JSON.stringify({ ...input.good, typed: 'x'.repeat(4000) })), ask: await call('OPTIONS', input.origin), read: await call('GET', input.origin),
  put: await call('PUT', input.origin, '{}'), wrote,
}));
"""


@unittest.skipUnless(NODE, "node is not on this machine")
class ReceiverTests(unittest.TestCase):
    """The receiver is loaded in Node and sent requests. This does not show that Cloudflare takes its configuration."""

    @classmethod
    def setUpClass(cls):
        cls.origin = "https://cyberorigin2077.github.io"
        ran = subprocess.run([NODE, "--input-type=module", "-e", RUN_WORKER, str(WORKER), json.dumps({"origin": cls.origin, "good": {**GOOD, "typed": "a secret"}, "payloads": [GOOD, *TRICKY, *REFUSED]})],
                             capture_output=True, text=True, timeout=60)
        if ran.returncode:
            raise AssertionError(ran.stderr[-600:])
        cls.out = json.loads(ran.stdout)

    def test_the_receiver_cleans_an_event_the_way_the_app_does(self):
        out = self.out
        self.assertEqual((out["names"], out["fields"], out["schema"]), (list(events.NAMES), list(events.FIELDS), events.SCHEMA))
        cases = [GOOD, *TRICKY, *REFUSED]
        self.assertEqual(len(out["clean"]), len(cases))
        for payload, got in zip(cases, out["clean"]):
            try:
                want = events.clean(payload)
            except ValueError:
                want = None
            self.assertEqual(got, want, payload)

    def test_it_takes_events_from_the_public_copy_only_and_stores_the_known_fields(self):
        out = self.out
        self.assertEqual(out["good"][:2], [204, self.origin])
        self.assertEqual((out["stranger"][0], out["nobody"][0], out["bogus"][0], out["broken"][0], out["large"][0], out["put"][0]), (403, 403, 400, 400, 413, 405))
        self.assertEqual((out["ask"][0], out["read"][0]), (204, 200))
        self.assertEqual(json.loads(out["read"][2])["names"], list(events.NAMES))
        self.assertEqual(len(out["wrote"]), 1)   # only the good one was stored
        row = out["wrote"][0]
        self.assertEqual(row["indexes"], ["first_choice"])
        self.assertEqual(row["blobs"], ["first_choice", "try", "local", "pinch-2-1", "f9ab64a791db", "random-search", "", "grip", "recorded", SESSION, "", ""])   # the last column is how a task ended
        self.assertEqual(row["doubles"], [20, 0])
        self.assertNotIn("secret", json.dumps(out["wrote"]))

    def test_the_configuration_names_the_dataset_and_the_page_that_may_send(self):
        toml = (WORKER.parent / "wrangler.toml").read_text(encoding="utf-8")
        for line in ('main = "worker.js"', 'binding = "EVENTS"', f'ALLOWED_ORIGINS = "{self.origin}"'):
            self.assertIn(line, toml)
        self.assertIn("not deployed", (WORKER.parent / "README.md").read_text(encoding="utf-8"))


class EndpointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = Path(tempfile.mkdtemp(prefix="cyberstudio-events-"))
        cls.base = f"http://127.0.0.1:{_env.free_port()}"
        cls.proc = subprocess.Popen([sys.executable, "-m", "cyberstudio", "run", "--port", cls.base.rsplit(":", 1)[1]],
                                    cwd=_env.ROOT, env=_env.child_env(cls.home), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        _env.wait_http(cls.base + "/api/meta")

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=10)

    def test_the_app_keeps_an_event_in_its_home_and_answers_with_counts(self):
        held = sorted(p.relative_to(self.home).as_posix() for p in self.home.rglob("*"))
        status, before = _env.http_json(self.base + "/api/events")
        self.assertEqual((status, before["events"], before["schema"]), (200, 0, events.SCHEMA))
        status, out = _env.http_json(self.base + "/api/events", {**GOOD, "typed": "a secret", "path": str(self.home)})
        self.assertEqual((status, out["ok"], {k: v for k, v in out["event"].items() if k != "t"}), (200, True, {**GOOD, "circle_mm": 20.0}))
        for bad in ({"name": "bogus"}, {}, ["share"]):
            status, out = _env.http_json(self.base + "/api/events", bad)
            self.assertEqual(status, 400, bad)
            self.assertIn("An event needs a name", out["error"])
        status, after = _env.http_json(self.base + "/api/events")
        self.assertEqual((after["events"], after["counts"]["first_choice"], after["sessions"]), (1, 1, 1))
        text = (self.home / events.FILE).read_text(encoding="utf-8")
        self.assertEqual(len(text.splitlines()), 1)
        self.assertNotIn("secret", text)
        self.assertNotIn(str(self.home), text)
        now = sorted(p.relative_to(self.home).as_posix() for p in self.home.rglob("*"))
        self.assertEqual(now, sorted(held + [events.FILE]), "an event belongs to no body, and makes none")


if __name__ == "__main__":
    unittest.main()
