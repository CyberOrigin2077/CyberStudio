"""
cyberstudio shell: an interactive terminal session with one body.

A prompt, slash commands and the body's status, over the same functions the one-shot commands call. Plain text goes
to the body chat the web workspace uses. The views in the first half of this file are also what the one-shot
commands print when they write to a terminal.
"""

import argparse
import difflib
import json
import re
import shlex
import signal
import sys
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from . import __version__, arena
from .backends import get_backend, list_backends
from .certs import verify_cert
from .engine import CYBERHUB_SKILLS, STAGE_BY_ID, TASK_ID
from .paths import HOME, WORKSPACES_ROOT
from .report import build_report
from .skillpack import EVIDENCE_LEVELS
from .term import Cell, Style, bar, display_width, table, wrap
from .workspace import PhysicalWorkspace

HISTORY_PATH = HOME / ".shell_history"
DECLARED = "declared, not checked"


def evidence_label(evidence: str) -> str:
    """The words that travel with a number of this evidence level."""
    return "surrogate (practice model, not physics)" if evidence == "surrogate" else str(evidence)


def _pairs(st: Style, pairs: Sequence[Tuple[str, Cell]], indent: int = 2) -> List[str]:
    """Label and value lines with the values aligned and wrapped under each other."""
    label_w = max(display_width(k) for k, _ in pairs)
    room = max(30, st.width - indent - label_w - 2)
    out: List[str] = []
    for key, value in pairs:
        text, names = (value, ()) if isinstance(value, str) else (str(value[0]), tuple(value[1:]))
        lines = wrap(text, room)
        out.append(" " * indent + st.dim(key.ljust(label_w)) + "  " + st.paint(lines[0], *names))
        out += [" " * (indent + label_w + 2) + st.paint(line, *names) for line in lines[1:]]
    return out


def _gate_cell(gate: str) -> Cell:
    return (gate, "green" if gate.startswith("PASS") else "yellow")


def _budget(state: Dict[str, Any]) -> Tuple[float, float]:
    return float(state.get("budget_used_usd", 0.0)), float(state.get("budget_limit_usd", 30.0))


def _budget_cell(state: Dict[str, Any]) -> Cell:
    used, limit = _budget(state)
    left = max(0.0, round(limit - used, 2))
    text = f"${used:.2f} of ${limit:.2f} practice budget used, ${left:.2f} left"
    return (text, "red") if left <= 0 else (text, "yellow") if used >= 0.9 * limit else text


def evidence_line(state: Dict[str, Any]) -> str:
    """One line that says what the body's latest numbers are evidence of."""
    rep = state.get("last_report")
    if not rep:
        return "No practice yet. Practice numbers are surrogate (practice model, not physics). Real-hardware results are the last step, and none exist yet."
    chain = rep.get("chain")
    if chain:
        last = chain["rounds"][-1]
        result = f"{last['chain_successes']}/{last['chain_runs']} full runs ({last['success_rate']}%)"
    else:
        result = f"{rep['initial_success_rate']}% -> {rep['final_success_rate']}%"
    return f"Last practice `{rep['skill_id']}`: {result}. Evidence {evidence_label(rep.get('evidence', 'surrogate'))}, seed {rep.get('seed', 'n/a')}."


def header_view(st: Style, state: Dict[str, Any]) -> List[str]:
    return [st.bold(f"CyberStudio {__version__}") + st.dim(f" {st.dot()} interactive session")] + _pairs(st, [
        ("Body", f"{state['name']} {st.dot()} Virtual {state.get('embodiment', '')}, in simulation"),
        ("Budget", _budget_cell(state)),
        ("Active skill", state.get("active_skill") or "none practiced yet"),
        ("Evidence", evidence_line(state)),
    ]) + [st.dim("  /help lists the commands. Plain text talks to the body. /quit leaves.")]


def status_view(st: Style, ws: PhysicalWorkspace, state: Dict[str, Any], selected: str, web_url: Optional[str] = None) -> List[str]:
    rep = state.get("last_report") or {}
    pairs: List[Tuple[str, Cell]] = [
        ("Body", f"{state['name']} {st.dot()} Virtual {state.get('embodiment', '')}, in simulation"),
        ("Budget", _budget_cell(state)),
        ("", "The budget is an illustrative compute budget, not a price."),
        ("Active skill", state.get("active_skill") or "none practiced yet"),
        ("Session skill", f"{selected} (what /practice and /plan use)"),
        ("Installed", ", ".join(state.get("installed_skills", [])) or "none"),
        ("Practice", f"{int(state.get('practice_runs', 0))} runs, {int(state.get('total_sim_trials', 0)):,} practice trials in total"),
        ("Evidence", evidence_line(state)),
    ]
    if rep:
        pairs.append(("Gate", _gate_cell(rep["cyberphysics_fast_gate"])))
        pairs.append(("Certificate", str(ws.skills_dir / rep["skill_id"] / "eval_cert.json")))
    for sid, ev in (state.get("physics_evals") or {}).items():
        what = f"checkpoint {ev['checkpoint']}" if ev.get("checkpoint") else "zero-residual reference run, not a trained policy"
        pairs.append(("Physics", f"`{sid}`: evidence {ev.get('evidence')}, {what}. Ingested from a log, not re-run here."))
    tickets = len(state.get("real_eval_tickets") or [])
    pairs += [
        ("Real hardware", f"The last step of the flow, with no result yet. {tickets} test package(s) exported as local files, nothing sent."),
        ("Pose", str(state.get("current_pose_name", "open"))),
        ("Workspace", str(ws.dir)),
        ("3D page", web_url or "not started from this session (/web)"),
    ]
    return _pairs(st, pairs)


