"""``./remote``: run the agent's own commands on the training server the user picked.

Claude Code / Codex stay on the user's computer; nothing on the server needs their login. The workspace is
mirrored with rsync to ``<作业目录的上级>/openlab-v1/ws-<会话>/`` (inputs link to the already synced
``inputs-<素材摘要>``; large files, pulled runs and host settings stay local). Each ``run`` starts one
detached command there (setsid + nohup + timeout, ``nice``), with its own directory
``runs-<会话>/<名字>/`` holding ``command.sh``, ``run.log``, ``exit_code``, ``out/`` and the GPUs it got.

No limit on how many runs, cores or GPUs. Only three things are enforced, none of them a method choice:
GPUs are taken only when idle (no process, almost no memory) and locked so our own runs never share one;
every run's wall time counts against the server time the user authorised, and a run that does not fit
is refused with a hint to extend it; every run is an attempt record (``attempts.py``) that is closed with
exit code, cost and pulled files when the run ends. ``report`` attaches the agent's own results and curves.

Server time has one account per session, ``ledger``: the terminal grant plus the user's ``extend`` grants,
minus platform jobs (studio_lab) and ``./remote`` runs. Both sides reserve from it and settle at actual
time when a job or run ends; ``booking`` keeps a reservation on one side from racing one on the other.

``run --step/--segment/--phenomenon`` mark where on the recommended route the run sits (research_run.flow prints
the step's exit checks and colleagues' similar phenomena after the launch); ``report`` with a ``first_failure``
names the action segments it belongs to. Hints only: neither changes what is run or accepted.

SSH reuses one master connection and retries dropped connections (``cyberstudio.ops.jobs.Remote``), so
every remote script here is safe to run twice.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import sys
import time

from . import env as E, attempts as A, research_run as R

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,47}")
GPUS = re.compile(r"none|auto|auto:[1-8]|[0-9]{1,2}(,[0-9]{1,2}){0,7}")
PUSH_EXCLUDE = ("/inputs/", "/results/", "/remote-runs/", "/.claude/", "/.codex/", "/role-config/", "/research",
                "/remote", "/.studio-roles-ready", "/.research-md.sha256", "/tmp/", "__pycache__/", ".git/", "*.pyc")
PUSH_MAX = 20 << 20            # bytes per pushed file; bigger data goes with push-media or is made on the server
PULL_MB = 50                    # files a finished run brings back by itself; ./remote pull --max-mb for more
IDLE_MIB = 500                  # a GPU counts as idle below this much memory and with no compute process
HOURS = 2.
WAKE = ("end", "none")
REPORT = {"result", "curves", "method", "method_detail", "control_source", "evidence", "note", "config", "seeds",
          "task", "title", "extra"}
DONE = ("finished", "failed", "stopped")
BOOKKEEPING = {"pid", "timeout.pid", "started", "finished", "exit_code", "exit.tmp", "gpu", "gpu_locks", "stopped"}


def q(s):
    return shlex.quote(str(s))


# ---------------------------------------------------------------------- server-time ledger
def _state(sid):
    return E.home() / "remote" / sid


def grants(sid):
    """Extra server time the user granted in the terminal (``extend``), one line per grant."""
    f = _state(sid) / "grants.jsonl"
    return [json.loads(x) for x in f.read_text().splitlines() if x.strip()] if f.is_file() else []


def run_records(sid):
    folder = _state(sid) / "runs"
    return [E.read(f) for f in sorted(folder.glob("*.json"), key=lambda f: f.stat().st_mtime)] if folder.is_dir() else []


def held(jobs):
    """Seconds platform jobs hold: the settled time once a job ended (GPU queueing excluded), the reservation until then."""
    return sum(int(j.get("seconds", j.get("reserved_seconds", 0)) or 0) for j in jobs)


def ledger(sid, granted, jobs):
    """The session's one server-time account. ``granted`` is the terminal grant, ``jobs`` the platform jobs
    (``run.json`` gpu.jobs). ./remote runs count their wall time once ended and their --hours until then."""
    extended = sum(int(x["seconds"]) for x in grants(sid))
    remote = sum(int(r.get("wall_s") or 0) if r["status"] in DONE else int(r["reserved_s"]) for r in run_records(sid))
    platform = held(jobs)
    total = int(granted or 0) + extended
    return dict(authorized_s=total, granted_s=int(granted or 0), extended_s=extended, platform_s=platform,
                remote_s=remote, remaining_s=max(0, total - platform - remote))


def booking(sid):
    """Held while a reservation is checked and written, by ./remote run and by studio_lab submit alike."""
    return E.locked(_state(sid) / "ledger")


def short(sid, money, asked, hint):
    """The refusal both sides give when a reservation does not fit."""
    return (f"本次授权的服务器时间剩 {money['remaining_s']} 秒（授权 {money['authorized_s']} 秒，其中终端延长 {money['extended_s']}；"
            f"平台作业 {money['platform_s']}，./remote 运行 {money['remote_s']}，进行中的按预留计），不够这次申请的 {asked} 秒。"
            f"{hint}或请用户在终端延长：cyberstudio studio research-lab extend {sid} --minutes N")


class Lab:
    """One research session's view of the server: mirror, runs, budget and the local run records."""

    def __init__(self, sid, *, setup, cfg, ws, remote=None, kit=None):
        from .selection import SESSION
        if not SESSION.fullmatch(sid):raise ValueError("实验会话编号无效")
        self.sid, self.setup, self.cfg, self.ws, self.kit = sid, setup, cfg, Path(ws), kit
        self.base = str(Path(cfg["work"]).parent / "openlab-v1")      # same root as lab_transport.runtime
        self.mirror = f"{self.base}/ws-{sid}"
        self.runs = f"{self.base}/runs-{sid}"
        self.inputs = f"{self.base}/inputs-{setup['kit'][:12]}"
        self.state = _state(sid)
        if remote is None:
            from cyberstudio.ops.jobs import Remote
            remote = Remote(cfg["host"])
        self.remote = remote

    @classmethod
    def load(cls, sid, remote=None):
        from .selection import read
        from .gpu_remote import profile, _digest
        from .lab_workspace import area
        setup = read(sid)
        if not setup or not setup.get("fresh"):raise ValueError("找不到这次研究的配置")
        cfg = profile()
        if _digest(cfg) != setup["profile_digest"]:raise ValueError("服务器配置与本次授权不一致，请在终端重新选择")
        return cls(sid, setup=setup, cfg=cfg, ws=area(sid), remote=remote, kit=E.package())

    # ------------------------------------------------------------------ local records
    def _file(self, name):
        if not NAME.fullmatch(name or ""):raise ValueError("运行名只能用字母、数字、点、下划线和连字符，最长 48 个字符")
        return self.state / "runs" / (name + ".json")

    def records(self):
        return run_records(self.sid)

    def record(self, name):
        f = self._file(name)
        if not f.is_file():raise ValueError(f"没有名为 {name} 的运行，先看 ./remote status")
        return E.read(f)

    def save(self, rec):
        E.write(self._file(rec["name"]), rec)

    # ------------------------------------------------------------------ budget
    def extensions(self):
        return grants(self.sid)

    def platform_jobs(self):
        from .selection import read
        run = (read(self.sid) or {}).get("active_run")
        if not run:return []
        file = E.run_path(run) / "run.json"
        return E.read(file).get("gpu", {}).get("jobs", []) if file.is_file() else []

    def budget(self):
        return ledger(self.sid, self.setup.get("gpu_seconds"), self.platform_jobs())

    def _fit(self, hours):
        """Seconds this run reserves, or a refusal. Without --hours: the default cap or what is left."""
        money = self.budget()
        left = money["remaining_s"]
        seconds = int(hours * 3600) if hours else int(min(HOURS * 3600, left))
        if left < 60 or seconds > left:
            raise ValueError(short(self.sid, money, seconds, "可以减小 --hours，"))
        return seconds

    # ------------------------------------------------------------------ server side
    def ensure_inputs(self, force=False):
        """Inputs synced incrementally once per kit (lab_transport.provision), plus the server's size."""
        info_file = self.state / "server.json"
        local = E.sha(Path(self.kit) / "kit.json") if self.kit else None
        if info_file.is_file() and not force:
            info = E.read(info_file)
            if info.get("kit_sha256") == local:return info
        out = self.remote.must(f"""S={q(self.inputs)}
if [ -f "$S/kit.json" ]; then echo "KIT $( (sha256sum "$S/kit.json" 2>/dev/null || shasum -a 256 "$S/kit.json") | cut -d' ' -f1)"; else echo "KIT none"; fi
echo "CORES $(getconf _NPROCESSORS_ONLN)"
echo "MEM $(awk '/MemTotal/ {{print int($2/1048576)}}' /proc/meminfo 2>/dev/null)"
echo "GPUS $(nvidia-smi --query-gpu=index --format=csv,noheader 2>/dev/null | wc -l | tr -d ' ')"
""", what="检查服务器素材")
        info = dict(line.split(" ", 1) for line in out.strip().splitlines() if " " in line)
        if local and info.get("KIT") != local:
            from .lab_transport import provision
            provision(Path(self.kit), self.cfg)
        doc = dict(kit_sha256=local, host=self.cfg["host"], cores=int(info.get("CORES") or 0) or None,
                   mem_gb=int(info.get("MEM") or 0) or None, gpus=int(info.get("GPUS") or 0), checked=E.stamp())
        E.write(info_file, doc)
        return doc

    def push(self):
        self.remote.must(f"mkdir -p {q(self.mirror)}/inputs {q(self.mirror)}/.studio/studio_session {q(self.runs)}",
                         what="准备服务器工作区")
        self.remote._rsync([f"--max-size={PUSH_MAX}", *[f"--exclude={e}" for e in PUSH_EXCLUDE],
                            str(self.ws) + "/", self.remote._loc(self.mirror + "/")], 1800)
        # The workspace's studio.py imports studio_session; ship its pure-Python modules alongside.
        self.remote._rsync(["--include=*.py", "--exclude=*", str(E.HERE) + "/",
                            self.remote._loc(self.mirror + "/.studio/studio_session/")], 600)
        self.remote.must(f"""S={q(self.inputs)}; W={q(self.mirror)}/inputs
if [ ! -f "$S/kit.json" ]; then echo "服务器上还没有本次素材 $S" >&2; exit 3; fi
for f in "$S"/*; do ln -sfn "$f" "$W/$(basename "$f")"; done""", what="连接服务器素材")
        return self.mirror

    def push_media(self, files=()):
        names = list(files) or [f"inputs/{self.setup['task']}-ego.mp4"]
        paths = []
        for n in names:
            p = (self.ws / n).resolve()
            if not p.is_file() or not p.is_relative_to((self.ws / "inputs").resolve()):
                raise ValueError(f"{n} 不在工作区 inputs/ 里")
            paths.append(str(p))
        self.remote.must(f"mkdir -p {q(self.mirror)}/inputs", what="准备服务器工作区")
        self.remote._rsync([*paths, self.remote._loc(self.mirror + "/inputs/")], 3600)
        return [os.path.basename(p) for p in paths]

    def _launch_script(self, name, command, gpus, seconds, meta):
        run = f"{self.runs}/{name}"
        locks = f"{self.base}/locks"
        python_dir = str(Path(self.cfg["python"]).parent)
        wrapper = f"""cd {q(run)}
echo $$ > pid
date +%s > started
export CUDA_VISIBLE_DEVICES="$(cat gpu)" STUDIO_RUN_NAME={q(name)} STUDIO_RUN_DIR={q(run)} STUDIO_RUN_OUT={q(run)}/out
export STUDIO_INPUTS={q(self.mirror)}/inputs TMPDIR={q(run)}/tmp TMP={q(run)}/tmp TEMP={q(run)}/tmp MPLCONFIGDIR={q(run)}/tmp
export XDG_CACHE_HOME={q(run)}/tmp PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PATH={q(python_dir)}:"$PATH"
export PYTHONPATH={q(self.mirror)}/.studio:{q(self.mirror)}:{q(self.base)}/deps${{PYTHONPATH:+:$PYTHONPATH}}
export CYBERSTUDIO_WHERE=server CYBERSTUDIO_ROOM={q(run)}/.studio-room
nice -n 10 timeout --kill-after=30s {int(seconds)} bash {q(run)}/command.sh &
t=$!
echo "$t" > {q(run)}/timeout.pid
wait "$t"
rc=$?
cd {q(run)}
date +%s > finished
echo "$rc" > exit.tmp && mv exit.tmp exit_code
if [ -f gpu_locks ]; then while read -r L; do rm -rf "$L"; done < gpu_locks; fi
"""
        reserve = "" if gpus == "none" else f"""REQ={q(gpus)}; LOCKS={q(locks)}; mkdir -p "$LOCKS"; now=$(date +%s)
for L in "$LOCKS"/gpu*; do
  [ -d "$L" ] || continue
  r=$(cat "$L/run" 2>/dev/null || true); ts=$(cat "$L/ts" 2>/dev/null || echo 0)
  if [ -z "$r" ] || [ -f "$r/exit_code" ]; then rm -rf "$L"; continue; fi
  if [ -s "$r/pid" ]; then kill -0 "$(cat "$r/pid")" 2>/dev/null || rm -rf "$L"; continue; fi
  [ $((now - ts)) -gt 300 ] && rm -rf "$L"
done
if ! command -v nvidia-smi >/dev/null 2>&1; then echo "服务器上没有 nvidia-smi，不能分配显卡" >&2; cd / && rm -rf "$RUN"; exit 75; fi
busy=$(nvidia-smi --query-compute-apps=gpu_uuid --format=csv,noheader 2>/dev/null | tr -d ' ')
idle=""
while IFS=, read -r i u m; do
  i=$(echo $i); u=$(echo $u); m=$(echo $m)
  [ -n "$i" ] || continue
  if [ -n "$u" ] && printf '%s\\n' "$busy" | grep -qx "$u"; then continue; fi
  [ "${{m:-0}}" -lt {IDLE_MIB} ] && [ ! -d "$LOCKS/gpu$i" ] && idle="$idle $i"
done <<EOF
$(nvidia-smi --query-gpu=index,uuid,memory.used --format=csv,noheader,nounits 2>/dev/null)
EOF
case "$REQ" in
  auto) n=1; cand=$idle ;;
  auto:*) n=${{REQ#auto:}}; cand=$idle ;;
  *) cand=$(echo "$REQ" | tr , ' '); n=$(echo $cand | wc -w)
     for g in $cand; do case " $idle " in *" $g "*) ;; *) echo "显卡 $g 不空闲或已被本平台的运行占用；空闲的卡：${{idle:- 无}}" >&2; cd / && rm -rf "$RUN"; exit 75 ;; esac; done ;;
esac
got=""; k=0
for g in $cand; do
  [ $k -ge $n ] && break
  if mkdir "$LOCKS/gpu$g" 2>/dev/null; then echo "$RUN" > "$LOCKS/gpu$g/run"; echo "$now" > "$LOCKS/gpu$g/ts"; echo "$LOCKS/gpu$g" >> gpu_locks; got="$got $g"; k=$((k+1)); fi
done
if [ $k -lt $n ]; then
  if [ -f gpu_locks ]; then while read -r L; do rm -rf "$L"; done < gpu_locks; fi
  echo "空闲显卡不够：要 $n 张，现在空闲且没有被本平台运行占用的是 ${{idle:- 无}}" >&2; cd / && rm -rf "$RUN"; exit 75
fi
echo $got | tr ' ' ',' > gpu"""
        body = base64.b64encode(command.encode()).decode()
        info = base64.b64encode(json.dumps(meta, ensure_ascii=False).encode()).decode()
        return f"""RUN={q(run)}
if [ -s "$RUN/pid" ]; then echo "GPU $(cat "$RUN/gpu")"; exit 0; fi
if [ -d "$RUN" ] && [ ! -f "$RUN/claim.{meta['attempt']}" ]; then echo "服务器上已有同名运行 {name}，请换一个 --name" >&2; exit 74; fi
mkdir -p "$RUN/out" "$RUN/tmp" "$RUN/.studio-room" && cd "$RUN" && touch "claim.{meta['attempt']}"
printf %s {body} | base64 -d > command.sh
printf %s {info} | base64 -d > meta.json
if [ ! -f gpu ]; then
{reserve or ': > gpu'}
fi
# The command runs in its own directory: workspace entries are linked in, whatever it writes stays with the run.
for f in {q(self.mirror)}/*; do [ -e "$f" ] || continue; b=$(basename "$f"); [ -e "$b" ] || [ -L "$b" ] || ln -s "$f" "$b"; done
if mkdir launched 2>/dev/null; then
  setsid -f nohup bash -c {q(wrapper)} > run.log 2>&1 < /dev/null
fi
for i in $(seq 1 100); do if [ -s pid ]; then echo "GPU $(cat gpu)"; exit 0; fi; sleep 0.1; done
echo "运行已启动，但没等到它报出进程号" >&2; exit 76
"""

    def run(self, command, *, name=None, gpus="none", hours=None, method=None, reason=None, source=None,
            evidence=None, wake="end", step=None, segment=None, phenomenon=None):
        args = list(command)
        if args[:1] == ["--"]:args = args[1:]
        if not args:raise ValueError("请在 -- 后面写要在服务器上执行的命令，例如 ./remote run -- python search.py")
        if not GPUS.fullmatch(gpus):raise ValueError("--gpus 只能是 none、auto、auto:N 或卡号列表如 0,1")
        if wake not in WAKE:raise ValueError("--wake 只能是 end 或 none")
        if hours is not None and not 0 < hours <= 24 * 30:raise ValueError("--hours 要大于 0")
        declared = method is not None
        method = method or "other"
        if method not in A.METHODS:raise ValueError("--method 只能是 " + "/".join(A.METHODS))
        main = R.entry(args, self.ws)
        stem = re.sub(r"[^A-Za-z0-9_.-]+", "-", Path(main).stem if main else args[0].split("/")[-1]).strip("-.") or "run"
        name = name or f"r{len(self.records()) + 1:02d}-{stem}"[:48]
        if self._file(name).exists():raise ValueError(f"已经有名为 {name} 的运行，换一个 --name")
        self._fit(hours)                     # refuse early, before the push
        self.ensure_inputs()
        self.push()
        run_dir = f"{self.runs}/{name}"
        # Checked again and written under the ledger lock, so a platform job cannot take the same seconds meanwhile.
        with booking(self.sid):
            if self._file(name).exists():raise ValueError(f"已经有名为 {name} 的运行，换一个 --name")
            seconds = self._fit(hours)
            fields = dict(where="server", method=method, command=shlex.join(args), scripts=R.digests(self.ws, main),
                          title=name, reason=reason, evidence=evidence or R.evidence(method, "server"),
                          remote_run=dict(host=self.cfg["host"], name=name, dir=run_dir, gpus_request=gpus,
                                          timeout_s=seconds, wake=wake))
            if source:fields["control_source"] = source
            for key, value in (("step", step), ("segment", segment), ("phenomenon", phenomenon)):
                if value:fields[key] = value
            if not declared:fields["note"] = "未声明方法类别"
            fields, notes = A.clean_route(fields)
            aid = A.start(**{k: v for k, v in fields.items() if v is not None})
            script = shlex.join(args) + "\n"
            meta = dict(attempt=aid, session=self.sid, name=name, method=method, reason=reason, timeout_s=seconds, at=E.stamp())
            try:
                out = self.remote.must(self._launch_script(name, script, gpus, seconds, meta), what="启动服务器运行")
            except Exception as exc:
                A.update(aid, status="failed", note="没有启动：" + str(exc)[-400:])
                raise
            got = out.strip().splitlines()[-1].partition("GPU ")[2].strip() if out.strip() else ""
            ids = [g for g in got.split(",") if g]
            rec = dict(name=name, attempt=aid, dir=run_dir, command=shlex.join(args), method=method, reason=reason,
                       gpus=ids, reserved_s=seconds, wake=wake, status="running", started=E.stamp(), t0=time.time(),
                       seen=False, notified=False)
            self.save(rec)
        A.update(aid, remote_run=fields["remote_run"] | dict(gpus=ids))
        return rec | dict(route=dict((k, fields[k]) for k in ("step", "segment", "phenomenon") if k in fields), route_notes=notes)

    def _remote_rows(self):
        out = self.remote.must(f"""cd {q(self.runs)} 2>/dev/null || {{ echo "NOW $(date +%s)"; exit 0; }}
for d in */; do
  d=${{d%/}}; [ -f "$d/meta.json" ] || continue
  if [ -f "$d/exit_code" ]; then st=done
  elif [ -s "$d/pid" ] && kill -0 "$(cat "$d/pid")" 2>/dev/null; then st=running
  elif [ -s "$d/pid" ]; then st=lost
  else st=starting; fi
  printf 'RUN\\t%s\\t%s\\t%s\\t%s\\t%s\\t%s\\t%s\\n' "$d" "$st" "$(cat "$d/exit_code" 2>/dev/null)" "$(cat "$d/started" 2>/dev/null)" "$(cat "$d/finished" 2>/dev/null)" "$(cat "$d/gpu" 2>/dev/null)" "$( [ -f "$d/stopped" ] && echo stopped)"
done
echo "NOW $(date +%s)"
""", what="查询服务器运行")
        rows, now = {}, None
        for line in out.splitlines():
            if line.startswith("NOW "):now = int(line.split()[1])
            elif line.startswith("RUN\t"):
                _, name, st, code, began, ended, gpu, stop = (line.split("\t") + [""] * 8)[:8]
                rows[name] = dict(state=st, exit_code=int(code) if code.strip().lstrip("-").isdigit() else None,
                                  started=int(began) if began.strip().isdigit() else None,
                                  finished=int(ended) if ended.strip().isdigit() else None,
                                  gpus=[g for g in gpu.split(",") if g], stopped=bool(stop))
        return rows, now or int(time.time())

    def refresh(self, *, pull=True, max_mb=PULL_MB):
        """Look at every run still open; close the attempts of those that ended. Returns all run records."""
        with E.locked(self.state):
            open_runs = [r for r in self.records() if r["status"] not in DONE]
            if not open_runs:return self.records()
            rows, now = self._remote_rows()
            for rec in open_runs:
                row = rows.get(rec["name"])
                if row and row["state"] == "running":
                    rec.update(wall_s=now - row["started"] if row["started"] else 0)
                    self.save(rec)
                    continue
                if (not row or row["state"] == "starting") and time.time() - rec.get("t0", 0) < 300:
                    continue
                self._close(rec, row, now, pull=pull, max_mb=max_mb)
            return self.records()

    def _close(self, rec, row, now, *, pull, max_mb):
        row = row or dict(state="missing", exit_code=None, started=None, finished=None, gpus=rec.get("gpus", []), stopped=False)
        began = row["started"]
        wall = max(0, (row["finished"] or now) - began) if began else 0
        code = row["exit_code"]
        if row["stopped"] or rec.get("stop_requested"):status = "stopped"
        elif code == 0:status = "finished"
        else:status = "failed"
        note = {"lost": "运行进程已不在，没有退出码（服务器重启或被系统结束）", "missing": "服务器上找不到这次运行的目录",
                "starting": "启动后一直没有报出进程号"}.get(row["state"])
        if code == 124:note = f"超过 --hours 设定的 {rec['reserved_s']} 秒，被 timeout 结束"
        elif code == 137 and status != "stopped":note = "被强制结束（SIGKILL）"
        gpus = row["gpus"] or rec.get("gpus", [])
        cost = dict(wall_s=wall, gpu_ids=gpus, gpu_seconds=wall * len(gpus), reserved_s=rec["reserved_s"])
        rec.update(status=status, exit_code=code, wall_s=wall, gpus=gpus, closed=E.stamp())
        fields = dict(status=status, cost=cost, **({"exit_code": code} if code is not None else {}),
                      **({"note": note} if note else {}))
        if pull and row["state"] != "missing":
            try:
                fields["artifacts"] = self._pull(rec, max_mb)
            except Exception as exc:          # a failed pull never leaves the attempt open
                fields["note"] = ((note + "；") if note else "") + "结果没有自动拉回：" + str(exc)[-200:]
        self.save(rec)
        A.update(rec["attempt"], **fields)
        if fields.get("artifacts"):self.adopt(rec)

    def adopt(self, rec):
        """Attempts the command recorded on the server (studio.record, lab_search) join the local record,
        as children of the run, with curve paths made relative to the workspace."""
        dest = self.ws / "remote-runs" / rec["name"]
        found = {a["id"]: a for a in A.load(dest / ".studio-room") if a.get("id", "").startswith("att-") and a["id"] != "att-unreadable"}
        for f in dest.rglob("attempt.json"):
            try:
                doc = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(doc, dict) and str(doc.get("id", "")).startswith("att-"):
                found.setdefault(doc["id"], {k: v for k, v in doc.items() if k != "recorded"})
        known = {a["id"] for a in A.load()}
        adopted = []
        for aid, doc in found.items():
            if aid in known or aid == rec["attempt"]:continue
            body = {k: v for k, v in doc.items() if k in A.FIELDS and k not in ("job_id", "verdict")}   # platform-only fields
            body.update(where="server", parent=body.get("parent") or rec["attempt"],
                        remote_run=dict(name=rec["name"], dir=rec["dir"]))
            body.setdefault("method", rec.get("method") or "other")
            if body.get("status") in (None, "running"):
                body.update(status=rec["status"] if rec["status"] in DONE else "stopped", note=(body.get("note") or "") + "（随服务器运行结束）")
            curves = []
            for c in body.get("curves") or []:
                path = Path(str(c.get("path", "")))
                if not path.is_absolute():path = Path("remote-runs") / rec["name"] / path
                curves.append(dict(c, path=str(path)))
            if curves:body["curves"] = curves
            try:
                A.start(**body)
                adopted.append(aid)
            except ValueError as exc:
                A.update(rec["attempt"], note=f"服务器上的记录 {aid} 没能并入：{str(exc)[:160]}")
        return adopted

    def _pull(self, rec, max_mb):
        dest = self.ws / "remote-runs" / rec["name"]
        dest.mkdir(parents=True, exist_ok=True)
        self.remote._rsync([f"--max-size={int(max_mb) << 20}", "--exclude=/tmp/", "--exclude=__pycache__/",
                            "--exclude=/launched/", "--exclude=claim.*", self.remote._loc(rec["dir"] + "/"), str(dest) + "/"], 3600)
        for link in [x for x in dest.rglob("*") if x.is_symlink()]:
            link.unlink()          # links back into the server workspace mean nothing here
        listing = self.remote.must(f"cd {q(rec['dir'])} && find . -type f ! -path './tmp/*' -exec wc -c {{}} + 2>/dev/null || true",
                                   what="列出运行产物")
        files, skipped = {}, []
        for line in listing.splitlines():
            size, _, rel = line.strip().partition(" ")
            rel = rel.strip()
            if not size.isdigit() or not rel.startswith("./"):continue
            rel = rel[2:]
            local = dest / rel
            if rel in BOOKKEEPING or rel.startswith(("claim.", "launched/")):continue
            if local.is_file() and local.stat().st_size == int(size):
                if len(files) < 300:files[rel] = dict(sha256=E.sha(local), bytes=int(size))
            else:
                skipped.append(dict(path=rel, bytes=int(size)))
        rec.update(pulled=str(dest.relative_to(self.ws)), skipped=skipped[:50])
        return dict(pulled_to=str(dest.relative_to(self.ws)), files=files, not_pulled=skipped[:50],
                    note=f"大于 {max_mb} MB 的文件留在服务器，./remote pull {rec['name']} --max-mb N 可取回" if skipped else None)

    def pull(self, name, max_mb=200):
        with E.locked(self.state):
            rec = self.record(name)
            arts = self._pull(rec, max_mb)
            rec["seen"] = True
            self.save(rec)
        A.update(rec["attempt"], artifacts=arts)
        return arts

    def logs(self, name, tail=60):
        rec = self.record(name)
        self.mark_seen([name])
        return self.remote.must(f"tail -n {int(tail)} {q(rec['dir'])}/run.log 2>/dev/null || true", what="读取运行日志")

    def stop(self, name):
        rec = self.record(name)
        if rec["status"] in DONE:return rec["status"]
        rec["stop_requested"] = True
        self.save(rec)
        out = self.remote.must(f"""cd {q(rec['dir'])} 2>/dev/null || {{ echo GONE; exit 0; }}
if [ -f exit_code ]; then echo DONE; exit 0; fi
touch stopped
t=$(cat timeout.pid 2>/dev/null || true)
case "$t" in ''|*[!0-9]*) echo NOPID; exit 0 ;; esac
if [ -r /proc/$t/comm ] && [ "$(cat /proc/$t/comm)" != timeout ]; then echo NOTOURS; exit 0; fi
kill -TERM -- -"$t" 2>/dev/null || kill -TERM "$t" 2>/dev/null || true
for i in $(seq 1 100); do if [ -f exit_code ]; then echo STOPPED; exit 0; fi; sleep 0.1; done
kill -KILL -- -"$t" 2>/dev/null || kill -KILL "$t" 2>/dev/null || true
for i in $(seq 1 50); do if [ -f exit_code ]; then echo KILLED; exit 0; fi; sleep 0.1; done
echo PENDING""", what="停止服务器运行", timeout=60)
        self.refresh(pull=True)
        return out.strip().splitlines()[-1] if out.strip() else ""

    def stop_all(self):
        return {r["name"]: self.stop(r["name"]) for r in self.records() if r["status"] not in DONE}

    def mark_seen(self, names):
        with E.locked(self.state):
            for n in names:
                rec = self.record(n)
                if rec["status"] in DONE and not rec.get("seen"):
                    rec["seen"] = True
                    self.save(rec)

    def mark_notified(self, names):
        with E.locked(self.state):
            for n in names:
                rec = self.record(n)
                rec["notified"] = True
                self.save(rec)

    def waiting(self):
        """Runs the host asked to be woken for that are still going."""
        return [r for r in self.records() if r["status"] not in DONE and r.get("wake", "end") == "end"]

    def news(self):
        """Ended runs the host has neither looked at nor been told about."""
        return [r for r in self.records() if r["status"] in DONE and r.get("wake", "end") == "end"
                and not r.get("seen") and not r.get("notified")]

    def report(self, target, file, cwd=None):
        cwd = Path(cwd or self.ws)
        doc = json.loads((cwd / file).read_text(encoding="utf-8"))
        name = None
        if target.startswith("att-"):
            aid = target
            if A.get(aid).get("where") == "platform-job":
                raise ValueError("平台作业的记录由平台根据服务器回执写，代理不能改")
        else:
            rec = self.record(target)
            aid, name = rec["attempt"], target
        fields = {k: doc[k] for k in doc if k in REPORT} if isinstance(doc, dict) and set(doc) & REPORT else dict(result=doc)
        if isinstance(doc, dict) and set(doc) & REPORT and set(doc) - REPORT:
            raise ValueError("结果文件只能有这些键：" + "、".join(sorted(REPORT)) + "；或者整个文件就是 result")
        curves = []
        for c in fields.get("curves") or []:
            if not isinstance(c, dict):raise ValueError("曲线写成 {kind, path}")
            path = Path(c.get("path", ""))
            spots = [cwd / path, self.ws / path] + ([self.ws / "remote-runs" / name / path] if name else [])
            hit = next((p.resolve() for p in spots if p.is_file()), None)
            if hit is None or not hit.is_relative_to(self.ws.resolve()):
                raise ValueError(f"本机工作区里找不到曲线文件 {path}，服务器上的先 ./remote pull")
            curves.append(dict(c, path=str(hit.relative_to(self.ws.resolve())), sha256=E.sha(hit)))
        if curves:fields["curves"] = curves
        A.update(aid, **fields)
        if name:self.mark_seen([name])
        return aid


