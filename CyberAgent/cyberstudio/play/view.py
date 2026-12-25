"""What the `cyberstudio play` commands print. The same lines go to a terminal and to a pipe; colour is added only
where the stream can show it. Standard library only."""

from typing import Any, Dict, List

from ..term import Style, table, wrap
from ..vocab import said


def _marks(st: Style):
    return ("■", "·") if st.unicode else ("#", ".")


def grid_view(st: Style, score: Dict[str, Any], baseline: Dict[str, Any] = None) -> List[str]:
    """One row per fingertip friction, one mark per start: carried or not."""
    yes, no = _marks(st)
    n = len(score["grid"][0]) if score["grid"] else 0
    lines = ["  " + st.dim("friction   start " + " ".join(str(i + 1) for i in range(n)))]
    for pad, row in zip(score["pad_friction"], score["grid"]):
        cells = " ".join(st.ok(yes) if ok else st.dim(no) for ok in row)
        lines.append(f"  {pad:>8.2f}         {cells}   {sum(row)}/{n}")
    total = f"{score['points']} of {score['of']} points"
    if baseline and baseline.get("points") is not None:
        total += f"   (the reference alone: {baseline['points']})"
    lines += ["", "  " + st.bold(total)]
    return lines


def level_view(st: Style, s: Dict[str, Any]) -> List[str]:
    lines = [st.bold(s["title"]) + st.dim(f"  level `{s['id']}` {st.dot()} evidence {s['evidence']}"), ""]
    lines += wrap(s["task"], st.width - 2, "  ")
    lines += ["", st.bold("Score")]
    lines += wrap(s["score"]["points"], st.width - 2, "  ")
    for name, check in s["score"]["checks"].items():
        lines += wrap(f"{name}: {check['what']}", st.width - 4, "    ")
    lines += ["", st.bold("The reference alone, nothing added")]
    lines += grid_view(st, {**s["baseline"], "pad_friction": s["score"]["pad_friction"]})
    lines += ["", st.bold("A policy")]
    lines += wrap(f"Sees {s['observation']['size']} numbers and returns {s['action']['size']}, one per joint, {s['steps'] + s['settle_steps']} times per rollout. "
                  "`cyberstudio play info --json` lists every entry.", st.width - 2, "  ")
    lines += table(st, [], [[(kind, "cyan"), what.split(". ")[0] + "."] for kind, what in s["policy_kinds"].items()])
    lines += ["", st.bold("Next")]
    if not s["physics_available"]:
        # The command stays on a line of its own, so that it can be copied whole.
        what, _, command = s["physics_missing"].partition(" Install with: ")
        lines += [st.warn(line) for line in wrap(what + (" Install with:" if command else ""), st.width - 2, "  ")]
        lines += ["    " + command, ""] if command else []
    lines += table(st, [], [
        [("cyberstudio play run", "cyan"), "score the reference with nothing added"],
        [("cyberstudio play search", "cyan"), "random search for a first policy; writes policy.json"],
        [("cyberstudio play run policy.json", "cyan"), "score a policy written as data"],
        [("cyberstudio play run policy.py", "cyan"), "score a policy written as code: def policy(observation)"],
        [("cyberstudio play clip policy.json", "cyan"), "record one rollout as a short video you can send"],
        [("cyberstudio play submit policy.json", "cyan"), "enter a policy on this machine's board; --public enters the public one"],
    ])
    lines += ["", *[st.dim(line) for line in wrap(said(s["evidence_meaning"]), st.width)]]
    if s.get("open_question"):
        lines += [st.dim(line) for line in wrap(s["open_question"], st.width)]
    return lines


