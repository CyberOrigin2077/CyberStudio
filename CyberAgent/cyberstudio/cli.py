"""
cyberstudio — command line.

  cyberstudio                           On a terminal: open the interactive session (same as `cyberstudio shell`)
  cyberstudio shell [--body Adam]       Interactive session: a prompt, slash commands and chat with the body
  cyberstudio init                      Create a body and print the MCP config for your agent
  cyberstudio run [--port 8791]         Open the 3D workspace and the HTTP API
  cyberstudio mcp                       Serve MCP over stdio (any MCP client; also packaged as an agent plugin)
  cyberstudio connect [app]             Add this copy to Claude, ChatGPT or Claude Code, and say what was written
  cyberstudio practice [--seed N]       Practice the Assembling Christmas chain or one of its policies
  cyberstudio play [run|search|clip|board|submit]   Physics level: your own policy on a recorded grasp, in CPU MuJoCo
  cyberstudio attributes [cell|matrix]  Hand attributes: named ways to take an object, each tried on every object, in CPU MuJoCo
  cyberstudio verify <certificate.json> Re-run a practice or a physics level from its certificate and compare
  cyberstudio skill list|info|validate  Inspect and check skill packages
  cyberstudio plan <skill>              Commands that train and evaluate a skill in physics (CUDA machine)
  cyberstudio ingest-eval ...           Record a physics evaluation that ran elsewhere
  cyberstudio report                    Print the latest practice report
  cyberstudio arena rules|board|submit|verify|add   Stage-level arena, scored by the environment
  cyberstudio doctor                    Check this machine. Read-only
  cyberstudio completion zsh|bash       Print a shell completion script

Written to a terminal, the commands print aligned tables with a little colour. Written to a pipe or a file they
print the same plain text as always. `--no-color` or NO_COLOR turns the colour off; `--json` output never changes.
"""

import argparse
import errno
import json
import os
import sys
import threading
import webbrowser
from pathlib import Path
from typing import List, Optional


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False))


def _style(args):
    """What stdout can show. `tty` is False for a pipe or a file, and those keep the plain output."""
    from .term import Style
    return Style.detect(sys.stdout, no_color=getattr(args, "no_color", False))


def _show(lines) -> None:
    print("\n".join(lines))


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
    print("\nNext:\n  cyberstudio run        open the 3D workspace\n  cyberstudio practice   practice the 12-stage chain once"
          "\n  cyberstudio connect    add this server to Claude, ChatGPT or Claude Code for you")
    return 0


def _cmd_connect(args) -> int:
    from . import connect
    from .paths import HOME
    st = _style(args)
    if args.check:   # how far one app is from running a task here, step by step; nothing is written to the app
        got = connect.check(args.app if args.app and args.app != "all" else "claude-code")
        if args.json:
            _print(got)
            return 0 if got["can_execute"] else 1
        mark = {"ok": ("ok", "green"), "no": ("no", "yellow"), "warn": ("!!", "yellow"), "mismatch": ("!!", "yellow")}
        print(st.bold(f"{got['label']} {st.dot()} {got['state_label']}"))
        for s in got["steps"]:
            word, tone = mark.get(s["state"], ("--", "dim"))
            print(f"  {st.paint(word, tone)}  {s['label']:<12} {s['say']}")
            if s["fix"]:
                print(f"      next: {s['fix']['say']}" + (f"\n            {s['fix']['command']}" if s["fix"]["command"] else ""))
        print(f"\n  {got['note']}")
        return 0 if got["can_execute"] else 1
    if not args.app:
        rows = connect.status()
        if args.json:
            _print({"cli": connect.cli_name(), "server": connect.launch_entry(), "home": str(HOME), "apps": rows})
            return 0
        from .term import table
        tone = {"connected": "green", "not connected": "yellow", "connected to another copy": "yellow"}
        cli = connect.cli_name()
        print(st.bold(f"cyberstudio connect {st.dot()} which AI apps can call this copy"))
        _show(table(st, [], [[(r["client"], "bold"), r["label"], (r["state"], tone.get(r["state"], "dim"))] for r in rows]))
        print(f"\n  This copy starts with: {connect.entry_text(connect.launch_entry())}\n  Its bodies are kept in: {HOME}")
        print(f"\n  Connect one:   {cli} connect claude\n  Connect all:   {cli} connect all"
              "\n  `--remove` takes the server out again. `--dry-run` writes nothing.")
        return 0
    apps = [r["client"] for r in connect.status() if r["found"] and r["client"] != "chatgpt-web"] if args.app == "all" else [args.app]
    if not apps:
        raise RuntimeError("No Claude desktop app, ChatGPT desktop app, Codex or Claude Code was found on this machine.")
    results = [connect.connect(app, remove=args.remove, dry_run=args.dry_run, port=args.port) for app in apps]
    if args.json:
        _print(results)
    else:
        for i, res in enumerate(results):
            mark = st.ok("ok") if res["ok"] else st.bad("not done")
            print(("\n" if i else "") + f"{st.bold(res['label'])}  {'' if res['client'] == 'chatgpt-web' else mark}".rstrip())
            for line in res["lines"]:
                print(f"  {line}")
    return 0 if all(r["ok"] for r in results) else 1


