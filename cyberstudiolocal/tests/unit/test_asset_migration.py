"""算法登记表迁进资产表（第 3 步）、内置实现改按自己的内容记（第 4 步）：历史不变，旧程序的实际读写行为。

后半部分用仓库历史里真正的旧程序跑：M1 之前的，M1 第一批、第二批的。没有那些提交（例如浅克隆）时跳过。"""
from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from cyberstudio import assets, ops
from cyberstudio.ids import digest
from cyberstudio.registry import base_dir_of, code_now, ensure_builtins, load
from cyberstudio.store import Store, migrations
from tests.unit.test_store_migrations import V1_SQL, _v1_statements, old_library

ROOT = Path(__file__).resolve().parents[2]
BEFORE_M1 = "022dcdc"         # M1 之前：不检查库的版本
BATCH_1 = "dc5b25b"           # M1 第一批：认到第 2 版
BATCH_2 = "c967e8e"           # M1 第二批：认到第 3 版，会在原版本上刷新内置实现

ROWS = [   # algo_ref, algorithm_id, version, owner, namespace, stage, manifest_json, manifest_sha, code_digest, 登记时间, 登记者, 状态
    ("ext.demo@1.0.0", "ext.demo", "1.0.0", "t", "ext", "fit", '{"algorithm_id":"ext.demo","stage":"fit","version":"1.0.0"}',
     "m-1", "c-now", "2026-12-02T00:00:00Z", "platform", "active"),
    ("ext.demo@0.9.0", "ext.demo", "0.9.0", "t", "ext", "", '{"algorithm_id":"ext.demo","version":"0.9.0"}', "m-0", None,
     "2026-12-01T00:00:00Z", "platform", "disabled"),
    ("builtin.x@1.0.0", "builtin.x", "1.0.0", None, None, "train", '{"stage":"train"}', "m-x", "c-x", "2026-12-01T00:00:00Z",
     "platform@s", None)]


def _lock(**ops):
    """节点 → (引用, 清单摘要, 代码摘要, 动作)"""
    return json.dumps({n: {"op": ref, "manifest_sha": m, "code_digest": c, "action": a} for n, (ref, m, c, a) in ops.items()})


LOCKS = {"r-1": _lock(a=("ext.demo@1.0.0", "m-1", "c-old", "execute"), b=("builtin.x@1.0.0", "m-x", "c-x", "execute")),
         "r-2": _lock(a=("ext.demo@1.0.0", "m-1", "c-old", "execute"), z=("ext.demo@1.0.0", "m-1", "c-old", "execute")),
         "r-3": _lock(a=("ext.demo@1.0.0", "m-1", "c-now", "execute"), p=("builtin.x@1.0.0", "别的", "别的", "pinned"),
                      s=("builtin.x@1.0.0", "别的", "别的", "skip")),
         "r-4": _lock(a=("ext.gone@0.1.0", "m-g", "c-g", "execute")), "r-5": None, "r-6": "{}"}


@pytest.fixture()
def old(tmp_path):
    home = tmp_path / "var"
    db = old_library(home, rows=False)
    code = tmp_path / "code.py"
    code.write_text("x = 1\n")
    conn = sqlite3.connect(db, isolation_level=None)
    for r in ROWS:
        conn.execute(f"INSERT INTO algorithms VALUES({','.join('?' * len(r))})", r)
    conn.execute("INSERT INTO meta VALUES('algo_base_dir:ext.demo@1.0.0', ?)", (str(tmp_path),))
    conn.execute("INSERT INTO meta VALUES('algo_code_paths:ext.demo@1.0.0', ?)", (json.dumps([str(code)]),))
    for i, (rid, lock) in enumerate(LOCKS.items()):
        conn.execute("INSERT INTO runs(run_id,status,spec_json,spec_sha,lock_json,created_at) VALUES(?,?,?,?,?,?)",
                     (rid, "succeeded", "{}", "s", lock, f"2026-12-0{i + 1}"))
    conn.close()
    return home


