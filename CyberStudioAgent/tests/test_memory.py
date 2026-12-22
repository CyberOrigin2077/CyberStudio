"""CyberMemory: the two kinds of deposit, what makes one invalid, and what the index returns."""

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _env
from cyberstudio import cybermemory

SAMPLES = Path(__file__).resolve().parent / "fixtures" / "memory"   # what tools/pipeline/deposit.py writes, not part of the app
SKILL_DIR = SAMPLES / "three-finger-pinch-base-left"
SKILL = json.loads((SKILL_DIR / "skill.json").read_text(encoding="utf-8"))
CHAIN = json.loads((SAMPLES / "chain.json").read_text(encoding="utf-8"))


class SkillDepositTests(unittest.TestCase):
    def test_the_deposited_skill_is_valid_and_its_reference_matches_the_hash(self):
        self.assertEqual(cybermemory.validate_skill(SKILL, SKILL_DIR), [])
        self.assertEqual(SKILL["kind"], "mechanics_module")
        self.assertFalse(SKILL.get("weights"))   # no policy was trained, so there are no weights to name

    def test_a_failed_attempt_is_kept_as_a_failure(self):
        self.assertEqual(SKILL["outcome"], "failure")
        self.assertFalse(SKILL["gates"]["lift"])
        doc = dict(copy.deepcopy(SKILL), outcome="success")
        self.assertIn("a skill with a failed gate cannot be recorded as a success", cybermemory.validate_skill(doc))

    def test_what_makes_a_skill_invalid(self):
        def problems(**change):
            return " | ".join(cybermemory.validate_skill(dict(copy.deepcopy(SKILL), **change)))

        self.assertIn("'schema' must be", problems(schema="other/v1"))
        self.assertIn("'name' needs a text", problems(name=""))
        self.assertIn("'name' needs a text", problems(name={"text": "pinch"}))
        self.assertIn("'kind' must be one of", problems(kind="policy"))
        self.assertIn("'evidence' must be one of", problems(evidence="measured"))
        self.assertIn("'outcome' must be one of", problems(outcome="unknown"))
        self.assertIn("every gate is true or false", problems(gates={"lift": "no"}))
        self.assertIn("names its weights file", problems(kind="weights"))
        self.assertIn("carries its mechanics", problems(mechanics=None))
        missing = copy.deepcopy(SKILL)
        del missing["contact"]
        self.assertEqual(cybermemory.validate_skill(missing), ["'contact' is missing"])

    def test_a_changed_or_missing_reference_file_is_reported(self):
        folder = Path(tempfile.mkdtemp(prefix="cyberstudio-memory-"))
        name = SKILL["reference"]["path"]
        self.assertIn(f"reference file {name} is missing", cybermemory.validate_skill(SKILL, folder))
        (folder / name).write_bytes(b"not the recorded reference")
        self.assertIn(f"reference file {name} does not match its recorded hash", cybermemory.validate_skill(SKILL, folder))


class ChainRecordTests(unittest.TestCase):
    def test_the_deposited_chain_is_valid_and_walks_the_five_stages_in_order(self):
        self.assertEqual(cybermemory.validate_chain(CHAIN), [])
        stages = [step["stage"] for step in CHAIN["steps"]]
        self.assertEqual(list(dict.fromkeys(stages)), list(cybermemory.STAGES))
        self.assertEqual(CHAIN["outcome"], "failure")

    def test_every_rule_points_at_the_step_it_came_from(self):
        numbers = {step["n"] for step in CHAIN["steps"]}
        self.assertTrue(CHAIN["rules"])
        for rule in CHAIN["rules"]:
            self.assertIn(rule["from_step"], numbers)

    def test_what_makes_a_chain_invalid(self):
        def problems(edit):
            doc = copy.deepcopy(CHAIN)
            edit(doc)
            return " | ".join(cybermemory.validate_chain(doc))

        self.assertIn("'schema' must be", problems(lambda d: d.update(schema="x")))
        self.assertIn("'outcome' must be one of", problems(lambda d: d.update(outcome="ok")))
        self.assertIn("step 1: 'stage' must be one of", problems(lambda d: d["steps"][0].update(stage="cap")))
        self.assertIn("step 1: 'status' must be", problems(lambda d: d["steps"][0].update(status="done")))
        self.assertIn("step 2: 'decision' needs a text", problems(lambda d: d["steps"][1].update(decision="  ")))
        self.assertIn("needs 'when' and 'then'", problems(lambda d: d["rules"][0].update(then="")))
        self.assertIn("'from_step' names no step of this chain", problems(lambda d: d["rules"][0].update(from_step=999)))
        self.assertEqual(problems(lambda d: d.pop("rules")), "'rules' is missing")


