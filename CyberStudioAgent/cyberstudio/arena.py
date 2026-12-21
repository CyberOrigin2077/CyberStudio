"""
Stage-level arena: one board per policy and one for the full chain, scored by the environment.

Season 0 is a skeleton. It runs on the practice model (evidence `surrogate`), whose reference settings are published
in every skill package, so a place on its board carries no weight. What it fixes is the mechanics a season that counts
will need: entry files, scores recomputed by the environment, seeds nobody chooses, boards that never mix evidence
levels, and attribution that says what was declared and what was checked.
"""

import hashlib
import json
import math
import random
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .backends.mimic import parse_eval_log
from .certs import agent_block
from .engine import (
    CYBERHUB_SKILLS, HUB, POLICY_ORDER, STAGE_IDS, SUCCESS_MARGIN, TASK_ID, _MODELS, _eval_chain, _handoff_start,
)
from .paths import HOME, PACKAGE_ROOT
from .skillpack import EVIDENCE_LEVELS, hub_fingerprint

SEASON_SCHEMA = "cyberstudio.arena-season/v1"
ENTRY_SCHEMA = "cyberstudio.arena-entry/v1"
SEASONS_ROOT = PACKAGE_ROOT / "seasons"
DEFAULT_SEASON = "s0"
CHAIN = "chain"
BOARDS = ("surrogate", "policy_evaluation")   # one board per evidence level; they are never merged
MAX_LOG_BYTES = 64 * 1024

RULES = [
    {"id": "environment-scores",
     "en": "The environment scores, not the submitter. Every score on a board is recomputed from the entry's own settings each time the board is built. A score written in an entry file is never used.",
     "cn": "由环境打分，不由提交者打分。每次生成榜单都从条目自带的参数重新计算成绩，条目文件里写的分数一律不采用。"},
    {"id": "seed-from-content",
     "en": "Nobody picks the evaluation seed. It is derived from the season and the entry's settings, so the same settings always get the same trials.",
     "cn": "评测种子不能自选。种子由赛季和条目参数推出，同一组参数永远对应同一批试验。"},
    {"id": "real-handoffs",
     "en": "A policy starts from what the previous policy actually leaves behind, not from its demonstrated start. The full chain is ranked on randomized starts with no reset.",
     "cn": "策略从上一个策略真实留下的状态出发，不从示范起点出发。全链条按随机起点、不重置的成绩排名。"},
    {"id": "listed-once",
     "en": "The same settings are listed once. A second entry with identical settings is refused, whoever submits it.",
     "cn": "同一组参数只上榜一次。参数完全相同的第二个条目会被拒绝，无论提交者是谁。"},
    {"id": "one-evidence-level-per-board",
     "en": "A board holds one evidence level. Practice-model scores and physics evaluations are never ranked together.",
     "cn": "一张榜只放一种证据等级。练习模型的成绩和物理评测的成绩不会放在一起排名。"},
    {"id": "noise-is-a-tie",
     "en": "A gap smaller than the sampling noise is a tie. Each row shows its 95% noise band.",
     "cn": "小于抽样误差的差距算并列。每一行都标出 95% 误差范围。"},
    {"id": "attribution-is-declared",
     "en": "Author and directing model are what the submitter declared. The arena shows them as declared and does not check them.",
     "cn": "作者和指挥模型是提交者自己声明的。榜单按“声明”展示，不做核验。"},
]

LIMITS = [
    {"en": "Season 0 runs on the practice model. Its best settings are published in each skill package, so the ceiling is known in advance. This season tests the pipeline and carries no ranking weight.",
     "cn": "第 0 季跑在练习模型上。最优参数就写在每个技能包里，上限是公开的。这一季只验证流程，名次没有分量。"},
    {"en": "This arena runs entirely on your machine and is fully reproducible, so resubmitting slightly different settings can mine the noise. A hosted arena that re-scores with held-back seeds is needed before rankings count.",
     "cn": "擂台完全在本机运行、完全可复现，所以反复提交略有不同的参数可以“刷”误差。名次要算数，需要一个用保留种子重新打分的托管擂台。"},
    {"en": "Contact-level rules, such as a tipped carton not counting as opened, need physics contact logs. They are planned with physics evaluation and are not built.",
     "cn": "接触层面的规则（例如把纸箱碰倒不算开箱成功）需要物理仿真的接触记录，随物理评测一起做，目前没有实现。"},
    {"en": "A physics entry is parsed from the evaluator log it carries. The arena does not repeat that run.",
     "cn": "物理条目的成绩来自它自带的评测日志。擂台没有重跑这次评测。"},
    {"en": "On the practice model a directing model changes a score only through the settings it chose, so the model board is a placeholder until physics evaluation is connected.",
     "cn": "在练习模型上，指挥模型只能通过它选的参数影响成绩。物理评测接入之前，模型榜只是占位。"},
]

