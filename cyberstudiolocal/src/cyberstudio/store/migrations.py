"""实验库的结构版本与迁移。

第 1 版是 M1 之前的建表语句，冻结在 BASELINE 里，不再改；以后对表的改动都写成 MIGRATIONS 里的一步，编号从 2 递增。
新库直接建到最新版。已有的旧库打开时不迁移（Store 抛 StoreMigrationRequired），迁移只由 `cyber store migrate` 执行：
默认只在副本上演练，加 --apply 才改真正的库，而且在维护窗口里改（见 upgrade）。每一步在一个事务里执行，出错就回滚，
库停在上一版。没有反向步骤：要退回就停掉使用这个库的进程，用迁移之前的备份换回 cyber.db（docs/INSTALL.md）。
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import stat
import subprocess
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

from ..ids import utcnow

BASELINE = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS algorithms (
  algo_ref TEXT PRIMARY KEY, algorithm_id TEXT NOT NULL, version TEXT NOT NULL, owner TEXT, namespace TEXT,
  stage TEXT, manifest_json TEXT NOT NULL, manifest_sha TEXT NOT NULL, code_digest TEXT,
  registered_at TEXT, registered_by TEXT, status TEXT DEFAULT 'active');
CREATE TABLE IF NOT EXISTS artifacts (
  artifact_id TEXT PRIMARY KEY, kind TEXT NOT NULL, content_schema TEXT, run_id TEXT, attempt INTEGER,
  node TEXT, output_name TEXT, sha256 TEXT NOT NULL, byte_length INTEGER NOT NULL, uri TEXT NOT NULL,
  media_type TEXT, evidence_kind TEXT NOT NULL, visibility TEXT NOT NULL DEFAULT 'public',
  provenance_json TEXT NOT NULL, summary_json TEXT, created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS artifacts_run ON artifacts(run_id);
CREATE INDEX IF NOT EXISTS artifacts_kind ON artifacts(kind);
CREATE TABLE IF NOT EXISTS lineage (child TEXT NOT NULL, parent TEXT NOT NULL, role TEXT NOT NULL DEFAULT '',
  PRIMARY KEY(child, parent, role));
CREATE INDEX IF NOT EXISTS lineage_parent ON lineage(parent);
CREATE TABLE IF NOT EXISTS refs (name TEXT PRIMARY KEY, artifact_id TEXT NOT NULL, version INTEGER NOT NULL,
  updated_at TEXT, updated_by TEXT);
CREATE TABLE IF NOT EXISTS ref_log (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, version INTEGER,
  artifact_id TEXT, previous TEXT, at TEXT, by TEXT, reason TEXT, evidence_json TEXT);
CREATE TABLE IF NOT EXISTS invalidations (artifact_id TEXT PRIMARY KEY, reason TEXT, by TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS experiments (experiment_id TEXT PRIMARY KEY, title TEXT, kind TEXT, spec_json TEXT,
  spec_sha TEXT, created_at TEXT, created_by TEXT, session TEXT, status TEXT, summary_json TEXT,
  report_artifact TEXT);
CREATE TABLE IF NOT EXISTS runs (
  run_id TEXT PRIMARY KEY, experiment_id TEXT, arm TEXT, seed INTEGER, title TEXT, pipeline TEXT, mode TEXT,
  status TEXT NOT NULL, spec_json TEXT NOT NULL, spec_sha TEXT NOT NULL, plan_json TEXT, lock_json TEXT,
  base_run TEXT, idempotency_key TEXT UNIQUE, principal TEXT, role TEXT, session TEXT, created_at TEXT,
  started_at TEXT, ended_at TEXT, current_attempt INTEGER DEFAULT 1, cancel_requested INTEGER DEFAULT 0,
  progress REAL DEFAULT 0, current_node TEXT, result_json TEXT, evidence_kind TEXT);
CREATE INDEX IF NOT EXISTS runs_exp ON runs(experiment_id);
CREATE TABLE IF NOT EXISTS attempts (run_id TEXT, attempt INTEGER, status TEXT, started_at TEXT, ended_at TEXT,
  heartbeat_at TEXT, worker_pid INTEGER, host TEXT, error TEXT, PRIMARY KEY(run_id, attempt));
CREATE TABLE IF NOT EXISTS node_runs (run_id TEXT, attempt INTEGER, node TEXT, status TEXT, op TEXT,
  cache_key TEXT, cache_hit INTEGER DEFAULT 0, reused_from TEXT, started_at TEXT, ended_at TEXT,
  outputs_json TEXT, metrics_json TEXT, error_json TEXT, PRIMARY KEY(run_id, attempt, node));
CREATE TABLE IF NOT EXISTS events (gseq INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT UNIQUE, run_id TEXT,
  attempt INTEGER, seq INTEGER, node TEXT, ts TEXT, type TEXT, payload_json TEXT, dedupe_key TEXT UNIQUE,
  UNIQUE(run_id, attempt, seq));
CREATE TABLE IF NOT EXISTS cache (cache_key TEXT PRIMARY KEY, op TEXT, node TEXT, outputs_json TEXT, run_id TEXT,
  created_at TEXT);
CREATE TABLE IF NOT EXISTS ledgers (ledger_id TEXT PRIMARY KEY, scope TEXT, resource TEXT, granted REAL,
  used REAL DEFAULT 0, created_at TEXT, created_by TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS ledger_entries (entry_id INTEGER PRIMARY KEY AUTOINCREMENT, ledger_id TEXT, run_id TEXT,
  node TEXT, amount REAL, kind TEXT, reason TEXT, principal TEXT, ts TEXT, idem TEXT UNIQUE);
CREATE TABLE IF NOT EXISTS evaluations (eval_id TEXT PRIMARY KEY, run_id TEXT, node TEXT, task_id TEXT,
  task_version INTEGER, task_status TEXT, domain TEXT, split TEXT, controller TEXT, twin TEXT, n_valid INTEGER,
  n_success INTEGER, success_rate REAL, metrics_json TEXT, evidence_kind TEXT, report_artifact TEXT,
  created_at TEXT);
CREATE TABLE IF NOT EXISTS comparisons (comparison_id TEXT PRIMARY KEY, experiment_id TEXT, runs_json TEXT,
  valid INTEGER, report_artifact TEXT, summary_json TEXT, created_at TEXT, created_by TEXT);
CREATE TABLE IF NOT EXISTS memory_items (item_id TEXT PRIMARY KEY, kind TEXT, title TEXT, body TEXT, status TEXT,
  links_json TEXT, tags_json TEXT, session TEXT, principal TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS memory_log (id INTEGER PRIMARY KEY AUTOINCREMENT, item_id TEXT, at TEXT, by TEXT,
  change_json TEXT);
CREATE TABLE IF NOT EXISTS access_log (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, principal TEXT, role TEXT,
  session TEXT, action TEXT, resource TEXT, allowed INTEGER, reason TEXT);
CREATE TABLE IF NOT EXISTS targets (target_id TEXT PRIMARY KEY, role TEXT, template TEXT, status TEXT,
  commitment TEXT, capabilities_json TEXT, created_at TEXT, notes TEXT);
CREATE TABLE IF NOT EXISTS tasks (task_id TEXT, version INTEGER, status TEXT, spec_json TEXT, digest TEXT,
  created_at TEXT, frozen_at TEXT, frozen_by TEXT, PRIMARY KEY(task_id, version));
CREATE TABLE IF NOT EXISTS feedback (feedback_id TEXT PRIMARY KEY, run_id TEXT, to_owner TEXT, artifact_id TEXT,
  created_at TEXT, created_by TEXT);
"""


