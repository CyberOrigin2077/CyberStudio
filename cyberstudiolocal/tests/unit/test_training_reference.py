"""Pin the local viewer to the same inputs checked by the task engines."""
import hashlib
import json
import os
from pathlib import Path

import numpy as np
import pytest

from studio_session import training_reference as ref


def test_fails_closed_on_changed_pose_file(tmp_path, monkeypatch):
    monkeypatch.setattr(ref.E,'package',lambda:tmp_path/'Studio_F501')
    expected=hashlib.sha256(b'original').hexdigest()
    monkeypatch.setattr(ref.G,'_package',lambda:(b'',json.dumps({
        'assets':{str(ref.J.REF):expected},'evaluation':ref.J.EVAL})))
    source=tmp_path/ref.J.REF
    source.parent.mkdir(parents=True)
    source.write_bytes(b'changed')
    with pytest.raises(ValueError,match='摘要'):
        ref.reference('pickup')
    with pytest.raises(ValueError):
        ref.reference('../unsafe')


@pytest.mark.skipif(not os.environ.get('F501_TRAINING_ROOT'),reason='requires private training materials')
def test_real_poses_preserve_training_clock_and_controls(tmp_path, monkeypatch):
    root=Path(os.environ['F501_TRAINING_ROOT'])
    monkeypatch.setenv('CYBERSTUDIO_ROOM',str(tmp_path))
    monkeypatch.setattr(ref.E,'package',lambda:root/'Studio_F501')
    ref.J.build(root,tmp_path)
    d=ref.reference('pickup')
    with np.load(root/ref.J.REF,allow_pickle=False) as z:
        assert d['hz']==int(z['hz'])==50
        assert d['slider_measured'] is False
        assert len(d['qpos'])==423
        np.testing.assert_array_equal(d['qpos'],np.c_[z['guide'],z['ig_pos'],z['ig_quat']])
        np.testing.assert_array_equal(d['phases'],z['phase'])
        np.testing.assert_array_equal(d['frames'],z['frames'])
        assert len(set(d['frames']))<len(d['frames'])
    for name,path,field,timing,hz in (
        ('press','Flow15/flow15_check.npz','q',slice(5960,6260),500),
        ('release',ref.J.W/'return_chair/verified.npz','q',slice(18634,19234),500),
        ('chair',ref.J.W/'return_chair/soft2400.npz','qpos',slice(None),50)):
        row=ref.reference(name)
        assert row['kind']=='archived_control' and row['hz']==hz
        with np.load(root/path,allow_pickle=False) as z:
            np.testing.assert_array_equal(row['qpos'],z[field][timing])

