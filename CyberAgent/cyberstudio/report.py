"""The practice report as plain text plus the files that go with it. No channel is assumed: the host agent that
called us decides where it goes."""

from typing import Any, Dict

from . import vocab
from .skillpack import EVIDENCE_LEVELS


def format_morning_report(state: Dict[str, Any]) -> str:
    name = state.get("name", "Adam")
    body = state.get("embodiment", "2 x CyberDex v1 (23-DoF per hand)")
    rep = state.get("last_report")
    if not rep:
        return (
            f"[{name} · Virtual {body}]\n"
            "Status: online, no practice yet.\n"
            "Try: practice assembling-christmas (12 stages, no reset), or one policy such as open-box or glue-base."
        )
    evidence = rep.get("evidence", "surrogate")
    lines = [
        f"[{name} · CyberStudio Morning Report]",
        f"Body: Virtual {body}, simulation only",
        f"Skill: {rep['skill_name']} (`{rep['skill_id']}`)",
        f"Evidence: {evidence} · {EVIDENCE_LEVELS.get(evidence, '')}",
    ]
    chain = rep.get("chain")
    if chain:
        lines.append(f"Full run, 12 stages, no reset ({rep['total_sim_trials']:,} practice trials):")
        for r in chain["rounds"]:
            lines.append(f"  R{r['round_idx']} {r['label']}: {r['chain_successes']}/{r['chain_runs']} ({r['success_rate']}%)")
        rs = chain["randomized_start"]
        lines.append(f"  Randomized start: {rs['successes']}/{rs['runs']} ({rs['success_rate']}%)")
        lines.append(f"Where it broke: {rep['dominant_failure']}")
        lines.append(f"Still open: {chain['residual_failure']}")
        lines.append("Kept for next time: " + ", ".join(chain["saved_methods"]))
    else:
        lines.append(
            f"Practice success: {rep['initial_success_rate']}% -> {rep['final_success_rate']}% "
            f"({rep['improvement_pp']:+} pp across {rep['total_sim_trials']:,} practice trials)"
        )
        lines.append(f"CyberPhysics-Diag top failure: {rep['dominant_failure']}")
    lines += [
        f"Gate: {rep['cyberphysics_fast_gate']}",
        f"Human help request: {rep['recommended_human_demo']}",
        f"Cert: {rep['cert_sha256']} · seed {rep.get('seed', 'n/a')} · est. compute ${rep['estimated_cost_usd']:.2f}",
    ]
    author = (rep.get("skill_author") or {}).get("name")
    agent = rep.get("agent") or {}
    if author or agent:
        who = " via ".join(x for x in (agent.get("model") or "model not declared", agent.get("client") or agent.get("via")) if x)
        lines.append(f"Skill author: {author or 'not stated'} · Directed by: {who} (declared, not checked)")
    for sid, ev in (state.get("physics_evals") or {}).items():
        what = f"checkpoint {ev['checkpoint']}" if ev.get("checkpoint") else "zero-residual reference run, not a trained policy"
        lines.append(f"Physics evaluation `{sid}` ({ev.get('task_id')}) · evidence {ev.get('evidence')} · {what} · ingested from a log, not re-run here:")
        for m in ev.get("modes", []):
            lines.append(f"  {m['mode']}: {m['successes']}/{m['n']} ({m['success_rate_pct']}%)")
    return "\n".join(lines)


def build_report(ws) -> Dict[str, Any]:
    """Text, evidence label and attachments of the latest practice, for any channel."""
    state = ws.load_state()
    rep = state.get("last_report") or {}
    clip = state.get("last_clip")
    attachments = []
    if clip and (ws.dir / clip["path"]).exists():
        attachments.append({"kind": "video", "path": str(ws.dir / clip["path"]), "label": clip.get("label", ""), "watermark": clip.get("watermark") or vocab.EVIDENCE["practice"]["label"]})
    if rep.get("skill_id"):
        cert = ws.skills_dir / rep["skill_id"] / "eval_cert.json"
        if cert.exists():
            attachments.append({"kind": "certificate", "path": str(cert)})
    return {
        "text": format_morning_report(state),
        "evidence": rep.get("evidence", "none"),
        "backend": rep.get("backend"),
        "skill_id": rep.get("skill_id"),
        "attachments": attachments,
        "note": "Send the text and the attachments through your own channel. Keep the evidence line with the numbers.",
    }
