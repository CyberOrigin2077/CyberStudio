"""执行环境登记从 v1 到 v2 的迁移：密钥的值去掉，文件权限收紧，旧的启动脚本换成占位；以及旧程序在迁移之后的实际读写。

后一半用仓库历史里真正的旧程序跑（取法同 test_asset_migration.py）。密钥都是虚构的。"""
from __future__ import annotations

import json
import os
import sqlite3
import stat
import sys
from pathlib import Path

import pytest

from cyberstudio import cli
from cyberstudio.ops import jobenv
from cyberstudio.service import Cyber
from cyberstudio.store import Store, migrations
from tests.unit.test_asset_migration import BEFORE_M1, Program, _program
from tests.unit.test_job_env import files_with
from tests.unit.test_store_migrations import _other_process, dump, old_library

STEP = "runtime_env_v2"
BATCH_2 = "717fffe"           # M1 第二批：登记还是 v1
SERVICE, PLATFORM, INNOCENT, EARLIER = "v1-service-token-4444", "v1-platform-token-4444", "sk-v1-innocent-4444", "v1-earlier-token-4444"
VALUES = (SERVICE, PLATFORM, INNOCENT, EARLIER)
DOC = {"python": sys.executable, "pythonpath": ["/a"], "host": "gpu", "workdir": "/w", "sync": [{"src": "/s", "dst": "d"}], "poll_s": 2.0,
       "note": "说明", "set_by": "platform", "set_at": "2026-12-01", "env": {
           "JOB_GREETING": "好", "CUDA_VISIBLE_DEVICES": "auto", "X_SERVICE_TOKEN": SERVICE, "X_INNOCENT": INNOCENT,
           "CYBER_TOKEN": PLATFORM, "CYBER_GPU": "3", "SSH_AUTH_SOCK": "/agent"}}
SCRIPT = f"""export CYBER_ADAPTER='1'
export CYBER_RUN_ID=run-1
export CYBER_TOKEN={PLATFORM}
export JOB_GREETING='第一行
export X_FAKE_TOKEN=这一行是值的一部分
还是值'
export X_INNOCENT={INNOCENT}
export X_PRIVATE_KEY='-----BEGIN KEY-----
{EARLIER}
it'"'"'s'
export X_SERVICE_TOKEN='{SERVICE} 带空格'
cd /w/jobs/run-1/n-a1
exec python -m x --input /w/jobs/run-1/n-a1/input.json
"""


def mode(p: Path) -> int:
    return stat.S_IMODE(p.stat().st_mode)


@pytest.fixture()
def old(tmp_path):
    """第 1 版的实验库：权限是旧的默认值；登记里有密钥，其中一把改过一次；有一份写着密钥的启动脚本。"""
    home = tmp_path / "var"
    db = old_library(home)
    conn = sqlite3.connect(db, isolation_level=None)
    conn.execute("PRAGMA secure_delete=OFF")                  # 换下来的旧值留在空闲页里
    for doc in ({"python": "/old", "env": {"X_SERVICE_TOKEN": EARLIER * 20000}}, DOC):       # 大到迁移新建的表占不满腾出来的页
        conn.execute("INSERT OR REPLACE INTO meta VALUES('runtime_env:gpu', ?)", (json.dumps(doc, ensure_ascii=False),))
    conn.execute("INSERT INTO meta VALUES('runtime_env:plain', ?)", (json.dumps({"python": "/x", "pythonpath": [], "note": ""}),))
    conn.close()
    work = home / "runs/run-1/work/n-a1"
    work.mkdir(parents=True)
    (work / "command.sh").write_text(SCRIPT)
    (work / "remote.json").write_text(json.dumps({"host": "gpu", "job": "/w/jobs/run-1/n-a1"}))
    clean = home / "runs/run-2/work/n-a1"
    clean.mkdir(parents=True)
    (clean / "command.sh").write_text("export A=1\ncd /x\nexec y\n")
    home.chmod(0o755)
    db.chmod(0o644)
    return home


