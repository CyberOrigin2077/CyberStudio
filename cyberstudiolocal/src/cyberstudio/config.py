"""路径、身份与运行环境配置。

数据放在哪里（从上到下，先命中的生效）：
  CYBER_HOME     实验库目录
  CYBER_VAULT    隐藏参数、审计种子与角色令牌
  CYBER_ROOT     数据根目录；实验库是它下面的 var/，vault 是它下面的 vault/
  默认           从源码检出运行（含可编辑安装）时是仓库根目录；装成包使用时是 ~/.cyberstudio

身份：
  CYBER_ROLE     researcher | platform | auditor | owner:<team> （默认 researcher）
  CYBER_SESSION  外部科研会话名，用于活动记录
  CYBER_TOKEN    特权角色令牌（缺省时尝试从 vault/tokens/<role>.token 读取）
"""
from __future__ import annotations

import os
import platform
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent


def _source_root() -> Path | None:
    """从源码检出运行（含可编辑安装）时返回仓库根目录；装成包时没有这个目录，返回 None。"""
    root = PACKAGE_DIR.parents[1]
    return root if PACKAGE_DIR.parent.name == "src" and (root / "pyproject.toml").is_file() else None


SOURCE_ROOT = _source_root()
USER_ROOT_NAME = ".cyberstudio"

ROLES = ("researcher", "platform", "auditor", "owner", "viewer")
PRIVILEGED_ROLES = ("platform", "auditor", "owner")


def data_root() -> Path:
    """数据根目录：实验库（var/）、vault 与各提供方下载的内容默认都在它下面。"""
    env = os.environ.get("CYBER_ROOT")
    if env:
        return Path(env).expanduser().resolve()
    return SOURCE_ROOT or (Path.home() / USER_ROOT_NAME)


def install_mode() -> str:
    """source：从源码检出运行；package：装成包使用。"""
    return "source" if SOURCE_ROOT else "package"


def cyber_home() -> Path:
    env = os.environ.get("CYBER_HOME")
    return Path(env).expanduser().resolve() if env else (data_root() / "var").resolve()


def vault_dir() -> Path:
    env = os.environ.get("CYBER_VAULT")
    return Path(env).expanduser().resolve() if env else (data_root() / "vault").resolve()


class AuthenticationError(PermissionError):
    """点名要特权身份（--as、CYBER_ROLE 或参数），却没有通过认证。不降级成别的身份继续执行。"""


@dataclass(frozen=True)
class Principal:
    """调用者身份。role 决定权限，session 用于研究活动记录。"""

    role: str
    session: str = ""
    team: str = ""  # owner:<team> 时的团队，如 retarget / mimic / mech
    authenticated: bool = False

    @property
    def name(self) -> str:
        base = self.role if not self.team else f"{self.role}:{self.team}"
        return f"{base}@{self.session}" if self.session else base


def token_hash(tok: str) -> str:
    import hashlib
    return hashlib.sha256(tok.encode()).hexdigest()


def recorded_vault(store=None) -> Path:
    """初始化时登记在实验库中的 vault 路径优先；调用方的 CYBER_VAULT 不能改变认证或秘密来源。"""
    if store is not None:
        v = store.meta("vault_path")
        if v:
            return Path(v)
    return vault_dir()


def _read_token_file(role: str, vault: Path) -> str | None:
    p = vault / "tokens" / f"{role}.token"
    try:
        return p.read_text().strip()
    except OSError:
        return None


def resolve_principal(role: str | None = None, session: str | None = None, token: str | None = None,
                      store=None) -> Principal:
    """解析当前身份。特权角色必须持有令牌，且令牌摘要与实验库初始化时登记的摘要一致；
    否则抛 AuthenticationError。传入 store 时不信任调用方环境里的 CYBER_VAULT。"""
    raw = (role or os.environ.get("CYBER_ROLE") or "researcher").strip()
    team = ""
    if raw.startswith("owner:"):
        raw, team = "owner", raw.split(":", 1)[1]
    if raw not in ROLES:
        raise ValueError(f"未知角色 {raw!r}，可选 {ROLES}")
    sess = session if session is not None else os.environ.get("CYBER_SESSION", "")
    if raw in PRIVILEGED_ROLES:
        file_tok = _read_token_file(raw, recorded_vault(store))
        # 操作员便利：能读（登记的）vault 即可自动取令牌。CYBER_STRICT_TOKENS=1 时必须显式提供令牌。
        fallback = None if os.environ.get("CYBER_STRICT_TOKENS") == "1" else file_tok
        supplied = token or os.environ.get("CYBER_TOKEN") or fallback
        expected_hash = store.meta(f"token_sha256:{raw}") if store is not None else None
        if expected_hash:
            ok = supplied is not None and token_hash(supplied) == expected_hash
        else:   # 引导阶段（实验库尚未登记令牌摘要）：与 vault 文件比对
            ok = file_tok is not None and supplied == file_tok
        if not ok:
            why = "没有给令牌" if supplied is None else "令牌不对"
            if store is not None:
                store.log_access(Principal(role=raw, session=sess, team=team), "auth", f"role:{raw}", False, why)
            raise AuthenticationError(f"不能以 {raw} 身份执行：{why}。令牌在初始化实验库时生成，放在 vault 里，"
                                      "用环境变量 CYBER_TOKEN 给出；还没有初始化的话，先执行 cyber --as platform init")
        return Principal(role=raw, session=sess, team=team, authenticated=True)
    return Principal(role=raw, session=sess, team=team, authenticated=raw in ("researcher", "viewer"))


@lru_cache(maxsize=1)
def environment_lock() -> dict:
    """运行环境锁：进入缓存键与运行清单，保证复现可追溯。"""
    versions = {"python": platform.python_version()}
    for mod in ("numpy", "scipy", "pydantic", "mujoco"):
        try:
            versions[mod] = __import__(mod).__version__
        except Exception:  # pragma: no cover - optional
            versions[mod] = None
    from . import __version__

    versions["cyberstudio"] = __version__
    versions["platform"] = f"{sys.platform}-{platform.machine()}"
    return versions


def hardware_fingerprint() -> str:
    return f"{platform.system()}-{platform.machine()}-{platform.processor() or 'cpu'}"
