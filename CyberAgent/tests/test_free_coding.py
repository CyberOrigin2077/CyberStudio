"""Test the coding session contract without starting Codex, MuJoCo, or a web server."""
import time
import unittest
from unittest.mock import patch

import test_free_http
from cyberstudio import free_grasp as game
from cyberstudio.agent_bridge import web as guard


class FreeCoding(unittest.TestCase):
    def setUp(self):
        # Compose the in-memory client so its own test methods run only once.
        client = self.client = test_free_http.FreeGraspHTTP()
        self.addCleanup(client.doCleanups)
        client.setUp()
        self.request, self.runner, self.job = client.request, client.runner, client.job
        self.start = dict(action="start-code", name="Pilot_1", model="model", consent="code-session")

    def test_coding_requires_its_own_explicit_consent(self):
        self.client.grant()
        headers, state = self.request(payload=self.start)
        self.assertEqual(headers["status"], 200)
        self.assertEqual(state["token"], self.client.auth[guard.HEADER])
        self.runner.action.assert_called_once_with(guard.mark_of(self.client.auth["Cookie"]), self.start)
        self.runner.state.assert_called_with(self.job)

    def test_reject_other_actions_fields_and_malformed_requests(self):
        self.client.grant()
        for key in self.start:
            with self.subTest(missing=key):
                partial = self.start.copy()
                del partial[key]
                self.assertEqual(self.request(payload=partial)[0]["status"], 400)
        for field in (dict(consent="one-session"), dict(consent=True), dict(name="bad name"),
                      dict(model=False), dict(model=" "), dict(model="x"*129), dict(rounds=4),
                      dict(prompt="do something"), dict(command="echo"), dict(cwd="/"),
                      dict(policy={}), dict(score=20), dict(id=self.job)):
            with self.subTest(field=field):
                self.assertEqual(self.request(payload={**self.start, **field})[0]["status"], 400)
        self.assertEqual(self.request("?check=1", payload=self.start)[0]["status"], 400)
        self.runner.action.assert_not_called()
        self.runner.probe.assert_not_called()

    def test_local_cookie_token_and_same_origin_required(self):
        self.assertEqual(self.request(payload=self.start)[0]["status"], 403)
        self.client.grant()
        for headers in ({"Origin": "http://127.0.0.1:8794"}, {"Sec-Fetch-Site": "cross-site"},
                        {guard.HEADER: ""}, {"Cookie": ""}):
            with self.subTest(headers=headers):
                self.assertEqual(self.request(payload=self.start, headers=headers)[0]["status"], 403)
        self.runner.action.assert_not_called()

    def test_kit_and_source_are_read_only_downloads(self):
        for path, getter, args in (("/kit", self.runner.practice_kit, ()),
                                   ("/source?id=" + self.job, self.runner.source_file, (self.job,))):
            with self.subTest(path=path):
                file = self.client.home / ("source.zip" if args else "kit.zip")
                file.write_bytes(b"PK fixture")
                getter.return_value = file
                headers, body = self.request(path)
                self.assertEqual(headers["status"], 200)
                self.assertIn("attachment", headers["Content-Disposition"])
                self.assertEqual(body, file.read_bytes())
                self.assertEqual(self.request(path, payload=self.start)[0]["status"], 405)
                self.assertEqual(self.request(path, headers={"Sec-Fetch-Site": "cross-site"})[0]["status"], 403)
                getter.assert_called_once_with(*args)
        self.runner.action.assert_not_called()

    def test_no_query_for_kit_only_valid_id_for_source(self):
        for suffix in ("/kit?id=" + self.job, "/kit?check=1", "/kit?extra=", "/source", "/source?id=",
                       "/source?id=../", "/source?id=" + self.job + "&filename=demo.zip",
                       f"/source?id={self.job}&id={self.job}"):
            with self.subTest(suffix=suffix):
                self.assertEqual(self.request(suffix)[0]["status"], 400)
        self.runner.practice_kit.assert_not_called()
        self.runner.source_file.assert_not_called()
        self.runner.action.assert_not_called()

    def test_replay_round_numbers_reach_99(self):
        motion = self.client.home / "motion.bin"
        motion.write_bytes(b"poses")
        self.runner.motion.return_value = motion
        path = f"/motion?id={self.job}&candidate="
        for name in ("r9-4", "r12-1", "r99-4"):
            headers, body = self.request(path + name)
            self.assertEqual((headers["status"], body), (200, motion.read_bytes()))
            self.runner.motion.assert_called_once_with(self.job, name)
            self.runner.motion.reset_mock()
        for name in ("r0-1", "r01-1", "r100-1", "r99-0", "r99-5", "r12-1x"):
            self.assertEqual(self.request(path + name)[0]["status"], 400, name)
        self.runner.motion.assert_not_called()

    def test_direct_start_requires_matching_fresh_grant_and_consumes_it(self):
        now = time.monotonic()
        with patch.object(game, "ROOT", self.client.home), patch.object(game, "WORK", {}), \
                patch.object(game, "ACCESS", {}), patch.object(game, "check_engine"), \
                patch.object(game.threading, "Thread") as worker:
            for mark, model, granted_at in (("other", "model", now), ("mark", "other", now),
                                            ("mark", "model", now - 901)):
                with self.subTest(mark=mark, model=model, granted_at=granted_at):
                    game.ACCESS[mark] = (model, "account", granted_at)
                    with self.assertRaises(game.Problem):
                        game.action("mark", self.start)
                    game.ACCESS.clear()
            with self.assertRaises(game.Problem):
                game.action("mark", self.start)
            worker.assert_not_called()
            self.assertFalse(game.WORK)
            self.assertEqual(list(self.client.home.iterdir()), [])
            game.ACCESS["mark"] = ("model", "account", now)
            jid = game.action("mark", self.start)
            self.assertIn(jid, game.WORK)
            self.assertNotIn("mark", game.ACCESS)
            worker.return_value.start.assert_called_once_with()