class StepsChainTests(unittest.TestCase):
    """The chain of the 22 steps says the same as the document the pages read."""

    def setUp(self):
        self.chain = json.loads((cybermemory.MEMORY_ROOT / "chains" / "f501-steps.json").read_text(encoding="utf-8"))
        self.doc = json.loads((cybermemory.MEMORY_ROOT.parent / "web" / "assets" / "f501" / "steps.json").read_text(encoding="utf-8"))

    def test_it_is_valid_and_partly_done_while_steps_are_open(self):
        self.assertEqual(cybermemory.validate_chain(self.chain), [])
        self.assertEqual(list(dict.fromkeys(s["stage"] for s in self.chain["steps"])), list(cybermemory.STAGES))
        self.assertEqual(self.chain["outcome"], "partial")

    def test_its_numbers_are_those_of_the_steps(self):
        by = {s["what"]: s["numbers"] for s in self.chain["steps"]}
        steps, totals = self.doc["steps"], self.doc["totals"]
        kept = [s for s in steps if s["policy"]]
        self.assertEqual((totals["steps"], totals["trained"], totals["joins"]), (len(steps), len(kept), len(steps) - 1))
        self.assertEqual(by["Train one policy for each step"]["policies"], len(kept))
        self.assertEqual(by["Replay every policy against the person"]["under_10_mm"], sum(s["error_peak_mm"] < self.doc["limit_mm"] for s in kept))
        self.assertEqual(by["Run neighbouring steps without a reset"]["joins_that_hold"], sum(bool(s["runs_on"]) for s in steps))

    def test_a_step_without_a_policy_claims_no_result(self):
        for s in self.doc["steps"]:
            if s["policy"]:
                self.assertEqual(len(s["error_mm"]), s["frames"])
                self.assertEqual(max(s["error_mm"]), s["error_peak_mm"])   # the curve reaches the number next to it
                self.assertEqual(s["passed"], "automatic" if s["error_peak_mm"] < self.doc["limit_mm"] else "by a person")
                self.assertEqual(bool(s["review"]), s["passed"] == "by a person")   # over the limit: a review says where and why
            else:
                self.assertEqual((s["passed"], s["error_peak_mm"], s["error_mm"]), (None, None, None))


class ProcedureTests(unittest.TestCase):
    """The procedures an agent summarized from the corrections that people gave."""

    def setUp(self):
        self.docs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((cybermemory.MEMORY_ROOT / "chains").glob("f501-sop-*.json"))]

    def test_every_step_says_when_how_to_judge_what_to_change_and_when_to_accept(self):
        self.assertEqual([len(d["steps"]) for d in self.docs], [10, 5, 3])
        for doc in self.docs:
            self.assertEqual((doc["kind"], cybermemory.validate_chain(doc)), ("sop", []))
            self.assertEqual([r["from_step"] for r in doc["rules"]], [s["n"] for s in doc["steps"]])   # one rule from each correction
            self.assertIn(doc["episode"], ("22 steps", "whole body"))
            self.assertIn("Corrections that people gave", doc["source"])   # the agent wrote them up; it did not find them alone

    def test_a_missing_part_is_a_problem(self):
        doc = copy.deepcopy(self.docs[0])
        del doc["steps"][0]["sop"]["accept"]
        doc["steps"][1]["case"]["after"] = " "
        self.assertEqual(cybermemory.validate_chain(doc), ["step 1: 'sop.accept' needs a text", "step 2: 'case.after' needs a text"])

    def test_a_correction_that_did_not_work_stays_visible(self):
        self.assertIn("fail", [s["status"] for d in self.docs for s in d["steps"]])
        self.assertTrue(all(d["open"] and d["outcome"] == "partial" for d in self.docs))


class IndexTests(unittest.TestCase):
    def test_the_index_returns_what_is_deposited(self):
        index = cybermemory.index()
        self.assertEqual(index["problems"], [])
        self.assertEqual(([s["id"] for s in index["skills"]], [c["id"] for c in index["chains"]]), ([], ["f501-sop-1-motion", "f501-sop-2-training", "f501-sop-3-body", "f501-steps"]))
        self.assertEqual(index["schemas"], {"skill": cybermemory.SKILL_SCHEMA, "chain": cybermemory.CHAIN_SCHEMA})

    def test_a_broken_file_is_listed_as_a_problem_and_not_returned_as_memory(self):
        root = Path(tempfile.mkdtemp(prefix="cyberstudio-memory-"))
        (root / "skills" / "good").mkdir(parents=True)
        (root / "skills" / "bad").mkdir()
        (root / "chains").mkdir()
        good = {k: v for k, v in SKILL.items() if k != "reference"}
        (root / "skills" / "good" / "skill.json").write_text(json.dumps(good), encoding="utf-8")
        (root / "skills" / "bad" / "skill.json").write_text(json.dumps(dict(good, outcome="success")), encoding="utf-8")
        (root / "chains" / "torn.json").write_text("{not json", encoding="utf-8")
        with mock.patch.object(cybermemory, "MEMORY_ROOT", root):
            index = cybermemory.index()
        self.assertEqual([s["id"] for s in index["skills"]], [SKILL["id"]])
        self.assertEqual(index["chains"], [])
        self.assertEqual(sorted(p["file"] for p in index["problems"]), ["chains/torn.json", "skills/bad/skill.json"])


if __name__ == "__main__":
    unittest.main()