class StoreSchemaError(RuntimeError):
    """实验库的结构版本与程序不合，或迁移没有成功。"""


class StoreMigrationRequired(StoreSchemaError):
    """库比程序旧：要先迁移。"""


class StoreTooNew(StoreSchemaError):
    """库比程序新，而且新的结构这份程序打不开。"""


class StoreMigrationError(StoreSchemaError):
    """迁移的一步失败了（已回滚）。"""


class StoreBusy(StoreSchemaError):
    """现在不能迁移：别的进程开着这个库，或者还有没了结的运行。库没有改动。"""


@dataclass(frozen=True)
class Migration:
    number: int                                      # 执行之后库的版本
    name: str
    apply: Callable[[sqlite3.Connection], None]      # 只用 conn.execute：executescript 会先提交事务
    # 执行之后，仍能打开这个库的最低程序版本（那一版程序的 latest()）。没有默认值：每一步都要自己判断并写明，
    # 前面的步骤兼容旧程序，不说明这一步也兼容。只要旧程序的哪一种读写会出错，就写成这一步自己的编号
    compat: int
    # 库之外的收尾（改文件、权限）：只由 upgrade() 在提交之后、维护窗口里执行，连接是 None 时只报告会改什么。要能重复执行：
    # 没做完的记在 meta 里，再执行一次 store migrate --apply 会接着做。返回做了什么，给人看
    after: Callable[[Path, sqlite3.Connection | None], list[str]] | None = None


def _history(c: sqlite3.Connection) -> None:
    c.execute("CREATE TABLE IF NOT EXISTS schema_migrations (number INTEGER PRIMARY KEY, name TEXT NOT NULL,"
              " applied_at TEXT NOT NULL, program_version TEXT)")


