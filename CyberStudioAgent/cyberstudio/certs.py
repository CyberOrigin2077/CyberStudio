"""Re-run a practice from its certificate and check that it gives the same result."""

from typing import Any, Dict, List

from .engine import code_fingerprint, run_cem_practice


def _stated_numbers(cert: Dict[str, Any], report) -> List[str]:
    """Fields a reader sees on the certificate that do not match the re-run. The result hash covers the run, not the
    text of the certificate, so the printed numbers are compared one by one."""
    got = {
        "sim_trials": report.total_sim_trials,
        "initial_success_rate_pct": report.initial_success_rate,
        "final_success_rate_pct": report.final_success_rate,
        "fast_gate": report.cyberphysics_fast_gate,
        "cert_sha256": report.cert_sha256,
        "evidence": report.evidence,
    }
    if report.chain:
        got["chain_rounds"] = [
            {"label": r["label"], "successes": r["chain_successes"], "runs": r["chain_runs"], "success_rate_pct": r["success_rate"]}
            for r in report.chain["rounds"]
        ]
    return [key for key, value in got.items() if key in cert and cert[key] != value]


def verify_cert(cert: Dict[str, Any]) -> Dict[str, Any]:
    if cert.get("schema") != "cyberstudio.cert/v1":
        return {"ok": False, "reason": "Not a cyberstudio.cert/v1 certificate."}
    if cert.get("backend") != "surrogate":
        return {"ok": False, "reason": f"Backend '{cert.get('backend')}' cannot be re-run on this machine."}
    cfg = cert.get("config") or {}
    try:
        report = run_cem_practice(
            skill_id=cert["skill_id"], body_name="verify", rounds=int(cfg["rounds"]), trials_per_round=int(cfg["trials_per_round"]),
            budget_usd=float("inf"), human_demo_boost=float(cfg.get("human_demo_boost", 0.0)), seed=int(cert["seed"]),
        )
    except (KeyError, TypeError, ValueError) as exc:
        return {"ok": False, "reason": f"The certificate cannot be re-run: {exc}"}
    same_code = cert.get("code_sha256") == code_fingerprint()
    same_result = report.result_sha256 == cert.get("result_sha256")
    edited = _stated_numbers(cert, report) if same_result else []
    out = {
        "ok": same_result and not edited, "skill_id": cert["skill_id"], "seed": cert["seed"],
        "expected_result_sha256": cert.get("result_sha256"), "got_result_sha256": report.result_sha256,
        "final_success_rate_pct": report.final_success_rate, "same_code_and_hub": same_code,
        "evidence": report.evidence,
    }
    if not same_result:
        out["reason"] = (
            "The practice model or the skill definitions differ from the ones the certificate was made with."
            if not same_code else "Same code, different result: the certificate was edited or the run is not deterministic."
        )
    elif edited:
        out["edited_fields"] = edited
        out["reason"] = f"The run reproduces, but these fields on the certificate do not match it: {', '.join(edited)}."
    return out