_SCORE_CACHE: Dict[Tuple[str, str], dict] = {}


class ArenaError(ValueError):
    """An entry the arena will not list. The message says why."""


def _text(value: Any, limit: int = 60) -> str:
    return re.sub(r"[\x00-\x1f\x7f]+", " ", str(value or "")).strip()[:limit]


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def load_season(season: str = DEFAULT_SEASON) -> Dict[str, Any]:
    if not re.fullmatch(r"[a-z0-9-]{1,24}", str(season or "")):
        raise ArenaError(f"Unknown season '{season}'.")
    path = SEASONS_ROOT / season / "season.json"
    if not path.exists():
        raise ArenaError(f"Unknown season '{season}'.")
    doc = json.loads(path.read_text(encoding="utf-8"))
    if doc.get("schema") != SEASON_SCHEMA or doc.get("id") != season:
        raise ArenaError(f"{path} is not a {SEASON_SCHEMA} file for season '{season}'.")
    bad = [u for u in doc["open_units"] if u != CHAIN and u not in POLICY_ORDER]
    if bad:
        raise ArenaError(f"Season '{season}' opens units the task does not have: {bad}")
    return doc


def units(season: str = DEFAULT_SEASON) -> List[dict]:
    """What can be entered: each open policy with the stages it covers, and the full chain."""
    doc = load_season(season)
    out = []
    for uid in doc["open_units"]:
        if uid == CHAIN:
            out.append({
                "id": CHAIN, "kind": "chain", "name": "Full chain, no reset", "name_cn": "全链条，不重置", "stages": list(STAGE_IDS),
                "starts_from": "a randomized start", "trials": int(doc["chain_runs"]), "skill_author": CYBERHUB_SKILLS[TASK_ID].get("author"),
            })
        else:
            skill, k = CYBERHUB_SKILLS[uid], POLICY_ORDER.index(uid)
            out.append({
                "id": uid, "kind": "policy", "name": skill["name"], "name_cn": skill["name_cn"], "stages": list(skill["stages"]),
                "starts_from": f"what `{POLICY_ORDER[k - 1]}` leaves behind" if k else "the demonstrated start",
                "trials": int(doc["policy_trials"]), "skill_author": skill.get("author"),
            })
    return out


def env_fingerprint(season: str = DEFAULT_SEASON) -> str:
    """Hash of everything that decides a score: the practice model, this file, the skill definitions and the season."""
    h = hashlib.sha256()
    for path in (PACKAGE_ROOT / "engine.py", Path(__file__), SEASONS_ROOT / season / "season.json"):
        h.update(path.read_bytes())
    h.update(hub_fingerprint().encode("ascii"))
    return h.hexdigest()


def _six(values: Any, where: str) -> List[float]:
    if not (isinstance(values, (list, tuple)) and len(values) == 6):
        raise ArenaError(f"{where} must be six numbers between 0 and 1.")
    out = []
    for v in values:
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not 0.0 <= v <= 1.0:
            raise ArenaError(f"{where} must be six numbers between 0 and 1.")
        out.append(round(float(v), 4))
    return out


