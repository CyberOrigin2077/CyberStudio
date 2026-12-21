"""模型适配：平台自己的中立消息格式与 ModelClient 接口。

消息（一个会话是这样一串字典，全部可以存成 JSON）：
  {"role": "user", "content": "<文字>"}
  {"role": "assistant", "text": "<文字>", "tool_calls": [{"id", "name", "arguments"}], "raw": <提供方原样内容，可无>}
  {"role": "tool", "tool_call_id": "...", "name": "...", "content": "<JSON 文本>", "is_error": false}

适配器把这串消息翻译成各家接口的格式，再把回应翻译回 ModelTurn。有的提供方要求把上一步的原样内容（例如思考块）
在同一轮里原封不动传回去，适配器把它放在 raw 里，循环负责保存并带回，不解释其中的内容。

工具定义用 JSON Schema：{"name", "description", "input_schema"}。

这里不含任何具体提供方的代码。每个提供方一个独立的适配器模块，用 register_adapter 登记，按 “<提供方>:<模型名>” 选用。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict


@dataclass
class ModelTurn:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    stop: str = "end"                  # end | tool_use | max_tokens | refusal | error
    usage: dict = field(default_factory=dict)
    raw: Any = None                    # 提供方原样内容；必须能存成 JSON


class ModelError(Exception):
    """模型服务调用失败（网络、限流、被拒绝、返回内容看不懂）。信息里不含密钥。"""


class ModelClient:
    """一次无状态的模型调用：历史由调用方传入。"""
    name = ""

    def complete(self, *, system: str, messages: list[dict], tools: list[dict]) -> ModelTurn:
        raise NotImplementedError


class ScriptedModel(ModelClient):
    """按脚本回应：每一步是一个 ModelTurn，或一个函数 (messages) -> ModelTurn（可以读前面工具的结果再决定）。

    用于测试、演示，以及不需要语言模型的固定流程。脚本用完后给出一句结束语。"""

    def __init__(self, steps: list, name: str = "scripted"):
        self.steps, self.name, self.calls = list(steps), name, []

    def complete(self, *, system: str, messages: list[dict], tools: list[dict]) -> ModelTurn:
        self.calls.append({"system": system, "n_messages": len(messages), "tools": [t["name"] for t in tools]})
        if not self.steps:
            return ModelTurn(text="（脚本已结束）")
        step = self.steps.pop(0)
        return step(messages) if callable(step) else step


ADAPTERS: dict[str, Callable[[str], ModelClient]] = {}


def register_adapter(provider: str, factory: Callable[[str], ModelClient]) -> None:
    ADAPTERS[provider] = factory


PROFILE_PREFIX = "model_profile:"


def _load_adapters() -> dict:
    """载入随平台带的适配器模块（各自登记自己）。返回 “提供方 → 按配置建适配器的函数”。"""
    from . import openai_compat
    return dict(openai_compat.PROFILE_BUILDERS)


def profile(store, name: str) -> dict | None:
    import json
    raw = store.meta(PROFILE_PREFIX + name) if store is not None else None
    return json.loads(raw) if raw else None


def get_model(spec: str, store=None) -> ModelClient:
    """取一个模型：spec 是登记过的模型配置的名字（cyber agent model-set），或者 “<提供方>:<模型名>”。"""
    builders = _load_adapters()
    prof = profile(store, spec or "")
    if prof is not None:
        if prof["provider"] not in builders:
            raise ValueError(f"模型配置 {spec!r} 用的提供方 {prof['provider']!r} 没有适配器；已有：{'、'.join(sorted(builders))}")
        return builders[prof["provider"]](prof, name=spec)
    provider, _, name = (spec or "").partition(":")
    if provider not in ADAPTERS:
        have = "、".join(sorted(ADAPTERS)) or "（还没有接入任何提供方的适配器）"
        raise ValueError(f"没有名为 {spec!r} 的模型配置，也没有 {provider!r} 这个提供方的适配器；已有的提供方：{have}")
    return ADAPTERS[provider](name)


def last_tool_result(messages: list[dict], name: str) -> Any:
    """脚本和测试用：取最近一次某个工具的结果（已解析的 JSON）。"""
    import json
    for m in reversed(messages):
        if m.get("role") == "tool" and m.get("name") == name:
            return json.loads(m["content"])
    return None
