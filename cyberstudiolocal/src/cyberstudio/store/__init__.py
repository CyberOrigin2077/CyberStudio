"""Experiment Store：SQLite 索引（versions/runs/attempts/events/artifacts/lineage/evaluations/feedback…）
+ 内容寻址文件。所有状态变更在单个事务中与事件一起提交；产物文件先落盘校验再登记。
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable

from pydantic import BaseModel, ValidationError

from .. import assets
from ..config import cyber_home
from ..ids import canon_json, new_id, sha256_bytes, short, utcnow
from ..schemas import ArtifactEnvelope, Provenance, RunEvent, RunResult, field_errors
from . import migrations
from .cas import CAS, npz_bytes, npz_load

def _j(v: Any) -> str | None:
    return None if v is None else canon_json(v)


def _l(v: str | None, default=None):
    return default if v in (None, "") else json.loads(v)


BUSY_S = 30.0            # 别的进程占着库时最多等多久


class RecordError(ValueError):
    """要写进实验库的记录不符合结构定义（schemas/core.py）。"""


def check_record(model: type[BaseModel], doc: dict, what: str) -> None:
    """写入之前按结构定义校验，不合就抛 RecordError。只管新写的记录，读旧记录不校验。"""
    try:
        model.model_validate(doc)
    except ValidationError as e:
        errs = "；".join(f"{x['field'] or '整体'}：{x['message']}" for x in field_errors(e)[:5])
        raise RecordError(f"{what}不符合 {model.__name__} 的结构定义（{errs}）") from None


def _provenance(doc: dict) -> dict:
    """来源记录：结构定义里没有的键归到 extra。"""
    known = {k: v for k, v in doc.items() if k in Provenance.model_fields}
    extra = {k: v for k, v in doc.items() if k not in Provenance.model_fields}
    return known | ({"extra": known.get("extra", {}) | extra} if extra else {})


class Store:
    """线程内使用；跨线程请各自打开。"""

    def __init__(self, home: Path | str | None = None, *, migrate: bool = False, check_schema: bool = True):
        """打开实验库。库比程序旧时抛 StoreMigrationRequired，不自动迁移（migrate=True 才迁移，只给 cyber store migrate 用）；
        check_schema=False 跳过版本检查，只给迁移命令读旧库用。"""
        self.home = Path(home).expanduser().absolute() if home else cyber_home()      # 作业在别的目录里启动，路径要是绝对的
        self.home.mkdir(mode=0o700, parents=True, exist_ok=True)         # 新建的只有自己能进；已有的不改权限
        (self.home / "runs").mkdir(exist_ok=True)
        self.cas = CAS(self.home / "assets" / "sha256")
        self.db_path = self.home / "cyber.db"
        try:                             # 新库先以 600 建好再连接；-wal 与 -shm 的权限跟着它
            os.close(os.open(self.db_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        except FileExistsError:
            pass
        self.conn = sqlite3.connect(self.db_path, timeout=BUSY_S, isolation_level=None, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self._depth = 0
        self.migrated: list[int] = []
        try:
            self._use_wal()
            self.conn.execute("PRAGMA synchronous=NORMAL")
            self.conn.execute("PRAGMA foreign_keys=ON")
            if migrations.read_version(self.conn) is None:
                migrations.create(self)
            elif migrate:
                self.migrated = migrations.migrate(self)
            if check_schema:
                migrations.check(self.schema_version, migrations.read_compat(self.conn), self.home)
        except sqlite3.OperationalError as e:
            self.conn.close()
            if "locked" not in str(e):
                raise
            raise migrations.StoreBusy(f"实验库 {self.home} 正被别的进程独占（多半是在迁移），稍后再试") from e
        except BaseException:
            self.conn.close()
            raise

    def _use_wal(self) -> None:
        """打开 WAL。切换日志模式要独占锁，撞上别的进程有时立刻就报 locked（不走 busy timeout），例如几个进程同时第一次打开
        同一个库：在总的等待时间之内重试。"""
        deadline = time.monotonic() + BUSY_S
        while True:
            try:
                self.conn.execute("PRAGMA journal_mode=WAL")
                return
            except sqlite3.OperationalError as e:
                if "locked" not in str(e) or time.monotonic() >= deadline:
                    raise
                time.sleep(0.05)

    def close(self):
        self.conn.close()

    @property
    def schema_version(self) -> int:
        """实验库的结构版本（见 store/migrations.py）。"""
        return migrations.read_version(self.conn) or 0

    # ------------------------------------------------------------------ transactions
    @contextmanager
    def tx(self):
        with self._lock:
            if self._depth:
                self._depth += 1
                try:
                    yield self.conn
                finally:
                    self._depth -= 1
                return
            self.conn.execute("BEGIN IMMEDIATE")
            self._depth = 1
            try:
                yield self.conn
            except BaseException:
                self.conn.execute("ROLLBACK")
                raise
            else:
                self.conn.execute("COMMIT")
            finally:
                self._depth = 0

    def q(self, sql: str, args: Iterable = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self.conn.execute(sql, tuple(args)).fetchall()

    def q1(self, sql: str, args: Iterable = ()) -> sqlite3.Row | None:
        rows = self.q(sql, args)
        return rows[0] if rows else None

    def meta(self, key: str, value: str | None = None) -> str | None:
        if value is not None:
            with self.tx() as c:
                c.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (key, value))
            return value
        r = self.q1("SELECT value FROM meta WHERE key=?", (key,))
        return r["value"] if r else None

    # ------------------------------------------------------------------ events
    def add_event(self, run_id: str, attempt: int, type_: str, node: str = "", payload: dict | None = None,
                  dedupe_key: str | None = None) -> dict | None:
        """在事务中分配 seq；dedupe_key 相同的事件只登记一次（外部适配器重复投递）。"""
        with self.tx() as c:
            if dedupe_key and c.execute("SELECT 1 FROM events WHERE dedupe_key=?", (dedupe_key,)).fetchone():
                return None
            seq = c.execute("SELECT COALESCE(MAX(seq),0)+1 FROM events WHERE run_id=? AND attempt=?",
                            (run_id, attempt)).fetchone()[0]
            ev = {"schema_version": "RunEvent.v1", "event_id": f"{run_id}:{attempt}:{seq}", "run_id": run_id,
                  "attempt": attempt, "seq": seq, "node": node, "timestamp": utcnow(), "type": type_,
                  "payload": payload or {}}
            check_record(RunEvent, ev, f"事件 {type_!r} ")
            c.execute("INSERT INTO events(event_id,run_id,attempt,seq,node,ts,type,payload_json,dedupe_key) "
                      "VALUES(?,?,?,?,?,?,?,?,?)",
                      (ev["event_id"], run_id, attempt, seq, node, ev["timestamp"], type_, _j(ev["payload"]),
                       dedupe_key))
            return ev

    def events(self, run_id: str | None = None, after: int = 0, limit: int = 500, types: list[str] | None = None):
        sql = "SELECT * FROM events WHERE gseq>?"
        args: list[Any] = [after]
        if run_id:
            sql += " AND run_id=?"
            args.append(run_id)
        if types:
            sql += " AND type IN (%s)" % ",".join("?" * len(types))
            args += types
        sql += " ORDER BY gseq LIMIT ?"
        args.append(limit)
        return [self._event_row(r) for r in self.q(sql, args)]

    @staticmethod
    def _event_row(r) -> dict:
        return {"gseq": r["gseq"], "event_id": r["event_id"], "run_id": r["run_id"], "attempt": r["attempt"],
                "seq": r["seq"], "node": r["node"], "timestamp": r["ts"], "type": r["type"],
                "payload": _l(r["payload_json"], {})}

    # ------------------------------------------------------------------ artifacts
    def put_artifact(self, *, kind: str, payload: Any, run_id: str, attempt: int, node: str, output_name: str,
                     evidence_kind: str, provenance: dict, parents: list[str] | dict[str, str] | None = None,
                     content_schema: str = "", visibility: str = "public", media_type: str | None = None,
                     summary: dict | None = None, emit_event: bool = True) -> dict:
        """payload: dict/list -> 规范 JSON；dict[str, ndarray] 且 media_type=npz -> 确定性 NPZ；bytes 原样。"""
        if isinstance(payload, (bytes, bytearray)):
            data, mt = bytes(payload), media_type or "application/octet-stream"
        elif media_type == "application/x-npz":
            data, mt = npz_bytes(payload), media_type
        else:
            data, mt = canon_json(payload).encode(), media_type or "application/json"
        sha, size, uri = self.cas.put(data)
        aid = "a-" + short(sha256_bytes(f"{run_id}/{attempt}/{node}/{output_name}/{sha}".encode()), 16)
        if isinstance(parents, dict):
            parent_pairs = [(p, role) for role, p in parents.items() if p]
        else:
            parent_pairs = [(p, "") for p in (parents or []) if p]
        env = {"schema_version": "Artifact.v1", "artifact_id": aid, "kind": kind, "content_schema": content_schema,
               "run_id": run_id, "attempt": attempt, "node": node, "output_name": output_name,
               "parent_ids": sorted({p for p, _ in parent_pairs}), "uri": uri, "sha256": sha,
               "byte_length": size, "media_type": mt, "evidence_kind": evidence_kind, "visibility": visibility,
               "provenance": _provenance(provenance), "created_at": utcnow()}
        check_record(ArtifactEnvelope, env, f"产物 {kind} {output_name} ")
        with self.tx() as c:
            c.execute("INSERT OR IGNORE INTO artifacts(artifact_id,kind,content_schema,run_id,attempt,node,output_name,"
                      "sha256,byte_length,uri,media_type,evidence_kind,visibility,provenance_json,summary_json,created_at)"
                      " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (aid, kind, content_schema, run_id, attempt, node, output_name, sha, size, uri, mt,
                       evidence_kind, visibility, _j(env["provenance"]), _j(summary or {}), env["created_at"]))
            for p, role in parent_pairs:
                c.execute("INSERT OR IGNORE INTO lineage(child,parent,role) VALUES(?,?,?)", (aid, p, role))
            if emit_event and run_id:
                self.add_event(run_id, attempt, "artifact.created", node,
                               {"artifact_id": aid, "kind": kind, "evidence_kind": evidence_kind, "sha256": sha,
                                "output": output_name})
        return env

    def artifact(self, aid: str) -> dict | None:
        r = self.q1("SELECT * FROM artifacts WHERE artifact_id=?", (aid,))
        return self._art_row(r) if r else None

    @staticmethod
    def _art_row(r) -> dict:
        return {"schema_version": "Artifact.v1", "artifact_id": r["artifact_id"], "kind": r["kind"],
                "content_schema": r["content_schema"], "run_id": r["run_id"], "attempt": r["attempt"],
                "node": r["node"], "output_name": r["output_name"], "uri": r["uri"], "sha256": r["sha256"],
                "byte_length": r["byte_length"], "media_type": r["media_type"], "evidence_kind": r["evidence_kind"],
                "visibility": r["visibility"], "provenance": _l(r["provenance_json"], {}),
                "summary": _l(r["summary_json"], {}), "created_at": r["created_at"]}

    def artifacts(self, run_id: str | None = None, kind: str | None = None, limit: int = 500) -> list[dict]:
        sql, args = "SELECT * FROM artifacts WHERE 1=1", []
        if run_id:
            sql += " AND run_id=?"
            args.append(run_id)
        if kind:
            sql += " AND kind=?"
            args.append(kind)
        sql += " ORDER BY created_at DESC LIMIT ?"
        args.append(limit)
        out = [self._art_row(r) for r in self.q(sql, args)]
        for a in out:
            a["parent_ids"] = self.parents(a["artifact_id"])
        return out

    def read_bytes(self, aid: str) -> bytes:
        a = self.artifact(aid)
        if not a:
            raise KeyError(f"产物不存在 {aid}")
        return self.cas.get(a["sha256"])

    def read_json(self, aid: str) -> Any:
        return json.loads(self.read_bytes(aid))

    def read_npz(self, aid: str) -> dict:
        return npz_load(self.read_bytes(aid))

    def verify_artifact(self, aid: str) -> tuple[bool, str]:
        a = self.artifact(aid)
        if not a:
            return False, "索引缺失"
        return self.cas.verify(a["sha256"], a["byte_length"])

    # ------------------------------------------------------------------ lineage / staleness
    def parents(self, aid: str) -> list[str]:
        return [r["parent"] for r in self.q("SELECT parent FROM lineage WHERE child=? ORDER BY parent", (aid,))]

    def ancestors(self, aid: str) -> list[str]:
        rows = self.q("WITH RECURSIVE anc(id) AS (SELECT parent FROM lineage WHERE child=? UNION "
                      "SELECT l.parent FROM lineage l JOIN anc ON l.child=anc.id) SELECT id FROM anc", (aid,))
        return [r["id"] for r in rows]

    def sources(self, aid: str) -> list[str]:
        """这份产物用到了哪几种来源，沿血缘往上看：H 真人数据，V 仿真里执行得到的，R 真机上执行得到的。
        机器人模型这类登记进来的素材没有执行过，不算 V。"""
        found = set()
        for x in (aid, *self.ancestors(aid)):
            a = self.artifact(x)
            if a and (a["evidence_kind"] != "sim" or a["run_id"]):
                found.add({"human": "H", "sim": "V", "real": "R"}.get(a["evidence_kind"]))
        return [s for s in "HVR" if s in found]

    def descendants(self, aid: str) -> list[str]:
        rows = self.q("WITH RECURSIVE des(id) AS (SELECT child FROM lineage WHERE parent=? UNION "
                      "SELECT l.child FROM lineage l JOIN des ON l.parent=des.id) SELECT id FROM des", (aid,))
        return [r["id"] for r in rows]

    def invalidate(self, aid: str, reason: str, by: str) -> list[str]:
        if self.artifact(aid) is None:
            raise KeyError(f"产物不存在 {aid}")
        with self.tx() as c:
            c.execute("INSERT OR REPLACE INTO invalidations(artifact_id,reason,by,at) VALUES(?,?,?,?)",
                      (aid, reason, by, utcnow()))
        return self.descendants(aid)

    def staleness(self, aid: str) -> list[dict]:
        """失效传播：祖先被显式作废，或祖先所属的命名版本（ref）已前移。"""
        reasons = []
        chain = [aid] + self.ancestors(aid)
        marks = {r["artifact_id"]: r for r in self.q(
            "SELECT * FROM invalidations WHERE artifact_id IN (%s)" % ",".join("?" * len(chain)), chain)}
        for a in chain:
            if a in marks:
                reasons.append({"type": "invalidated", "artifact_id": a, "reason": marks[a]["reason"],
                                "self": a == aid})
        tracked = self.q("SELECT l.name, l.artifact_id, r.artifact_id AS head, r.version AS head_version, l.version "
                         "FROM ref_log l JOIN refs r ON r.name=l.name WHERE l.artifact_id IN (%s)"
                         % ",".join("?" * len(chain)), chain)
        seen = set()
        for t in tracked:
            if t["artifact_id"] != t["head"] and t["name"] not in seen:
                # 同一 ref 下更旧版本 → 过期（若链上也含 head 则不算）
                if t["head"] not in chain:
                    seen.add(t["name"])
                    reasons.append({"type": "ref_advanced", "ref": t["name"], "used_version": t["version"],
                                    "head_version": t["head_version"], "artifact_id": t["artifact_id"]})
        return reasons

    # ------------------------------------------------------------------ refs (版本演进)
    def set_ref(self, name: str, aid: str, by: str, reason: str = "", evidence: dict | None = None) -> int:
        with self.tx() as c:
            cur = c.execute("SELECT artifact_id, version FROM refs WHERE name=?", (name,)).fetchone()
            if cur and cur["artifact_id"] == aid:
                return cur["version"]
            ver = (cur["version"] + 1) if cur else 1
            c.execute("INSERT OR REPLACE INTO refs(name,artifact_id,version,updated_at,updated_by) VALUES(?,?,?,?,?)",
                      (name, aid, ver, utcnow(), by))
            c.execute("INSERT INTO ref_log(name,version,artifact_id,previous,at,by,reason,evidence_json) "
                      "VALUES(?,?,?,?,?,?,?,?)",
                      (name, ver, aid, cur["artifact_id"] if cur else None, utcnow(), by, reason, _j(evidence or {})))
            return ver

    def get_ref(self, name: str) -> dict | None:
        r = self.q1("SELECT * FROM refs WHERE name=?", (name,))
        return dict(r) if r else None

    def resolve_ref(self, spec: str) -> str:
        """'twin/finger' -> head；'twin/finger@3' -> 指定版本。"""
        name, _, ver = spec.partition("@")
        if ver:
            r = self.q1("SELECT artifact_id FROM ref_log WHERE name=? AND version=?", (name, int(ver)))
        else:
            r = self.q1("SELECT artifact_id FROM refs WHERE name=?", (name,))
        if not r:
            raise KeyError(f"未找到版本引用 {spec}")
        return r["artifact_id"]

    def ref_history(self, name: str) -> list[dict]:
        return [dict(r) | {"evidence": _l(r["evidence_json"], {})}
                for r in self.q("SELECT * FROM ref_log WHERE name=? ORDER BY version", (name,))]

    def refs(self, prefix: str = "") -> list[dict]:
        return [dict(r) for r in self.q("SELECT * FROM refs WHERE name LIKE ? ORDER BY name", (prefix + "%",))]

    # ------------------------------------------------------------------ runs / attempts / nodes
    def create_run(self, row: dict) -> None:
        cols = ",".join(row)
        with self.tx() as c:
            c.execute(f"INSERT INTO runs({cols}) VALUES({','.join('?' * len(row))})",
                      [(_j(v) if isinstance(v, (dict, list)) else v) for v in row.values()])

    def update_run(self, run_id: str, **fields) -> None:
        if not fields:
            return
        if fields.get("result_json") is not None:
            check_record(RunResult, fields["result_json"], f"运行 {run_id} 的结果")
        sets = ",".join(f"{k}=?" for k in fields)
        vals = [(_j(v) if isinstance(v, (dict, list)) else v) for v in fields.values()]
        with self.tx() as c:
            c.execute(f"UPDATE runs SET {sets} WHERE run_id=?", vals + [run_id])

    def run(self, run_id: str) -> dict | None:
        r = self.q1("SELECT * FROM runs WHERE run_id=?", (run_id,))
        return self._run_row(r) if r else None

    def run_by_key(self, key: str) -> dict | None:
        r = self.q1("SELECT * FROM runs WHERE idempotency_key=?", (key,))
        return self._run_row(r) if r else None

    @staticmethod
    def _run_row(r) -> dict:
        d = dict(r)
        for k in ("spec_json", "plan_json", "lock_json", "result_json"):
            d[k.replace("_json", "")] = _l(d.pop(k), None)
        return d

    def runs(self, limit: int = 100, status: str | None = None, experiment_id: str | None = None,
             session: str | None = None, within: tuple[str, list] | None = None) -> list[dict]:
        """within：另加的 SQL 条件与参数，例如只看一个研究项目的（projects.within）。"""
        sql, args = "SELECT * FROM runs WHERE 1=1", []
        for col, val in (("status", status), ("experiment_id", experiment_id), ("session", session)):
            if val:
                sql += f" AND {col}=?"
                args.append(val)
        if within:
            sql += f" AND ({within[0]})"
            args += within[1]
        sql += " ORDER BY created_at DESC LIMIT ?"
        args.append(limit)
        return [self._run_row(r) for r in self.q(sql, args)]

    def upsert_attempt(self, run_id: str, attempt: int, **fields) -> None:
        with self.tx() as c:
            c.execute("INSERT OR IGNORE INTO attempts(run_id,attempt) VALUES(?,?)", (run_id, attempt))
            if fields:
                sets = ",".join(f"{k}=?" for k in fields)
                c.execute(f"UPDATE attempts SET {sets} WHERE run_id=? AND attempt=?",
                          list(fields.values()) + [run_id, attempt])

    def renew_lease(self, run_id: str, attempt: int) -> None:
        """续租：执行这个尝试的 worker 定期来写一下，说明它还活着（别的主机看不到它的进程，只能看这个）。不是它来写的不算。"""
        with self.tx() as c:
            c.execute("UPDATE attempts SET heartbeat_at=? WHERE run_id=? AND attempt=? AND worker_pid=?",
                      (utcnow(), run_id, attempt, os.getpid()))

    def attempts(self, run_id: str) -> list[dict]:
        return [dict(r) for r in self.q("SELECT * FROM attempts WHERE run_id=? ORDER BY attempt", (run_id,))]

    def upsert_node(self, run_id: str, attempt: int, node: str, **fields) -> None:
        vals = {k: (_j(v) if isinstance(v, (dict, list)) else v) for k, v in fields.items()}
        with self.tx() as c:
            c.execute("INSERT OR IGNORE INTO node_runs(run_id,attempt,node) VALUES(?,?,?)", (run_id, attempt, node))
            if vals:
                sets = ",".join(f"{k}=?" for k in vals)
                c.execute(f"UPDATE node_runs SET {sets} WHERE run_id=? AND attempt=? AND node=?",
                          list(vals.values()) + [run_id, attempt, node])

    def node_runs(self, run_id: str, attempt: int | None = None) -> list[dict]:
        sql, args = "SELECT * FROM node_runs WHERE run_id=?", [run_id]
        if attempt is not None:
            sql += " AND attempt=?"
            args.append(attempt)
        out = []
        for r in self.q(sql + " ORDER BY attempt, started_at", args):
            d = dict(r)
            for k in ("outputs_json", "metrics_json", "error_json"):
                d[k.replace("_json", "")] = _l(d.pop(k), None)
            out.append(d)
        return out

    def completed_nodes(self, run_id: str) -> dict[str, dict]:
        """任一尝试中已成功并持久化的节点（用于中断后从持久状态恢复）。"""
        out = {}
        for n in self.node_runs(run_id):
            if n["status"] == "succeeded":
                out[n["node"]] = n
        return out

    # ------------------------------------------------------------------ cache
    def cache_get(self, key: str) -> dict | None:
        r = self.q1("SELECT * FROM cache WHERE cache_key=?", (key,))
        if not r:
            return None
        outs = _l(r["outputs_json"], {})
        for aid in outs.values():
            ok, _ = self.verify_artifact(aid)
            if not ok:
                return None
            # 被显式作废的产物（或其祖先被作废）不得经缓存复用
            if any(x["type"] == "invalidated" for x in self.staleness(aid)):
                return None
        return {"outputs": outs, "run_id": r["run_id"], "op": r["op"], "node": r["node"]}

    def cache_put(self, key: str, op: str, node: str, outputs: dict, run_id: str) -> None:
        with self.tx() as c:
            c.execute("INSERT OR REPLACE INTO cache(cache_key,op,node,outputs_json,run_id,created_at) "
                      "VALUES(?,?,?,?,?,?)", (key, op, node, _j(outputs), run_id, utcnow()))

    # ------------------------------------------------------------------ budget ledger
    def ensure_ledger(self, ledger_id: str, scope: str, resource: str, granted: float, by: str, note: str = ""):
        with self.tx() as c:
            c.execute("INSERT OR IGNORE INTO ledgers(ledger_id,scope,resource,granted,used,created_at,created_by,note)"
                      " VALUES(?,?,?,?,0,?,?,?)", (ledger_id, scope, resource, granted, utcnow(), by, note))
        return self.ledger(ledger_id)

    def ledger(self, ledger_id: str) -> dict | None:
        r = self.q1("SELECT * FROM ledgers WHERE ledger_id=?", (ledger_id,))
        if not r:
            return None
        d = dict(r)
        d["remaining"] = d["granted"] - d["used"]
        return d

    def ledgers(self, scope_prefix: str = "") -> list[dict]:
        rows = self.q("SELECT * FROM ledgers WHERE scope LIKE ? ORDER BY ledger_id", (scope_prefix + "%",))
        return [dict(r) | {"remaining": r["granted"] - r["used"]} for r in rows]

    def debit(self, ledger_id: str, amount: float, *, run_id: str, node: str, principal: str, reason: str,
              idem: str | None = None) -> tuple[bool, float]:
        """原子扣减。余额不足时登记一条 rejected 记录并返回 False。同一 idem 只扣一次。"""
        with self.tx() as c:
            if idem:
                prev = c.execute("SELECT kind FROM ledger_entries WHERE idem=?", (idem,)).fetchone()
                if prev is not None:
                    led = c.execute("SELECT granted-used FROM ledgers WHERE ledger_id=?", (ledger_id,)).fetchone()
                    return prev["kind"] == "debit", led[0] if led else 0.0
            led = c.execute("SELECT granted, used FROM ledgers WHERE ledger_id=?", (ledger_id,)).fetchone()
            if led is None:
                raise KeyError(f"预算账本不存在 {ledger_id}")
            remaining = led["granted"] - led["used"]
            ok = amount <= remaining + 1e-12
            c.execute("INSERT INTO ledger_entries(ledger_id,run_id,node,amount,kind,reason,principal,ts,idem) "
                      "VALUES(?,?,?,?,?,?,?,?,?)",
                      (ledger_id, run_id, node, amount, "debit" if ok else "rejected", reason, principal, utcnow(),
                       idem))
            if ok:
                c.execute("UPDATE ledgers SET used=used+? WHERE ledger_id=?", (amount, ledger_id))
                remaining -= amount
            return ok, remaining

    def debit_many(self, items: list[tuple[str, float]], *, run_id: str, node: str, principal: str, reason: str,
                   idem: str | None = None) -> tuple[bool, str | None, dict[str, float]]:
        """多个账本同时扣减：全部有余额才扣；否则只在不足的账本登记 rejected。返回 (ok, 不足账本, 剩余)。
        幂等键按“精确匹配”判重（不用 LIKE：下划线等通配符会误匹配其他节点的扣费）；
        重复的幂等键返回 short="__duplicate__"，调用方必须拒绝而不是重新采样。"""
        if any(amt <= 0 for _, amt in items):
            raise ValueError("扣减数额必须为正")
        with self.tx() as c:
            keys = [f"{idem}|{i}" for i in range(len(items))] if idem else []
            if keys:
                prev = c.execute("SELECT kind FROM ledger_entries WHERE idem IN (%s)" % ",".join("?" * len(keys)),
                                 keys).fetchall()
                if prev:
                    rem = {lid: (c.execute("SELECT granted-used FROM ledgers WHERE ledger_id=?", (lid,)).fetchone()
                                 or [0])[0] for lid, _ in items}
                    return False, "__duplicate__", rem
            remaining = {}
            for lid, amt in items:
                led = c.execute("SELECT granted, used FROM ledgers WHERE ledger_id=?", (lid,)).fetchone()
                if led is None:
                    raise KeyError(f"预算账本不存在 {lid}")
                remaining[lid] = led["granted"] - led["used"]
            short_l = next((lid for lid, amt in items if amt > remaining[lid] + 1e-12), None)
            now = utcnow()
            for i, (lid, amt) in enumerate(items):
                key = keys[i] if keys else None
                if short_l is None:
                    c.execute("INSERT INTO ledger_entries(ledger_id,run_id,node,amount,kind,reason,principal,ts,idem) "
                              "VALUES(?,?,?,?,?,?,?,?,?)", (lid, run_id, node, amt, "debit", reason, principal, now, key))
                    c.execute("UPDATE ledgers SET used=used+? WHERE ledger_id=?", (amt, lid))
                    remaining[lid] -= amt
                elif lid == short_l:
                    c.execute("INSERT INTO ledger_entries(ledger_id,run_id,node,amount,kind,reason,principal,ts,idem) "
                              "VALUES(?,?,?,?,?,?,?,?,?)",
                              (lid, run_id, node, amt, "rejected", reason, principal, now, key))
            return short_l is None, short_l, remaining

    def ledger_entries(self, ledger_id: str | None = None, run_id: str | None = None) -> list[dict]:
        sql, args = "SELECT * FROM ledger_entries WHERE 1=1", []
        if ledger_id:
            sql += " AND ledger_id=?"
            args.append(ledger_id)
        if run_id:
            sql += " AND run_id=?"
            args.append(run_id)
        return [dict(r) for r in self.q(sql + " ORDER BY entry_id", args)]

    # ------------------------------------------------------------------ access log
    def log_access(self, principal, action: str, resource: str, allowed: bool, reason: str = "") -> None:
        with self.tx() as c:
            c.execute("INSERT INTO access_log(ts,principal,role,session,action,resource,allowed,reason) "
                      "VALUES(?,?,?,?,?,?,?,?)", (utcnow(), principal.name, principal.role, principal.session,
                                                  action, resource, int(allowed), reason))

    def access_log(self, limit: int = 200, denied_only: bool = False) -> list[dict]:
        sql = "SELECT * FROM access_log" + (" WHERE allowed=0" if denied_only else "") + " ORDER BY id DESC LIMIT ?"
        return [dict(r) for r in self.q(sql, (limit,))]

    # ------------------------------------------------------------------ assets（带版本的资产，规则见 assets.py）
    def put_asset(self, asset_type: str, asset_id: str, version: str, *, spec: dict, spec_sha: str, digests: dict[str, str],
                  by: str, namespace: str = "", owner: str = "", location: dict | None = None) -> dict:
        """登记一个资产版本，返回它现在的记录。

        这个版本已经登记过：内容相同就不改（不重新启用，不刷新登记时间；给了不同的位置才更新位置，位置不算内容）；
        内容不同抛 AssetConflict。和已有的版本只差构建号（1.0.0 与 1.0.0+x）也是冲突：两者分不出先后。"""
        assets.check_type(asset_type)
        sha = assets.content_sha(asset_type, spec_sha, digests)
        with self.tx() as c:
            cur = self.asset(asset_type, asset_id, version)
            if cur is None:
                same = next((a["version"] for a in self.assets(asset_type, asset_id)
                             if assets.version_key(a["version"]) == assets.version_key(version)), None)
                if same:
                    raise assets.AssetConflict(f"{asset_id}@{version} 和已经登记的 {same} 只差构建号，不算两个版本：请升级版本号")
                c.execute("INSERT INTO assets(asset_type,asset_id,version,namespace,owner,spec_json,spec_sha,digests_json,"
                          "content_sha,location_json,status,registered_at,registered_by) VALUES(?,?,?,?,?,?,?,?,?,?,'active',?,?)",
                          (asset_type, asset_id, version, namespace or asset_id.split(".")[0], owner, _j(spec), spec_sha,
                           _j(digests), sha, _j(location or {}), utcnow(), by))
            elif cur["content_sha"] != sha:
                raise assets.AssetConflict(f"{asset_id}@{version} 已经登记过，内容不同：版本不可变，请升级版本号")
            elif location is not None and location != cur["location"]:
                c.execute("UPDATE assets SET location_json=? WHERE asset_type=? AND asset_id=? AND version=?",
                          (_j(location), asset_type, asset_id, version))
            if location is not None and asset_type == "implementation":
                self._copy_location(f"{asset_id}@{version}", location)
            return self.asset(asset_type, asset_id, version)

    def _copy_location(self, algo_ref: str, location: dict) -> None:
        """位置以资产行的 location 为准，程序只读它。M1 之前的程序靠两个 meta 键核对代码、找清单目录（没有就不核对直接跑），
        所以在同一个事务里给它们留一份副本；别处不许写这两个键。和 algorithms_v1 一起在 M2 结束时去掉。"""
        for key, value in ((f"algo_base_dir:{algo_ref}", location.get("base_dir")),
                           (f"algo_code_paths:{algo_ref}", location.get("code_paths") and json.dumps(location["code_paths"]))):
            if value:
                self.meta(key, value)
            else:
                with self.tx() as c:
                    c.execute("DELETE FROM meta WHERE key=?", (key,))

    def asset(self, asset_type: str, asset_id: str, version: str) -> dict | None:
        r = self.q1("SELECT * FROM assets WHERE asset_type=? AND asset_id=? AND version=?", (asset_type, asset_id, version))
        return self._asset_row(r) if r else None

    def assets(self, asset_type: str, asset_id: str | None = None, *, status: str | None = None) -> list[dict]:
        """一类资产的全部版本，按标识与登记时间排列。"""
        assets.check_type(asset_type)
        sql, args = "SELECT * FROM assets WHERE asset_type=?", [asset_type]
        for col, val in (("asset_id", asset_id), ("status", status)):
            if val is not None:
                sql += f" AND {col}=?"
                args.append(val)
        return [self._asset_row(r) for r in self.q(sql + " ORDER BY asset_id, registered_at", args)]

    def latest(self, asset_type: str, asset_id: str) -> dict | None:
        """不点名版本时用哪一个：启用的版本里，稳定版优先（assets.pick_latest）。"""
        return assets.pick_latest(self.assets(asset_type, asset_id, status="active"))

    def set_asset_status(self, asset_type: str, asset_id: str, version: str, status: str) -> None:
        with self.tx() as c:
            n = c.execute("UPDATE assets SET status=? WHERE asset_type=? AND asset_id=? AND version=?",
                          (status, asset_type, asset_id, version)).rowcount
            if not n:
                raise KeyError(f"{asset_id}@{version}")

    @staticmethod
    def _asset_row(r) -> dict:
        d = dict(r)
        for k in ("spec", "digests", "location", "legacy"):
            d[k] = _l(d.pop(f"{k}_json", None), {})
        return d

    # 实现（算法）：资产里的一类，下面三个保留原来的形状给现有的调用方
    def put_algorithm(self, manifest: dict, manifest_sha: str, code_digest: str, by: str, *,
                      location: dict | None = None) -> str:
        a = self.put_asset("implementation", manifest["algorithm_id"], manifest["version"], spec=manifest,
                           spec_sha=manifest_sha, digests={"code": code_digest or ""}, by=by, owner=manifest["owner"],
                           location=location)
        return f"{a['asset_id']}@{a['version']}"

    def algorithm(self, algo_ref: str) -> dict | None:
        aid, at, version = algo_ref.partition("@")
        a = self.asset("implementation", aid, version) if at else self.latest("implementation", aid)
        return self._as_algorithm(a) if a else None

    def algorithms(self) -> list[dict]:
        return [self._as_algorithm(a) for a in self.assets("implementation")]

    @staticmethod
    def _as_algorithm(a: dict) -> dict:
        return {"algo_ref": f"{a['asset_id']}@{a['version']}", "algorithm_id": a["asset_id"], "version": a["version"],
                "owner": a["owner"], "namespace": a["namespace"], "stage": a["spec"].get("stage", ""),
                "manifest_sha": a["spec_sha"], "code_digest": a["digests"].get("code", ""),
                "registered_at": a["registered_at"], "registered_by": a["registered_by"], "status": a["status"],
                "manifest": a["spec"]}

    # 核心构建：平台基础设施的代码，一份一行，只追加（ops.core_build）
    def add_core_build(self, digest_: str, files: dict[str, str], by: str) -> bool:
        """登记一份核心构建，返回是不是新的。"""
        from .. import __version__
        with self.tx() as c:
            return c.execute("INSERT OR IGNORE INTO core_builds(digest,files_json,program_version,recorded_at,recorded_by) "
                             "VALUES(?,?,?,?,?)", (digest_, _j(files), __version__, utcnow(), by)).rowcount > 0

    def core_builds(self) -> list[dict]:
        return [dict(r) | {"files": _l(r["files_json"], {})} for r in self.q("SELECT * FROM core_builds ORDER BY recorded_at, digest")]

    def has_core_build(self, digest_: str) -> bool:
        return self.q1("SELECT 1 FROM core_builds WHERE digest=?", (digest_,)) is not None

    # ------------------------------------------------------------------ targets / tasks
    def put_target(self, target_id: str, role: str, template: str, status: str, commitment: str, caps: dict,
                   notes: str = "") -> None:
        with self.tx() as c:
            c.execute("INSERT OR REPLACE INTO targets(target_id,role,template,status,commitment,capabilities_json,"
                      "created_at,notes) VALUES(?,?,?,?,?,?,?,?)",
                      (target_id, role, template, status, commitment, _j(caps), utcnow(), notes))

    def target(self, target_id: str) -> dict | None:
        r = self.q1("SELECT * FROM targets WHERE target_id=?", (target_id,))
        if not r:
            return None
        d = dict(r)
        d["capabilities"] = _l(d.pop("capabilities_json"), {})
        return d

    def targets(self) -> list[dict]:
        return [self.target(r["target_id"]) for r in self.q("SELECT target_id FROM targets ORDER BY target_id")]

    def put_task(self, spec: dict, digest_: str) -> None:
        with self.tx() as c:
            c.execute("INSERT OR REPLACE INTO tasks(task_id,version,status,spec_json,digest,created_at,frozen_at,"
                      "frozen_by) VALUES(?,?,?,?,?,?,?,?)",
                      (spec["task_id"], spec["version"], spec["status"], _j(spec), digest_, utcnow(),
                       spec.get("frozen_at", ""), spec.get("frozen_by", "")))

    def task(self, task_id: str, version: int | None = None) -> dict | None:
        if version is None:
            r = self.q1("SELECT * FROM tasks WHERE task_id=? ORDER BY version DESC LIMIT 1", (task_id,))
        else:
            r = self.q1("SELECT * FROM tasks WHERE task_id=? AND version=?", (task_id, version))
        if not r:
            return None
        d = _l(r["spec_json"], {})
        d["_digest"] = r["digest"]
        return d

    def tasks(self) -> list[dict]:
        out = []
        for r in self.q("SELECT task_id, MAX(version) v FROM tasks GROUP BY task_id ORDER BY task_id"):
            out.append(self.task(r["task_id"], r["v"]))
        return out

    def task_versions(self, task_id: str) -> list[dict]:
        return [(_l(r["spec_json"], {}) | {"_digest": r["digest"]})
                for r in self.q("SELECT * FROM tasks WHERE task_id=? ORDER BY version", (task_id,))]

    # ------------------------------------------------------------------ evaluations / comparisons / feedback
    def put_evaluation(self, row: dict) -> None:
        cols = ",".join(row)
        with self.tx() as c:
            c.execute(f"INSERT OR REPLACE INTO evaluations({cols}) VALUES({','.join('?' * len(row))})",
                      [(_j(v) if isinstance(v, (dict, list)) else v) for v in row.values()])

    def evaluations(self, task_id: str | None = None, run_id: str | None = None, limit: int = 200) -> list[dict]:
        sql, args = "SELECT * FROM evaluations WHERE 1=1", []
        if task_id:
            sql += " AND task_id=?"
            args.append(task_id)
        if run_id:
            sql += " AND run_id=?"
            args.append(run_id)
        rows = self.q(sql + " ORDER BY created_at DESC LIMIT ?", args + [limit])
        return [dict(r) | {"metrics": _l(r["metrics_json"], {})} for r in rows]

    def put_comparison(self, row: dict) -> None:
        cols = ",".join(row)
        with self.tx() as c:
            c.execute(f"INSERT OR REPLACE INTO comparisons({cols}) VALUES({','.join('?' * len(row))})",
                      [(_j(v) if isinstance(v, (dict, list)) else v) for v in row.values()])

    def comparison(self, cid: str) -> dict | None:
        r = self.q1("SELECT * FROM comparisons WHERE comparison_id=?", (cid,))
        return self._cmp_row(r) if r else None

    def comparisons(self, limit: int = 100) -> list[dict]:
        return [self._cmp_row(r) for r in self.q("SELECT * FROM comparisons ORDER BY created_at DESC LIMIT ?", (limit,))]

    @staticmethod
    def _cmp_row(r) -> dict:
        return dict(r) | {"runs": _l(r["runs_json"], []), "summary": _l(r["summary_json"], {})}

    def put_experiment(self, row: dict) -> None:
        cols = ",".join(row)
        with self.tx() as c:
            c.execute(f"INSERT OR REPLACE INTO experiments({cols}) VALUES({','.join('?' * len(row))})",
                      [(_j(v) if isinstance(v, (dict, list)) else v) for v in row.values()])

    def experiment(self, eid: str) -> dict | None:
        r = self.q1("SELECT * FROM experiments WHERE experiment_id=?", (eid,))
        if not r:
            return None
        d = dict(r)
        d["spec"] = _l(d.pop("spec_json"), {})
        d["summary"] = _l(d.pop("summary_json"), {})
        return d

    def experiments(self, limit: int = 100) -> list[dict]:
        return [self.experiment(r["experiment_id"])
                for r in self.q("SELECT experiment_id FROM experiments ORDER BY created_at DESC LIMIT ?", (limit,))]

    def put_feedback(self, fid: str, run_id: str, to_owner: str, aid: str, by: str) -> None:
        with self.tx() as c:
            c.execute("INSERT OR REPLACE INTO feedback(feedback_id,run_id,to_owner,artifact_id,created_at,created_by) "
                      "VALUES(?,?,?,?,?,?)", (fid, run_id, to_owner, aid, utcnow(), by))

    # ------------------------------------------------------------------ research memory
    def put_memory(self, item: dict, by: str, change: dict | None = None) -> None:
        with self.tx() as c:
            c.execute("INSERT OR REPLACE INTO memory_items(item_id,kind,title,body,status,links_json,tags_json,"
                      "session,principal,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                      (item["item_id"], item["kind"], item["title"], item.get("body", ""), item["status"],
                       _j(item.get("links", {})), _j(item.get("tags", [])), item.get("session", ""),
                       item.get("principal", by), item["created_at"], utcnow()))
            c.execute("INSERT INTO memory_log(item_id,at,by,change_json) VALUES(?,?,?,?)",
                      (item["item_id"], utcnow(), by, _j(change or {"op": "upsert"})))

    def memory(self, kind: str | None = None, session: str | None = None, limit: int = 300,
               within: tuple[str, list] | None = None) -> list[dict]:
        """within 同 runs。"""
        sql, args = "SELECT * FROM memory_items WHERE 1=1", []
        if kind:
            sql += " AND kind=?"
            args.append(kind)
        if session:
            sql += " AND session=?"
            args.append(session)
        if within:
            sql += f" AND ({within[0]})"
            args += within[1]
        rows = self.q(sql + " ORDER BY updated_at DESC LIMIT ?", args + [limit])
        return [dict(r) | {"links": _l(r["links_json"], {}), "tags": _l(r["tags_json"], [])} for r in rows]

    def memory_item(self, item_id: str) -> dict | None:
        r = self.q1("SELECT * FROM memory_items WHERE item_id=?", (item_id,))
        if not r:
            return None
        d = dict(r) | {"links": _l(r["links_json"], {}), "tags": _l(r["tags_json"], [])}
        d["history"] = [dict(x) | {"change": _l(x["change_json"], {})}
                        for x in self.q("SELECT * FROM memory_log WHERE item_id=? ORDER BY id", (item_id,))]
        return d

    # ------------------------------------------------------------------ helpers
    def run_dir(self, run_id: str) -> Path:
        p = self.home / "runs" / run_id
        p.mkdir(parents=True, exist_ok=True)
        return p


def open_store(home: Path | str | None = None) -> Store:
    return Store(home)


__all__ = ["RecordError", "Store", "open_store", "npz_bytes", "npz_load", "new_id"]