def skills_view(st: Style, installed: Optional[Iterable[str]] = None, selected: Optional[str] = None) -> List[str]:
    """The hub as a table. With `installed`, a column says what this body has; `selected` marks the session skill."""
    have = None if installed is None else set(installed)
    mark = ">" if not st.unicode else "›"
    rows = []
    for sid, sk in CYBERHUB_SKILLS.items():
        row: List[Cell] = [(mark, "cyan") if sid == selected else ""] if selected else []
        row += [(sid, "bold") if sid == selected else sid, sk["kind"]]
        if have is not None:
            row.append("installed" if sid in have else ("-", "dim"))
        row += [", ".join(sk["evidence"]), (sk.get("training") or {}).get("task_id", "-")]
        rows.append(row)
    headers = ([""] if selected else []) + ["Skill", "Kind"] + (["Body"] if have is not None else []) + ["Evidence it can back", "Physics task"]
    return table(st, headers, rows)


def skill_view(st: Style, skill_id: str) -> List[str]:
    sk = CYBERHUB_SKILLS[skill_id]
    author = (sk.get("author") or {}).get("name") or "not stated"
    stages = ", ".join(f"{STAGE_BY_ID[s]['idx']:02d} {STAGE_BY_ID[s]['label']}" for s in sk["stages"])
    pairs: List[Tuple[str, Cell]] = [
        ("About", sk["description"]),
        ("Stages", stages or "none of the 12; this skill stands alone"),
    ]
    if sk["kind"] == "task":
        pairs.append(("Policies", ", ".join(sk["policies"]) + " (run back to back, no reset)"))
    for i, level in enumerate(sk["evidence"]):
        pairs.append(("Evidence" if i == 0 else "", f"{level}: {EVIDENCE_LEVELS[level]}"))
    ref = sk.get("reference")
    if ref:
        pairs.append(("Reference", f"covers stages {', '.join(ref.get('covers_stages', [])) or 'n/a'}. {ref.get('note', '')}".strip()))
    train = sk.get("training")
    pairs.append(("Physics", f"task {train['task_id']} on backend {train['backend']}. `cyberstudio plan {skill_id}` prints the commands."
                  if train else "No physics training task is attached to this skill yet."))
    for i, mode in enumerate(sk["failure_modes"]):
        pairs.append(("Watchlist" if i == 0 else "", mode))
    head = st.bold(skill_id) + f"  {sk['name']} {st.dot()} {sk['kind']} {st.dot()} version {sk['version']} {st.dot()} author {author}"
    return [head] + _pairs(st, pairs)


def backends_view(st: Style, backends: List[dict]) -> List[str]:
    lines: List[str] = []
    for b in backends:
        state = st.ok("available") if b["available"] else st.warn("not available here")
        lines.append(f"  {st.bold(b['name'].ljust(10))} evidence {b['evidence'].ljust(18)} {state}")
        lines += wrap(b["summary"], st.width, " " * 13)
        if b["reason"]:
            lines += [st.dim(line) for line in wrap(b["reason"], st.width, " " * 13)]
    return lines


def plan_view(st: Style, plan: Dict[str, Any]) -> List[str]:
    sync = plan["reference_in_sync"]
    pairs: List[Tuple[str, Cell]] = [
        ("Task", f"{plan['task_id']} (reference {plan['reference_file']})"),
        ("Requires", (plan["requires"], "yellow")),
        ("CyberMimic", plan["mimic_root"] or "not found (set CYBERSTUDIO_MIMIC_ROOT)"),
    ]
    if sync is not None:
        pairs.append(("Reference", "the hub reference matches the CyberMimic file" if sync else ("the hub reference differs from the CyberMimic file, re-export the package", "red")))
    lines = [st.bold(f"Physics training plan for `{plan['skill_id']}`") + st.dim("  nothing here is run on this machine")] + _pairs(st, pairs)
    for i, step in enumerate(plan["steps"], 1):
        lines += ["", f"  {i}. {step['what']}", "     " + st.accent(step["cmd"])]
    return lines