def score_view(st: Style, result: Dict[str, Any], title: str) -> List[str]:
    score = result["score"]
    lines = [st.bold(title) + st.dim(f"  evidence {result['certificate']['evidence']} {st.dot()} {score['rollouts']} rollouts in {score['seconds']} s"), ""]
    lines += grid_view(st, score, result.get("baseline"))
    failed = score["failed_checks"]
    if score["points"] < score["of"]:
        lines.append("  " + st.dim(f"failed checks: lifted {failed['lifted']}, carried {failed['carried']}, placed {failed['placed']} (a cell can fail more than one)"))
    lines.append("")
    if result.get("policy_file"):
        lines.append(f"  Policy       {result['policy_file']}")
    if result.get("file"):
        lines.append(f"  Certificate  {result['file']}")
        lines.append(f"  Check it     cyberstudio verify {result['file']}")
        if result["certificate"]["policy"]["form"] == "data":
            lines.append(f"  Watch it     cyberstudio run, then open /play?run={result['run']}")
    lines += ["", st.dim(said(result["certificate"]["evidence_meaning"]))]
    return lines


def verify_view(st: Style, out: Dict[str, Any], path: str = "") -> List[str]:
    verdict = st.ok("ok   ") if out["ok"] else st.bad("FAIL ")
    if "points" not in out:
        return [verdict + out.get("reason", "The certificate could not be checked.")]
    agent = out.get("agent") or {}
    made, here = out.get("made_with") or {}, out["checked_with"]
    rows = [
        ["Level", f"{out['level']} {st.dot()} " + ("same as the certificate" if out["same_level"] else "differs from the one the certificate was made on")],
        ["Re-run", f"{out['points']} of {out['of']} points here; the certificate states {out['stated_points']}. Evidence {out['evidence']}."],
        ["Policy", "data, read and not executed" if out["policy_form"] == "data" else "Python code, executed because you said you trust it"],
        ["Made with", f"MuJoCo {made.get('mujoco', '?')} on {made.get('platform', '?')}; checked with MuJoCo {here['mujoco']} on {here['platform']}"],
        ["Directed by", f"{agent.get('model') or 'model not declared'} via {agent.get('client') or agent.get('via') or 'unknown'} (declared, not checked)"],
    ]
    if out.get("reason"):
        rows.append(["Reason", (out["reason"], "green" if out["ok"] else "red")])
    if path:
        rows.append(["Certificate", path])
    head = "The score reproduces from its certificate." if out["ok"] else "The certificate does not hold."
    return [verdict + st.bold(head)] + table(st, [], [[(r[0], "dim"), r[1]] for r in rows])


def board_view(st: Style, b: Dict[str, Any]) -> List[str]:
    lines = [st.bold(b["level"]["title"]) + st.dim(f"  board {st.dot()} evidence {b['evidence']} {st.dot()} level {b['level_sha256'][:16]}"), ""]
    if not b["physics_available"]:
        return lines + [st.warn(line) for line in wrap(b["physics_missing"], st.width - 2, "  ")]
    if not b["rows"]:
        lines.append("  no entries")
    cells = []
    for r in b["rows"]:
        notes = ", ".join(x for x in ("baseline" if r["baseline"] else "", "tied with the leader" if r["rank"] > 1 and r["tied_with_leader"] else "") if x)
        cells.append([str(r["rank"]), f"{r['success_rate_pct']:.1f}%", f"±{r['noise_pp']}", f"{r['successes']}/{r['trials']}",
                      " ".join(str(n) for n in r["by_friction"]), r["entry_id"], r["author"], r["agent"]["model"] or ("not declared", "dim"), (notes, "dim")])
    lines += table(st, ["#", "Carried", "Noise", "Cells", "Per friction", "Entry", "Author", "Model", ""], cells, right=(0, 1, 2, 3))
    if b["rejected"]:
        lines += ["", st.warn(f"{len(b['rejected'])} entry file(s) refused:")] + [f"  {rej['file']}: {rej['reason']}" for rej in b["rejected"]]
    lines.append("")
    lines += [st.dim(line) for line in wrap(f"{b['scoring']} Per friction: {', '.join(str(f) for f in b['rows'][0]['pad_friction']) if b['rows'] else ''}. "
                                            "Author and model are declared, not checked.", st.width)]
    lines += [st.warn(line) for line in wrap(b["limits"][0]["text"], st.width)]
    return lines


