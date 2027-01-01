"""The export holds one recorded simulation. Programs and display names are plain data."""
import base64
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import _env
from cyberstudio import arena_share as share
from cyberstudio import grasp_arena as arena
from cyberstudio.play.level import physics_ready


class Scripts(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.parts = {}
        self.current = None
        self.tags = []
        self.feed(page.decode())
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.tags.append((tag, attrs))
        if tag == "script":
            self.current = attrs.get("id", "main")
            self.parts[self.current] = ""

    def handle_data(self, data):
        if self.current:
            self.parts[self.current] += data

    def handle_endtag(self, tag):
        if tag == "script":
            self.current = None


@unittest.skipUnless(physics_ready()[0], "Requires the library catalog")
class StandaloneReplay(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "motion.bin"
        self.file.write_bytes(b"".join(bytes([i]) * share.CLIP for i in range(1,21)))
        self.payload = '</script><img src=x onerror="alert(1)"><script>😺'
        self.row = dict(id="reference", object="ladle", base=[0,0,.315,1,0,0,0], axis=[1,0,0],
                        name=self.payload, source=self.payload, kind="reference", score=dict(held=20,trials=20),
                        robust=dict(held=12,trials=20), coverage=dict(rows=["unneeded data"],cleared=1,objects=24),
                        trials=[dict(held=True, mass=1)]*20, robust_trials=[dict(held=False,mass=1.6)]*20,
                        obs={"irrelevant": "do not export"}, job_id="keep this private")

    def test_untrusted_text_is_never_markup_or_a_module(self):
        with patch.object(arena, "motion", return_value=self.file) as clip:
            page = share.build(self.row, 20, True, "en")
        self.assertNotIn(self.payload.encode(),page)
        self.assertNotIn(b"/Volumes/",page)
        self.assertIn(b'<html lang="en">',page)
        clip.assert_called_once_with("ladle","reference",True)
        html = Scripts(page)
        self.assertEqual(set(html.parts),{"modules","files","record","main"})
        self.assertFalse(any("src" in attrs or "onerror" in attrs for _, attrs in html.tags))
        rec = json.loads(base64.b64decode(html.parts["record"]))
        self.assertEqual((rec["name"],rec["source"]),(self.payload,self.payload))
        self.assertEqual(set(rec["coverage"]), {"cleared","objects"})
        self.assertNotIn("job_id",rec)
        self.assertNotIn("obs",rec)
        self.assertEqual(base64.b64decode(rec["clip"]),bytes([20])*share.CLIP)
        self.assertEqual(rec["test"]["mass"],1.6)
        self.assertIn("Wuji",rec["notices"])
        self.assertIn("three.js authors",rec["notices"])
        meta = next(attrs["content"] for tag,attrs in html.tags
                    if tag=="meta" and attrs.get("http-equiv")=="Content-Security-Policy")
        script_hash = base64.b64encode(hashlib.sha256(html.parts["main"].encode()).digest()).decode()
        self.assertIn(f"'sha256-{script_hash}'",meta)
        self.assertIn("default-src 'none'",meta)
        self.assertNotIn("unsafe-eval",meta)
        modules = json.loads(html.parts["modules"])
        self.assertNotIn(b"fetch(asset(",base64.b64decode(modules["grasp-replay.js"]))
        self.assertEqual(modules,share._modules())

    def test_only_needed_link_buffers_and_current_model(self):
        with patch.object(arena,"motion",return_value=self.file):
            page = share.build(self.row)
        html = Scripts(page)
        doc = json.loads(base64.b64decode(html.parts["record"]))
        self.assertEqual(base64.b64decode(doc["clip"]),bytes([1])*share.CLIP)
        self.assertFalse(doc["stress"])
        files = {name:base64.b64decode(data) for name,data in json.loads(html.parts["files"]).items()}
        self.assertEqual([k for k in files if k.endswith(".glb")],["physics/live/entries/models/ladle.glb"])
        robot = json.loads(files["scribe/scribe-twin.json"])["robot"]
        self.assertNotIn("runs", robot)
        original = json.loads((share.ASSETS/"scribe/scribe-twin.json").read_bytes())["robot"]
        buf = (share.ASSETS/"scribe/scribe-twin.bin").read_bytes()
        packed = files["scribe/scribe-twin.bin"]
        self.assertLess(len(packed),len(buf))
        for src, dest in zip(original["meshes"],robot["meshes"]):
            for name,n in (("positions",6),("normals",3),("indices",6)):
                a,b=src[name]["offset"],dest[name]["offset"]
                size=src[name]["shape"][0]*n
                self.assertEqual(b%2,0)
                self.assertEqual(packed[b:b+size],buf[a:a+size])

    def test_bad_inputs_never_read_clips(self):
        with patch.object(arena,"motion") as clip:
            for args in ({"trial":0},{"trial":21},{"trial":True},{"trial":1.2},
                         {"robust":"false"},{"lang":'en"><script>'}):
                with self.assertRaises(arena.Problem):
                    share.build(self.row,**args)
            clip.assert_not_called()

    def test_transfer_uses_target_frame_and_grades_not_the_parent_object(self):
        self.file.write_bytes(b"".join(bytes([i])*share.CLIP for i in range(1,5)))
        trials = [dict(held=i!=2, stage="lost while lifting" if i==2 else "held",
                       peak_mm=110+i, mass=1., start_mm=[1,i], pad_friction=.3) for i in range(1,5)]
        for slug,index in (("bottle-cap",2),("ladle",1),("pump-sprayer",4)):
            with self.subTest(slug=slug,index=index):
                data = dict(object=slug,axis=[0,1,0],base=[0,0,.5,1,0,0,0],trials=trials)
                with patch.object(arena,"coverage_result",return_value=data) as result, \
                     patch.object(arena,"coverage_motion",return_value=self.file) as motion, \
                     patch.object(arena,"motion") as normal:
                    html = Scripts(share.build(self.row,trial=index,target=slug))
                result.assert_called_once_with(self.row,slug)
                motion.assert_called_once_with(self.row,slug)
                normal.assert_not_called()
                rec = json.loads(base64.b64decode(html.parts["record"]))
                self.assertEqual(rec["test"],trials[index-1])
                self.assertEqual(rec["transfer"],dict(held=3,trials=4))
                self.assertNotIn("score",rec)
                self.assertNotIn("robust",rec)
                self.assertEqual(rec["source"],self.row["source"])
                self.assertEqual(rec["obj"]["slug"],slug)
                self.assertEqual((rec["axis"],rec["base"]),(data["axis"],data["base"]))
                self.assertEqual(base64.b64decode(rec["clip"]),bytes([index])*share.CLIP)
                asset = arena.roster()[slug]
                files = json.loads(html.parts["files"])
                self.assertEqual([name for name in files if name.endswith(".glb")],
                                 ["physics/live/{category}/models/{asset_id}.glb".format(**asset)])
                self.assertIn("Codex · 四指托握",html.parts["main"])
                self.assertIn("Codex · Four-finger grip",html.parts["main"])

    def test_invalid_transfer_never_falls_back_to_parent(self):
        with patch.object(arena,"coverage_result",return_value={}) as result, \
             patch.object(arena,"coverage_motion") as motion, \
             patch.object(arena,"motion") as normal:
            for args in (dict(trial=5),dict(trial=0),dict(robust=True)):
                with self.assertRaises(arena.Problem):
                    share.build(self.row,target="ladle",**args)
            result.assert_not_called()
            for incomplete in (dict(object="bottle-cap",trials=[]),dict(object="ladle",trials=self.row["trials"][:4])):
                result.return_value=incomplete
                with self.assertRaises(arena.Problem):
                    share.build(self.row,target="bottle-cap")
            normal.assert_not_called()
            motion.assert_not_called()