def _cmd_run(args) -> int:
    from .server import run_server
    if args.open:
        threading.Timer(0.8, lambda: webbrowser.open(f"http://{args.host}:{args.port}")).start()
    try:
        run_server(host=args.host, port=args.port)
    except OSError as exc:
        if exc.errno != errno.EADDRINUSE:
            raise
        raise RuntimeError(f"Port {args.port} is already in use. Pick another with --port; `cyberstudio doctor` says what is there.") from exc
    return 0


def _cmd_shell(args) -> int:
    from .tui import Session
    return Session(body=args.body, port=args.port, agent_model=args.agent_model, no_color=args.no_color).run()


def _cmd_practice(args) -> int:
    from . import __version__
    from .feishu import send_feishu_report
    from .workspace import PhysicalWorkspace
    ws = PhysicalWorkspace(args.body)
    ws.ensure_initialized()
    summary = ws.practice(skill_id=args.skill, rounds=args.rounds, trials_per_round=args.trials,
                          human_demo_boost=0.6 if args.glove_demo else 0.0, seed=args.seed, backend=args.backend,
                          agent={"via": "cli", "client": "cyberstudio-cli", "client_version": __version__, "model": args.agent_model})
    st = _style(args)
    if args.json:
        _print(summary)
    elif st.tty:
        from .tui import practice_view
        _show(practice_view(st, summary, cert_path=ws.skills_dir / summary["skill_id"] / "eval_cert.json", state=ws.load_state()))
    else:
        from .report import format_morning_report
        print(format_morning_report(ws.load_state()))
        print(f"\nCertificate: {ws.skills_dir / summary['skill_id'] / 'eval_cert.json'}")
    if args.feishu:
        _print(send_feishu_report(ws.load_state()))
    return 0


def _cmd_skill(args) -> int:
    from .skillpack import HUB_ROOT, SkillPackage, SkillPackageError, load_hub
    st = _style(args)
    if args.action == "list":
        if st.tty:
            from .tui import skills_view
            _show(skills_view(st))
            return 0
        for sid, pkg in load_hub().items():
            m = pkg.manifest
            train = (m.get("training") or {}).get("task_id", "-")
            print(f"{sid:22s} {m['kind']:6s} evidence: {', '.join(pkg.evidence()):42s} physics task: {train}")
        return 0
    if args.action == "info":
        if not args.targets:
            print("usage: cyberstudio skill info <skill-id>", file=sys.stderr)
            return 2
        hub = load_hub()
        if args.targets[0] not in hub:
            raise ValueError(f"Unknown skill '{args.targets[0]}'. Available: {', '.join(hub)}.")
        pkg = hub[args.targets[0]]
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
            print(f"{st.bad('FAIL')} {name}")
            for p in problems:
                print(f"     - {p}")
        else:
            print(f"{st.ok('ok')}   {name}")
    return 1 if bad else 0