def _content(doc: Dict[str, Any], season: Dict[str, Any]) -> Dict[str, Any]:
    """The part of an entry that decides its score and its identity. Author and agent are left out on purpose, so the
    same settings cannot be listed a second time under another name."""
    unit = doc.get("unit")
    if unit not in season["open_units"]:
        raise ArenaError(f"Unit '{unit}' is not open in season {season['id']}. Open units: {', '.join(season['open_units'])}.")
    evidence = doc.get("evidence", "surrogate")
    content: Dict[str, Any] = {"season": season["id"], "unit": unit, "evidence": evidence}
    if evidence == "surrogate":
        if unit == CHAIN:
            pol = doc.get("policies")
            if not isinstance(pol, dict) or set(pol) != set(POLICY_ORDER):
                raise ArenaError(f"A chain entry needs 'policies' with settings for all seven policies: {', '.join(POLICY_ORDER)}.")
            content["policies"] = {sid: _six(pol[sid], f"policies.{sid}") for sid in POLICY_ORDER}
        else:
            content["params"] = _six(doc.get("params"), "params")
    elif evidence == "policy_evaluation":
        if unit == CHAIN:
            raise ArenaError("No physics task covers all 12 stages yet, so the full chain has no physics entries. Enter the policy the checkpoint was trained for.")
        if not (HUB[unit].manifest.get("training") or {}).get("task_id"):
            raise ArenaError(f"'{unit}' has no physics training task attached, so there is nothing a physics entry could have evaluated.")
        phys = doc.get("physics") if isinstance(doc.get("physics"), dict) else {}
        log, checkpoint = phys.get("log"), _text(phys.get("checkpoint"), 120)
        if not isinstance(log, str) or not log.strip():
            raise ArenaError("A physics entry carries the evaluator log it was parsed from.")
        if len(log.encode("utf-8")) > MAX_LOG_BYTES:
            raise ArenaError(f"The evaluator log is larger than {MAX_LOG_BYTES // 1024} KB. Keep the summary lines only.")
        if not checkpoint:
            raise ArenaError("A physics entry names the checkpoint that was evaluated. A run without one is the teacher reference, not a policy.")
        content["physics"] = {"checkpoint": checkpoint, "log_sha256": hashlib.sha256(log.encode("utf-8")).hexdigest()}
    else:
        raise ArenaError(f"The arena has boards for {' and '.join(BOARDS)}. '{evidence}' is not one of them.")
    return content


def _noise_pp(successes: int, n: int) -> float:
    """95% half-width of a success rate measured on n trials, in percentage points."""
    p = min(max(successes / n, 0.5 / n), 1.0 - 0.5 / n)
    return round(196.0 * math.sqrt(p * (1.0 - p) / n), 1)


def _delta(skill_id: str, params: List[float]) -> List[float]:
    target = CYBERHUB_SKILLS[skill_id]["target_params"]
    return [params[i] - target[i] for i in range(6)]


def _score(doc: Dict[str, Any], content: Dict[str, Any], season: Dict[str, Any], canonical: str) -> Dict[str, Any]:
    unit = content["unit"]
    if content["evidence"] == "policy_evaluation":
        modes = parse_eval_log(doc["physics"]["log"])
        if not modes:
            raise ArenaError("No evaluation summary found in the log. Expected the lines printed by scripts/cyberdex/eval_track.py.")
        main = next((m for m in modes if m["mode"] == "nominal"), modes[0])
        return {
            "success_rate_pct": main["success_rate_pct"], "successes": main["successes"], "trials": main["n"],
            "noise_pp": _noise_pp(main["successes"], main["n"]), "start": f"evaluator mode '{main['mode']}'",
            "modes": [{k: m[k] for k in ("mode", "n", "successes", "success_rate_pct")} for m in modes],
            "task_id": HUB[unit].manifest["training"]["task_id"], "rerun": False,
        }
    rng = random.Random(int(hashlib.sha256(("seed|" + canonical).encode("utf-8")).hexdigest()[:16], 16))
    if unit == CHAIN:
        deltas = {sid: _delta(sid, content["policies"][sid]) for sid in POLICY_ORDER}
        runs = int(season["chain_runs"])
        ranked = _eval_chain(deltas, True, rng, runs=runs, randomized=True)
        fixed = _eval_chain(deltas, True, rng, runs=runs, randomized=False)
        return {
            "success_rate_pct": ranked["success_rate"], "successes": ranked["successes"], "trials": runs,
            "noise_pp": _noise_pp(ranked["successes"], runs), "start": "randomized start, no reset",
            "fixed_start": {"success_rate_pct": fixed["success_rate"], "successes": fixed["successes"], "trials": runs},
            "top_break_stage": ranked["top_break_stage"], "rerun": True,
        }
    model, delta, n = _MODELS[unit], _delta(unit, content["params"]), int(season["policy_trials"])
    ok = sum(1 for _ in range(n) if model.margin(delta, _handoff_start(unit, rng), True, rng) >= SUCCESS_MARGIN)
    return {
        "success_rate_pct": round(100.0 * ok / n, 1), "successes": ok, "trials": n, "noise_pp": _noise_pp(ok, n),
        "start": "actual hand-off", "rerun": True,
    }


