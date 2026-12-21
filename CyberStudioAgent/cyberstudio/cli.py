"""
cyberstudio — command line.

  cyberstudio init                      Create a body and print the MCP config for your agent
  cyberstudio run [--port 8791]         Open the 3D workspace and the HTTP API
  cyberstudio mcp                       Serve MCP over stdio (any MCP client; also packaged as an agent plugin)
  cyberstudio practice [--seed N]       Practice the Assembling Christmas chain or one of its policies
  cyberstudio verify <eval_cert.json>   Re-run a practice from its certificate and compare
  cyberstudio skill list|info|validate  Inspect and check skill packages
  cyberstudio plan <skill>              Commands that train and evaluate a skill in physics (CUDA machine)
  cyberstudio ingest-eval ...           Record a physics evaluation that ran elsewhere
  cyberstudio report                    Print the latest practice report
  cyberstudio arena rules|board|submit|verify|add   Stage-level arena, scored by the environment
"""

import argparse
import json
import sys
import threading
import webbrowser
from pathlib import Path
from typing import List, Optional


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False))


def _cmd_init(args) -> int:
    from .paths import HOME
    from .server import mcp_config
    from .workspace import PhysicalWorkspace
    ws = PhysicalWorkspace(args.body)
    state = ws.ensure_initialized()
    print(f"Body '{state['name']}' is ready: two Virtual CyberDex v1 hands, 23-DoF each, simulation only.")
    print(f"  Workspace : {ws.dir}")
    print("  Files     : BODY.yaml, MEMORY.md, skills/assembling-christmas/SKILL.md")
    print(f"  Home      : {HOME}  (override with CYBERSTUDIO_HOME)")
    print("\nAdd this MCP server to your agent:")
    _print(mcp_config())
    print("\nNext:\n  cyberstudio run        open the 3D workspace\n  cyberstudio practice   practice the 12-stage chain once")
    return 0


def _cmd_run(args) -> int:
    from .server import run_server
    if args.open:
        threading.Timer(0.8, lambda: webbrowser.open(f"http://{args.host}:{args.port}")).start()
    run_server(host=args.host, port=args.port)
    return 0


def _cmd_practice(args) -> int:
    from . import __version__
    from .feishu import send_feishu_report
    from .workspace import PhysicalWorkspace
    ws = PhysicalWorkspace(args.body)
    ws.ensure_initialized()
    summary = ws.practice(skill_id=args.skill, rounds=args.rounds, trials_per_round=args.trials,
                          human_demo_boost=0.6 if args.glove_demo else 0.0, seed=args.seed, backend=args.backend,
                          agent={"via": "cli", "client": "cyberstudio-cli", "client_version": __version__, "model": args.agent_model})
    if args.json:
        _print(summary)
    else:
        from .report import format_morning_report
        print(format_morning_report(ws.load_state()))
        print(f"\nCertificate: {ws.skills_dir / summary['skill_id'] / 'eval_cert.json'}")
    if args.feishu:
        _print(send_feishu_report(ws.load_state()))
    return 0


def _cmd_skill(args) -> int:
    from .skillpack import HUB_ROOT, SkillPackage, SkillPackageError, load_hub
    if args.action == "list":
        for sid, pkg in load_hub().items():
            m = pkg.manifest
            train = (m.get("training") or {}).get("task_id", "-")
            print(f"{sid:22s} {m['kind']:6s} evidence: {', '.join(pkg.evidence()):42s} physics task: {train}")
        return 0
    if args.action == "info":
        if not args.targets:
            print("usage: cyberstudio skill info <skill-id>", file=sys.stderr)
            return 2
        pkg = load_hub()[args.targets[0]]
        out = {"manifest": {k: v for k, v in pkg.manifest.items() if k != "stage_defs"}, "evidence": pkg.evidence()}
        if pkg.reference_path:
            out["reference_summary"] = pkg.reference().summary()
        _print(out)
        return 0
    targets = [Path(t) for t in args.targets] or [p.parent for p in sorted(HUB_ROOT.glob("*/skill.json"))]
    bad = 0
    for t in targets:
        try:
            pkg = SkillPackage(t if t.is_dir() else HUB_ROOT / str(t))
            problems = pkg.validate(deep=True)
        except SkillPackageError as exc:
            problems = [str(exc)]
        name = t.name
        if problems:
            bad += 1
            print(f"FAIL {name}")
            for p in problems:
                print(f"     - {p}")
        else:
            print(f"ok   {name}")
    return 1 if bad else 0


