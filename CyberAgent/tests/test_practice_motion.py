"""Regression tests for replay, isolation of exploratory poses and local ranking."""
import base64
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock, skipUnless

import _env
from cyberstudio import bench_codex as broker, object_motion, object_trial
from cyberstudio.attributes import picking, spec
from cyberstudio.play.level import physics_ready


class SavedGrips(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.job = dict(id='bc-'+'a'*16, kind='object', task='ladle', status='done',
                        object_version='current', results=[dict(round=1, run='b'*16)])

    def test_review_is_bound_to_an_object_version_and_saved_run(self):
        folder = self.path
        write = object_trial._write
        write(folder/'study.json', dict(job=self.job['id'], version='other', experiments=[{'held':10}]))
        write(folder/'motion-1.json', dict(run='c'*16))
        result=object_motion.read_review(self.job,folder)
        self.assertEqual((result['experiments'],result['rounds']),([],[]))
        write(folder/'study.json',dict(job=self.job['id'],version='current',experiments=[{'held':10}]))
        result=object_motion.read_review(self.job,folder)
        self.assertEqual(result['experiments'],[{'held':10}])
        with self.assertRaises(ValueError):
            broker.selected(self.job,2)
        with self.assertRaises(ValueError):
            broker.selected(self.job,'bowl')
        self.assertEqual(len(self.job['results']),1)

    def test_current_board_preserves_ties_and_does_not_count_rotation_as_a_tiebreak(self):
        with mock.patch.object(object_trial,'_folder',return_value=self.path), mock.patch.object(object_trial,'_read') as read:
            for k,(held,clean) in enumerate([(3,1),(3,3),(4,0)]):
                read.return_value=dict(attribute=spec.ATTRIBUTES[k]['id'],depth_mm=25,squeeze_mm=12,
                    run=str(k),created_utc='2026-12-30',score=dict(held=held,clean=clean))
                object_trial._enter('ladle',dict(action='enter',object='ladle',run=str(k)))
            self.assertEqual([(v['held'],v['rank']) for v in object_trial._board('ladle')],[(4,1),(3,2),(3,2)])

    @skipUnless(physics_ready()[0], 'Needs MuJoCo')
    def test_recording_keeps_the_original_twenty_measurements(self):
        import numpy as np
        from cyberstudio.attributes import matrix
        attr=next(a for a in spec.ATTRIBUTES if a['id']=='pinch5.top.wide.centre')
        scene,grip=picking.plan_for('ladle',attr,(35,20))
        original=matrix._trials(scene,grip,spec.SCORE_STARTS_MM)
        track={}
        observed=object_motion.recorded_trials(scene,grip,track)
        self.assertEqual(observed,original)
        self.assertEqual(len(observed),20)
        poses=np.frombuffer(base64.b64decode(track['frames']),'<f4').reshape(20,101,33)
        self.assertTrue(np.isfinite(poses).all())
        self.assertEqual(len(track['peak_mm']),20)
        for i,trial in enumerate(original):
            self.assertAlmostEqual(float(poses[i,-1,28]-poses[i,0,28])*1000,trial['rise_mm'],delta=.051)
