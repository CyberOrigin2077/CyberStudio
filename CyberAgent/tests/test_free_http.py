"""Free Grasp HTTP contract. No server, agent account or physics process is started."""
import io
import json
import tempfile
import unittest
from http.client import HTTPMessage
from pathlib import Path
from unittest import mock

import _env
from cyberstudio import free_http, server
from cyberstudio.agent_bridge import web as guard


class FreeGraspHTTP(unittest.TestCase):
    root = "/api/free-grasp"
    job = "fg-" + "1a" * 8
    origin = "http://127.0.0.1:8799"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        patch = mock.patch.object(guard.paths, "home", return_value=self.home)
        patch.start()
        self.addCleanup(patch.stop)
        self.runner = mock.Mock(Problem=free_http.game.Problem)
        patch = mock.patch.object(free_http, "game", self.runner)
        patch.start()
        self.addCleanup(patch.stop)
        self.runner.state.return_value = {"version": "protocol", "job": None, "history": [], "board": []}
        self.runner.probe.return_value = {"version": "client", "ready": True, "model": "model"}
        self.runner.action.return_value = self.job
        self.start = dict(action="start", name="Pilot_1", rounds=3, model="model", consent="one-session")
        self.auth = {}

    def request(self, suffix="", payload=None, *, url=None, headers=None, addr="127.0.0.1"):
        handler = object.__new__(server.CyberStudioHandler)
        handler.command = "POST" if payload is not None else "GET"
        handler.client_address = (addr, 12345)
        handler.path = url or self.root + suffix
        raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        handler.rfile, handler.wfile = io.BytesIO(raw), io.BytesIO()
        handler.headers = HTTPMessage()
        fields = {"Host": "127.0.0.1:8799", "Content-Type": "application/json", "Content-Length": str(len(raw))}
        for key, value in {**fields, **self.auth, **(headers or {})}.items():
            handler.headers[key] = value
        result = {}
        handler.send_response = lambda status: result.update(status=status)
        handler.send_header = lambda k, v: result.update({k: v})
        handler.end_headers = lambda: None
        getattr(handler, "do_" + handler.command)()
        body = handler.wfile.getvalue()
        if result.get("Content-Type") == "application/json; charset=utf-8":
            body = json.loads(body)
        self.assertEqual(result.get("Content-Length"), str(len(handler.wfile.getvalue())))
        return result, body

    def grant(self):
        headers, data = self.request()
        self.auth = {"Origin": self.origin, "Cookie": headers["Set-Cookie"].split(";")[0],
                     data["header"]: data["token"]}

    def test_read_and_explicit_probe_keep_versions_distinct(self):
        headers, data = self.request("?id=" + self.job)
        self.assertEqual(headers["status"], 200)
        self.assertIn("HttpOnly", headers["Set-Cookie"])
        self.runner.state.assert_called_once_with(self.job)
        self.runner.probe.assert_not_called()
        self.assertEqual(data["header"], guard.HEADER)
        mark = guard.mark_of(headers["Set-Cookie"])
        headers, checked = self.request("?check=1", headers={"Cookie": headers["Set-Cookie"].split(";")[0]})
        self.runner.probe.assert_called_once_with(mark)
        self.assertNotIn("Set-Cookie", headers)
        self.assertEqual((checked["version"], checked["codex_version"]), ("protocol", "client"))
        self.assertEqual(checked["token"], data["token"])
        self.runner.action.assert_not_called()

    def test_origin_cookie_and_token_required_for_actions(self):
        self.assertEqual(self.request(payload=self.start)[0]["status"], 403)
        self.grant()
        for headers in ({"Cookie": ""}, {guard.HEADER: "invalid"}, {"Origin": "http://localhost:8791"},
                        {"Sec-Fetch-Site": "cross-site"}):
            self.assertEqual(self.request(payload=self.start, headers=headers)[0]["status"], 403)
        self.assertEqual(self.request(addr="203.0.113.1")[0]["status"], 403)
        self.runner.action.assert_not_called()

    def test_actions_keep_evaluation_and_entry_separate(self):
        self.grant()
        mark = guard.mark_of(self.auth["Cookie"])
        for payload in (self.start, dict(action="import", name="Trial-2", policy={"poses": [[1, 2]]}),
                        *(dict(action=op, id=self.job) for op in ("stop", "evaluate", "submit"))):
            headers, state = self.request(payload=payload)
            self.assertEqual(headers["status"], 200)
            self.assertEqual(state["token"], self.auth[guard.HEADER])
            self.runner.action.assert_called_once_with(mark, payload)
            self.runner.state.assert_called_with(self.job)
            self.runner.action.reset_mock()

    def test_reject_invalid_selection_and_unbounded_payloads(self):
        self.grant()
        for suffix in ("?id=", "?id=../", "?id=fg-123", "?check=0", "?check=1&check=1",
                       "?id=" + self.job + "&check=1", "?action=start",
                       "/motion?id=" + self.job + "&candidate=r100-4",
                       "/motion?id=" + self.job + "&candidate=r1-0",
                       "/motion?id=" + self.job + "&candidate=../",
                       "/policy?id=" + self.job + "&filename=test"):
            self.assertEqual(self.request(suffix)[0]["status"], 400, suffix)
        for invalid in (dict(self.start, rounds=True), dict(self.start, rounds=9), dict(self.start, rounds=0),
                        dict(self.start, model=False), dict(self.start, name="-user"), dict(self.start, name="a"*33),
                        dict(self.start, consent="all"), dict(self.start, prompt="custom"), {"action": "open"},
                        dict(action="evaluate", id=self.job, score=20), dict(action="stop", id="broken"),
                        dict(action="import", name="a", policy=[]), b'{"x":1,"x":2}', b'null', b'['):
            self.assertEqual(self.request(payload=invalid)[0]["status"], 400)
        large = dict(action="import", name="a", policy={"poses": "a"*free_http.POLICY_LIMIT})
        self.assertEqual(self.request(payload=large)[0]["status"], 413)
        self.assertEqual(self.request(payload=b"x", headers={"Content-Length": "5000000"})[0]["status"], 413)
        self.assertEqual(self.request("?id=" + self.job, payload=self.start)[0]["status"], 400)
        self.assertEqual(self.request("/missing")[0]["status"], 404)
        self.assertEqual(self.request("/missing", payload=self.start)[0]["status"], 404)
        for path in ("/motion", "/policy"):
            self.assertEqual(self.request(path, payload=self.start)[0]["status"], 405)
        self.runner.action.assert_not_called()
        self.runner.probe.assert_not_called()

    def test_recorded_assets_are_read_only_and_policy_is_an_attachment(self):
        file = self.home / "policy.json"
        file.write_bytes(b'{"policy":true}')
        self.runner.policy_file.return_value = file
        headers, body = self.request("/policy?id=" + self.job)
        self.assertEqual(headers["Content-Disposition"], 'attachment; filename="policy.json"')
        self.assertEqual(body, file.read_bytes())
        self.runner.policy_file.assert_called_once_with(self.job)
        motion = self.home / "track.bin"
        motion.write_bytes(b"poses")
        self.runner.motion.return_value = motion
        for name in ("r1-1", "r8-4", "final"):
            headers, body = self.request(f"/motion?id={self.job}&candidate={name}")
            self.assertNotIn("Content-Disposition", headers)
            self.assertEqual(body, motion.read_bytes())
            self.runner.motion.assert_called_with(self.job, name)
        linked = self.home / "link.bin"
        linked.symlink_to(motion)
        self.runner.motion.return_value = linked
        self.assertEqual(self.request(f"/motion?id={self.job}&candidate=final")[0]["status"], 404)
        self.runner.action.assert_not_called()

    def test_errors_use_public_messages_and_never_leak_internal_paths(self):
        self.runner.state.side_effect = free_http.game.Problem("无记录", "No record.", 404)
        headers, body = self.request()
        self.assertEqual((headers["status"], body), (404, {"error":"无记录","error_en":"No record."}))
        self.runner.state.side_effect = RuntimeError("/private/session.json")
        with self.assertLogs(free_http.LOG, level="ERROR"):
            headers, body = self.request()
        self.assertEqual(headers["status"], 500)
        self.assertNotIn("private", str(body))

    def test_free_page_is_top_level(self):
        self.assertEqual(server.PAGES["/objects/free"], "free-grasp.html")
        page = self.home / "free-grasp.html"
        page.write_bytes(b"<html></html>")
        with mock.patch.object(server, "WEB_ROOT", self.home):
            headers, body = self.request(url="/objects/free?lang=zh")
        self.assertEqual(body, page.read_bytes())
        self.assertEqual(headers["X-Frame-Options"], "DENY")
        self.runner.action.assert_not_called()
