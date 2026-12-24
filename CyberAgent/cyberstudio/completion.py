"""cyberstudio completion: bash and zsh completion scripts, written from the argument parser so they follow it."""

import argparse
from typing import Dict, List

SHELLS = ("zsh", "bash")
FILE_FLAGS = ("--log", "--physics-log")

_BASH = r'''# bash completion for cyberstudio. Load it with:
#   eval "$(cyberstudio completion bash)"
_cyberstudio() {
    local cur prev word cmd="" sub="" skip=0 i opts="" choices=""
    COMPREPLY=()
    cur="${COMP_WORDS[COMP_CWORD]}"
    prev="${COMP_WORDS[COMP_CWORD-1]}"
    for ((i = 1; i < COMP_CWORD; i++)); do
        word="${COMP_WORDS[i]}"
        if ((skip)); then skip=0; continue; fi
        case "$word" in
            @VALUE_FLAGS@) skip=1 ;;
            -*) ;;
            *) if [[ -z "$cmd" ]]; then cmd="$word"; elif [[ -z "$sub" ]]; then sub="$word"; fi ;;
        esac
    done
    case "$prev" in
@BASH_VALUES@
        @FILE_FLAGS@) compopt -o filenames 2>/dev/null; COMPREPLY=($(compgen -f -- "$cur")); return ;;
        @VALUE_FLAGS@) return ;;
    esac
    if [[ -z "$cmd" ]]; then
        COMPREPLY=($(compgen -W "@COMMANDS@ --help --version --no-color" -- "$cur"))
        return
    fi
    case "$cmd" in
@BASH_COMMANDS@
    esac
    if [[ "$cur" == -* ]]; then
        COMPREPLY=($(compgen -W "$opts --no-color --help" -- "$cur"))
        return
    fi
    if [[ -z "$sub" ]]; then
        case "$cmd" in
            plan) choices="@PLAN_SKILLS@" ;;
            verify) compopt -o filenames 2>/dev/null; COMPREPLY=($(compgen -f -- "$cur")); return ;;
        esac
        COMPREPLY=($(compgen -W "$choices" -- "$cur"))
        return
    fi
    case "$cmd:$sub" in
        skill:info) COMPREPLY=($(compgen -W "@SKILLS@" -- "$cur")) ;;
        skill:validate) compopt -o filenames 2>/dev/null; COMPREPLY=($(compgen -d -- "$cur")) ;;
        arena:verify|arena:add|play:run|play:search|play:submit) compopt -o filenames 2>/dev/null; COMPREPLY=($(compgen -f -- "$cur")) ;;
    esac
}
complete -F _cyberstudio cyberstudio
'''

_ZSH = r'''#compdef cyberstudio
# zsh completion for cyberstudio. Load it after compinit with:
#   eval "$(cyberstudio completion zsh)"
# or save it as a file named _cyberstudio in a folder on your fpath.
_cyberstudio() {
    local cur=${words[CURRENT]} prev=${words[CURRENT-1]} word cmd="" sub="" skip=0 i
    local -a opts choices cmds
    for ((i = 2; i < CURRENT; i++)); do
        word=${words[i]}
        if ((skip)); then skip=0; continue; fi
        case $word in
            @VALUE_FLAGS@) skip=1 ;;
            -*) ;;
            *) if [[ -z $cmd ]]; then cmd=$word; elif [[ -z $sub ]]; then sub=$word; fi ;;
        esac
    done
    case $prev in
@ZSH_VALUES@
        @FILE_FLAGS@) _files; return ;;
        @VALUE_FLAGS@) return ;;
    esac
    if [[ -z $cmd ]]; then
        if [[ $cur == -* ]]; then
            compadd -- --help --version --no-color
            return
        fi
        cmds=(
@ZSH_DESCRIPTIONS@
        )
        _describe -t commands 'cyberstudio command' cmds
        return
    fi
    case $cmd in
@ZSH_COMMANDS@
    esac
    if [[ $cur == -* ]]; then
        compadd -- $opts --no-color --help
        return
    fi
    if [[ -z $sub ]]; then
        case $cmd in
            plan) choices=(@PLAN_SKILLS@) ;;
            verify) _files; return ;;
        esac
        (( ${#choices} )) && compadd -- $choices
        return
    fi
    case $cmd:$sub in
        skill:info) compadd -- @SKILLS@ ;;
        skill:validate) _files -/ ;;
        arena:verify|arena:add|play:run|play:search|play:submit) _files ;;
    esac
}
if [[ ${funcstack[1]} == _cyberstudio ]]; then
    _cyberstudio "$@"
else
    compdef _cyberstudio cyberstudio
fi
'''


