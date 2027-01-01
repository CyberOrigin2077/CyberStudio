"""Free Grasp isolated fixtures. These tests never invoke a model or use a real local leaderboard."""
import hashlib
import json
import threading
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import _env
from cyberstudio import free_grasp as g
from cyberstudio.play.level import physics_ready


class FreeGrasp(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        for k,v in [('ROOT',self.root),('WORK',{}),('ACCESS',{})]:
            patcher=patch.object(g,k,v)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_no_side_effect_from_empty_state_or_invalid_request(self):
        self.assertFalse(set(g.PRACTICE)&set(g.FINAL))
        self.assertEqual(g.state()['baseline']['trials'],140)
        self.assertIsNone(g.state()['job'])
        for path in ['../state','bad',None]:
            with self.assertRaises(g.Problem):
                g.folder(path)
        with self.assertRaises(g.Problem):
            g.motion('fg-'+'b'*16,'../secret')
        with patch.object(g,'check_engine'),self.assertRaises(g.Problem):
            g.action('mark',dict(action='start',name='test1',model='any',rounds=1,consent='one-session'))
        self.assertEqual(list(self.root.iterdir()),[])

    def test_modified_frozen_policy_is_not_used(self):
        jid='fg-'+'1'*16
        g.commit(dict(id=jid,version=g.version(),status='frozen',policy_sha256='0'*64))
        g.save(g.folder(jid)/'policy.json',{'targets':[]})
        with self.assertRaises(g.Problem):
            g.policy_file(jid)
        self.assertFalse(g.board())

    def test_score_injection_ties_and_duplicate_policy(self):
        def freeze(n,points,within):
            jid='fg-'+str(n)*16
            policy={'fixture':n}
            fp=hashlib.sha256(g.binary(policy)).hexdigest()
            item={'score':dict(held=points,clean=within)}
            job=dict(id=jid,name='tester',version=g.version(),status='submitting',policy_sha256=fp,
                     history=[],best=None,final=item)
            g.commit(job)
            g.save(g.folder(jid)/'policy.json',policy)
            return job
        stop=threading.Event()
        with patch.object(g,'validate_policy'),patch.object(g,'run_candidate') as repeat:
            a=freeze(1,4,0)
            repeat.return_value={'score':{'held':3,'clean':0}}
            with self.assertRaises(g.Problem):
                g.judge(None,a,stop,True)
            self.assertFalse(g.board())
            for b in [a,freeze(2,4,3),freeze(3,6,3)]:
                repeat.return_value=b['final']
                g.judge(None,b,stop,True)
            self.assertEqual([(r['points'],r['rank']) for r in g.board()],[(6,1),(4,2),(4,2)])
            repeat.return_value=a['final']
            with self.assertRaises(g.Problem):
                g.judge(None,a,stop,True)

    @unittest.skipUnless(physics_ready()[0],'Requires MuJoCo')
    def test_input_is_a_bounded_target_series(self):
        from cyberstudio.free_sim import Simulator,N
        sim=Simulator()
        stationary=g.policy(sim.start[None,:].repeat(N,axis=0))
        self.assertEqual(g.validate_policy(sim,stationary).shape,(200,26))
        for k,v in [('version','old'),('score',20),('object','spatula'),('targets',[]),('targets',[[0]*25]*200)]:
            with self.assertRaises(g.Problem):g.validate_policy(sim,{**stationary,k:v})
        for val in [True,float('nan'),float('inf'),.34,.351]:
            q=g.policy(sim.start[None,:].repeat(N,axis=0))
            q['targets'][0][0]=val
            with self.assertRaises(g.Problem):g.validate_policy(sim,q)
        result,motion=sim.trial(g.validate_policy(sim,stationary),.5,(3,-3))
        self.assertFalse(result['held'])
        self.assertEqual(result['stage'],'no grip after closing')
        self.assertEqual(motion.shape,(101,33))

    @unittest.skipUnless(physics_ready()[0],'Requires MuJoCo')
    def test_model_only_receives_its_own_history(self):
        from cyberstudio.free_sim import Simulator
        sim=Simulator()
        request=g.free_codex.question(sim.info(),[],1,2,g.PRACTICE)
        raw=json.loads(request.split('\n')[-1])
        self.assertEqual(raw['previous'],[])
        self.assertEqual(raw['practice_offsets_mm'],list(map(list,g.PRACTICE)))
        self.assertNotIn("score_starts",raw)
        self.assertNotIn("policy",raw['geometry'])
        self.assertEqual(len(raw["geometry"]["com_mm"]),3)

    def test_preselection_uses_exploration_only(self):
        rows=[dict(held=True,clean=False,pad_friction=.3,stage='held',peak_mm=135,hold_contact_samples=51,min_hold_mm=102),
              dict(held=False,clean=False,pad_friction=.5,stage='table contact',peak_mm=188,hold_contact_samples=51,min_hold_mm=101)]
        good=dict(trials=rows,score=g.summary(rows))
        failed=dict(trials=rows[1:],score=g.summary(rows[1:]))
        self.assertGreater(g.order(good),g.order(failed))


    def test_reimport_can_be_evaluated_without_duplicating_a_board_entry(self):
        jid='fg-'+'c'*16
        job=dict(id=jid,version=g.version(),status='frozen',policy_sha256='b'*64)
        g.commit(job)
        g.save(g.ROOT/g.version()/'board.json',[dict(id='fg-'+'a'*16,policy='b'*64,rank=1)])
        with patch.object(g,'check_engine'),patch.object(g.threading,'Thread'):
            self.assertEqual(g.action('test',dict(action='evaluate',id=jid)),jid)
            g.WORK.clear()
            g.commit(job,status='evaluated')
            with self.assertRaises(g.Problem):
                g.action('test',dict(action='submit',id=jid))
        self.assertEqual(len(g.board()),1)