def upgraded(home, **kw):
    s = Store(home, check_schema=False)
    try:
        return migrations.upgrade(s, **kw)
    finally:
        s.close()


def registration(home, name) -> dict:
    s = Store(home)
    try:
        return json.loads(s.meta(f"runtime_env:{name}"))
    finally:
        s.close()


# ---------------------------------------------------------------------- 登记
def test_registrations_become_references(old):
    assert EARLIER.encode() in (old / "cyber.db").read_bytes(), "旧值确实留在空闲页里，后面的检查才有意义"
    before = dump(old / "cyber.db")
    rep = upgraded(old)
    assert STEP in {m.name for m in migrations.MIGRATIONS if m.number in rep["applied"]} and rep["problems"] == []
    got = registration(old, "gpu")
    assert got["env"] == {"JOB_GREETING": "好", "CUDA_VISIBLE_DEVICES": "auto"}
    assert got["secret_env"] == {"X_INNOCENT": "env:X_INNOCENT", "X_SERVICE_TOKEN": "env:X_SERVICE_TOKEN"}
    assert sorted(got["needs_secret"]) == ["X_INNOCENT", "X_SERVICE_TOKEN"]
    assert got["pass_env"] == ["LD_LIBRARY_PATH"], "登记了主机的：以前拿得到主机的整个登录环境"
    assert {k: got[k] for k in DOC if k != "env"} == {k: DOC[k] for k in DOC if k != "env"}, "别的字段不动"
    plain = registration(old, "plain")
    assert plain["schema_version"] == jobenv.SCHEMA and (plain["env"], plain["pass_env"], plain["secret_env"]) == ({}, [], {})
    assert "needs_secret" not in plain
    # 值不在库里了，连以前改掉的也不在；别的数据一行不差
    assert files_with(old, *VALUES) == []
    after = dump(old / "cyber.db")
    assert {k: v for k, v in after.items() if k in before and k != "meta"} == {k: v for k, v in before.items() if k != "meta"}
    assert {k for k, _ in after["meta"]} >= {k for k, _ in before["meta"]}


def test_migrated_registrations_say_what_is_missing(old, monkeypatch, tmp_path):
    """迁移之后：没有授权就不给，doctor 说清楚要做什么；授权并设好变量，就又能用了。"""
    upgraded(old)
    s = Store(old)
    (rt,) = [e for e in jobenv.runtime_envs(s) if e["name"] == "gpu"]
    said = jobenv.problems(s, rt)
    assert len(said) == 2 and all("迁移时从登记里去掉了值" in x and "cyber --as platform secret grant" in x for x in said)
    for var in ("X_INNOCENT", "X_SERVICE_TOKEN"):
        jobenv.grant(s, "gpu", var, "platform")
    assert all("没有设置" in x for x in jobenv.problems(s, rt))
    for var in ("X_INNOCENT", "X_SERVICE_TOKEN"):
        monkeypatch.setenv(var, "a-new-value-5555")
    assert jobenv.problems(s, rt) == []
    s.close()


def test_the_step_is_repeatable_on_its_own_output():
    doc = jobenv.upgrade(DOC)
    assert jobenv.upgrade(doc) == doc and jobenv.clean(doc) == doc, "迁移过的登记，再迁、再读都不变"


def test_a_registration_that_cannot_be_read_stops_the_step(old):
    conn = sqlite3.connect(old / "cyber.db", isolation_level=None)
    conn.execute("INSERT INTO meta VALUES('runtime_env:broken', '不是 JSON')")
    conn.close()
    before = dump(old / "cyber.db")
    with pytest.raises(migrations.StoreMigrationError, match=STEP):
        upgraded(old)
    assert dump(old / "cyber.db") == before and mode(old) == 0o755


# ---------------------------------------------------------------------- 文件
def test_files_become_private(old):
    rep = upgraded(old)
    s = Store(old)
    s.meta("x", "1")
    assert {p.name: mode(p) for p in (old, *old.glob("cyber.db*"))} == {
        "var": 0o700, "cyber.db": 0o600, "cyber.db-wal": 0o600, "cyber.db-shm": 0o600}
    s.close()
    assert [x for x in rep["files"] if "权限" in x] == ["var 的权限 755 → 700", "cyber.db 的权限 644 → 600"]


