"""Isolated board fixtures. No published submissions or physics jobs."""
import fcntl
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from cyberstudio import handboard as hb


class LocalBoard(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = self.root / "runs"
        (self.root / "handbench").mkdir()
        (self.root / "cases").mkdir()
        (self.root / "cases/catalog.json").write_text("[]")
        cfg = dict(store=str(self.store), image="test", checked=True, a4_math=True,
                   evaluation=str(self.root), revision=hb.VERSION)
        (self.root / "handbench/operator.json").write_text(json.dumps(cfg))

    def entry(self, tag, n, task="A1", status="complete", **kwargs):
        run = "20261229_1215_" + task + "_" + tag
        path = self.store / run
        path.mkdir(parents=True)
        info = dict(expected=60, evaluated=60, score=round(100*n/60,6), eligible=n)
        state = dict(id=run, task=task, name=tag, status=status, finished="2026-12-29",
                     protocol=hb.PROTOCOL, split=hb.SPLIT, image="test", revision=hb.VERSION,
                     practice=False, views={task:info}, started="2026-12-29")
        state.update(kwargs)
        (path / "state.json").write_text(json.dumps(state))
        return path

    def test_order_and_coverage(self):
        for i, count in enumerate([0, 27, 59, 59]):
            self.entry("test"+str(i), count)
        self.entry("other", 60, task="A4")
        self.entry("incomplete", 0, views={"A1":dict(expected=60, evaluated=59, score=0, eligible=0)})
        self.entry("wrong", 60, image="other")
        self.entry("replay", 60, protocol="other")
        rows = hb.board("A1", self.root)["rows"]
        self.assertEqual([r["eligible"] for r in rows], [59,59,27,0])
        self.assertEqual([r["rank"] for r in rows], [1,1,3,4])
        self.assertFalse(hb.board("all", self.root)["rows"])

    def test_restart_and_practice(self):
        p = self.entry("P", 10, status="running")
        self.entry("Q", 40, status="practice", practice=True)
        with (p / "running.lock").open("wb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            result = hb.board("A1", self.root)
            self.assertEqual(set(r["status"] for r in result["recent"]), {"running", "practice"})
            self.assertFalse(result["rows"])
        rows = hb.board("A1", self.root)["recent"]
        paused = next(r for r in rows if r["name"] == "P")
        self.assertEqual(paused["status"], "paused")
        self.assertIn("resume " + p.name, paused["resume_prompt"])

    def test_resume_during_file_verification(self):
        path = self.entry("Restart", 5, status="paused")
        with (path / "running.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            row = hb.board("A1", self.root)["recent"][0]
            self.assertEqual(row["status"], "running")
            self.assertNotIn("resume_prompt", row)
        self.assertEqual(hb.board("A1", self.root)["recent"][0]["status"], "paused")

    def test_report_and_rejection(self):
        p = self.entry("entry", 41)
        self.assertEqual(hb.report(p.name, self.root)["submission"]["name"], "entry")
        with self.assertRaises(ValueError):
            hb.report("../operator", self.root)
        with self.assertRaises(ValueError):
            hb.board("A6", self.root)

    def test_compatibility(self):
        cfg = hb.config(self.root)
        cfg["a4_math"] = False
        self.assertFalse(hb.readiness(cfg, "all")[0])
        self.assertFalse(hb.readiness(cfg, "A4")[0])
        self.assertTrue(hb.readiness(cfg, "A2")[0])


if __name__ == "__main__":
    unittest.main()