def _assets(c: sqlite3.Connection) -> None:
    """算法登记表迁进通用的资产表（assets.py）。

    旧表改名 algorithms_v1，原样保留到 M2 结束；原来的名字换成只读的视图：M1 之前的程序读得到，登记算法时报错，
    不会悄悄另建一张表。位置（清单目录、参与摘要的文件）进资产行；meta 里原来的键也留着，旧程序靠它核对代码。"""
    from ..assets import content_sha
    c.execute("CREATE TABLE assets (asset_type TEXT NOT NULL, asset_id TEXT NOT NULL, version TEXT NOT NULL,"
              " namespace TEXT NOT NULL, owner TEXT, spec_json TEXT NOT NULL, spec_sha TEXT NOT NULL,"
              " digests_json TEXT NOT NULL, content_sha TEXT NOT NULL, location_json TEXT NOT NULL DEFAULT '{}',"
              " status TEXT NOT NULL DEFAULT 'active', registered_at TEXT, registered_by TEXT,"
              " PRIMARY KEY(asset_type, asset_id, version))")
    where = {r[0]: r[1] for r in c.execute("SELECT key, value FROM meta WHERE key LIKE 'algo_base_dir:%' "
                                           "OR key LIKE 'algo_code_paths:%'")}
    rows = c.execute("SELECT algo_ref, algorithm_id, version, owner, namespace, manifest_json, manifest_sha, code_digest,"
                     " registered_at, registered_by, status FROM algorithms").fetchall()
    for ref, aid, version, owner, ns, manifest, msha, code, at, by, status_ in rows:
        digests = {"code": code or ""}
        location = {}
        if f"algo_base_dir:{ref}" in where:
            location["base_dir"] = where[f"algo_base_dir:{ref}"]
        if f"algo_code_paths:{ref}" in where:
            location["code_paths"] = json.loads(where[f"algo_code_paths:{ref}"])
        c.execute("INSERT INTO assets VALUES('implementation',?,?,?,?,?,?,?,?,?,?,?,?)",
                  (aid, version, ns or aid.split(".")[0], owner, manifest, msha, json.dumps(digests),
                   content_sha("implementation", msha, digests), json.dumps(location, ensure_ascii=False),
                   status_ or "active", at, by))
    c.execute("ALTER TABLE algorithms RENAME TO algorithms_v1")
    c.execute("CREATE VIEW algorithms AS SELECT asset_id || '@' || version AS algo_ref, asset_id AS algorithm_id, version,"
              " owner, namespace, COALESCE(json_extract(spec_json, '$.stage'), '') AS stage, spec_json AS manifest_json,"
              " spec_sha AS manifest_sha, json_extract(digests_json, '$.code') AS code_digest, registered_at,"
              " registered_by, status FROM assets WHERE asset_type='implementation'")
    _note_overwritten(c, {r[0]: (r[6], r[7] or "") for r in rows})


def _note_overwritten(c: sqlite3.Connection, registered: dict[str, tuple[str, str]]) -> None:
    """以前同一个版本号可以原地换内容，换掉的内容只留在当时的运行锁里。把对不上现在登记的，按引用汇总记进访问日志，
    历史运行因此仍能查到它用的是哪一份（运行锁与产物的来源记录本身不改写）。"""
    used: dict[str, dict[tuple[str, str], list[str]]] = {}
    for run_id, lock in c.execute("SELECT run_id, lock_json FROM runs WHERE lock_json IS NOT NULL ORDER BY created_at, run_id"):
        for node in (json.loads(lock) or {}).values():
            ref = (node or {}).get("op") or ""
            if "@" in ref and node.get("action") == "execute":      # 固定的节点记的是基线的版本，不是自己执行的
                key = (node.get("manifest_sha") or "", node.get("code_digest") or "")
                runs = used.setdefault(ref, {}).setdefault(key, [])
                if run_id not in runs:
                    runs.append(run_id)
    for ref, contents in sorted(used.items()):
        now = registered.get(ref)
        if set(contents) == {now}:
            continue
        note = {"registered": {"manifest": now[0], "code": now[1]} if now else None,
                "used": [{"manifest": k[0], "code": k[1], "runs": len(v), "first": v[0], "last": v[-1]} for k, v in contents.items()]}
        c.execute("INSERT INTO access_log(ts,principal,role,session,action,resource,allowed,reason) VALUES(?,?,?,?,?,?,?,?)",
                  (utcnow(), "migration", "platform", "", "registry.legacy_conflict", ref, 1, json.dumps(note, ensure_ascii=False)))


