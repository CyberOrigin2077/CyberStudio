import json
import re
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

import _env
from cyberstudio import server
from cyberstudio import workspace as workspace_module
from cyberstudio.backends import get_backend, list_backends
from cyberstudio.backends.base import BackendUnavailable
from cyberstudio.backends.mimic import parse_eval_log, training_plan
from cyberstudio.engine import TASK_ID
from cyberstudio.feishu import send_feishu_report
from cyberstudio.report import build_report
from cyberstudio.workspace import PhysicalWorkspace

EVAL_LOG = _env.EVAL_LOG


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
        self.assertEqual(clip["watermark"], "PRACTICE MODEL")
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
        ticket = self.ws.export_real_eval("cut-tape", requester="tester")
        self.assertEqual(find_status(ticket), "LOCAL_TICKET_ONLY")
        self.assertIn("exported_utc", json.dumps(ticket))
        self.assertNotIn("submitted", json.dumps(ticket).lower())
        self.assertIn("nothing sent", self.ws.read_file("MEMORY.md"))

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
             "read_physical_memory", "export_real_eval", "send_morning_report", "get_morning_report", "plan_physics_training",
             "open_workspace", "get_arena", "submit_to_arena",
             "get_physics_level", "run_physics_policy", "search_physics_policy", "get_physics_board", "submit_physics_policy", "record_physics_clip",
             "start_physics_task", "get_physics_task", "stop_physics_task",
             "explain_physics_run", "keep_physics_version", "pack_physics_challenge", "check_physics_challenge",
             "list_experiments", "get_experiment", "get_bench_challenge", "get_bench_board", "run_object_grasp"}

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
        self.assertEqual(len(_env.find_key(skills, "skills") or skills), 9)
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
        for name in ("export_real_eval", "submit_real_eval"):   # the second is the name the tool had before: a client that kept it still gets an answer
            err, ticket = self.call(name, body="McpBody", skill_id="cut-tape")
            self.assertFalse(err, name)
            self.assertEqual(_env.find_key(ticket, "status"), "LOCAL_TICKET_ONLY")

    def test_certificate_names_the_connected_client_and_the_declared_model(self):
        self.rpc("initialize", {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "some-client", "version": "9.9"}})
        err, out = self.call("practice_skill", body="McpAgent", skill_id="glue-base", seed=14, agent_model="model-x")
        self.assertFalse(err, out)
        cert = json.loads((PhysicalWorkspace("McpAgent").skills_dir / "glue-base" / "eval_cert.json").read_text(encoding="utf-8"))
        self.assertEqual(cert["agent"], {"via": "mcp", "client": "some-client", "client_version": "9.9", "model": "model-x", "declared": True})
        self.assertEqual(cert["skill_author"], {"name": "CyberOrigin"})
        err, report = self.call("get_morning_report", body="McpAgent")
        self.assertFalse(err)
        self.assertIn("Directed by: model-x via some-client (declared, not checked)", _env.find_key(report, "text"))

    def test_an_agent_can_read_the_arena_and_enter_it_once(self):
        err, board = self.call("get_arena", unit="tidy-up")
        self.assertFalse(err, board)
        self.assertEqual(list(board["boards"]["surrogate"]), ["tidy-up"])
        self.assertEqual(len(board["rules"]), 7)
        self.assertIn("no ranking weight", board["note"])
        self.assertTrue(self.call("submit_to_arena", body="McpArena", unit="tidy-up")[0])
        self.assertFalse(self.call("practice_skill", body="McpArena", skill_id="tidy-up", seed=15)[0])
        err, placed = self.call("submit_to_arena", body="McpArena", unit="tidy-up", author="alice", agent_model="model-x")
        self.assertFalse(err, placed)
        self.assertEqual((placed["unit"], placed["evidence"], placed["author"], placed["agent"]["model"]), ("tidy-up", "surrogate", "alice", "model-x"))
        self.assertTrue(self.call("submit_to_arena", body="McpArena", unit="tidy-up", author="bob")[0])
        err, physics = self.call("submit_to_arena", unit="cut-tape", physics_log=EVAL_LOG, checkpoint="m.pt", author="lab")
        self.assertFalse(err, physics)
        self.assertEqual(physics["evidence"], "policy_evaluation")
        self.assertTrue(self.call("submit_to_arena", unit="cut-tape", physics_log=EVAL_LOG)[0])
    def test_failures_come_back_as_tool_errors(self):
        self.assertTrue(self.call("no_such_tool")[0])
        self.assertTrue(self.call("practice_skill", body="McpBody", skill_id="cut-tape", backend="mimic")[0])
        self.assertTrue(self.call("plan_physics_training", skill_id="glue-base")[0])
        err, _ = self.call("send_morning_report", body="McpBody")
        self.assertIsNotNone(err)


