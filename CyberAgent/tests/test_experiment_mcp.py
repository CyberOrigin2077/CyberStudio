"""Read-only experiment lookup over the same dispatcher used by stdio and HTTP."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import _env
from cyberstudio import experiment_records, mcp_server


class ExperimentMcpTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=_env.HOME)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.base = self.root / "records"
        self.base.mkdir()
        self.name = "20261229_1441_Pinch_Codex_R01"
        self.example = {
            "schema": experiment_records.SCHEMA, "name": self.name, "task": "Pinch",
            "method": "Codex", "score": {"points": 7, "of": 63},
            "inputs": {"seed": 9}, "status": "completed",
        }
        (self.base / (self.name + ".json")).write_text(json.dumps(self.example), encoding="utf-8")
        for owner, key, replacement in [
            (experiment_records, "BASE", self.base),
            (experiment_records, "refresh", mock.Mock(side_effect=AssertionError("unexpected indexing"))),
            (mcp_server, "PhysicalWorkspace", mock.Mock(side_effect=AssertionError("unexpected workspace"))),
            (mcp_server, "_physics_tool", mock.Mock(side_effect=AssertionError("unexpected evaluation"))),
            (mcp_server.connect, "note_call", mock.Mock(side_effect=AssertionError("unexpected client write"))),
        ]:
            patch = mock.patch.object(owner, key, replacement)
            patch.start()
            self.addCleanup(patch.stop)

    def rpc(self, tool, **args):
        msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}}
        return mcp_server.handle_message(msg, {"name": "fixture-client"})["result"]

    def test_schema_and_filtered_detail_share_the_stored_record(self):
        response = mcp_server.handle_message({"id": 1, "method": "tools/list"}, {})
        by_name = {t["name"]: t for t in response["result"]["tools"]}
        for name in ("list_experiments", "get_experiment"):
            schema = by_name[name]
            self.assertEqual(schema["annotations"], {"readOnlyHint": True, "openWorldHint": False, "destructiveHint": False})
            self.assertIs(schema["inputSchema"]["additionalProperties"], False)
        self.assertEqual(by_name["list_experiments"]["inputSchema"]["properties"]["limit"]["default"], 20)
        self.assertEqual(by_name["get_experiment"]["inputSchema"]["required"], ["name"])
        listing = self.rpc("list_experiments", task="Pinch", q="Codex", limit=1)
        self.assertFalse(listing["isError"], listing)
        doc = json.loads(listing["content"][0]["text"])
        self.assertEqual(doc["count"], 1)
        self.assertEqual([v["name"] for v in doc["items"]], [self.name])
        self.assertEqual(mcp_server.execute_tool("list_experiments", {"q": "absent"})["items"], [])
        self.assertEqual(mcp_server.execute_tool("list_experiments", {"task": "Objects"})["items"], [])
        result = self.rpc("get_experiment", name=doc["items"][0]["name"])
        self.assertFalse(result["isError"], result)
        self.assertEqual(json.loads(result["content"][0]["text"]), self.example)
        mcp_server.PhysicalWorkspace.assert_not_called()
        mcp_server._physics_tool.assert_not_called()
        experiment_records.refresh.assert_not_called()

    def test_default_limit_and_rejection_of_bad_arguments(self):
        with mock.patch.object(experiment_records, "list_experiments", return_value={}) as listing:
            self.rpc("list_experiments")
            listing.assert_called_once_with(task=None, q=None, limit=20)
        for kwargs in ({}, {"name": None}, {"name": "../record"}, {"file": "record.json"},
                       {"name": self.name + ".json"}, {"name": self.name[:-1] + "2"}):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    mcp_server.execute_tool("get_experiment", kwargs)
                self.assertTrue(self.rpc("get_experiment", **kwargs)["isError"])
        for kwargs in ({"limit": 0}, {"limit": 101}, {"limit": True}, {"task": []}, {"q": {}}, {"path": "records"}):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    mcp_server.execute_tool("list_experiments", kwargs)

    def test_record_name_cannot_redirect_to_a_file_outside_the_index(self):
        key = "20261229_1442_Pinch_Codex_R02"
        path = self.root / "outside.json"
        path.write_text(json.dumps(dict(self.example, name=key)), encoding="utf-8")
        (self.base / (key + ".json")).symlink_to(path)
        with self.assertRaises(ValueError):
            mcp_server.execute_tool("get_experiment", {"name": key})
        self.assertEqual([r["name"] for r in mcp_server.execute_tool("list_experiments", {})["items"]], [self.name])