def _core_builds(c: sqlite3.Connection) -> None:
    """内置实现的代码分成两部分记（ops/__init__.py）：实现自己的内容留在资产行里，核心构建另立一张只追加的表。

    以前内置实现的代码摘要是整个核心一起算的，同一个版本号可以原地换内容；从这一步起，登记的版本号对应这份程序带的内容，
    不再变。原来的两个摘要留在 legacy_json 里，访问日志也记一条；历史的运行锁与来源记录不改写。"""
    from ..assets import content_sha
    from ..ids import canon_json, digest
    from ..ops import BUILTINS, impl_digest
    from ..schemas import AlgorithmManifest
    c.execute("CREATE TABLE core_builds (digest TEXT PRIMARY KEY, files_json TEXT, program_version TEXT,"
              " recorded_at TEXT NOT NULL, recorded_by TEXT NOT NULL)")
    c.execute("ALTER TABLE assets ADD COLUMN legacy_json TEXT")
    for aid, entry in BUILTINS.items():
        manifest = AlgorithmManifest.model_validate(entry["manifest"]).model_dump(mode="json")
        key = ("implementation", aid, manifest["version"])
        row = c.execute("SELECT spec_sha, digests_json FROM assets WHERE asset_type=? AND asset_id=? AND version=?", key).fetchone()
        if row is None:         # 还没登记过，或登记的是别的版本：历史记录，不动
            continue
        old = {"manifest_sha": row[0], "code_digest": json.loads(row[1]).get("code", "")}
        msha, digests = digest(manifest), {"code": impl_digest(aid)}
        c.execute("UPDATE assets SET spec_json=?, spec_sha=?, digests_json=?, content_sha=?, legacy_json=?"
                  " WHERE asset_type=? AND asset_id=? AND version=?",
                  (canon_json(manifest), msha, json.dumps(digests), content_sha("implementation", msha, digests),
                   json.dumps(old), *key))
        if old["code_digest"]:
            c.execute("INSERT OR IGNORE INTO core_builds(digest,recorded_at,recorded_by) VALUES(?,?,'migration')",
                      (old["code_digest"], utcnow()))
        note = {"from": old, "to": {"manifest_sha": msha, "code_digest": digests["code"]}}
        c.execute("INSERT INTO access_log(ts,principal,role,session,action,resource,allowed,reason) VALUES(?,?,?,?,?,?,?,?)",
                  (utcnow(), "migration", "platform", "", "registry.rebased", f"{aid}@{manifest['version']}", 1, json.dumps(note)))


def _org_observations(c: sqlite3.Connection) -> None:
    """组织观测记录（org/observations.py）。六个维度各一列值、一列状态：known 才有值，两列对不上的写不进来。
    去重键按来源分开：外部写进来的占了一个键，顶不掉平台自己写的那一条。"""
    dims = ", ".join(f"{d} TEXT, {d}_status TEXT NOT NULL CHECK ({d}_status IN ('known', 'absent', 'unknown')"
                     f" AND ({d}_status = 'known') = ({d} IS NOT NULL))"
                     for d in ("host", "host_session", "agent_type", "agent_instance", "parent_instance", "call_id"))
    c.execute("CREATE TABLE org_observations (obs_id INTEGER PRIMARY KEY AUTOINCREMENT, recorded_at TEXT NOT NULL,"
              " observed_at TEXT, writer TEXT NOT NULL, trust TEXT NOT NULL CHECK (trust IN ('platform', 'observed')),"
              f" kind TEXT NOT NULL, outcome TEXT, {dims}, host_client TEXT, host_version TEXT, tool TEXT, run_id TEXT,"
              " payload_json TEXT NOT NULL, dedupe_key TEXT, UNIQUE(trust, dedupe_key))")
    c.execute("CREATE INDEX org_observations_agent ON org_observations(host, host_session, agent_instance)")
    c.execute("CREATE INDEX org_observations_call ON org_observations(call_id)")
    c.execute("CREATE INDEX org_observations_run ON org_observations(run_id)")


def _research_projects(c: sqlite3.Connection) -> None:
    """研究项目（projects.py）的三张表，都只追加：项目；内容的修订，编号最大的一行是现在的内容；关联，挂上与取消各记一行。"""
    c.execute("CREATE TABLE research_projects (project_id TEXT PRIMARY KEY, created_at TEXT NOT NULL, created_by TEXT,"
              " session TEXT)")
    c.execute("CREATE TABLE research_project_revisions (project_id TEXT NOT NULL, revision INTEGER NOT NULL,"
              " doc_json TEXT NOT NULL, doc_sha TEXT NOT NULL, reason TEXT NOT NULL, by TEXT, session TEXT, at TEXT NOT NULL,"
              " PRIMARY KEY(project_id, revision))")
    c.execute("CREATE TABLE research_links (id INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT NOT NULL,"
              " ref_kind TEXT NOT NULL, ref_id TEXT NOT NULL, op TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '',"
              " project_revision INTEGER NOT NULL, by TEXT, session TEXT, at TEXT NOT NULL)")
    c.execute("CREATE INDEX research_links_ref ON research_links(project_id, ref_kind, ref_id)")


def _runtime_env_v2(c: sqlite3.Connection) -> None:
    """执行环境的登记改成 v2（ops/jobenv.py）：密钥的值去掉，换成环境变量的引用。"""
    rows = c.execute("SELECT key, value FROM meta WHERE key LIKE 'runtime_env:%'").fetchall()
    if not rows:
        return
    from ..ops.jobenv import upgrade
    c.execute("PRAGMA secure_delete=ON")             # 换下来的内容清零，不留在库文件的空闲页里
    for key, value in rows:
        c.execute("UPDATE meta SET value=? WHERE key=?", (json.dumps(upgrade(json.loads(value)), ensure_ascii=False), key))


