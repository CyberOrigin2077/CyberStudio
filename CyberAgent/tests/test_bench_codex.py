"""Local broker contracts. No real model, Docker or browser is needed for these tests."""
import hashlib
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import _env
from cyberstudio import bench_codex as b, bench_decisions as d, experiment_records as records
from cyberstudio import hand_runner, handboard


class BrokerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.patch(b, 'ROOT', self.root / 'bench-codex')
        self.patch(b, 'RUNNING', {})
        self.patch(b, 'PROBES', {})
        self.patch(records, 'refresh', mock.Mock())
        self.jid = 'bc-' + 'a' * 16
        b.folder(self.jid).mkdir(parents=True)
        self.seed = dict(attribute='tripod.top.narrow.centre',depth_mm=25,squeeze_mm=12)
        self.payload = dict(action='start', task='bottle-cap', kind='object', rounds=2, model='model',
                            name='Player', consent='one-session', seed=self.seed)

    def patch(self, mod, name, value):
        obj = mock.patch.object(mod, name, value)
        obj.start()
        self.addCleanup(obj.stop)
        return value

    def test_explicit_budget_consent_and_probe(self):
        self.patch(b, 'ready', mock.Mock())
        thread = self.patch(b.threading, 'Thread', mock.Mock())
        for change in [dict(consent=False),dict(rounds=True),dict(rounds=4),dict(rounds=0),
                       dict(source='import os'),dict(name='../entry'),dict(task='not-a-task'),
                       dict(seed=dict(self.seed,depth_mm=13)),dict(seed=dict(self.seed,extra=9)),{}]:
            with self.assertRaises(ValueError):
                b.start('browser',dict(self.payload, **change))
        thread.assert_not_called()
        b.PROBES['browser','object','bottle-cap']=('model','acct')
        job=b.start('browser',self.payload)
        self.assertEqual(job['status'],'connecting')
        self.assertEqual(job['results'],[])
        self.assertFalse(b.PROBES)
        self.assertEqual(b.stop(job['id'])['status'], 'stopping')
        self.assertTrue(b.RUNNING[job['id']].is_set())

    def test_round_feedback_and_manual_object_entry(self):
        session = mock.Mock()
        session.version = "fixture"
        session.open.return_value=dict(account=dict(id='owner'),model='model')
        second=dict(self.seed,depth_mm=15)
        session.decide.side_effect=[(self.seed,dict(seconds=1)),(second,dict(seconds=1))]
        self.patch(d,'Session',lambda *args:session)
        context = dict(allowed_pairs_per_grasp_mm={self.seed['attribute']:[[25,12],[15,12]]})
        self.patch(d,'object_context',lambda *args:context)
        def test_one(job, p):
            return dict(p, held=4,clean=2, outcomes={'lost while lifting':16},
                        by_friction=[0,1,1,2],run=str(job['round']))
        self.patch(b,'measure_object',test_one)
        judge=self.patch(b.object_trial,'handle',mock.Mock())
        self.patch(b,'ready',mock.Mock())
        b.solve(dict(self.payload,id=self.jid,results=[],submission=None,status='connecting'),
                'owner',threading.Event())
        self.assertEqual(b.read(self.jid)['status'],'done')
        self.assertIn('lost while lifting',session.decide.call_args_list[1].args[0])
        judge.assert_not_called()
        judge.return_value=dict(entry=dict(run='2',rank=3,held=4),added=True)
        result=b.submit(self.jid,2)
        self.assertEqual(result['submission']['rank'],3)
        self.assertEqual(judge.call_args.args[1]['run'],'2')
        with self.assertRaises(ValueError):
            b.submit(self.jid,1)
        judge.assert_called_once()

    def test_changed_account_never_makes_a_turn(self):
        session=mock.Mock()
        session.open.return_value=dict(account=dict(id='different'),model='model')
        self.patch(d,'Session',lambda *args:session)
        b.solve(dict(self.payload,id=self.jid,status='connecting'), 'owner',threading.Event())
        session.decide.assert_not_called()
        self.assertEqual(b.read(self.jid)['status'],'error')

    def test_only_frozen_policy_enters_60_layouts(self):
        root=self.root/'evaluation'
        (root/'cases').mkdir(parents=True)
        (root/'cases/catalog.json').write_text(json.dumps([
            dict(task_id='A2',cases=[dict(episode_id=f'A2_{i:03d}') for i in range(60)])]))
        cfg=dict(evaluation=str(root),store=str(self.root/'runs'),image='test',revision=handboard.VERSION)
        self.patch(handboard,'config',lambda:cfg)
        self.patch(b,'ready',mock.Mock())
        launch=self.patch(hand_runner,'detach',mock.Mock())
        source,digest=d.policy({'source':'def act(obs):\n    return [[0.0]*74]'},[])
        path=b.folder(self.jid)/'policy_1.py'
        path.write_bytes(source)
        job=dict(id=self.jid,status='done',submission=None,kind='hand',task='A2',
                 name='Player',model='fixture',image=cfg['image'],revision=handboard.VERSION,
                 results=[dict(round=1,policy_sha256=digest)])
        b.update(job)
        with self.assertRaises(ValueError):
            b.submit(self.jid,2)
        path.write_bytes(b'changed')
        with self.assertRaises(ValueError):
            b.submit(self.jid,1)
        launch.assert_not_called()
        path.write_bytes(source)
        entry=b.submit(self.jid,1)
        self.assertEqual(entry['submission']['status'],'running')
        _,run,state,cases=launch.call_args.args
        self.assertEqual(len(cases),60)
        self.assertFalse(state['practice'])
        self.assertEqual(hashlib.sha256((run/'policy.py').read_bytes()).hexdigest(),digest)
        self.assertEqual(state['codex_job'],self.jid)
        with self.assertRaises(ValueError):
            b.submit(self.jid,1)
        launch.assert_called_once()

    def test_invalid_kind_task_round_and_path(self):
        for value in ('../job','',None,'bc-'+'a'*17,42):
            with self.assertRaises(ValueError):
                b.folder(value)
        with self.assertRaises(ValueError):
            b.scope('object','A2')
        with self.assertRaises(ValueError):
            b.selected(dict(results=[]),True)
        with self.assertRaises(ValueError):
            d.policy(dict(command='x'),[])

    def test_invalid_and_repeated_decisions_are_rejected(self):
        with self.assertRaises(ValueError):
            d.grasp(self.seed, {'allowed_pairs_per_grasp_mm':{}},[])
        with self.assertRaises(ValueError):
            d.grasp(self.seed, {'allowed_pairs_per_grasp_mm':{self.seed['attribute']:[[25,12]]}},[self.seed])
        with self.assertRaises(ValueError):
            d.policy({'source':'def no_action(o): return []'},[])
        decision={'source':'def act(observation): return [[0.0]*74]'}
        _,digest=d.policy(decision,[])
        with self.assertRaises(ValueError):
            d.policy(decision,[dict(policy_sha256=digest)])
