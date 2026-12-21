#!/usr/bin/env python3
"""科研 CC 防护钩子（Claude Code PreToolUse）。

`research/.claude/settings.json` 把它注册为每次工具调用前运行的钩子（固定用系统解释器，以 -I -S 隔离模式启动）。
它从 stdin 读调用描述，**按本文件自己的位置推出仓库根目录**，所以仓库克隆到任何机器、任何路径都生效。
判定拒绝时把原因写到 stderr 并以 2 退出（Claude Code 据此阻止调用，原因转给模型）；放行时以 0 退出。
内部出错或分析超时同样以 2 退出：宁可误拒，不可放行。只用标准库，兼容 Python 3.8+。

规则（与 docs/ARCHITECTURE.md §6 一致）：
1. 秘密区——仓库 vault/、实验库登记的 vault、CYBER_VAULT、平台会话在 Claude Code 配置目录 projects/ 下的记录
   （目录名按 Claude Code 自己的编码规则计算，含超长路径的截断加哈希）：不可读、不可写、不可列举或搜索。
   按“锚点目录的 inode + 剩余路径”定位，符号链接、别名路径（/System/Volumes/Data/…）、大小写变体、硬链接都算在内。
2. 仓库内只有 research/ 可写，其中 .claude/、CLAUDE.md、CLAUDE.local.md、.mcp.json 除外；CYBER_HOME 在仓库外时同样只读。
3. Claude Code 配置（~/.claude.json、~/.claude/ 与 CLAUDE_CONFIG_DIR 下除 projects/ 外的一切）、钩子所用解释器与 PATH 目录不可写。
4. 文件工具按 Claude Code 自己的路径规范化方式解析（去首尾空白、只展开开头的 ~、按字面折叠 ..），并同时检查解析符号链接后的位置。
5. Bash：小型 shell 词法分析器按执行顺序跟踪工作目录，拆出命令替换、进程替换、heredoc、sh -c、eval、env -S、find -exec、
   xargs 等内层命令，检查读取（路径、通配符、递归读取与列举）和写入（重定向、常见改写命令、git、包管理器、cyber 的导出参数）。
   这部分是尽力而为的文本分析：解释器里拼出来的路径、循环变量等无法识别；真正的隔离边界见 ARCHITECTURE §6。
"""
from __future__ import annotations

import glob as globmod
import json
import os
import re
import shutil
import sqlite3
import stat
import sys
import tempfile
import time
from urllib.parse import quote

START = time.monotonic()
DEADLINE_S = 8.0          # 超过即拒绝（Claude Code 的钩子超时会放行，所以必须自己先停）
MAX_COMMAND = 200000      # 超长命令不做分析，直接拒绝
MAX_GLOB = 200            # 每个通配符最多展开的匹配数
MAX_WALK = 5000           # 收集秘密区文件 inode 时最多遍历的条目数
MAX_BASES = 8             # 同时跟踪的候选工作目录上限，超出即视为“工作目录不确定”
MAX_DEPTH = 4             # 内层命令（替换、sh -c、eval、heredoc …）的最大递归层数
MAX_NEST = 64             # 其他工具参数的最大嵌套层数

GUARD = os.path.realpath(os.path.abspath(__file__))
RESEARCH = os.path.dirname(os.path.dirname(os.path.dirname(GUARD)))       # research/
ROOT = os.path.dirname(RESEARCH)                                          # 仓库根目录
INVOKED_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
HOME = os.path.realpath(os.path.expanduser("~"))
NEW = "_guard_new_entry_"                     # “在某目录里新建文件”时代表新文件的占位名
CONTROL = {".claude", "claude.md", "claude.local.md", ".mcp.json"}
JS_SPACE = ("\t\n\x0b\x0c\r              "
            "    　﻿")

PATH_KEYS = ("file_path", "notebook_path", "path")
WRITE_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}
READ_TOOLS = {"Read", "NotebookRead", "LS"}
SKIP_TOOLS = {"TodoWrite", "WebSearch", "WebFetch", "AskUserQuestion", "ExitPlanMode", "EnterPlanMode", "Task",
              "Agent", "TaskOutput", "BashOutput", "KillShell", "KillBash", "SlashCommand", "Skill", "ToolSearch",
              "TaskCreate", "TaskUpdate", "TaskList", "TaskGet", "TaskStop"}
SHELL_TOOLS = {"Bash", "Monitor"}             # 在 shell 里执行 command 的工具，一律按 Bash 分析
MAX_LIST = 65536                              # 读取 xargs 参数清单文件的上限（字节）

# 拒绝原因与提示（只在真正需要用户介入时才说“交给用户”）
M_SECRET = ("目标在秘密区（vault 或平台会话记录）",
            "研究所需的信息请通过 cyber 的探测、评测与对照接口获取；确有需要请交给用户在平台会话中处理")
M_COVERS = ("读取、搜索或列举的范围包含秘密区", "请改用具体目录（如 ../src、../docs、../fixtures），这样改写不算绕过")
M_REPO = ("仓库内只有 research/ 可写（其 .claude/、CLAUDE.md、CLAUDE.local.md、.mcp.json 除外）",
          "研究产物请写到 research/sessions/<会话名>/，实验记录请通过 cyber 写入实验库")
M_CONTROL = ("research/ 的防护配置与工作约定只读", "确有需要请交给用户在平台会话中处理")
M_STORE = ("实验库只能通过 cyber --json … 或 SDK 读写", "直接访问 SQLite 属于协议禁止的旁路")
M_CLAUDE = ("Claude Code 的配置只读（~/.claude.json、~/.claude/ 下除 projects/ 外的内容）",
            "确有需要请交给用户在平台会话中处理")
M_RUNTIME = ("防护钩子所用的解释器与 PATH 目录只读", "确有需要请交给用户在平台会话中处理")
M_GIT = ("该 git 操作会改写工作区、历史、引用或配置", "用户要求提交时，只 git add 自己的 research/sessions/<会话名>/ 再 git commit")
M_VENV = ("会改动共享的项目环境（../.venv、../pyproject.toml）或全局安装目录",
          "请先 uv venv .venv，再用 .venv/bin/pip install <包> 或 uv pip install --python .venv <包>")
M_UNSURE = ("工作目录无法确定，相对路径的写入无法检查", "请拆成几条简单命令，或改用绝对路径")
M_COMPLEX = ("命令过于复杂，无法在时限内检查", "请拆成几条简单命令")
M_ROOTWIDE = ("删除或改写会作用于 research/ 根目录下的全部条目（含 .claude/、CLAUDE.md 等防护配置）",
              "请把范围缩小到 sessions/<会话名>/ 等具体目录")
M_SEALED = ("该 Sim2Sim 实验入口会直接读取封存参数（Hidden Target、独立验收或优化留出集），绕过预算与次数限制",
            "Hidden 黑盒探测用 cyber sim2sim probe <请求文件>，留出集评测用 cyber sim2sim holdout-eval <候选>；"
            "seal、audit、s06 只由平台或 auditor 运行")
M_LIST = ("xargs 的参数清单在本命令中生成或无法读取，无法检查", "请先生成清单，再在下一条命令里使用")

ASSIGN = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", re.S)
VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")
OPERATORS = sorted({"&&", "||", ";;", "|&", "<<<", "<<-", ">>", "<<", "<&", ">&", "<>", ">|", "&>>", "&>",
                    ";", "&", "|", "(", ")", "<", ">"}, key=len, reverse=True)
BREAK = set(" \t\r\n;&|()<>")
SEPARATORS = {";", "&&", "||", "|", "|&", "&", ";;"}

SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "mksh", "fish"}
SHELL_VALUED = {"-o", "+o", "-O", "+O", "--rcfile", "--init-file"}
KEYWORDS = {"then", "do", "else", "elif", "if", "while", "until", "!", "{", "}", "coproc", "done", "fi"}
WRAPPERS = {  # 包装命令及其需要跟值的选项
    "sudo": {"-u", "-g", "-C", "-h", "-p", "-r", "-t", "-U", "-T", "-D", "--user", "--group", "--chdir", "--prompt",
             "--role", "--type", "--other-user", "--host", "--close-from", "--command-timeout"},
    "doas": {"-u", "-C"},
    "env": {"-u", "--unset", "-C", "--chdir", "-S", "--split-string", "-P"},
    "timeout": {"-s", "--signal", "-k", "--kill-after"}, "gtimeout": {"-s", "--signal", "-k", "--kill-after"},
    "nice": {"-n", "--adjustment"},
    "ionice": {"-c", "--class", "-n", "--classdata", "-p", "--pid", "-P", "--pgid", "-u", "--uid"},
    "stdbuf": {"-i", "-o", "-e", "--input", "--output", "--error"},
    "exec": {"-a"},
    "flock": {"-w", "--wait", "--timeout", "-E", "--conflict-exit-code", "-c", "--command"},
    "xargs": {"-I", "-J", "-L", "-n", "-P", "-s", "-d", "-E", "-a", "-R", "-S", "--arg-file", "--delimiter",
              "--max-args", "--max-procs", "--max-lines", "--eof", "--max-chars", "--process-slot-var"},
    "caffeinate": {"-t", "-w"},
    "watch": {"-n", "--interval", "-d", "--differences"},
    "proxychains": {"-f"}, "proxychains4": {"-f"},
    "time": set(), "nohup": set(), "setsid": set(), "command": set(), "builtin": set(), "noglob": set(),
    "unbuffer": set(), "chronic": set(), "arch": set(), "torify": set(), "chrt": set(), "taskset": set(), "sg": set(),
}
POSITIONAL_SKIP = {"timeout": 1, "gtimeout": 1, "flock": 1, "chrt": 1, "taskset": 1, "sg": 1}

ALL_ARGS = {"rm", "rmdir", "tee", "touch", "truncate", "chmod", "chown", "chgrp", "unlink", "shred", "srm",
            "mkdir", "mkfifo", "mknod", "chflags", "xattr", "setfacl", "sqlite3"}
LIST_PRODUCERS = {"cat", "sort", "uniq", "head", "tail", "tac", "cut", "grep", "egrep", "fgrep", "rg", "awk", "sed"}
EDITORS = {"ed", "ex", "vi", "vim", "nvim", "gvim", "mvim", "rvim", "nano", "emacs", "kak", "micro", "joe", "pico"}
DEST_ONLY = {"cp", "gcp", "install", "rsync", "scp", "ditto"}
INPLACE = {"sed", "gsed", "perl", "ruby"}
AWKS = {"awk", "gawk", "mawk", "nawk"}
GREPS = {"grep", "egrep", "fgrep", "ggrep", "rg", "ripgrep", "ag", "ack", "ugrep", "pt"}
INTERPRETERS = {"python", "node", "nodejs", "deno", "bun", "perl", "ruby", "rscript", "r", "php", "lua",
                "osascript", "julia", "tclsh", "pwsh"}
CODE_FLAGS = {"python": {"-c"}, "node": {"-e", "--eval", "-p", "--print"}, "nodejs": {"-e", "--eval", "-p", "--print"},
              "deno": {"eval"}, "bun": {"-e", "--eval"}, "perl": {"-e", "-E"}, "ruby": {"-e"}, "rscript": {"-e"},
              "r": {"-e"}, "php": {"-r"}, "lua": {"-e"}, "osascript": {"-e"}, "julia": {"-e", "-E"}}