class OpenWorkspaceTests(unittest.TestCase):
    def test_the_page_an_agent_opens_stops_with_the_agent(self):
        proc = subprocess.Popen([sys.executable, "-m", "cyberstudio", "mcp"], cwd=_env.ROOT, env=_env.child_env(),
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

        def call(**arguments):
            proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "open_workspace", "arguments": arguments}}) + "\n")
            proc.stdin.flush()
            result = json.loads(proc.stdout.readline())["result"]
            return result["isError"], result["content"][0]["text"]

        try:
            port = _env.free_port()
            self.assertTrue(call(port=80)[0])
            err, text = call(port=port)
            self.assertFalse(err, text)
            first = json.loads(text)
            self.assertEqual((first["url"], first["pipeline_url"], first["started"]), (f"http://127.0.0.1:{port}/workspace", f"http://127.0.0.1:{port}/", True))
            with urllib.request.urlopen(first["url"], timeout=20) as res:
                workspace = res.read()
                self.assertIn(b'id="btn-mcp"', workspace)
                self.assertIn(b"Connect your AI", workspace)
            status, meta = _env.http_json(first["pipeline_url"] + "api/meta")
            self.assertEqual(status, 200)
            self.assertRegex(meta["home_id"], r"^[0-9a-f]{12}$")
            self.assertEqual(first["arena_url"], first["pipeline_url"] + "arena")
            with urllib.request.urlopen(first["arena_url"], timeout=20) as res:
                self.assertIn("Practice scores · CyberStudio", res.read().decode("utf-8"))
            again = json.loads(call(port=port)[1])
            self.assertEqual((again["url"], again["started"]), (first["url"], False))
        finally:
            proc.stdin.close()
            proc.wait(timeout=10)
            proc.stdout.close()
            proc.stderr.close()
        deadline = time.time() + 10
        while time.time() < deadline:
            try:
                urllib.request.urlopen(first["pipeline_url"] + "api/meta", timeout=1).read()
                time.sleep(0.2)
            except OSError:
                break
        else:
            self.fail("the workspace page outlived the MCP server that started it")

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
        self.assertRegex(meta["home_id"], r"^[0-9a-f]{12}$")

    def test_pages_and_assets_are_served(self):
        for path, marker in (("/workspace", b'id="btn-mcp"'), ("/index.html", b'id="btn-mcp"'), ("/replay", b"Reference replay"), ("/", b"CyberStudio \xc2\xb7 Pipeline"),
                             ("/data", b"CyberStudio \xc2\xb7 CyberData"), ("/scene", b"CyberStudio \xc2\xb7 CyberData \xc2\xb7 Scene"), ("/scribe", b"CyberStudio \xc2\xb7 CyberScribe"), ("/mimic", b"CyberStudio \xc2\xb7 CyberMimic"),
                             ("/measure", b"CyberStudio \xc2\xb7 CyberMimic \xc2\xb7 Chain"), ("/pinch", b"CyberStudio \xc2\xb7 CyberPhysics"), ("/memory", b"CyberStudio \xc2\xb7 CyberMemory")):
            with urllib.request.urlopen(self.base + path, timeout=20) as res:
                self.assertEqual(res.status, 200)
                page = res.read()
                self.assertIn(marker, page, path)
                if path in ("/workspace", "/index.html"):
                    self.assertIn(b"Connect your AI", page, path)
                if path == "/replay":
                    self.assertIn(b"Recorded simulation", page, path)
        with urllib.request.urlopen(self.base + "/assets/CyberDex.glb", timeout=20) as res:
            self.assertEqual(res.read(4), b"glTF")
        with urllib.request.urlopen(self.base + "/assets/studio.js", timeout=20) as res:
            self.assertIn(b"CyberStage", res.read())
        status, _ = _env.http_json(self.base + "/assets/../../pyproject.toml")
        self.assertIn(status, (403, 404))

    def test_every_page_wears_the_shared_look(self):
        for path, kind in (("/assets/cyber.css", "text/css"), ("/assets/cyberorigin-logo.svg", "image/svg+xml"), ("/assets/cyberorigin-mark.svg", "image/svg+xml"),
                           ("/assets/fonts/inter-latin-wght-normal.woff2", "font/woff2"), ("/assets/fonts/jetbrains-mono-latin-wght-normal.woff2", "font/woff2")):
            with urllib.request.urlopen(self.base + path, timeout=20) as res:
                self.assertEqual(res.headers["Content-Type"], kind, path)
                self.assertGreater(len(res.read()), 500, path)
        with urllib.request.urlopen(self.base + "/assets/flow.js", timeout=20) as res:
            flow = res.read().decode("utf-8")
        self.assertIn("src: '/assets/cyberorigin-logo.svg'", flow)   # the screens of the flow get their title bar, logo included, from this file
        with urllib.request.urlopen(self.base + "/assets/physics-desk.js", timeout=20) as res:
            desk = res.read().decode("utf-8")
        for path in ("/workspace", "/replay", "/arena", "/physics", "/", "/data", "/scene", "/scribe", "/mimic",
                     "/measure", "/pinch", "/fit", "/slide", "/attributes", "/memory", "/try", "/play",
                     "/physics/recordings", "/objects/challenge", "/mimic/bench", "/challenges"):
            with urllib.request.urlopen(self.base + path, timeout=20) as res:
                page = res.read().decode("utf-8")
            self.assertIn('href="/assets/cyber.css"', page, path)
            if 'src="/assets/flow.js"' in page:
                self.assertTrue('href="/assets/flow.css"' in page or 'href="/assets/shell.css"' in page, path)   # flow.css brings shell.css with it
                if 'src="/assets/physics-desk.js"' in page:
                    self.assertIn("Flow.header('physics'", desk, path)
                else:
                    self.assertIn("Flow.header(", page, path)
            else:
                self.assertIn('src="/assets/cyberorigin-logo.svg"', page, path)
            for old in ("#00d4ff", "0,212,255", "#7c6cff", "#a78bfa"):   # the colours of the look this one replaced
                self.assertNotIn(old, page.lower(), path)

    def test_flow_state_says_how_the_run_stands_at_each_stage(self):
        status, flow = _env.http_json(self.base + "/api/flow")
        self.assertEqual(status, 200)
        self.assertEqual((flow["recording"], flow["episode"]), ("F501", "L02761"))
        self.assertEqual(list(flow["stages"]), ["data", "scribe", "mimic", "physics", "memory"])
        self.assertEqual([s["tone"] for s in flow["stages"].values()], ["ok", "ok", "warn", "warn", "warn"])
        self.assertRegex(flow["stages"]["mimic"]["note"], r"^20 of 22 steps have a trained policy, 2 have none yet$")   # an open step stays visible
        self.assertIn("does not lift it", flow["stages"]["physics"]["note"])     # the fit is a caveat, the hand model's own friction still fails
        self.assertRegex(flow["stages"]["physics"]["note"], r"carries the piece from \d of \d starts")
        self.assertEqual((flow["loop"]["to_physics"]["from"], flow["loop"]["to_physics"]["to"]), ("/measure", "/measure"))   # the two exchange what they have
        self.assertEqual((flow["loop"]["to_mimic"]["from"], flow["loop"]["to_mimic"]["to"]), ("/fit", "/mimic#pinch"))
        self.assertEqual(flow["deploy"], {"tone": "off", "note": "not built yet"})
        self.assertIn("with steps still open", flow["stages"]["memory"]["note"])
        self.assertEqual(flow["loop"]["to_physics"]["what"], "policy rollouts")

    def test_the_state_of_a_body_is_never_read_half_written(self):
        import threading
        from cyberstudio.workspace import PhysicalWorkspace
        ws = PhysicalWorkspace("Half Written")
        state = ws.ensure_initialized()
        state["filler"] = "x" * 400_000
        ws.save_state(state)
        stop = threading.Event()
        def write():
            while not stop.is_set():
                ws.save_state(state)
        writer = threading.Thread(target=write)
        writer.start()
        try:
            for _ in range(200):
                self.assertEqual(len(ws.load_state()["filler"]), 400_000)
        finally:
            stop.set()
            writer.join()
        self.assertEqual(list(ws.dir.glob("*.tmp")), [])

    def test_every_stage_view_sits_in_the_shared_shell(self):
        with urllib.request.urlopen(self.base + "/assets/flow.js", timeout=20) as res:
            flow = res.read().decode("utf-8")
        self.assertLess(flow.index("id: 'physics'"), flow.index("id: 'mimic'"))   # the parameters are checked first, then the trajectories
        # Public Physics routes share one top-level shell. The actual child
        # views still have their own HTML and must match the registered tab.
        with urllib.request.urlopen(self.base + "/assets/physics-desk.js", timeout=20) as res:
            desk = res.read().decode("utf-8")
        self.assertIn("Flow.header('physics'", desk)
        self.assertIn("/_physics", desk)
        with urllib.request.urlopen(self.base + "/try", timeout=20) as res:
            shell = res.read().decode("utf-8")
            self.assertEqual(res.headers["X-Frame-Options"], "DENY")
            self.assertIn("frame-ancestors 'none'", res.headers["Content-Security-Policy"])
        self.assertIn('<script src="/assets/physics-desk.js"></script>', shell)
        self.assertIn('<template id="trial-template">', shell)
        self.assertIn("id: 'try'", flow)
        self.assertIn("href: '/try'", flow)
        self.assertEqual(_env.http_json(self.base + "/_physics/try")[0], 404)
        for view, href in (("pinch", "/pinch"), ("fit", "/fit"), ("slide", "/slide"), ("diag", "/physics"),
                           ("recordings", "/physics/recordings"), ("hardware", "/hardware"),
                           ("attributes", "/attributes"), ("play", "/play")):
            self.assertIn(f"id: '{view}'", flow)
            self.assertIn(f"href: '{href}'", flow)
            self.assertRegex(desk, rf"'{re.escape(href)}'\s*:\s*'{view}'")
            with urllib.request.urlopen(self.base + href, timeout=20) as res:
                self.assertEqual(res.read().decode("utf-8"), shell, href)
            with urllib.request.urlopen(self.base + "/_physics" + href, timeout=20) as res:
                page = res.read().decode("utf-8")
            self.assertIn('href="/assets/cyber.css"', page, href)
            self.assertIn('<script src="/assets/flow.js"></script>', page, href)
            self.assertIn('<script src="/assets/physics-pane.js"></script>', page, href)
            for old in ("#00d4ff", "0,212,255", "#7c6cff", "#a78bfa"):
                self.assertNotIn(old, page.lower(), href)
            if view == "recordings":   # Objects also has a stand-alone masthead.
                for part in ('<nav class="stages"', '<nav id="views"', '<script src="/assets/physics/live/gallery.js"></script>'):
                    self.assertIn(part, page, href)
                with urllib.request.urlopen(self.base + "/assets/physics/live/gallery.js", timeout=20) as res:
                    self.assertIn("Flow.STAGES", res.read().decode("utf-8"))
            elif view == "attributes":
                self.assertIn('src="/assets/grasp-test.js"', page)
                self.assertIn('href="/attributes/history"', page)
                self.assertIn('id="pickObject"', page)
                with urllib.request.urlopen(self.base + "/assets/grasp-test.js", timeout=20) as res:
                    code = res.read().decode("utf-8")
                    self.assertIn("Flow.header('physics'", code)
                    self.assertRegex(code, r"view:\s*'attributes'")
                with urllib.request.urlopen(self.base + "/_physics/objects/challenge", timeout=20) as res:
                    self.assertEqual(res.read().decode("utf-8"), page)
                self.assertRegex(desk, r"'object-trial':\s*'attributes'")
                with urllib.request.urlopen(self.base + "/attributes/history", timeout=20) as res:
                    history = res.read().decode("utf-8")
                self.assertIn('id="matrix"', history)
                self.assertIn('id="cell"', history)
                self.assertIn('src="/assets/grasp-matrix.js"', history)
                self.assertNotIn("Previous grasp tests · read only", history)
                self.assertNotIn("/api/attributes/pick", history)
            elif view == "hardware":
                self.assertIn("Flow.header('physics'", page)
                self.assertRegex(page, r"view:\s*'hardware'")
                self.assertIn('src="/assets/hardware/viewer.js"', page)
            elif view == "play":
                self.assertIn("Play · Pinch | CyberStudio", page)
                self.assertIn("PinchUI.tabs(", page)
            else:
                self.assertIn("Flow.header('physics'", page, href)
                self.assertIn(f"view: '{view}'", page, href)
        self.assertIn("id: 'chain'", flow)
        self.assertIn("href: '/measure'", flow)
        with urllib.request.urlopen(self.base + "/measure", timeout=20) as res:
            chain = res.read().decode("utf-8")
        self.assertIn("Flow.header('mimic'", chain)
        self.assertIn("view: 'chain'", chain)
        for href in ("/workspace", "/replay", "/arena"):   # the practice model: in the shell, but no screen of the flow leads to it
            self.assertNotIn(f"href: '{href}'", flow)
            with urllib.request.urlopen(self.base + href, timeout=20) as res:
                self.assertIn("Flow.header('mimic'", res.read().decode("utf-8"), href)
        with urllib.request.urlopen(self.base + "/assets/shell.css", timeout=20) as res:
            self.assertEqual(res.headers["Content-Type"], "text/css")
        with urllib.request.urlopen(self.base + "/assets/bench-preview.mp4", timeout=20) as res:
            self.assertEqual(res.headers["Content-Type"], "video/mp4")

    def test_memory_is_served_with_nothing_broken_in_it(self):
        status, memory = _env.http_json(self.base + "/api/memory")
        self.assertEqual(status, 200)
        self.assertEqual(memory["problems"], [])
        self.assertEqual(memory["skills"], [])
        self.assertEqual([c["id"] for c in memory["chains"]], ["f501-sop-1-motion", "f501-sop-2-training", "f501-sop-3-body", "f501-steps"])

    def test_every_step_of_the_recording_has_its_clips_and_its_motion(self):
        _, doc = _env.http_json(self.base + "/assets/f501/steps.json")
        _, room = _env.http_json(self.base + "/assets/f501/room.json")
        folder = Path(server.WEB_ROOT) / "assets" / "f501"
        self.assertEqual([s["frames"] for s in doc["steps"]], [s["frames"] for s in room["steps"]])   # one clock drives both
        for step, motion in zip(doc["steps"], room["steps"]):
            n, frames = step["n"], motion["frames"]
            for name in (f"person-{n:02d}.mp4", f"person-{n:02d}.jpg", f"robot-{n:02d}.jpg"):
                self.assertTrue((folder / name).is_file(), name)
            # camera (6 floats), poses (7 shorts per moving part) and the power light, per frame
            self.assertEqual((folder / f"motion-{n:02d}.bin").stat().st_size, frames * (24 + 14 * len(motion["move"]) + 1))
            self.assertLess(max(motion["move"] + [s[0] for s in motion["still"]]), len(room["bodies"]))
        size = (folder / "room.bin").stat().st_size
        for part in room["parts"]:
            self.assertLessEqual(part["index"] + part["indices"] * (2 if part["vertices"] < 65536 else 4), size)
        for task in doc["body"]:
            if "moved" in task:   # the drawn places and the turned ones make up all tries
                moved = task["moved"]
                self.assertEqual(sum(moved["how"].values()), moved["all"]["work"])
                self.assertEqual((len(moved["places"]) + moved["turned"]["of"], sum(p[-1] for p in moved["places"]) + moved["turned"]["work"]), (moved["all"]["of"], moved["all"]["work"]))
                self.assertTrue(all(abs(v) <= moved["range_mm"] for p in moved["places"] for v in p[:-1]))
            self.assertTrue((folder / f"body-{task['id']}-person.mp4").is_file())

    def test_the_whole_body_runs_have_their_shapes_and_their_motion(self):
        _, steps = _env.http_json(self.base + "/assets/f501/steps.json")
        _, room = _env.http_json(self.base + "/assets/f501/room.json")
        _, body = _env.http_json(self.base + "/assets/f501/body.json")
        folder = Path(server.WEB_ROOT) / "assets" / "f501"
        self.assertEqual(set(body["runs"]), {f"{task['id']}-{hands}" for task in steps["body"] for hands in task["hands"]})
        for key, run in body["runs"].items():
            frames = run["frames"]
            size = frames * (24 + 14 * len(run["move"]) + 1)
            if "pour" in run:   # then the wine: millilitres per frame and glass, the drops, and how many belong to each frame
                self.assertEqual(run["pour"]["at"], (size + 3) // 4 * 4)
                size = run["pour"]["at"] + frames * 8 + run["pour"]["drops"] * 20 + frames * 2
            self.assertEqual((folder / f"body-{key}.bin").stat().st_size, size)
            self.assertLess(max(run["move"] + [s[0] for s in run["still"]]), len(body["bodies"]))
        size, drawn = (folder / "body.bin").stat().st_size, {part["body"] for part in body["parts"]}
        for part in body["parts"]:
            self.assertLessEqual(part["index"] + part["indices"] * (2 if part["vertices"] < 65536 else 4), size)
        for i, thing in enumerate(body["bodies"]):   # drawn here, or the shape of the same thing in room.bin; flames are made on the page
            if "room" in thing:
                self.assertEqual(room["bodies"][thing["room"]]["name"], thing["name"])
            else:
                self.assertTrue(i in drawn or thing["name"].startswith("burn"), thing["name"])
        for task in steps["body"]:   # the text on the screen names the moments the candles burn from
            if task["id"] == "ignite":
                for hands, told in task["hands"].items():
                    self.assertEqual([f"{s:.1f}" for s in body["runs"][f"ignite-{hands}"]["lit_s"]], re.findall(r"\d+\.\d", told["what"]))

    def test_a_video_is_served_in_byte_ranges(self):
        url = self.base + "/assets/scribe/clip-L02761.mp4"
        with urllib.request.urlopen(url, timeout=20) as res:
            whole = res.read()
            self.assertEqual((res.status, res.headers["Accept-Ranges"]), (200, "bytes"))
        for spec, want in (("bytes=0-99", whole[:100]), ("bytes=100-", whole[100:]), ("bytes=-50", whole[-50:]), (f"bytes=10-{len(whole) + 500}", whole[10:])):
            with urllib.request.urlopen(urllib.request.Request(url, headers={"Range": spec}), timeout=20) as res:
                self.assertEqual(res.status, 206, spec)
                self.assertEqual(res.read(), want, spec)
                self.assertRegex(res.headers["Content-Range"], rf"^bytes \d+-\d+/{len(whole)}$")
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(urllib.request.Request(url, headers={"Range": f"bytes={len(whole)}-"}), timeout=20)
        self.assertEqual((caught.exception.code, caught.exception.headers["Content-Range"]), (416, f"bytes */{len(whole)}"))
        caught.exception.close()

    def test_a_file_the_browser_still_has_is_not_sent_again(self):
        url = self.base + "/assets/salon/salon.glb"
        with urllib.request.urlopen(urllib.request.Request(url, method="GET", headers={"Range": "bytes=0-3"}), timeout=20) as res:
            tag = res.headers["ETag"]
            self.assertEqual(res.read(), b"glTF")
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(urllib.request.Request(url, headers={"If-None-Match": tag}), timeout=20)
        self.assertEqual((caught.exception.code, caught.exception.headers["ETag"], caught.exception.read()), (304, tag, b""))
        caught.exception.close()
        with urllib.request.urlopen(urllib.request.Request(url, headers={"If-None-Match": '"old"', "Range": "bytes=0-3"}), timeout=20) as res:
            self.assertEqual((res.status, res.read()), (206, b"glTF"))

    def test_media_comes_from_the_home_folder_and_nowhere_else(self):
        media = _env.HOME / "media"
        media.mkdir(exist_ok=True)
        (media / "take.mp4").write_bytes(b"0123456789")
        (media / ".hidden").write_bytes(b"x")
        with urllib.request.urlopen(self.base + "/media/take.mp4", timeout=20) as res:
            self.assertEqual((res.read(), res.headers["Content-Type"]), (b"0123456789", "video/mp4"))
        self.assertEqual(_env.http_json(self.base + "/api/media"), (200, {"files": ["take.mp4"]}))
        for path, want in (("/media/.hidden", 403), ("/media/", 403), ("/media/a/b.mp4", 403), ("/media/..%2Fconfig.json", 403), ("/media/missing.mp4", 404)):
            with self.assertRaises(urllib.error.HTTPError, msg=path) as caught:
                urllib.request.urlopen(self.base + path, timeout=20)
            self.assertEqual(caught.exception.code, want, path)
            caught.exception.close()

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

    def test_arena_page_and_api(self):
        with urllib.request.urlopen(self.base + "/arena", timeout=20) as res:
            page = res.read()
            self.assertIn(b"Unranked practice", page)
            self.assertIn(b'id="board-surrogate"', page)
            self.assertIn(b'id="board-policy_evaluation"', page)
        status, board = _env.http_json(self.base + "/api/arena")
        self.assertEqual(status, 200)
        self.assertEqual(len(board["units"]), 8)
        self.assertEqual(sorted(board["boards"]), ["policy_evaluation", "surrogate"])
        self.assertEqual(board["rejected"], [])
        status, one = _env.http_json(self.base + "/api/arena?unit=chain")
        self.assertEqual((status, list(one["boards"]["surrogate"])), (200, ["chain"]))
        status, out = _env.http_json(self.base + "/api/arena?unit=nope")
        self.assertEqual(status, 400)
        self.assertIn("not open", out["error"])

    def test_arena_entry_over_http(self):
        status, out = _env.http_json(self.base + "/api/arena/submit", {"body": "HttpArena", "unit": "lift-box"})
        self.assertEqual(status, 400)
        self.assertIn("has not practiced", out["error"])
        status, _ = _env.http_json(self.base + "/api/practice", {"body": "HttpArena", "skill_id": "lift-box", "seed": 33, "agent_model": "model-y"})
        self.assertEqual(status, 200)
        status, out = _env.http_json(self.base + "/api/arena/submit", {"body": "HttpArena", "unit": "lift-box", "author": "alice", "agent_model": "model-y"})
        self.assertEqual(status, 200, out)
        placed = out["placement"]
        self.assertEqual((placed["author"], placed["agent"]["via"], placed["agent"]["client"], placed["agent"]["model"]), ("alice", "http", "web-workspace", "model-y"))
        status, out = _env.http_json(self.base + "/api/arena/submit", {"body": "HttpArena", "unit": "lift-box", "author": "bob"})
        self.assertEqual(status, 400)
        self.assertIn("listed once", out["error"])
        status, board = _env.http_json(self.base + "/api/arena?unit=lift-box")
        self.assertIn(placed["entry_id"], [r["entry_id"] for r in board["boards"]["surrogate"]["lift-box"]])


    def mcp(self, message, headers=None, method="POST", raw=None):
        data = raw if raw is not None else (json.dumps(message).encode() if message is not None else None)
        req = urllib.request.Request(self.base + "/mcp", data=data, method=method,
                                     headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream", **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=120) as res:
                body = res.read()
                return res.status, dict(res.headers), json.loads(body) if body else None
        except urllib.error.HTTPError as exc:
            with exc:
                body = exc.read()
            return exc.code, dict(exc.headers), json.loads(body) if body else None

    def test_mcp_over_http_handshake_tools_and_calls(self):
        status, headers, init = self.mcp({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "http-client", "version": "2.0"}}})
        self.assertEqual((status, headers["Content-Type"]), (200, "application/json"))
        self.assertEqual(init["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(init["result"]["serverInfo"]["name"], "cyberstudio")
        self.assertIn("surrogate", init["result"]["instructions"])
        session = {"Mcp-Session-Id": headers["Mcp-Session-Id"], "MCP-Protocol-Version": "2025-06-18"}
        self.assertGreaterEqual(len(session["Mcp-Session-Id"]), 24)
        self.assertEqual(self.mcp({"jsonrpc": "2.0", "method": "notifications/initialized"}, session)[::2], (202, None))
        status, _, listed = self.mcp({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, session)
        self.assertEqual((status, {t["name"] for t in listed["result"]["tools"]}), (200, McpStdioTests.TOOLS))

        def call(tool, hdrs, **arguments):
            status, _, out = self.mcp({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": tool, "arguments": arguments}}, hdrs)
            self.assertEqual(status, 200)
            return out["result"]["isError"], out["result"]["content"][0]["text"]

        err, text = call("practice_skill", session, body="HttpMcp", skill_id="glue-base", seed=5, agent_model="model-z")
        self.assertFalse(err, text)
        self.assertEqual(json.loads(text)["evidence"], "surrogate")
        cert = json.loads((PhysicalWorkspace("HttpMcp").skills_dir / "glue-base" / "eval_cert.json").read_text(encoding="utf-8"))
        self.assertEqual(cert["agent"], {"via": "mcp", "client": "http-client", "client_version": "2.0", "model": "model-z", "declared": True})
        err, text = call("open_workspace", session, port=1)   # the page that serves the call is the page to open
        self.assertEqual((err, json.loads(text)["url"], json.loads(text)["started"]), (False, self.base + "/workspace", False))
        self.assertTrue(call("no_such_tool", session)[0])
        # A session the server does not know is served without a client name, not refused.
        err, text = call("practice_skill", {"Mcp-Session-Id": "left-over-from-before-a-restart"}, body="HttpMcpAnon", skill_id="glue-base", seed=5)
        self.assertFalse(err, text)
        cert = json.loads((PhysicalWorkspace("HttpMcpAnon").skills_dir / "glue-base" / "eval_cert.json").read_text(encoding="utf-8"))
        self.assertEqual(cert["agent"]["client"], "")
        self.assertEqual(self.mcp(None, session, method="DELETE")[0], 200)

    def test_mcp_over_http_refuses_what_it_should(self):
        ping = {"jsonrpc": "2.0", "id": 7, "method": "ping"}
        status, headers, _ = self.mcp(None, method="GET")
        self.assertEqual((status, headers["Allow"]), (405, "POST, DELETE"))
        self.assertEqual(self.mcp(ping, {"Origin": "https://evil.example"})[0], 403)
        self.assertEqual(self.mcp(ping, {"Origin": "http://evil.example:" + self.base.rsplit(":", 1)[1]})[0], 403)
        self.assertEqual(self.mcp(ping, {"Origin": "http://localhost:6274"})[0], 200)
        self.assertEqual(self.mcp(ping, {"Origin": self.base})[0], 200)
        self.assertEqual(self.mcp(ping, {"MCP-Protocol-Version": "1999-01-01"})[0], 400)
        status, _, out = self.mcp(None, raw=b"{ not json")
        self.assertEqual((status, out["error"]["code"]), (400, -32700))
        status, _, out = self.mcp({"jsonrpc": "2.0", "id": 8, "method": "no/such/method"})
        self.assertEqual((status, out["error"]["code"]), (200, -32601))
        status, _, out = self.mcp([ping, {"jsonrpc": "2.0", "method": "notifications/initialized"}])
        self.assertEqual((status, out), (200, [{"jsonrpc": "2.0", "id": 7, "result": {}}]))


class McpMessageTests(unittest.TestCase):
    def test_tools_say_what_they_change_and_read_only_ones_write_nothing(self):
        from cyberstudio.mcp_server import TOOLS_SCHEMA
        notes = {t["name"]: t["annotations"] for t in TOOLS_SCHEMA}
        self.assertEqual(sorted(n for n, a in notes.items() if a["readOnlyHint"]), ["explain_physics_run", "get_arena", "get_bench_board", "get_bench_challenge",
                                                                 "get_experiment", "get_physics_level",
                                                                 "list_cyberhub_skills", "list_experiments", "plan_physics_training"])
        self.assertEqual([n for n, a in notes.items() if a["openWorldHint"]], ["send_morning_report"])
        self.assertFalse(any(a["destructiveHint"] for a in notes.values()))
        home = Path(tempfile.mkdtemp(prefix="cyberstudio-readonly-"))
        code = ("from cyberstudio import mcp_server as m\n"
                "for n in m.READ_ONLY_TOOLS:\n"
                "    if n == 'get_experiment':\n"
                "        try: m.execute_tool(n, {'name': '20261229_1441_Pinch_Codex_R01'})\n"
                "        except ValueError: pass  # empty home has no record\n"
                "        else: raise AssertionError('Missing experiment was not rejected')\n"
                "    elif n in m.BENCH_TOOLS:\n"
                "        assert m.execute_tool(n, {'task': 'A2'})['ready'] is False\n"
                "        assert m.execute_tool(n, {'task': 'bottle-cap'})['rules']['trials'] == 20\n"
                "    elif n == 'list_experiments':\n"
                "        assert m.execute_tool(n, {})['items'] == []\n"
                "    else: m.execute_tool(n, {'skill_id': 'assembling-christmas', 'challenge': 'pinch-2-5'})")
        run = subprocess.run([sys.executable, "-c", code], cwd=_env.ROOT, env=_env.child_env(home), capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual([str(p.relative_to(home)) for p in home.rglob("*")], [])
    def test_the_server_answers_in_the_revision_asked_for_or_its_newest(self):
        from cyberstudio.mcp_server import PROTOCOL_VERSION, PROTOCOL_VERSIONS, handle_message
        for asked in PROTOCOL_VERSIONS:
            reply = handle_message({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": asked}}, {})
            self.assertEqual(reply["result"]["protocolVersion"], asked)
        for asked in ("2099-01-01", None, 7):
            reply = handle_message({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": asked}}, {})
            self.assertEqual(reply["result"]["protocolVersion"], PROTOCOL_VERSION)

    def test_notifications_and_stray_replies_get_no_answer(self):
        from cyberstudio.mcp_server import handle_message
        client = {"name": "kept"}
        self.assertIsNone(handle_message({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {}}, client))
        self.assertIsNone(handle_message({"jsonrpc": "2.0", "id": 4, "result": {}}, client))
        self.assertEqual(handle_message("nonsense", client)["error"]["code"], -32600)
        self.assertEqual(client, {"name": "kept"})

    def test_browser_pages_from_elsewhere_are_kept_out(self):
        from cyberstudio.mcp_server import origin_allowed
        for origin, host, ok in (
            (None, "127.0.0.1:8791", True), ("", "192.168.1.5:8791", True),
            ("http://localhost:3000", "127.0.0.1:8791", True), ("http://127.0.0.1:8791", "127.0.0.1:8791", True),
            ("http://[::1]:8791", "[::1]:8791", True), ("http://192.168.1.5:8791", "192.168.1.5:8791", True),
            ("http://192.168.1.9:8791", "192.168.1.5:8791", False), ("https://evil.example", "127.0.0.1:8791", False),
            ("http://evil.example:8791", "evil.example:8791", False), ("null", "127.0.0.1:8791", False),
        ):
            self.assertEqual(origin_allowed(origin, host), ok, (origin, host))


if __name__ == "__main__":
    unittest.main()
