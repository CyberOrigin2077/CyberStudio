"""实验库的迁移（M1-0）：新库直接到最新版；旧库不自动迁移，只由 cyber store migrate 迁；出错回滚；数据不变。"""
from __future__ import annotations

import os
import re
import signal
import socket
import sqlite3
import stat
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from cyberstudio import cli
from cyberstudio.config import token_hash
from cyberstudio.seed import ensure_tokens
from cyberstudio.store import Store, migrations
from cyberstudio.store.migrations import (Migration, StoreMigrationError, StoreMigrationRequired, StoreSchemaError,
                                          StoreTooNew)

V1_SQL = (Path(__file__).parent / "store_v1.sql").read_text()

# 每张表一行样例；值只为核对迁移前后不变
ROWS = {
    "algorithms": ("ext.demo@1.0.0", "ext.demo", "1.0.0", "t", "ext", "fit", '{"stage":"fit"}', "ms", "cd",
                   "2026-12-01T00:00:00Z", "platform", "disabled"),
    "artifacts": ("a-1", "TwinSpec", "TwinSpec.v1", "r-1", 1, "n", "o", "00" * 32, 2, "sha256://00", "application/json",
                  "sim", "public", "{}", "{}", "2026-12-01T00:00:00Z"),
    "lineage": ("a-1", "a-0", "input"),
    "runs": ("r-1", None, None, 0, "旧运行", "B", "full", "succeeded", "{}", "ss", None, None, None, None, "researcher",
             "researcher", "s", "2026-12-01T00:00:00Z", None, None, 1, 0, 1.0, None, None, "sim"),
    "attempts": ("r-1", 1, "succeeded", None, None, None, 123, "host", None),
    "memory_items": ("m-1", "finding", "标题", "正文", "open", "{}", "[]", "s", "researcher", "t", "t"),
    "feedback": ("f-1", "r-1", "t", "a-1", "t", "platform"),
    "ledgers": ("target:x:probe", "target:x", "probe", 8.0, 2.0, "t", "platform", ""),
    "comparisons": ("c-1", "e-1", "[]", 1, "a-1", "{}", "t", "platform"),
}


def _v1_statements():
    return [s.strip() for s in re.sub(r"^--.*$", "", V1_SQL, flags=re.M).split(";") if s.strip()]


def old_library(home: Path, rows: bool = True) -> Path:
    """按 M1 之前的程序建一个第 1 版的库。"""
    home.mkdir(parents=True, exist_ok=True)
    (home / "runs").mkdir(exist_ok=True)
    db = home / "cyber.db"
    conn = sqlite3.connect(db, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL")
    for s in _v1_statements():
        conn.execute(s)
    conn.execute("INSERT INTO meta(key,value) VALUES('schema_version','1')")
    conn.execute("INSERT INTO meta(key,value) VALUES('initialized_at','2026-12-01T00:00:00Z')")
    if rows:
        for table, values in ROWS.items():
            conn.execute(f"INSERT INTO {table} VALUES({','.join('?' * len(values))})", values)
    conn.close()
    return db


def dump(db: Path) -> dict:
    """每张表（含只读视图）的列与全部行（meta 里的版本键、迁移历史除外），用来核对迁移前后数据不变。"""
    conn = sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True)
    try:
        out = {}
        for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view') "
                                    "AND name NOT LIKE 'sqlite_%'").fetchall():
            if name == "schema_migrations":
                continue
            rows = conn.execute(f'SELECT * FROM "{name}"').fetchall()
            if name == "meta":
                rows = [r for r in rows if not r[0].startswith("schema_")]
            out[name] = sorted(rows, key=repr)
        return out
    finally:
        conn.close()


def columns(store: Store) -> dict:
    names = [r["name"] for r in store.q("SELECT name FROM sqlite_master WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%'")]
    return {n: [tuple(c)[1:] for c in store.q(f'PRAGMA table_info("{n}")')] for n in sorted(names)}


def indexes(store: Store) -> list:
    return sorted(tuple(r) for r in store.q("SELECT name, tbl_name, sql FROM sqlite_master WHERE type='index' "
                                            "AND name NOT LIKE 'sqlite_%'"))


# ---------------------------------------------------------------------- 第 1 版冻结
def test_baseline_is_frozen():
    norm = lambda s: [re.sub(r"\s+", " ", x) for x in s]  # noqa: E731
    assert norm(migrations._statements(migrations.BASELINE)) == norm(_v1_statements()), "第 1 版的建表语句不能改，写成新的一步"


