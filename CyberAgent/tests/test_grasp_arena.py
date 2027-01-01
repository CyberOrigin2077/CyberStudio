"""Local arena HTTP, scoring and provenance. All records are isolated from actual entries."""
import io
import json
import platform
from http.client import HTTPMessage
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import _env
from cyberstudio import arena_http as http, grasp_arena as arena, server
from cyberstudio.agent_bridge import web
from cyberstudio.play.level import physics_ready


class ArenaTests(unittest.TestCase):
    origin="http://127.0.0.1:8799"
    root="/api/grasp-arena"

    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.home=Path(d.name)
        for p in (patch.object(web.paths,"home",return_value=self.home),patch.object(arena,"ROOT",self.home/"scores"),
                  patch.object(arena,"GRANTS",{}),patch.object(arena,"ACTIVE",{})):
            p.start()
            self.addCleanup(p.stop)
        self.auth={}

    def invoke(self,suffix="",payload=None,headers=None):
        h=object.__new__(server.CyberStudioHandler)
        h.command="GET" if payload is None else "POST"
        h.path=self.root+suffix
        h.client_address=("127.0.0.1",1234)
        body=json.dumps(payload).encode() if payload is not None else b""
        h.rfile,h.wfile=io.BytesIO(body),io.BytesIO()
        h.headers=HTTPMessage()
        for k,v in {"Host":"127.0.0.1:8799","Content-Type":"application/json","Content-Length":str(len(body)),
                    **self.auth,**(headers or {})}.items():
            h.headers[k]=v
        meta={}
        h.send_response=lambda code:meta.update(status=code)
        h.send_header=lambda k,v:meta.update({k:v})
        h.end_headers=lambda:None
        getattr(h,"do_"+h.command)()
        raw=h.wfile.getvalue()
        if "json" in meta.get("Content-Type",""):
            raw=json.loads(raw)
        return meta,raw

    def grant(self):
        cookie=web.new_mark()
        self.auth={"Cookie":cookie["header"].split(";")[0],web.HEADER:web.token(cookie["mark"]),"Origin":self.origin}

    def test_rate_and_object_boundaries(self):
        self.assertEqual(len(arena.GRID),20)
        self.assertEqual(len(arena.STRESS),20)
        self.assertEqual(len(arena.TRANSFER),4)
        self.assertEqual(len(set(m for _,_,m in arena.STRESS)),5)
        self.assertFalse(set(p for _,p,_ in arena.GRID)&set(p for _,p,_ in arena.PRACTICE))
        for s in ["?job=../unauthorized","/kit?extra=1","/share?object=x&id=foo&trial=0",
                  "/motion?object=ladle&id=reference&robust=2","?object=a&object=b"]:
            self.assertEqual(self.invoke(s)[0]["status"],400,s)
        self.assertEqual(self.invoke(headers={"Sec-Fetch-Site":"cross-site"})[0]["status"],403)

    @unittest.skipUnless(physics_ready()[0],"Requires simulation")
    def test_explicit_consent_required_and_no_shell_parameters(self):
        req=dict(action="codex",object="ladle",name="本机测试",parent=None,all=False,consent="code-session")
        self.assertEqual(self.invoke(payload=req)[0]["status"],403)
        self.grant()
        with patch.object(arena.threading,"Thread") as worker:
            self.assertEqual(self.invoke(payload=req)[0]["status"],409)
            for changes in (dict(prompt="new task"),dict(command="pwd"),dict(consent=True),dict(name=""),
                            dict(parent="../escape"),dict(all=1),dict(score=20)):
                self.assertEqual(self.invoke(payload=dict(req,**changes))[0]["status"],400)
            worker.assert_not_called()
        play=dict(action="play",object="ladle",source="pass",x=0,y=0,mass=1,mu=.3)
        for changes in (dict(mu=-1),dict(mass=3),dict(x=31),dict(y=float("nan")),dict(source="a"*32769)):
            self.assertEqual(self.invoke(payload=dict(play,**changes))[0]["status"],400)
        self.assertEqual(self.invoke(payload=play,headers={"Origin":"http://localhost:8791"})[0]["status"],403)
        self.assertFalse(arena.ACTIVE)

    @unittest.skipUnless(physics_ready()[0] and platform.system()=="Darwin","Requires local policy runner")
    def test_play_does_not_publish_and_program_retested(self):
        self.grant()
        source="def plan(obs):\n    return [obs['q0']]*200\n"
        request=dict(action="play",source=source,object="ladle",mu=.3,mass=1.4,x=3,y=-3)
        meta,out=self.invoke(payload=request)
        self.assertEqual(meta["status"],200)
        self.assertFalse(out["trial"]["held"])
        self.assertEqual(out["trial"]["mass"],1.4)
        self.assertFalse(list(self.home.rglob("work.json")))
        job=dict(id="a"*16,object="ladle",all=False,name="Demo")
        stop=threading.Event()
        wid=arena.evaluate(job,source,None,stop)
        d=arena.read_work("ladle",wid)
        self.assertEqual(d["kind"],"draft")
        self.assertEqual(d["score"]["held"],0)
        self.assertEqual(d["bytes"],len(source.encode()))
        self.assertEqual(len(d["robust_trials"]),20)
        bad=dict(d,score={"held":20})
        with self.assertRaises(arena.Problem):
            arena.evaluate(job,source,None,stop,bad)
        self.assertFalse(arena.matching("ladle",d["digest"]))
        self.assertEqual(arena.evaluate(job,source,None,stop,d),wid)
        self.assertEqual(arena.read_work("ladle",wid)["kind"],"entry")
        self.assertEqual(arena.motion("ladle",wid).stat().st_size,20*101*33*4)
        self.assertEqual(arena.motion("ladle",wid,True).stat().st_size,20*101*33*4)
        arena.motion("ladle",wid).write_bytes(b"partial")
        with self.assertRaises(arena.Problem):
            arena.motion("ladle",wid)

    @unittest.skipUnless(physics_ready()[0],"Requires simulation")
    def test_kit_has_all_clean_inputs_and_no_scored_starts(self):
        from cyberstudio import arena_kit
        files=arena_kit.files("ladle")
        self.assertIn("policy.py",files)
        self.assertIn("practice.py",files)
        self.assertNotIn("SCORE_STARTS_MM =",files["lab/attributes/spec.py"].decode())
        self.assertEqual(len([p for p in files if p.endswith(".zip")]),len(arena.roster()))
        self.assertNotIn("policy.py",arena_kit.files("ladle",starter=False,all_objects=False))
        self.assertNotIn("policy.json",files)
        self.assertNotIn("arena_ladle.py",files)
