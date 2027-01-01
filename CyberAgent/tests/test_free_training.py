"""Offline ladle kit, recording and scoring boundaries. No Codex account required."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock
from zipfile import ZipFile

import _env
from cyberstudio import free_grasp as game, free_coding as coding, free_kit as kit


class PracticeBoundary(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        scope = mock.patch.object(game,"ROOT",self.root)
        scope.start()
        self.addCleanup(scope.stop)

    def test_does_not_follow_solution_links_or_accept_oversize_files(self):
        outside = self.root/"outside"
        outside.write_bytes(b"0123456789")
        link = self.root/"selected.json"
        link.symlink_to(outside)
        with self.assertRaises(ValueError):
            coding.read_entry(link)
        with self.assertRaises(ValueError):
            coding.read_entry(outside,5)
        self.assertEqual(coding.read_entry(outside,10), b"0123456789")

    def test_groups_belong_to_the_current_coding_tree(self):
        tree = "1001 1 1001\n1002 1001 1001\n1003 1002 1003\n1200 1 1200\n1205 1200 1205"
        with mock.patch.object(subprocess,"check_output",return_value=tree):
            self.assertEqual(coding._session_groups(1001),{1001,1003})

    def test_stop_during_probe_prevents_a_billable_turn(self):
        work = self.root/"practice"
        work.mkdir()
        stopped = threading.Event()
        def probe(*args, **kwargs):
            stopped.set()
            return subprocess.CompletedProcess([],0)
        with mock.patch.object(coding.cli,"binary",return_value="/codex"), \
                mock.patch.object(coding.cli,"version",return_value="0.179.0"), \
                mock.patch.object(subprocess,"run",side_effect=probe), \
                mock.patch.object(subprocess,"Popen") as worker:
            with self.assertRaises(InterruptedError):
                coding.launch(work,"test",stopped)
            worker.assert_not_called()

    @unittest.skipUnless(game.physics_ready()[0], "Requires MuJoCo")
    def test_kit_only_has_practice_starts_and_portable_model(self):
        from cyberstudio.free_sim import Simulator
        path = game.practice_kit()
        dest = self.root/"offline"
        with ZipFile(path) as archive:
            self.assertNotIn("SCORE_STARTS_MM =",archive.read("lab/attributes/spec.py").decode())
            self.assertFalse(any(Path(name).name in ("job.json","policy.json","board.json","reference.json",
                                                    "free_grasp.py","events.jsonl") for name in archive.namelist()))
            self.assertIn("lab/play/levels/pinch/LICENSE.Wuji",archive.namelist())
            archive.extractall(dest)
        sim = Simulator()
        q = sim.start[None,:].repeat(200,axis=0)
        doc = game.policy(q)
        (dest/"policy.json").write_bytes(game.binary(doc))
        result = subprocess.run([sys.executable,"-B","replay_policy.py"],cwd=dest,capture_output=True,
                                text=True,check=True,timeout=40,env={**os.environ,"PYTHONPATH":""})
        self.assertIn("Practice holds 0/8",result.stdout)
        self.assertFalse(game.board())

    @unittest.skipUnless(game.physics_ready()[0],"Requires MuJoCo")
    def test_checks_milestones_in_trusted_simulator_then_freezes_exact_agent_choice(self):
        from cyberstudio.free_sim import Simulator
        sim = Simulator()
        stop = threading.Event()
        jid = "fg-"+"a"*16
        job = dict(id=jid,history=[],model="mock",version=game.version(),status="connecting",
                   rounds=0,round=0,best=None,mode="code")
        game.commit(job)
        q = sim.start[None,:].repeat(200,axis=0)
        picked = q.copy()
        picked[70:,0]+=.0005
        def run(work,model,stop):
            self.assertEqual(model,"mock")
            # Data below deliberately lies about its score. The real judge must ignore it.
            def emit(targets):
                return game.binary(dict(note="试抓",note_en="Test",score=20,policy=game.policy(targets)))
            (work/"step-01.json").write_bytes(emit(q))
            (work/"step-02.json").write_bytes(emit(q))
            (work/"step-03.json").write_text('{"policy": {"targets":"bad"}}')
            (work/"step-04.json").write_bytes(emit(picked))
            (work/"selected.json").write_bytes(emit(picked))
            (work/"practice.jsonl").write_bytes(b"{}\n{}\n")
            (work/"strategy.py").write_text("raise RuntimeError('do not run submitted code')")
            (work/"lab/free_sim.py").write_text("raise RuntimeError('changed practice simulator')")
            return mock.Mock(returncode=0,poll=lambda:0)
        with mock.patch.object(coding,"launch",side_effect=run), mock.patch.object(game.free_codex,"Session") as turn:
            turn.return_value.version="fixture"
            turn.return_value.open.return_value={"model":"mock","account":{"id":"me"}}
            coding.search(sim,job,stop,("mock","me"))
        self.assertEqual((job["status"],job["best"],job["selection"]),("frozen","r2-1","agent"))
        self.assertEqual(json.loads(game.policy_file(jid).read_bytes()),game.policy(picked))
        self.assertEqual(job['practice_count'],2)
        self.assertTrue(job["source_ready"])
        for block in job["history"]:
            row = block["candidates"][0]
            self.assertEqual(row["score"]["trials"],8)
            self.assertEqual(row["score"]["held"],0)
            self.assertEqual(game.motion(jid,row["id"]).stat().st_size,20*101*33*4)
        source = game.source_file(jid)
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(),job['source_sha256'])
        with ZipFile(source) as z:
            self.assertEqual(z.read("lab/free_sim.py"),(kit.PACKAGE/"free_sim.py").read_bytes())
            self.assertEqual(z.read("policy.json"),game.policy_file(jid).read_bytes())
            self.assertIn("strategy.py",z.namelist())
        source.write_bytes(b"corrupt")
        with self.assertRaises(game.Problem):
            game.source_file(jid)
        self.assertFalse(game.board())