def _cmd_plan(args) -> int:
    from .backends import get_backend
    plan = get_backend("mimic").plan(args.skill)
    if args.json:
        _print(plan)
        return 0
    st = _style(args)
    if st.tty:
        from .tui import plan_view
        _show(plan_view(st, plan))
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
    st = _style(args)
    from .play import pack
    if pack.is_package(args.cert) or str(args.cert).endswith(pack.SUFFIX):
        # A challenge package: read in memory and played again as data. Nothing in it is executed.
        from . import __version__
        from .play import view
        if not args.no_run and sys.stderr.isatty() and not args.json:
            print("Reading the package, then playing its policy again on the whole grid ...", file=sys.stderr)
        out = pack.check_file(args.cert, rerun=not args.no_run, source={"via": "cli", "client": "cyberstudio-cli", "client_version": __version__})
        _print(out) if args.json else _show(view.check_view(st, out, args.cert))
        return 0 if out["state"] in ("reproduced", "not_checked") else 1
    cert = json.loads(Path(args.cert).read_text(encoding="utf-8"))
    if isinstance(cert, dict) and str(cert.get("schema", "")).startswith("cyberstudio.play-cert/"):
        from .play import view
        from .play.level import require_physics
        require_physics()
        from .play.run import verify_cert as verify_play
        out = verify_play(cert, trust_code=args.trust_code)
        _print(out) if args.json else _show(view.verify_view(st, out, args.cert))
        return 0 if out["ok"] else 1
    from .certs import verify_cert
    out = verify_cert(cert)
    if st.tty and not args.json:
        from .tui import verify_view
        _show(verify_view(st, out, args.cert))
    else:
        _print(out)
    return 0 if out["ok"] else 1