def _cmd_plan(args) -> int:
    from .backends import get_backend
    plan = get_backend("mimic").plan(args.skill)
    if args.json:
        _print(plan)
        return 0
    print(f"Physics training plan for '{plan['skill_id']}' (task {plan['task_id']}, reference {plan['reference_file']})")
    print(f"Requires: {plan['requires']}")
    print(f"CyberMimic: {plan['mimic_root'] or 'not found (set CYBERSTUDIO_MIMIC_ROOT)'}")
    if plan["reference_in_sync"] is not None:
        print("Hub reference matches the CyberMimic file: " + ("yes" if plan["reference_in_sync"] else "NO, re-export the package"))
    for i, step in enumerate(plan["steps"], 1):
        print(f"\n{i}. {step['what']}\n   {step['cmd']}")
    return 0


def _cmd_ingest(args) -> int:
    from .workspace import PhysicalWorkspace
    ws = PhysicalWorkspace(args.body)
    ws.ensure_initialized()
    text = sys.stdin.read() if args.log == "-" else Path(args.log).read_text(encoding="utf-8")
    doc = ws.ingest_eval(args.skill, text, checkpoint=args.checkpoint)
    for m in doc["modes"]:
        print(f"{m['mode']:8s} {m['successes']}/{m['n']} ({m['success_rate_pct']}%)  object error max median {m['obj_err_max_median_mm']} mm")
    print(f"Recorded as evidence '{doc['evidence']}' in {ws.skills_dir / args.skill / 'physics_eval.json'}")
    return 0


def _cmd_verify(args) -> int:
    from .certs import verify_cert
    out = verify_cert(json.loads(Path(args.cert).read_text(encoding="utf-8")))
    _print(out)
    return 0 if out["ok"] else 1


def _cmd_arena(args) -> int:
    from . import __version__, arena
    from .workspace import PhysicalWorkspace
    if args.action == "rules":
        if args.json:
            _print({"season": arena.load_season(args.season), "units": arena.units(args.season), "rules": arena.RULES, "limits": arena.LIMITS})
            return 0
        season = arena.load_season(args.season)
        print(f"{season['title']}  [{season['status']}]\n\nUnits")
        for u in arena.units(args.season):
            print(f"  {u['id']:14s} {u['kind']:6s} {u['trials']:5d} trials from {u['starts_from']}")
        print("\nRules")
        for i, rule in enumerate(arena.RULES, 1):
            print(f"  {i}. {rule['en']}")
        print("\nKnown limits")
        for limit in arena.LIMITS:
            print(f"  - {limit['en']}")
        return 0
    if args.action == "board":
        b = arena.board(args.season, args.unit)
        if args.json:
            _print(b)
            return 0
        print(f"{b['season']['title']}  [{b['season']['status']}]  environment {b['env_sha256'][:16]}")
        for evidence in arena.BOARDS:
            print(f"\n== evidence: {evidence} · {b['evidence_levels'][evidence]}")
            for uid, rows in b["boards"][evidence].items():
                if not rows:
                    continue
                print(f"\n  {uid}")
                for r in rows:
                    who = f"{r['author']} / {r['agent']['model'] or 'model not declared'}"
                    tags = ("  baseline" if r["baseline"] else "") + ("  tied with the leader" if r["rank"] > 1 and r["tied_with_leader"] else "")
                    print(f"   {r['rank']:2d}. {r['success_rate_pct']:5.1f}% ±{r['noise_pp']:<4} {r['successes']:4d}/{r['trials']:<5d} {r['entry_id']}  {who}{tags}")
            if not any(b["boards"][evidence].values()):
                print("  no entries")
        if b["rejected"]:
            print(f"\n{len(b['rejected'])} entry file(s) refused:")
            for rej in b["rejected"]:
                print(f"  {rej['file']}: {rej['reason']}")
        print("\n" + arena.LIMITS[0]["en"])
        return 0
    if args.action == "submit":
        if not args.unit:
            print("usage: cyberstudio arena submit --unit <unit> [--body Adam] [--author NAME] [--agent-model MODEL]", file=sys.stderr)
            return 2
        agent = {"via": "cli", "client": "cyberstudio-cli", "client_version": __version__, "model": args.agent_model}
        if args.physics_log:
            log = sys.stdin.read() if args.physics_log == "-" else Path(args.physics_log).read_text(encoding="utf-8")
            entry = arena.make_entry(args.unit, physics_log=log, checkpoint=args.checkpoint, author=args.author, agent=agent, season=args.season)
            _print(arena.add_entry(entry))
        else:
            ws = PhysicalWorkspace(args.body)
            ws.ensure_initialized()
            _print(arena.submit_from_body(ws, args.unit, author=args.author, agent=agent, season=args.season))
        return 0
    if not args.file:
        print(f"usage: cyberstudio arena {args.action} <entry.json>", file=sys.stderr)
        return 2
    doc = json.loads(Path(args.file).read_text(encoding="utf-8"))
    if args.action == "verify":
        out = arena.verify_entry(doc)
        _print(out)
        return 0 if out["ok"] else 1
    _print(arena.add_entry(doc))
    return 0