def evaluate(doc: Dict[str, Any]) -> Tuple[Dict[str, Any], str, Dict[str, Any]]:
    """(content, entry id, score), recomputed from an entry's own settings. Nothing the entry states about itself is used."""
    season = load_season(str(doc.get("season") or DEFAULT_SEASON))
    content = _content(doc, season)
    canonical = json.dumps(content, sort_keys=True, separators=(",", ":"))
    entry_id = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
    key = (env_fingerprint(season["id"]), entry_id)
    if key not in _SCORE_CACHE:
        _SCORE_CACHE[key] = _score(doc, content, season, canonical)
    return content, entry_id, dict(_SCORE_CACHE[key])


def make_entry(
    unit: str, params: Optional[List[float]] = None, policies: Optional[Dict[str, List[float]]] = None, author: str = "",
    agent: Optional[Dict[str, Any]] = None, physics_log: Optional[str] = None, checkpoint: Optional[str] = None,
    season: str = DEFAULT_SEASON,
) -> Dict[str, Any]:
    """An entry file for one unit: the settings (or, for physics, the evaluator log), who declares them, and the score
    the environment gave them here."""
    doc: Dict[str, Any] = {"schema": ENTRY_SCHEMA, "season": season, "unit": unit}
    if physics_log is not None:
        doc.update(evidence="policy_evaluation", physics={"checkpoint": checkpoint or "", "log": physics_log})
    else:
        doc["evidence"] = "surrogate"
        doc["policies" if unit == CHAIN else "params"] = policies if unit == CHAIN else params
    content, entry_id, score = evaluate(doc)
    for key in ("params", "policies"):
        if key in content:
            doc[key] = content[key]
    if "physics" in content:
        doc["physics"].update(content["physics"])
    doc.update({
        "evidence_meaning": EVIDENCE_LEVELS[content["evidence"]],
        "author": {"name": _text(author) or "anonymous", "declared": True},
        "agent": agent_block(agent),
        "entry_id": entry_id, "score": score, "env_sha256": env_fingerprint(season), "submitted_utc": _now(),
    })
    return doc


def verify_entry(doc: Dict[str, Any]) -> Dict[str, Any]:
    """Score an entry file again and say whether what it states about itself holds."""
    if not isinstance(doc, dict) or doc.get("schema") != ENTRY_SCHEMA:
        return {"ok": False, "reason": f"Not a {ENTRY_SCHEMA} entry."}
    try:
        content, entry_id, score = evaluate(doc)
    except ArenaError as exc:
        return {"ok": False, "reason": str(exc)}
    stated = doc.get("score") if isinstance(doc.get("score"), dict) else {}
    differs = [f"score.{k}" for k in ("success_rate_pct", "successes", "trials") if k in stated and stated[k] != score[k]]
    if "entry_id" in doc and doc["entry_id"] != entry_id:
        differs.insert(0, "entry_id")
    same_env = doc.get("env_sha256") == env_fingerprint(content["season"]) if "env_sha256" in doc else None
    out = {
        "ok": not differs, "entry_id": entry_id, "unit": content["unit"], "evidence": content["evidence"], "score": score,
        "same_environment": same_env, "rerun": score["rerun"], "author": (doc.get("author") or {}).get("name"),
        "attribution_checked": False,
    }
    if not score["rerun"]:
        out["note"] = "Parsed from the evaluator log inside the entry. The arena did not repeat that run."
    if differs:
        out["differs"] = differs
        out["reason"] = (
            "The environment here differs from the one the entry was scored in. The board uses the score computed here."
            if same_env is False else f"These fields in the entry do not match what the environment computes: {', '.join(differs)}."
        )
    return out