def _cmd_play(args) -> int:
    from . import __version__
    from .play import board as play_board
    from .play import view
    from .play.level import PlayError, load_level, require_physics
    st = _style(args)
    level = load_level(args.level)
    agent = {"via": "cli", "client": "cyberstudio-cli", "client_version": __version__, "model": args.agent_model}
    if args.action == "info":
        _print(level.summary()) if args.json else _show(view.level_view(st, level.summary()))
        return 0
    if args.action == "board":
        if args.public:
            from .play import public
            b = public.fetch(level.id)
            _print(b) if args.json else _show(view.public_board_view(st, b, same_level=b.get("level_sha256") == level.fingerprint()))
            return 0
        b = play_board.board(level.id)
        _print(b) if args.json else _show(view.board_view(st, b))
        return 0
    if args.action in ("explain", "pack"):
        # Both name one cell of the level and one version in it. `explain` reads a rollout that ships with the
        # level, or plays one; `pack` scores a version first when it has no score here.
        from .play import challenge as challenges
        ref = args.challenge or challenges.builtin(level.id)["default"]
        if args.action == "explain":
            from .play import explain
            out = explain.for_run(level, ref, args.file, args.circle)
            _print(out) if args.json else _show(view.explain_view(st, out))
            return 0
        from .play import pack
        if sys.stderr.isatty() and not args.json:
            print("Packing; a version with no score on this machine is scored first ...", file=sys.stderr)
        out = pack.write(level, ref, args.file, args.circle, out=args.out or ".", source=agent)
        _print(out) if args.json else _show(view.pack_view(st, out))
        return 0
    require_physics()
    from .play import run
    if args.action == "judge":
        # The command of the judge: the workflow of the board's repository runs it. It answers in JSON only.
        from .play import public
        from .play.level import list_levels
        secret = os.environ.get(public.SECRET_ENV, "")
        if not secret:
            raise PlayError(f"The judge needs its secret, in {public.SECRET_ENV}. Without it the trials could be computed by anyone.")
        if not args.data or not (args.rejudge or (args.entry and args.account and args.issue is not None)):
            print("usage: cyberstudio play judge --data DIR (--entry ISSUE.md --account LOGIN --issue N | --rejudge) [--reply FILE]", file=sys.stderr)
            return 2
        data = Path(args.data)
        if args.rejudge:
            out = {}
            for level_id in list_levels():
                one = load_level(level_id)
                baselines = public.judge_baselines(one, data, secret)
                out[level_id] = {"baselines_judged": baselines, **public.rejudge(one, data, secret)}
            reply = "\n".join(f"`{level_id}`: {r['entries']} entries on trials `{r['trials_id']}`; {r['rejudged'] + r['baselines_judged']} judged now." for level_id, r in out.items())
        else:
            got = public.intake(Path(args.entry).read_text(encoding="utf-8"), args.account, args.issue, data, secret)
            reply = got["reply"]
            out = {k: got.get(k) for k in ("accepted", "reason", "rank", "of")}
            out["entry_id"] = got["row"]["entry_id"] if got["row"] else ""
        if args.reply:
            Path(args.reply).write_text(reply + "\n", encoding="utf-8")
        _print(out)
        return 0

    def data_policy(path: str):
        if path.endswith(".py"):
            raise PlayError("A policy written as code runs on your machine only. The board and the search take a policy written as data (.json).")
        return json.loads(Path(path).read_text(encoding="utf-8"))

    if args.action == "submit":
        if not args.file:
            print("usage: cyberstudio play submit <policy.json> [--public [--link]] [--author NAME] [--agent-model MODEL]", file=sys.stderr)
            return 2
        if args.public:
            from .play import public
            out = public.enter(level, data_policy(args.file), author=args.author, agent=agent, post=not args.link)
            _print(out) if args.json else _show(view.public_entry_view(st, out))
            return 0
        out = play_board.submit(level.id, data_policy(args.file), author=args.author, agent=agent)
        _print(out) if args.json else _show(view.placement_view(st, out))
        return 0
    if args.action == "clip":
        from .play import clip as play_clip
        starts = len(level.doc["score"]["starts_mm"])
        if args.start is not None and not 1 <= args.start <= starts:
            raise PlayError(f"--start is the column of the grid, 1 to {starts}.")
        doc = python_file = None
        if args.file and args.file.endswith(".py"):
            python_file = args.file
        elif args.file and Path(args.file).is_file():
            doc = json.loads(Path(args.file).read_text(encoding="utf-8"))
            if isinstance(doc, dict) and isinstance(doc.get("policy"), dict):      # a certificate or an entry: the policy inside it
                doc = doc["policy"].get("document", doc["policy"])
        elif args.file:
            doc = run.policy_of(level, args.file)
        if (doc is not None or python_file) and args.start is None and sys.stderr.isatty() and not args.json:
            print("Choosing the rollout to show; scoring the policy first when it has no certificate here ...", file=sys.stderr)
        out = play_clip.record(level, doc, python_file=python_file, pad_friction=args.friction, start=None if args.start is None else args.start - 1,
                               mass_kg=None if args.grams is None else args.grams / 1000.0, compare=not args.no_compare, out=args.out, fmt=args.format)
        _print(out) if args.json else _show(view.clip_view(st, out))
        return 0
    title, policy_file = "The reference alone, nothing added", None
    if args.action == "search":
        note = sys.stderr.isatty() and not args.json
        if note:
            print(f"Searching for {min(args.rollouts, run.SEARCH_MAX)} rollouts, about {min(args.rollouts, run.SEARCH_MAX) * 0.04:.0f} s on a laptop ...", file=sys.stderr)
        found = run.search(level, rollouts=args.rollouts, seed=args.seed, start=data_policy(args.file) if args.file else None,
                           on_progress=(lambda p: print(f"  {p['rollouts']:5d}/{p['of']}  better", file=sys.stderr)) if note else None)
        policy_file = Path(args.out or "policy.json")
        policy_file.write_text(json.dumps(found["policy"]) + "\n", encoding="utf-8")
        result = run.play(level, found["policy"], agent=agent)
        result["search"] = {k: found[k] for k in ("rollouts", "candidates", "kept", "seconds", "what")}
        title = f"Random search, seed {args.seed}, {found['rollouts']} rollouts"
    elif args.file and args.file.endswith(".py"):
        result = run.play(level, python_file=args.file, agent=agent)
        title = f"{Path(args.file).name}, a policy written as code"
    else:
        result = run.play(level, json.loads(Path(args.file).read_text(encoding="utf-8")) if args.file else None, agent=agent)
        if args.file:
            title = f"{Path(args.file).name}, a policy written as data"
    if policy_file:
        result["policy_file"] = str(policy_file)
    if args.action == "run" and args.out:
        Path(args.out).write_text(json.dumps(result["certificate"], indent=1) + "\n", encoding="utf-8")
        result["file"] = args.out
    _print(result) if args.json else _show(view.score_view(st, result, title))
    return 0