def test_old_launch_scripts_lose_their_secrets(old):
    rep = upgraded(old)
    script = old / "runs/run-1/work/n-a1/command.sh"
    assert script.read_text() == f"""export CYBER_ADAPTER='1'
export CYBER_RUN_ID=run-1
export CYBER_TOKEN='***'
export JOB_GREETING='第一行
export X_FAKE_TOKEN=这一行是值的一部分
还是值'
export X_INNOCENT='***'
export X_PRIVATE_KEY='***'
export X_SERVICE_TOKEN='***'
cd /w/jobs/run-1/n-a1
exec python -m x --input /w/jobs/run-1/n-a1/input.json
"""
    said = "\n".join(rep["files"])
    assert "CYBER_TOKEN、X_INNOCENT、X_PRIVATE_KEY、X_SERVICE_TOKEN 换成占位" in said
    assert "主机上的那一份没有动：gpu:/w/jobs/run-1/n-a1/command.sh" in said, "远程主机上的只列出来"
    assert "run-2" not in said and not any(v in said for v in VALUES)
    text = script.read_text()
    assert jobenv.scrub_script(text) == (text, []), "再来一次什么也不改"


def test_rehearsal_only_reports(old):
    before = {p: (p.read_bytes(), mode(p)) for p in old.rglob("*") if p.is_file()}
    rep = migrations.rehearse(old / "cyber.db")
    assert "var 的权限 755 → 700" in rep["files"] and any("command.sh 里的" in x for x in rep["files"])
    assert {p: (p.read_bytes(), mode(p)) for p in before} == before and mode(old) == 0o755


def test_files_are_touched_inside_the_window_after_the_commit(old, monkeypatch):
    """改文件的时候：库已经迁好、提交了，别的进程仍然进不来。"""
    seen = {}
    real = migrations._private_files

    def spy(home, conn):
        if conn is not None:
            seen["版本"], seen["事务"] = migrations.read_version(conn), conn.in_transaction
            p = _other_process(home / "cyber.db", "try:\n c.execute('SELECT 1 FROM runs').fetchall(); print('ok')\nexcept sqlite3.OperationalError as e: print(e)")
            seen["别的进程"] = p.communicate(timeout=20)[0].strip()
        return real(home, conn)
    monkeypatch.setattr(migrations, "MIGRATIONS", [m if m.name != STEP else migrations.Migration(m.number, m.name, m.apply, m.compat, spy)
                                                   for m in migrations.MIGRATIONS])
    upgraded(old)
    assert seen == {"版本": migrations.latest(), "事务": False, "别的进程": "database is locked"}


def test_plain_migration_leaves_the_files_for_later(old, capsys):
    """只有 upgrade() 收尾。别的办法迁的、或者收尾之前被打断的，记着没做完，再执行一次就补上。"""
    s = Store(old, migrate=True)
    s.close()
    assert mode(old) == 0o755 and SERVICE in (old / "runs/run-1/work/n-a1/command.sh").read_text()
    db = old / "cyber.db"
    assert migrations.status(db)["pending"] == [] and migrations.status(db)["unfinished"] == [STEP]
    cli.main(["--home", str(old), "store", "status"])
    assert "收尾没有做完" in capsys.readouterr().out
    cli.main(["--home", str(old), "store", "migrate"])
    out = capsys.readouterr().out
    assert "演练" in out and "var 的权限 755 → 700" in out and mode(old) == 0o755
    rep = upgraded(old)
    assert rep["applied"] == [] and mode(old) == 0o700 and files_with(old, *VALUES) == []
    assert migrations.status(db)["unfinished"] == []
    cli.main(["--home", str(old), "store", "migrate"])
    assert "不需要迁移" in capsys.readouterr().out