def _cmd_report(args) -> int:
    from .report import build_report
    from .workspace import PhysicalWorkspace
    ws = PhysicalWorkspace(args.body)
    ws.ensure_initialized()
    rep = build_report(ws)
    if args.json:
        _print(rep)
    else:
        print(rep["text"])
        for a in rep["attachments"]:
            print(f"[{a['kind']}] {a['path']}")
    return 0


def _cmd_backends(args) -> int:
    from .backends import list_backends
    for b in list_backends():
        print(f"{b['name']:10s} evidence: {b['evidence']:18s} {'available' if b['available'] else 'not available here'}")
        print(f"           {b['summary']}" + (f"\n           {b['reason']}" if b["reason"] else ""))
    return 0


def build_parser() -> argparse.ArgumentParser:
    from . import __version__
    parser = argparse.ArgumentParser(prog="cyberstudio", description="Give your AI agent a body: two Virtual CyberDex hands, a skill hub and a practice loop.")
    parser.add_argument("--version", action="version", version=f"cyberstudio {__version__}")
    sub = parser.add_subparsers(dest="cmd")

    p = sub.add_parser("init", help="Create a body and print the MCP config")
    p.add_argument("--body", default="Adam")
    p.set_defaults(fn=_cmd_init)

    for name in ("run", "serve"):
        p = sub.add_parser(name, help="Start the 3D workspace web server")
        p.add_argument("--host", default="127.0.0.1")
        p.add_argument("--port", type=int, default=8791)
        p.add_argument("--open", action="store_true", help="Open the workspace in the default browser")
        p.set_defaults(fn=_cmd_run)

    p = sub.add_parser("mcp", help="Serve MCP JSON-RPC over stdio")
    p.set_defaults(fn=lambda a: (__import__("cyberstudio.mcp_server", fromlist=["serve_stdio"]).serve_stdio(), 0)[1])

    p = sub.add_parser("practice", help="Practice the Assembling Christmas chain or one of its policies")
    p.add_argument("--body", default="Adam")
    p.add_argument("--skill", default="assembling-christmas")
    p.add_argument("--rounds", type=int, default=4)
    p.add_argument("--trials", type=int, default=240)
    p.add_argument("--seed", type=int, default=None, help="Fix it to repeat a run exactly")
    p.add_argument("--backend", default="surrogate")
    p.add_argument("--agent-model", default="", help="The model that directed this practice. Recorded on the certificate as declared, not checked")
    p.add_argument("--glove-demo", action="store_true", help="Include targeted CyberGlove recovery demos")
    p.add_argument("--feishu", action="store_true", help="Also send the report to Feishu via lark-cli")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=_cmd_practice)

    p = sub.add_parser("skill", help="Inspect and check skill packages")
    p.add_argument("action", choices=["list", "info", "validate"])
    p.add_argument("targets", nargs="*", help="Skill id (info) or package folders (validate; default: the bundled hub)")
    p.set_defaults(fn=_cmd_skill)

    p = sub.add_parser("plan", help="Commands that train and evaluate a skill in physics simulation")
    p.add_argument("skill")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=_cmd_plan)

    p = sub.add_parser("ingest-eval", help="Record a physics evaluation from eval_track.py output")
    p.add_argument("--skill", required=True)
    p.add_argument("--log", required=True, help="Path to the evaluator output, or - for stdin")
    p.add_argument("--checkpoint", default=None, help="Name of the evaluated checkpoint; without it the run is recorded as the zero-residual reference")
    p.add_argument("--body", default="Adam")
    p.set_defaults(fn=_cmd_ingest)

    p = sub.add_parser("verify", help="Re-run a practice from its certificate and compare the result")
    p.add_argument("cert")
    p.set_defaults(fn=_cmd_verify)

    p = sub.add_parser("arena", help="Stage-level arena: rules, boards, submit, verify or add an entry")
    p.add_argument("action", choices=["rules", "board", "submit", "verify", "add"])
    p.add_argument("file", nargs="?", help="Entry file (verify, add)")
    p.add_argument("--unit", default=None, help="A policy id, or 'chain' for the full chain")
    p.add_argument("--body", default="Adam")
    p.add_argument("--author", default="", help="Who enters. Declared, not checked")
    p.add_argument("--agent-model", default="", help="The model that directed the practice. Declared, not checked")
    p.add_argument("--physics-log", default=None, help="Evaluator output for a physics entry, or - for stdin")
    p.add_argument("--checkpoint", default=None, help="Name of the evaluated checkpoint (physics entries)")
    p.add_argument("--season", default="s0")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=_cmd_arena)

    p = sub.add_parser("report", help="Print the latest practice report")
    p.add_argument("--body", default="Adam")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=_cmd_report)

    p = sub.add_parser("backends", help="List practice backends")
    p.set_defaults(fn=_cmd_backends)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "fn", None):
        parser.print_help()
        return 0
    try:
        return int(args.fn(args) or 0)
    except (ValueError, RuntimeError, KeyError, FileNotFoundError) as exc:
        print(f"cyberstudio: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