def local_entries_dir(season: str = DEFAULT_SEASON) -> Path:
    return HOME / "arena" / season / "entries"


def _entry_files(season: str) -> List[Tuple[str, Path]]:
    files = [("bundled", p) for p in sorted((SEASONS_ROOT / season / "entries").glob("*.json"))]
    local = local_entries_dir(season)
    if local.is_dir():
        files += [("local", p) for p in sorted(local.glob("*.json"))]
    return files


def board(season: str = DEFAULT_SEASON, unit: Optional[str] = None) -> Dict[str, Any]:
    """Every board of a season, rebuilt from the entry files: bundled baselines first, then this machine's entries."""
    sdoc = load_season(season)
    if unit is not None and unit not in sdoc["open_units"]:
        raise ArenaError(f"Unit '{unit}' is not open in season {season}. Open units: {', '.join(sdoc['open_units'])}.")
    rows: Dict[str, Dict[str, List[dict]]] = {b: {u: [] for u in sdoc["open_units"]} for b in BOARDS}
    rejected: List[dict] = []
    seen: Dict[str, str] = {}
    for source, path in _entry_files(season):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(doc, dict) or doc.get("schema") != ENTRY_SCHEMA:
                raise ArenaError(f"Not a {ENTRY_SCHEMA} entry.")
            if str(doc.get("season") or DEFAULT_SEASON) != season:
                raise ArenaError(f"The entry is for season '{doc.get('season')}'.")
            content, entry_id, score = evaluate(doc)
        except (ArenaError, OSError, ValueError) as exc:
            rejected.append({"file": path.name, "source": source, "reason": str(exc)})
            continue
        if entry_id in seen:
            rejected.append({"file": path.name, "source": source, "reason": f"Same settings as {seen[entry_id]}. An entry is listed once."})
            continue
        seen[entry_id] = path.name
        stated = doc.get("score") if isinstance(doc.get("score"), dict) else {}
        rows[content["evidence"]][content["unit"]].append({
            "entry_id": entry_id, "unit": content["unit"], "evidence": content["evidence"],
            "author": _text((doc.get("author") or {}).get("name") if isinstance(doc.get("author"), dict) else doc.get("author")) or "anonymous",
            "agent": agent_block(doc.get("agent") if isinstance(doc.get("agent"), dict) else None, via=""),
            "baseline": source == "bundled", "label": _text(doc.get("label"), 120) if source == "bundled" else "",
            "submitted_utc": _text(doc.get("submitted_utc"), 20), **score,
            "stated_score_differs": "success_rate_pct" in stated and stated["success_rate_pct"] != score["success_rate_pct"],
        })
    for per_unit in rows.values():
        for entries in per_unit.values():
            entries.sort(key=lambda r: (-r["success_rate_pct"], r["submitted_utc"], r["entry_id"]))
            for i, r in enumerate(entries):
                lead = entries[0]
                r["rank"] = i + 1
                r["tied_with_leader"] = lead["success_rate_pct"] - r["success_rate_pct"] <= math.hypot(lead["noise_pp"], r["noise_pp"])

    def grouped(key_of) -> List[dict]:
        groups: Dict[str, dict] = {}
        for u, entries in rows["surrogate"].items():
            for r in entries:
                g = groups.setdefault(key_of(r), {"name": key_of(r), "entries": 0, "units": set(), "top_or_tied": 0})
                g["entries"] += 1
                g["units"].add(u)
                g["top_or_tied"] += 1 if r["tied_with_leader"] else 0
        return sorted(({**g, "units": sorted(g["units"])} for g in groups.values()), key=lambda g: (-g["top_or_tied"], -g["entries"], g["name"]))

    boards = {b: ({unit: per_unit[unit]} if unit else per_unit) for b, per_unit in rows.items()}
    return {
        "season": {k: sdoc.get(k) for k in ("id", "title", "title_cn", "status", "task", "policy_trials", "chain_runs")},
        "env_sha256": env_fingerprint(season),
        "evidence_levels": {b: EVIDENCE_LEVELS[b] for b in BOARDS},
        "units": [u for u in units(season) if unit in (None, u["id"])],
        "boards": boards,
        "by_model": grouped(lambda r: r["agent"]["model"] or "(not declared)"),
        "by_author": grouped(lambda r: r["author"]),
        "attribution_note": "Author and model are declared by the submitter and are not checked.",
        "rules": RULES, "limits": LIMITS, "rejected": rejected, "entries": len(seen),
    }