def test_an_interrupted_finish_is_reported_and_resumed(old, monkeypatch):
    real = list(migrations.MIGRATIONS)

    def boom(home, conn):
        if conn is not None:
            raise OSError("磁盘满了")
        return []
    monkeypatch.setattr(migrations, "MIGRATIONS", [m if m.name != STEP else migrations.Migration(m.number, m.name, m.apply, m.compat, boom)
                                                   for m in real])
    with pytest.raises(migrations.StoreMigrationError, match="收尾没有做完.*磁盘满了.*接着做"):
        upgraded(old)
    assert migrations.status(old / "cyber.db")["version"] == migrations.latest()
    monkeypatch.setattr(migrations, "MIGRATIONS", real)
    Store(old).close()                                        # 收尾没做完，照样打得开
    assert upgraded(old)["files"] and mode(old) == 0o700


def test_new_libraries_have_nothing_left_over(tmp_path):
    Store(tmp_path / "var").close()
    assert migrations.status(tmp_path / "var/cyber.db")["unfinished"] == []
    assert upgraded(tmp_path / "var")["files"] == []


# ---------------------------------------------------------------------- 真正的旧程序
PROBE = """
import json, os, pathlib, sys
spec = json.loads(pathlib.Path(sys.argv[sys.argv.index("--input") + 1]).read_text())
out = pathlib.Path(spec["output_dir"])
(out / "seen.json").write_text(json.dumps({n: n if n != "JOB_GREETING" else v for n, v in os.environ.items()}))
(out / "outputs.json").write_text(json.dumps({"evidence_kind": "sim", "outputs": {"seen": {"path": "seen.json"}}}))
"""
RUN = """
def job(op):
    r = svc().run({'nodes': [{'id': 'n', 'op': op}]})['result']
    assert r['status'] == 'succeeded', r
    return svc().store.read_json(r['outputs']['n.seen']), r['run_id']
def script(rid): return (svc().store.run_dir(rid) / 'work/n-a1/command.sh').read_text()
"""


@pytest.fixture(scope="module")
def history(tmp_path_factory):
    """M1 之前的程序建的库：登记了两个带密钥的执行环境（本机前台、本机后台），各跑过一次；然后用新程序升级。"""
    root = tmp_path_factory.mktemp("old-runtime")
    prog = Program(_program(BEFORE_M1, root / "before-m1"), root / "var", root / "vault")
    probe = root / "probe.py"
    probe.write_text(PROBE)
    env = {"JOB_GREETING": "好", "X_SERVICE_TOKEN": SERVICE, "CYBER_TOKEN": PLATFORM}
    man = {"schema_version": "AlgorithmManifest.v1", "version": "0.1.0", "owner": "t", "entrypoint": f"cmd:python {probe}",
           "outputs": {"seen": "Seen"}, "code_paths": [str(probe)], "deterministic": False}
    hosted = dict(host="localhost", workdir=str(root / "host"), poll_s=0.1)
    setup = f"""
plat = svc('platform')
for name, over in (('front', {{}}), ('back', {hosted!r})):
    plat.set_runtime_env(name, {sys.executable!r}, env={env!r}, **over)
"""
    before = prog.run(f"""
from cyberstudio.seed import ensure_tokens
ensure_tokens()
svc('platform').init(seed=7)
for name in ('front', 'back'):
    assert svc('platform').register({man!r} | {{'algorithm_id': 'ext.old.' + name, 'runtime': {{'env': name}}}})['ok']
{setup}{RUN}
out['front'], _ = job('ext.old.front')
out['back'], rid = job('ext.old.back')
out['script'] = script(rid)
""")
    assert before["front"]["X_SERVICE_TOKEN"] and before["back"]["X_SERVICE_TOKEN"] and "CYBER_TOKEN" in before["back"], "升级之前：密钥到了作业手里"
    assert SERVICE in before["script"] and files_with(prog.home, SERVICE, PLATFORM), "也写在库里、启动脚本里"
    rep = upgraded(prog.home)
    assert rep["from"] == 1 and rep["problems"] == []
    return {"prog": prog, "setup": setup, "files": rep["files"]}


