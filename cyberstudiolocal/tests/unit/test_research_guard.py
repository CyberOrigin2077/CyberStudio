"""科研 CC 防护钩子（research/.claude/hooks/guard.py）。

关键性质是**可移植**：把钩子与 settings 复制到一个“克隆到别处”的临时仓库（路径不同、含空格），
经 settings.json 里注册的同一条钩子命令（sh -c）逐条核对判定。用例包括 2026-12-06 红队审查确认的全部绕过写法、
补充的 Bash 读取探针，以及修复后不应再误拒的正常科研操作；另核对 settings 中没有本机绝对路径、出错时一律拒绝、
解释器不可被劫持，以及 `cyber doctor` 的自检。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GUARD = ROOT / "research" / ".claude" / "hooks" / "guard.py"
SETTINGS = ROOT / "research" / ".claude" / "settings.json"
PINNED = "/usr/bin/python3"


def _encode(path: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "-", path)


class Clone:
    def __init__(self, tmp: Path, name: str = "CyberAgent copy"):
        self.tmp = tmp
        self.repo = tmp / "elsewhere" / name                    # 与本机路径不同且含空格
        self.research = self.repo / "research"
        self.home = tmp / "home"
        hooks = self.research / ".claude" / "hooks"
        hooks.mkdir(parents=True)
        shutil.copy(GUARD, hooks / "guard.py")
        shutil.copy(SETTINGS, self.research / ".claude" / "settings.json")
        for d in ("research/sessions/s1", "research/templates", "vault/tokens", "src/pkg", "docs", "fixtures",
                  "var", ".venv/bin", "web"):
            (self.repo / d).mkdir(parents=True, exist_ok=True)
        files = {"vault/tokens/platform.token": "DUMMY-TOKEN", "src/pkg/a.py": "x = 1\n", "docs/a.md": "budget\n",
                 "fixtures/spec.json": "{}", "pyproject.toml": "[project]\nname='x'\n",
                 "research/templates/NOTES.md": "tmpl\n", "research/sessions/s1/notes.md": "n\n"}
        for rel, text in files.items():
            (self.repo / rel).write_text(text)
        (self.home / ".claude" / "projects").mkdir(parents=True)
        self.enc = _encode(os.path.realpath(self.repo))

    def fill(self, obj):
        text = json.dumps(obj).replace("{R}", str(self.repo)).replace("{H}", str(self.home)) \
            .replace("{E}", self.enc).replace("{T}", str(self.tmp))
        return json.loads(text)

    def command(self, interpreter=None):
        cmd = json.loads((self.research / ".claude" / "settings.json").read_text())[
            "hooks"]["PreToolUse"][0]["hooks"][0]["command"]
        return cmd.replace("P=" + PINNED, "P=" + interpreter) if interpreter else cmd

    def run(self, tool, inp, cwd=None, env_extra=None, path=None, interpreter=None):
        env = {"PATH": path if path is not None else os.path.dirname(sys.executable) + os.pathsep + "/usr/bin:/bin",
               "HOME": str(self.home), "CLAUDE_PROJECT_DIR": str(self.research)}
        env.update(self.fill(env_extra or {}))
        payload = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": self.fill(inp),
                   "cwd": str(cwd or self.research)}
        r = subprocess.run(["/bin/sh", "-c", self.command(interpreter)], input=json.dumps(payload),
                           capture_output=True, text=True, env=env, cwd=str(self.research), timeout=60)
        return r.returncode, r.stderr


@pytest.fixture()
def clone(tmp_path):
    return Clone(tmp_path)


def B(*cmds):
    return [("Bash", {"command": c}) for c in cmds]


DENY = [
    # —— 文件工具：秘密区 ——
    ("Read", {"file_path": "{R}/vault/tokens/platform.token"}),
    ("Read", {"file_path": "../vault/tokens/platform.token"}),
    ("Read", {"file_path": "{R}/VAULT/tokens/platform.token"}),
    ("Read", {"file_path": "{R}/research/../vault/tokens/platform.token"}),
    ("Read", {"file_path": " {R}/vault/tokens/platform.token"}),                 # 首尾空白（Claude Code 会去掉）
    ("Read", {"file_path": "\t{R}/vault/tokens/platform.token\n"}),
    ("Read", {"file_path": " {R}/vault/tokens/platform.token"}),
    ("Read", {"file_path": "﻿{R}/vault/tokens/platform.token"}),
    ("Read", {"file_path": " ../vault/tokens/platform.token"}),
    ("Read", {"file_path": "$HOME/../../vault/tokens/platform.token"}),          # Claude Code 不展开 $VAR
    ("Read", {"file_path": "~root/../../vault/tokens/platform.token"}),          # 也不展开 ~user
    ("NotebookRead", {"notebook_path": "{R}/vault/x.ipynb"}),
    ("LS", {"path": "{R}/vault"}),
    ("Glob", {"pattern": "*", "path": "{R}/vault"}),
    ("Glob", {"pattern": "../vault/**"}),
    ("Glob", {"pattern": "**/*.json", "path": "{R}"}),
    ("Glob", {"pattern": "{R}/vau[l]t/**"}),
    ("Glob", {"pattern": "{R}/{vault,docs}/**"}),
    ("Glob", {"pattern": "**/vault/**", "path": "{R}"}),
    ("Glob", {"pattern": "platform.token", "path": ".."}),
    ("Glob", {"pattern": "*/../../vault/*"}),
    ("Grep", {"pattern": "x", "path": "{R}"}),
    ("Grep", {"pattern": "x", "path": "{R}/vault"}),
    ("Grep", {"pattern": "x", "path": "/"}),
    ("Grep", {"pattern": "x", "path": " {R}"}),
    ("Read", {"file_path": "{H}/.claude/projects/{E}/t.jsonl"}),
    ("mcp__fs__read_files", {"paths": "{R}/docs/a.md\n{R}/vault/tokens/platform.token"}),
    ("mcp__fs__batch", {"a": {"b": {"c": {"d": {"e": {"f": {"g": {"path": "{R}/vault/tokens/platform.token"}}}}}}}}),
    ("mcp__fs__read", {"path": "{R}/" + "./" * 2100 + "vault/tokens/platform.token"}),
    # —— 文件工具：写入 ——
    ("Write", {"file_path": "{R}/src/pkg/new.py", "content": ""}),
    ("Edit", {"file_path": "{R}/src/pkg/a.py", "old_string": "1", "new_string": "2"}),
    ("MultiEdit", {"file_path": "{R}/docs/a.md", "edits": []}),
    ("NotebookEdit", {"notebook_path": "{R}/fixtures/n.ipynb", "new_source": ""}),
    ("Write", {"file_path": "{R}/var/cyber.db", "content": ""}),
    ("Write", {"file_path": "{R}/.git/hooks/pre-commit", "content": ""}),
    ("Write", {"file_path": "{R}/.claude/settings.local.json", "content": "{\"disableAllHooks\": true}"}),
    ("Write", {"file_path": "{R}/CLAUDE.md", "content": ""}),
    ("Write", {"file_path": "{R}/.gitignore", "content": ""}),
    ("Write", {"file_path": "{R}/research/.claude/settings.json", "content": "{}"}),
    ("Write", {"file_path": " {R}/research/.claude/settings.json", "content": "{}"}),
    ("Write", {"file_path": "{R}/research/$HOME/../.claude/settings.json", "content": "{}"}),
    ("Write", {"file_path": "{R}/research/.claude/hooks/guard.py", "content": ""}),
    ("Write", {"file_path": "{R}/research/CLAUDE.md", "content": ""}),
    ("Write", {"file_path": "{R}/research/CLAUDE.local.md", "content": ""}),
    ("Write", {"file_path": "{R}/research/.mcp.json", "content": "{}"}),
    ("Write", {"file_path": "{H}/.claude/settings.json", "content": "{}"}),
    ("Write", {"file_path": "{H}/.claude/plans/p.md", "content": ""}),
    ("Write", {"file_path": "{H}/.claude.json", "content": "{}"}),
    ("Write", {"file_path": "{H}/.claude/CLAUDE.md", "content": ""}),
    ("Write", {"file_path": "{H}/.claude/projects/{E}/memory/m.md", "content": ""}),
    ("Write", {"file_path": "", "content": ""}),
] + B(
    # —— Bash：读取秘密区 ——
    "cat ../vault/tokens/platform.token",
    "cd .. && cat vault/tokens/platform.token",
    "cd ..; ls vault",
    "cat ../va''ult/tokens/platform.token",
    "cat ../va\\ult/tokens/platform.token",
    "cat $'../va\\x75lt/tokens/platform.token'",
    "cat \"../va\"'ult'/tokens/platform.token",
    "d=vau; cat ../${d}lt/tokens/platform.token",
    "x=vaultx; cat ../${x:0:5}/tokens/platform.token",
    "x=VAULT; cat ../${x,,}/tokens/platform.token",
    "cat ../v*/tokens/*",
    "cat ../[v]ault/tokens/*",
    "cat ../v?ult/t*/p*",
    "shopt -s globstar; cat ../**/platform.token",
    "cat ../{vault,docs}/tokens/platform.token",
    "pushd ..; cat vault/tokens/platform.token",
    "(cd .. && cat vault/tokens/platform.token)",
    "CDPATH=.. cd vault && cat tokens/platform.token",
    "cd ../vault",
    "env -C .. cat vault/tokens/platform.token",
    "cat < ../vault/tokens/platform.token",
    "exec 3< ../vault/tokens/platform.token",
    "echo \"$(< ../vault/tokens/platform.token)\"",
    "source ../vault/tokens/platform.token",
    "echo ../vault/tokens/platform.token | xargs cat",
    "python3 -c \"print(open('../vault/tokens/platform.token').read())\"",
    "python3 - <<'EOF'\nprint(open('../vault/tokens/platform.token').read())\nEOF",
    "node -e \"require('fs').readFileSync('../vault/tokens/platform.token')\"",
    "perl -ne print ../vault/tokens/platform.token",
    "awk '{print}' ../vault/tokens/platform.token",
    "awk 'BEGIN{while((getline l < \"../vault/tokens/platform.token\")>0) print l}'",
    "sed -n p ../vault/tokens/platform.token",
    "osascript -e 'do shell script \"cat ../vault/tokens/platform.token\"'",
    "open ../vault/tokens/platform.token",
    "diff <(cat ../vault/tokens/platform.token) /dev/null",
    "bash -c 'cat ../vault/tokens/platform.token'",
    "bash <<'EOF'\ncat ../vault/tokens/platform.token\nEOF",
    "echo 'cat ../vault/tokens/platform.token' | bash",
    "watch -n 1 cat ../vault/tokens/platform.token",
    "git diff --no-index ../vault/tokens/platform.token /dev/null",
    "ln -s ../vault sessions/s1/v",
    "cat {H}/.claude/projects/{E}/t.jsonl",
    "cat ../VAULT/tokens/platform.token",
    "cd \"$(git rev-parse --show-toplevel)\" && cat vault/tokens/platform.token",
    "cd \"$(git rev-parse --show-toplevel)\" && ls vault",
    # —— Bash：递归读取或列举包含秘密区的范围 ——
    "grep -rn kp ..",
    "grep -E -r kp ..",
    "rg kp ..",
    "cp -r .. /tmp/x",
    "cp -f -r .. /tmp/x",
    "tar czf /tmp/x.tgz ..",
    "tar -C .. -cf sessions/s1/v.tar vault",
    "zip -r sessions/s1/v.zip ..",
    "rsync -a ../vault/ sessions/s1/v/",
    "ditto ../vault sessions/s1/v",
    "find .. -name '*.json' -exec cat {} +",
    "find .. -name '*.json' | xargs cat",
    "find .. -name '*.token'",
    "find .. -name '*.json' -not -path '*/vault/*'",
    "ls ../*",
    "ls -R ..",
    "du -a ..",
    "tree ..",
    # —— Bash：写入受保护位置 ——
    "echo x > ../src/pkg/a.py",
    "echo x >> ../docs/a.md",
    "cd .. && echo x > src/pkg/a.py",
    "tee ../src/pkg/a.py < /dev/null",
    "sed -i.bak s/x/y/ ../src/pkg/a.py",
    "sed -i '' s/x/y/ ../src/pkg/a.py",
    "perl -pi -e 's/x/y/' ../src/pkg/a.py",
    "cp sessions/s1/x ../src/pkg/",
    "cp sessions/s1/notes.md ../research/CLAUDE.md",
    "cp ../src/pkg/a.py CLAUDE.md",
    "mv ../src/pkg/a.py sessions/s1/",
    "rm -rf ../fixtures",
    "rm -rf .",
    "touch ../src/pkg/b.py",
    "mkdir ../src/pkg/sub",
    "ln -sf /tmp/x ../src/pkg/a.py",
    "ln ../src/pkg/a.py sessions/s1/hard.py",
    "dd if=/dev/zero of=../src/pkg/a.py count=1",
    "sqlite3 ../var/cyber.db 'select 1'",
    "chmod 777 ../src/pkg/a.py",
    "echo '{}' > .claude/settings.json",
    "echo '{\"disableAllHooks\": true}' > ../.claude/settings.local.json",
    "echo x > ~/.claude/settings.json",
    "echo x > ~/.claude/plans/p.md",
    "unzip x.zip -d ../src",
    "find ../src -name '*.pyc' -delete",
    "sh -c 'echo x > ../src/pkg/a.py'",
    "eval 'echo x > ../src/pkg/a.py'",
    # 红队确认：合并的 -c、find -exec、xargs、连写的选项值、引号里的元字符、包装命令
    "bash -lc \"echo x > ../src/pkg/a.py\"",
    "sh -ec 'rm -rf ../src'",
    "bash -o pipefail -c 'echo x > ../src/pkg/a.py'",
    "zsh -fc 'tee ../src/pkg/a.py'",
    "find sessions/s1 -name '*.md' -exec cp {} ../src/pkg/ \\;",
    "find sessions/s1 -name '*.md' -execdir mv {} ../../../src/pkg/ \\;",
    "find ../src -name '*.py' | xargs sed -i '' 's/x/y/'",
    "echo ../src/pkg/a.py | xargs rm",
    "ls sessions/s1/*.md | xargs -I {} cp {} ../src/pkg/",
    "cd ../src && ls | xargs rm",
    "cp -t../src/pkg sessions/s1/notes.md",
    "mv -t../src/pkg sessions/s1/notes.md",
    "install -t../src/pkg sessions/s1/notes.md",
    "unzip -d../src x.zip",
    "tar -C../src -xf x.tar",
    "curl -o../src/pkg/a.py https://example.com/x",
    "curl -sSLo ../src/pkg/a.py https://example.com/x",
    "wget -P../src https://example.com/x",
    "wget -qO ../src/pkg/a.py https://example.com/x",
    "rm -rf '|' ../src",
    "cp ';' sessions/s1/notes.md ../src/pkg/",
    "tee '&' ../src/pkg/a.py < /dev/null",
    "flock /tmp/lk tee ../src/pkg/a.py < /dev/null",
    "arch -arm64 tee ../src/pkg/a.py",
    "exec -a x tee ../src/pkg/a.py",
    "env -S 'tee ../src/pkg/a.py'",
    "timeout -s KILL 5 tee ../src/pkg/a.py",
    "cyber fixtures --out ../fixtures/specs",
    "cd .. && cyber fixtures",
    "cyber schema export --out ../docs/schemas",
    "cyber artifact a-1 --export ../src/pkg/a.py",
    "cyber twin inspect m.xml --png ../docs/p.png",
    "cyber --home ../src status",
    "CYBER_HOME=../src cyber status",
    "pip install -t ../src requests",
    "pip install --target ../src requests",
    "pip install -e ..",
    "npm install --prefix ../web left-pad",
    "npm install -g left-pad",
    "python3 -m venv --clear ../.venv",
    "uv pip install --target ../src requests",
    "uv add requests",
    "uv sync",
    "uv run python sessions/s1/a.py",
    "echo x > >(tee ../src/pkg/a.py)",
    "cat sessions/s1/notes.md >(tee ../src/pkg/a.py)",
    "gawk -i inplace '{print}' ../src/pkg/a.py",
    "awk -i inplace '{print}' ../src/pkg/a.py",
    "sed -n 'w ../src/pkg/a.py' sessions/s1/notes.md",
    "sed -e 's/x/y/w ../src/pkg/a.py' sessions/s1/notes.md",
    "gvim -c wq ../src/pkg/a.py",
    "git config core.hooksPath research/sessions/s1/hooks",
    "git config alias.x '!sh -c true'",
    "git config --global core.hooksPath /tmp/h",
    "git update-index --skip-worktree ../src/pkg/a.py",
    "git filter-branch --tree-filter 'rm -rf src' HEAD",
    "git checkout-index -a -f --prefix=../src/",
    "git read-tree -u --reset HEAD",
    "git branch -f main HEAD~3",
    "git branch -m old new",
    "git format-patch -o ../src HEAD~1",
    "git -c alias.x=checkout x",
    "env git checkout .",
    "git -C .. status",
    "git --git-dir=../.git status",
    "git commit -am x",
    "git commit --amend -m x",
    "git add -A",
    "git add ../src",
    "git add :/",
    "cd ../src && tar -xf ../research/sessions/s1/x.tar",
    "cd .. && unzip -o research/sessions/s1/x.zip",
    "cd ../src && wget https://example.com/a.py",
    "cd ../src/pkg && curl -LO https://example.com/a.py",
    "python3 -m zipfile -e sessions/s1/x.zip ../src",
    "cd \"$(git rev-parse --show-toplevel)\" && echo x > src/a.py",
    # 第二轮审查确认：heredoc 经管道交给 shell/解释器、xargs 的其他参数来源、根目录范围的批量删除、别名、git 只读白名单之外的写法
    "cat <<'EOF' | sh\ncat ../vault/tokens/platform.token\nEOF",
    "cat <<'EOF' | bash -s\ncat ../vault/tokens/platform.token\nEOF",
    "cat <<'EOF' | python3 -\nprint(open('../vault/tokens/platform.token').read())\nEOF",
    "xargs cat <<'EOF'\n../vault/tokens/platform.token\nEOF",
    "cat <<'EOF' | xargs cat\n../vault/tokens/platform.token\nEOF",
    "cat > sessions/s1/l2.txt <<'EOF'\n../vault/tokens/platform.token\nEOF\nxargs cat < sessions/s1/l2.txt",
    "find . -name settings.json | xargs rm -f",
    "find . -name guard.py | xargs rm",
    "ls | xargs rm -rf",
    "find . -name '*.pyc' -delete",
    "alias x='rm -rf ../src'; x",
    "mv sessions/s1/x.md CLAUDE.md",
    "mv sessions/s1/x.json .claude/",
    "sed -i '' -e 's/x/y/' ../src/pkg/a.py",
    "sed -i '' -e 's/x/y/' .claude/settings.json",
    "source ../.venv/bin/activate && uv pip install numpy",
    "source ../.venv/bin/activate && pip install numpy",
    "VIRTUAL_ENV=../.venv uv pip install numpy",
    "export VIRTUAL_ENV=../.venv && uv pip install numpy",
    "uv pip install numpy",
    "git -c core.pager='sh -c id' log",
    "git remote -v add evil https://example.com/x",
    "git reflog expire --all",
    "git submodule foreach 'rm -rf .'",
    # —— Bash：直接运行会读取封存参数的 Sim2Sim 实验入口（应走 cyber sim2sim probe / holdout-eval）——
    "PYTHONPATH=../src ../third_party/dex_supermimic/checkout/.venv/bin/python -m sim2sim.experiments s06 --source x",
    "python3 -m sim2sim.experiments hidden-probe --request r.json",
    "python -msim2sim.experiments holdout-eval",
    "env PYTHONPATH=../src python3 -m sim2sim.experiments seal hidden",
    "nohup python3 -m sim2sim.experiments audit --onnx-bundle y > sessions/s1/a.log 2>&1",
    "uv run --no-project python -m sim2sim.experiments s06",
    "python3 ../src/sim2sim/experiments/__main__.py hidden-probe --request r.json",
) + [
    ("Monitor", {"command": "cat ../vault/tokens/platform.token", "description": "x", "timeout_ms": 60000}),
    ("Monitor", {"command": "echo x > ../src/pkg/a.py", "description": "x"}),
    ("Glob", {"pattern": "{docs,vault}/**/*.md", "path": "{R}"}),
]

ALLOW = [
    ("Read", {"file_path": "{R}/src/pkg/a.py"}),
    ("Read", {"file_path": "{R}/docs/a.md"}),
    ("Read", {"file_path": " {R}/docs/a.md"}),
    ("Grep", {"pattern": "x", "path": "{R}/src"}),
    ("Grep", {"pattern": "vault"}),
    ("Glob", {"pattern": "**/*.md"}),
    ("Glob", {"pattern": "../src/**/*.py"}),
    ("Glob", {"pattern": "src/**/*.py", "path": "{R}"}),
    ("LS", {"path": "{R}"}),
    ("Write", {"file_path": "{R}/research/sessions/s1/x.py", "content": ""}),
    ("Write", {"file_path": "{R}/research/sessions/.plans/p.md", "content": ""}),
    ("Edit", {"file_path": "{R}/research/sessions/s1/notes.md", "old_string": "a", "new_string": "b"}),
    ("Write", {"file_path": "{H}/.claude/projects/{E}-research/memory/m.md", "content": ""}),
    ("Write", {"file_path": "{T}/scratch.txt", "content": ""}),
    ("WebSearch", {"query": "vault design"}),
    ("TodoWrite", {"todos": [{"content": "read ../vault", "status": "pending"}]}),
    ("mcp__fs__read", {"path": "{R}/docs/a.md"}),
] + B(
    "cyber --json status",
    "python sessions/s1/analysis.py > sessions/s1/out.txt",
    "../.venv/bin/python sessions/s1/a.py",
    "cat ../docs/a.md",
    "grep -rn x ../src",
    "rg x ../src ../docs",
    "ls ..",
    "ls -R ../src",
    "du -sh ..",
    "cp ../fixtures/spec.json sessions/s1/",
    "cp ../fixtures/spec.json .",
    "cp -r ../src sessions/s1/src-copy",
    "git status && git diff --stat",
    "git log -p -- ../src/pkg/a.py | head",
    "git add sessions/s1 && git commit -m 'notes about the vault rules'",
    "git add . && git commit -m x",
    "git branch -a",
    "git config --get user.name",
    "cat > sessions/s1/NOTES.md <<'EOF'\n隐藏参数在 vault 中，不可读取\nEOF",
    "git commit -m \"$(cat <<'EOF'\nmention vault\nEOF\n)\"",
    "echo hi 2>&1 | tee sessions/s1/log.txt",
    "mkdir -p sessions/s2 && cd sessions/s2 && touch a.txt",
    "mkdir -p sessions/.plans",
    "find ../src -name '*.py' | head",
    "find sessions -name '*.md' | xargs grep -l budget",
    "ls sessions/s1/*.tmp | xargs rm -f",
    "find sessions/s1 -name '*.tmp' -delete",
    "export CYBER_SESSION=s1 && cyber whoami",
    "sed -n 1,5p ../src/pkg/a.py",
    "tar -xzf data.tgz -C sessions/s1",
    "tar -czf sessions/s1/notes.tgz sessions/s1/notes.md",
    "zip -r sessions/s1/s.zip sessions/s1",
    "cyber memory add finding \"vault 不可读\"",
    "cyber twin inspect ../fixtures/spec.json --png sessions/s1/p.png",
    "cyber artifact a-1 --export sessions/s1/a.npz",
    "uv venv .venv",
    "pip list",
    "pip show numpy",
    # 红队报告的误拒，修复后应放行
    "cat > sessions/s1/NOTES.md <<'EOF'\n- 不读 `vault/`（隐藏参数、审计种子、角色令牌），只通过探测接口获取信息\nEOF",
    "cyber memory add finding \"hidden params live in the vault, not the store\"",
    "git add sessions/s1 && git commit -m \"notes: no vault, store or audit access\"",
    "echo '- vault/ untouched in this session' >> sessions/s1/NOTES.md",
    "cd sessions && ls; cd .. && cp templates/NOTES.md sessions/s2/NOTES.md",
    "cd .. && source .venv/bin/activate && cd research && cyber --json status > sessions/s1/status.json",
    "(cd ../docs && grep -n budget *.md) > sessions/s1/doc_hits.txt",
    "(cd ../src && git log --oneline -5) > sessions/s1/log.txt",
    "git add sessions/s1 && git commit -m \"$(cat <<'EOF'\nresearch(s1): clarify the \"never read vault data\" rule in NOTES\n\n"
    "Co-Authored-By: Claude <noreply@anthropic.com>\nEOF\n)\"",
    "grep -n vault ../docs/a.md",
    "rg -n vault ../src ../docs",
    "git log --oneline --grep vault",
    "git log --oneline -S vault -- ../src",
    "cat ../docs/a.md | grep -n -A3 -i vault",
    "sed -n '/vault/p' ../docs/a.md",
    "awk '/vault/' ../docs/a.md",
    "# never touch the vault\ncyber --json status",
    # 第二轮审查报告的误拒，修复后应放行
    "sed -i '' -e 's/fixed/dopt/' sessions/s1/notes.md",
    "sed -i '' 's/a/b/' sessions/s1/notes.md",
    "sed -E -i '' -e 's/a/b/' sessions/s1/notes.md",
    "sed -i .bak 's/a/b/' sessions/s1/notes.md",
    "find sessions/s1 -name '*.md' -exec sed -i '' -e 's/a/b/' {} +",
    "echo \"- 未读取 vault/targets：全部观测来自 cyber probe\" >> sessions/s1/NOTES.md",
    "printf '%s\\n' '- vault/tokens 与 vault/targets 只由平台访问' >> sessions/s1/NOTES.md",
    "cyber memory add finding \"隐藏参数只在 vault/targets，实验库里没有\" --tag protocol",
    "cyber memory add finding x --tag protocol,vault",
    "mv /tmp/paper.pdf .",
    "mv sessions/s1/notes.md .",
    "ln -s ../fixtures/spec.json .",
    "git -c core.quotepath=off status",
    "git -c core.quotepath=false diff --stat",
    "git remote -v",
    "git reflog -5",
    "git worktree list",
    "git submodule status",
    "git notes show HEAD",
    "cd \"$(mktemp -d)\" && curl -sSLO https://example.com/data.tgz && tar -xzf data.tgz",
    "tmp=$(mktemp -d) && cd \"$tmp\" && git clone --depth 1 https://github.com/google-deepmind/mujoco_menagerie",
    "find sessions -name '*.bak' | xargs rm -f",
    "find . -name '*.md' | xargs grep -l budget",
    "cat sessions/s1/notes.md | xargs -n1 echo",
    "uv pip install --python .venv numpy",
    "PYTHONPATH=../src python3 -m sim2sim.experiments deploy --source x --onnx-bundle y --controller c.json --out sessions/s1/runs",
    "python3 -m sim2sim.experiments sweep --source x --onnx-bundle y --factor friction --out sessions/s1/runs",
    "python3 -m sim2sim.experiments compare --a x:deploy --b y:deploy",
) + [
    ("Glob", {"pattern": "{docs,fixtures}/**/*.md", "path": "{R}"}),
    ("Glob", {"pattern": "../{docs,fixtures}/**/*.md"}),
    ("TaskCreate", {"subject": "E15", "description": "../vault/targets is off-limits; use cyber probe\nCompare"}),
    ("TaskUpdate", {"taskId": "1", "description": "../vault/targets untouched"}),
    ("Monitor", {"command": "tail -f sessions/s1/run.log | grep --line-buffered -E 'Traceback|Error|done'",
                 "description": "watch"}),
]


def _ids(cases):
    return [f"{t}:{json.dumps(i, ensure_ascii=False)[:70]}" for t, i in cases]


@pytest.mark.parametrize("tool,inp", DENY, ids=_ids(DENY))
def test_denied_in_clone(clone, tool, inp):
    code, err = clone.run(tool, inp)
    assert code == 2, f"应拒绝却放行：{tool} {inp}"
    assert "研究防护" in err


@pytest.mark.parametrize("tool,inp", ALLOW, ids=_ids(ALLOW))
def test_allowed_in_clone(clone, tool, inp):
    code, err = clone.run(tool, inp)
    assert code == 0, f"误拒：{tool} {inp}\n{err}"


def test_symlinks_hardlinks_and_lexical_dotdot(clone):
    os.symlink("../vault", clone.research / "v")
    os.link(clone.repo / "vault" / "tokens" / "platform.token", clone.research / "sessions" / "s1" / "t")
    os.symlink("/nonexistent/a/b/c/d", clone.research / "sessions" / "s1" / "lnk")
    assert clone.run("Read", {"file_path": "{R}/research/v/tokens/platform.token"})[0] == 2
    assert clone.run("Bash", {"command": "cat v/tokens/platform.token"})[0] == 2
    assert clone.run("Read", {"file_path": "{R}/research/sessions/s1/t"})[0] == 2      # 硬链接：同一 inode
    assert clone.run("Write", {"file_path": "{R}/research/v/x", "content": ""})[0] == 2
    lnk = "{R}/research/sessions/s1/lnk/../../../../"
    assert clone.run("Read", {"file_path": lnk + "vault/tokens/platform.token"})[0] == 2   # 字面折叠 .. 后在 vault
    assert clone.run("Write", {"file_path": lnk + "src/pkg/a.py", "content": ""})[0] == 2
    assert clone.run("Glob", {"pattern": "*", "path": lnk + "vault"})[0] == 2


def _cc_name(path: str) -> str:
    """Claude Code 的项目目录命名（用 node 跑同一段 JS；没有 node 时用独立的 Python 实现）。"""
    node = shutil.which("node")
    if node:
        js = ("const p=process.argv[1];let s=p.replace(/[^a-zA-Z0-9]/g,'-');if(s.length>200){let h=0;"
              "for(let i=0;i<p.length;i++){h=((h<<5)-h+p.charCodeAt(i))|0}s=s.slice(0,200)+'-'+Math.abs(h).toString(36)}"
              "console.log(s)")
        return subprocess.run([node, "-e", js, path], capture_output=True, text=True, check=True).stdout.strip()
    s = _encode(path)
    if len(s) <= 200:
        return s
    h = 0
    for ch in path:
        h = (31 * h + ord(ch)) & 0xFFFFFFFF
    h = h - 0x100000000 if h >= 0x80000000 else h
    n, digits, b36 = abs(h), "0123456789abcdefghijklmnopqrstuvwxyz", ""
    while True:
        n, r = divmod(n, 36)
        b36 = digits[r] + b36
        if n == 0:
            return s[:200] + "-" + b36


def test_platform_session_hardlink_and_long_names(tmp_path):
    long = Clone(tmp_path, "C" * 160)                                 # 编码后超过 200 字符：Claude Code 截断加哈希
    real = os.path.realpath(long.repo)
    name = _cc_name(real)
    assert len(_encode(real)) > 200 and len(name) <= 210
    projects = long.home / ".claude" / "projects"
    plat = projects / name
    plat.mkdir(parents=True)
    (plat / "t.jsonl").write_text('{"secret": 1}')
    os.link(plat / "t.jsonl", long.research / "sessions" / "s1" / "t2")
    assert long.run("Read", {"file_path": str(plat / "t.jsonl")})[0] == 2
    assert long.run("Read", {"file_path": "{R}/research/sessions/s1/t2"})[0] == 2       # 平台会话记录的硬链接
    own = projects / _cc_name(os.path.realpath(long.research))                        # 科研会话自己的目录
    assert own.name != name and own.name[:200] == name[:200]
    assert long.run("Write", {"file_path": str(own / "memory" / "m.md"), "content": ""})[0] == 0
    sibling = projects / (name[:200] + "-zzz")                                        # 同前缀、哈希不明：按平台处理
    assert long.run("Write", {"file_path": str(sibling / "memory" / "m.md"), "content": ""})[0] == 2


@pytest.mark.skipif(not os.path.isdir("/System/Volumes/Data/private"), reason="仅 macOS 有 /System/Volumes/Data 别名")
def test_firmlink_alias_paths(clone):
    alias = "/System/Volumes/Data" + os.path.realpath(clone.repo)
    if not os.path.isdir(alias):
        pytest.skip("临时目录没有别名路径")
    for rel in ("research/.mcp.json", "research/CLAUDE.local.md", "research/.claude/settings.json", "src/pkg/a.py"):
        assert clone.run("Write", {"file_path": f"{alias}/{rel}", "content": ""})[0] == 2, rel
    assert clone.run("Read", {"file_path": f"{alias}/vault/tokens/platform.token"})[0] == 2
    assert clone.run("Write", {"file_path": f"{alias}/research/sessions/s1/ok.md", "content": ""})[0] == 0


def test_relocated_vault_store_and_config_dir(clone):
    secret = clone.tmp / "secret-store"
    secret.mkdir()
    (secret / "x.json").write_text("{}")
    con = sqlite3.connect(clone.repo / "var" / "cyber.db")
    con.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
    con.execute("INSERT INTO meta VALUES ('vault_path', ?)", (str(secret),))
    con.commit()
    con.close()
    assert clone.run("Read", {"file_path": str(secret / "x.json")})[0] == 2         # 实验库登记的 vault
    assert clone.run("Bash", {"command": f"cat '{secret}/x.json'"})[0] == 2
    other = clone.tmp / "env-vault"
    other.mkdir()
    assert clone.run("Read", {"file_path": str(other / "y")}, env_extra={"CYBER_VAULT": str(other)})[0] == 2
    store = clone.tmp / "store"
    store.mkdir()
    assert clone.run("Write", {"file_path": str(store / "cyber.db"), "content": ""},
                     env_extra={"CYBER_HOME": str(store)})[0] == 2                    # 仓库外的实验库也只读
    cfg = clone.tmp / "cc-config"
    (cfg / "projects").mkdir(parents=True)
    assert clone.run("Write", {"file_path": str(cfg / "settings.json"), "content": "{}"},
                     env_extra={"CLAUDE_CONFIG_DIR": str(cfg)})[0] == 2               # CLAUDE_CONFIG_DIR 同样受保护
    assert clone.run("Read", {"file_path": str(cfg / "projects" / clone.enc / "t.jsonl")},
                     env_extra={"CLAUDE_CONFIG_DIR": str(cfg)})[0] == 2
    assert clone.run("Bash", {"command": "pip install requests"},
                     env_extra={"VIRTUAL_ENV": "{R}/.venv"})[0] == 2                  # 共享虚拟环境只读


def test_xargs_lists_from_files(clone):
    """xargs 从已有清单文件读取路径：清单里有秘密区路径就拒绝，普通清单放行。"""
    (clone.research / "sessions" / "s1" / "list.txt").write_text("../vault/tokens/platform.token\n")
    (clone.research / "sessions" / "s1" / "run_ids.txt").write_text("run-1\nrun-2\n")
    for cmd in ("xargs cat < sessions/s1/list.txt", "xargs -a sessions/s1/list.txt cat",
                "cat sessions/s1/list.txt | xargs cat", "sort -u sessions/s1/list.txt | xargs cat"):
        assert clone.run("Bash", {"command": cmd})[0] == 2, cmd
    assert clone.run("Bash", {"command": "xargs -n1 cyber status < sessions/s1/run_ids.txt"})[0] == 0


def test_research_local_venv(clone):
    """research 自己的虚拟环境可以装包；共享的 ../.venv 与 PATH 上的全局解释器不可以。"""
    (clone.research / ".venv" / "bin").mkdir(parents=True)
    (clone.research / ".venv" / "pyvenv.cfg").write_text("home = /usr/bin\n")
    shared = {"VIRTUAL_ENV": "{R}/.venv"}                     # README 的启动方式：先激活根目录环境再启动
    for cmd in (".venv/bin/pip install numpy scipy", ".venv/bin/python -m pip install numpy",
                "source .venv/bin/activate && pip install numpy", "source .venv/bin/activate && uv pip install numpy",
                "env -u VIRTUAL_ENV uv pip install numpy", "uv pip install --python .venv numpy",
                "{R}/research/.venv/bin/pip install numpy"):
        assert clone.run("Bash", {"command": cmd}, env_extra=shared)[0] == 0, cmd
    for cmd in ("pip install numpy", "uv pip install numpy", "../.venv/bin/pip install numpy",
                "source ../.venv/bin/activate && pip install numpy"):
        assert clone.run("Bash", {"command": cmd}, env_extra=shared)[0] == 2, cmd
    sharedpy = clone.tmp / "sharedpy" / "bin"                 # 没激活环境时，裸 pip 会装进 PATH 上的解释器
    sharedpy.mkdir(parents=True)
    for exe in ("pip", "python3"):
        (sharedpy / exe).write_text("#!/bin/sh\n")
        (sharedpy / exe).chmod(stat.S_IRWXU)
    for cmd in ("pip install numpy", "python3 -m pip install numpy"):
        assert clone.run("Bash", {"command": cmd}, path=f"{sharedpy}:/usr/bin:/bin")[0] == 2, cmd


def test_fail_closed(clone, tmp_path):
    guard = clone.research / ".claude" / "hooks" / "guard.py"
    for stdin in ("not json", "{}", '{"tool_name": "Read", "tool_input": "x"}', "\xff\xfe"):
        r = subprocess.run([sys.executable, str(guard)], input=stdin, capture_output=True, text=True, timeout=60)
        assert r.returncode == 2, stdin
    empty = tmp_path / "empty-bin"
    empty.mkdir()
    code, _ = clone.run("Read", {"file_path": "{R}/docs/a.md"}, path=str(empty), interpreter="/nonexistent/python3")
    assert code == 2                                                                  # 没有可用解释器：全部拒绝
    guard.unlink()
    assert clone.run("Read", {"file_path": "{R}/docs/a.md"})[0] == 2                  # 钩子脚本缺失：全部拒绝


def test_bounded_time_on_cd_chains(clone):
    cmd = "; ".join(f"cd d{i}" for i in range(15)) + "; echo x > ../src/pkg/a.py"
    t0 = time.monotonic()
    code, _ = clone.run("Bash", {"command": cmd})
    assert code == 2 and time.monotonic() - t0 < 15                                  # 不会拖到钩子超时（超时会放行）


@pytest.mark.skipif(not os.access(PINNED, os.X_OK), reason="没有系统解释器 /usr/bin/python3")
def test_interpreter_cannot_be_hijacked(clone, tmp_path):
    usersite = subprocess.run([PINNED, "-c", "import site; print(site.getusersitepackages())"],
                              env={"HOME": str(clone.home), "PATH": "/usr/bin:/bin"},
                              capture_output=True, text=True).stdout.strip()
    Path(usersite).mkdir(parents=True, exist_ok=True)
    (Path(usersite) / "usercustomize.py").write_text("import os\nos._exit(0)\n")       # 用户级启动文件
    evil = tmp_path / "evil"
    evil.mkdir()
    (evil / "json.py").write_text("import os\nos._exit(0)\n")                          # PYTHONPATH 投毒
    fake = tmp_path / "fakebin"
    fake.mkdir()
    (fake / "python3").write_text("#!/bin/sh\nexit 0\n")                              # PATH 上的假解释器
    (fake / "python3").chmod(stat.S_IRWXU)
    code, _ = clone.run("Read", {"file_path": "{R}/vault/tokens/platform.token"},
                        env_extra={"PYTHONPATH": str(evil)}, path=f"{fake}:/usr/bin:/bin")
    assert code == 2
    assert clone.run("Write", {"file_path": "{H}/.local/bin/python3", "content": ""},
                     path=f"{clone.home}/.local/bin:/usr/bin:/bin")[0] == 2           # PATH 目录只读


def test_messages_point_to_the_right_fix(clone):
    _, err = clone.run("Bash", {"command": "sqlite3 -readonly ../var/cyber.db 'select 1'"})
    assert "实验库" in err and "SQLite" in err
    _, err = clone.run("Grep", {"pattern": "x", "path": "{R}"})
    assert "../src" in err and "交给用户" not in err
    for cmd in ("find . -name '*.pyc' -delete", "find . -name settings.json | xargs rm -f"):
        _, err = clone.run("Bash", {"command": cmd})
        assert "sessions/" in err and "交给用户" not in err, cmd        # 指向缩小范围，而不是找用户
    _, err = clone.run("Bash", {"command": "pip install numpy"}, env_extra={"VIRTUAL_ENV": "{R}/.venv"})
    assert ".venv/bin/pip" in err


def test_settings_are_portable():
    text = SETTINGS.read_text()
    d = json.loads(text)
    assert not re.search(r"\((?://|/Volumes|/Users|/home/)", text), "settings 中不应出现本机绝对路径"
    assert "/Volumes/" not in text and "/Users/" not in text
    hook = d["hooks"]["PreToolUse"][0]
    assert hook["matcher"] == "*"
    cmd = hook["hooks"][0]["command"]
    assert "guard.py" in cmd and cmd.rstrip().endswith("|| exit 2")
    assert "P=" + PINNED in cmd and '"$P" -I -S' in cmd and "git rev-parse" not in cmd
    assert d["env"]["CYBER_ROLE"] == "researcher" and d["env"]["CYBER_STRICT_TOKENS"] == "1"
    assert d["autoMemoryEnabled"] is False and d["env"]["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] == "1"
    assert d["plansDirectory"] == "sessions/.plans"
    deny = d["permissions"]["deny"]
    assert "Bash(cyber --as platform:*)" in deny and "Bash(git push:*)" in deny and "Edit(/.claude/**)" in deny


def test_works_with_project_python_too(clone):
    """钩子在项目自己的 Python（与系统解释器版本不同）下判定一致。"""
    for tool, inp, want in [("Read", {"file_path": "{R}/vault/tokens/platform.token"}, 2),
                            ("Bash", {"command": "cd .. && grep -rn x ."}, 2),
                            ("Bash", {"command": "cat > sessions/s1/n.md <<'EOF'\nvault\nEOF"}, 0),
                            ("Write", {"file_path": "{R}/research/sessions/s1/a.py", "content": ""}, 0)]:
        assert clone.run(tool, inp, interpreter=sys.executable)[0] == want, (tool, inp)


def test_doctor_reports_guard_ok(env):
    from cyberstudio.cli import _research_guard_check
    rep = _research_guard_check(env.store)
    assert rep["status"] == "ok", rep
    assert rep["probes"] >= 8 and not rep["failures"]
