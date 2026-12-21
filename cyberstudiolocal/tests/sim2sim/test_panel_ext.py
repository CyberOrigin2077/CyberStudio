"""面板里的 Sim2Sim 实验室：页面、数据接口与文档都由 Sim2Sim 的 panel 声明，核心只转发。"""
from __future__ import annotations

import http.client
import json
import threading

import pytest

from cyberstudio import server as SV
from sim2sim import integrate as I
from sim2sim import provider as P
from sim2sim.bundle import BundleWriter


@pytest.fixture()
def get(env):
    srv = SV.make_server(home=env.home, port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def get(path, **headers):
        c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=30)      # 路径原样发出，不做规整
        c.request("GET", path, headers=headers)
        r = c.getresponse()
        return r.status, {k.lower(): v for k, v in r.getheaders()}, r.read()
    yield get
    srv.shutdown()
    srv.server_close()


def test_listed_with_everything_the_front_end_needs(get):
    code, _, body = get("/api/ext")
    assert code == 200 and json.loads(body) == {"ext": [{
        "name": "sim2sim", "title": "Sim2Sim 实验室", "workspace": "lab",
        "nav": {"tag": "S2S", "label": "Wuji Hand 2 · 方块翻转", "note": "公开参考手 · 冻结策略跨后端对照"},
        "page": "/ext/sim2sim/sim2sim.js", "style": "/ext/sim2sim/sim2sim.css", "docs": ["sim2sim-lab"]}]}


def test_static_files_only_the_declared_ones(get):
    for name, kind in (("sim2sim.js", "javascript"), ("sim2sim.css", "text/css")):
        code, hd, body = get(f"/ext/sim2sim/{name}")
        assert code == 200 and body == (P.WEB_DIR / name).read_bytes()
        assert kind in hd["content-type"] and hd["content-type"].endswith("charset=utf-8")
        assert hd["x-content-type-options"] == "nosniff" and hd["cache-control"] == "no-cache"
    for path in ("/ext/sim2sim/", "/ext/sim2sim", "/ext/", "/ext/sim2sim/../provider.py", "/ext/sim2sim/..%2fprovider.py", "/ext/sim2sim//etc/passwd",
                 "/ext/sim2sim/./sim2sim.js", "/ext/sim2sim/sim2sim.js/", "/ext/../sim2sim/sim2sim.js", "/ext/nope/sim2sim.js"):
        assert get(path)[0] == 404, path
    assert [get(p)[0] for p in ("/js/pages/sim2sim.js", "/css/sim2sim.css")] == [404, 404]          # 原来的位置


def test_page_imports_and_requests_match_where_things_live():
    js = (P.WEB_DIR / "sim2sim.js").read_text()
    assert "from '/js/core.js'" in js and "from '/js/charts.js'" in js and "'../" not in js
    assert "/api/sim2sim" not in js and "api.get('sim2sim" not in js and "api.get(`sim2sim" not in js


def test_data_interfaces(env, get, tmp_path):
    empty = json.loads(get("/api/ext/sim2sim")[2])
    assert empty["lab"] is None and empty["cases"] == [] and empty["imported_runs"] == [] and "error" not in empty["optimization"]

    lab = env.home / "sim2sim" / "lab"
    (lab / "pairs").mkdir(parents=True)
    (lab / "media").mkdir()
    (lab / "lab.json").write_text(json.dumps({"subject": {"robot": "r"}}))
    (lab / "pairs" / "ep003.json").write_text('{"dt": 0.02}')
    (lab / "media" / "pair_ep003.mp4").write_bytes(bytes(range(100)))
    who = env.svc("researcher")
    I.case_put(env.store, who.principal, {"case_id": "demo", "title": "演示"}, reason="创建")
    bundle = BundleWriter(tmp_path / "b", experiment="S04", title="t", question="q", config={}, lineage={}).finish()
    I.import_bundle(env.store, who.principal, bundle)
    doc = json.loads(get("/api/ext/sim2sim")[2])
    assert doc["lab"] == {"subject": {"robot": "r"}} and [r["run_id"] for r in doc["imported_runs"]] == [bundle.name]
    assert doc["cases"][0]["title"] == "演示" and doc["cases"][0]["_version"] == 1
    assert json.loads(get("/api/ext/sim2sim/pair/3")[2]) == {"dt": 0.02}

    code, hd, body = get("/api/ext/sim2sim/media/pair_ep003.mp4")
    assert (code, hd["content-type"], len(body)) == (200, "video/mp4", 100)
    code, hd, body = get("/api/ext/sim2sim/media/pair_ep003.mp4", Range="bytes=10-19")
    assert code == 206 and hd["content-range"] == "bytes 10-19/100" and body == bytes(range(10, 20))
    for path in ("pair/4", "pair/x", "pair", "pair/3/x", "media/none.mp4", "media/..%2flab.json", "media/../lab.json", "media/lab.json", "nope"):
        assert get(f"/api/ext/sim2sim/{path}")[0] == 404, path
    assert get("/api/sim2sim")[0] == 404                          # 原来的接口

    # 案例的文件损坏：少这一份，别的照常
    aid = env.store.refs("case/")[0]["artifact_id"]
    env.store.cas.path_for(env.store.artifact(aid)["sha256"]).write_text("{坏了")
    doc = json.loads(get("/api/ext/sim2sim")[2])
    assert doc["cases"] == [] and doc["lab"]


def test_read_interfaces_run_as_viewer_and_write_nothing(env, get, monkeypatch):
    seen = []
    monkeypatch.setitem(P.panel, "get", lambda svc, seg: seen.append((svc.principal.role, seg)) or {"ok": True})
    assert json.loads(get("/api/ext/sim2sim/a/b")[2]) == {"ok": True} and seen == [("viewer", ["a", "b"])]


def test_document_is_declared_by_the_extension(get):
    assert "sim2sim-lab" not in SV.DOCS
    docs = {d["name"]: d for d in json.loads(get("/api/docs")[2])["docs"]}
    assert docs["sim2sim-lab"]["file"] == "docs/SIM2SIM_LAB.md" and {"status", "pending"} <= set(docs)
    assert "Sim2Sim" in json.loads(get("/api/docs/sim2sim-lab")[2])["markdown"]