def report_view(st: Style, rep: Dict[str, Any]) -> List[str]:
    lines = []
    for i, line in enumerate(rep["text"].split("\n")):
        if i == 0:
            line = st.bold(line)
        elif line.startswith("Evidence:"):
            line = st.warn(line)
        elif line.startswith("Gate:"):
            line = st.paint(line, "green" if line.startswith("Gate: PASS") else "yellow")
        lines.append(line)
    return lines + [st.dim(f"[{a['kind']}] {a['path']}") for a in rep["attachments"]]


def verify_view(st: Style, out: Dict[str, Any], cert_path: str = "") -> List[str]:
    verdict = st.ok("ok   ") if out["ok"] else st.bad("FAIL ")
    if "skill_id" not in out:
        return [verdict + out.get("reason", "The certificate could not be checked.")]
    agent = out.get("agent") or {}
    author = (out.get("skill_author") or {}).get("name") if isinstance(out.get("skill_author"), dict) else out.get("skill_author")
    same = out["expected_result_sha256"] == out["got_result_sha256"]
    pairs: List[Tuple[str, Cell]] = [
        ("Skill", f"{out['skill_id']} {st.dot()} seed {out['seed']}"),
        ("Re-run", f"{out['final_success_rate_pct']}% final success. Evidence {evidence_label(out['evidence'])}."),
        ("Result hash", f"{str(out['got_result_sha256'])[:16]} " + ("matches the certificate" if same else f"differs from the certificate ({str(out['expected_result_sha256'])[:16]})")),
        ("Code and hub", "same as the certificate" if out["same_code_and_hub"] else ("differ from the ones the certificate was made with", "yellow")),
        ("Skill author", f"{author or 'not stated'} ({'compared with the skill package' if out['skill_author_checked'] else 'not checked'})"),
        ("Directed by", f"{agent.get('model') or 'model not declared'} via {agent.get('client') or agent.get('via') or 'unknown'} ({DECLARED})"),
    ]
    if out.get("reason"):
        pairs.append(("Reason", (out["reason"], "green" if out["ok"] else "red")))
    if cert_path:
        pairs.append(("Certificate", cert_path))
    head = "The practice reproduces from its certificate." if out["ok"] else "The certificate does not hold."
    return [verdict + st.bold(head)] + _pairs(st, pairs)


def arena_rules_view(st: Style, season: Dict[str, Any], units: List[dict]) -> List[str]:
    lines = [st.bold(season["title"]) + f"  [{season['status']}]", "", st.bold("Units")]
    lines += table(st, ["Unit", "Kind", "Trials", "Starts from"],
                   [[(u["id"], "cyan"), u["kind"], str(u["trials"]), u["starts_from"]] for u in units], right=(2,))
    lines += ["", st.bold("Rules")]
    for i, rule in enumerate(arena.RULES, 1):
        body = wrap(rule["text"], st.width - 5)
        lines += [f"  {i}. {body[0]}"] + ["     " + line for line in body[1:]]
    lines += ["", st.bold("Known limits")]
    for limit in arena.LIMITS:
        body = wrap(limit["text"], st.width - 4)
        lines += [f"  - {body[0]}"] + ["    " + line for line in body[1:]]
    return lines


def arena_board_view(st: Style, b: Dict[str, Any]) -> List[str]:
    season = b["season"]
    lines = [st.bold(season["title"]) + f"  [{season['status']}]  " + st.dim(f"environment {b['env_sha256'][:16]}")]
    for evidence in arena.BOARDS:
        lines += ["", st.bold(f"Evidence: {evidence}") + st.dim(f"  {b['evidence_levels'][evidence]}")]
        if not any(b["boards"][evidence].values()):
            lines.append("  no entries")
            continue
        for uid, rows in b["boards"][evidence].items():
            if not rows:
                continue
            lines += ["", "  " + st.accent(uid)]
            cells = []
            for r in rows:
                notes = ", ".join(x for x in ("baseline" if r["baseline"] else "",
                                              "tied with the leader" if r["rank"] > 1 and r["tied_with_leader"] else "") if x)
                cells.append([str(r["rank"]), f"{r['success_rate_pct']:.1f}%", f"±{r['noise_pp']}", f"{r['successes']}/{r['trials']}",
                              r["entry_id"], r["author"], r["agent"]["model"] or ("not declared", "dim"), (notes, "dim")])
            lines += table(st, ["#", "Success", "Noise", "Runs", "Entry", "Author", "Model", ""], cells, right=(0, 1, 2, 3), indent=4)
    if b["rejected"]:
        lines += ["", st.warn(f"{len(b['rejected'])} entry file(s) refused:")]
        lines += [f"  {rej['file']}: {rej['reason']}" for rej in b["rejected"]]
    lines.append("")
    lines += [st.dim(line) for line in wrap(f"Scores are recomputed by the environment. Author and model are {DECLARED}.", st.width)]
    lines += [st.warn(line) for line in wrap(arena.LIMITS[0]["text"], st.width)]
    return lines