# ---------------------------------------------------------------------- 新库
def test_new_library_is_latest(tmp_path):
    s = Store(tmp_path)
    assert s.schema_version == migrations.latest() >= 2
    assert [r["number"] for r in s.q("SELECT number FROM schema_migrations ORDER BY number")] \
        == [m.number for m in migrations.MIGRATIONS]
    assert migrations.read_compat(s.conn) == max(m.compat for m in migrations.MIGRATIONS)
    s.close()
    s2 = Store(tmp_path)
    assert s2.migrated == [] and s2.schema_version == migrations.latest()
    s2.close()


def test_two_openers_create_one_library(tmp_path):
    errors, versions = [], []

    def opener():
        try:
            s = Store(tmp_path)
            versions.append(s.schema_version)
            s.close()
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    ts = [threading.Thread(target=opener) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errors and versions == [migrations.latest()] * 6
    s = Store(tmp_path)
    assert len(s.q("SELECT 1 FROM schema_migrations")) == len(migrations.MIGRATIONS)
    s.close()


# ---------------------------------------------------------------------- 旧库
def test_old_library_is_refused_and_left_alone(tmp_path):
    db = old_library(tmp_path / "var")
    before = dump(db)
    with pytest.raises(StoreMigrationRequired) as e:
        Store(tmp_path / "var")
    assert "cyber --home" in str(e.value) and "store migrate" in str(e.value)
    conn = sqlite3.connect(db)
    assert conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0] == "1"
    assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name='schema_migrations'").fetchone()
    conn.close()
    assert dump(db) == before


def test_migrated_library_keeps_data_and_matches_new(tmp_path):
    db = old_library(tmp_path / "old")
    before = dump(db)
    s = Store(tmp_path / "old", migrate=True)
    assert s.migrated == [m.number for m in migrations.MIGRATIONS]
    assert s.schema_version == migrations.latest()
    fresh = Store(tmp_path / "new")
    assert columns(s) == columns(fresh) and indexes(s) == indexes(fresh)
    s.close()
    fresh.close()
    assert {k: v for k, v in dump(db).items() if k in before} == before
    again = Store(tmp_path / "old", migrate=True)
    assert again.migrated == []
    again.close()


def test_library_missing_a_v1_table_gets_it(tmp_path):
    """第 1 版的表是陆续加的：早期的库可能缺几张，迁移时补上。"""
    db = old_library(tmp_path / "var")
    conn = sqlite3.connect(db)
    conn.execute("DROP TABLE feedback")
    conn.close()
    s = Store(tmp_path / "var", migrate=True)
    assert s.q("PRAGMA table_info(feedback)")
    s.close()


def _bad(c):
    c.execute("CREATE TABLE half_done (x TEXT)")
    c.execute("SELECT no_such_column FROM meta")


def test_failed_step_rolls_back_then_resumes(tmp_path, monkeypatch):
    old_library(tmp_path / "var")
    n = migrations.latest() + 1
    good = list(migrations.MIGRATIONS)
    monkeypatch.setattr(migrations, "MIGRATIONS", good + [Migration(n, "broken", _bad, compat=1)])
    with pytest.raises(StoreMigrationError) as e:
        Store(tmp_path / "var", migrate=True)
    assert f"第 {n} 步" in str(e.value) and f"第 {n - 1} 版" in str(e.value)
    conn = sqlite3.connect(tmp_path / "var" / "cyber.db")
    assert conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0] == str(n - 1)
    assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name='half_done'").fetchone()
    conn.close()
    monkeypatch.setattr(migrations, "MIGRATIONS",
                        good + [Migration(n, "fixed", lambda c: c.execute("CREATE TABLE ok_done (x TEXT)"), compat=1)])
    s = Store(tmp_path / "var", migrate=True)
    assert s.migrated == [n] and s.schema_version == n and s.q("PRAGMA table_info(ok_done)")
    s.close()


