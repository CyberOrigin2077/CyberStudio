#!/usr/bin/env python3
"""
CyberStudio live HTTP server: the 3D web workspace, the teacher-reference replay, the arena page, the JSON API behind
them, and the MCP tools at /mcp.
Zero external dependencies (Python 3.8+ stdlib ThreadingHTTPServer).
"""

import hashlib
import json
import mimetypes
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cyberstudio import __version__, arena
from cyberstudio.backends import list_backends
from cyberstudio.connect import cli_name, mcp_config
from cyberstudio.engine import (
    CYBERHUB_SKILLS, HUB, JOINT_SPECS, POSES, STAGE_BY_ID, TACTILE_CHANNELS, TASK_ID, BudgetExceeded, task_meta,
)
from cyberstudio.feishu import send_feishu_report
from cyberstudio.paths import HOME, PACKAGE_ROOT, WEB_ROOT, WORKSPACES_ROOT
from cyberstudio.report import build_report, format_morning_report
from cyberstudio.skillpack import EVIDENCE_LEVELS, hub_fingerprint
from cyberstudio.workspace import PhysicalWorkspace

REPLAY_KEYS = ["t", "wrist_l", "wrist_r", "tips_l", "tips_r", "contact_l", "contact_r", "obj_pose", "obj_state", "obj_internal", "tool_pts"]
_REPLAY_CACHE: dict = {}
# Tells two workspace servers apart by the bodies they serve without putting a local path on the wire.
HOME_ID = hashlib.sha256(str(HOME.resolve()).encode("utf-8")).hexdigest()[:12]


def _probe(url: str) -> str:
    """'ours' when a workspace server for this home answers at `url`, 'free' when nothing listens there, else 'other'."""
    try:
        with urllib.request.urlopen(url + "/api/meta", timeout=1.5) as res:
            meta = json.loads(res.read().decode("utf-8"))
        return "ours" if isinstance(meta, dict) and meta.get("home_id") == HOME_ID else "other"
    except urllib.error.HTTPError:
        return "other"
    except urllib.error.URLError as exc:
        return "free" if isinstance(exc.reason, ConnectionRefusedError) else "other"
    except (OSError, ValueError):
        return "other"


