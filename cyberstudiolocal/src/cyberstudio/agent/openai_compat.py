"""OpenAI 兼容接口的模型适配器（/chat/completions 加函数调用）。只用标准库，不引入新的依赖。

一个适配器覆盖所有讲这套接口的服务：换一家只换三样——Base URL、模型名、放密钥的环境变量的名字。
这里没有针对任何一家的特殊处理。

密钥只从环境变量读进内存：不写进配置、会话、日志；报错信息里出现密钥时会被替换掉。
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

from .models import ModelClient, ModelError, ModelTurn, ToolCall, register_adapter

RETRY_STATUS = (408, 409, 429, 500, 502, 503, 504)
STOP = {"stop": "end", "tool_calls": "tool_use", "function_call": "tool_use", "length": "max_tokens",
        "content_filter": "refusal"}


class OpenAICompatModel(ModelClient):
    def __init__(self, model: str, *, base_url: str, api_key: str, name: str | None = None, secret_env: str = "",
                 timeout_s: float = 180.0, max_tokens: int = 4096, max_retries: int = 3, replay_reasoning: bool = False,
                 extra_body: dict | None = None):
        if not base_url.startswith(("http://", "https://")):
            raise ValueError(f"Base URL 要以 http:// 或 https:// 开头：{base_url!r}")
        if not api_key:
            raise ValueError("没有 API 密钥")
        self.model, self.base_url, self._key = model, base_url.rstrip("/"), api_key
        self.name = name or f"openai-compatible:{model}"
        self.secret_env = secret_env          # 密钥来自哪个环境变量（只记名字）；命令行据此把它从进程环境里拿掉
        self.timeout_s, self.max_tokens, self.max_retries = float(timeout_s), int(max_tokens), int(max_retries)
        self.replay_reasoning, self.extra_body = bool(replay_reasoning), dict(extra_body or {})

    def __repr__(self) -> str:                # 不把密钥带进任何打印
        return f"OpenAICompatModel({self.name!r}, base_url={self.base_url!r})"

    def _clean(self, text: str) -> str:
        return text.replace(self._key, "<密钥>") if self._key else text

    # ------------------------------------------------------------------ 中立格式 → 接口格式
    def _messages(self, system: str, messages: list[dict]) -> list[dict]:
        out = [{"role": "system", "content": system}] if system else []
        for m in messages:
            role = m.get("role")
            if role == "user":
                out.append({"role": "user", "content": m.get("content") or ""})
            elif role == "assistant":
                a: dict = {"role": "assistant", "content": m.get("text") or ""}
                calls = m.get("tool_calls") or []
                if calls:
                    a["tool_calls"] = [{"id": c["id"], "type": "function",
                                        "function": {"name": c["name"],
                                                     "arguments": json.dumps(c.get("arguments") or {}, ensure_ascii=False)}}
                                       for c in calls]
                reasoning = (m.get("raw") or {}).get("reasoning_content") if isinstance(m.get("raw"), dict) else None
                if self.replay_reasoning and reasoning:
                    a["reasoning_content"] = reasoning
                if a["content"] or calls:      # 既没有文字也没有工具调用的空回合不回传（有的服务会拒绝）
                    out.append(a)
            elif role == "tool":
                out.append({"role": "tool", "tool_call_id": m.get("tool_call_id") or "", "content": m.get("content") or ""})
        return out

    @staticmethod
    def _tools(tools: list[dict]) -> list[dict]:
        return [{"type": "function", "function": {"name": t["name"], "description": t.get("description", ""),
                                                  "parameters": t.get("input_schema") or {"type": "object", "properties": {}}}}
                for t in tools]

    # ------------------------------------------------------------------ 调用
    def _post(self, body: dict) -> dict:
        data = json.dumps(body, ensure_ascii=False).encode()
        last = ""
        for attempt in range(self.max_retries + 1):
            req = urllib.request.Request(self.base_url + "/chat/completions", data=data, method="POST",
                                         headers={"Authorization": f"Bearer {self._key}", "Content-Type": "application/json"})
            wait = min(2.0 ** attempt, 20.0)
            try:
                with urllib.request.urlopen(req, timeout=self.timeout_s) as r:
                    return json.loads(r.read())
            except urllib.error.HTTPError as e:
                text = self._clean(e.read().decode("utf-8", "replace")[:600])
                last = f"HTTP {e.code}：{text}"
                if e.code not in RETRY_STATUS:
                    raise ModelError(f"模型服务拒绝了请求（{self.name}）：{last}") from None
                ra = e.headers.get("Retry-After") if e.headers else None
                if ra and ra.strip().isdigit():
                    wait = min(float(ra), 60.0)
            except (urllib.error.URLError, TimeoutError, ConnectionError, json.JSONDecodeError) as e:
                last = self._clean(f"{type(e).__name__}: {str(e)[:300]}")
            if attempt < self.max_retries:
                time.sleep(wait)
        raise ModelError(f"模型服务调用失败（{self.name}，重试 {self.max_retries} 次后仍然失败）：{last}")

    def complete(self, *, system: str, messages: list[dict], tools: list[dict]) -> ModelTurn:
        body = {"model": self.model, "messages": self._messages(system, messages), "max_tokens": self.max_tokens}
        if tools:
            body["tools"] = self._tools(tools)
        body |= self.extra_body
        r = self._post(body)
        try:
            choice = r["choices"][0]
            msg = choice.get("message") or {}
        except (KeyError, IndexError, TypeError):
            raise ModelError(f"模型服务返回了看不懂的内容（{self.name}）：{self._clean(json.dumps(r, ensure_ascii=False)[:300])}")
        calls = []
        for i, tc in enumerate(msg.get("tool_calls") or []):
            fn = tc.get("function") or {}
            raw_args = fn.get("arguments")
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) and raw_args.strip() else (raw_args or {})
                if not isinstance(args, dict):
                    raise ValueError("参数不是对象")
            except (json.JSONDecodeError, ValueError):
                args = {"_unparsed": str(raw_args)[:500]}       # 交给工具运行时去报“参数不符合定义”，模型据此改正
            calls.append(ToolCall(id=tc.get("id") or f"call_{i}", name=fn.get("name") or "", arguments=args))
        u = r.get("usage") or {}
        usage = {"input_tokens": u.get("prompt_tokens") or 0, "output_tokens": u.get("completion_tokens") or 0,
                 "reasoning_tokens": (u.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0,
                 "cached_tokens": (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0, "model_calls": 1}
        finish = choice.get("finish_reason") or ""
        raw = {"reasoning_content": msg["reasoning_content"]} if msg.get("reasoning_content") else None
        return ModelTurn(text=msg.get("content") or "", tool_calls=calls,
                         stop="tool_use" if calls else STOP.get(finish, "end"), usage=usage, raw=raw)


def from_profile(profile: dict, *, name: str = "") -> OpenAICompatModel:
    """按登记的模型配置建适配器。配置里只有放密钥的环境变量的名字；密钥在这一刻从环境里读。"""
    env = profile.get("api_key_env") or "OPENAI_API_KEY"
    key = os.environ.get(env)
    if not key:
        raise ValueError(f"环境变量 {env} 没有设置：把模型服务的 API 密钥放进它（例如 export {env}=…），密钥不写进配置")
    opt = profile.get("options") or {}
    return OpenAICompatModel(profile["model"], base_url=profile.get("base_url") or "", api_key=key, secret_env=env,
                             name=name or f"openai-compatible:{profile['model']}",
                             **{k: opt[k] for k in ("timeout_s", "max_tokens", "max_retries", "replay_reasoning", "extra_body")
                                if k in opt})


def _from_env(model: str) -> OpenAICompatModel:
    """不登记配置、直接写 “openai-compatible:<模型名>” 时：用 OPENAI_BASE_URL 与 OPENAI_API_KEY。"""
    base = os.environ.get("OPENAI_BASE_URL")
    if not base:
        raise ValueError("没有设置 OPENAI_BASE_URL。更方便的做法是登记一个模型配置：cyber agent model-set <名字> "
                         "--provider openai-compatible --model-name <模型> --base-url <地址> --api-key-env <环境变量名>")
    return from_profile({"model": model, "base_url": base, "api_key_env": "OPENAI_API_KEY"})


register_adapter("openai-compatible", _from_env)
PROFILE_BUILDERS = {"openai-compatible": from_profile}