def _placement(entry_id: str, season: str) -> Dict[str, Any]:
    current = board(season)
    for evidence in BOARDS:
        for uid, entries in current["boards"][evidence].items():
            for r in entries:
                if r["entry_id"] == entry_id:
                    return {"row": r, "of": len(entries), "leader": entries[0]}
    return {}


def add_entry(doc: Dict[str, Any]) -> Dict[str, Any]:
    """Score an entry file here, refuse it if the same settings are already listed, and put it on this machine's board."""
    if not isinstance(doc, dict) or doc.get("schema") != ENTRY_SCHEMA:
        raise ArenaError(f"Not a {ENTRY_SCHEMA} entry.")
    content, entry_id, score = evaluate(doc)
    season = content["season"]
    held = _placement(entry_id, season)
    if held:
        raise ArenaError(f"These settings are already on the board as entry {entry_id} by {held['row']['author']}. An entry is listed once.")
    stored = dict(doc)
    for key in ("params", "policies"):
        if key in content:
            stored[key] = content[key]
    author = doc.get("author")
    stored.update({
        "season": season, "evidence": content["evidence"], "evidence_meaning": EVIDENCE_LEVELS[content["evidence"]],
        "author": {"name": _text(author.get("name") if isinstance(author, dict) else author) or "anonymous", "declared": True},
        "agent": agent_block(doc.get("agent") if isinstance(doc.get("agent"), dict) else None),
        "entry_id": entry_id, "score": score, "env_sha256": env_fingerprint(season),
        "submitted_utc": _text(doc.get("submitted_utc"), 20) or _now(),
    })
    folder = local_entries_dir(season)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{entry_id}.json"
    path.write_text(json.dumps(stored, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    placed = _placement(entry_id, season)
    row = placed["row"]
    return {
        "entry_id": entry_id, "season": season, "unit": row["unit"], "evidence": row["evidence"],
        "rank": row["rank"], "of": placed["of"], "tied_with_leader": row["tied_with_leader"],
        "score": score, "author": row["author"], "agent": row["agent"], "file": str(path),
        "note": LIMITS[3]["en"] if row["evidence"] == "policy_evaluation" else LIMITS[0]["en"],
    }


def submit_from_body(ws, unit: str, author: str = "", agent: Optional[Dict[str, Any]] = None, season: str = DEFAULT_SEASON) -> Dict[str, Any]:
    """Enter what a body has practiced: the settings in its policy file, not a number it reports about itself."""
    if unit not in load_season(season)["open_units"]:
        raise ArenaError(f"Unit '{unit}' is not open in season {season}. Open units: {', '.join(load_season(season)['open_units'])}.")

    def policy_file(skill_id: str) -> dict:
        try:
            return json.loads((ws.skills_dir / skill_id / "policy.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    chain_policies = policy_file(TASK_ID).get("policies") or {}
    if unit == CHAIN:
        policies = {sid: (chain_policies.get(sid) or {}).get("params") for sid in POLICY_ORDER}
        if any(not v for v in policies.values()):
            raise ArenaError(f"{ws.display_name} has not practiced the full chain yet. Practice '{TASK_ID}' first.")
        entry = make_entry(CHAIN, policies=policies, author=author, agent=agent, season=season)
    else:
        params = policy_file(unit).get("best_params") or (chain_policies.get(unit) or {}).get("params")
        if not params:
            raise ArenaError(f"{ws.display_name} has not practiced '{unit}' yet. Practice it, or the full chain, first.")
        entry = make_entry(unit, params=params, author=author, agent=agent, season=season)
    out = add_entry(entry)
    ws.append_memory(
        f"Arena entry `{out['entry_id']}` · season {season} · `{unit}`",
        [f"Environment score: {out['score']['success_rate_pct']}% over {out['score']['trials']} trials (±{out['score']['noise_pp']} pp), "
         f"place {out['rank']} of {out['of']}, evidence `{out['evidence']}`",
         "Season 0 is a pipeline test on the practice model. The place carries no weight."],
    )
    return out