def ensure_workspace(port: int = 8791, host: str = "127.0.0.1") -> dict:
    """URL of a workspace page that serves this home. Starts one when none is running; the caller owns that process."""
    for p in range(port, port + 10):
        url = f"http://{host}:{p}"
        state = _probe(url)
        if state == "ours":
            return {"url": url, "started": False, "process": None}
        if state != "free":
            continue
        env = dict(os.environ, PYTHONPATH=os.pathsep.join(x for x in (str(PACKAGE_ROOT.parent), os.environ.get("PYTHONPATH")) if x))
        proc = subprocess.Popen([sys.executable, "-m", "cyberstudio", "run", "--host", host, "--port", str(p)], env=env,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.time() + 15.0
        while time.time() < deadline and proc.poll() is None:
            if _probe(url) == "ours":
                return {"url": url, "started": True, "process": proc}
            time.sleep(0.2)
        if proc.poll() is None:
            proc.terminate()
    raise RuntimeError(f"No free port between {port} and {port + 9} for the workspace page.")



def reference_replay(skill_id: str, stride: int = 4) -> dict:
    """Recorded teacher reference of a skill, thinned for the replay page, with the moments its object state changes."""
    pkg = HUB.get(skill_id)
    if pkg is None:
        raise ValueError(f"Unknown skill '{skill_id}'. Available: {list(HUB)}")
    stride = max(1, min(20, int(stride)))
    key = (skill_id, stride)
    if key not in _REPLAY_CACHE:
        ref = pkg.reference()   # raises when the skill has none
        info = pkg.manifest["reference"]
        scene = info.get("scene") or {}
        lay = scene.get("obj_internal") or {}
        names = ref.meta.get("obj_state") or []
        events = []
        peak = [max(ref.row("obj_state", k)[i] for k in range(ref.steps)) for i in range(len(names))]
        seen = set()
        held_idx = lay.get("knife_held")
        was_held = None
        for k in range(ref.steps):
            row = ref.row("obj_state", k)
            for i, name in enumerate(names):
                if peak[i] > 0.5 and (name, "start") not in seen and row[i] > 0.02:
                    seen.add((name, "start"))
                    events.append({"step": k, "label": f"{name} starts to change"})
                if peak[i] > 0.5 and (name, "done") not in seen and row[i] >= peak[i] - 1e-6:
                    seen.add((name, "done"))
                    events.append({"step": k, "label": f"{name} reaches {peak[i]:.2f}"})
            if held_idx is not None:
                held = ref.row("obj_internal", k)[held_idx] > 0.5
                if was_held and not held:
                    events.append({"step": k, "label": "knife released"})
                was_held = held
        _REPLAY_CACHE[key] = {
            "skill_id": skill_id, "name": pkg.manifest["name"],
            "evidence": info["evidence"], "evidence_meaning": EVIDENCE_LEVELS[info["evidence"]],
            "covers_stages": info.get("covers_stages", []), "note": info.get("note", ""), "sha256": info["sha256"],
            "summary": ref.summary(), "source": ref.meta.get("source"), "contact": ref.meta.get("contact"),
            "scene": scene, "stride": stride, "source_dt": ref.dt, "source_steps": ref.steps,
            "events": sorted(events, key=lambda e: e["step"]),
            "frames": ref.frames(stride=stride, keys=REPLAY_KEYS),
        }
    return _REPLAY_CACHE[key]

mimetypes.add_type("model/gltf-binary", ".glb")
mimetypes.add_type("application/javascript", ".js")
# Older Pythons and some systems do not know these; a font or stylesheet sent as octet-stream is ignored by the browser.
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("image/svg+xml", ".svg")
mimetypes.add_type("font/woff2", ".woff2")


SKILL_KEYWORDS = [
    ("cut-tape", ["割", "划开", "胶带", "tape", "knife", "美工刀"]),
    ("open-box", ["开箱", "箱盖", "打开纸箱", "打开箱", "flap", "open box", "open-box"]),
    ("lift-box", ["抬箱", "抬起", "lift"]),
    ("pour-parts", ["倒出", "倒零件", "pour"]),
    ("tidy-up", ["推开", "推箱", "tidy", "push"]),
    ("glue-base", ["胶枪", "打胶", "涂胶", "glue"]),
    ("assemble-tree", ["装树", "装上", "立稳", "mount", "assemble tree", "assemble-tree"]),
    (TASK_ID, ["圣诞", "christmas", "xmas", "全流程", "整条", "组装", "chain", "end to end", "12 stage", "12 个阶段"]),
]


def _chain_lines(rep: dict) -> str:
    chain = rep["chain"]
    lines = [
        f"• R{r['round_idx']} {r['label_cn']}：**{r['success_rate']}%**（{r['chain_successes']}/{r['chain_runs']} 次完整跑通）"
        for r in chain["rounds"]
    ]
    rs = chain["randomized_start"]
    lines.append(f"• 随机起点复测：{rs['success_rate']}%（{rs['successes']}/{rs['runs']}）")
    delta, noise = chain.get("more_training_delta_pp"), chain.get("eval_noise_pp")
    if delta is not None and noise is not None and abs(delta) <= noise:
        lines.append(f"• R3→R4 相差 {delta:+} 个百分点，在 {chain['runs_per_eval']} 次评测的抽样误差（±{noise}）以内：继续训练没有带来可分辨的提升。")
    return "\n".join(lines)


def _diagnosis_cn(rep: dict) -> str:
    chain = rep["chain"]
    worst = chain["handoff_diagnosis"][0]
    alone = chain["policy_alone_pct"].values()
    r1 = chain["rounds"][0]
    stage_no = max(range(len(r1["stage_done"])), key=lambda i: (r1["stage_done"][i - 1] if i else r1["chain_runs"]) - r1["stage_done"][i])
    return (
        f"7 个策略单独测都能过（{min(alone)}%–{max(alone)}%），接起来就断。"
        f"R1 里整条链最常断在第 {stage_no + 1:02d} 阶段「{chain.get('stage_labels_cn', chain['stage_labels'])[stage_no]}」。"
        f"交接落差最大的是 `{worst['policy']}`：单独成功率 {worst['alone_pct']}%，接在 `{worst['handed_over_by']}` 后面只剩 {worst['after_handoff_pct']}%。"
        "原因是上一个策略留下的状态，不是它训练时见过的起点。"
    )


def route_natural_chat(ws: PhysicalWorkspace, message: str) -> dict:
    """Keyword router so users can talk to the body in Chinese or English."""
    msg = message.strip()
    low = msg.lower()
    state = ws.load_state()
    user_ts = time.strftime("%H:%M", time.localtime())

    action = None
    matched_skill = next((sid for sid, kws in SKILL_KEYWORDS if any(k in low for k in kws)), None)
    last = state.get("last_report") or {}

    if any(k in low for k in ["真机", "real eval", "real-eval", "real robot", "real hardware", "submit", "提交", "评测"]):
        sid = matched_skill or state.get("active_skill") or TASK_ID
        ticket = ws.submit_real_eval(sid, requester="Workspace User")
        action = {"type": "real_eval", "ticket": ticket}
        reply = (
            f"已把 `{sid}` 的策略和练习证书打包成一张真机验证工单，保存在本机的 `real_eval_queue/`。\n"
            f"• Ticket ID: `{ticket['ticket_id']}`\n"
            f"• Bundle SHA-256: `{ticket['bundle_sha256'][:16]}...`\n"
            "• 状态：仅本地工单。这个版本还没有接入远程真机实验室，工单没有发出，也没有排期。"
            "目前的成功率来自练习模型，真机还没有跑过。"
        )
    elif any(k in low for k in ["飞书", "晨报", "feishu", "report", "汇报"]):
        preview = format_morning_report(state)
        action = {"type": "report_preview", "preview": preview}
        reply = "这是最新的 **Morning Practice Report**。接入的 Agent 可以用 `get_morning_report` 取走并通过自己的渠道发送，也可以点右上角「Send Feishu Report」：\n\n" + preview
    elif any(k in low for k in ["练", "学", "practice", "train", "overnight", "通宵", "learn", "can two hands"]):
        sid = matched_skill or state.get("active_skill") or TASK_ID
        boost = 0.6 if any(k in low for k in ["手套", "demo", "glove", "示范"]) else 0.0
        rounds = 5 if any(k in low for k in ["通宵", "overnight", "深度"]) else 4
        try:
            summary = ws.practice(skill_id=sid, rounds=rounds, trials_per_round=280, human_demo_boost=boost,
                                  agent={"via": "http", "client": "web-workspace-chat"})
        except BudgetExceeded as exc:
            summary = None
            st = ws.load_state()
            reply = (
                f"这次练习没有开始：练习预算不够了（已用 ${st['budget_used_usd']:.2f} / ${st['budget_limit_usd']:.2f}）。\n"
                f"• {exc}\n"
                "可以先说「它在哪一步断掉的？」看上一次的结果，或者提高预算后再练。"
            )
        action = {"type": "practice", "report": summary} if summary else None
        demo_note = "（已加入 CyberGlove 纠偏示范）" if boost > 0 else ""
        if summary is None:
            pass
        elif summary.get("chain"):
            reply = (
                f"练完了{demo_note}。两只 Virtual CyberDex 把「组装圣诞树」12 个阶段不重置地跑了 {len(summary['chain']['rounds'])} 轮，"
                f"共 **{summary['total_sim_trials']:,} 次**仿真试验：\n"
                f"{_chain_lines(summary)}\n"
                f"• 断在哪：{_diagnosis_cn(summary)}\n"
                f"• 怎么修的：改成从真实交接状态开始练，并把参考动作对齐到每个新起点。R1–R3 训练预算相同。\n"
                f"• 还没解决：{summary['chain'].get('residual_failure_cn') or summary['chain']['residual_failure']}\n"
                f"• 闸门：{summary['cyberphysics_fast_gate']}\n"
                f"• 证据级别：`{summary['evidence']}`（练习模型，不是物理仿真）。种子 {summary['seed']}，可用 `cyberstudio verify` 复现。\n"
                "经验已写进 `MEMORY.md`，中间的 3D 视窗正在回放 12 个阶段的关键帧预览。要我出晨报，还是开一张真机验证工单？"
            )
        else:
            reply = (
                f"练完了{demo_note}。`{sid}` 从上一个策略真实留下的状态开始，共 **{summary['total_sim_trials']:,} 次**仿真试验：\n"
                f"• 仿真成功率：**{summary['initial_success_rate']}% → {summary['final_success_rate']}%**\n"
                f"• CyberPhysics-Diag：{summary['dominant_failure']}\n"
                f"• 闸门：{summary['cyberphysics_fast_gate']}\n"
                "单个策略过关不代表整条链能过。说「通宵练习组装圣诞树」可以把 7 个策略接起来测。"
            )
    elif any(k in low for k in ["哪一步", "哪里", "为什么", "断", "why", "where", "break", "诊断", "diagnos", "失败"]):
        if last.get("chain"):
            action = {"type": "diagnosis", "handoffs": last["chain"]["handoff_diagnosis"]}
            reply = (
                f"{_diagnosis_cn(last)}\n{_chain_lines(last)}\n"
                f"• 还没解决：{last['chain'].get('residual_failure_cn') or last['chain']['residual_failure']}"
            )
        else:
            reply = "我还没有把整条链跑过。先说「通宵练习组装圣诞树」，我跑完会告诉你断在哪一步。"
    elif any(k in low for k in ["演示", "播放", "回放", "走一遍", "replay", "play", "show", "full run"]):
        target = matched_skill if matched_skill and matched_skill != TASK_ID else "all"
        res = ws.play_stage(target)
        action = {"type": "stage", "stages": res["stages"]}
        names = "、".join(STAGE_BY_ID[s]["label_cn"] for s in res["stages"])
        reply = f"正在 3D 视窗里用两只手回放 {len(res['stages'])} 个阶段：{names}。这是按阶段关键帧生成的运动预览。"
    elif not matched_skill and any(k in low for k in ["张开", "松开", "open", "reset", "复位"]):
        ws.set_pose("open")
        action = {"type": "pose", "pose": "open"}
        reply = "两只手都已回到 `open` 张开姿态，每只手 11 路原始触觉通道回到基线。"
    elif not matched_skill and any(k in low for k in ["抓", "握", "grasp", "hold", "捏", "pinch", "扳机", "trigger"]):
        if "扳机" in low or "trigger" in low:
            pose, hand = "trigger_pull", "right"
        elif "捏" in low or "pinch" in low:
            pose, hand = "tree_pinch", "right"
        else:
            pose, hand = "grasp", "both"
        ws.set_pose(pose, hand=hand)
        action = {"type": "pose", "pose": pose, "hand": hand}
        reply = f"已执行 `{pose}`（{'双手' if hand == 'both' else '右手'}），关节都在 CyberDex 的安全限位内。右侧可以看到每只手 11 路 200 Hz 原始触觉读数。"
    elif matched_skill:
        ws.install_skill(matched_skill)
        res = ws.play_stage(matched_skill)
        action = {"type": "stage", "stages": res["stages"]}
        reply = (
            f"已安装 `{matched_skill}`（{CYBERHUB_SKILLS[matched_skill]['name_cn']}），并在 3D 视窗回放它的 {len(res['stages'])} 个阶段。"
            f"说「练习 {CYBERHUB_SKILLS[matched_skill]['name_cn']}」开始仿真练习。"
        )
    else:
        reply = (
            f"我是 {ws.display_name}：两只 Virtual CyberDex v1，每只手 23-DoF。我的任务是把一个密封纸箱变成一棵立起来的圣诞树，12 个阶段，中途不重置。你可以让我：\n"
            "1. **通宵练习整条链**：「通宵练习组装圣诞树」\n"
            "2. **问断点**：「它在哪一步断掉的？」\n"
            "3. **只练一个策略**：「练习开箱」「练习打胶」「用 CyberGlove 示范再练一次」\n"
            "4. **回放**：「回放 12 个阶段」\n"
            "5. **闭环**：「发飞书晨报」「提交真机验证」\n"
            "左侧可以直接改 `BODY.yaml` 和 `MEMORY.md`，也可以用 MCP 或插件接入 Claude Code、Codex、OpenClaw 等智能体。"
        )

    state = ws.load_state()
    state.setdefault("chat_log", []).append({"role": "user", "ts": user_ts, "text": msg})
    state["chat_log"].append({"role": "agent", "ts": time.strftime("%H:%M", time.localtime()), "text": reply})
    state["chat_log"] = state["chat_log"][-60:]
    ws.save_state(state)
    return {"reply": reply, "action": action, "state": state}


class CyberStudioHandler(BaseHTTPRequestHandler):
    server_version = "CyberStudio/" + __version__

    def log_message(self, fmt: str, *args) -> None:
        # Quiet clean access logs to stderr
        sys.stderr.write(f"[CyberStudio] {self.address_string()} - {fmt % args}\n")

    def _send_json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict:
        n = int(self.headers.get("Content-Length", "0"))
        if n <= 0:
            return {}
        return json.loads(self.rfile.read(n).decode("utf-8"))

    def _serve_file(self, path: Path) -> None:
        if not path.exists() or not path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        mime, encoding = mimetypes.guess_type(str(path))
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", mime or "application/octet-stream")
        if encoding:   # recordings are stored gzipped; the browser unpacks them
            self.send_header("Content-Encoding", encoding)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "public, max-age=3600" if path.name in ("CyberDex.glb", "three.bundle.js") or path.suffix == ".woff2" else "no-cache")
        if path.suffix in (".webm", ".mp4"):
            self.send_header("Content-Disposition", f'attachment; filename="{path.name}"')
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)
        body_name = (qs.get("body") or ["Adam"])[0]

        if parsed.path == "/mcp":
            return self._mcp("GET")
        if parsed.path in ("/", "/index.html"):
            return self._serve_file(WEB_ROOT / "index.html")
        if parsed.path in ("/replay", "/replay.html"):
            return self._serve_file(WEB_ROOT / "replay.html")
        if parsed.path in ("/arena", "/arena.html"):
            return self._serve_file(WEB_ROOT / "arena.html")
        if parsed.path in ("/physics", "/physics.html"):
            return self._serve_file(WEB_ROOT / "physics.html")
        if parsed.path == "/api/arena":
            try:
                return self._send_json(arena.board((qs.get("season") or [arena.DEFAULT_SEASON])[0], (qs.get("unit") or [None])[0]))
            except Exception as exc:
                return self._send_json({"error": str(exc)}, status=400)
        if parsed.path == "/api/reference":
            try:
                return self._send_json(reference_replay((qs.get("skill") or [TASK_ID])[0], int((qs.get("stride") or ["4"])[0])))
            except Exception as exc:
                return self._send_json({"error": str(exc)}, status=400)
        if parsed.path.startswith("/assets/"):
            rel = parsed.path[len("/assets/"):]
            target = (WEB_ROOT / "assets" / rel).resolve()
            if str(target).startswith(str((WEB_ROOT / "assets").resolve())):
                return self._serve_file(target)
            return self.send_error(HTTPStatus.FORBIDDEN)

        if parsed.path == "/api/meta":
            return self._send_json(
                {
                    "joints": [{"id": j[0], "group": j[1], "label": j[2], "min": j[3], "max": j[4]} for j in JOINT_SPECS],
                    "poses": list(POSES.keys()),
                    "tactile_channels": TACTILE_CHANNELS,
                    "cyberhub": CYBERHUB_SKILLS,
                    "task": task_meta(),
                    "version": __version__,
                    "evidence_levels": EVIDENCE_LEVELS,
                    "backends": list_backends(),
                    "hub_fingerprint": hub_fingerprint(),
                    "home_id": HOME_ID,
                    "mcp_config": mcp_config(),
                    "cli": cli_name(),
                }
            )

        if parsed.path == "/api/bodies":
            WORKSPACES_ROOT.mkdir(parents=True, exist_ok=True)
            names = sorted([p.name for p in WORKSPACES_ROOT.iterdir() if p.is_dir() and (p / "state.json").exists()])
            if not names:
                PhysicalWorkspace("Adam").ensure_initialized()
                names = ["adam"]
            return self._send_json({"bodies": names})

        ws = PhysicalWorkspace(body_name)
        ws.ensure_initialized()

        if parsed.path == "/api/state":
            state = ws.load_state()
            files = ["BODY.yaml", "MEMORY.md"] + [
                f"skills/{sid}/SKILL.md" for sid in state.get("installed_skills", [])
            ]
            return self._send_json({"state": state, "files": files, "workspace_dir": str(ws.dir)})

        if parsed.path == "/api/report":
            return self._send_json(build_report(ws))

        if parsed.path == "/api/clip":
            clip = ws.load_state().get("last_clip")
            target = (ws.dir / clip["path"]).resolve() if clip else None
            if target is None or ws.dir.resolve() not in target.parents:
                return self.send_error(HTTPStatus.NOT_FOUND)
            return self._serve_file(target)

        if parsed.path == "/api/file":
            rel = (qs.get("path") or ["MEMORY.md"])[0]
            try:
                content = ws.read_file(rel)
                return self._send_json({"path": rel, "content": content})
            except Exception as exc:
                return self._send_json({"error": str(exc)}, status=400)

        self.send_error(HTTPStatus.NOT_FOUND)

    def _mcp(self, method: str) -> None:
        """MCP over HTTP for clients that take a URL instead of a command. The tools are the ones `cyberstudio mcp` serves."""
        from cyberstudio import mcp_server   # imported here because mcp_server imports this module
        n = int(self.headers.get("Content-Length") or 0)
        host, port = self.server.server_address[:2]
        local = f"http://{'127.0.0.1' if host in ('', '0.0.0.0', '::') else host}:{port}"
        status, headers, payload = mcp_server.handle_http(method, self.headers, self.rfile.read(n) if n > 0 else b"", local)
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else b""
        self.send_response(status)
        for key, value in headers.items():
            self.send_header(key, value)
        if data:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_DELETE(self) -> None:
        if urlparse(self.path).path == "/mcp":
            return self._mcp("DELETE")
        self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/mcp":
            return self._mcp("POST")
        if parsed.path == "/api/clip":   # raw video bytes, not JSON
            qs = parse_qs(parsed.query)
            try:
                n = int(self.headers.get("Content-Length", "0"))
                ws = PhysicalWorkspace((qs.get("body") or ["Adam"])[0])
                ws.ensure_initialized()
                ext = "mp4" if "mp4" in (self.headers.get("Content-Type") or "") else "webm"
                clip = ws.save_clip(self.rfile.read(n) if n > 0 else b"", label=(qs.get("label") or ["practice"])[0], ext=ext)
                return self._send_json({"ok": True, "clip": clip, "file": str(ws.dir / clip["path"])})
            except Exception as exc:
                return self._send_json({"error": str(exc)}, status=400)
        try:
            payload = self._read_json()
        except Exception as exc:
            return self._send_json({"error": f"Invalid JSON: {exc}"}, status=400)

        body_name = str(payload.get("body") or payload.get("name") or "Adam")
        ws = PhysicalWorkspace(body_name)
        ws.ensure_initialized()

        try:
            if parsed.path == "/api/adopt":
                new_name = str(payload.get("name") or "Adam").strip() or "Adam"
                ws2 = PhysicalWorkspace(new_name)
                st = ws2.ensure_initialized()
                return self._send_json({"ok": True, "state": st, "workspace_dir": str(ws2.dir)})

            if parsed.path == "/api/pose":
                res = ws.set_pose(
                    pose_name=payload.get("pose"), joints_deg=payload.get("joints_deg"), hand=str(payload.get("hand") or "both"),
                )
                return self._send_json({"ok": True, "result": res, "state": ws.load_state()})

            if parsed.path == "/api/stage":
                res = ws.play_stage(payload.get("stage"))
                return self._send_json({"ok": True, "result": res, "state": ws.load_state()})

            if parsed.path == "/api/skills/install":
                sk = ws.install_skill(payload["skill_id"])
                return self._send_json({"ok": True, "skill": sk, "state": ws.load_state()})

            if parsed.path == "/api/practice":
                summary = ws.practice(
                    skill_id=str(payload.get("skill_id") or TASK_ID),
                    rounds=int(payload.get("rounds", 4)),
                    trials_per_round=int(payload.get("trials_per_round", 240)),
                    budget_usd=float(payload.get("budget_usd", 15.0)),
                    human_demo_boost=float(payload.get("human_demo_boost", 0.0)),
                    seed=int(payload["seed"]) if payload.get("seed") is not None else None,
                    backend=str(payload.get("backend") or "surrogate"),
                    agent={"via": "http", "client": payload.get("agent_client") or "web-workspace", "model": payload.get("agent_model")},
                )
                return self._send_json({"ok": True, "report": summary, "state": ws.load_state()})

            if parsed.path == "/api/arena/submit":
                placement = arena.submit_from_body(
                    ws, str(payload.get("unit") or ""), author=str(payload.get("author") or ""),
                    agent={"via": "http", "client": payload.get("agent_client") or "web-workspace", "model": payload.get("agent_model")},
                )
                return self._send_json({"ok": True, "placement": placement})

            if parsed.path == "/api/ingest_eval":
                doc = ws.ingest_eval(str(payload["skill_id"]), str(payload["log"]), checkpoint=payload.get("checkpoint"))
                return self._send_json({"ok": True, "eval": doc, "state": ws.load_state()})

            if parsed.path == "/api/chat":
                out = route_natural_chat(ws, str(payload.get("message") or ""))
                return self._send_json({"ok": True, **out})

            if parsed.path == "/api/file":
                ws.write_file(str(payload["path"]), str(payload["content"]))
                return self._send_json({"ok": True, "path": payload["path"]})

            if parsed.path == "/api/real_eval":
                sid = str(payload.get("skill_id") or ws.load_state().get("active_skill") or TASK_ID)
                ticket = ws.submit_real_eval(sid, requester=str(payload.get("requester", "Workspace User")))
                return self._send_json({"ok": True, "ticket": ticket, "state": ws.load_state()})

            if parsed.path == "/api/feishu_report":
                res = send_feishu_report(ws.load_state(), user_id=payload.get("user_id"))
                return self._send_json(res)

            return self._send_json({"error": f"Unknown endpoint {parsed.path}"}, status=404)
        except Exception as exc:
            return self._send_json({"error": str(exc)}, status=400)


def run_server(host: str = "127.0.0.1", port: int = 8791) -> None:
    PhysicalWorkspace("Adam").ensure_initialized()
    srv = ThreadingHTTPServer((host, port), CyberStudioHandler)
    sys.stderr.write(f"\n[CyberStudio] Adam's Workspace live at http://{host}:{port}\n")
    sys.stderr.write(f"[CyberStudio] Workspaces dir: {WORKSPACES_ROOT}\n\n")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        srv.server_close()


if __name__ == "__main__":
    p = int(sys.argv[1]) if len(sys.argv) > 1 else 8791
    run_server(port=p)
