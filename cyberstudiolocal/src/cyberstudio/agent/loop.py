"""代理循环：组装上下文 → 调模型 → 执行工具 → 记账，直到模型给出答复或到达步数上限。

循环很薄，是有意的：领域里难的部分（权限、预算、证据规则、长作业、恢复）都在服务层与运行器里，这里只负责把模型和
工具接起来，并把每一步存下来。长作业不占着循环：提交后只等有限的时间，没跑完就结束这一轮，下次带着同一个会话接着问。
"""
from __future__ import annotations

import json
import time
from typing import Callable

from .. import runner
from ..ids import utcnow
from . import session as S
from .models import ModelClient, ModelError, ModelTurn
from .tools import GUIDE, PLATFORM, TOOLS, call_tool, tool_specs

SYSTEM = (f"你是 CyberStudio 的代理。{PLATFORM}你通过工具替用户完成机器人研发任务。\n\n{GUIDE}\n"
          "- 用用户使用的语言回答，简短，先说结果。")


def system_prompt(svc) -> str:
    p = svc.principal
    return f"{SYSTEM}\n\n当前身份：{p.role}" + (f"，会话 {p.session}" if p.session else "") + f"。现在是 {utcnow()[:16]}Z。"


def run_turn(svc, model: ModelClient, user_text: str, *, session_id: str | None = None, max_steps: int = 24,
             max_submits: int = 4, on_event: Callable[[dict], None] | None = None) -> dict:
    """处理用户的一句话。session_id 给了就接着那个会话，没给就新开一个。返回这一轮的答复与账目。

    max_steps 是这一轮里最多调用模型的次数；max_submits 是这一轮里最多提交多少次运行（防止失控地占用算力）。"""
    store = svc.store
    sid = session_id or S.create(store, svc.principal, user_text, model.name)
    if S.get(store, sid) is None:
        raise KeyError(f"没有这个会话：{sid}")
    emit = on_event or (lambda e: None)
    S.update(store, sid, status="active")
    S.append(store, sid, {"role": "user", "content": user_text})
    specs, system = tool_specs(), system_prompt(svc)
    steps = submits = n_calls = 0
    runs: list[str] = []
    final, stop = "", "end"
    t0 = time.time()
    try:
        while True:
            steps += 1
            try:
                turn: ModelTurn = model.complete(system=system, messages=S.messages(store, sid), tools=specs)
            except ModelError as e:       # 模型服务出错：记下来并结束这一轮，会话保持完整，之后可以接着来
                final, stop = f"模型服务调用失败，这一轮没有做完：{e}", "error"
                S.append(store, sid, {"role": "assistant", "text": final, "tool_calls": [], "stop": stop, "raw": None})
                break
            S.append(store, sid, {"role": "assistant", "text": turn.text,
                                  "tool_calls": [{"id": c.id, "name": c.name, "arguments": c.arguments} for c in turn.tool_calls],
                                  "stop": turn.stop, "raw": turn.raw})
            S.update(store, sid, usage=turn.usage)
            emit({"type": "assistant", "text": turn.text, "tool_calls": [c.name for c in turn.tool_calls]})
            if not turn.tool_calls:
                final, stop = turn.text, turn.stop
                break
            for c in turn.tool_calls:
                n_calls += 1
                if c.name == "run_submit" and submits >= max_submits:
                    out = {"ok": False, "error": {"type": "limit", "message": f"这一轮已经提交了 {submits} 次运行，达到上限；"
                                                                                 "请先向用户说明情况"}}
                else:
                    out = call_tool(svc, c.name, c.arguments)
                    if c.name == "run_submit":
                        submits += 1
                        if out["ok"] and out["result"].get("run_id"):
                            runs.append(out["result"]["run_id"])
                body = out["result"] if out["ok"] else out["error"]
                S.append(store, sid, {"role": "tool", "tool_call_id": c.id, "name": c.name,
                                      "content": json.dumps(body, ensure_ascii=False, default=str), "is_error": not out["ok"]})
                emit({"type": "tool", "name": c.name, "ok": out["ok"], "effect": TOOLS[c.name].effect if c.name in TOOLS else ""})
            if steps >= max_steps:
                final, stop = "这一轮已经到达步数上限，任务没有做完。已经做的事情都记在会话里，可以接着这个会话继续。", "max_steps"
                S.append(store, sid, {"role": "assistant", "text": final, "tool_calls": [], "stop": stop, "raw": None})
                break
    finally:
        all_runs = list(dict.fromkeys((S.get(store, sid)["meta"].get("runs") or []) + runs))
        S.update(store, sid, status="idle", meta={"runs": all_runs,
                                                  "last_turn": {"steps": steps, "tool_calls": n_calls, "runs": runs,
                                                                "wall_s": round(time.time() - t0, 1)}})
    return {"session_id": sid, "text": final, "stop": stop, "steps": steps, "tool_calls": n_calls, "runs": runs}


