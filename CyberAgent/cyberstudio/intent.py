"""
What a message asks for, read with a short fixed vocabulary.

On a physics challenge the chat can do seven things and no others: reproduce a result, explain it, improve it
inside a budget, compare two versions, keep the better one, undo the last kept version, and stop a running task.
A button of the page names its intent itself and goes through the same reader, so a button and a typed sentence
end in the same place.

The reader is deliberately small. It does three things before any word is matched:

  it refuses a message that is not in English, because a word it cannot read must not start a task;
  it takes out what the message says not to do ("don't submit to the real robot"), so a negated request starts
  nothing;
  it looks for a task the message names that this copy does not have ("learn pen spinning"), so an unknown task is
  refused and never replaced by the default one.

Standard library only. Nothing here runs anything.
"""

import re
from typing import Any, Dict, List, Optional, Tuple

INTENTS = ("reproduce", "explain", "improve", "compare", "keep", "undo", "stop")
WHAT = {
    "reproduce": "Reproduce: score the kept version again under the same conditions",
    "explain": "Explain: which check fails first, where in the run, and what is only a guess",
    "improve": "Improve: search for a better policy inside a budget you give",
    "compare": "Compare: the version you had and the best one found, under the same conditions",
    "keep": "Keep: keep the better version the last task found; the one before is not deleted",
    "undo": "Undo: go back to the version that was kept before",
    "stop": "Stop: stop the task that is running; what it finished is kept",
}
# Checked in this order: a message that says both "stop" and "improve" stops.
_WORDS = (
    ("stop", ("stop", "cancel", "halt", "abort")),
    ("undo", ("undo", "go back", "revert", "roll back", "take it back", "previous version")),
    ("keep", ("keep it", "keep this", "keep that", "keep the new", "keep the version", "keep the better", "keep the best", "keep the one")),
    ("compare", ("compare", "versus", "vs", "side by side", "difference between", "before and after")),
    ("explain", ("why", "explain", "what happened", "what went wrong")),
    ("improve", ("improve", "do better", "make it better", "optimi", "let my agent try", "let the agent try", "find a better", "search for a better")),
    ("reproduce", ("reproduce", "replay", "rerun", "re-run", "run it again", "run again", "play it again", "repeat")),
)
_NOT = re.compile(r"\b(?:don't|dont|do not|never|no need to|not to|won't|will not|shouldn't|should not|must not|mustn't|without)\b")
_CLAUSE = re.compile(r"[.;!?\n,]|\bbut\b|\band then\b|\bthen\b|\bhowever\b")
_BUDGET = re.compile(r"(\d{2,6})\s*(?:simulations?|rollouts?|sims?)\b|\bbudget(?: of)?\s*(\d{2,6})\b")
_CANDIDATES = re.compile(r"(\d{1,4})\s*candidates?\b")
_CIRCLE = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*mm\b")
# Verbs that ask for training. What follows them has to be a task this copy has.
_TRAIN = re.compile(r"\b(?:practice|practise|train|learn|teach(?: (?:it|me|the hands?))?|master)\b(?: (?:how )?to)?")
# Words after such a verb that name no task: they say how, when or how much.
_FILLER = frozenset("""a an the to of on in for with and or it this that these those them my your our me you please now again more once one two both
all whole full every each some any how what when until till up down over out off at by from as is are be do can could would should will just only also too
overnight tonight tomorrow today morning night deep deeper deeply hard harder long longer fast faster well better best first next last new same other another
round rounds trial trials time times run runs step steps hour hours minute minutes policy policies skill skills task tasks chain stage stages hand hands
but then however so because simulation simulated sim practice training demo demos demonstration demonstrations recovery cyberglove glove gloves human body adam start starts started""".split())
_DEMO = re.compile(r"\b(?:cyberglove|gloves?|demos?|demonstrations?)\b")


def english(text: str) -> bool:
    """False when the message holds a letter outside the Latin alphabet. Accents are fine."""
    return not any(ch.isalpha() and ord(ch) > 0x024F for ch in text)


def without_negated(low: str) -> Tuple[str, List[str]]:
    """The message without what it says not to do, and those parts. A negation reaches to the end of its clause."""
    kept, negated, at = [], [], 0
    for cut in list(_CLAUSE.finditer(low)) + [None]:
        end = cut.start() if cut else len(low)
        clause = low[at:end]
        no = _NOT.search(clause)
        if no:
            kept.append(clause[:no.start()])
            rest = clause[no.end():].strip()
            if rest:
                negated.append(rest)
        else:
            kept.append(clause)
        kept.append(low[end:cut.end()] if cut else "")
        at = cut.end() if cut else end
    return re.sub(r"[ \t]+", " ", "".join(kept)).strip(), negated


def _has(low: str, word: str) -> bool:
    return re.search(r"(?<![a-z])" + re.escape(word) + (r"(?![a-z])" if len(word) <= 4 else ""), low) is not None


def which(low: str) -> Optional[str]:
    """The one of the seven intents a message words, or None."""
    return next((name for name, words in _WORDS if any(_has(low, w) for w in words)), None)


def _number(found: Optional[re.Match]) -> Optional[int]:
    return int(next(g for g in found.groups() if g)) if found else None


def constraints(low: str, grant: Any = None) -> Dict[str, Any]:
    """The limits a message or a button sets: how many simulations, how many candidates, how large the circle.
    A value a button sends wins over one in the text. Nothing is assumed for a limit that was not given."""
    grant = grant if isinstance(grant, dict) else {}
    circle = _CIRCLE.search(low)
    out = {"rollouts": _number(_BUDGET.search(low)), "candidates": _number(_CANDIDATES.search(low)), "circle_mm": float(circle.group(1)) if circle else None}
    for key in out:
        if grant.get(key) not in (None, ""):
            out[key] = grant[key]
    return out


def unknown_task(low: str, known: Tuple[str, ...]) -> Optional[str]:
    """What a message asks to train, when that is no task of this copy: the words after "practice", "train" or
    "learn" that name neither a known task nor a way of training. None when the message names a known task, or
    asks for no training."""
    verb = _TRAIN.search(low)
    if not verb or any(k in low for k in known):
        return None
    words = [w for w in re.findall(r"[a-z][a-z'-]*", low[verb.end():]) if w not in _FILLER]
    return " ".join(words[:6]) or None


def parse(message: str, preset: Any = None, grant: Any = None) -> Dict[str, Any]:
    """Read one message. `preset` is the intent a button named; `grant` the limits it carries."""
    text = str(message or "").strip()
    low = text.lower().replace("\u2019", "'")
    kept, negated = without_negated(low)
    named = preset if preset in INTENTS else None
    return {
        "english": english(text), "text": kept, "negated": negated, "intent": named or which(kept), "preset": bool(named),
        "constraints": constraints(kept, grant), "mentions_demo": bool(_DEMO.search(kept)),
    }