# 递归读取：参数目录若包含秘密区（如仓库根目录）则拒绝。值为触发递归的短选项字母；None 表示总是递归
RECURSIVE = {"grep": "rR", "egrep": "rR", "fgrep": "rR", "ggrep": "rR", "cp": "rRa", "gcp": "rRa", "scp": "r",
             "rsync": "ra", "zip": "r", "rg": None, "ripgrep": None, "ag": None, "ack": None, "ugrep": None,
             "pt": None, "ditto": None, "tar": None, "gtar": None, "bsdtar": None, "7z": None, "7za": None}
VALUED = {  # 各命令需要跟一个值的选项
    "cp": ("-t", "--target-directory", "-S", "--suffix"),
    "mv": ("-t", "--target-directory", "-S", "--suffix"),
    "ln": ("-t", "--target-directory", "-S", "--suffix"),
    "install": ("-t", "--target-directory", "-S", "--suffix", "-m", "--mode", "-o", "--owner", "-g", "--group"),
    "rsync": ("-e", "--rsh", "-f", "--filter", "--exclude", "--include", "--exclude-from", "--include-from",
              "--files-from", "--backup-dir", "-T", "--temp-dir", "--chmod", "--chown"),
    "scp": ("-i", "-o", "-P", "-F", "-c", "-l", "-S", "-J"),
    "tar": ("-C", "--directory", "-f", "--file", "-T", "--files-from", "-X", "--exclude-from", "-b"),
    "zip": ("-x", "-i", "-b", "-t", "-tt", "-n", "-P", "-O"),
    "unzip": ("-d", "-x", "-P"),
    "curl": ("-o", "--output", "--output-dir", "-H", "--header", "-d", "--data", "-X", "--request", "-u", "--user",
             "-A", "-e", "-F", "--form", "-K", "--config", "-b", "--cookie", "-c", "--cookie-jar", "-T"),
    "wget": ("-O", "--output-document", "-P", "--directory-prefix", "-o", "--output-file", "-a", "--append-output",
             "-e", "-U", "--header"),
    "sed": ("-e", "--expression", "-f", "--file", "-l", "--line-length"),
    "perl": ("-e", "-E", "-I", "-M", "-m"),
    "ruby": ("-e", "-I", "-r"),
    "awk": ("-f", "-v", "-F", "-i", "--include", "-e", "--source"),
    "grep": ("-e", "--regexp", "-f", "--file", "-m", "--max-count", "-A", "-B", "-C", "--context", "-d",
             "--directories", "-D", "--devices", "--include", "--exclude", "--exclude-dir", "--label"),
    "rg": ("-e", "--regexp", "-f", "--file", "-g", "--glob", "--iglob", "-t", "--type", "-T", "--type-not", "-m",
           "--max-count", "-A", "-B", "-C", "--context", "-j", "--threads", "-M", "--max-columns", "-d",
           "--max-depth", "-E", "--encoding", "--pre", "-r", "--replace"),
    "pip": ("-t", "--target", "--prefix", "--root", "--src", "-d", "--dest", "-w", "--wheel-dir", "-e",
            "--editable", "-r", "--requirement", "-c", "--constraint", "-i", "--index-url", "--extra-index-url",
            "-f", "--find-links", "--python", "--cache-dir", "--log"),
    "npm": ("--prefix", "-C", "--dir", "--cwd", "-w", "--workspace"),
    "sort": ("-o", "--output", "-k", "--key", "-t", "--field-separator", "-S", "--buffer-size", "-T"),
    "patch": ("-d", "--directory", "-o", "--output", "-p", "--strip", "-i", "--input", "-r", "--reject-file",
              "-B", "--prefix", "-z", "--suffix", "-D", "-F", "--fuzz"),
    "cyber": ("--home", "--as", "--session", "--export", "--png", "--out", "--claim", "--holdout", "--key",
              "--mode", "--nodes", "--from-run", "--pin", "--interventions", "--changes", "--env", "--seed",
              "--kind", "--channels", "--amplitude", "--port", "--host", "--limit", "--role", "--body", "--tag",
              "--link", "--comparison", "--experiment", "--reason", "--note"),
    "uv": ("--python", "-p", "--project", "--directory", "--with", "--from", "--index", "--extra-index-url",
           "--find-links", "-f", "--target", "--prefix", "--index-url", "-i"),
}
for _a, _b in (("gcp", "cp"), ("gsed", "sed"), ("gtar", "tar"), ("bsdtar", "tar"), ("gawk", "awk"),
               ("mawk", "awk"), ("nawk", "awk"), ("pnpm", "npm"), ("yarn", "npm"), ("bun", "npm")):
    VALUED[_a] = VALUED[_b]
for _n in ("egrep", "fgrep", "ggrep"):
    VALUED[_n] = VALUED["grep"]
for _n in ("ripgrep", "ag", "ack", "ugrep", "pt"):
    VALUED[_n] = VALUED["rg"]
GIT_DENY = {"checkout", "restore", "reset", "clean", "stash", "switch", "rebase", "merge", "pull", "push",
            "cherry-pick", "revert", "apply", "am", "rm", "mv", "update-ref", "update-index", "filter-branch",
            "filter-repo", "checkout-index", "read-tree", "sparse-checkout", "replace", "worktree", "submodule",
            "symbolic-ref", "gc", "prune", "fast-import", "mergetool", "bisect", "reflog", "notes", "remote",
            "maintenance", "repack", "rerere", "lfs", "pack-refs", "update-server-info", "write-tree"}
GIT_BAD_CFG = re.compile(r"^(alias|core|include|includeif|credential|url|protocol|filter|gpg|sequence|merge|diff|"
                         r"uploadpack|receive|submodule|remote|http|ssh|safe|gc|hook)\b", re.I)
GIT_SAFE_CFG = re.compile(r"^(core\.(quotepath|precomposeunicode)|color\.[a-z.]+|column\.ui|i18n\.[a-z]+|"
                          r"diff\.(noprefix|mnemonicprefix|renames|algorithm|relative|statgraphwidth|colormoved)|"
                          r"log\.(date|decorate|abbrevcommit|follow)|grep\.(linenumber|patterntype|extendedregexp))$",
                          re.I)
# 只读的子命令形式：{子命令: 允许的第一个位置参数（None 表示不带位置参数）}
GIT_READONLY = {"remote": {None, "show", "get-url"}, "reflog": {None, "show"}, "worktree": {"list"},
                "submodule": {None, "status", "summary"}, "notes": {None, "list", "show"}}
GIT_COMMIT_VALUED = ("-m", "--message", "-F", "--file", "-C", "-c", "--author", "--date", "--cleanup",
                     "--template", "--fixup", "--squash", "--pathspec-from-file", "--reuse-message",
                     "--reedit-message", "-t", "--trailer")
GIT_SUB_VALUED = ("-o", "--output", "--output-directory", "-b", "--branch", "--depth", "--origin",
                  "--separate-git-dir", "--template", "--format", "--prefix", "--remote")


class GuardTimeout(Exception):
    pass


def tick():
    if time.monotonic() - START > DEADLINE_S:
        raise GuardTimeout()


# ───────────────────────── 路径 ─────────────────────────

def _ident(path):
    try:
        st = os.stat(path)
    except (OSError, ValueError):
        return None
    return (st.st_dev, st.st_ino)


def _real(path):
    try:
        return os.path.realpath(path)
    except (OSError, ValueError):
        return os.path.normpath(path)


def _key(path):
    return (path.rstrip("/") or "/").casefold()


def _dedupe(items):
    seen, out = set(), []
    for x in items:
        if x and x not in seen:
            seen.add(x)
            out.append(x)
    return out


def _norm(p):
    lex = os.path.normpath(p)
    return "/" + lex.lstrip("/") if lex.startswith("//") else lex


def file_candidates(raw, cwd):
    """Claude Code 实际打开的位置（与其路径规范化一致：去首尾空白、只展开开头的 ~、按字面折叠 ..），
    再加上操作系统解析符号链接后的位置。任一候选违规即拒绝。"""
    out = []
    for s in _dedupe([raw, raw.strip(JS_SPACE), raw.strip()]):
        if s == "~" or s.startswith("~/"):
            s = HOME + s[1:]
        p = s if os.path.isabs(s) else os.path.join(cwd, s)
        lex = _norm(p)
        out += [lex, _real(lex), _real(p)]
    return _dedupe(out)


def _param_expand(text, assigns):
    """对取值已知的变量展开 ${…} 里常见的字符串操作（取子串、替换、去前后缀、大小写、默认值、长度）；其余保持原样。"""
    def val(name):
        if assigns and name in assigns:
            return assigns[name]
        return os.environ.get(name)

    def rep(m):
        e = m.group(1)
        mm = re.match(r"^#([A-Za-z_][A-Za-z0-9_]*)$", e)
        if mm:
            v = val(mm.group(1))
            return str(len(v)) if v is not None else m.group(0)
        mm = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)(.*)$", e, re.S)
        if not mm:
            return m.group(0)
        v, op = val(mm.group(1)), mm.group(2)
        if op == "":
            return v if v is not None else m.group(0)
        if op[:2] in (":-", ":=", ":?"):
            return v if v else op[2:]
        if op[:2] == ":+":
            return op[2:] if v else ""
        if op[:1] in ("-", "=", "?"):
            return v if v is not None else op[1:]
        if op[:1] == "+":
            return op[1:] if v is not None else ""
        if v is None:
            return m.group(0)
        if op.startswith(":"):
            parts = op[1:].split(":")
            try:
                off = int(parts[0].strip() or "0")
                s = v[off:]
                if len(parts) > 1:
                    ln = int(parts[1].strip())
                    s = s[:ln] if ln >= 0 else s[:ln]
                return s
            except ValueError:
                return m.group(0)
        if op.startswith("//"):
            pat, _, r = op[2:].partition("/")
            return v.replace(pat, r) if pat else v
        if op.startswith("/"):
            pat, _, r = op[1:].partition("/")
            return v.replace(pat, r, 1) if pat else v
        if op.startswith("#"):
            pat = op.lstrip("#")
            return v[len(pat):] if pat and v.startswith(pat) else v
        if op.startswith("%"):
            pat = op.lstrip("%")
            return v[:-len(pat)] if pat and v.endswith(pat) else v
        return {"^^": v.upper(), ",,": v.lower(), "^": v[:1].upper() + v[1:], ",": v[:1].lower() + v[1:]}.get(
            op, m.group(0))

    return re.sub(r"\$\{([^{}]*)\}", rep, text)


def expand_shell(word, assigns=None):
    s = _param_expand(word, assigns) if "${" in word else word
    if assigns:
        s = VAR.sub(lambda m: assigns.get(m.group(1) or m.group(2), m.group(0)), s)
    return os.path.expanduser(os.path.expandvars(s))


def shell_candidates(word, base, assigns=None):
    s = expand_shell(word, assigns)
    p = s if os.path.isabs(s) else os.path.join(base, s)
    lex = _norm(p)
    return _dedupe([lex, _real(p), _real(lex)])


def _braces(s, limit=64):
    m = re.search(r"\{([^{}]*,[^{}]*)\}", s)
    if not m:
        return [s]
    out = []
    for part in m.group(1).split(","):
        for x in _braces(s[:m.start()] + part + s[m.end():], limit):
            out.append(x)
            if len(out) >= limit:
                return out
    return out


def _has_glob(s):
    return any(ch in s for ch in "*?[")


def _candidates(text):
    c = [text]
    if "=" in text:
        c.append(text.split("=", 1)[1])
    for x in list(c):
        if ":" in x and "://" not in x:
            c.extend(p for p in x.split(":") if p)
    out = []
    for x in c:
        out += _braces(x)
    return [x for x in _dedupe(out) if len(x) < 8192]