def _commands(parser: argparse.ArgumentParser) -> Dict[str, dict]:
    """Every subcommand with its help line, its long options, the ones that take a value, and the choices of its
    first positional argument."""
    sub = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    helps = {a.dest: a.help or "" for a in sub._choices_actions}
    out: Dict[str, dict] = {}
    for name, p in sub.choices.items():
        flags: List[str] = []
        value_flags: List[str] = []
        choices: List[str] = []
        for a in p._actions:
            longs = [s for s in a.option_strings if s.startswith("--") and s not in ("--help", "--no-color")]
            flags += longs
            if a.nargs != 0:
                value_flags += longs
            if not a.option_strings and a.choices and not choices:
                choices = [str(c) for c in a.choices]
        out[name] = {"help": helps.get(name, ""), "flags": flags, "value_flags": value_flags, "choices": choices}
    return out


def completion_script(shell: str, parser: argparse.ArgumentParser) -> str:
    from . import arena
    from .backends import list_backends
    from .engine import CYBERHUB_SKILLS
    if shell not in SHELLS:
        raise ValueError(f"No completion script for '{shell}'. Available: {', '.join(SHELLS)}.")
    commands = _commands(parser)
    skills = list(CYBERHUB_SKILLS)
    values = {
        "--skill": skills,
        "--unit": list(arena.load_season()["open_units"]),
        "--backend": [b["name"] for b in list_backends()],
        "--season": sorted(p.parent.name for p in arena.SEASONS_ROOT.glob("*/season.json")),
    }
    value_flags = sorted({f for c in commands.values() for f in c["value_flags"]})
    tokens = {
        "@COMMANDS@": " ".join(commands),
        "@SKILLS@": " ".join(skills),
        "@PLAN_SKILLS@": " ".join(s for s in skills if CYBERHUB_SKILLS[s].get("training")),
        "@FILE_FLAGS@": "|".join(FILE_FLAGS),
        "@VALUE_FLAGS@": "|".join(value_flags),
    }
    if shell == "bash":
        script = _BASH
        tokens["@BASH_VALUES@"] = "\n".join(
            f'        {flag}) COMPREPLY=($(compgen -W "{" ".join(words)}" -- "$cur")); return ;;' for flag, words in values.items())
        tokens["@BASH_COMMANDS@"] = "\n".join(
            f'        {name}) opts="{" ".join(c["flags"])}"; choices="{" ".join(c["choices"])}" ;;' for name, c in commands.items())
    else:
        script = _ZSH
        quote = lambda text: text.replace("'", "'\\''").replace(":", "\\:")
        tokens["@ZSH_VALUES@"] = "\n".join(f"        {flag}) compadd -- {' '.join(words)}; return ;;" for flag, words in values.items())
        tokens["@ZSH_DESCRIPTIONS@"] = "\n".join(f"            '{name}:{quote(c['help'])}'" for name, c in commands.items())
        tokens["@ZSH_COMMANDS@"] = "\n".join(
            f"        {name}) opts=({' '.join(c['flags'])}); choices=({' '.join(c['choices'])}) ;;" for name, c in commands.items())
    for token, text in tokens.items():
        script = script.replace(token, text)
    return script