def _table(home, name):
    conn = sqlite3.connect(home / "cyber.db")
    try:
        return sorted(conn.execute(f"SELECT * FROM {name}").fetchall(), key=repr)
    finally:
        conn.close()


def test_rows_move_over_unchanged(old, tmp_path):
    s = Store(old, migrate=True)
    a = s.algorithm("ext.demo@1.0.0")
    assert (a["owner"], a["namespace"], a["stage"], a["manifest_sha"], a["code_digest"], a["registered_at"], a["registered_by"],
            a["status"]) == ("t", "ext", "fit", "m-1", "c-now", "2026-12-02T00:00:00Z", "platform", "active")
    assert a["manifest"] == json.loads(ROWS[0][6])
    assert s.algorithm("ext.demo@0.9.0")["status"] == "disabled" and s.algorithm("ext.demo@0.9.0")["code_digest"] == ""
    x = s.algorithm("builtin.x@1.0.0")
    assert (x["namespace"], x["status"], x["owner"]) == ("builtin", "active", None), "缺的补上缺省值"
    assert s.algorithm("ext.demo")["version"] == "1.0.0" and len(s.algorithms()) == 3
    assert base_dir_of(s, "ext.demo@1.0.0") == tmp_path and code_now(s, a)
    s.close()
    assert _table(old, "algorithms_v1") == sorted(ROWS, key=repr), "旧表原样保留"


def test_the_old_name_is_a_read_only_view(old):
    before = _table(old, "algorithms")
    Store(old, migrate=True).close()
    after = _table(old, "algorithms")
    assert [r[:4] + r[6:8] + r[9:11] for r in after] == [r[:4] + r[6:8] + r[9:11] for r in before]
    db = sqlite3.connect(old / "cyber.db", isolation_level=None)
    for sql in ("INSERT OR REPLACE INTO algorithms(algo_ref,algorithm_id,version,owner,namespace,stage,manifest_json,manifest_sha,"
                "code_digest,registered_at,registered_by,status) VALUES('ext.n@1.0.0','ext.n','1.0.0','t','ext','','{}','m','c','t','p','active')",
                "UPDATE algorithms SET status='disabled' WHERE algo_ref='ext.demo@1.0.0'", "DELETE FROM algorithms"):
        with pytest.raises(sqlite3.OperationalError, match="view"):
            db.execute(sql)
    for stmt in _v1_statements():               # M1 之前的程序每次打开都执行一遍建表语句
        db.execute(stmt)
    assert db.execute("SELECT type FROM sqlite_master WHERE name='algorithms'").fetchall() == [("view",)], "没有另建一张表"
    db.close()
    assert _table(old, "algorithms") == after and "CREATE TABLE IF NOT EXISTS algorithms" in V1_SQL


def test_overwritten_history_is_noted(old):
    """以前同一个版本号原地换过内容：历史运行用的是哪一份，迁移之后仍查得到。"""
    s = Store(old, migrate=True)
    notes = {r["resource"]: json.loads(r["reason"]) for r in s.access_log() if r["action"] == "registry.legacy_conflict"}
    assert set(notes) == {"ext.demo@1.0.0", "ext.gone@0.1.0"}, "内容对得上的、没有执行的节点不记"
    n = notes["ext.demo@1.0.0"]
    assert n["registered"] == {"manifest": "m-1", "code": "c-now"}
    assert sorted((u["code"], u["runs"], u["first"], u["last"]) for u in n["used"]) == [("c-now", 1, "r-3", "r-3"), ("c-old", 2, "r-1", "r-2")]
    assert notes["ext.gone@0.1.0"]["registered"] is None, "登记已经没有了，也记下来"
    for rid, lock in LOCKS.items():
        assert s.q1("SELECT lock_json FROM runs WHERE run_id=?", (rid,))[0] == lock, "运行锁本身不改"
    assert not s.access_log(denied_only=True), "这是备注，不是拒绝记录"
    s.close()
    again = Store(old, migrate=True)
    assert again.migrated == [] and len([r for r in again.access_log() if r["action"] == "registry.legacy_conflict"]) == 2
    again.close()