def placement_view(st: Style, out: Dict[str, Any]) -> List[str]:
    score, agent = out["score"], out.get("agent") or {}
    tied = ", tied with the leader" if out["tied_with_leader"] and out["rank"] > 1 else ""
    rows = [
        ["Score", f"{score['successes']} of {score['trials']} cells carried ({score['success_rate_pct']}% ±{score['noise_pp']} pp), on {score['starts']} starts drawn from the policy"],
        ["Place", f"{out['rank']} of {out['of']}{tied}"],
        ["Evidence", out["evidence"]],
        ["Author", f"{out['author']} (declared, not checked)"],
        ["Model", f"{agent.get('model') or 'not declared'} (declared, not checked)"],
        ["File", out["file"]],
        ["Note", (out["note"], "yellow")],
    ]
    return [st.bold(f"Entered level `{out['level']}` as entry {out['entry_id']}")] + table(st, [], [[(r[0], "dim"), r[1]] for r in rows])

def _clean(value: Any, limit: int = 60) -> str:
    """Text that came from somewhere else, safe to print on a terminal."""
    return "".join(ch if ch.isprintable() else " " for ch in str(value if value is not None else "")).strip()[:limit]


def public_board_view(st: Style, b: Dict[str, Any], same_level: bool = True) -> List[str]:
    lines = [st.bold(_clean(b["level"]["title"], 80)) + st.dim(f"  public board {st.dot()} evidence {_clean(b['evidence'])} {st.dot()} level {_clean(b['level_sha256'], 16)} "
                                                              f"{st.dot()} trials {_clean(b.get('trials_id')) or 'none yet'}"), ""]
    if not b["rows"]:
        lines.append("  no entries")
    cells = []
    for r in b["rows"]:
        notes = ", ".join(x for x in ("baseline" if r.get("baseline") else "", "tied with the leader" if r["rank"] > 1 and r.get("tied_with_leader") else "") if x)
        who = _clean(r["account"]) + (f" ({_clean(r['author'], 30)})" if r.get("author") and r["author"] != r["account"] else "")
        cells.append([str(r["rank"]), f"{r['success_rate_pct']:.1f}%", f"±{r['noise_pp']}", f"{r['successes']}/{r['trials']}", " ".join(str(n) for n in r["by_friction"]),
                      f"{r['held_back']['successes']}/{r['held_back']['trials']}", _clean(r["entry_id"]), who,
                      _clean((r.get("agent") or {}).get("model")) or ("not declared", "dim"), (notes, "dim")])
    lines += table(st, ["#", "Carried", "Noise", "Trials", "Per friction", "Held back", "Entry", "Account", "Model", ""], cells, right=(0, 1, 2, 3))
    lines.append("")
    lines += [st.dim(line) for line in wrap(f"{_clean(b['scoring'], 600)} Per friction: {', '.join(str(f) for f in b['pad_friction'])}, on {b['starts']} starts each. "
                                            "The account is the GitHub account that entered; the name in brackets and the model are declared, not checked.", st.width)]
    lines += [st.dim(line) for line in wrap(f"Judged in {_clean(b.get('repository'), 100)}, at most {b.get('daily_limit', '?')} entries per account in 24 hours. "
                                            f"Read from {_clean(b.get('source'), 300)}, written {_clean(b.get('updated_utc'))}. "
                                            + (f"{b['earlier_entries']} earlier entries were judged on another version of the level or on earlier trials and are not ranked. " if b.get("earlier_entries") else "")
                                            + "Enter with: cyberstudio play submit policy.json --public", st.width)]
    if not same_level:
        lines += [st.warn(line) for line in wrap("The board judges another version of this level than the copy on this machine. Update CyberStudio to practise on the same one.", st.width)]
    lines += [st.warn(line) for line in wrap(_clean(b["limits"][0]["text"], 400), st.width)]
    return lines