def _cmd_attributes(args) -> int:
    from .attributes import catalog, view
    from .play.level import require_physics
    st = _style(args)
    if args.action == "info":
        out = catalog.overview()
        _print(out) if args.json else _show(view.matrix_view(st, out))
        return 0
    shipped = catalog.load()
    if args.action == "cell":
        if not args.object or not args.attribute:
            print("usage: cyberstudio attributes cell <object> <attribute> [--search] [--json]", file=sys.stderr)
            return 2
        object_id, attribute_id = catalog.known_object(args.object), catalog.attribute(args.attribute)["id"]
        require_physics()
        from .attributes import matrix
        if args.search and sys.stderr.isatty() and not args.json:
            print("Searching the settings of the cell again, about 20 s on a laptop ...", file=sys.stderr)
        out = matrix.cell(object_id, attribute_id, shipped=catalog.shipped_cell(shipped, object_id, attribute_id), search=args.search)
        _print(out) if args.json else _show(view.cell_view(st, out, shipped["pad_friction"], catalog.name_of(object_id)))
        return 0
    require_physics()
    from .attributes import matrix
    if sys.stderr.isatty() and not args.json:
        print("Every attribute on every object, a few minutes with one process per core ...", file=sys.stderr)
    doc = matrix.run(args.jobs)
    doc["code_sha256"] = catalog.fingerprint()
    differ = [f"{row['id']} {aid}" for row in doc["objects"] for aid, cell in row["cells"].items()
              if not matrix.same(cell, catalog.shipped_cell(shipped, row["id"], aid) or {})]
    if args.out:
        Path(args.out).write_text(json.dumps(doc) + "\n", encoding="utf-8")
    if args.json:
        _print({**doc, "differs_from_shipped": differ})
        return 0
    shown = {**doc, "objects": [{**o, "name": catalog.name_of(o["id"])} for o in doc["objects"]], "totals": catalog.totals(doc),
             "physics_available": True, "physics_missing": "", "same_code": True}
    _show(view.matrix_view(st, shown) + view.compare_view(st, doc, shipped, differ) + ([f"  Written to {args.out}"] if args.out else []))
    return 0