def placement_view(st: Style, out: Dict[str, Any]) -> List[str]:
    score, agent = out["score"], out.get("agent") or {}
    tied = ", tied with the leader" if out["tied_with_leader"] and out["rank"] > 1 else ""
    return [st.bold(f"Entered `{out['unit']}` as entry {out['entry_id']}")] + _pairs(st, [
        ("Score", f"{score['success_rate_pct']}% ±{score['noise_pp']} pp over {score['trials']} trials, recomputed by the environment"),
        ("Place", f"{out['rank']} of {out['of']}{tied}"),
        ("Evidence", evidence_label(out["evidence"])),
        ("Author", f"{out['author']} ({DECLARED})"),
        ("Model", f"{agent.get('model') or 'not declared'} ({DECLARED})"),
        ("File", out["file"]),
        ("Note", (out["note"], "yellow")),
    ])


def practice_view(st: Style, rep: Dict[str, Any], cert_path: Optional[Path] = None, state: Optional[Dict[str, Any]] = None,
                  elapsed: Optional[float] = None) -> List[str]:
    """Round table, per-stage bars and the closing lines of one practice, from its summary (`state['last_report']`)."""
    evidence = rep.get("evidence", "surrogate")
    facts = [f"{rep['total_sim_trials']:,} practice trials", f"seed {rep.get('seed', 'n/a')}", f"est. compute ${rep['estimated_cost_usd']:.2f}"]
    if elapsed is not None:
        facts.append(f"{elapsed:.2f} s")
    lines = [
        st.bold(f"{rep['skill_name']} (`{rep['skill_id']}`)"),
        "  " + st.warn(f"Evidence {evidence_label(evidence)}") + st.dim(f" {st.dot()} " + f" {st.dot()} ".join(facts)), "",
    ]
    chain = rep.get("chain")
    if chain:
        rounds = chain["rounds"]
        rows: List[List[Cell]] = []
        for r in rounds:
            top = max(r["breaks"].items(), key=lambda kv: kv[1]) if r["breaks"] else None
            where = f"{STAGE_BY_ID[top[0]]['idx']:02d} {STAGE_BY_ID[top[0]]['label']} ({top[1]})" if top else "no break seen"
            rows.append([f"R{r['round_idx']}", r["label"], f"{r['chain_successes']}/{r['chain_runs']}", f"{r['success_rate']:.1f}%",
                         bar(st, r["success_rate"] / 100.0), where])
        rs = chain["randomized_start"]
        rows.append(["", f"Randomized start, after R{len(rounds)}", f"{rs['successes']}/{rs['runs']}", f"{rs['success_rate']:.1f}%",
                     bar(st, rs["success_rate"] / 100.0), ""])
        lines += table(st, ["Round", "Setup", "Full runs", "Success", "", "Breaks most at stage"], rows, right=(2, 3))
        delta, noise = chain.get("more_training_delta_pp"), chain.get("eval_noise_pp")
        if delta is not None and noise is not None and abs(delta) <= noise:
            lines += wrap(f"R{len(rounds) - 1} to R{len(rounds)} differ by {delta:+} pp, inside the ±{noise} pp sampling noise of "
                          f"{chain['runs_per_eval']} runs. More training made no difference that can be told apart.", st.width, "  ")
        first, last = rounds[0], rounds[-1]
        lines += ["", "  " + st.bold(f"Runs that got through each stage, out of {last['chain_runs']}, no reset")]
        stage_rows = [
            [f"{i + 1:02d} {label}", bar(st, first["stage_done"][i] / first["chain_runs"]), str(first["stage_done"][i]),
             bar(st, last["stage_done"][i] / last["chain_runs"]), str(last["stage_done"][i])]
            for i, label in enumerate(chain["stage_labels"])
        ]
        lines += table(st, ["Stage", f"R{first['round_idx']} {first['label']}", "", f"R{last['round_idx']} {last['label']}", ""], stage_rows, right=(2, 4))
        closing: List[Tuple[str, Cell]] = [
            ("Gate", _gate_cell(rep["cyberphysics_fast_gate"])),
            ("Where it broke", rep["dominant_failure"]),
            ("Still open", chain["residual_failure"]),
            ("Kept", ", ".join(chain["saved_methods"])),
        ]
    else:
        rows = [[f"R{h['round_idx']}", str(h["sim_trials"]), f"{h['success_rate']:.1f}%", bar(st, h["success_rate"] / 100.0), h["dominant_failure"]]
                for h in rep["history"]]
        lines += table(st, ["Round", "Trials", "Success", "", "Top failure"], rows, right=(1, 2))
        closing = [
            ("Gate", _gate_cell(rep["cyberphysics_fast_gate"])),
            ("Success", f"{rep['initial_success_rate']}% -> {rep['final_success_rate']}% ({rep['improvement_pp']:+} pp), from the states the previous policy leaves behind"),
            ("Top failure", rep["dominant_failure"]),
            ("Note", f"One policy passing does not mean the chain passes. Practice `{TASK_ID}` to test the hand-offs."),
        ]
    closing.append(("Help asked", rep["recommended_human_demo"]))
    if cert_path is not None:
        closing.append(("Certificate", f"{cert_path} ({rep['cert_sha256']})"))
    if state is not None:
        closing.append(("Budget", _budget_cell(state)))
    return lines + [""] + _pairs(st, closing)