def test_rehearsal_shows_what_changes(old):
    before = _table(old, "algorithms")
    rep = migrations.rehearse(old / "cyber.db")
    assert rep["problems"] == [] and rep["to"] == migrations.latest()
    ch = rep["changed_tables"]
    assert ch["assets"] == [None, 3] and ch["algorithms_v1"] == [None, 3] and "algorithms" not in ch and ch["access_log"] == [0, 2]
    assert _table(old, "algorithms") == before and migrations.status(old / "cyber.db")["version"] == 1


def test_a_broken_row_stops_the_migration(old):
    conn = sqlite3.connect(old / "cyber.db", isolation_level=None)
    conn.execute("UPDATE runs SET lock_json='不是 JSON' WHERE run_id='r-1'")
    conn.close()
    before = _table(old, "algorithms")
    with pytest.raises(migrations.StoreMigrationError, match="第 3 步"):
        Store(old, migrate=True)
    assert migrations.status(old / "cyber.db")["version"] == 2 and _table(old, "algorithms") == before


def test_programs_that_only_know_the_second_version_are_refused(old, monkeypatch):
    """第 2 版兼容 M1 之前的程序，不等于第 3 版兼容第 2 版的程序：它登记算法会写旧表名，所以干脆打不开。"""
    with monkeypatch.context() as m:
        m.setattr(migrations, "MIGRATIONS", [x for x in migrations.MIGRATIONS if x.number <= 3])
        s = Store(old, migrate=True)
        assert migrations.read_compat(s.conn) == 3
        s.close()
    monkeypatch.setattr(migrations, "MIGRATIONS", [m for m in migrations.MIGRATIONS if m.number <= 2])
    with pytest.raises(migrations.StoreTooNew, match="只认到第 2 版"):
        Store(old)


# ---------------------------------------------------------------------- 内置实现改按自己的内容记
FIT, GONE = "builtin.sysid.fit", "builtin.sysid.holdout"
NOW = ops.BUILTINS[FIT]["manifest"]["version"]
# 第 2 批的程序登记的样子：清单里列着整个核心的文件，代码摘要也是整个核心一起算的
OLD_MANIFEST = ops.BUILTINS[FIT]["manifest"] | {"entrypoint": "cyberstudio.ops.sysid:sysid_fit", "code_paths": ["runner.py", "ops/sysid.py"]}


@contextlib.contextmanager
def _up_to(monkeypatch, n):
    with monkeypatch.context() as m:
        m.setattr(migrations, "MIGRATIONS", [x for x in migrations.MIGRATIONS if x.number <= n])
        yield


@pytest.fixture()
def third(tmp_path, monkeypatch):
    """第 3 版的库：登记着内置实现的现在这一版与一个别的版本，和一个外部实现。"""
    home = tmp_path / "var3"
    with _up_to(monkeypatch, 3):
        s = Store(home)
        for aid, version, man in ((FIT, NOW, OLD_MANIFEST), (GONE, "0.9.0", {"algorithm_id": GONE, "version": "0.9.0"}),
                                  ("ext.demo", "1.0.0", {"algorithm_id": "ext.demo", "version": "1.0.0", "entrypoint": "cmd:python a.py"})):
            s.put_asset("implementation", aid, version, spec=man, spec_sha=digest(man), digests={"code": f"旧的-{aid}"}, by="platform@s",
                        owner="platform", location={"base_dir": "/x"} if aid == "ext.demo" else None)
        s.set_asset_status("implementation", FIT, NOW, "disabled")
        s.close()
    return home