def _research_team(c: sqlite3.Connection) -> None:
    """研究团队（org/team.py）与研究经验（lessons.py）：都只追加。
    现场定义的角色与它的状态变化；代理实例；委派；回报；研究记忆的去重键（同一份经验重复导入不出第二条）；经验被用过的记录。"""
    c.execute("CREATE TABLE team_roles (role_id TEXT NOT NULL, version TEXT NOT NULL, status TEXT NOT NULL, doc_json TEXT NOT NULL,"
              " doc_sha TEXT NOT NULL, project_id TEXT, defined_by TEXT, session TEXT, at TEXT NOT NULL, PRIMARY KEY(role_id, version))")
    c.execute("CREATE TABLE team_role_log (id INTEGER PRIMARY KEY AUTOINCREMENT, role_id TEXT NOT NULL, version TEXT NOT NULL,"
              " op TEXT NOT NULL, from_status TEXT, to_status TEXT, reason TEXT NOT NULL DEFAULT '', by TEXT, at TEXT NOT NULL)")
    c.execute("CREATE TABLE team_agents (instance_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, role_id TEXT NOT NULL,"
              " role_version TEXT NOT NULL, role_sha TEXT NOT NULL, role_status TEXT NOT NULL, parent_instance TEXT NOT NULL,"
              " depth INTEGER NOT NULL, created_at TEXT NOT NULL, created_by TEXT, session TEXT)")
    c.execute("CREATE INDEX team_agents_project ON team_agents(project_id)")
    c.execute("CREATE TABLE team_delegations (delegation_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, from_instance TEXT NOT NULL,"
              " to_instance TEXT NOT NULL, doc_json TEXT NOT NULL, doc_sha TEXT NOT NULL, at TEXT NOT NULL, by TEXT, session TEXT)")
    c.execute("CREATE INDEX team_delegations_project ON team_delegations(project_id)")
    c.execute("CREATE TABLE team_reports (report_id TEXT PRIMARY KEY, delegation_id TEXT NOT NULL, instance_id TEXT NOT NULL,"
              " project_id TEXT NOT NULL, status TEXT NOT NULL, doc_json TEXT NOT NULL, doc_sha TEXT NOT NULL, files_json TEXT NOT NULL,"
              " at TEXT NOT NULL, by TEXT, session TEXT)")
    c.execute("CREATE INDEX team_reports_delegation ON team_reports(delegation_id)")
    c.execute("CREATE TABLE memory_keys (dedupe_key TEXT PRIMARY KEY, item_id TEXT NOT NULL, at TEXT NOT NULL)")
    c.execute("CREATE TABLE lesson_uses (id INTEGER PRIMARY KEY AUTOINCREMENT, item_id TEXT NOT NULL, report_id TEXT,"
              " project_id TEXT, instance_id TEXT, verdict TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', at TEXT NOT NULL, by TEXT)")
    c.execute("CREATE INDEX lesson_uses_item ON lesson_uses(item_id)")


def _private_files(home: Path, conn: sqlite3.Connection | None) -> list[str]:
    """实验库只有自己能读；运行目录里旧的启动脚本去掉密钥的值；重整库文件，以前删改过的内容不留在空闲页里。"""
    from ..ops.jobenv import scrub_script
    said = []
    for p, mode in [(home, 0o700)] + [(home / f"cyber.db{x}", 0o600) for x in ("", "-wal", "-shm")]:
        try:
            now = stat.S_IMODE(p.stat().st_mode)
        except FileNotFoundError:
            continue
        if now != mode:
            said.append(f"{p.name} 的权限 {now:o} → {mode:o}")
            if conn:
                p.chmod(mode)
    for script in sorted(home.glob("runs/*/work/*/command.sh")):
        text, names = scrub_script(script.read_text(errors="surrogateescape"))
        if not names:
            continue
        said.append(f"{script.relative_to(home)} 里的 {'、'.join(names)} 换成占位")
        if conn:
            script.write_text(text, errors="surrogateescape")
        try:
            h = json.loads((script.parent / "remote.json").read_text())
            said.append(f"  主机上的那一份没有动：{h['host']}:{h['job']}/command.sh")
        except (OSError, ValueError, KeyError, TypeError):      # 没有，或者读不懂：列不出来
            pass
    if conn:
        conn.execute("VACUUM")
    return said