def chat_view(st: Style, reply: str) -> List[str]:
    """A chat reply with its light markdown turned into terminal styles."""
    text = re.sub(r"\*\*(.+?)\*\*", lambda m: st.bold(m.group(1)), reply)
    if st.color:
        text = re.sub(r"`([^`\n]+)`", lambda m: st.accent(m.group(1)), text)
    return ["  " + line for line in text.split("\n")]


# ---------------------------------------------------------------------------
# The session
# ---------------------------------------------------------------------------
COMMANDS = (
    ("help", "", "Show this list"),
    ("status", "", "Body, budget, active skill and the last practice"),
    ("skills", "", "Skills in the hub and what this body has installed"),
    ("skill", "<id>", "Show a skill and select it for /practice and /plan"),
    ("practice", "[skill] [options]", "Practice on the practice model. Spends practice budget"),
    ("report", "", "The latest practice report"),
    ("verify", "[eval_cert.json]", "Re-run a practice from its certificate and compare"),
    ("plan", "[skill]", "Physics training commands for CyberMimic. Not run here"),
    ("arena", "[rules|board [unit]|submit <unit>]", "Stage-level arena. Season 0 carries no ranking weight"),
    ("backends", "", "Practice backends on this machine"),
    ("body", "[name]", "List the bodies or switch. A new name creates the body"),
    ("web", "[open|stop]", "Start or find the 3D workspace page"),
    ("doctor", "", "Check this machine. Read-only"),
    ("clear", "", "Clear the screen"),
    ("quit", "", "Leave the session"),
)
ALIASES = {"?": "help", "h": "help", "exit": "quit", "q": "quit"}
PRACTICE_FLAGS = ("--rounds", "--trials", "--seed", "--glove-demo", "--agent-model", "--backend")


class CommandError(ValueError):
    """A slash command that cannot run as typed. The message is shown to the user."""


class _Args(argparse.ArgumentParser):
    """argparse for slash commands: a bad argument is a message, not the end of the session."""

    def __init__(self, usage: str) -> None:
        super().__init__(prog=usage.split()[0], usage=usage, add_help=False)

    def error(self, message: str) -> None:
        raise CommandError(f"{message[0].upper()}{message[1:]}. Usage: {self.usage}")


def parse_line(line: str) -> Tuple[str, str, List[str]]:
    """('empty', '', []), ('command', name, arguments) for a slash command, or ('chat', text, []) for anything else."""
    text = line.strip()
    if not text:
        return "empty", "", []
    if not text.startswith("/"):
        return "chat", text, []
    try:
        parts = shlex.split(text[1:])
    except ValueError as exc:
        raise CommandError(f"Cannot read that command: {exc}.") from exc
    if not parts:
        return "command", "help", []
    name = parts[0].lower()
    return "command", ALIASES.get(name, name), parts[1:]


def _is_tty(stream) -> bool:
    try:
        return bool(stream.isatty())
    except (AttributeError, ValueError):
        return False