def test_nothing_is_left_after_upgrading_a_real_old_library(history):
    assert files_with(history["prog"].home, SERVICE, PLATFORM) == []
    assert any("CYBER_TOKEN、X_SERVICE_TOKEN 换成占位" in x for x in history["files"])
    assert any("主机上的那一份没有动：localhost:" in x for x in history["files"])


def test_old_program_still_reads_and_runs_but_without_the_secrets(history, monkeypatch):
    """M1 之前的程序：列得出登记，两种作业都照常起；密钥不再从登记里来，作业里就没有了。
    它起的本机作业仍继承终端里的全部变量（旧程序自己的毛病，迁移管不到），所以终端里设了就还在。"""
    monkeypatch.delenv("X_SERVICE_TOKEN", raising=False)
    got = history["prog"].run(f"""{RUN}
out['list'] = {{e['name']: e for e in svc().runtime_envs()}}
out['front'], _ = job('ext.old.front')
out['back'], rid = job('ext.old.back')
out['script'] = script(rid)
out['capabilities'] = len(svc().capabilities())
""")
    assert set(got["list"]) == {"front", "back"} and got["list"]["back"]["env"] == {"JOB_GREETING": "好"} and got["capabilities"]
    assert got["list"]["front"]["secret_env"] == {"X_SERVICE_TOKEN": "env:X_SERVICE_TOKEN"}, "多出来的字段它原样列出，不理会"
    for where in ("front", "back"):
        assert got[where]["JOB_GREETING"] == "好" and "X_SERVICE_TOKEN" not in got[where] and "CYBER_TOKEN" not in got[where]
    assert "X_SERVICE_TOKEN" not in got["script"]
    monkeypatch.setenv("X_SERVICE_TOKEN", "from-the-terminal-6666")
    got = history["prog"].run(f"{RUN}\nout['front'], _ = job('ext.old.front')\nout['back'], _ = job('ext.old.back')")
    assert "X_SERVICE_TOKEN" in got["front"] and "X_SERVICE_TOKEN" in got["back"]


def test_the_old_program_can_write_a_secret_back(history, monkeypatch):
    """旧程序登记执行环境，会把密钥的值又写回库里（它不检查版本，拦不住）。新程序读到这种登记：不下发、不显示，提示重新登记；
    用新程序重新登记一次，值就没了。"""
    prog = history["prog"]
    prog.run(history["setup"])
    assert files_with(prog.home, SERVICE), "拦不住：旧程序确实写了回去"
    monkeypatch.setenv("CYBER_VAULT", str(prog.vault))
    plat = Cyber(home=prog.home, role="platform")
    try:
        rows = {e["name"]: e for e in plat.runtime_envs()}
        assert rows["front"]["env"] == {"JOB_GREETING": "好"} and rows["front"]["dropped"] == ["CYBER_TOKEN", "X_SERVICE_TOKEN"]
        assert any("重新登记" in x for x in jobenv.problems(plat.store, rows["front"]))
        for name, over in (("front", {}), ("back", {"host": "localhost", "workdir": rows["back"]["workdir"]})):
            plat.set_runtime_env(name, sys.executable, env={"JOB_GREETING": "好"}, **over)
        plat.store.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        assert not any(SERVICE in r["value"] for r in plat.store.q("SELECT value FROM meta"))
    finally:
        plat.close()


def test_second_batch_program_refuses_the_migrated_library(history, tmp_path):
    """M1 第二批的程序不认得引用，登记又会把值写回去：不论读写都打不开，提示清楚。"""
    prog = Program(_program(BATCH_2, tmp_path / "batch-2"), history["prog"].home, history["prog"].vault)
    for argv in (["runs"], ["runtime", "list"], ["--as", "platform", "runtime", "set", "x", "--python", sys.executable]):
        p = prog.cli(*argv)
        assert p.returncode == 1 and "只认到第 3 版" in p.stderr and "Traceback" not in p.stderr, (argv, p.stderr[-500:])