def test_builtins_are_recorded_by_their_own_content(third):
    before = {r["asset_id"]: r for r in _rows(third)}
    s = Store(third, migrate=True)
    try:
        assert s.migrated == [m.number for m in migrations.MIGRATIONS if m.number > 3]
        row, was = s.asset("implementation", FIT, NOW), before[FIT]
        assert row["spec"]["entrypoint"] == f"builtin:{FIT}" and row["spec"]["code_paths"] == []
        assert row["spec_sha"] == digest(row["spec"]) and row["digests"] == {"code": ops.impl_digest(FIT)}
        assert row["content_sha"] == assets.content_sha("implementation", row["spec_sha"], row["digests"])
        assert row["legacy"] == {"manifest_sha": digest(OLD_MANIFEST), "code_digest": f"旧的-{FIT}"}
        for k in ("status", "registered_at", "registered_by", "owner", "namespace", "location"):
            assert row[k] == (json.loads(was["location_json"]) if k == "location" else was[k]), k
        for aid in (GONE, "ext.demo"):
            now = {r["asset_id"]: r for r in _rows(third)}[aid]
            assert now.pop("legacy_json") is None and now == before[aid], "别的版本、外部实现一个字都没动"
        assert [(b["digest"], b["recorded_by"], b["files"]) for b in s.core_builds()] == [(f"旧的-{FIT}", "migration", {})]
        notes = [r for r in s.access_log() if r["action"] == "registry.rebased"]
        assert [r["resource"] for r in notes] == [f"{FIT}@{NOW}"]
        assert json.loads(notes[0]["reason"]) == {"from": row["legacy"], "to": {"manifest_sha": row["spec_sha"], "code_digest": ops.impl_digest(FIT)}}
        assert len(ensure_builtins(s)) == 18 and s.has_core_build(ops.core_build()), "之后登记不冲突，缺的补上"
        assert s.asset("implementation", FIT, NOW)["status"] == "disabled" and load(s, FIT)["code_digest"] == ops.impl_digest(FIT)
    finally:
        s.close()
    Store(third, migrate=True).close()
    assert migrations.read_compat(sqlite3.connect(third / "cyber.db")) >= 4


def _rows(home):
    conn = sqlite3.connect(home / "cyber.db")
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM assets ORDER BY asset_id")]
    finally:
        conn.close()


def test_the_second_batch_is_refused(third, monkeypatch):
    """它认不得核心构建，会在原版本上把内置实现改回旧的内容：打不开。"""
    Store(third, migrate=True).close()
    with _up_to(monkeypatch, 3), pytest.raises(migrations.StoreTooNew, match="只认到第 3 版"):
        Store(third)


# ---------------------------------------------------------------------- 真正的旧程序
def _program(commit: str, dest: Path) -> Path:
    """把仓库历史里的一个版本取出来，返回它的 src 目录。"""
    dest.mkdir(parents=True)
    tar = subprocess.run(["git", "-C", str(ROOT), "archive", commit, "src", "pyproject.toml"], capture_output=True)
    if tar.returncode != 0:
        pytest.skip(f"仓库里没有提交 {commit}（浅克隆？）")
    subprocess.run(["tar", "-x", "-C", str(dest)], input=tar.stdout, check=True)
    return dest / "src"


class Program:
    """用旧程序的源码跑一段 Python：svc(角色) 拿服务对象，out 里放结果。"""

    def __init__(self, src: Path, home: Path, vault: Path):
        self.src, self.home, self.vault = src, home, vault

    def env(self):
        keep = {k: v for k, v in os.environ.items() if not k.startswith("CYBER_")}
        return keep | {"PYTHONPATH": str(self.src), "CYBER_HOME": str(self.home), "CYBER_VAULT": str(self.vault)}

    def run(self, body: str) -> dict:
        code = ("import json\nimport cyberstudio\n"
                f"assert cyberstudio.__file__.startswith({str(self.src)!r}), cyberstudio.__file__\n"
                "from cyberstudio.service import Cyber\nfrom cyberstudio import pipelines\nout = {}\n"
                "def svc(role='researcher'): return Cyber(role=role, session='old')\n"
                "def attempt(f):\n    try: return {'ok': f()}\n    except Exception as e: return {'error': f'{type(e).__name__}: {e}'}\n"
                "FIT = dict(template='fixture-linear-v1', hidden='hidden/fixture-h1', probe_ids=['step-mcp-s'], multistart=1, control_eval=False)\n"
                f"{body}\nprint('RESULT ' + json.dumps(out, default=str))")
        p = subprocess.run([sys.executable, "-c", code], env=self.env(), capture_output=True, text=True, timeout=300)
        assert p.returncode == 0, p.stdout[-1500:] + p.stderr[-3000:]
        return json.loads(next(x for x in p.stdout.splitlines() if x.startswith("RESULT "))[7:])

    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "cyberstudio.cli", *args], env=self.env(), capture_output=True, text=True, timeout=120)