def _cmd_arena(args) -> int:
    from . import __version__, arena
    from .workspace import PhysicalWorkspace
    st = _style(args)
    pretty = st.tty and not args.json

    def placed(out) -> None:
        if pretty:
            from .tui import placement_view
            _show(placement_view(st, out))
        else:
            _print(out)

    if args.action == "rules":
        if args.json:
            _print({"season": arena.load_season(args.season), "units": arena.units(args.season), "rules": arena.RULES, "limits": arena.LIMITS})
            return 0
        if pretty:
            from .tui import arena_rules_view
            _show(arena_rules_view(st, arena.load_season(args.season), arena.units(args.season)))
            return 0
        season = arena.load_season(args.season)
        print(f"{season['title']}  [{season['status']}]\n\nUnits")
        for u in arena.units(args.season):
            print(f"  {u['id']:14s} {u['kind']:6s} {u['trials']:5d} trials from {u['starts_from']}")
        print("\nRules")
        for i, rule in enumerate(arena.RULES, 1):
            print(f"  {i}. {rule['text']}")
        print("\nKnown limits")
        for limit in arena.LIMITS:
            print(f"  - {limit['text']}")
        return 0
    if args.action == "board":
        b = arena.board(args.season, args.unit)
        if args.json:
            _print(b)
            return 0
        if pretty:
            from .tui import arena_board_view
            _show(arena_board_view(st, b))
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
        print("\n" + arena.LIMITS[0]["text"])
        return 0
    if args.action == "submit":
        if not args.unit:
            print("usage: cyberstudio arena submit --unit <unit> [--body Adam] [--author NAME] [--agent-model MODEL]", file=sys.stderr)
            return 2
        agent = {"via": "cli", "client": "cyberstudio-cli", "client_version": __version__, "model": args.agent_model}
        if args.physics_log:
            log = sys.stdin.read() if args.physics_log == "-" else Path(args.physics_log).read_text(encoding="utf-8")
            entry = arena.make_entry(args.unit, physics_log=log, checkpoint=args.checkpoint, author=args.author, agent=agent, season=args.season)
            placed(arena.add_entry(entry))
        else:
            ws = PhysicalWorkspace(args.body)
            ws.ensure_initialized()
            placed(arena.submit_from_body(ws, args.unit, author=args.author, agent=agent, season=args.season))
        return 0
    if not args.file:
        print(f"usage: cyberstudio arena {args.action} <entry.json>", file=sys.stderr)
        return 2
    doc = json.loads(Path(args.file).read_text(encoding="utf-8"))
    if args.action == "verify":
        out = arena.verify_entry(doc)
        _print(out)
        return 0 if out["ok"] else 1
    placed(arena.add_entry(doc))
    return 0


def _cmd_report(args) -> int:
    from .report import build_report
    from .workspace import PhysicalWorkspace
    ws = PhysicalWorkspace(args.body)
    ws.ensure_initialized()
    rep = build_report(ws)
    st = _style(args)
    if args.json:
        _print(rep)
    elif st.tty:
        from .tui import report_view
        _show(report_view(st, rep))
    else:
        print(rep["text"])
        for a in rep["attachments"]:
            print(f"[{a['kind']}] {a['path']}")
    return 0


def _cmd_backends(args) -> int:
    from .backends import list_backends
    st = _style(args)
    if st.tty:
        from .tui import backends_view
        _show(backends_view(st, list_backends()))
        return 0
    for b in list_backends():
        print(f"{b['name']:10s} evidence: {b['evidence']:18s} {'available' if b['available'] else 'not available here'}")
        print(f"           {b['summary']}" + (f"\n           {b['reason']}" if b["reason"] else ""))
    return 0


def _cmd_doctor(args) -> int:
    from .doctor import broken, doctor_view, run_checks
    checks = run_checks(args.port)
    if args.json:
        _print({"ok": not broken(checks), "checks": checks})
    else:
        _show(doctor_view(_style(args), checks))
    return 1 if broken(checks) else 0


def _cmd_completion(args) -> int:
    from .completion import completion_script
    sys.stdout.write(completion_script(args.shell, build_parser()))
    return 0