def public_entry_view(st: Style, out: Dict[str, Any]) -> List[str]:
    rows = [["Board", f"{out['repository']} (public: the policy can be read by anyone)"]]
    if out["posted"]:
        rows.append(["Issue", (out["issue"], "green")])
    elif out["link"]:
        rows.append(["Link", out["link"]])
    rows.append(["Text", out["file"]])
    if not out["posted"] and not out["link"]:
        rows.append(["Title", out["title"]])
    if out["problem"]:
        rows.append(["Problem", (out["problem"], "red")])
    lines = [st.bold(("Entered" if out["posted"] else "An entry for") + f" the public board of level `{out['level']}`: entry {out['entry_id']}")]
    lines += table(st, [], [[(r[0], "dim"), r[1]] for r in rows])
    lines += ["", *wrap(out["say"], st.width)]
    if out.get("note"):
        lines += [st.warn(line) for line in wrap(out["note"], st.width)]
    lines += [st.dim(line) for line in wrap("The judge plays the policy on its own trials. A score from this machine is not sent and would not be used.", st.width)]
    return lines

def clip_view(st: Style, out: Dict[str, Any]) -> List[str]:
    size = f"{out['bytes'] / 1e6:.1f} MB" if out["bytes"] >= 1e6 else f"{out['bytes'] / 1e3:.0f} kB"
    rows = [["Clip", out["file"]], ["Still", out["still"]], ["Rollout", out["rollout"]]]
    for who, label in (("reference", "The recording alone"), ("policy", "With the policy")):
        if who in out["cells"]:
            rows.append([label, (out["verdicts"][who], "green" if out["cells"][who]["ok"] else "red")])
    rows.append(["Caption", out["caption"]])
    lines = [st.bold("A clip of one rollout") + st.dim(f"  {out['format']} {st.dot()} {out['seconds']} s {st.dot()} {out['width']}x{out['height']} {st.dot()} {size} {st.dot()} evidence {out['evidence']}"), ""]
    lines += table(st, [], [[(r[0], "dim"), r[1]] for r in rows])
    lines += ["", *[(st.warn if out["what_if"] else st.dim)(line) for line in wrap(out["say"], st.width)]]
    return lines


def _labelled(st: Style, label: str, text: str, tone: str = "") -> List[str]:
    """One labelled paragraph: the label in its column, the text wrapped beside it."""
    width, lines = 24, wrap(text, max(30, st.width - 28))
    return [f"  {st.dim(label.ljust(width))}  " + (st.paint(lines[0], tone) if tone else lines[0])] + ["  " + " " * width + "  " + (st.paint(line, tone) if tone else line) for line in lines[1:]]


def explain_view(st: Style, doc: Dict[str, Any]) -> List[str]:
    """One explanation, in the order every surface says it: the verdict, the checks, the first one that fails,
    where, what was measured, the guesses, what is not available, the source."""
    first, cond = doc["first_violation"], doc["condition"]
    ok = doc["verdict"]["ok"]
    lines = [st.bold(f"Run {doc['run']} on {doc['challenge']}") + st.dim(f"  fingertip friction {cond['pad_friction']:g} {st.dot()} start {cond['start'] + 1} {st.dot()} "
                                                                    f"{doc['circle_mm']:g} mm circle {st.dot()} evidence {doc['evidence']}"), ""]
    lines.append("  " + (st.ok("Every check passes.") if ok else st.bad("The goal is not met.")))
    lines += table(st, [], [[row["name"], ("yes", "green") if row["ok"] else ("no", "red"), row["got"], (row["held"], "dim")] for row in doc["checks"]], indent=4)
    lines.append("")
    if first:
        lines += _labelled(st, "First check that fails", f"{first['name']}: {first['measured']}", "red")
        lines += _labelled(st, "Where", (f"step {first['step']}, {first['t_s']:g} s. " if first["step"] is not None else "not available. ") + first["moment"])
        if doc["frame"]:
            lines += _labelled(st, "Open that moment", f"cyberstudio run, then open {doc['frame']['open']}")
    for fact in doc["facts"]:
        if fact["id"] in ("touch", "fingers"):
            lines += _labelled(st, "Measured step by step", fact["say"])
    for cause in doc["causes"]:
        rests = ", ".join(f["field"] for f in doc["facts"] if f["id"] in cause["rests_on"])
        lines += _labelled(st, "A guess, not a finding", f"{cause['say']} It rests on {rests}; nothing here measured why.", "yellow")
    lines += _labelled(st, "Not available", "; ".join(f"{u['what']} ({u['why']})" for u in doc["unavailable"]) + ".")
    ran = "Nothing was run for this answer." if not doc["simulations"] else f"{doc['simulations']} simulation was run on this machine to read the steps."
    lines += _labelled(st, "Source", f"{doc['source']}. {ran}")
    return lines


