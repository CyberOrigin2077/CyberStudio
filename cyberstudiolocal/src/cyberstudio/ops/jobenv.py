"""作业的环境变量与密钥。作业看得到哪些变量由这里的白名单定，不从平台进程继承。

普通作业（适配器）在本机、本机后台（localhost）与 ssh 主机上是同一份名单：
  A 执行主机自己的值：HOST_VARS，加上执行环境登记的 pass_env（登记里只有名字）
  B 平台给的：PLATFORM_VARS
  C 执行环境登记的：env 是字面值；secret_env 是密钥的引用，平台授权过（secret grant），启动之前才从平台进程的环境里取值
  D 末检：B 之外的 CYBER_ 变量、SSH 的变量、封存内容的位置，出现一个就不启动
平台自己读封存内容的子进程用 sealed_env，只由平台的代码直接调用，登记与清单里没有这个选项。

密钥的值不进实验库、启动脚本、命令行与运行记录：登记与授权只有名字；作业自己打印出来的，入库之前按字面换成 ***（mask.py）。
"""
from __future__ import annotations

import json
import os
import re
import shlex

from ..ids import digest, utcnow
from .common import OpContext, OpFailure
from .mask import MASKED, MIN_SECRET, Mask

HOST_VARS = ("PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "TMPDIR")
GPU_VAR = "CUDA_VISIBLE_DEVICES"         # 登记里可以写：指定卡号，或 auto 表示启动时挑一张
PLATFORM_VARS = ("CYBER_ADAPTER", "CYBER_RUN_ID", "CYBER_ROLE", "CYBER_GPU", GPU_VAR, "PYTHONPATH")
SCHEMA = "RuntimeEnv.v2"                 # 登记的格式；没有这个字段的是 v1：变量的值原样存，里面可能有密钥
META_PREFIX = "runtime_env:"
GRANT_PREFIX = "secret_grant:"           # secret_grant:<执行环境>:<变量名> → 谁、什么时候
MODEL_PREFIX = "model_profile:"          # 与 agent/models.py 的 PROFILE_PREFIX 相同；执行路径不依赖代理的包
MODEL_KEY = "OPENAI_API_KEY"             # 没有登记模型配置时，适配器默认用的密钥

_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_SENSITIVE = re.compile(r"(^|_)((API|ACCESS|PRIVATE|SECRET|AUTH|SIGNING|ENCRYPTION)_?KEY|TOKEN|SECRET|PASSW(OR)?D|PASSPHRASE"
                        r"|CREDENTIALS?)$|_(PWD|PAT)$", re.I)
_KEY_LIKE = re.compile(r"sk-|gh[opsu]_|github_pat_|glpat-|hf_|xox[abp]-|AKIA|AIza|-----BEGIN"
                       r"|[A-Za-z][A-Za-z0-9+.-]*://[^/\s@]*:[^/\s@]+@")           # 最后一种：网址里带着密码


# ---------------------------------------------------------------------------------------------- 规矩
def sensitive(name: str) -> bool:
    """名字像是放密钥的变量。"""
    return bool(_SENSITIVE.search(name))


def key_like(value: str) -> bool:
    """值像是密钥本身，或者带着密码的网址。"""
    return bool(_KEY_LIKE.match(value.strip()))


def never(name: str) -> bool:
    """怎么登记都不给普通作业的变量：B 之外的 CYBER_（令牌、vault 与实验库的位置）、SSH 的、封存内容的位置。"""
    return (name.startswith("CYBER_") and name not in PLATFORM_VARS) or name.startswith("SSH_") or name.endswith("VAULT")


def _reserved(name: str) -> bool:
    """登记与授权里不许出现的变量：上面那些，连同平台自己给的 CYBER_ 变量。"""
    return never(name) or name.startswith("CYBER_")


def _plain(name: str, value: str = "") -> bool:
    """可以按字面值登记、按字面值下发的变量。"""
    return bool(_NAME.fullmatch(name)) and not (_reserved(name) or sensitive(name) or key_like(value))


def _check_name(name: str) -> None:
    if key_like(name):
        raise ValueError("要填的是环境变量的名字，不是密钥本身")
    if not _NAME.fullmatch(name):
        raise ValueError(f"{name!r} 不是合法的变量名（字母、数字、下划线，不以数字开头）")


def secret_paths(doc, path: str = "") -> list[str]:
    """一份配置里哪些地方像是放了密钥，只给出位置。"""
    if isinstance(doc, dict):
        return [p for k, v in doc.items() for p in (
            [f"{path}{k}"] if sensitive(str(k)) and isinstance(v, str) and v else secret_paths(v, f"{path}{k}."))]
    if isinstance(doc, (list, tuple)):
        return [p for i, v in enumerate(doc) for p in secret_paths(v, f"{path}{i}.")]
    return [path.rstrip(".")] if isinstance(doc, str) and key_like(doc) else []


# ---------------------------------------------------------------------------------------------- 密钥的授权
def grants(store) -> list[dict]:
    """哪个执行环境可以用哪把密钥（平台进程的环境变量），谁授权的、什么时候。"""
    rows = store.q("SELECT key, value FROM meta WHERE key LIKE ? ORDER BY key", (GRANT_PREFIX + "%",))
    keys = [(r["key"][len(GRANT_PREFIX):].split(":", 1), json.loads(r["value"])) for r in rows]
    return [{"name": var, "runtime": runtime} | doc for (runtime, var), doc in keys]


def grant(store, runtime: str, var: str, by: str) -> dict:
    _check_name(var)
    if why := _platform_only(store, var):
        raise ValueError(why)
    doc = {"by": by, "at": utcnow()}
    store.meta(f"{GRANT_PREFIX}{runtime}:{var}", json.dumps(doc, ensure_ascii=False))
    return {"name": var, "runtime": runtime} | doc


def revoke(store, runtime: str, var: str) -> None:
    with store.tx() as c:
        if not c.execute("DELETE FROM meta WHERE key=?", (f"{GRANT_PREFIX}{runtime}:{var}",)).rowcount:
            raise KeyError(f"执行环境 {runtime} 没有得到过这个授权")


def _model_keys(store) -> set[str]:
    rows = store.q("SELECT value FROM meta WHERE key LIKE ?", (MODEL_PREFIX + "%",))
    return {json.loads(r["value"]).get("api_key_env") or MODEL_KEY for r in rows} | {MODEL_KEY}


def _platform_only(store, var: str) -> str:
    """平台自己用的变量，授权也不给，换个名字也不给。返回原因，可以给就是空串。"""
    if _reserved(var):
        return f"{var} 是平台自己的变量，不能给作业"
    if var in _model_keys(store):
        return f"{var} 是模型配置用的密钥，不能给作业"
    return ""


def _variable(ref: str) -> str:
    """密钥的引用 → 平台进程的环境变量名；不合写法就是空串。"""
    kind, _, var = str(ref).partition(":")
    return var if kind == "env" and _NAME.fullmatch(var) else ""


def _refused(store, runtime: str, ref: str) -> str:
    """这个执行环境能不能用这把密钥。返回不能用的原因（只说变量名），能用就是空串。"""
    var = _variable(ref)
    if not var or key_like(var):
        return "密钥的引用要写成 env:<环境变量名>，现在只支持这一种"
    if why := _platform_only(store, var):
        return why
    if store.meta(f"{GRANT_PREFIX}{runtime}:{var}") is None:
        return f"执行环境 {runtime} 没有得到 {var} 的授权：cyber --as platform secret grant {var} --runtime {runtime}"
    return ""


def _unusable(var: str) -> str:
    """授权过的密钥现在取不取得到值。"""
    value = os.environ.get(var)
    if not value:
        return f"环境变量 {var} 没有设置（在启动平台的终端里设置，不要写进文件）"
    if len(value) < MIN_SECRET:
        return f"{var} 的值不到 {MIN_SECRET} 个字符，没法可靠地打码"
    return ""


def _not_passable(store, name: str) -> str:
    """pass_env 只带普通变量：平台的密钥换个登记的写法也带不走。"""
    if sensitive(name) or name in _model_keys(store) or any(g["name"] == name for g in grants(store)):
        return f"{name} 是密钥，不能写进 pass_env：改用 secret_env，并由平台授权"
    return ""


# ---------------------------------------------------------------------------------------------- 执行环境的登记
def check_registration(store, runtime: str, env: dict[str, str], pass_env: list[str], secret_env: dict[str, str]) -> None:
    """登记之前的校验，不合规矩就抛 ValueError。报错只写变量名。"""
    names = [*env, *pass_env, *secret_env]
    for n in names:
        _check_name(n)
        if never(n):
            raise ValueError(f"{n} 不能给作业：平台的令牌与位置、SSH 的变量、封存内容的位置都不下发")
        if n in HOST_VARS or (n in PLATFORM_VARS and not (n == GPU_VAR and n in env)):
            raise ValueError(f"{n} 由平台决定，不用登记" + ("：搜索路径写 --pythonpath" if n == "PYTHONPATH" else ""))
        if names.count(n) > 1:
            raise ValueError(f"{n} 登记了不止一次")
    for n, v in env.items():
        if not _plain(n, v):
            raise ValueError(f"{n} 像是密钥，实验库里不存它的值：改用 secret_env（--secret-env {n}=env:<放密钥的环境变量名>）")
    for why in [_not_passable(store, n) for n in pass_env] + [_refused(store, runtime, r) for r in secret_env.values()]:
        if why:
            raise ValueError(why)


def clean(doc: dict) -> dict:
    """读出来的登记里，去掉不下发的变量：没有迁移的旧登记、旧程序写进来的，都可能有。去掉了哪些记在 dropped，只有名字。"""
    parts = {"env": {k: v for k, v in (doc.get("env") or {}).items() if _plain(k, str(v))},
             "pass_env": [n for n in doc.get("pass_env") or [] if _plain(n)],
             "secret_env": {k: r for k, r in (doc.get("secret_env") or {}).items()
                            if _NAME.fullmatch(k) and not _reserved(k) and _variable(r)}}
    dropped = sorted({n for k, kept in parts.items() for n in doc.get(k) or () if n not in kept})
    return doc | parts | ({"dropped": dropped} if dropped else {})


def upgrade(doc: dict) -> dict:
    """v1 的登记改成 v2（迁移用）：CYBER_ 与 SSH 的变量删掉，像密钥的换成同名环境变量的引用，值不留。
    登记了主机的，以前作业拿得到那台主机的整个登录环境；换成白名单，最可能缺的是库路径，带上。"""
    if doc.get("schema_version") == SCHEMA:
        return doc
    new = clean(doc)
    secret = [n for n in new.pop("dropped", []) if _NAME.fullmatch(n) and not _reserved(n)]
    return new | {"schema_version": SCHEMA, "pass_env": ["LD_LIBRARY_PATH"] if doc.get("host") else [],
                  "secret_env": {n: f"env:{n}" for n in secret}} | ({"needs_secret": secret} if secret else {})


def runtime_env(store, name: str) -> dict | None:
    raw = store.meta(META_PREFIX + name)
    return clean(json.loads(raw)) if raw else None


def runtime_envs(store) -> list[dict]:
    rows = store.q("SELECT key, value FROM meta WHERE key LIKE ? ORDER BY key", (META_PREFIX + "%",))
    return [{"name": r["key"][len(META_PREFIX):], **clean(json.loads(r["value"]))} for r in rows]


def runtime_env_digest(store, name: str) -> str:
    """执行环境的摘要：解释器、搜索路径、主机、变量的名字、字面值与密钥的引用，没有密钥的值。
    说明、登记者，以及轮询间隔、显卡上限这些只管调度的不算。没有登记就是空串。"""
    doc = runtime_env(store, name)
    return digest({k: doc.get(k) or None for k in ("python", "pythonpath", "host", "workdir", "sync", "env", "pass_env",
                                                   "secret_env")}) if doc else ""


def problems(store, rt: dict) -> list[str]:
    """一个执行环境的变量现在有什么要处理的（cyber doctor 用）。"""
    out = []
    for n, ref in (rt.get("secret_env") or {}).items():
        why = _refused(store, rt["name"], ref) or _unusable(_variable(ref))
        if why:
            out.append(f"密钥 {n}：{'迁移时从登记里去掉了值。' if n in rt.get('needs_secret', ()) else ''}{why}")
    out += [why for n in rt.get("pass_env") or [] if (why := _not_passable(store, n))]
    if rt.get("dropped"):
        out.append(f"登记里有不下发的变量：{'、'.join(rt['dropped'])}。重新登记一次，密钥改用 --secret-env")
    return out


# ---------------------------------------------------------------------------------------------- 作业的环境
def _last_check(names) -> None:
    if bad := sorted(n for n in names if never(n)):
        raise OpFailure("denied", f"作业的环境里有不该有的变量，没有启动：{'、'.join(bad)}", return_to="platform")


class JobEnv:
    """一个普通作业的环境：HOST_VARS 与 pass_env 里的名字取执行主机自己的值，give 里的值由平台给。load() 之后才有密钥。"""

    def __init__(self, ctx: OpContext, rt: dict | None):
        rt = rt or {}
        self.ctx, self.runtime = ctx, rt.get("name") or ""
        self.pass_env, self.secret_env = list(rt.get("pass_env") or ()), dict(rt.get("secret_env") or {})
        self.give = {k: str(v) for k, v in (rt.get("env") or {}).items()}
        if rt.get("pythonpath"):
            self.give["PYTHONPATH"] = os.pathsep.join(rt["pythonpath"])
        self.give |= {"CYBER_ADAPTER": "1", "CYBER_RUN_ID": ctx.run_id, "CYBER_ROLE": "researcher"}
        self.mask, self.logs = Mask(), True         # logs：主机上的日志能不能取回来
        if rt.get("dropped"):
            ctx.log(f"执行环境 {self.runtime} 的登记里有不下发的变量：{'、'.join(rt['dropped'])}")

    def load(self) -> None:
        """启动之前：核对授权，取密钥的值。没有授权、取不到值的，不启动；报错只写变量名。"""
        store, got = self.ctx.store, {}
        no = [_not_passable(store, n) for n in self.pass_env] + [_refused(store, self.runtime, r) for r in self.secret_env.values()]
        for why in no:
            if why:
                store.log_access(self.ctx.principal, "secret.use", self.runtime, False, why)
                raise OpFailure("denied", why, return_to="platform")
        for name, ref in self.secret_env.items():
            var = _variable(ref)
            if why := _unusable(var):
                raise OpFailure("unavailable", f"作业要用的密钥 {name} 取不到：{why}", return_to="platform")
            got[name] = os.environ[var]
        if got:
            store.log_access(self.ctx.principal, "secret.use", self.runtime, True,
                             f"{self.ctx.run_id} 用到 {'、'.join(sorted(map(_variable, self.secret_env.values())))}")
        self.give |= got
        self.mask = Mask(got.values())

    def reattach(self) -> None:
        """接回已经在跑的作业：不用密钥，也就不核对、不要求。主机上的日志是原文，环境里恰好还有密钥才能打码；缺了就不取回来。"""
        values = {var: os.environ.get(var) or "" for var in map(_variable, self.secret_env.values())}
        self.mask = Mask(v for v in values.values() if len(v) >= MIN_SECRET)
        if gone := sorted(var for var, v in values.items() if len(v) < MIN_SECRET):
            self.logs = False
            self.ctx.log(f"接回的作业用到密钥 {'、'.join(gone)}，这个进程的环境里没有，没法按它打码：日志留在主机上，不取回")

    def local(self) -> dict[str, str]:
        """本机（前台与 localhost）作业的环境。"""
        if bad := [n for n in self.pass_env if key_like(os.environ.get(n, ""))]:
            raise OpFailure("denied", f"pass_env 里的 {'、'.join(bad)} 现在的值像是密钥，没有启动：改用 secret_env", return_to="platform")
        env = {n: os.environ[n] for n in (*HOST_VARS, *self.pass_env) if n in os.environ} | self.give
        _last_check(env)
        return env

    def remote_script(self, command: str) -> str:
        """ssh 主机上执行 command 的脚本片段：只有名单里的变量进得去。

        密钥随脚本从标准输入过去，在 shell 里导出，不上任何命令行。登录环境里名单之外的用 env -u 去掉（命令行上只有名字）：
        unset 去不掉只读的变量、导出的函数，和名字不是标识符的。"""
        names = list(dict.fromkeys([*HOST_VARS, *self.pass_env, *self.give]))
        _last_check(names)
        exports = "\n".join(f"export {k}={shlex.quote(v)}" for k, v in sorted(self.give.items()))
        return f"""(
set +xv
{exports}
env -0 | {{
  drop=()
  while IFS= read -r -d '' kv; do
    case "${{kv%%=*}}" in {"|".join(names)}) ;; *) drop+=(-u "${{kv%%=*}}") ;; esac
  done
  [ ${{#drop[@]}} -gt 0 ] || {{ echo "看不到登录环境里有哪些变量，没法按白名单启动" >&2; exit 78; }}
  exec env "${{drop[@]}}" {command}
}}
)"""


def sealed_env(give: dict[str, str], pass_env: tuple[str, ...] = ()) -> dict[str, str]:
    """平台自己读封存内容的子进程的环境：A，加上调用者给的与点名透传的，别的都不带。和普通作业只差一样：可以有封存内容的位置。"""
    env = {n: os.environ[n] for n in (*HOST_VARS, *pass_env) if n in os.environ} | give
    _last_check(n for n in env if n.startswith(("CYBER_", "SSH_")))
    return env


# ---------------------------------------------------------------------------------------------- 旧的启动脚本
_EXPORT = re.compile(r"^export ([A-Za-z_][A-Za-z0-9_]*)=('(?:[^']|'\"'\"')*'|[^\s']*)$", re.M)


def scrub_script(text: str) -> tuple[str, list[str]]:
    """M1 之前的启动脚本（command.sh）里写着变量的值：像密钥的换成占位。返回新的内容与换掉的变量名。"""
    names = []

    def sub(m):
        name, value = m[1], shlex.split(m[2])
        if value == [MASKED] or name in PLATFORM_VARS or _plain(name, "".join(value)):
            return m[0]
        names.append(name)
        return f"export {name}='{MASKED}'"
    return _EXPORT.sub(sub, text), names
