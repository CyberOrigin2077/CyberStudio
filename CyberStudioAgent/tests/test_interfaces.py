import json
import subprocess
import sys
import unittest
from unittest import mock

import _env
from cyberstudio import workspace as workspace_module
from cyberstudio.backends import get_backend, list_backends
from cyberstudio.backends.base import BackendUnavailable
from cyberstudio.backends.mimic import parse_eval_log, training_plan
from cyberstudio.engine import TASK_ID
from cyberstudio.feishu import send_feishu_report
from cyberstudio.report import build_report
from cyberstudio.workspace import PhysicalWorkspace

# Lines in the format scripts/cyberdex/eval_track.py prints (CyberMimic), one with a tool and one without.
EVAL_LOG = """\
Loading checkpoint ...
nominal: n 1024 | causes {'success': 1001, 'object_dropped': 23, 'still alive': 0} | success 0.978 | obj err max median 4.2 mm p95 11.8 | tool-other min 6.1 cm, <3 cm 0.012 | left tip err median 5.5 mm | tool err median 3.1 mm | return median 412.6 | start k median 0
nominal terms (mean per episode): track_obj 120.4, track_tips 88.0, action_rate -3.2
train: n 1024 | causes {'success': 897, 'tip_far': 100, 'still alive': 27} | success 0.876 | obj err max median 6.0 mm p95 19.4 | tool-other min 5.8 cm, <3 cm 0.040 | left tip err median 6.9 mm | right tip err median 7.4 mm, p95 15.0 | return median 380.1 | start k median 12.0
train terms (mean per episode): track_obj 110.0, track_tips 80.5
"""


class MimicBackendTests(unittest.TestCase):
    def test_evaluator_output_is_parsed(self):
        nominal, train = parse_eval_log(EVAL_LOG)
        self.assertEqual((nominal["mode"], nominal["n"], nominal["successes"], nominal["success_rate_pct"]), ("nominal", 1024, 1001, 97.8))
        self.assertEqual(nominal["causes"]["object_dropped"], 23)
        self.assertEqual((nominal["obj_err_max_median_mm"], nominal["obj_err_max_p95_mm"]), (4.2, 11.8))
        self.assertEqual(nominal["terms"], {"track_obj": 120.4, "track_tips": 88.0, "action_rate": -3.2})
        self.assertEqual((train["successes"], train["success_rate_pct"], train["start_k_median"]), (897, 87.6, 12.0))

    def test_unrelated_text_gives_no_result(self):
        self.assertEqual(parse_eval_log("training step 100 | reward 3.2\nsuccess!"), [])

    def test_plan_names_the_task_and_the_real_scripts(self):
        for skill, task in (("cut-tape", "Dex-Track-ConnCut"), ("open-box", "Dex-Track-ConnFlap"), (TASK_ID, "Dex-Track-Conn")):
            plan = training_plan(skill)
            cmds = [s["cmd"] for s in plan["steps"]]
            self.assertEqual(plan["task_id"], task)
            self.assertIn(f"uv run python scripts/lunchbox/train.py {task} --env.scene.num-envs 2048", cmds)
            self.assertTrue(any(c.startswith(f"TASK={task} CKPT=") and "scripts/cyberdex/eval_track.py" in c for c in cmds))
            self.assertTrue(any(c.startswith(f"cyberstudio ingest-eval --skill {skill}") and "--checkpoint" in c for c in cmds))

    def test_skill_without_a_physics_task_has_no_plan(self):
        with self.assertRaises(ValueError):
            training_plan("glue-base")
        with self.assertRaises(ValueError):
            training_plan("no-such-skill")

    def test_mimic_backend_never_pretends_to_run(self):
        mimic = get_backend("mimic")
        self.assertFalse(mimic.available()[0])
        with self.assertRaises(BackendUnavailable):
            mimic.run("cut-tape", "Adam", 4, 240, 15.0, 0.0, 1)
        self.assertEqual(sorted(b["name"] for b in list_backends()), ["mimic", "surrogate"])
        with self.assertRaises(Exception):
            get_backend("no-such-backend")


class WorkspaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ws = PhysicalWorkspace("wsbody")
        cls.ws.ensure_initialized()

    def test_ingested_run_is_labelled_by_what_was_evaluated(self):
        with_ckpt = self.ws.ingest_eval("cut-tape", EVAL_LOG, checkpoint="model_3000.pt")
        self.assertEqual(with_ckpt["evidence"], "policy_evaluation")
        self.assertEqual(with_ckpt["task_id"], "Dex-Track-ConnCut")
        saved = json.loads((self.ws.skills_dir / "cut-tape" / "physics_eval.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["modes"][0]["successes"], 1001)
        self.assertIn("not repeated on this machine", saved["note"])
        without = self.ws.ingest_eval("open-box", EVAL_LOG)
        self.assertEqual(without["evidence"], "teacher_replay")
        self.assertEqual(self.ws.load_state()["physics_evals"]["cut-tape"]["evidence"], "policy_evaluation")

    def test_text_that_is_not_an_evaluation_is_refused(self):
        with self.assertRaises(ValueError):
            self.ws.ingest_eval("cut-tape", "nothing useful")
        with self.assertRaises(ValueError):
            self.ws.ingest_eval("no-such-skill", EVAL_LOG)

    def test_clip_names_cannot_leave_the_clip_folder(self):
        clip = self.ws.save_clip(b"\x1aE\xdf\xa3 not really a video", label="../../etc/Passwd  x", ext="exe")
        stored = (self.ws.dir / clip["path"]).resolve()
        self.assertEqual(stored.parent, (self.ws.dir / "clips").resolve())
        self.assertRegex(stored.name, r"^\d{8}-\d{6}-etc-passwd-x\.webm$")
        self.assertEqual(clip["watermark"], "SIMULATION")
        self.assertEqual(self.ws.load_state()["last_clip"]["path"], clip["path"])

    def test_empty_and_oversized_clips_are_refused(self):
        with self.assertRaises(ValueError):
            self.ws.save_clip(b"")
        with mock.patch.object(workspace_module, "MAX_CLIP_BYTES", 8):
            with self.assertRaises(ValueError):
                self.ws.save_clip(b"123456789")

    def test_files_outside_the_body_cannot_be_read_or_written(self):
        for bad in ("../../../../etc/passwd", "/etc/passwd"):
            with self.assertRaises(Exception):
                self.ws.read_file(bad)
        with self.assertRaises(Exception):
            self.ws.write_file("../escape.md", "x")

    def test_real_evaluation_ticket_is_local_only(self):
        ticket = self.ws.submit_real_eval("cut-tape", requester="tester")
        self.assertEqual(find_status(ticket), "LOCAL_TICKET_ONLY")

    def test_report_states_its_evidence_and_needs_no_channel(self):
        ws = PhysicalWorkspace("reportbody")
        ws.ensure_initialized()
        ws.practice(TASK_ID, seed=4)
        ws.ingest_eval("cut-tape", EVAL_LOG, checkpoint="model_3000.pt")
        report = build_report(ws)
        self.assertIn("surrogate", report["text"])
        self.assertIn("evidence policy_evaluation · checkpoint model_3000.pt", report["text"])
        self.assertIn("not re-run here", report["text"])
        self.assertEqual(report["evidence"], "surrogate")
        out = send_feishu_report(ws.load_state())
        self.assertFalse(out["ok"])
        self.assertIn("No Feishu recipient", out["error"])


def find_status(ticket):
    return _env.find_key(ticket, "status")


class McpStdioTests(unittest.TestCase):
    TOOLS = {"adopt_body", "get_body_status", "move_hand", "play_stage", "list_cyberhub_skills", "install_skill", "practice_skill",
             "read_physical_memory", "submit_real_eval", "send_morning_report", "get_morning_report", "plan_physics_training"}

    @classmethod
    def setUpClass(cls):
        cls.proc = subprocess.Popen([sys.executable, "-m", "cyberstudio", "mcp"], cwd=_env.ROOT, env=_env.child_env(),
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        cls.next_id = 0

    @classmethod
    def tearDownClass(cls):
        cls.proc.stdin.close()
        cls.proc.wait(timeout=10)
        cls.proc.stdout.close()
        cls.proc.stderr.close()

    def rpc(self, method, params=None):
        type(self).next_id += 1
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params or {}}) + "\n")
        self.proc.stdin.flush()
        reply = json.loads(self.proc.stdout.readline())
        self.assertEqual(reply["id"], self.next_id)
        return reply

    def call(self, tool, **arguments):
        result = self.rpc("tools/call", {"name": tool, "arguments": arguments})["result"]
        text = result["content"][0]["text"]
        return result["isError"], (json.loads(text) if not result["isError"] else text)

    def test_handshake_and_tool_list(self):
        info = self.rpc("initialize", {"protocolVersion": "2024-11-05", "capabilities": {}})["result"]
        self.assertEqual(info["serverInfo"]["name"], "cyberstudio")
        tools = self.rpc("tools/list")["result"]["tools"]
        self.assertEqual({t["name"] for t in tools}, self.TOOLS)
        for tool in tools:
            self.assertTrue(tool["description"] and tool["inputSchema"]["type"] == "object", tool["name"])
        self.assertIn("error", self.rpc("no/such/method"))

    def test_an_agent_can_adopt_practice_and_read_the_report(self):
        err, _ = self.call("adopt_body", name="McpBody")
        self.assertFalse(err)
        err, skills = self.call("list_cyberhub_skills")
        self.assertFalse(err)
        self.assertEqual(len(_env.find_key(skills, "skills") or skills), 8)
        err, first = self.call("practice_skill", body="McpBody", skill_id="cut-tape", seed=9)
        self.assertFalse(err, first)
        err, second = self.call("practice_skill", body="McpBody", skill_id="cut-tape", seed=9)
        self.assertFalse(err, second)
        self.assertEqual(_env.find_key(first, "cert_sha256"), _env.find_key(second, "cert_sha256"))
        self.assertEqual(_env.find_key(first, "evidence"), "surrogate")
        err, report = self.call("get_morning_report", body="McpBody")
        self.assertFalse(err)
        self.assertIn("surrogate", _env.find_key(report, "text"))
        err, plan = self.call("plan_physics_training", skill_id="cut-tape")
        self.assertFalse(err)
        self.assertEqual(_env.find_key(plan, "task_id"), "Dex-Track-ConnCut")
        err, ticket = self.call("submit_real_eval", body="McpBody", skill_id="cut-tape")
        self.assertFalse(err)
        self.assertEqual(_env.find_key(ticket, "status"), "LOCAL_TICKET_ONLY")

    def test_failures_come_back_as_tool_errors(self):
        self.assertTrue(self.call("no_such_tool")[0])
        self.assertTrue(self.call("practice_skill", body="McpBody", skill_id="cut-tape", backend="mimic")[0])
        self.assertTrue(self.call("plan_physics_training", skill_id="glue-base")[0])
        err, _ = self.call("send_morning_report", body="McpBody")
        self.assertIsNotNone(err)


class HttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = f"http://127.0.0.1:{_env.free_port()}"
        cls.proc = subprocess.Popen([sys.executable, "-m", "cyberstudio", "run", "--port", cls.base.rsplit(":", 1)[1]],
                                    cwd=_env.ROOT, env=_env.child_env(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        _env.wait_http(cls.base + "/api/meta")

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=10)

    def test_meta_describes_the_build_without_local_paths(self):
        status, meta = _env.http_json(self.base + "/api/meta")
        self.assertEqual(status, 200)
        self.assertEqual(sorted(b["name"] for b in meta["backends"]), ["mimic", "surrogate"])
        self.assertIn("surrogate", meta["evidence_levels"])
        self.assertEqual(len(meta["task"]["stages"]), 12)
        self.assertNotIn("project_root", meta)
        self.assertIn("cyberstudio", meta["mcp_config"]["mcpServers"])

    def test_pages_and_assets_are_served(self):
        import urllib.request
        for path, marker in (("/", b"cyberstudio"), ("/replay", b"TEACHER REPLAY")):
            with urllib.request.urlopen(self.base + path, timeout=20) as res:
                self.assertEqual(res.status, 200)
                self.assertIn(marker, res.read())
        with urllib.request.urlopen(self.base + "/assets/CyberDex.glb", timeout=20) as res:
            self.assertEqual(res.read(4), b"glTF")
        status, _ = _env.http_json(self.base + "/assets/../../pyproject.toml")
        self.assertIn(status, (403, 404))

    def test_reference_endpoint_returns_recorded_frames(self):
        status, ref = _env.http_json(self.base + "/api/reference?skill=cut-tape&stride=16")
        self.assertEqual(status, 200)
        self.assertEqual(_env.find_key(ref, "evidence"), "teacher_replay")
        status, _ = _env.http_json(self.base + "/api/reference?skill=glue-base")
        self.assertGreaterEqual(status, 400)

    def test_practice_over_http_repeats_with_the_same_seed(self):
        runs = [_env.http_json(self.base + "/api/practice", {"body": "HttpBody", "skill_id": "open-box", "seed": 31}) for _ in range(2)]
        self.assertEqual([r[0] for r in runs], [200, 200])
        self.assertEqual(_env.find_key(runs[0][1], "cert_sha256"), _env.find_key(runs[1][1], "cert_sha256"))
        status, out = _env.http_json(self.base + "/api/practice", {"body": "HttpBody", "skill_id": "open-box", "backend": "mimic"})
        self.assertGreaterEqual(status, 400)
        status, report = _env.http_json(self.base + "/api/report?body=HttpBody")
        self.assertEqual(status, 200)
        self.assertIn("surrogate", report["text"])

    def test_clip_upload_and_evaluation_ingest(self):
        status, out = _env.http_json(self.base + "/api/clip?body=HttpBody&label=demo", data=b"\x1aE\xdf\xa3fake", content_type="video/webm")
        self.assertEqual(status, 200)
        self.assertTrue(out["clip"]["path"].endswith("-demo.webm"))
        status, _ = _env.http_json(self.base + "/api/clip?body=HttpBody", data=b"", content_type="video/webm")
        self.assertGreaterEqual(status, 400)
        status, doc = _env.http_json(self.base + "/api/ingest_eval", {"body": "HttpBody", "skill_id": "cut-tape", "log": EVAL_LOG, "checkpoint": "m.pt"})
        self.assertEqual(status, 200)
        self.assertEqual(_env.find_key(doc, "evidence"), "policy_evaluation")


if __name__ == "__main__":
    unittest.main()