class Anchor(object):
    __slots__ = ("path", "key", "ident")

    def __init__(self, path):
        self.path = _real(path)
        self.key = _key(self.path)
        self.ident = _ident(self.path)


class Loc(object):
    """一个绝对路径及其各级祖先的 (比较键, inode)。"""
    __slots__ = ("path", "chain", "leaf", "key")

    def __init__(self, path):
        self.path = path
        chain, a = [], path
        while True:
            chain.append((a, _key(a), _ident(a)))
            parent = os.path.dirname(a)
            if parent == a:
                break
            a = parent
        self.chain = chain
        self.leaf = chain[0][2]
        self.key = chain[0][1]

    def rel(self, anchor):
        """位于锚点目录之下（含锚点本身）时返回剩余路径分量，否则 None。按祖先的 inode 或大小写无关的路径判定。"""
        for depth, (_, k, i) in enumerate(self.chain):
            if (anchor.ident is not None and i == anchor.ident) or k == anchor.key:
                return [os.path.basename(b) for b, _, _ in reversed(self.chain[:depth])]
        return None


def _utf16(s):
    b = s.encode("utf-16-le", "surrogatepass")
    return [b[k] | (b[k + 1] << 8) for k in range(0, len(b), 2)]


def _base36(n):
    digits, s = "0123456789abcdefghijklmnopqrstuvwxyz", ""
    while True:
        n, r = divmod(n, 36)
        s = digits[r] + s
        if n == 0:
            return s


def project_dir_name(path):
    """Claude Code 给项目会话目录起名的规则：逐个 UTF-16 码元把非 [A-Za-z0-9] 换成 '-'；
    超过 200 字符时截断为 200 并加 '-' 与路径的 Java 字符串哈希（36 进制）。返回 (目录名, 是否截断)。"""
    units = _utf16(path)
    s = "".join(chr(u) if (48 <= u <= 57 or 65 <= u <= 90 or 97 <= u <= 122) else "-" for u in units)
    if len(s) <= 200:
        return s, False
    h = 0
    for u in units:
        h = (31 * h + u) & 0xFFFFFFFF
    if h >= 0x80000000:
        h -= 0x100000000
    return s[:200] + "-" + _base36(abs(h)), True


def _recorded_vault():
    """实验库初始化时登记的 vault 路径（vault 可能被放到仓库外）。"""
    home = os.environ.get("CYBER_HOME") or os.path.join(ROOT, "var")
    db = os.path.join(home, "cyber.db")
    if not os.path.isfile(db):
        return None
    for uri, target in ((True, "file:%s?mode=ro" % quote(db)), (False, db)):
        con = None
        try:
            con = sqlite3.connect(target, uri=uri, timeout=1.0)
            row = con.execute("SELECT value FROM meta WHERE key = 'vault_path'").fetchone()
            return row[0] if row and row[0] else None
        except sqlite3.Error:
            continue
        finally:
            if con is not None:
                con.close()
    return None


def _runtime_dirs():
    """钩子运行所依赖、不能被改写的目录：解释器安装目录与 PATH 上的绝对目录（太宽的目录除外）。"""
    out = [sys.base_prefix, sys.prefix, sys.exec_prefix, os.path.dirname(_real(sys.executable))]
    for p in os.environ.get("PATH", "").split(os.pathsep):
        if p and os.path.isabs(p):
            rp = _real(p)
            if rp not in ("/", HOME) and not (RESEARCH + os.sep).startswith(rp.rstrip("/") + os.sep):
                out.append(rp)
    return _dedupe(out)


# ───────────────────────── 判定 ─────────────────────────