def test_concurrent_migration_runs_each_step_once(tmp_path, monkeypatch):
    old_library(tmp_path / "var")
    ran = []
    monkeypatch.setattr(migrations, "MIGRATIONS", migrations.MIGRATIONS + [
        Migration(migrations.latest() + 1, "slow", lambda c: (ran.append(1), c.execute("CREATE TABLE slow_done (x TEXT)"))[1],
                  compat=1)])
    errors = []

    def run():
        try:
            Store(tmp_path / "var", migrate=True).close()
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    ts = [threading.Thread(target=run) for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errors and len(ran) == 1


def test_newer_library(tmp_path):
    s = Store(tmp_path)
    s.meta("schema_version", str(migrations.latest() + 3))
    s.meta("schema_compat", str(migrations.latest()))
    s.close()
    Store(tmp_path).close()                              # 新的结构这份程序还打得开
    s = Store(tmp_path, check_schema=False)
    s.meta("schema_compat", str(migrations.latest() + 1))
    s.close()
    with pytest.raises(StoreTooNew):
        Store(tmp_path)
    with pytest.raises(StoreTooNew):
        Store(tmp_path, migrate=True)


def test_feedback_survives_new_columns(tmp_path):
    """按列名写入：以后给反馈表加列，旧的写法照常。"""
    s = Store(tmp_path)
    s.conn.execute("ALTER TABLE feedback ADD COLUMN note TEXT DEFAULT ''")
    s.put_feedback("f-9", "r-1", "t", "a-1", "platform")
    assert dict(s.q1("SELECT * FROM feedback WHERE feedback_id='f-9'"))["created_by"] == "platform"
    s.close()


# ---------------------------------------------------------------------- 备份与演练
def test_backup_is_private_and_still_old(tmp_path):
    db = old_library(tmp_path / "var")
    dest = tmp_path / "backup.db"
    migrations.backup(db, dest)
    assert stat.S_IMODE(os.stat(dest).st_mode) == 0o600
    assert dump(dest) == dump(db)
    with pytest.raises(StoreSchemaError, match="已经存在"):
        migrations.backup(db, dest)
    with pytest.raises(StoreSchemaError, match="目录不存在"):
        migrations.backup(db, tmp_path / "missing" / "x.db")
    assert migrations.status(dest)["version"] == 1                 # 失败的备份不动原有的文件


def test_rehearsal_changes_nothing(tmp_path):
    db = old_library(tmp_path / "var")
    before, mtime = dump(db), db.stat().st_mtime_ns
    rep = migrations.rehearse(db)
    assert rep["from"] == 1 and rep["to"] == migrations.latest() and rep["problems"] == []
    assert rep["changed_tables"]["schema_migrations"] == [None, len(migrations.MIGRATIONS)]
    assert dump(db) == before and db.stat().st_mtime_ns == mtime
    assert migrations.status(db)["version"] == 1


# ---------------------------------------------------------------------- 命令行
@pytest.fixture()
def cli_env(tmp_path, monkeypatch):
    home, vault = tmp_path / "var", tmp_path / "vault"
    monkeypatch.setenv("CYBER_VAULT", str(vault))
    for k in ("CYBER_HOME", "CYBER_ROLE", "CYBER_TOKEN", "CYBER_STRICT_TOKENS"):
        monkeypatch.delenv(k, raising=False)
    ensure_tokens()
    db = old_library(home)
    conn = sqlite3.connect(db, isolation_level=None)
    conn.execute("INSERT INTO meta(key,value) VALUES('vault_path',?)", (str(vault),))
    conn.execute("INSERT INTO meta(key,value) VALUES('token_sha256:platform',?)",
                 (token_hash((vault / "tokens" / "platform.token").read_text().strip()),))
    conn.close()
    return home


def _run(argv, capsys):
    try:
        cli.main(argv)
        code = 0
    except SystemExit as e:
        code = e.code
    out = capsys.readouterr()
    return code, out.out, out.err


def test_cli_refuses_an_old_library(cli_env, capsys):
    code, _, err = _run(["--home", str(cli_env), "runs"], capsys)
    assert code == 1 and "store migrate" in err
    code, out, _ = _run(["--home", str(cli_env), "store", "status"], capsys)
    assert code == 0 and "第 1 版" in out and "migration_history" in out


def test_cli_rehearses_by_default(cli_env, capsys):
    before = dump(cli_env / "cyber.db")
    code, out, _ = _run(["--home", str(cli_env), "store", "migrate"], capsys)
    assert code == 0 and "演练" in out and "通过" in out
    assert dump(cli_env / "cyber.db") == before
    assert migrations.status(cli_env / "cyber.db")["version"] == 1


def test_cli_apply_needs_backup_choice_and_platform(cli_env, tmp_path, capsys):
    code, _, err = _run(["--home", str(cli_env), "--as", "platform", "store", "migrate", "--apply"], capsys)
    assert code == 2 and "--backup" in err
    code, _, err = _run(["--home", str(cli_env), "store", "migrate", "--apply", "--no-backup"], capsys)
    assert code == 3 and "store.migrate" in err
    assert migrations.status(cli_env / "cyber.db")["version"] == 1

    dest = tmp_path / "before.db"
    dest.write_text("已有的文件")
    code, _, err = _run(["--home", str(cli_env), "--as", "platform", "store", "migrate", "--apply", "--backup", str(dest)], capsys)
    assert code == 1 and "已经存在" in err and dest.read_text() == "已有的文件"
    assert migrations.status(cli_env / "cyber.db")["version"] == 1        # 备份没成功，就不迁移
    dest.unlink()
    code, out, _ = _run(["--home", str(cli_env), "--as", "platform", "store", "migrate", "--apply", "--backup", str(dest)], capsys)
    assert code == 0 and "已迁移" in out
    assert migrations.status(cli_env / "cyber.db")["version"] == migrations.latest()
    assert migrations.status(dest)["version"] == 1                 # 备份停在旧版本，可以退回
    code, out, _ = _run(["--home", str(cli_env), "store", "migrate"], capsys)
    assert code == 0 and "不需要迁移" in out
    code, out, _ = _run(["--home", str(cli_env), "runs"], capsys)
    assert code == 0 and "r-1" in out


# ---------------------------------------------------------------------- 兼容
def test_every_step_declares_its_compatibility():
    """前面的步骤兼容旧程序，不说明后面的也兼容：没有默认值，忘了写就报错。"""
    with pytest.raises(TypeError):
        Migration(99, "忘了写", lambda c: None)
    assert all(1 <= m.compat <= m.number for m in migrations.MIGRATIONS)


def test_compatibility_never_goes_back_down(tmp_path, monkeypatch):
    """有一步旧程序打不开，后面再加只新增的步骤，库也不会又变得“旧程序能打开”。"""
    n = migrations.latest()
    noop = lambda c: None  # noqa: E731
    monkeypatch.setattr(migrations, "MIGRATIONS", migrations.MIGRATIONS + [
        Migration(n + 1, "breaking", noop, compat=n + 1), Migration(n + 2, "additive", noop, compat=1)])
    s = Store(tmp_path)
    assert s.schema_version == n + 2 and migrations.read_compat(s.conn) == n + 1
    s.close()
    monkeypatch.setattr(migrations, "MIGRATIONS", migrations.MIGRATIONS[:-2])        # 换成只认到 n 的程序
    with pytest.raises(StoreTooNew):
        Store(tmp_path)


# ---------------------------------------------------------------------- 维护窗口
def _apply(home, *extra):
    return ["--home", str(home), "--as", "platform", "store", "migrate", "--apply", "--no-backup", *extra]


def _other_process(db, body):
    """另一个进程：像 M1 之前的程序那样直接打开库，不看版本。"""
    return subprocess.Popen([sys.executable, "-c", "import sqlite3, sys\n"
                             f"c = sqlite3.connect({str(db)!r}, timeout=1, isolation_level=None)\n" + body],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def _mark_running(home, pid, host):
    conn = sqlite3.connect(home / "cyber.db", isolation_level=None)
    conn.execute("UPDATE runs SET status='running'")
    conn.execute("UPDATE attempts SET worker_pid=?, host=?", (pid, host))
    conn.close()


def test_refuses_while_another_process_has_the_library_open(cli_env, tmp_path, capsys):
    """面板、MCP、代理会话开着库（新旧程序都一样）：不迁移，它也照常用；关掉之后才迁移。"""
    db = cli_env / "cyber.db"
    before = dump(db)
    other = _other_process(db, "c.execute('SELECT COUNT(*) FROM runs').fetchall()\nprint('open', flush=True)\nsys.stdin.readline()\n"
                               "c.execute(\"INSERT INTO meta VALUES('其他进程', '照常写')\")\nprint('wrote', flush=True)\nsys.stdin.readline()")
    try:
        assert other.stdout.readline().strip() == "open"
        dest = tmp_path / "b.db"
        code, _, err = _run(["--home", str(cli_env), "--as", "platform", "store", "migrate", "--apply", "--backup", str(dest)], capsys)
        assert code == 1 and "别的进程开着" in err and not dest.exists()
        assert dump(db) == before and migrations.status(db)["version"] == 1
        other.stdin.write("\n")
        other.stdin.flush()
        assert other.stdout.readline().strip() == "wrote"
    finally:
        other.communicate("\n", timeout=10)
    code, out, _ = _run(_apply(cli_env), capsys)
    assert code == 0 and "已迁移" in out
    s = Store(cli_env)
    assert s.meta("其他进程") == "照常写" and s.q1("PRAGMA journal_mode")[0] == "wal" and s.q1("PRAGMA locking_mode")[0] == "normal"
    s.close()


def test_nobody_else_can_read_or_write_during_the_migration(tmp_path, monkeypatch):
    """整个窗口里，别的进程（包括新提交）读写都进不来：执行某一步的时候，和还没有开始执行、正在演练的时候都一样；迁完就能用。"""
    db, seen = old_library(tmp_path / "var"), {}

    def probe(when):
        got = []
        for sql in ("SELECT COUNT(*) FROM runs", "INSERT INTO meta VALUES('插进来', '1')"):
            p = _other_process(db, f"try:\n c.execute({sql!r}).fetchall()\n print('ok')\nexcept sqlite3.OperationalError as e: print(e)")
            got.append(p.communicate(timeout=20)[0].strip())
        seen[when] = got

    def step(c):
        if c.execute("PRAGMA database_list").fetchone()[2] == str(db.resolve()):         # 只在真正的库上试，不在演练的副本上
            probe("执行一步")
    real = migrations.rehearse
    monkeypatch.setattr(migrations, "rehearse", lambda c: (probe("演练"), real(c))[1])
    monkeypatch.setattr(migrations, "MIGRATIONS", migrations.MIGRATIONS + [Migration(migrations.latest() + 1, "probe", step, compat=1)])
    s = Store(tmp_path / "var", check_schema=False)
    rep = migrations.upgrade(s)
    locked = ["database is locked"] * 2
    assert rep["applied"][-1] == migrations.latest() and seen == {"演练": locked, "执行一步": locked}
    p = _other_process(db, "print(c.execute('SELECT value FROM meta WHERE key=?', ('schema_version',)).fetchone()[0])")
    assert p.communicate(timeout=20)[0].strip() == str(migrations.latest()), "窗口结束，别的进程又能读了"
    assert s.meta("插进来") is None
    s.close()


def test_opening_during_a_migration_says_so(tmp_path, monkeypatch, capsys):
    """迁移期间别的程序来开这个库：等一会儿还进不来，就说清楚是怎么回事，不抛一串 SQLite 的报错。"""
    from cyberstudio import store as S
    Store(tmp_path / "var").close()
    holder = Store(tmp_path / "var")
    monkeypatch.setattr(S, "BUSY_S", 0.2)
    with migrations.exclusive(holder):
        with pytest.raises(migrations.StoreBusy, match="正被别的进程独占"):
            Store(tmp_path / "var")
        code, _, err = _run(["--home", str(tmp_path / "var"), "runs"], capsys)
        assert code == 1 and err.startswith("✗") and "稍后再试" in err
    holder.close()
    Store(tmp_path / "var").close()


def test_rehearses_before_touching_the_library(tmp_path, monkeypatch):
    """有一步在副本上就过不去：真正的库一步也不迁。"""
    db = old_library(tmp_path / "var")
    before = dump(db)
    monkeypatch.setattr(migrations, "MIGRATIONS", migrations.MIGRATIONS + [Migration(migrations.latest() + 1, "broken", _bad, compat=1)])
    s = Store(tmp_path / "var", check_schema=False)
    with pytest.raises(StoreMigrationError):
        migrations.upgrade(s)
    assert s.schema_version == 1
    s.close()
    assert dump(db) == before


def test_a_failed_rehearsal_leaves_no_backup_behind(tmp_path, monkeypatch):
    """演练没过就没有改库，也不留下一个挡住下次重试的备份文件。"""
    old_library(tmp_path / "var")
    monkeypatch.setattr(migrations, "MIGRATIONS", migrations.MIGRATIONS + [Migration(migrations.latest() + 1, "broken", _bad, compat=1)])
    s = Store(tmp_path / "var", check_schema=False)
    with pytest.raises(StoreMigrationError):
        migrations.upgrade(s, backup_to=tmp_path / "b.db")
    s.close()
    assert not (tmp_path / "b.db").exists()


def test_killed_in_the_middle_leaves_the_library_usable(tmp_path):
    """迁移到一半进程被杀：没提交的一步回滚，库停在上一版，锁也放开了。"""
    db = old_library(tmp_path / "var")
    before = dump(db)
    p = subprocess.Popen([sys.executable, "-c", f"""
import os, signal
from cyberstudio.store import Store, migrations
def die(c):
    c.execute("CREATE TABLE half_done (x TEXT)")
    if c.execute("PRAGMA database_list").fetchone()[2] == {str(db.resolve())!r}:
        os.kill(os.getpid(), signal.SIGKILL)
migrations.MIGRATIONS = [migrations.MIGRATIONS[0], migrations.Migration(3, "die", die, compat=1)]
migrations.upgrade(Store({str(tmp_path / "var")!r}, check_schema=False))
"""], env=os.environ | {"PYTHONPATH": os.pathsep.join(sys.path)}, stderr=subprocess.PIPE)
    _, err = p.communicate(timeout=60)
    assert p.returncode == -signal.SIGKILL, err.decode()[-500:]
    s = Store(tmp_path / "var", check_schema=False)
    assert s.schema_version == 2 and not s.q("PRAGMA table_info(half_done)")
    s.close()
    assert dump(db) == before
    s = Store(tmp_path / "var", migrate=True)
    assert s.schema_version == migrations.latest()
    s.close()


def test_refuses_while_a_run_is_alive_here(cli_env, capsys):
    _mark_running(cli_env, os.getpid(), socket.gethostname())
    for extra in ([], ["--confirm-stopped", "r-1"]):                # 进程就在眼前跑着，说它停了也不行
        code, _, err = _run(_apply(cli_env, *extra), capsys)
        assert code == 1 and "r-1" in err and "正在执行" in err
    assert migrations.status(cli_env / "cyber.db")["version"] == 1


@pytest.mark.parametrize("pid, host, why", [(0, "here", "已经不在"), (4242, "另一台主机", "另一台主机"), (None, None, "已经不在")])
def test_refuses_while_the_state_of_a_run_is_unknown(cli_env, capsys, pid, host, why):
    """执行它的进程不在了、或者在别的主机上：它启动的作业可能还在跑。要操作者逐个确认已经停了，才迁移。"""
    _mark_running(cli_env, pid, socket.gethostname() if host == "here" else host)
    code, out, _ = _run(["--home", str(cli_env), "store", "migrate"], capsys)
    assert code == 0 and "r-1" in out and why in out, "演练时先提醒"
    for extra in ([], ["--confirm-stopped", "r-别的"]):
        code, _, err = _run(_apply(cli_env, *extra), capsys)
        assert code == 1 and "r-1" in err and why in err and "--confirm-stopped" in err
    assert migrations.status(cli_env / "cyber.db")["version"] == 1
    code, _, _ = _run(_apply(cli_env, "--confirm-stopped", "r-1"), capsys)
    assert code == 0
    s = Store(cli_env)
    assert s.run("r-1")["status"] == "running", "只是放行迁移，不替人改运行的状态"
    row = [r for r in s.access_log() if r["action"] == "store.migrate"][0]
    assert row["allowed"] and row["principal"] == "platform" and "r-1" in row["reason"], "谁确认的要留痕"
    s.close()


def test_a_run_without_an_attempt_is_unknown(cli_env, capsys):
    conn = sqlite3.connect(cli_env / "cyber.db", isolation_level=None)
    conn.execute("UPDATE runs SET status='running'")
    conn.execute("DELETE FROM attempts")
    conn.close()
    code, _, err = _run(_apply(cli_env), capsys)
    assert code == 1 and "r-1" in err


def test_submitted_runs_do_not_block(cli_env, capsys):
    """只是登记了、还没开始的运行没有作业：不挡迁移。"""
    conn = sqlite3.connect(cli_env / "cyber.db", isolation_level=None)
    conn.execute("UPDATE runs SET status='submitted'")
    conn.close()
    assert _run(_apply(cli_env), capsys)[0] == 0


def test_backup_is_taken_inside_the_window(cli_env, tmp_path, capsys):
    """备份取的是独占之后、迁移之前的样子：和迁移之间没有别人写入的空档。"""
    before, dest = dump(cli_env / "cyber.db"), tmp_path / "before.db"
    code, out, _ = _run(["--home", str(cli_env), "--as", "platform", "store", "migrate", "--apply", "--backup", str(dest)], capsys)
    assert code == 0 and str(dest) in out
    assert dump(dest) == before and stat.S_IMODE(os.stat(dest).st_mode) == 0o600 and migrations.status(dest)["version"] == 1
