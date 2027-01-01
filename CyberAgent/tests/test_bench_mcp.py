"""Read-only MCP contract and local benchmark index on isolated fixture receipts."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import _env
from cyberstudio import experiment_names as names, experiment_records as ledger, handboard as hb
from cyberstudio import mcp_server as mcp, object_trial, paths


class BenchMCP(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir=_env.HOME)
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.store = self.root / "runs"
        self.record_dir = self.root / "experiments" / "records"
        for module in (paths, object_trial, names, ledger):
            self.patch(module, "HOME", self.root)
        self.patch(ledger, "BASE", self.record_dir)
        self.patch(mcp, "PhysicalWorkspace", mock.Mock(side_effect=AssertionError("unexpected body")))
        self.patch(mcp.connect, "note_call", mock.Mock(side_effect=AssertionError("unexpected writes")))
        self.patch(object_trial, "_score", mock.Mock(side_effect=AssertionError("unexpected simulation")))
        self.job_id = "bc-" + "a"*16
        self.stamp = "2026-12-30T11:45:55+00:00"

    def patch(self, owner, key, value):
        patcher = mock.patch.object(owner, key, value)
        self.addCleanup(patcher.stop)
        patcher.start()

    def rpc(self, tool, **args):
        request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                   "params": {"name": tool, "arguments": args}}
        response = mcp.handle_message(request, {}, "http://127.0.0.1:12345")["result"]
        self.assertFalse(response["isError"], response)
        return json.loads(response["content"][0]["text"])

    def save(self, path, payload):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload), encoding="utf8")

    def configure(self):
        self.save(self.root / "handbench/operator.json",
                  dict(store=str(self.store), image="fixture", checked=True, a4_math=True,
                       evaluation=str(self.root / "evaluation"), revision=hb.VERSION))
        self.save(self.root / "evaluation/cases/catalog.json", {})
        self.save(self.root / "metadata/evaluation.json",
                  dict(protocol=hb.PROTOCOL, split=hb.SPLIT, tasks={"A2": {"name":"Pull a chair", "cases":60}}))

    def receipt(self, label="A2_Codex", task="A2", status="complete", hits=18,
                evaluated=60, n=60, practice=False, **extra):
        run = "20261230_1145_" + label
        view = dict(expected=n, evaluated=evaluated, score=round(100*hits/n,6) if status=="complete" else None,
                    successes=hits, identical=0, eligible=hits, failures=[])
        data = dict(id=run, task=task, name="Codex", practice=practice, started=self.stamp,
                    finished=self.stamp if status in ("complete","practice") else None,
                    status=status, revision=hb.VERSION, split=hb.SPLIT, protocol=hb.PROTOCOL,
                    image="fixture", views={task:view})
        data.update(extra)
        self.save(self.store / run / "state.json", data)
        return run

    def job(self, task="A2", kind="hand", **changes):
        doc = dict(id=self.job_id, kind=kind, task=task, created=self.stamp, updated=self.stamp,
                   name="Codex", version="fixture", model="fake", status="done", rounds=1, round=1,
                   results=[], submission=None)
        doc.update(changes)
        self.save(self.root / "bench-codex" / doc["id"] / "job.json", doc)

    def test_specs_and_boards_are_read_only_even_on_fresh_install(self):
        tools = {x["name"]: x for x in mcp.TOOLS_SCHEMA}
        for name in mcp.BENCH_TOOLS:
            self.assertTrue(tools[name]["annotations"]["readOnlyHint"])
            self.assertFalse(tools[name]["inputSchema"]["additionalProperties"])
            for args in ({}, {"task":"../../"}, {"task":1}, {"task":"A6"}, {"task":"A1","policy":"x"}):
                with self.assertRaises(ValueError):
                    mcp.execute_tool(name, args)
            for task in mcp.BENCH_TASKS:
                r = self.rpc(name, task=task)
                self.assertTrue(r["open"].startswith("http://127.0.0.1:12345/"))
                self.assertEqual(r["evidence"], "simulation")
                if task in hb.SCOPES:
                    self.assertFalse(r["ready"])
                    self.assertNotIn("cli_argv", r)
                else:
                    self.assertEqual(r["rules"]["trials"],20)
        for n in (-1,0,101,True,0.5,"7"):
            with self.assertRaises(ValueError):
                mcp.execute_tool("get_bench_board", {"task":"A1","limit":n})
        self.assertEqual(list(self.root.rglob("*")), [])

    def test_practice_and_partial_cli_runs_stay_unranked(self):
        self.configure()
        r = self.rpc("get_bench_challenge",task="A2")
        self.assertEqual(r["tasks"]["A2"]["cases"],60)
        self.assertIn("try", r["cli_argv"]["practice"])
        self.assertIn(str(self.root), r["cli_argv"]["practice"])
        self.assertIn("enter", r["cli_argv"]["enter"])
        self.assertEqual(r["actions"]["width"],74)
        self.receipt("A2_Test_Run-X", status="practice", practice=True, hits=1, evaluated=1, n=1)
        run = self.receipt(status="paused", evaluated=31)
        self.assertEqual(self.rpc("get_bench_board",task="A2")["count"],0)
        listing = self.rpc("list_experiments", task="CyberHand-Bench")
        self.assertEqual(listing["count"],2)
        row = self.rpc("get_experiment", name=run)
        self.assertEqual(row["score"]["evaluated"],31)
        self.assertIsNone(row["local_board"])
        self.assertIsNone(row["score"]["score_percent"])
        self.assertEqual(row["method"],"CLI")
        self.receipt()
        board = self.rpc("get_bench_board", task="A2")
        self.assertEqual(board["rows"][0]["experiment_name"],run)
        row = self.rpc("get_experiment", name=run)
        self.assertEqual(row["local_board"]["rank"],1)
        self.assertEqual(row["score"]["score_percent"],30)
        self.assertFalse(self.record_dir.parent.exists())

    def test_job_links_worker_and_refreshes_rank_without_duplication(self):
        self.configure()
        exercise = self.receipt("A2_Practice",status="practice",practice=True,hits=0,evaluated=1,n=1)
        entry = self.receipt()
        self.job(results=[dict(round=1,run=exercise,passed=9,total=12,success=False)],
                 submission=dict(run=entry,round=1,status="running",rank=100,score=99))
        ledger._archive_bench()
        listing = self.rpc("list_experiments",task="A2")
        self.assertEqual(listing["count"],3)
        self.assertEqual(len(list(self.record_dir.glob("*.json"))),3)
        session = next(r for r in listing["items"] if r["kind"]=="bench_session")
        row = self.rpc("get_experiment", name=session["name"])
        self.assertEqual(row["rounds"][0]["experiment_name"],exercise)
        self.assertEqual(row["submission"]["experiment_name"],entry)
        self.assertEqual(row["submission"]["status"],"complete")
        self.assertEqual(row["local_board"]["rank"],1)
        self.assertEqual(row["local_board"]["score"],30.0)
        self.receipt("A2_Other",hits=59)
        self.assertEqual(self.rpc("get_experiment", name=session["name"])["local_board"]["rank"],2)
        for run in (exercise,entry):
            record = self.rpc("get_experiment",name=run)
            self.assertEqual(record["agent"]["via"], "codex-app-server")
            self.assertEqual(record["session"]["experiment_name"],session["name"])

    def test_object_codex_links_the_real_trial_and_the_local_board(self):
        run = "1234567890abcdef"
        trial = dict(object="bottle-cap",run=run,created_utc=self.stamp,attribute="tripod.top.narrow.centre",
                     depth_mm=15,squeeze_mm=5,seconds=1.1,score=dict(held=13,clean=12,trials=20),trials=[])
        folder = object_trial._folder("bottle-cap")
        self.save(folder / "runs" / (run+".json"),trial)
        self.save(folder / "board.json",[dict(run=run,rank=1,held=13,clean=12)])
        self.job(task="bottle-cap",kind="object",results=[dict(run=run,held=13,clean=12,trials=20,round=1)],
                 submission=dict(round=1,run=run))
        ledger._objects()
        ledger._archive_bench()
        board = self.rpc("get_bench_board", task="bottle-cap")
        self.assertEqual(board["rows"][0]["rank"],1)
        view = self.rpc("list_experiments",task="Objects",q="Codex")
        self.assertEqual(view["count"],2)
        row = next(r for r in view["items"] if r["kind"]=="object_trial")
        self.assertEqual(row["score"]["held"],13)
        self.assertEqual(row["name"], board["rows"][0]["experiment_name"])
        self.assertEqual(self.rpc("get_experiment",name=row["session"])["rounds"][0]["experiment_name"],row["name"])
        self.assertEqual(self.rpc("list_experiments",task="bottle-cap")["count"],2)
        self.assertEqual(self.rpc("list_experiments",task="BottleCap")["count"],2)
        self.assertEqual(self.rpc("list_experiments",task="A2")["count"],0)

    def test_in_flight_projection_does_not_invent_a_finished_result(self):
        self.configure()
        run = self.receipt("A2_First", status="paused", practice=True, hits=0, evaluated=0, n=1,
                           codex_job=self.job_id, codex_round=1, model="fixture")
        self.job(status="testing", progress=dict(tick=125, budget=1100, trace=[]))
        result = self.rpc("get_experiment", name=run)
        self.assertEqual(result["method"], "Codex")
        self.assertIsNone(result["completed_utc"])
        session = self.rpc("get_experiment", name=result["session"]["experiment_name"])
        self.assertEqual(session["progress"], {"tick":125, "budget":1100})
        self.assertEqual(session["score"]["completed_rounds"],0)
        self.assertFalse(self.record_dir.exists())

    def test_aggregates_index_once_and_do_not_expose_policy_or_worker_path(self):
        self.configure()
        aggregate = self.receipt("all_Five",task="all",evaluated=300,n=300,hits=300,
                                 policy="private code",machine="/secret")
        run = self.store / aggregate / "state.json"
        state = hb.load(run)
        for t in hb.TASKS:
            state["views"][t]=dict(expected=60,evaluated=60,score=100,eligible=60)
        self.save(run,state)
        self.assertEqual(self.rpc("list_experiments",task="CyberHand-Bench")["count"],1)
        self.assertEqual(self.rpc("get_bench_board",task="A5")["rows"][0]["experiment_name"],aggregate)
        doc = self.rpc("get_experiment",name=aggregate)
        self.assertNotIn("private code",json.dumps(doc))
        self.assertNotIn("/secret",json.dumps(doc))

    def test_one_external_grasp_records_its_source_and_never_enters(self):
        self.assertEqual(len(mcp.TOOLS_SCHEMA), 33)
        schema = next(t for t in mcp.TOOLS_SCHEMA if t["name"] == "run_object_grasp")
        self.assertEqual(schema["annotations"], {"readOnlyHint":False,"destructiveHint":False,"openWorldHint":False})
        self.assertFalse(schema["inputSchema"]["additionalProperties"])
        tool = "run_object_grasp"
        # Geometry is tested separately with MuJoCo. This is the dispatcher contract.
        from cyberstudio.attributes import spec
        self.patch(object_trial, "_options", lambda slug: ([dict(spec.ATTRIBUTES[8], pairs=[[25,12]])], ""))
        self.patch(object_trial, "physics_ready", lambda: (True, ""))
        args = self.rpc("get_bench_challenge", task="bottle-cap")["example"]
        run = "0000000000000011"
        path = object_trial._folder("bottle-cap") / "runs" / (run + ".json")
        # Replace only the simulator. The dispatcher, object API, registry and ledger remain live.
        def fixture(slug, payload):
            trial = dict(args,run=run,created_utc=self.stamp,seconds=1.1,score=dict(held=9,clean=7,trials=20),
                         trials=[{"held":i<9,"clean":i<7} for i in range(20)], evidence="sim")
            self.save(path, trial)
            return trial
        object_trial._score.side_effect = fixture
        client = {"name": "Codex", "version": "fixture"}
        with mock.patch.object(object_trial, "_enter", side_effect=AssertionError("no submissions")), \
                mock.patch.object(mcp.connect,"note_call") as activity:
            req = {"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":tool,"arguments":args}}
            reply = mcp.handle_message(req,client,"http://127.0.0.1:8791")["result"]
            self.assertFalse(reply["isError"],reply)
            activity.assert_called_once_with(client,tool,True)
        got = json.loads(reply["content"][0]["text"])
        object_trial._score.assert_called_once_with("bottle-cap", dict(args,action="score"))
        self.assertEqual(len(got["result"]["trials"]),20)
        self.assertFalse(got["submitted"])
        self.assertEqual(got["score"]["held"],9)
        self.assertEqual(got["agent"]["via"],"mcp")
        self.assertEqual(got["agent"]["declared"],True)
        self.assertEqual(got["agent"]["client"],"Codex")
        self.assertEqual(got["open"],"http://127.0.0.1:8791/objects/challenge?object=bottle-cap&experiment="+got["experiment_name"])
        self.assertEqual(self.rpc("get_bench_board",task="bottle-cap")["count"],0)
        self.assertNotIn("agent",hb.load(path))
        for _ in range(2):
            record = self.rpc("get_experiment",name=got["experiment_name"])
            self.assertEqual(record["method"],"MCP")
            self.assertEqual(record["agent"],got["agent"])
            self.assertEqual(record["measurements"],got["result"]["trials"])
            self.assertIsNone(record["local_board"])
            self.assertNotIn("session",record)
            self.assertEqual(self.rpc("list_experiments",task="Objects",q="MCP")["count"],1)
            ledger._objects()

    def test_external_grasp_rejects_bad_arguments_before_any_side_effect(self):
        args = self.rpc("get_bench_challenge",task="bottle-cap")["example"]
        for kwargs in (None,{},[],dict(args,object="A2"),dict(args,object="scoop-ladle"),dict(args,attribute=[]),
                       dict(args,attribute="not.an.attribute"),dict(args,depth_mm=15.0),dict(args,squeeze_mm=True),
                       dict(args,depth_mm=-12),dict(args,action="enter"),dict(args,score=20),dict(args,depth_mm=[25]),
                       dict(args,author="name"),dict(args,command="foo"),dict(args,object=1),dict(args,agent_model="x")):
            with self.subTest(arguments=kwargs):
                with self.assertRaises(ValueError):
                    mcp.execute_tool("run_object_grasp", kwargs)
        object_trial._score.assert_not_called()
        self.assertEqual(list(self.root.rglob("*")), [])

    def test_session_links_open_the_same_codex_trial(self):
        self.job()
        other = "bc-" + "b" * 16
        self.job(id=other,task="spatula",kind="object")
        session = self.rpc("list_experiments",task="A2")["items"][0]
        obj = self.rpc("list_experiments",task="spatula")["items"][0]
        self.assertEqual(session["replay"],"/challenges?task=A2&codex="+self.job_id+"#mimic")
        self.assertEqual(obj["replay"],"/objects/challenge?object=spatula&tool=codex&job="+other)