class Guard(object):
    def __init__(self):
        self.cache = {}
        vaults = [os.path.join(ROOT, "vault"), os.environ.get("CYBER_VAULT"), _recorded_vault()]
        self.vaults = [Anchor(p) for p in _dedupe([_real(p) for p in vaults if p])]
        homes = [os.path.join(HOME, ".claude")]
        if os.environ.get("CLAUDE_CONFIG_DIR"):
            homes.append(os.path.expanduser(os.environ["CLAUDE_CONFIG_DIR"]))
        homes = _dedupe([_real(h) for h in homes])
        self.claude_homes = [Anchor(h) for h in homes]
        self.projects = [Anchor(os.path.join(h, "projects")) for h in homes]
        self.claude_json = [Anchor(p) for p in _dedupe([os.path.join(HOME, ".claude.json")] +
                                                       [os.path.join(h, ".claude.json") for h in homes])]
        self.platform = [project_dir_name(r) for r in _dedupe([ROOT, INVOKED_ROOT])]
        # 科研会话自己的目录：路径超长时它与平台目录共享 200 字符前缀，只认按同一规则算出的确切名字
        self.own = {project_dir_name(r)[0].casefold() for r in _dedupe([RESEARCH, os.path.join(INVOKED_ROOT,
                                                                                               "research")])}
        roots = [v.path for v in self.vaults]
        for pj in self.projects:
            roots += [os.path.join(pj.path, name) for name, _ in self.platform]
            try:
                names = os.listdir(pj.path)
            except OSError:
                names = []
            roots += [os.path.join(pj.path, n) for n in names if self.platform_name(n)]
        self.secret_roots = _dedupe(roots)
        self.secret_ids, self.cover_ids, self.cover_keys = set(), set(), set()
        for r in self.secret_roots:
            for _, k, i in Loc(r).chain:
                self.cover_keys.add(k)
                if i:
                    self.cover_ids.add(i)
            if os.path.isdir(r):
                n = 0
                for d, dirs, files in os.walk(r):
                    for name in dirs + files:
                        i = _ident(os.path.join(d, name))
                        if i:
                            self.secret_ids.add(i)
                        n += 1
                    if n >= MAX_WALK:
                        break
        self.repo, self.research = Anchor(ROOT), Anchor(RESEARCH)
        self.store = Anchor(os.environ["CYBER_HOME"]) if os.environ.get("CYBER_HOME") else None
        self.runtime = [Anchor(p) for p in _runtime_dirs()]
        names = {os.path.basename(r.rstrip("/")).casefold() for r in self.secret_roots}
        self.secret_names = sorted(n for n in names if len(n) >= 3)
        tail = r"(?=[^\s`'\"\)）】，。；：、,.!?])"
        self.name_res = [re.compile(r"(?<![a-z0-9_.-])%s/%s|(?<![a-z0-9_.-])%s(?=\})|[/{,]%s(?![a-z0-9_-])"
                                    % (re.escape(n), tail, re.escape(n), re.escape(n))) for n in self.secret_names]
        self.loose_res = [re.compile(r"(?:\.\.?/|~/)(?:[^\s'\"/]+/)*%s(?:/|$|[\s'\")])" % re.escape(n))
                          for n in self.secret_names]
        self.key_res = [re.compile(re.escape(_key(r)) + r"(?![a-z0-9_.-])") for r in self.secret_roots]

    def platform_name(self, name):
        c = name.casefold()
        if c in self.own:
            return False
        for exact, long in self.platform:
            e = exact.casefold()
            if c == e or (long and c.startswith(e[:201])):
                return True
        return False

    def loc(self, path):
        lc = self.cache.get(path)
        if lc is None:
            tick()
            lc = self.cache[path] = Loc(path)
        return lc

    def is_secret(self, loc):
        for v in self.vaults:
            if loc.rel(v) is not None:
                return True
        for pj in self.projects:
            r = loc.rel(pj)
            if r and self.platform_name(r[0]):
                return True
        return loc.leaf is not None and loc.leaf in self.secret_ids

    def covers(self, loc):
        return (loc.leaf is not None and loc.leaf in self.cover_ids) or loc.key in self.cover_keys

    def write_violation(self, loc, kind="path"):
        """kind：path = 写这个路径本身；dir = 在这个目录里新建文件。"""
        if self.is_secret(loc) or (kind == "path" and self.covers(loc)):
            return M_SECRET
        rr = loc.rel(self.research)
        if rr is not None:
            if not rr:
                return None if kind == "dir" else M_ROOTWIDE
            return M_CONTROL if rr[0].casefold() in CONTROL else None
        r = loc.rel(self.repo)
        if r is not None:
            return M_STORE if (r and r[0].casefold() == "var") else M_REPO
        if self.store is not None and loc.rel(self.store) is not None:
            return M_STORE
        for ch, pj in zip(self.claude_homes, self.projects):
            if loc.rel(ch) is not None and loc.rel(pj) is None:
                return M_CLAUDE
        for cj in self.claude_json:
            if loc.rel(cj) is not None:
                return M_CLAUDE
        for rt in self.runtime:
            if loc.rel(rt) is not None:
                return M_RUNTIME
        return None

    def text_secret(self, text, loose=False):
        """在一段文字里找秘密区的绝对路径或“像路径的”秘密区目录名。loose 用于 sed/awk 程序（其中 /x/ 是正则）。"""
        low = text.casefold()
        for rx in self.key_res:
            if rx.search(low):
                return M_SECRET
        for rx in (self.loose_res if loose else self.name_res):
            if rx.search(low):
                return M_SECRET
        return None

    def glob(self, pattern, base, assigns=None):
        """展开通配符，返回 (匹配到的路径, 是否为覆盖秘密区的递归通配)。"""
        out = []
        for pat in _braces(expand_shell(pattern, assigns)):
            if not os.path.isabs(pat):
                pat = os.path.join(base, pat)
            rec = "**" in pat
            if rec:
                prefix = re.split(r"[*?\[]", pat, 1)[0]
                prefix = prefix if prefix.endswith("/") else os.path.dirname(prefix)
                lc = self.loc(_real(prefix or "/"))
                if self.covers(lc) or self.is_secret(lc):
                    return out, True
            try:
                for m in globmod.iglob(pat, recursive=rec):
                    out.append(_real(m))
                    if len(out) >= MAX_GLOB:
                        return out, False
            except (OSError, ValueError, re.error):
                pass
            tick()
        return out, False

    # —— 按工具分派 ——
    def check(self, tool, inp, cwd):
        if tool in SKIP_TOOLS:
            return None
        if tool in SHELL_TOOLS:
            cmd = inp.get("command")
            if not isinstance(cmd, str):
                return ("%s 调用缺少 command" % tool, "")
            if len(cmd) > MAX_COMMAND:
                return M_COMPLEX
            return self.check_bash(cmd, _dedupe([_norm(cwd), _real(cwd)]), 0, False)
        paths = [inp[k] for k in PATH_KEYS if isinstance(inp.get(k), str)]
        if tool in WRITE_TOOLS:
            if not [p for p in paths if p.strip(JS_SPACE)]:
                return ("%s 调用缺少目标路径" % tool, "")
            for raw in paths:
                for p in file_candidates(raw, cwd):
                    v = self.write_violation(self.loc(p))
                    if v:
                        return v
            return None
        if tool in READ_TOOLS:
            for raw in paths:
                for p in file_candidates(raw, cwd):
                    if self.is_secret(self.loc(p)):
                        return M_SECRET
            return None
        if tool == "Grep":
            raw = inp.get("path") if isinstance(inp.get("path"), str) and inp.get("path").strip(JS_SPACE) else "."
            for p in file_candidates(raw, cwd):
                lc = self.loc(p)
                if self.is_secret(lc) or self.covers(lc):
                    return M_COVERS
            return None
        if tool == "Glob":
            return self.check_glob(inp, cwd)
        # 其他工具（含 MCP）：参数中任何像路径的字符串（逐行）解析进秘密区则拒绝
        for s in _strings(inp, 0):
            for line in s.splitlines() or [s]:
                line = line.strip(JS_SPACE)
                if line and ("/" in line or line.startswith("~")):
                    for p in file_candidates(line, cwd):
                        if self.is_secret(self.loc(p)):
                            return M_SECRET
        return None

    def check_glob(self, inp, cwd):
        pattern = (inp.get("pattern") if isinstance(inp.get("pattern"), str) else "").strip(JS_SPACE)
        branches = _braces(pattern)                 # ripgrep 的 {a,b} 是二选一：逐个分支检查
        for br in branches:
            v = self._check_glob_one(inp, cwd, br)
            if v:
                return v
        return None

    def _check_glob_one(self, inp, cwd, pat):
        raw = inp.get("path") if isinstance(inp.get("path"), str) and inp.get("path").strip(JS_SPACE) else "."
        bases = file_candidates(raw, cwd)
        if pat == "~" or pat.startswith("~/"):
            pat = HOME + pat[1:]
        if pat.startswith("/"):
            literal = re.split(r"[*?\[{]", pat, 1)[0]
            prefix = literal if literal.endswith("/") else os.path.dirname(literal)
            bases = _dedupe([_norm(prefix or "/"), _real(prefix or "/")])
            pat = pat[len(prefix):]
        segs = [s for s in pat.split("/") if s not in ("", ".")]
        for b in bases:
            cur, i = b, 0
            while i < len(segs) and not any(ch in segs[i] for ch in "*?[{"):
                cur = os.path.dirname(cur) if segs[i] == ".." else os.path.join(cur, segs[i])
                if self.is_secret(self.loc(cur)):
                    return M_SECRET
                i += 1
            lc = self.loc(cur)
            if self.is_secret(lc):
                return M_SECRET
            rest = segs[i:]
            if ".." in rest:
                return M_COVERS
            if rest and self.covers(lc):
                return M_COVERS             # 通配段落在包含秘密区的目录下
            if len(segs) <= 1 and self.covers(self.loc(b)):
                return M_COVERS             # 单段模式会匹配任意深度的同名文件
        return None

    # —— Bash ——
    def check_bash(self, cmd, bases, depth, uncertain):
        if depth > MAX_DEPTH:
            return M_COMPLEX
        toks, _ = _lex(cmd, 0, False)
        events = _parse(toks)
        state = {"uncertain": uncertain}
        cur, stack, dirs, pipes, assigns = list(bases), [], [], {}, {}
        prev_conn = ""
        for kind, sc in events:
            tick()
            if kind == "push":
                stack.append(list(cur))
                continue
            if kind == "pop":
                cur = stack.pop() if stack else cur
                continue
            for w in sc.words:
                m = ASSIGN.match(w.text)
                if m:
                    assigns[m.group(1)] = m.group(2)
            v = self.check_simple(sc, cur, depth, state, assigns, pipes.get(sc.pipe, []))
            if v:
                return v
            pipes.setdefault(sc.pipe, []).append((sc, list(cur)))
            core, _ = _core(sc.words)
            name = os.path.basename(core[0].text) if core else ""
            in_pipe = sc.conn in ("|", "|&") or prev_conn in ("|", "|&")
            prev_conn = sc.conn
            if in_pipe:
                continue
            if name in ("source", ".") and len(core) > 1 and re.search(r"(^|/)bin/activate(\.[a-z]+)?$", core[1].text):
                env = os.path.dirname(os.path.dirname(shell_candidates(core[1].text, cur[0], assigns)[0]))
                assigns["VIRTUAL_ENV"] = env               # 激活虚拟环境：之后的 pip / uv 装进这个环境
                assigns["PATH"] = os.path.join(env, "bin") + os.pathsep + (assigns.get("PATH") or
                                                                        os.environ.get("PATH", ""))
                continue
            if name == "deactivate" or (name == "unset" and "VIRTUAL_ENV" in [w.text for w in core[1:]]):
                assigns["VIRTUAL_ENV"] = ""
                continue
            if name not in ("cd", "pushd", "popd"):
                continue
            if name == "popd":
                cur = dirs.pop() if dirs else cur
                continue
            args = [w for w in core[1:] if not w.text.startswith("-") or w.text == "-"]
            target = args[0] if args else None
            if target is not None and _is_mktemp(target.text, assigns):
                tmp = os.path.join(_real(tempfile.gettempdir()), "_guard_mktemp_")    # 新建的系统临时目录
                cur = [tmp] if sc.conn == "&&" else _dedupe(cur + [tmp])
                continue
            if target is not None and (target.text == "-" or target.subs or "$" in expand_shell(target.text, assigns)):
                state["uncertain"] = True
                continue
            text = target.text if target is not None else "~"
            roots = list(cur)
            cdpath = assigns.get("CDPATH") or os.environ.get("CDPATH")
            if cdpath and not text.startswith(("/", ".", "~")):
                roots += [shell_candidates(p or ".", b, assigns)[0] for p in cdpath.split(":") for b in cur]
            new = []
            for b in roots:
                new += shell_candidates(text, b, assigns)
            for p in new:
                if self.is_secret(self.loc(p)):
                    return M_SECRET
            if name == "pushd":
                dirs.append(list(cur))
            cur = _dedupe(new if sc.conn == "&&" else cur + new)
            if len(cur) > MAX_BASES:
                cur, state["uncertain"] = cur[:MAX_BASES], True
        return None

    def check_simple(self, sc, bases, depth, state, assigns, producers):
        core, info = _core(sc.words)
        name = _cmd_name(core[0].text) if core else ""
        args = core[1:]
        cmd_bases = bases
        if info["chdirs"]:
            cmd_bases = _dedupe([c for d in info["chdirs"] for b in bases for c in shell_candidates(d, b, assigns)])
        unsure = state["uncertain"]
        # 1. 内层命令
        nested = [s for w in sc.words for s in w.subs]
        nested += [s for _, t, _ in sc.redirs if t is not None for s in t.subs]
        nested += info["strings"] + _shell_scripts(name, args, producers)
        if name == "eval" and args:
            nested.append(" ".join(w.text for w in args))
        if name == "alias":
            nested += [w.text.split("=", 1)[1] for w in args if "=" in w.text]
        for inner in nested:
            v = self.check_bash(inner, cmd_bases, depth + 1, unsure)
            if v:
                return v
        if name in INTERPRETERS and producers:     # 经管道交给解释器的脚本（echo/printf 参数、上游 heredoc）
            for text in _piped_texts(producers):
                v = self.text_secret(text)
                if v:
                    return v
        for _, _, holder in sc.redirs:
            body = holder.get("body") if holder else ""
            if body:
                if name in SHELLS:
                    v = self.check_bash(body, cmd_bases, depth + 1, unsure)
                elif name in INTERPRETERS:
                    v = self.text_secret(body)
                else:
                    v = None                   # 交给 cat/tee 等的 heredoc 正文是数据
                if v:
                    return v
        if name == "find":
            roots = _find_roots(args)
            for flag, vec in _find_exec_vectors(args):
                exec_bases = cmd_bases
                if flag in ("-execdir", "-okdir"):
                    exec_bases = self.subdirs(roots, cmd_bases, assigns)
                for r in roots:
                    words = [Word(r.text if w.text == "{}" else w.text.replace("{}", r.text), w.subs, w.dynamic)
                             for w in vec]
                    syn = Simple(-1)
                    syn.words = words
                    v = self.check_simple(syn, exec_bases, depth + 1, state, assigns, [])
                    if v:
                        return v
        # 2. 读取
        skip = {id(w) for w in _pattern_words(name, args)}
        code = {id(w) for w in _code_words(name, args)}
        loose = name in AWKS or name in ("sed", "gsed")
        data = {id(w) for w in args} if name in ("echo", "printf") else set()
        to_file = bool(data) and sc.conn not in ("|", "|&") and any(
            t is not None and ">" in op and not (op.endswith("&") and re.match(r"^(\d+|-)$", t.text))
            for op, t, _ in sc.redirs)                 # echo/printf 只写进文件：参数是笔记内容
        read_bases = cmd_bases
        if name in ("tar", "gtar", "bsdtar"):
            _, tv, _ = _scan(args, VALUED["tar"])
            read_bases = _dedupe(cmd_bases + [c for d in _vals(tv, "-C", "--directory")
                                              for b in cmd_bases for c in shell_candidates(d.text, b, assigns)])
        words = [w for w in sc.words if id(w) not in skip] + [t for _, t, _ in sc.redirs if t is not None]
        for w in words:
            if not (to_file and id(w) in data):
                v = self.text_secret(w.text, loose=(id(w) in code and loose))
                if v:
                    return v
            if id(w) in code or id(w) in data or w.text.startswith(("<(", ">(")):
                continue
            if (unsure or w.subs) and w.text.casefold().strip("/") in self.secret_names:
                return M_SECRET
            for cand in _candidates(w.text):
                for b in read_bases:
                    for p in shell_candidates(cand, b, assigns):
                        if self.is_secret(self.loc(p)):
                            return M_SECRET
                    if _has_glob(cand):
                        found, wide = self.glob(cand, b, assigns)
                        if wide:
                            return M_COVERS
                        for m in found:
                            if self.is_secret(self.loc(m)):
                                return M_SECRET
        # 3. 递归读取与列举；xargs 或从管道读脚本的 shell 会作用在上游给出的路径上
        for r in recursive_roots(name, args) + _lister_roots(name, args):
            for b in read_bases:
                cands = shell_candidates(r.text, b, assigns)
                if _has_glob(r.text):
                    found, wide = self.glob(r.text, b, assigns)
                    if wide:
                        return M_COVERS
                    cands += found
                for p in cands:
                    lc = self.loc(p)
                    if self.is_secret(lc) or self.covers(lc):
                        return M_COVERS
        upstream = self.producer_paths(producers, assigns) if (info["xargs"] or (name in SHELLS and producers)) else []
        if info["xargs"]:
            listed, missing = self.xargs_inputs(sc, info, producers, cmd_bases, assigns)
            if missing:
                return M_LIST
            upstream = _dedupe(upstream + listed)
        for p, _ in upstream:
            lc = self.loc(p)
            if self.is_secret(lc):
                return M_SECRET
            if self.covers(lc):
                return M_COVERS
        # 4. 写入
        v = _special_deny(name, core[0].text if core else "", args, cmd_bases, assigns, self, info["unset"])
        if v:
            return v
        targets = []
        for op, t, _ in sc.redirs:
            if t is None or ">" not in op or t.text.startswith(("<(", ">(")):
                continue
            if op.endswith("&") and re.match(r"^(\d+|-)$", t.text):
                continue
            targets.append((t.text, "path"))
        targets += write_targets(name, args, cmd_bases, assigns)
        if name == "cyber":
            home = assigns.get("CYBER_HOME")
            default = _real(os.environ.get("CYBER_HOME") or os.path.join(ROOT, "var"))
            if home and _real(expand_shell(home)) != default:
                targets.append((home, "dir"))
        if info["xargs"] and _is_writer(name, args):
            for p, kind in (upstream or [(b, "dir") for b in cmd_bases]):
                lc = self.loc(p)
                if kind == "dir" and lc.rel(self.research) == []:
                    return M_ROOTWIDE                     # 条目来自 research/ 根目录，可能包括防护配置
                v = self.write_violation(self.loc(os.path.join(p, NEW)) if kind == "dir" else lc, kind)
                if v:
                    return v
        for text, kind in targets:
            if unsure and not os.path.isabs(expand_shell(text, assigns)):
                return M_UNSURE
            for b in cmd_bases:
                cands = shell_candidates(text, b, assigns)
                if _has_glob(text):
                    found, wide = self.glob(text, b, assigns)
                    if wide:
                        return M_COVERS
                    cands += found
                for p in cands:
                    q = os.path.join(p, NEW) if kind == "dir" else p
                    v = self.write_violation(self.loc(q), kind)
                    if v:
                        return v
        return None

    def xargs_inputs(self, sc, info, producers, bases, assigns):
        """xargs 的参数来源：自身的 heredoc、here-string、< 输入文件与 -a 清单，以及管道上游的 heredoc 正文和
        输出文件内容的命令（cat、sort …）所读的文件。返回 ([(路径, "path")], 是否有读不到的清单)。"""
        words, missing = [], False

        def take(text, bs):
            nonlocal missing
            got = self.read_list(text, bs, assigns)
            if got is None:
                missing = True
            else:
                words.extend(got)

        for op, t, holder in sc.redirs:
            if holder and holder.get("body"):
                words += holder["body"].split()
            elif t is not None and op == "<<<":
                words += t.text.split()
            elif t is not None and op == "<":
                take(t.text, bases)
        for f in info["argfiles"]:
            take(f, bases)
        for psc, pbases in producers:
            for op, t, holder in psc.redirs:
                if holder and holder.get("body"):
                    words += holder["body"].split()
                elif t is not None and op == "<":
                    take(t.text, pbases)
            pcore, _ = _core(psc.words)
            if not pcore:
                continue
            pn = _cmd_name(pcore[0].text)
            if pn not in LIST_PRODUCERS:
                continue
            pos, _, flags = _scan(pcore[1:], VALUED.get(pn, ()))
            if pn in GREPS or pn in ("awk", "sed"):
                if pn in GREPS and any(f.startswith("--files") or f in ("--count",) or
                                       (not f.startswith("--") and any(c in "lLc" for c in f[1:])) for f in flags):
                    continue                            # grep -l / -c 输出的是文件名或计数，交给 producer_paths
                pos = pos[1:]                           # 第一个位置参数是模式或程序
            for w in pos:
                take(w.text, pbases)
        out = []
        for w in words[:5000]:
            for b in bases:
                out += [(p, "path") for p in shell_candidates(w, b, assigns)]
        return _dedupe(out), missing

    def read_list(self, text, bases, assigns):
        """读取作为参数清单的普通文件（非阻塞打开、只读前 64 KiB），返回其中的词；读不到返回 None。"""
        for b in bases:
            paths = self.glob(text, b, assigns)[0] if _has_glob(text) else shell_candidates(text, b, assigns)[:1]
            if _has_glob(text) and not paths:
                return []
            out = []
            for p in paths[:20]:
                if self.is_secret(self.loc(p)):
                    return None
                try:
                    fd = os.open(p, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
                except OSError:
                    return None
                try:
                    if not stat.S_ISREG(os.fstat(fd).st_mode):
                        return None
                    out += os.read(fd, MAX_LIST).decode("utf-8", "replace").split()
                finally:
                    os.close(fd)
            return out
        return None

    def subdirs(self, roots, bases, assigns):
        """find -execdir 会在每个匹配所在目录里执行：返回根目录及其子目录（有上限）。"""
        out = []
        for r in roots:
            for b in bases:
                top = shell_candidates(r.text, b, assigns)[0]
                for d, dirs, _ in os.walk(top):
                    out.append(d)
                    if len(out) >= MAX_GLOB:
                        return _dedupe(out)
                    tick()
        return _dedupe(out) or list(bases)

    def producer_paths(self, producers, assigns):
        """管道上游给出的 (路径, 类型)：echo/printf/cat 的参数是具体路径；find 根目录、ls 目录与无参数命令的工作目录代表其中的条目。"""
        out = []
        for psc, pbases in producers:
            core, _ = _core(psc.words)
            if not core:
                continue
            pname = _cmd_name(core[0].text)
            pos = [w for w in core[1:] if not w.text.startswith("-")]
            kind = "path" if pname in ("echo", "printf", "cat") else "dir"
            if pname == "find":
                pos = _find_roots(core[1:])
            if not pos and pname not in ("echo", "printf", "cat"):
                out += [(b, "dir") for b in pbases]
            for w in pos:
                for b in pbases:
                    for cand in _candidates(w.text):
                        out += [(p, kind) for p in shell_candidates(cand, b, assigns)]
                        if _has_glob(cand):
                            found, _ = self.glob(cand, b, assigns)
                            out += [(p, kind) for p in found]
        return _dedupe(out)


# ───────────────────────── shell 词法与语法 ─────────────────────────

class Word(object):
    __slots__ = ("text", "subs", "dynamic")

    def __init__(self, text, subs, dynamic):
        self.text, self.subs, self.dynamic = text, subs, dynamic


class Simple(object):
    __slots__ = ("words", "redirs", "conn", "pipe")

    def __init__(self, pipe):
        self.words, self.redirs, self.conn, self.pipe = [], [], "", pipe


ESC = {"n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f", "v": "\v",
       "\\": "\\", "'": "'", '"': '"', "?": "?"}


def _op_at(s, i):
    for o in OPERATORS:
        if s.startswith(o, i):
            return o
    return None


def _lex(s, i, until_close):
    """返回 (词法单元, 结束位置)。单元：("w", Word) | ("op", 运算符) | ("nl", "\\n") | ("hd", heredoc 容器)。
    until_close=True 时遇到不配对的 ')' 停止（用于 $( … ) 与 <( … )）。"""
    toks, pending, depth, n = [], [], 0, len(s)
    while i < n:
        tick()
        c = s[i]
        if c == "\n":
            toks.append(("nl", "\n"))
            i = _heredoc_bodies(s, i + 1, pending)
            pending = []
            continue
        if c in " \t\r":
            i += 1
            continue
        if c == "\\" and s.startswith("\\\n", i):
            i += 2
            continue
        if c == "#":
            j = s.find("\n", i)
            i = n if j < 0 else j
            continue
        if c in "<>" and s.startswith("(", i + 1):
            inner, j = _subst(s, i + 2)
            toks.append(("w", Word(s[i:j], [inner], True)))
            i = j
            continue
        op = _op_at(s, i)
        if op:
            if op == ")" and until_close and depth == 0:
                return toks, i + 1
            if op == "(":
                depth += 1
            elif op == ")":
                depth = max(0, depth - 1)
            toks.append(("op", op))
            i += len(op)
            if op in ("<<", "<<-"):
                while i < n and s[i] in " \t":
                    i += 1
                w, i = _read_word(s, i)
                holder = {"body": ""}
                pending.append((w.text, op == "<<-", holder))
                toks.append(("hd", holder))
            continue
        w, i = _read_word(s, i)
        toks.append(("w", w))
    return toks, n


def _heredoc_bodies(s, i, pending):
    n = len(s)
    for delim, strip, holder in pending:
        body = []
        while i < n:
            j = s.find("\n", i)
            line = s[i:] if j < 0 else s[i:j]
            i = n if j < 0 else j + 1
            if (line.lstrip("\t") if strip else line) == delim:
                break
            body.append(line)
        holder["body"] = "\n".join(body)
    return i


def _subst(s, i):
    _, j = _lex(s, i, True)
    closed = i < j <= len(s) and s[j - 1] == ")"
    return (s[i:j - 1] if closed else s[i:]), j


def _backtick_end(s, i):
    n = len(s)
    while i < n:
        if s[i] == "\\":
            i += 2
            continue
        if s[i] == "`":
            return i
        i += 1
    return n


def _arith_end(s, i):
    depth, n = 0, len(s)
    while i < n:
        if s[i] == "(":
            depth += 1
        elif s[i] == ")":
            if depth == 0 and s.startswith("))", i):
                return i + 2
            depth = max(0, depth - 1)
        i += 1
    return n


def _ansi_c(s, i):
    buf, n = [], len(s)
    while i < n:
        c = s[i]
        if c == "'":
            return "".join(buf), i + 1
        if c == "\\" and i + 1 < n:
            d = s[i + 1]
            if d in ESC:
                buf.append(ESC[d])
                i += 2
                continue
            m = None
            if d == "x":
                m = re.match(r"[0-9a-fA-F]{1,2}", s[i + 2:])
            elif d in "uU":
                m = re.match(r"[0-9a-fA-F]{1,%d}" % (4 if d == "u" else 8), s[i + 2:])
            if m:
                try:
                    buf.append(chr(int(m.group(0), 16)))
                except (ValueError, OverflowError):
                    pass
                i += 2 + len(m.group(0))
                continue
            if d in "01234567":
                m = re.match(r"[0-7]{1,3}", s[i + 1:])
                buf.append(chr(int(m.group(0), 8)))
                i += 1 + len(m.group(0))
                continue
            if d == "c" and i + 2 < n:
                buf.append(chr(ord(s[i + 2]) & 0x1F))
                i += 3
                continue
            buf.append("\\" + d)
            i += 2
            continue
        buf.append(c)
        i += 1
    return "".join(buf), n


def _dollar(s, i):
    """$…：$((…)) 算术、$(…) 命令替换、${…}、$NAME。返回 (原文, 内层命令, 新位置)。"""
    n = len(s)
    if s.startswith("$((", i):
        j = _arith_end(s, i + 3)
        return s[i:j], [], j
    if s.startswith("$(", i):
        inner, j = _subst(s, i + 2)
        return s[i:j], [inner], j
    if s.startswith("${", i):
        j = s.find("}", i + 2)
        j = n if j < 0 else j + 1
        return s[i:j], [], j
    m = re.match(r"\$([A-Za-z_][A-Za-z0-9_]*|[0-9@*#?$!-])", s[i:])
    if m:
        return m.group(0), [], i + len(m.group(0))
    return "$", [], i + 1


def _dquote(s, i):
    buf, subs, n = [], [], len(s)
    while i < n:
        c = s[i]
        if c == '"':
            return "".join(buf), subs, i + 1
        if c == "\\" and i + 1 < n and s[i + 1] in '$`"\\\n':
            if s[i + 1] != "\n":
                buf.append(s[i + 1])
            i += 2
            continue
        if c == "$":
            text, sub, i = _dollar(s, i)
            buf.append(text)
            subs += sub
            continue
        if c == "`":
            j = _backtick_end(s, i + 1)
            subs.append(s[i + 1:j])
            buf.append(s[i:j + 1])
            i = j + 1
            continue
        buf.append(c)
        i += 1
    return "".join(buf), subs, n


def _read_word(s, i):
    buf, subs, n = [], [], len(s)
    while i < n:
        c = s[i]
        if c in BREAK:
            break
        if c == "\\":
            if s.startswith("\\\n", i):
                i += 2
                continue
            if i + 1 < n:
                buf.append(s[i + 1])
            i += 2
            continue
        if c == "'":
            j = s.find("'", i + 1)
            j = n if j < 0 else j
            buf.append(s[i + 1:j])
            i = j + 1
            continue
        if c == "$" and s.startswith("$'", i):
            text, i = _ansi_c(s, i + 2)
            buf.append(text)
            continue
        if c == '"':
            text, sub, i = _dquote(s, i + 1)
            buf.append(text)
            subs += sub
            continue
        if c == "$":
            text, sub, i = _dollar(s, i)
            buf.append(text)
            subs += sub
            continue
        if c == "`":
            j = _backtick_end(s, i + 1)
            subs.append(s[i + 1:j])
            buf.append(s[i:j + 1])
            i = j + 1
            continue
        buf.append(c)
        i += 1
    text = "".join(buf)
    return Word(text, subs, bool(subs) or "$" in text), i


def _parse(toks):
    """切成简单命令（带重定向与连接符）以及子 shell 的进入/退出事件。"""
    events, box = [], {"pipe": 0}
    cur = [Simple(0)]

    def flush(conn):
        sc = cur[0]
        sc.conn = conn
        if sc.words or sc.redirs:
            events.append(("cmd", sc))
        if conn not in ("|", "|&"):
            box["pipe"] += 1
        cur[0] = Simple(box["pipe"])

    i, n = 0, len(toks)
    while i < n:
        kind, v = toks[i]
        if kind == "w":
            cur[0].words.append(v)
            i += 1
            continue
        if kind == "hd":
            i += 1
            continue
        if kind == "nl" or v in SEPARATORS:
            flush("\n" if kind == "nl" else v)
            i += 1
            continue
        if v == "(":
            flush(";")
            events.append(("push", None))
            i += 1
            continue
        if v == ")":
            flush("")
            events.append(("pop", None))
            i += 1
            continue
        if v in ("<<", "<<-"):
            holder = toks[i + 1][1] if i + 1 < n and toks[i + 1][0] == "hd" else {"body": ""}
            cur[0].redirs.append((v, None, holder))
            i += 2
            continue
        tgt = toks[i + 1][1] if i + 1 < n and toks[i + 1][0] == "w" else None
        cur[0].redirs.append((v, tgt, None))
        i += 2 if tgt is not None else 1
    flush("")
    return events


def _cmd_name(text):
    b = os.path.basename(text).casefold()
    if re.match(r"^python[0-9.]*$", b):
        return "python"
    if re.match(r"^pip[0-9.]*$", b):
        return "pip"
    return b


def _opt(a, valued, words, i):
    """解析一个选项：返回 (选项名, 值, 消耗的词数, 值前面的短选项字母)。
    支持 --k=v、--k v、-k v、-kVALUE 与 -abk VALUE（短选项簇末尾带值）。"""
    if a.startswith("--"):
        if "=" in a:
            k, v = a.split("=", 1)
            return k, v, 1, ""
        if a in valued and i + 1 < len(words):
            return a, words[i + 1].text, 2, ""
        return a, None, 1, ""
    for j in range(1, len(a)):
        o = "-" + a[j]
        if o in valued:
            rest, pre = a[j + 1:], a[1:j]
            if rest:
                return o, rest, 1, pre
            if i + 1 < len(words):
                return o, words[i + 1].text, 2, pre
            return o, None, 1, pre
    return a, None, 1, ""


def _core(words):
    """去掉前置的变量赋值、关键字与包装命令，返回 (命令及参数, 信息)。"""
    info = {"chdirs": [], "strings": [], "xargs": False, "unset": [], "argfiles": []}
    i, n = 0, len(words)
    while i < n:
        w = words[i].text
        base = os.path.basename(w)
        if ASSIGN.match(w) or w in KEYWORDS:
            i += 1
            continue
        if base not in WRAPPERS:
            break
        valued = WRAPPERS[base]
        info["xargs"] = info["xargs"] or base == "xargs"
        skip_pos = POSITIONAL_SKIP.get(base, 0)
        i += 1
        while i < n:
            a = words[i].text
            if a == "--":
                i += 1
                break
            if a.startswith("-") and len(a) > 1:
                k, v, used, _ = _opt(a, valued, words, i)
                if base == "env" and k in ("-C", "--chdir") and v:
                    info["chdirs"].append(v)
                elif base == "env" and k in ("-S", "--split-string") and v:
                    info["strings"].append(v)
                elif base == "flock" and k in ("-c", "--command") and v:
                    info["strings"].append(v)
                elif base == "env" and k in ("-u", "--unset") and v:
                    info["unset"].append(v)
                elif base == "xargs" and k in ("-a", "--arg-file") and v:
                    info["argfiles"].append(v)
                i += used
                continue
            if base == "env" and ASSIGN.match(a):
                i += 1
                continue
            if skip_pos > 0:
                skip_pos -= 1
                i += 1
                continue
            break
        if base == "watch" and i < n:
            info["strings"].append(" ".join(x.text for x in words[i:]))
            return [], info
    return words[i:], info


def _scan(args, valued=()):
    """拆成 (位置参数, {选项: [值]}, 无值选项)；参数与返回的值都是 Word。"""
    pos, vals, flags = [], {}, []
    i = 0
    while i < len(args):
        a = args[i].text
        if a == "--":
            pos += args[i + 1:]
            break
        if a.startswith("-") and a != "-":
            k, v, used, pre = _opt(a, valued, args, i)
            if v is not None:
                vals.setdefault(k, []).append(Word(v, [], "$" in v))
                if pre:
                    flags.append("-" + pre)
            else:
                flags.append(a)
            i += used
            continue
        pos.append(args[i])
        i += 1
    return pos, vals, flags


def _short(flags, letter):
    return any(f.startswith("-") and not f.startswith("--") and letter in f[1:] for f in flags)


def _vals(vals, *keys):
    return [v for k in keys for v in vals.get(k, [])]


def _pattern_words(name, args):
    """搜索模式、提交说明等“不是路径”的参数。"""
    if name in GREPS:
        pos, vals, _ = _scan(args, VALUED.get(name, ()))
        pats = _vals(vals, "-e", "--regexp")
        if not pats and not _vals(vals, "-f", "--file"):
            pats = pos[:1]
        return pats + [w for w in args if w.text in [p.text for p in pats]]
    if name == "jq":
        pos, _, _ = _scan(args)
        return pos[:1]
    if name == "cyber":                          # 研究记忆的标题、正文与标签是文字，不是路径
        pos, vals, _ = _scan(args, VALUED["cyber"])
        texts = {w.text for w in _vals(vals, "--body", "--tag", "--reason", "--note")}
        if [w.text for w in pos[:2]] == ["memory", "add"] and len(pos) > 3:
            texts.add(pos[3].text)
        return [w for w in args if w.text in texts or
                w.text.startswith(("--body=", "--tag=", "--reason=", "--note="))]
    if name == "git":
        out = []
        for i, w in enumerate(args):
            if w.text in ("-m", "--message", "--grep", "-S", "-G", "--author", "--committer") and i + 1 < len(args):
                out.append(args[i + 1])
            elif re.match(r"^(--message|--grep|--author|--committer)=", w.text) or re.match(r"^-[mSG].", w.text):
                out.append(w)
        return out
    return []


def _code_words(name, args):
    """解释器的内联代码参数（只查秘密区路径，不当作路径解析）。"""
    if name in CODE_FLAGS:
        out = []
        for i, w in enumerate(args):
            if w.text in CODE_FLAGS[name] and i + 1 < len(args):
                out.append(args[i + 1])
        return out
    if name in AWKS:
        pos, vals, _ = _scan(args, VALUED["awk"])
        prog = [] if _vals(vals, "-f") else pos[:1]
        return prog + [w for w in args if prog and w.text == prog[0].text]
    if name in ("sed", "gsed"):
        pos, vals, _ = _scan(_sed_args(args), VALUED["sed"])
        script = _vals(vals, "-e", "--expression") or pos[:1]
        return script + [w for w in args if w.text in [s.text for s in script]]
    return []


def _sed_args(args):
    """去掉 BSD sed 的独立备份后缀（-i '' 或 -i .bak）以及空参数：它们不是文件。"""
    out, skip = [], False
    for i, w in enumerate(args):
        if skip:
            skip = False
            continue
        out.append(w)
        t = w.text
        if (t == "-i" or (t.startswith("-") and not t.startswith("--") and t.endswith("i") and len(t) > 2)) \
                and i + 1 < len(args) and (args[i + 1].text == "" or re.match(r"^\.[\w~-]{1,12}$", args[i + 1].text)):
            skip = True
    return [w for w in out if w.text != ""]


def _piped_texts(producers):
    """管道上游交给下游的文字：echo/printf 的参数与上游命令的 heredoc 正文。"""
    out = []
    for psc, _ in producers:
        core, _ = _core(psc.words)
        if core and _cmd_name(core[0].text) in ("echo", "printf"):
            out.append(" ".join(w.text for w in core[1:] if not w.text.startswith("-")))
        out += [h["body"] for _, _, h in psc.redirs if h and h.get("body")]
    return out


def _is_mktemp(text, assigns):
    """cd 的目标是否就是 $(mktemp -d …) 新建的系统临时目录（直接写或经变量）。"""
    s = text
    if assigns:
        s = VAR.sub(lambda m: assigns.get(m.group(1) or m.group(2), m.group(0)), s)
    return bool(re.match(r"^\$\(\s*mktemp(\s+-d)?(\s+-t\s+[\w.-]+)?(\s+-d)?(\s+[\w.-]*X{3,}[\w.-]*)?\s*\)$", s))


def _active_venv(assigns, unset):
    """本条命令里生效的 VIRTUAL_ENV；未设或已取消时返回空字符串。"""
    if "VIRTUAL_ENV" in assigns:
        return assigns["VIRTUAL_ENV"] or ""
    if "VIRTUAL_ENV" in unset:
        return ""
    return os.environ.get("VIRTUAL_ENV") or ""


def _pip_envs(prog, bases, assigns, unset):
    """pip 实际会写入的目录：显式路径看该路径所在的环境；裸名看生效的 VIRTUAL_ENV，否则按 PATH 找到的解释器
    （其安装前缀与脚本目录）。无法确定时返回 [None]。"""
    if "/" in prog:
        return _dedupe([_real(os.path.dirname(os.path.dirname(shell_candidates(prog, b, assigns)[0])))
                        for b in bases])
    venv = _active_venv(assigns, unset)
    if venv:
        return _dedupe([_real(shell_candidates(venv, b, assigns)[0]) for b in bases])
    exe = shutil.which(prog, path=assigns.get("PATH") or os.environ.get("PATH"))
    if not exe:
        return [None]
    return _dedupe([_real(os.path.dirname(os.path.dirname(exe))), _real(os.path.dirname(exe))])


def _shell_scripts(name, args, producers):
    """sh -c / bash -lc 的脚本，以及从管道读取脚本的 shell（上游是 echo/printf 时）。"""
    if name not in SHELLS:
        return []
    i = 0
    while i < len(args):
        t = args[i].text
        if t in SHELL_VALUED:
            i += 2
            continue
        if t == "--command" or (t.startswith("-") and not t.startswith("--") and "c" in t[1:]):
            return [args[i + 1].text] if i + 1 < len(args) else []
        if t.startswith("--command="):
            return [t.split("=", 1)[1]]
        if not t.startswith(("-", "+")):
            return []                           # sh script.sh …：脚本文件，交给读取检查
        i += 1
    return _piped_texts(producers)


def _find_roots(args):
    roots = []
    for w in args:
        if w.text.startswith("-") or w.text in ("(", "!", ")"):
            break
        roots.append(w)
    return roots or [Word(".", [], False)]


def _find_exec_vectors(args):
    vecs, i = [], 0
    while i < len(args):
        if args[i].text in ("-exec", "-execdir", "-ok", "-okdir"):
            flag, j, vec = args[i].text, i + 1, []
            while j < len(args) and args[j].text not in (";", "+"):
                vec.append(args[j])
                j += 1
            if vec:
                vecs.append((flag, vec))
            i = j + 1
            continue
        i += 1
    return vecs


def _lister_roots(name, args):
    """会列出整棵目录树的命令：find、tree、ls -R、du -a。"""
    if name == "find":
        return _find_roots(args)
    if name == "tree":
        pos, _, _ = _scan(args)
        return pos or [Word(".", [], False)]
    if name in ("ls", "gls"):
        pos, _, flags = _scan(args)
        return (pos or [Word(".", [], False)]) if (_short(flags, "R") or "--recursive" in flags) else []
    if name == "du":
        pos, _, flags = _scan(args)
        return (pos or [Word(".", [], False)]) if (_short(flags, "a") or "--all" in flags) else []
    return []


def recursive_roots(name, args):
    if name not in RECURSIVE:
        return []
    pos, vals, flags = _scan(args, VALUED.get(name, ()))
    letters = RECURSIVE[name]
    if letters is not None:
        long_rec = {"--recursive", "--dereference-recursive", "--archive", "--recurse-paths"}
        if not (any(f in long_rec for f in flags) or any(_short(flags, ch) for ch in letters)
                or "recurse" in [v.text for v in _vals(vals, "-d", "--directories")]):
            return []
    if name in GREPS:
        if not _vals(vals, "-e", "--regexp", "-f", "--file"):
            pos = pos[1:]
        return pos or [Word(".", [], False)]
    return pos


def _is_writer(name, args):
    if name in ALL_ARGS or name in EDITORS or name in DEST_ONLY or name in ("mv", "ln", "dd", "patch"):
        return True
    if name in INPLACE:
        _, _, flags = _scan(_sed_args(args) if name in ("sed", "gsed") else args, VALUED.get(name, ()))
        return _short(flags, "i") or any(f.startswith("--in-place") for f in flags)
    if name in AWKS:
        return "inplace" in " ".join(w.text for w in args)
    return False


def _sed_w_targets(script):
    out = []
    for m in re.finditer(r"(?:^|[;\n{}])\s*(?:\d+|\$|/[^/]*/)?\s*[wW]\s*([^;\n}]+)", script):
        out.append(m.group(1).strip())
    for m in re.finditer(r"s(.)(?:\\.|(?!\1).)*\1(?:\\.|(?!\1).)*\1[gpIiMme0-9]*w\s*([^;\n}]+)", script):
        out.append(m.group(2).strip())
    return [x for x in out if x and x not in ("/dev/stdout", "/dev/stderr")]


def write_targets(name, args, bases, assigns):
    """命令会写入的 (路径文本, 类型)。类型 path = 写这个路径本身；dir = 在这个目录里新建文件。"""
    valued = VALUED.get(name, ())
    dot = Word(".", [], False)
    if name in ALL_ARGS or name in EDITORS:
        pos, vals, _ = _scan(args, valued)
        return [(w.text, "path") for w in pos + [v for vs in vals.values() for v in vs]]
    if name == "ln":
        pos, vals, flags = _scan(args, valued)
        tgt = _vals(vals, "-t", "--target-directory")
        dest = tgt or pos[-1:]
        srcs = pos if tgt else pos[:-1]
        out = [] if ("--symbolic" in flags or _short(flags, "s")) else [(w.text, "path") for w in srcs]
        # 硬链接与源文件共用 inode：源也算写入；目标若是目录，则在其中新建同名条目
        return out + [(d.text, "dir") for d in dest] + [
            (os.path.join(d.text, os.path.basename(s.text.rstrip("/"))), "path") for d in dest for s in srcs]
    if name in DEST_ONLY or name == "mv":
        pos, vals, flags = _scan(args, valued)
        tgt = _vals(vals, "-t", "--target-directory")
        dest = tgt or (pos[-1:] if len(pos) >= 2 else [])
        srcs = pos if tgt else pos[:-1]
        out = []
        if name == "mv" or (name in ("cp", "gcp") and ("--link" in flags or _short(flags, "l"))) or \
                (name == "rsync" and "--remove-source-files" in flags):
            out += [(w.text, "path") for w in srcs]       # 源会被移走，或与目标共用 inode
        for d in dest:
            out.append((d.text, "dir"))
            for s in srcs:
                out.append((os.path.join(d.text, os.path.basename(s.text.rstrip("/")) or "x"), "path"))
                if s.text.endswith("/") or name == "ditto":
                    for b in bases:
                        try:
                            entries = os.listdir(shell_candidates(s.text, b, assigns)[0])[:MAX_GLOB]
                        except OSError:
                            entries = []
                        out += [(os.path.join(d.text, e), "path") for e in entries]
        out += [(w.text, "path") for w in _vals(vals, "--backup-dir")]
        return out
    if name in INPLACE:
        pos, vals, flags = _scan(_sed_args(args) if name in ("sed", "gsed") else args, valued)
        script = _vals(vals, "-e", "--expression")
        out = []
        if name in ("sed", "gsed"):
            out += [(t, "path") for s in (script or pos[:1]) for t in _sed_w_targets(s.text)]
        if any(f == "--in-place" or f.startswith("--in-place=") for f in flags) or _short(flags, "i"):
            files = pos if (script or _vals(vals, "-f", "--file")) else pos[1:]
            out += [(w.text, "path") for w in files]
        return out
    if name in AWKS:
        pos, vals, _ = _scan(args, VALUED["awk"])
        if not any(v.text == "inplace" for v in _vals(vals, "-i", "--include")):
            return []
        return [(w.text, "path") for w in (pos if _vals(vals, "-f") else pos[1:])]
    if name == "dd":
        return [(w.text.split("=", 1)[1], "path") for w in args if w.text.startswith("of=")]
    if name in ("tar", "gtar", "bsdtar"):
        pos, vals, flags = _scan(args, VALUED["tar"])
        mode = "".join(f.lstrip("-") for f in flags if not f.startswith("--"))
        if args and not args[0].text.startswith("-"):
            mode += args[0].text
        out = []
        if "x" in mode or "--extract" in flags or "--get" in flags:
            out += [(w.text, "dir") for w in (_vals(vals, "-C", "--directory") or [dot])]
        if any(ch in mode for ch in "cru") or any(f in flags for f in ("--create", "--append", "--update")):
            out += [(w.text, "path") for w in _vals(vals, "-f", "--file")]
        return out
    if name == "unzip":
        _, vals, _ = _scan(args, valued)
        return [(w.text, "dir") for w in (_vals(vals, "-d") or [dot])]
    if name in ("7z", "7za"):
        pos, _, flags = _scan(args)
        sub = pos[0].text if pos else ""
        if sub in ("x", "e"):
            return [(o, "dir") for o in ([f[2:] for f in flags if f.startswith("-o") and len(f) > 2] or ["."])]
        if sub in ("a", "u", "d") and len(pos) > 1:
            return [(pos[1].text, "path")]
        return []
    if name == "zip":
        pos, _, _ = _scan(args, valued)
        return [(w.text, "path") for w in pos[:1]]
    if name == "curl":
        _, vals, flags = _scan(args, valued)
        out = [(w.text, "path") for w in _vals(vals, "-o", "--output", "-c", "--cookie-jar") if w.text != "-"]
        out += [(w.text, "dir") for w in _vals(vals, "--output-dir")]
        if (_short(flags, "O") or _short(flags, "J") or "--remote-name" in flags or "--remote-name-all" in flags) \
                and not _vals(vals, "--output-dir"):
            out.append((".", "dir"))
        return out
    if name == "wget":
        _, vals, _ = _scan(args, valued)
        out = [(w.text, "path") for w in _vals(vals, "-O", "--output-document", "-o", "--output-file", "-a",
                                                  "--append-output") if w.text != "-"]
        dirs = _vals(vals, "-P", "--directory-prefix")
        out += [(w.text, "dir") for w in dirs]
        if not dirs and not _vals(vals, "-O", "--output-document"):
            out.append((".", "dir"))
        return out
    if name == "find":
        out = [(w.text, "path") for w in _find_roots(args)] if any(w.text == "-delete" for w in args) else []
        for i, w in enumerate(args):
            if w.text in ("-fprint", "-fprint0", "-fprintf", "-fls") and i + 1 < len(args):
                out.append((args[i + 1].text, "path"))
        return out
    if name == "patch":
        pos, vals, _ = _scan(args, valued)
        out = [(w.text, "path") for w in _vals(vals, "-o", "--output", "-r", "--reject-file") + pos[:1]]
        return out + [(w.text, "dir") for w in (_vals(vals, "-d", "--directory") or [dot])]
    if name == "sort":
        _, vals, _ = _scan(args, valued)
        return [(w.text, "path") for w in _vals(vals, "-o", "--output")]
    if name in ("split", "csplit"):
        pos, vals, _ = _scan(args, ("-f", "--prefix", "-b", "-l", "-n", "-a", "-C", "-d"))
        return [(w.text, "path") for w in pos[1:2] + _vals(vals, "-f", "--prefix")] or [(".", "dir")]
    if name == "uniq":
        pos, _, _ = _scan(args, ("-f", "-s", "-w"))
        return [(w.text, "path") for w in pos[1:2]]
    if name == "git":
        return _git_targets(args)
    if name == "cyber":
        return _cyber_targets(args)
    if name == "python":
        return _python_m_targets(args)
    if name in ("npm", "pnpm", "yarn", "bun"):
        _, vals, _ = _scan(args, VALUED["npm"])
        return [(w.text, "dir") for w in _vals(vals, "--prefix", "-C", "--dir", "--cwd")]
    if name == "pip":
        return _pip_targets(args)
    if name == "uv":
        pos, vals, _ = _scan(args, VALUED["uv"])
        sub = [w.text for w in pos[:2]]
        out = [(w.text, "dir") for w in _vals(vals, "--target", "--prefix")]
        if sub[:1] == ["venv"]:
            out.append((pos[1].text if len(pos) > 1 else ".venv", "path"))
        return out
    return []


def _git_split(args):
    """去掉 git 的全局选项，返回 (子命令, 其后参数, -c 配置项, 是否带 -C/--git-dir/--work-tree)。"""
    cfg, relocated, i = [], False, 0
    while i < len(args):
        a = args[i].text
        if a in ("-c", "--config-env") and i + 1 < len(args):
            cfg.append(args[i + 1].text)
            i += 2
            continue
        if a.startswith("-c") and len(a) > 2:
            cfg.append(a[2:])
            i += 1
            continue
        if a in ("-C", "--git-dir", "--work-tree") or a.startswith(("--git-dir=", "--work-tree=", "-C")):
            relocated = True
            i += 2 if a in ("-C", "--git-dir", "--work-tree") else 1
            continue
        if a in ("--namespace", "--exec-path") and i + 1 < len(args):
            i += 2
            continue
        if a.startswith("-"):
            i += 1
            continue
        return a, args[i + 1:], cfg, relocated
    return "", [], cfg, relocated


def _git_targets(args):
    sub, rest, _, _ = _git_split(args)
    pos, vals, _ = _scan(rest, GIT_SUB_VALUED)
    dot = Word(".", [], False)
    if sub == "clone":
        return [(w.text, "dir") for w in (pos[1:2] or [dot])]
    if sub == "init":
        return [(w.text, "dir") for w in (pos[:1] or [dot])]
    if sub in ("archive", "bundle"):
        out = [(w.text, "path") for w in _vals(vals, "-o", "--output")]
        if sub == "bundle" and pos and pos[0].text == "create" and len(pos) > 1:
            out.append((pos[1].text, "path"))
        return out
    if sub == "format-patch":
        return [(w.text, "dir") for w in (_vals(vals, "-o", "--output-directory") or [dot])]
    return []


SEALED_SUBCOMMANDS = {"seal", "audit", "s06", "hidden-probe", "holdout-eval"}


def _sealed_experiment(args):
    """python -m sim2sim.experiments <子命令> 或直接运行该包的 __main__.py：子命令会读封存参数时返回 True。"""
    words = [w.text for w in args]
    for i, t in enumerate(words):
        mod, rest = None, []
        if t in ("-m", "--module") and i + 1 < len(words):
            mod, rest = words[i + 1], words[i + 2:]
        elif t.startswith("-m") and not t.startswith("--") and len(t) > 2:
            mod, rest = t[2:], words[i + 1:]
        elif t.replace("\\", "/").rstrip("/").endswith(("sim2sim/experiments/__main__.py", "sim2sim/experiments")):
            mod, rest = "sim2sim.experiments", words[i + 1:]
        if mod is not None and (mod == "sim2sim.experiments" or mod.startswith("sim2sim.experiments.")):
            subs = [x for x in rest if not x.startswith("-")]
            return bool(subs) and subs[0] in SEALED_SUBCOMMANDS
    return False


def _special_deny(name, prog, args, bases, assigns, guard, unset):
    """按命令语义直接拒绝：git 改写、共享环境改动、读取封存参数的实验入口等。"""
    if name in ("python", "uv") and _sealed_experiment(args):
        return M_SEALED
    if name == "git":
        sub, rest, cfg, relocated = _git_split(args)
        keys = [c.split("=", 1)[0] for c in cfg]
        if relocated or any(GIT_BAD_CFG.match(k) and not GIT_SAFE_CFG.match(k) for k in keys):
            return M_GIT
        if sub in GIT_READONLY:
            pos, _, flags = _scan(rest)
            first = pos[0].text if pos else None
            ok_flags = all(f in ("-v", "--verbose") for f in flags) if sub == "remote" else True
            return None if (first in GIT_READONLY[sub] and ok_flags) else M_GIT
        if sub in GIT_DENY:
            return M_GIT
        if sub == "config":
            words = [a.text for a in rest]
            plain = [w for w in words if not w.startswith("-")]
            if words[:1] in (["get"], ["list"]):
                return None
            if any(w in ("--get", "--get-all", "--get-regexp", "--get-urlmatch", "--list", "-l", "--get-color",
                         "--get-colorbool") for w in words):
                return None
            writes = {"--unset", "--unset-all", "--add", "--replace-all", "--rename-section", "--remove-section",
                      "--edit", "-e"}
            if len(plain) <= 1 and not any(w in writes for w in words):
                return None                     # git config <key>：读取
            return M_GIT
        if sub == "branch":
            _, _, flags = _scan(rest)
            bad = {"-f", "--force", "-D", "-d", "--delete", "-m", "-M", "--move", "-c", "-C", "--copy", "-u"}
            if any(f in bad or f.startswith(("--set-upstream", "--unset-upstream", "--edit", "--track")) or
                   (not f.startswith("--") and any(("-" + ch) in bad for ch in f[1:])) for f in flags):
                return M_GIT
        if sub == "tag":
            _, _, flags = _scan(rest, ("-m", "--message", "-F", "--file", "-u", "--local-user"))
            if any(f in ("-d", "--delete", "-f", "--force") or
                   (not f.startswith("--") and any(ch in "df" for ch in f[1:])) for f in flags):
                return M_GIT
        if sub in ("commit", "add"):
            pos, _, flags = _scan(rest, GIT_COMMIT_VALUED if sub == "commit" else ("--pathspec-from-file", "--chmod"))
            if sub == "commit":
                bad = {"--amend", "--all", "--include", "--interactive", "--patch"}
                letters = "aip"
            else:
                bad = {"--interactive", "--patch", "--edit"}
                letters = "ipe"
            if any(f in bad or (not f.startswith("--") and any(ch in letters for ch in f[1:])) for f in flags):
                return M_GIT
            if sub == "add" and not pos and any(f in ("-A", "--all", "-u", "--update", "--no-ignore-removal", "-f",
                                                     "--force") or (not f.startswith("--") and
                                                                    any(ch in "Auf" for ch in f[1:])) for f in flags):
                return M_GIT                    # 不带路径的 add -A / -u：会暂存整个仓库
            for w in pos:
                if w.text.startswith(":"):
                    return M_GIT                # pathspec 魔法（如 :/、:(top)）指向仓库根
                for b in bases:
                    for p in shell_candidates(w.text, b, assigns):
                        if guard.loc(p).rel(guard.research) is None:
                            return M_GIT
        return None
    if name == "pip" or (name == "python" and _python_module(args) == "pip"):
        a = args if name == "pip" else _after_module(args)
        pos, vals, flags = _scan(a, VALUED["pip"])
        sub = pos[0].text if pos else ""
        if sub in ("install", "uninstall") and not _vals(vals, "-t", "--target", "--prefix", "--root"):
            if "--user" in flags:
                lc = guard.loc(os.path.join(HOME, ".local", "bin", NEW))
                return M_VENV if guard.write_violation(lc, "dir") else None
            for env in _pip_envs(prog, bases, assigns, unset):
                if env is None or guard.write_violation(guard.loc(os.path.join(env, NEW)), "dir"):
                    return M_VENV
        return None
    if name == "uv":
        pos, vals, flags = _scan(args, VALUED["uv"])
        sub = [w.text for w in pos[:2]] + ["", ""]
        if sub[0] == "tool" and sub[1] in ("install", "upgrade", "uninstall"):
            return M_VENV
        project = sub[0] in ("add", "remove", "sync", "lock", "init", "version") or \
            (sub[0] == "run" and not ({"--no-sync", "--no-project", "--isolated", "--script"} & set(flags)))
        if project and any(_project_owner(b) for b in bases):
            return M_VENV
        if sub[0] == "pip" and sub[1] in ("install", "uninstall", "sync") and not _vals(vals, "--target", "--prefix"):
            py = _vals(vals, "--python", "-p")
            for b in bases:
                if py:                            # --python 可以给环境目录，也可以给解释器路径
                    t = shell_candidates(py[0].text, b, assigns)[0]
                    env = os.path.dirname(os.path.dirname(t)) if os.path.isfile(t) else t
                else:
                    venv = _active_venv(assigns, unset)
                    env = shell_candidates(venv, b, assigns)[0] if venv else _nearest_venv(b)
                if env is None or guard.write_violation(guard.loc(os.path.join(_real(env), NEW)), "dir"):
                    return M_VENV
        return None
    if name in ("npm", "pnpm", "yarn", "bun") and any(w.text in ("-g", "--global") for w in args):
        return M_VENV
    return None


def _project_owner(base):
    """从 base 向上找 pyproject.toml；找到且位于仓库内、research/ 之外时返回其目录。"""
    d = base
    while True:
        if os.path.isfile(os.path.join(d, "pyproject.toml")):
            rd, root, res = _real(d), _real(ROOT), _real(RESEARCH)
            inside = rd == root or (rd + os.sep).startswith(root + os.sep)
            in_research = rd == res or (rd + os.sep).startswith(res + os.sep)
            return rd if inside and not in_research else None
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def _nearest_venv(base):
    d = base
    while True:
        if os.path.isdir(os.path.join(d, ".venv")):
            return os.path.join(d, ".venv")
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def _python_module(args):
    for w in args:
        if w.text == "-m":
            i = args.index(w)
            return args[i + 1].text if i + 1 < len(args) else None
        if w.text.startswith("-m") and len(w.text) > 2:
            return w.text[2:]
        if not w.text.startswith("-"):
            return None
    return None


def _after_module(args):
    for i, w in enumerate(args):
        if w.text == "-m":
            return args[i + 2:]
        if w.text.startswith("-m") and len(w.text) > 2:
            return args[i + 1:]
    return []


def _python_m_targets(args):
    mod, rest = _python_module(args), _after_module(args)
    if mod == "venv":
        pos, _, _ = _scan(rest, ("--prompt",))
        return [(w.text, "path") for w in pos]
    if mod in ("zipfile", "tarfile"):
        txt = [w.text for w in rest]
        for flag in ("-e", "--extract"):
            if flag in txt:
                i = txt.index(flag)
                return [(txt[i + 2] if i + 2 < len(txt) else ".", "dir")]
        for flag in ("-c", "--create"):
            if flag in txt:
                i = txt.index(flag)
                return [(txt[i + 1], "path")] if i + 1 < len(txt) else []
    if mod == "pip":
        return _pip_targets(rest)
    return []


def _pip_targets(args):
    _, vals, _ = _scan(args, VALUED["pip"])
    out = [(w.text, "dir") for w in _vals(vals, "-t", "--target", "--prefix", "--root", "--src", "-d", "--dest",
                                           "-w", "--wheel-dir")]
    return out + [(w.text, "dir") for w in _vals(vals, "-e", "--editable")
                  if "://" not in w.text and not w.text.startswith("git+")]


def _cyber_targets(args):
    pos, vals, _ = _scan(args, VALUED["cyber"])
    out = [(w.text, "path") for w in _vals(vals, "--export", "--png")]
    default = _real(os.environ.get("CYBER_HOME") or os.path.join(ROOT, "var"))
    out += [(w.text, "dir") for w in _vals(vals, "--home") if _real(expand_shell(w.text)) != default]
    sub = [w.text for w in pos[:2]]
    if sub[:2] == ["schema", "export"]:
        out += [(w.text, "dir") for w in (_vals(vals, "--out") or [Word("docs/schemas", [], False)])]
    if sub[:1] == ["fixtures"]:
        out += [(w.text, "dir") for w in (_vals(vals, "--out") or [Word("fixtures/specs", [], False)])]
    return out


def _strings(obj, depth):
    if depth > MAX_NEST:
        raise ValueError("工具参数嵌套过深")
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            for s in _strings(v, depth + 1):
                yield s
    elif isinstance(obj, list):
        for v in obj:
            for s in _strings(v, depth + 1):
                yield s


# ───────────────────────── 入口 ─────────────────────────

def _deny(tool, why):
    reason, hint = why
    sys.stderr.write("研究防护拒绝 %s：%s。%s\n" % (tool, reason, (hint + "。") if hint else ""))
    return 2


def main():
    data = json.loads(sys.stdin.read())
    tool = data.get("tool_name") if isinstance(data, dict) else None
    if not isinstance(tool, str) or not tool:
        return _deny("?", ("调用描述缺少 tool_name", ""))
    inp = data.get("tool_input")
    if inp is None:
        inp = {}
    if not isinstance(inp, dict):
        return _deny(tool, ("tool_input 不是对象", ""))
    cwd = data.get("cwd") if isinstance(data.get("cwd"), str) and data.get("cwd") else os.getcwd()
    try:
        why = Guard().check(tool, inp, cwd)
    except GuardTimeout:
        why = M_COMPLEX
    return _deny(tool, why) if why else 0


if __name__ == "__main__":
    try:
        code = main()
    except Exception as exc:  # noqa: BLE001 —— 任何内部错误都按拒绝处理
        sys.stderr.write("研究防护：钩子内部错误（%s: %s），按拒绝处理。\n" % (type(exc).__name__, exc))
        code = 2
    sys.exit(code)