# 旧程序能读到的东西：迁移前后各读一遍，应当一模一样
READ = """
s = svc()
out['runs'] = [(r['run_id'], r['status'], r['metrics']) for r in s.runs()]
out['status'] = {r: [(n['node'], n['status'], n['op'], n['outputs']) for n in s.status(r)['nodes']] for r, *_ in out['runs']}
out['artifacts'] = {r: sorted((a['artifact_id'], a['provenance']['algorithm'], a['provenance']['code_digest']) for a in s.artifacts(r)) for r, *_ in out['runs']}
out['locks'] = {r: s.store.run(r)['lock'] for r, *_ in out['runs']}
rows = sorted((a['algo_ref'], a['status'], a['registered_at'], a['stage'], a['manifest_sha'], a['code_digest']) for a in s.algorithms())
out['algorithms'] = [r if r[0].startswith('ext.') else r[:4] for r in rows]          # 内置实现的摘要迁移时换了算法，别的不变
out['manifest'] = s.store.algorithm('ext.old.note')['manifest']
out['comparisons'] = [(c['comparison_id'], c['valid'], c['report_artifact']) for c in s.comparisons()]
out['memory'] = [(m['item_id'], m['title'], m['status']) for m in s.memory()]
out['integrity'] = all(s.store.verify_artifact(a[0])[0] for rows in out['artifacts'].values() for a in rows)
"""
NOTE_TOOL = """
import json, pathlib, sys
spec = json.loads(pathlib.Path(sys.argv[sys.argv.index("--input") + 1]).read_text())
out = pathlib.Path(spec["output_dir"])
(out / "note.json").write_text(json.dumps({"text": "旧程序"}, ensure_ascii=False))
(out / "outputs.json").write_text(json.dumps({"evidence_kind": "sim", "outputs": {"note": {"path": "note.json"}}}))
"""


@pytest.fixture(scope="module")
def history(tmp_path_factory):
    """M1 之前的程序建的实验库：登记、运行、对照、研究记忆；中间改过一次内置实现的代码，原版本上刷新了登记。"""
    root = tmp_path_factory.mktemp("old-program")
    src = _program(BEFORE_M1, root / "before-m1")
    prog = Program(src, root / "var", root / "vault")
    (root / "tool").mkdir()
    (root / "tool/note.py").write_text(NOTE_TOOL)
    man = {"schema_version": "AlgorithmManifest.v1", "algorithm_id": "ext.old.note", "version": "0.1.0", "owner": "t",
           "entrypoint": "cmd:python note.py", "outputs": {"note": "Note"}, "code_paths": ["note.py"]}
    first = prog.run(f"""
from cyberstudio.seed import ensure_tokens
ensure_tokens()
plat = svc('platform'); plat.init(seed=7)
out['registered'] = plat.register({man!r}, base_dir={str(root / 'tool')!r})
s = svc()
out['a'] = s.run(pipelines.pipeline_b(max_nfev=15, **FIT))['run_id']
out['note'] = s.run({{'nodes': [{{'id': 'n', 'op': 'ext.old.note'}}]}})['result']
""")
    assert first["registered"]["ok"] and first["note"]["status"] == "succeeded", first
    p = src / "cyberstudio/ops/sysid.py"
    p.write_text(p.read_text() + "\n# 改了一处\n")
    second = prog.run("""
svc('platform').init()                      # 旧规则：内置实现代码变了，原版本上刷新
s = svc()
a = s.store.runs()[-1]['run_id']
out['b'] = s.run(pipelines.pipeline_b(max_nfev=20, **FIT))['run_id']
out['cmp'] = s.compare(a, out['b'], interventions=['fit.config.max_nfev'])['comparison_id']
s.memory_add('finding', '旧程序记的', links={'runs': [a]})
""")
    before = prog.run(READ)
    assert before["integrity"] and len(before["runs"]) == 3
    return {"root": root, "prog": prog, "a": first["a"], "b": second["b"], "before": before}