def extend(sid, seconds, by="user-terminal"):
    """The user grants more server time for this session. Only the terminal command calls this."""
    if type(seconds) is not int or seconds <= 0:raise ValueError("延长时间要是正整数秒")
    folder = _state(sid)
    folder.mkdir(parents=True, exist_ok=True)
    with E.locked(folder):
        with (folder / "grants.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(dict(at=E.stamp(), seconds=seconds, by=by), ensure_ascii=False) + "\n")


def describe(lab, runs=None):
    runs = lab.records() if runs is None else runs
    b = lab.budget()
    info = E.read(lab.state / "server.json") if (lab.state / "server.json").is_file() else {}
    head = (f"服务器 {lab.cfg['host']}" + (f" · {info['cores']} 核" if info.get("cores") else "")
            + (f" · {info['mem_gb']} GB 内存" if info.get("mem_gb") else "") + (f" · {info['gpus']} 张卡" if info.get("gpus") else "")
            + f" · 授权剩 {b['remaining_s']} 秒（共 {b['authorized_s']}" + (f"，其中终端延长 {b['extended_s']}" if b["extended_s"] else "")
            + f"；平台作业 {b['platform_s']}，./remote {b['remote_s']}，进行中的按预留计）")
    lines = [head]
    for r in runs:
        wall = r.get("wall_s")
        lines.append(f"  {r['name']:<22} {r['status']:<8} " + (f"退出码 {r['exit_code']} " if r.get("exit_code") is not None else "")
                     + (f"{wall} s " if wall is not None else "") + (f"GPU {','.join(r['gpus'])} " if r.get("gpus") else "")
                     + f"{r['method']} · {r['attempt']}" + (f" · 已拉回 {r['pulled']}" if r.get("pulled") else ""))
        if r.get("skipped"):
            lines.append("    未拉回（太大）：" + "、".join(f"{s['path']} {s['bytes'] >> 20} MB" for s in r["skipped"][:5]))
    if not runs:lines.append("  还没有运行。./remote run --method … --reason … -- python 脚本.py")
    return "\n".join(lines)


def main(argv=None):
    p = argparse.ArgumentParser(prog="./remote", description="在用户选的服务器上运行本工作区的命令，并记成尝试记录")
    p.add_argument("--session", required=True, help=argparse.SUPPRESS)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("push", help="把工作区增量同步到服务器（素材链接到已同步的 inputs）")
    media = sub.add_parser("push-media", help="上传 inputs 里的视频等大文件，默认本任务 ego 视频")
    media.add_argument("files", nargs="*")
    run = sub.add_parser("run", help="在服务器后台启动一个命令：./remote run [选项] -- 命令")
    run.add_argument("--name")
    run.add_argument("--gpus", default="none", help="none（默认，只用 CPU）、auto、auto:N 或 0,1；只会拿到空闲的卡")
    run.add_argument("--hours", type=float, help=f"墙钟上限，默认 {HOURS:g} 小时或剩余授权；与平台作业共用本次授权的服务器时间，结束后按实际用时结算")
    run.add_argument("--method", help="/".join(A.METHODS))
    run.add_argument("--reason", help="这次要验证什么")
    run.add_argument("--source", help="/".join(A.SOURCES))
    run.add_argument("--evidence", help="/".join(A.EVIDENCE))
    run.add_argument("--wake", choices=WAKE, default="end", help="end：结束时终端唤醒宿主（默认）")
    run.add_argument("--step", help="推荐路线的第几步，如 S3；只是标记，不限制做法")
    run.add_argument("--segment", help="哪个动作段，如 推")
    run.add_argument("--phenomenon", help="这次看到的现象，一句话；平台会找同事遇到过的类似情况")
    run.add_argument("command", nargs=argparse.REMAINDER)
    status = sub.add_parser("status", help="运行列表、授权余量；已结束的会自动拉回小文件")
    status.add_argument("--json", action="store_true")
    logs = sub.add_parser("logs")
    logs.add_argument("name")
    logs.add_argument("--tail", type=int, default=60)
    pull = sub.add_parser("pull", help="把运行目录拉回工作区 remote-runs/<名字>/")
    pull.add_argument("name")
    pull.add_argument("--max-mb", type=int, default=200)
    stop = sub.add_parser("stop")
    stop.add_argument("name", nargs="?")
    stop.add_argument("--all", action="store_true")
    rep = sub.add_parser("report", help="把结果 JSON（result、curves、method_detail…）附到某次运行或 att- 记录上")
    rep.add_argument("target")
    rep.add_argument("file")
    a = p.parse_args(sys.argv[1:] if argv is None else argv)
    try:
        lab = Lab.load(a.session)
        if a.cmd == "push":
            lab.ensure_inputs()
            print("已同步到 " + lab.cfg["host"] + ":" + lab.push())
        elif a.cmd == "push-media":
            lab.ensure_inputs()
            lab.push()
            print("已上传 " + "、".join(lab.push_media(a.files)) + "，服务器上在 inputs/ 下")
        elif a.cmd == "run":
            rec = lab.run(a.command, name=a.name, gpus=a.gpus, hours=a.hours, method=a.method, reason=a.reason,
                          source=a.source, evidence=a.evidence, wake=a.wake, step=a.step, segment=a.segment,
                          phenomenon=a.phenomenon)
            print(f"已启动 {rec['name']} · " + (f"GPU {','.join(rec['gpus'])}" if rec["gpus"] else "CPU")
                  + f" · 最长 {rec['reserved_s']} 秒 · 记录 {rec['attempt']}\n"
                  f"日志 ./remote logs {rec['name']}；结束后自动拉回到 remote-runs/{rec['name']}/"
                  + ("，终端会唤醒你接着做。" if rec["wake"] == "end" else "。"))
            got = rec.get("route") or {}
            R.flow(rec["attempt"], lab.setup.get("task"), got.get("step"), got.get("segment"), got.get("phenomenon"),
                   notes=rec.get("route_notes"))
        elif a.cmd == "status":
            runs = lab.refresh()
            lab.mark_seen([r["name"] for r in runs if r["status"] in DONE])
            print(json.dumps(dict(budget=lab.budget(), runs=runs), ensure_ascii=False, indent=1) if a.json else describe(lab, runs))
        elif a.cmd == "logs":
            lab.refresh()
            print(lab.logs(a.name, a.tail), end="")
        elif a.cmd == "pull":
            lab.refresh(pull=False)
            arts = lab.pull(a.name, a.max_mb)
            print(f"已拉回到 {arts['pulled_to']}（{len(arts['files'])} 个文件）"
                  + (f"；{len(arts['not_pulled'])} 个大于 {a.max_mb} MB 的留在服务器" if arts["not_pulled"] else ""))
        elif a.cmd == "stop":
            if not a.name and not a.all:p.error("给出运行名，或 --all")
            result = lab.stop_all() if a.all else {a.name: lab.stop(a.name)}
            print("\n".join(f"{k} · {v}" for k, v in result.items()) or "没有在跑的运行")
        elif a.cmd == "report":
            aid = lab.report(a.target, a.file, cwd=os.getcwd())
            print("已附到 " + aid)
            R.funnel(aid, lab.setup.get("task"), A.get(aid).get("result"))
        return 0
    except (ValueError, KeyError, OSError) as exc:
        print("./remote · " + str(exc), file=sys.stderr)
        return 2
    except Exception as exc:                  # JobError and other transport failures
        if type(exc).__name__ in ("JobError", "TimeoutExpired", "CalledProcessError"):
            print("./remote · " + str(exc)[-600:], file=sys.stderr)
            return 3
        raise


if __name__ == "__main__":
    sys.exit(main())