class Session:
    """One interactive session. With a terminal on both ends it prompts with line editing, completion and history.
    Otherwise it reads commands line by line from `stdin`, echoes each one and prints plain text."""

    def __init__(self, body: str = "Adam", port: int = 8791, agent_model: str = "", no_color: bool = False,
                 stdin=None, stdout=None, style: Optional[Style] = None) -> None:
        self.stdin = sys.stdin if stdin is None else stdin
        self.out = sys.stdout if stdout is None else stdout
        self.interactive = stdin is None and stdout is None and _is_tty(self.stdin) and _is_tty(self.out)
        self.st = style or Style.detect(self.out, no_color=no_color)
        self.port = int(port)
        self.agent_model = agent_model
        self.errors = 0
        self._readline = None
        self._libedit = False
        self._matches: List[str] = []
        self._web_proc = None
        self._web_url: Optional[str] = None
        self.ws = PhysicalWorkspace(body)
        self.ws.ensure_initialized()
        self.skill = self.ws.load_state().get("active_skill") or TASK_ID
        self._handlers = {name: getattr(self, "_cmd_" + name) for name, _, _ in COMMANDS}

    # -- input and output ---------------------------------------------------
    def say(self, *lines: str) -> None:
        self.out.write("".join(line + "\n" for line in lines))
        self.out.flush()

    def fail(self, message: str) -> None:
        self.errors += 1
        self.say(self.st.bad("error: ") + message)

    def prompt(self) -> str:
        name, arrow = self.ws.load_state()["name"], "›" if self.st.unicode else ">"
        # libedit writes the escape codes of a prompt ahead of its text, so a prompt it draws stays plain.
        if not self.st.color or self._libedit:
            return f"{name} {self.skill} {arrow} "
        # GNU readline counts every byte of the prompt as a column unless the codes are bracketed like this.
        code = (lambda c: f"\001\033[{c}m\002") if self._readline else (lambda c: f"\033[{c}m")
        return f"{code('1;32')}{name}{code('0')} {code('2')}{self.skill}{code('0')} {code('36')}{arrow}{code('0')} "

    def _read(self) -> Optional[str]:
        if self.interactive:
            try:
                return input(self.prompt())
            except EOFError:
                self.say("")
                return None
            except KeyboardInterrupt:
                self.say("")
                return ""
        line = self.stdin.readline()
        if not line:
            return None
        self.say(self.prompt() + line.rstrip("\r\n"))
        return line

    def _setup_readline(self) -> None:
        if not self.interactive:
            return
        try:
            import readline
        except ImportError:
            return
        self._readline = readline
        self._libedit = getattr(readline, "backend", "") == "editline" or "libedit" in (readline.__doc__ or "")
        readline.set_completer(self._complete)
        readline.set_completer_delims(" \t\n")
        readline.parse_and_bind("bind ^I rl_complete" if self._libedit else "tab: complete")
        try:
            # libedit and GNU readline store history differently. A file the other one wrote is left unread.
            with open(HISTORY_PATH, encoding="utf-8", errors="replace") as fh:
                if fh.readline().startswith("_HiStOrY_V2_") == self._libedit:
                    readline.read_history_file(str(HISTORY_PATH))
        except (OSError, ValueError):
            pass
        readline.set_history_length(1000)

    def _save_history(self) -> None:
        if self._readline is None:
            return
        try:
            self._readline.write_history_file(str(HISTORY_PATH))
        except (OSError, ValueError):
            pass

    # -- completion ---------------------------------------------------------
    def completions(self, buffer: str, text: str) -> List[str]:
        """Candidates for the word `text` that ends the line `buffer`."""
        words = buffer.split()
        if not words or buffer[-1:].isspace():
            words.append("")
        if len(words) == 1:
            pool = ["/" + name for name, _, _ in COMMANDS] if text.startswith("/") else []
        else:
            pool = self._argument_pool(ALIASES.get(words[0][1:].lower(), words[0][1:].lower()), words[1:-1], text)
        return [c + " " for c in pool if c.startswith(text)]

    def _argument_pool(self, command: str, given: List[str], text: str) -> List[str]:
        skills = list(CYBERHUB_SKILLS)
        if command == "practice":
            return list(PRACTICE_FLAGS) if text.startswith("-") else skills
        if command == "skill":
            return skills if not given else []
        if command == "plan":
            return [s for s in skills if CYBERHUB_SKILLS[s].get("training")] if not given else []
        if command == "arena":
            if not given:
                return ["rules", "board", "submit"]
            if given[0] == "submit" and text.startswith("-"):
                return ["--author", "--agent-model"]
            return self._units() if given[0] in ("board", "submit") and len(given) == 1 else []
        if command == "body":
            return self._bodies() if not given else []
        if command == "web":
            return ["open", "stop"] if not given else []
        return []

    def _complete(self, text: str, index: int) -> Optional[str]:
        if index == 0:
            rl = self._readline
            try:
                self._matches = self.completions(rl.get_line_buffer()[:rl.get_endidx()], text)
            except Exception:   # a completion must never break the prompt
                self._matches = []
        return self._matches[index] if index < len(self._matches) else None

    @staticmethod
    def _units() -> List[str]:
        return list(arena.load_season()["open_units"])

    @staticmethod
    def _bodies() -> List[str]:
        if not WORKSPACES_ROOT.is_dir():
            return []
        return sorted(p.name for p in WORKSPACES_ROOT.iterdir() if p.is_dir() and (p / "state.json").exists())

    # -- the loop -----------------------------------------------------------
    def run(self) -> int:
        """Returns 0, or 1 when commands came from a pipe and at least one of them failed."""
        self._setup_readline()
        self.say(*self.header(), "")
        # A closed terminal or a `kill` ends the session like /quit does, so the history is kept and the page stops.
        previous = {}
        for name in ("SIGHUP", "SIGTERM"):
            try:
                previous[getattr(signal, name)] = signal.signal(getattr(signal, name), self._on_signal)
            except (AttributeError, ValueError, OSError):
                pass
        try:
            while True:
                line = self._read()
                if line is None or not self.handle(line):
                    break
        finally:
            for signum, handler in previous.items():
                signal.signal(signum, handler)
            self._save_history()
            self._stop_web()
        return 0 if self.interactive or not self.errors else 1

    @staticmethod
    def _on_signal(signum, frame) -> None:
        raise SystemExit(128 + signum)

    def header(self) -> List[str]:
        return header_view(self.st, self.ws.load_state())

    def handle(self, line: str) -> bool:
        """Run one line. False ends the session."""
        try:
            kind, name, argv = parse_line(line)
            if kind == "empty":
                return True
            if kind == "chat":
                self._chat(name)
            else:
                fn = self._handlers.get(name)
                if fn is None:
                    close = difflib.get_close_matches(name, list(self._handlers), n=1)
                    raise CommandError(f"Unknown command /{name}." + (f" Did you mean /{close[0]}?" if close else "") + " /help lists the commands.")
                if fn(argv) is False:
                    return False
        except KeyboardInterrupt:
            self.say("", self.st.warn("Interrupted."))
        except BrokenPipeError:      # nobody is reading any more; reporting it would fail the same way
            raise
        except (ValueError, RuntimeError, KeyError, OSError) as exc:
            self.fail(str(exc.args[0]) if isinstance(exc, KeyError) and exc.args else str(exc))
        self.say("")
        return True

    def _agent(self, model: Optional[str] = None) -> Dict[str, Any]:
        return {"via": "cli", "client": "cyberstudio-cli", "client_version": __version__, "model": model or self.agent_model}

    def _skill_arg(self, skill_id: Optional[str]) -> str:
        skill_id = skill_id or self.skill
        if skill_id not in CYBERHUB_SKILLS:
            raise CommandError(f"Unknown skill '{skill_id}'. Available: {', '.join(CYBERHUB_SKILLS)}.")
        return skill_id

    # -- commands -----------------------------------------------------------
    def _cmd_help(self, argv: List[str]) -> None:
        st = self.st
        lines = table(st, [], [[st.accent(f"/{name}") + (f" {usage}" if usage else ""), text] for name, usage, text in COMMANDS])
        if max(display_width(line) for line in lines) > st.width:
            lines = []
            for name, usage, text in COMMANDS:
                lines += ["  " + st.accent(f"/{name}") + (f" {usage}" if usage else ""), "      " + st.dim(text)]
        self.say(*lines, "", "  /practice options: --rounds N, --trials N, --seed N (repeats a run exactly), --glove-demo, --agent-model NAME", "")
        self.say(*wrap("Plain text talks to the body. It is the chat the web workspace uses, so asking it to practice "
                       "spends practice budget too.", st.width, "  "))
        self.say(*wrap("Practice numbers are surrogate: they come from the practice model, not from physics. "
                       "Real-hardware results are the last step, and none exist yet.", st.width, "  "))
        self.say("  Tab completes commands and skill ids. `cyberstudio --help` lists the one-shot commands.")

    def _cmd_status(self, argv: List[str]) -> None:
        if self._web_proc is not None and self._web_proc.poll() is not None:
            self._web_proc = self._web_url = None
        self.say(*status_view(self.st, self.ws, self.ws.load_state(), self.skill, self._web_url))

    def _cmd_skills(self, argv: List[str]) -> None:
        self.say(*skills_view(self.st, installed=self.ws.load_state().get("installed_skills", []), selected=self.skill))

    def _cmd_skill(self, argv: List[str]) -> None:
        self.skill = self._skill_arg(argv[0] if argv else None)
        self.say(*skill_view(self.st, self.skill))
        if argv:
            self.say("", self.st.dim(f"  /practice and /plan now use `{self.skill}`. Nothing was changed on the body."))

    def _cmd_practice(self, argv: List[str]) -> None:
        p = _Args("/practice [skill] [--rounds N] [--trials N] [--seed N] [--glove-demo] [--agent-model NAME]")
        p.add_argument("skill", nargs="?")
        p.add_argument("--rounds", type=int)
        p.add_argument("--trials", type=int)
        p.add_argument("--seed", type=int)
        p.add_argument("--glove-demo", action="store_true")
        p.add_argument("--agent-model", default=None)
        p.add_argument("--backend", default="surrogate")
        ns = p.parse_args(argv)
        skill = self._skill_arg(ns.skill)
        # Same choices as `cyberstudio practice`; rounds and trials fall back to the defaults of the practice itself.
        options: Dict[str, Any] = {"human_demo_boost": 0.6 if ns.glove_demo else 0.0, "seed": ns.seed, "backend": ns.backend,
                                   "agent": self._agent(ns.agent_model)}
        if ns.rounds is not None:
            options["rounds"] = ns.rounds
        if ns.trials is not None:
            options["trials_per_round"] = ns.trials
        self.say(self.st.dim(f"Practicing `{skill}` on the practice model. The table follows when the run is done."))
        started = time.monotonic()
        summary = self.ws.practice(skill_id=skill, **options)
        self.skill = summary["skill_id"]
        self._show_practice(summary, time.monotonic() - started)

    def _show_practice(self, summary: Dict[str, Any], elapsed: Optional[float] = None) -> None:
        cert = self.ws.skills_dir / summary["skill_id"] / "eval_cert.json"
        self.say("", *practice_view(self.st, summary, cert_path=cert, state=self.ws.load_state(), elapsed=elapsed))

    def _cmd_report(self, argv: List[str]) -> None:
        self.say(*report_view(self.st, build_report(self.ws)))

    def _cmd_verify(self, argv: List[str]) -> None:
        path = Path(argv[0]).expanduser() if argv else self.ws.skills_dir / self.skill / "eval_cert.json"
        if not path.exists():
            raise CommandError(f"No certificate at {path}." + ("" if argv else f" Practice `{self.skill}` first, or give a path."))
        out = verify_cert(json.loads(path.read_text(encoding="utf-8")))
        self.errors += 0 if out["ok"] else 1
        self.say(*verify_view(self.st, out, str(path)))

    def _cmd_plan(self, argv: List[str]) -> None:
        self.say(*plan_view(self.st, get_backend("mimic").plan(self._skill_arg(argv[0] if argv else None))))

    def _cmd_arena(self, argv: List[str]) -> None:
        action, rest = (argv[0].lower(), argv[1:]) if argv else ("board", [])
        if action == "rules":
            self.say(*arena_rules_view(self.st, arena.load_season(), arena.units()))
        elif action == "board":
            self.say(*arena_board_view(self.st, arena.board(unit=rest[0] if rest else None)))
        elif action == "submit":
            p = _Args("/arena submit <unit> [--author NAME] [--agent-model MODEL]")
            p.add_argument("unit")
            p.add_argument("--author", default="")
            p.add_argument("--agent-model", default=None)
            ns = p.parse_args(rest)
            out = arena.submit_from_body(self.ws, ns.unit, author=ns.author, agent=self._agent(ns.agent_model))
            self.say(*placement_view(self.st, out))
        else:
            raise CommandError("Usage: /arena [rules | board [unit] | submit <unit> [--author NAME]]")

    def _cmd_backends(self, argv: List[str]) -> None:
        self.say(*backends_view(self.st, list_backends()))

    def _cmd_body(self, argv: List[str]) -> None:
        if not argv:
            rows = []
            for slug in self._bodies():
                state = PhysicalWorkspace(slug).load_state()
                used, limit = _budget(state)
                rows.append([(state["name"], "bold") if slug == self.ws.slug else state["name"], state.get("active_skill") or "-",
                             str(int(state.get("practice_runs", 0))), f"${used:.2f} of ${limit:.2f}"])
            self.say(*table(self.st, ["Body", "Active skill", "Practice runs", "Budget used"], rows, right=(2,)))
            self.say("", self.st.dim("  /body <name> switches. A new name creates that body."))
            return
        ws = PhysicalWorkspace(" ".join(argv))
        existed = ws.state_path.exists()
        state = ws.ensure_initialized()
        self.ws, self.skill = ws, state.get("active_skill") or TASK_ID
        self.say(f"{'Switched to' if existed else 'Created'} body '{state['name']}' in {ws.dir}", "", *self.header())

    def _cmd_web(self, argv: List[str]) -> None:
        action = argv[0].lower() if argv else ""
        if action == "stop":
            self.say("Stopped the 3D workspace page." if self._stop_web() else "This session has not started a 3D workspace page.")
            return
        if action not in ("", "open"):
            raise CommandError("Usage: /web [open | stop]")
        if self._web_proc is not None and self._web_proc.poll() is not None:
            self._web_proc = self._web_url = None
        note = "started by this session, stops when it ends"
        if self._web_proc is None:
            from .server import ensure_workspace
            # Ctrl-C at the prompt goes to every process on the terminal. A child started while SIGINT is ignored
            # keeps ignoring it, so the page survives a cancelled line.
            previous = signal.signal(signal.SIGINT, signal.SIG_IGN)
            try:
                res = ensure_workspace(self.port)
            finally:
                signal.signal(signal.SIGINT, previous)
            self._web_url = res["url"]
            if res["process"] is not None:
                self._web_proc = res["process"]
            else:
                note = "already running for these bodies"
        self.say(*_pairs(self.st, [("3D workspace", f"{self._web_url}/workspace  ({note})"), ("Pipeline", f"{self._web_url}/  (the five screens, from recording to memory)"),
                                     ("Arena page", f"{self._web_url}/arena"),
                                     ("Physics lab", f"{self._web_url}/physics  (recorded physics simulation, scripted)")]))
        if action == "open":
            import webbrowser
            webbrowser.open(self._web_url + "/workspace")

    def _stop_web(self) -> bool:
        proc, self._web_proc, self._web_url = self._web_proc, None, None
        if proc is None or proc.poll() is not None:
            return False
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        return True

    def _cmd_doctor(self, argv: List[str]) -> None:
        from .doctor import doctor_view, run_checks
        self.say(*doctor_view(self.st, run_checks(self.port)))

    def _cmd_clear(self, argv: List[str]) -> None:
        if self.st.tty:
            self.out.write("\033[2J\033[3J\033[H")
        self.say(*self.header())

    def _cmd_quit(self, argv: List[str]) -> bool:
        return False

    def _chat(self, message: str) -> None:
        from .server import route_natural_chat
        out = route_natural_chat(self.ws, message)
        self.say(*chat_view(self.st, out["reply"]))
        action = out.get("action") or {}
        if action.get("type") == "practice" and action.get("report"):
            self.skill = action["report"]["skill_id"]
            self._show_practice(action["report"])