@pytest.fixture(scope="module")
def migrated(history):
    s = Store(history["prog"].home, check_schema=False)
    rep = migrations.upgrade(s)
    s.close()
    assert rep["from"] == 1 and rep["to"] == migrations.latest() and rep["problems"] == []
    return history


def test_old_program_reads_what_it_did_before(migrated):
    after = migrated["prog"].run(READ)
    for k, v in migrated["before"].items():
        assert after[k] == v, f"{k} 变了"


def test_history_stays_traceable(migrated):
    """迁移之后：每次历史运行用的是哪个实现、哪份内容都查得到，并且知道和现在登记的是不是同一份。"""
    s = Store(migrated["prog"].home)
    try:
        a, b = s.run(migrated["a"]), s.run(migrated["b"])
        ref = a["lock"]["fit"]["op"]
        assert ref == b["lock"]["fit"]["op"] == "builtin.sysid.fit@1.0.0"
        was, now = a["lock"]["fit"]["code_digest"], b["lock"]["fit"]["code_digest"]
        row = s.asset("implementation", "builtin.sysid.fit", "1.0.0")
        assert was != now == row["digests"]["code"] and not row["legacy"], "内置实现后来升过版本，旧版本的登记原样留着"
        notes = {r["resource"]: json.loads(r["reason"]) for r in s.access_log(limit=500) if r["action"] == "registry.legacy_conflict"}
        used = {u["code"]: (u["first"], u["last"]) for u in notes[ref]["used"]}
        assert used == {was: (a["run_id"], a["run_id"]), now: (b["run_id"], b["run_id"])} and notes[ref]["registered"]["code"] == now
        assert "ext.old.note@0.1.0" not in notes, "没有换过内容的不记"
        out = s.artifact(a["result"]["outputs"]["fit.twin_candidate"])
        assert out["provenance"]["algorithm"] == ref and out["provenance"]["code_digest"] == was, "产物的来源记录没有动"
        rep = s.read_json(next(c for c in s.comparisons())["report_artifact"])
        assert {d["path"] for d in rep["diffs"]} >= {"fit.config.max_nfev", "fit.code"}, "对照报告原样可读"
    finally:
        s.close()