def build_parser() -> argparse.ArgumentParser:
    from . import __version__
    parser = argparse.ArgumentParser(prog="cyberstudio", description="Give your AI agent a body: two Virtual CyberDex hands, a skill hub and a practice loop.",
                                     epilog="On a terminal, `cyberstudio` without a command opens the interactive session.")
    parser.add_argument("--version", action="version", version=f"cyberstudio {__version__}")
    parser.add_argument("--no-color", action="store_true", help="Never colour the output. NO_COLOR in the environment does the same")
    sub = parser.add_subparsers(dest="cmd")

    p = sub.add_parser("shell", help="Interactive session: a prompt, slash commands and chat with the body")
    p.add_argument("--body", default="Adam")
    p.add_argument("--port", type=int, default=8791, help="Where /web looks for the 3D workspace page, or starts it")
    p.add_argument("--agent-model", default="", help="The model that directs this session. Recorded on certificates as declared, not checked")
    p.set_defaults(fn=_cmd_shell)

    p = sub.add_parser("init", help="Create a body and print the MCP config")
    p.add_argument("--body", default="Adam")
    p.set_defaults(fn=_cmd_init)

    for name in ("run", "serve"):
        p = sub.add_parser(name, help="Start the 3D workspace web server")
        p.add_argument("--host", default="127.0.0.1")
        p.add_argument("--port", type=int, default=8791)
        p.add_argument("--open", action="store_true", help="Open the workspace in the default browser")
        p.set_defaults(fn=_cmd_run)

    p = sub.add_parser("mcp", help="Serve MCP JSON-RPC over stdio. `cyberstudio run` serves the same tools over HTTP at /mcp")
    p.set_defaults(fn=lambda a: (__import__("cyberstudio.mcp_server", fromlist=["serve_stdio"]).serve_stdio(), 0)[1])

    p = sub.add_parser("connect", help="Add this copy to Claude, ChatGPT or Claude Code, and say exactly what was written")
    p.add_argument("app", nargs="?", choices=["claude", "chatgpt", "claude-code", "chatgpt-web", "all", "claude-desktop", "codex"],
                   help="Without one: list the apps on this machine and whether each is connected. Nothing is written")
    p.add_argument("--remove", action="store_true", help="Take the cyberstudio server out again")
    p.add_argument("--dry-run", action="store_true", help="Say what would be written and write nothing")
    p.add_argument("--check", action="store_true", help="Say how far the app is from running a task here: installed, configured, starts, connected, can execute. "
                                                         "Claude Code is checked from end to end; without an app it is the one checked")
    p.add_argument("--port", type=int, default=8791, help="The workspace port named in the chatgpt-web steps")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=_cmd_connect)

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

    p = sub.add_parser("verify", help="Re-run a practice or a physics level from its certificate, or a challenge package, and compare the result")
    p.add_argument("cert", help="A certificate (.json), or a challenge package (.challenge.zip) someone handed you")
    p.add_argument("--no-run", action="store_true", help="A challenge package: check the file and its hashes only; play nothing")
    p.add_argument("--trust-code", action="store_true", help="Run the Python policy inside a physics certificate. Only for code you have read")
    p.add_argument("--json", action="store_true", help="Print the JSON result on a terminal too")
    p.set_defaults(fn=_cmd_verify)

    p = sub.add_parser("play", help="Physics level: run a policy of your own on a recorded grasp, in CPU MuJoCo")
    p.add_argument("action", nargs="?", default="info", choices=["info", "run", "search", "explain", "pack", "clip", "board", "submit", "judge"],
                   help="info: the level and how to play (default). run: score a policy. search: random search for a starting point. "
                        "explain: which check a version fails first on one challenge, where, and what is only a guess. "
                        "pack: write one result on one challenge as a file another machine can check with `cyberstudio verify`. "
                        "clip: record one rollout as a short video file. board, submit: this machine's board, or the public one with --public. "
                        "judge: what the repository of the public board runs for each entry")
    p.add_argument("file", nargs="?", help="policy.json (data) or policy.py (code) for run and clip; policy.json for submit, or to continue a search from. "
                                           "clip, explain and pack also take the id of a run kept here or the name of one that ships with the level, or nothing")
    p.add_argument("--level", default="pinch")
    p.add_argument("--rollouts", type=int, default=600, help="How many rollouts a search may spend (the default takes about half a minute on a recent laptop)")
    p.add_argument("--seed", type=int, default=0, help="Seed of the search. The same seed gives the same policy")
    p.add_argument("--challenge", default=None, help="explain, pack: the challenge, one cell of the level, for example pinch-2-1 (default: the one the first screen opens)")
    p.add_argument("--circle", type=float, default=None, help="explain, pack: a smaller target circle than the level's own, in mm")
    p.add_argument("--out", default=None, help="run: also write the certificate here. search: where to write the policy (default policy.json). clip: where to write the video. "
                                               "pack: a file or a folder (default: the folder you are in)")
    p.add_argument("--friction", type=float, default=None, help="clip: fingertip friction of the rollout. One the level does not score makes the clip a what-if")
    p.add_argument("--start", type=int, default=None, help="clip: which start, as the column of the grid counted from 1. Default: the most slippery rollout the policy holds and the reference does not")
    p.add_argument("--grams", type=float, default=None, help="clip: weigh the piece differently. A what-if, never part of a score")
    p.add_argument("--format", default=None, choices=["mp4", "gif", "apng"], help="clip: mp4 and gif need ffmpeg, apng needs nothing (default mp4 when ffmpeg is installed)")
    p.add_argument("--no-compare", action="store_true", help="clip: the policy alone, without the recording next to it")
    p.add_argument("--public", action="store_true", help="board: read the public board. submit: enter the policy there, as an issue in the repository of the board. Entries are public")
    p.add_argument("--link", action="store_true", help="submit --public: post nothing; print a link that opens the entry filled in")
    p.add_argument("--entry", default=None, help="judge: a file with the text of the issue that carries the entry")
    p.add_argument("--account", default=None, help="judge: the account that opened the issue")
    p.add_argument("--issue", type=int, default=None, help="judge: the number of the issue")
    p.add_argument("--data", default=None, help="judge: the folder that holds the rows and the ranking (a checkout of the board's branch)")
    p.add_argument("--reply", default=None, help="judge: write the answer for the issue to this file")
    p.add_argument("--rejudge", action="store_true", help="judge: judge every row again and rebuild the ranking, after the level or the secret changed")
    p.add_argument("--author", default="", help="Who enters (submit). Declared, not checked")
    p.add_argument("--agent-model", default="", help="The model that directed the run. Recorded as declared, not checked")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=_cmd_play)

    p = sub.add_parser("attributes", help="Hand attributes: named ways for a hand to take an object, each tried on every object in CPU MuJoCo")
    p.add_argument("action", nargs="?", default="info", choices=["info", "cell", "matrix"],
                   help="info: the matrix that ships with the package (default). cell: run one cell again on this machine. "
                        "matrix: run every cell again and compare with the shipped matrix")
    p.add_argument("object", nargs="?", help="cell: the object, as `cyberstudio attributes --json` names it")
    p.add_argument("attribute", nargs="?", help="cell: the attribute, named shape.approach.axis.region")
    p.add_argument("--search", action="store_true", help="cell: search the settings of the grasp again instead of scoring the shipped one")
    p.add_argument("--jobs", type=int, default=0, help="matrix: how many processes (default: one per core, less one)")
    p.add_argument("--out", default=None, help="matrix: also write the matrix to this file")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=_cmd_attributes)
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

    p = sub.add_parser("doctor", help="Check this machine: Python, home folder, skill hub, optional tools, the workspace port")
    p.add_argument("--port", type=int, default=8791, help="The port to look at")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=_cmd_doctor)

    p = sub.add_parser("completion", help="Print a shell completion script")
    p.add_argument("shell", choices=["zsh", "bash"])
    p.set_defaults(fn=_cmd_completion)

    # `--no-color` is accepted after the subcommand as well. SUPPRESS keeps a subparser from resetting the global flag.
    for p in set(sub.choices.values()):
        p.add_argument("--no-color", action="store_true", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "fn", None):
        # Without a command: the interactive session on a terminal, the help text for a pipe or a script.
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            parser.print_help()
            return 0
        args = parser.parse_args(["shell"] + (["--no-color"] if args.no_color else []))
    try:
        return int(args.fn(args) or 0)
    except KeyboardInterrupt:
        print(file=sys.stderr)
        return 130
    except BrokenPipeError:
        # The reader went away (`cyberstudio ... | head`). Point stdout at nothing so the flush at exit stays quiet.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 141
    except (ValueError, RuntimeError, KeyError, OSError) as exc:
        from .term import Style
        message = f"{exc.strerror}: {exc.filename}" if isinstance(exc, OSError) and exc.strerror and exc.filename else str(exc)
        print(f"{Style.detect(sys.stderr, no_color=args.no_color).bad('cyberstudio:')} {message}", file=sys.stderr)
        if "during a rollout" in message:
            # A rollout that breaks on another MuJoCo release than the level was recorded with is most often about the release.
            from .play import software
            other = software.other_release()
            if other:
                print(other["say"], file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