def pack_view(st: Style, out: Dict[str, Any]) -> List[str]:
    """The lines the command line prints for a package that was written: the file, what it holds and what it states."""
    m, claims = out["manifest"], out["manifest"]["claims"]
    ok = claims["verdict"]["ok"]
    rows = [
        ["File", out["file"]],
        ["Holds", f"{len(m['files']) + 1} JSON documents, {out['bytes'] / 1e3:.1f} kB. No code."],
        ["Challenge", f"{m['challenge']}, {claims['circle_mm']:g} mm circle"],
        ["Run", f"{m['run']}" + (f" ({m['named']})" if m["named"] != m["run"] else "")],
        ["Says", ("the piece ends inside the circle" if ok else "the piece does not end inside the circle", "green" if ok else "red")],
        ["Grid", f"{claims['points']} of {claims['of']}"],
        ["Made with", ", ".join(f"{k} {v}" for k, v in m["made_with"].items())],
        ["Simulated now", f"{out['simulations']} simulations" if out["simulations"] else "nothing: the score was already on this machine"],
        ["Check it", f"cyberstudio verify {out['file']}"],
    ]
    lines = [st.bold("A challenge package was written") + st.dim(f"  evidence {m['evidence'][0]['kind']} {st.dot()} sha256 {out['sha256'][:16]}"), ""]
    lines += table(st, [], [[(r[0], "dim"), r[1]] for r in rows])
    lines += ["", *[st.dim(line) for line in wrap("The file is on this machine and was sent nowhere. Hand it on yourself; whoever gets it checks it with the command above, "
                                                 "which plays the policy again. Nothing in a package is executed.", st.width)]]
    return lines


def check_view(st: Style, out: Dict[str, Any], path: str = "") -> List[str]:
    """The answer to a package that was handed over. A package that fails as it says it fails is reproduced."""
    state = out["state"]
    head = {"reproduced": st.ok("ok   ") + st.bold("The package reproduces on this machine."),
            "differs": st.bad("FAIL ") + st.bold("The package does not reproduce on this machine."),
            "not_checked": st.warn("--   ") + st.bold("The package is whole. Nothing was played again."),
            "refused": st.bad("FAIL ") + st.bold("This file was not accepted as a challenge package.")}[state]
    mark = lambda ok: ("ok", "green") if ok else ("--", "yellow") if ok is None else ("no", "red")
    lines = [head, ""]
    for step in out["steps"]:
        text = wrap(step["say"], max(30, st.width - 10))
        lines += table(st, [], [[mark(step["ok"]), text[0]]]) + ["      " + line for line in text[1:]]
    rows = []
    if out.get("here"):
        here, claimed = out["here"], out.get("claimed") or {}
        rows.append(["Here", f"{here['points']} of {here['of']} on the grid; the package states {claimed.get('points')}. {out['simulations']} simulations, evidence {out['evidence']}."])
        made, mine = out.get("made_with") or {}, out["checked_with"]
        rows.append(["Made with", f"MuJoCo {made.get('mujoco', '?')} on {made.get('platform', '?')}; checked with MuJoCo {mine['mujoco']} on {mine['platform']}"])
        rows.append(["Watch it", f"cyberstudio run, then open {out['watch']}"])
    if out.get("reason"):
        rows.append(["Reason", (out["reason"], "red" if state in ("differs", "refused") else "yellow")])
    if path:
        rows.append(["Package", path])
    if rows:
        lines += [""] + table(st, [], [[(r[0], "dim"), r[1]] for r in rows])
    return lines