def test_what_the_old_program_can_still_write(migrated):
    """M1 之前的程序不检查库的版本，拦不住它打开。登记算法会报错；内置实现跑的、记的都是它自己登记过的那一版；外部实现、
    研究记忆照常，写下的东西新程序读得到。"""
    root, prog = migrated["root"], migrated["prog"]
    got = prog.run(f"""
plat, s = svc('platform'), svc()
man = s.store.algorithm('ext.old.note')['manifest'] | {{'version': '0.2.0'}}
out['register'] = attempt(lambda: plat.register(man, base_dir={str(root / 'tool')!r}))
out['disable'] = attempt(lambda: plat.set_algorithm_status('ext.old.note', 'disabled'))
out['init'] = attempt(lambda: plat.init() and 'ok')
out['ext'] = s.run({{'nodes': [{{'id': 'n', 'op': 'ext.old.note', 'cache': 'off'}}]}})['result']
out['researcher'] = s.run(pipelines.pipeline_b(max_nfev=10, **FIT))['result']
out['platform'] = plat.run(pipelines.pipeline_b(max_nfev=12, **FIT))['result']
out['memory'] = s.memory_add('note', '迁移之后旧程序写的')['item_id']
out['tables'] = [r['type'] for r in s.store.q("SELECT type FROM sqlite_master WHERE name='algorithms'")]
""")
    for k in ("register", "disable"):
        assert "cannot modify algorithms because it is a view" in got[k]["error"], got[k]
    assert got["init"] == {"ok": "ok"} and got["ext"]["status"] == "succeeded" and got["tables"] == ["view"]
    s = Store(prog.home)
    try:
        assert s.run(got["ext"]["run_id"])["status"] == "succeeded" and all(s.verify_artifact(x)[0] for x in got["ext"]["outputs"].values())
        assert s.memory_item(got["memory"])["title"] == "迁移之后旧程序写的"
        assert len(s.assets("implementation")) == len(s.q("SELECT 1 FROM algorithms_v1")), "没有多出登记"
        fit = s.asset("implementation", "builtin.sysid.fit", "1.0.0")
        for who in ("researcher", "platform"):
            made = s.artifact(got[who]["outputs"]["fit.twin_candidate"])["provenance"]
            assert (made["algorithm"], made["code_digest"]) == ("builtin.sysid.fit@1.0.0", fit["digests"]["code"])
        assert migrations.problems(s.conn) == [] and s.schema_version == migrations.latest(), "旧程序没有改库的版本"
    finally:
        s.close()
    tool = root / "tool/note.py"                 # 外部实现的代码变了，旧程序也照样拦得住（靠 meta 里那份副本）
    tool.write_text(NOTE_TOOL + "# 改了\n")
    got = prog.run("out['ext'] = svc().run({'nodes': [{'id': 'n', 'op': 'ext.old.note', 'cache': 'off'}]})['result']")
    tool.write_text(NOTE_TOOL)
    assert got["ext"]["status"] == "failed" and got["ext"]["failure"]["category"] == "integrity"


def test_the_new_program_takes_over(migrated, monkeypatch):
    """迁移之后：登记核心构建与内置实现的新版本，照常运行；旧程序的缓存不复用。研究者这时用旧程序跑内置实现，会被它的完整性检查
    拦下。（旧程序的平台身份拦不住：它会用旧代码跑、记成新版本。迁移之后不要再用旧程序写这个库，docs/INSTALL.md。）"""
    from cyberstudio.service import Cyber
    from singlefinger import pipelines
    prog = migrated["prog"]
    monkeypatch.setenv("CYBER_VAULT", str(prog.vault))
    plat = Cyber(home=prog.home, role="platform")
    try:
        assert len(plat.init()["builtins_registered"]) == 19 and plat.store.has_core_build(ops.core_build())
        kw = dict(template="fixture-linear-v1", hidden="hidden/fixture-h1", probe_ids=["step-mcp-s"], multistart=1, control_eval=False)
        res = Cyber(store=plat.store, role="researcher", session="new")
        run = res.run(pipelines.pipeline_b(max_nfev=15, **kw))
        assert run["result"]["status"] == "succeeded", run["result"].get("failure")
        assert not [n for n in plat.store.node_runs(run["run_id"]) if n["cache_hit"]]
        rep = res.compare(migrated["a"], run["run_id"])
        assert {"fit.op", "fit.code", "fit.manifest", "fit.core"} <= {d["path"] for d in rep["undeclared_diffs"]} and not rep["valid"]
    finally:
        plat.close()
    got = prog.run("out['r'] = svc().run(pipelines.pipeline_b(max_nfev=10, **FIT))['result']")["r"]
    assert got["status"] == "failed" and got["failure"]["category"] == "integrity"


@pytest.mark.parametrize("commit, knows", [(BATCH_1, 2), (BATCH_2, 3)])
def test_programs_from_m1_refuse_the_migrated_library(migrated, tmp_path, commit, knows):
    """M1 里较早的程序：不论读写都打不开，提示清楚，不是写到一半才出错。"""
    prog = Program(_program(commit, tmp_path / "program"), migrated["prog"].home, migrated["prog"].vault)
    for argv in (["runs"], ["--as", "platform", "init"], ["registry", "list"]):
        p = prog.cli(*argv)
        assert p.returncode == 1 and f"只认到第 {knows} 版" in p.stderr and "Traceback" not in p.stderr, (argv, p.stderr[-500:])
