import copy
import json
import unittest

import _env
from cyberstudio.certs import verify_cert
from cyberstudio.engine import BudgetExceeded, CYBERHUB_SKILLS, GATE_HOLD, GATE_PASS, TASK_ID, estimate_practice, run_cem_practice
from cyberstudio.workspace import PhysicalWorkspace


class PracticeModelTests(unittest.TestCase):
    def test_estimate_equals_the_trials_actually_used(self):
        for skill, rounds, trials in ((TASK_ID, 4, 240), (TASK_ID, 2, 80), ("cut-tape", 4, 240), ("glue-base", 3, 100)):
            est = estimate_practice(skill, rounds, trials)
            report = run_cem_practice(skill, rounds=rounds, trials_per_round=trials, budget_usd=1e9, seed=11)
            self.assertEqual(report.total_sim_trials, est["sim_trials"], (skill, rounds, trials))
            self.assertEqual(report.estimated_cost_usd, est["cost_usd"])

    def test_run_is_refused_before_it_starts_when_over_budget(self):
        with self.assertRaises(BudgetExceeded):
            run_cem_practice(TASK_ID, budget_usd=0.01, seed=1)

    def test_same_seed_same_result_and_different_seed_differs(self):
        a = run_cem_practice("cut-tape", body_name="Adam", seed=5)
        b = run_cem_practice("cut-tape", body_name="Eve", seed=5)
        c = run_cem_practice("cut-tape", body_name="Adam", seed=6)
        self.assertEqual(a.result_sha256, b.result_sha256)
        self.assertNotEqual(a.result_sha256, c.result_sha256)
        self.assertEqual(a.cert_sha256, a.result_sha256[:16])

    def test_a_seed_is_drawn_and_recorded_when_none_is_given(self):
        a, b = run_cem_practice("cut-tape"), run_cem_practice("cut-tape")
        self.assertNotEqual(a.seed, b.seed)
        self.assertEqual(run_cem_practice("cut-tape", seed=a.seed).result_sha256, a.result_sha256)

    def test_results_carry_honest_labels(self):
        report = run_cem_practice(TASK_ID, seed=3)
        self.assertEqual((report.backend, report.evidence), ("surrogate", "surrogate"))
        self.assertIs(report.tactile_calibrated_force, False)
        self.assertIn(report.cyberphysics_fast_gate, (GATE_PASS, GATE_HOLD))
        self.assertIn("surrogate gate", report.cyberphysics_fast_gate)
        self.assertEqual(len(report.chain["rounds"]), 4)
        self.assertEqual(len(report.policies), 7)

    def test_same_seed_gives_the_same_result_in_another_process(self):
        runs = [_env.cli("practice", "--skill", "cut-tape", "--seed", "7", "--body", f"proc{i}", "--json", PYTHONHASHSEED=str(i))
                for i in (1, 2)]
        for run in runs:
            self.assertEqual(run.returncode, 0, run.stderr)
        docs = [json.loads(run.stdout) for run in runs]
        self.assertEqual(docs[0]["cert_sha256"], docs[1]["cert_sha256"])
        self.assertEqual(docs[0]["cert_sha256"], run_cem_practice("cut-tape", seed=7).cert_sha256)


class CertificateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ws = PhysicalWorkspace("certbody")
        cls.ws.ensure_initialized()
        cls.ws.practice(TASK_ID, seed=21)
        cls.path = cls.ws.skills_dir / TASK_ID / "eval_cert.json"
        cls.cert = json.loads(cls.path.read_text(encoding="utf-8"))

    def edited(self, **changes):
        cert = copy.deepcopy(self.cert)
        cert.update(changes)
        return cert

    def test_certificate_records_what_is_needed_to_repeat_the_run(self):
        for key in ("schema", "backend", "evidence", "seed", "config", "code_sha256", "result_sha256", "reproduce"):
            self.assertIn(key, self.cert)
        self.assertEqual(self.cert["schema"], "cyberstudio.cert/v1")
        self.assertEqual(self.cert["evidence"], "surrogate")
        self.assertIs(self.cert["tactile_calibrated_force"], False)

    def test_untouched_certificate_verifies(self):
        out = verify_cert(self.cert)
        self.assertTrue(out["ok"], out)
        self.assertTrue(out["same_code_and_hub"])

    def test_cli_verify_passes_and_fails_with_the_right_exit_code(self):
        self.assertEqual(_env.cli("verify", str(self.path)).returncode, 0)
        bad = self.path.with_name("edited_cert.json")
        bad.write_text(json.dumps(self.edited(final_success_rate_pct=99.9)), encoding="utf-8")
        run = _env.cli("verify", str(bad))
        self.assertNotEqual(run.returncode, 0, run.stdout)

    def test_edited_success_rate_is_detected(self):
        out = verify_cert(self.edited(final_success_rate_pct=99.9))
        self.assertFalse(out["ok"])
        self.assertIn("final_success_rate_pct", out["edited_fields"])

    def test_edited_chain_round_is_detected(self):
        rounds = copy.deepcopy(self.cert["chain_rounds"])
        rounds[0]["success_rate_pct"] = 95.0
        out = verify_cert(self.edited(chain_rounds=rounds))
        self.assertFalse(out["ok"])
        self.assertIn("chain_rounds", out["edited_fields"])

    def test_edited_seed_hash_or_settings_are_detected(self):
        self.assertFalse(verify_cert(self.edited(seed=self.cert["seed"] + 1))["ok"])
        self.assertFalse(verify_cert(self.edited(result_sha256="0" * 64))["ok"])
        self.assertFalse(verify_cert(self.edited(config=dict(self.cert["config"], rounds=2)))["ok"])

    def test_relabelled_evidence_is_detected(self):
        out = verify_cert(self.edited(evidence="policy_evaluation"))
        self.assertFalse(out["ok"])
        self.assertIn("evidence", out["edited_fields"])

    def test_certificate_names_the_skill_author_and_who_directed_the_run(self):
        self.assertEqual(self.cert["skill_author"], {"name": "CyberOrigin"})
        self.assertEqual(self.cert["skill_version"], CYBERHUB_SKILLS[TASK_ID]["version"])
        self.assertEqual(self.cert["agent"], {"via": "direct", "client": "", "client_version": "", "model": "", "declared": True})
        self.assertIn("agent is what the caller said about itself", self.cert["attribution_note"])
        out = verify_cert(self.cert)
        self.assertTrue(out["skill_author_checked"])
        self.assertIs(out["agent_checked"], False)

    def test_who_directed_a_run_does_not_change_its_result(self):
        ws = PhysicalWorkspace("agentbody")
        ws.ensure_initialized()
        path = ws.skills_dir / "cut-tape" / "eval_cert.json"
        ws.practice("cut-tape", seed=8, agent={"via": "mcp", "client": "client-a", "client_version": "1.0", "model": "model-a\x00\n" + "x" * 200})
        first = json.loads(path.read_text(encoding="utf-8"))
        ws.practice("cut-tape", seed=8, agent={"via": "mcp", "client": "client-b", "model": "model-b"})
        second = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(first["result_sha256"], second["result_sha256"])
        self.assertEqual((first["agent"]["client"], second["agent"]["client"], second["agent"]["model"]), ("client-a", "client-b", "model-b"))
        self.assertEqual(len(first["agent"]["model"]), 80)
        self.assertNotRegex(first["agent"]["model"], r"[\x00-\x1f]")
        self.assertTrue(verify_cert(first)["ok"])
        self.assertEqual(ws.load_state()["last_report"]["agent"]["model"], "model-b")
        self.assertIn("Directed by (declared)", ws.read_file("MEMORY.md"))

    def test_edited_skill_author_or_version_is_detected(self):
        for change in ({"skill_author": {"name": "Someone Else"}}, {"skill_version": "9.9.9"}):
            out = verify_cert(self.edited(**change))
            self.assertFalse(out["ok"], change)
            self.assertEqual(out["edited_fields"], list(change))

    def test_the_declared_agent_is_shown_but_not_checked(self):
        out = verify_cert(self.edited(agent=dict(self.cert["agent"], model="another-model")))
        self.assertTrue(out["ok"])
        self.assertEqual(out["agent"]["model"], "another-model")
        self.assertIs(out["agent_checked"], False)
    def test_other_documents_are_refused(self):
        self.assertFalse(verify_cert({"schema": "something-else"})["ok"])
        self.assertFalse(verify_cert(self.edited(backend="mimic"))["ok"])
        self.assertFalse(verify_cert(self.edited(config={}))["ok"])


class BudgetTests(unittest.TestCase):
    def test_body_refuses_practice_it_cannot_pay_for_and_spends_nothing(self):
        ws = PhysicalWorkspace("budgetbody")
        ws.ensure_initialized()
        state = ws.load_state()
        state["budget_used_usd"] = float(state.get("budget_limit_usd", 30.0)) - 0.05
        ws.save_state(state)
        with self.assertRaises(BudgetExceeded):
            ws.practice(TASK_ID, seed=1)
        self.assertEqual(ws.load_state()["budget_used_usd"], state["budget_used_usd"])
        self.assertFalse((ws.skills_dir / TASK_ID / "eval_cert.json").exists())


if __name__ == "__main__":
    unittest.main()