MIGRATIONS: list[Migration] = [
    Migration(2, "migration_history", _history, compat=1),
    Migration(3, "assets", _assets, compat=3),       # 第 2 版的程序登记算法会写旧表名，打不开
    Migration(4, "core_builds", _core_builds, compat=4),     # 第 3 版的程序会把内置实现在原版本上改回旧的内容，打不开
    Migration(5, "org_observations", _org_observations, compat=3),       # 只新增一张表
    Migration(6, "research_projects", _research_projects, compat=3),     # 只新增表
    # 旧一版的程序不认得引用：它起的作业缺这些密钥；它登记执行环境又会把密钥的值写回库里，打不开
    Migration(7, "runtime_env_v2", _runtime_env_v2, compat=7, after=_private_files),
    Migration(8, "research_team", _research_team, compat=7),         # 只新增表：第 7 版的程序照样能打开
]
AFTER_PREFIX = "schema_after:"       # meta 里的键：哪一步的收尾还没有做完


def latest() -> int:
    """这份程序认得的最新结构版本。"""
    return max((m.number for m in MIGRATIONS), default=1)


# ---------------------------------------------------------------------- 版本
def read_version(conn: sqlite3.Connection) -> int | None:
    """库的结构版本；空库，或上次建到一半的库，返回 None。"""
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'").fetchone():
        return None
    r = conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
    return int(r[0]) if r else None


def read_compat(conn: sqlite3.Connection) -> int:
    r = conn.execute("SELECT value FROM meta WHERE key='schema_compat'").fetchone()
    return int(r[0]) if r else 1


def check(version: int, compat: int, home: Path) -> None:
    """打开已有的库之前核对版本；不合就抛异常，不改库。"""
    top = latest()
    if version < top:
        raise StoreMigrationRequired(
            f"实验库 {home} 是第 {version} 版，这份程序要第 {top} 版，需要先迁移。\n"
            f"先演练（只在副本上，不改原来的库）：cyber --home {home} store migrate\n"
            f"再执行：cyber --home {home} --as platform store migrate --apply --backup <备份文件>")
    if version > top and compat > top:
        raise StoreTooNew(f"实验库 {home} 是第 {version} 版，这份程序只认到第 {top} 版：请用更新的程序打开，或用迁移之前的备份")


# ---------------------------------------------------------------------- 执行
def _statements(sql: str) -> list[str]:
    return [s.strip() for s in sql.split(";") if s.strip()]


def _apply(c: sqlite3.Connection, m: Migration) -> None:
    from .. import __version__
    compat = max(read_compat(c), m.compat)       # 只升不降：前面有一步旧程序打不开，后面再兼容也没用
    m.apply(c)
    c.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('schema_version',?)", (str(m.number),))
    c.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('schema_compat',?)", (str(compat),))
    c.execute("INSERT INTO schema_migrations(number,name,applied_at,program_version) VALUES(?,?,?,?)",
              (m.number, m.name, utcnow(), __version__))


def create(store) -> None:
    """新库：在一个事务里建好第 1 版的表，再走完全部步骤。几个进程同时建同一个库时，只有先拿到写锁的执行。"""
    with store.tx() as c:
        if read_version(c) is not None:
            return
        for stmt in _statements(BASELINE):
            c.execute(stmt)
        c.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('schema_version','1')")
        for m in MIGRATIONS:
            _apply(c, m)


def migrate(store) -> list[int]:
    """把已有的库逐步升到最新版，返回这次执行的步骤编号。每一步一个事务，进事务后重读版本：几个进程同时迁移，每一步也只执行一次。"""
    done: list[int] = []
    for m in MIGRATIONS:
        with store.tx() as c:
            version = read_version(c)
            if version is None:
                raise StoreMigrationError(f"实验库 {store.home} 里没有结构版本，不能迁移")
            if version >= m.number:
                continue
            if version != m.number - 1:
                raise StoreMigrationError(f"实验库是第 {version} 版，缺第 {m.number - 1} 步，不能执行第 {m.number} 步")
            try:
                if version == 1:                        # 早期建的库可能缺后来加进第 1 版的表
                    for stmt in _statements(BASELINE):
                        c.execute(stmt)
                _apply(c, m)
                if m.after:
                    c.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (AFTER_PREFIX + m.name, utcnow()))
            except Exception as e:
                raise StoreMigrationError(
                    f"迁移第 {m.number} 步（{m.name}）没有成功，已回滚，实验库仍是第 {version} 版：{type(e).__name__}: {e}") from e
        done.append(m.number)
    return done