TERMINAL = ("succeeded", "failed", "cancelled")


def pending_runs(store, sid: str) -> list[str]:
    """这个会话提交过、还没有就“已经结束”通知过代理的运行。"""
    meta = (S.get(store, sid) or {}).get("meta") or {}
    done = set(meta.get("notified_runs") or [])
    return [r for r in (meta.get("runs") or []) if r not in done]


def follow(svc, model: ModelClient, session_id: str, *, timeout_s: float = 6 * 3600.0, poll_s: float = 5.0,
           max_rounds: int = 4, on_event: Callable[[dict], None] | None = None, **turn_kw) -> dict:
    """等这个会话提交的运行结束，然后带着“运行已经结束”的通知恢复会话，让代理根据真实结果接着做。

    长作业不占着模型会话：提交的那一轮早就结束了，这里只是轮询实验库（不调用模型），作业结束后才开新的一轮。
    代理在新的一轮里又提交了运行的话，接着等，最多 max_rounds 轮。通知是平台写的，消息里标明不是用户输入。"""
    store = svc.store
    if S.get(store, session_id) is None:
        raise KeyError(f"没有这个会话：{session_id}")
    emit = on_event or (lambda e: None)
    t0, rounds, last = time.time(), 0, None
    while rounds < max_rounds:
        watch = pending_runs(store, session_id)
        if not watch:
            break
        emit({"type": "waiting", "runs": watch})
        while True:
            states = {r: (store.run(r) or {}).get("status", "missing") for r in watch}
            if all(st in TERMINAL or st == "missing" for st in states.values()):
                break
            if stuck := [s for r in watch if (s := runner.stuck(store, store.run(r) or {"status": ""}))]:      # 和作业失联了：等不到
                return {"session_id": session_id, "timed_out": False, "pending": [r for r, st in states.items() if st not in TERMINAL],
                        "rounds": rounds, "text": "\n".join(stuck)}
            if time.time() - t0 > timeout_s:
                return {"session_id": session_id, "timed_out": True, "pending": [r for r, st in states.items() if st not in TERMINAL],
                        "rounds": rounds, "text": (last or {}).get("text", "")}
            time.sleep(poll_s)
        lines = "\n".join(f"- {r}：{st}" for r, st in states.items())
        notice = ("【平台通知，不是用户输入】你之前提交的运行已经结束：\n" + lines +
                  "\n请用工具查看真实的结果，据此把用户交代的任务接着做完；如果任务已经完成，给出最终答复。")
        S.update(store, session_id, meta={"notified_runs": list(dict.fromkeys(
            ((S.get(store, session_id)["meta"].get("notified_runs")) or []) + watch))})
        last = run_turn(svc, model, notice, session_id=session_id, on_event=on_event, **turn_kw)
        rounds += 1
        if last["stop"] == "error":
            break
    return {"session_id": session_id, "timed_out": False, "pending": pending_runs(store, session_id), "rounds": rounds,
            "text": (last or {}).get("text", ""), "last": last}