# ---------------------------------------------------------------------- 只读检查、备份与演练
def _open_readonly(db: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"{Path(db).resolve().as_uri()}?mode=ro", uri=True, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def status(db: Path) -> dict:
    """库的结构版本与待执行的步骤。只读打开，不改任何文件里的内容。"""
    db = Path(db)
    out = {"path": str(db), "exists": db.is_file(), "latest": latest()}
    if not out["exists"]:
        return out | {"version": None, "pending": [], "unfinished": []}
    conn = _open_readonly(db)
    try:
        version = read_version(conn)
        compat = read_compat(conn) if version is not None else 1
        unfinished = _unfinished(conn) if version is not None else []
    finally:
        conn.close()
    pending = [{"number": m.number, "name": m.name} for m in MIGRATIONS if version is not None and m.number > version]
    return out | {"version": version, "compat": compat, "pending": pending, "unfinished": [m.name for m in unfinished]}


def _unfinished(conn: sqlite3.Connection) -> list[Migration]:
    """已经执行、收尾还没有做完的步骤。"""
    keys = {r[0] for r in conn.execute("SELECT key FROM meta WHERE key LIKE ?", (AFTER_PREFIX + "%",))}
    return [m for m in MIGRATIONS if m.after and AFTER_PREFIX + m.name in keys]


def table_counts(conn: sqlite3.Connection) -> dict[str, int]:
    names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view') "
                                        "AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    return {n: conn.execute(f'SELECT COUNT(*) FROM "{n}"').fetchone()[0] for n in names}


def problems(conn: sqlite3.Connection) -> list[str]:
    """完整性与外键检查；没有问题返回空列表。"""
    rows = [r[0] for r in conn.execute("PRAGMA integrity_check")]
    bad = [] if rows == ["ok"] else rows
    return bad + [f"外键：{tuple(r)}" for r in conn.execute("PRAGMA foreign_key_check")]


def backup(db: Path | sqlite3.Connection, dest: Path) -> None:
    """用 SQLite 的备份接口复制整个库（包含还没合并的 WAL），权限 600；已存在的文件不覆盖。
    给路径时只读打开源；维护窗口里独占着库，别的连接打不开，要给那条连接。"""
    dest = Path(dest)
    try:
        os.close(os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    except FileExistsError:
        raise StoreSchemaError(f"备份文件已经存在，不覆盖：{dest}") from None
    except FileNotFoundError:
        raise StoreSchemaError(f"备份文件的目录不存在：{dest.parent}") from None
    try:
        src = db if isinstance(db, sqlite3.Connection) else _open_readonly(db)
        try:
            out = sqlite3.connect(dest)
            try:
                src.backup(out)
            finally:
                out.close()
        finally:
            if src is not db:
                src.close()
    except BaseException:
        dest.unlink(missing_ok=True)
        raise


def rehearse(db: Path | sqlite3.Connection) -> dict:
    """在一份副本上执行全部待迁移的步骤，核对完整性与每张表的行数，然后删掉副本。原来的库只读。"""
    from . import Store
    if not isinstance(db, sqlite3.Connection) and status(db)["version"] is None:
        raise StoreSchemaError(f"没有可以迁移的实验库：{db}")
    t0 = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="cyber-migrate-") as td:      # 目录权限 700
        copy = Path(td) / "cyber.db"
        backup(db, copy)
        conn = sqlite3.connect(copy)
        try:
            before, start, todo = table_counts(conn), read_version(conn), _unfinished(conn)
        finally:
            conn.close()
        st = Store(td, migrate=True)
        try:
            bad, after, version, steps = problems(st.conn), table_counts(st.conn), st.schema_version, st.migrated
        finally:
            st.close()
    changed = {n: [before.get(n), after.get(n)] for n in sorted(set(before) | set(after)) if before.get(n) != after.get(n)}
    names = {m.number: m.name for m in MIGRATIONS}
    home = Path(db.execute("PRAGMA database_list").fetchone()[2] if isinstance(db, sqlite3.Connection) else db).parent
    files = [x for m in MIGRATIONS if m.after and (m in todo or m.number in steps) for x in m.after(home, None)]
    return {"from": start, "to": version, "steps": [{"number": n, "name": names[n]} for n in steps],
            "problems": bad, "tables": len(after), "rows": sum(after.values()), "changed_tables": changed, "files": files,
            "seconds": round(time.monotonic() - t0, 3)}


# ---------------------------------------------------------------------- 维护窗口
def unsettled_runs(conn: sqlite3.Connection) -> list[dict]:
    """还没有了结的运行，迁移之前要先处理。state 是 running（进程就在本机上执行），或 unknown（状态不明：执行它的进程
    已经不在，或者在别的主机上——它启动的作业可能还在跑，跑完会来写这个库）。
    作业按句柄看：不论运行记成什么状态，它起的作业没有确认停止的，都算状态不明。"""
    import socket
    from ..ops import jobs
    from ..runner import UNCONFIRMED, _pid_alive
    here, out = socket.gethostname(), []
    home = Path(conn.execute("PRAGMA database_list").fetchone()[2]).parent
    for run_id, title, status, attempt, pid, host in conn.execute(
            "SELECT r.run_id, r.title, r.status, a.status, a.worker_pid, a.host FROM runs r LEFT JOIN attempts a "
            "ON a.run_id=r.run_id AND a.attempt=r.current_attempt ORDER BY r.created_at"):
        left = [h for h in jobs.handles(home / "runs" / run_id).values() if h.get("phase") in jobs.OPEN]
        if status != "running" and not left:
            continue
        state, why = "unknown", "执行它的进程已经不在，它启动的作业可能还在跑"
        if status == "running" and host == here and _pid_alive(pid) and attempt not in UNCONFIRMED:
            state, why = "running", f"本机的进程 {pid} 正在执行"
        elif left:
            why = f"它在 {left[0]['host']} 上的作业没有确认停止（{left[0]['job']}）"
        elif host and host != here:
            why = f"在主机 {host} 上执行，从这里看不到它的进程"
        out.append({"run_id": run_id, "title": title, "state": state, "why": why})
    return out


def openers(db: Path) -> list[str]:
    """哪些别的进程正开着这个库，给提示用（靠 lsof，没有就返回空）。能不能迁移不看它，看拿不拿得到独占。"""
    exe = shutil.which("lsof") or ("/usr/sbin/lsof" if os.path.exists("/usr/sbin/lsof") else None)
    if not exe:
        return []
    try:
        p = subprocess.run([exe, "-F", "pc", "--", str(db)], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return []
    out, pid = [], ""
    for line in p.stdout.splitlines():
        if line.startswith("p"):
            pid = line[1:]
        elif line.startswith("c") and pid and int(pid) != os.getpid():
            out.append(f"{line[1:]}（进程 {pid}）")
    return out


@contextmanager
def exclusive(store):
    """独占实验库：从这里到退出，别的进程既不能读也不能写，新旧程序都一样。

    靠的是 SQLite 自己的锁，不靠约定：每个打开的连接都一直占着库文件的共享锁，所以只要还有别的连接，就切不出 WAL，
    立刻失败；切出来之后换成独占锁，拿着不放。中途被杀，锁随进程释放，没提交的一步由日志回滚。"""
    c = store.conn
    wait = c.execute("PRAGMA busy_timeout").fetchone()[0]
    try:
        c.execute("PRAGMA busy_timeout=0")
        try:
            mode = c.execute("PRAGMA journal_mode=DELETE").fetchone()[0]
            c.execute("PRAGMA locking_mode=EXCLUSIVE")
            c.execute("BEGIN EXCLUSIVE")
            c.execute("COMMIT")
        except sqlite3.OperationalError as e:
            if "locked" not in str(e):
                raise
            mode = "locked"
        if mode != "delete":
            who = openers(store.db_path)
            raise StoreBusy(f"还有别的进程开着实验库 {store.db_path}，没有迁移。"
                            + (f"开着它的：{'、'.join(who)}。" if who else "")
                            + "关掉面板、代理会话、MCP 服务与后台执行的运行，再试一次")
        yield
    finally:
        c.execute("PRAGMA locking_mode=NORMAL")
        c.execute(f"PRAGMA busy_timeout={int(wait)}")
        c.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchall()       # 换回普通锁要等下一次读才生效
        try:
            store._use_wal()
        except sqlite3.OperationalError:       # 刚放开就有别的进程进来了：它打开时自己会切到 WAL
            pass


def upgrade(store, *, backup_to: Path | None = None, stopped: Iterable[str] = ()) -> dict:
    """执行迁移。全程独占实验库（维护窗口）：核对没有未了结的运行 → 在副本上演练 → 备份 → 真正执行 → 收尾（改文件）→ 核对。
    前三步有哪一步不成就停下，库没有改动。stopped 是操作者逐个确认过“作业已经停了”的运行，只对状态不明的有用。"""
    with exclusive(store):
        left = [r for r in unsettled_runs(store.conn) if r["state"] == "running" or r["run_id"] not in set(stopped)]
        if left:
            raise StoreBusy("还有没了结的运行，没有迁移：" + "；".join(f"{r['run_id']}（{r['why']}）" for r in left)
                            + "。正在执行的，等它结束或取消；状态不明的，先弄清它启动的作业停没停（在别的主机上的，到那台主机上看），"
                              "确认停了再加 --confirm-stopped <运行>")
        tried = rehearse(store.conn)
        if tried["problems"]:
            raise StoreMigrationError("在副本上演练没有通过，实验库没有改动：" + "；".join(tried["problems"][:5]))
        if backup_to:
            backup(store.conn, backup_to)
        start = read_version(store.conn)
        done = migrate(store)
        files = []
        for m in _unfinished(store.conn):
            try:
                files += m.after(store.home, store.conn)
            except Exception as e:
                raise StoreMigrationError(f"库已经迁到第 {read_version(store.conn)} 版，但第 {m.number} 步（{m.name}）的收尾没有做完："
                                          f"{type(e).__name__}: {e}。再执行一次 store migrate --apply 会接着做") from e
            with store.tx() as c:
                c.execute("DELETE FROM meta WHERE key=?", (AFTER_PREFIX + m.name,))
        return {"from": start, "to": read_version(store.conn), "applied": done, "problems": problems(store.conn), "files": files,
                "changed_tables": tried["changed_tables"], "backup": str(backup_to) if backup_to else None}
