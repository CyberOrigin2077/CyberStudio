"""Read the motion source pinned for each recipe. No policy execution or IK fallback."""
from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

import numpy as np

from . import env as E, gpu_job as J, gpu_remote as G


def _read(path, expected):
    data=path.read_bytes()
    if hashlib.sha256(data).hexdigest()!=expected:
        raise ValueError('参考文件与训练清单的摘要不一致')
    return np.load(io.BytesIO(data), allow_pickle=False)


def reference(key):
    root=E.package().parent
    if key=='pickup':
        _, manifest=G._package()
        doc=json.loads(manifest)
        source=J.REF
        digest=doc['assets'][str(source)]
        if doc['evaluation']['reference']!=str(source):
            raise ValueError('T2a 参考路径不一致')
        with _read(root/source,digest) as z:
            # wbsm/task.py and candle_reward/task.py use guide, not finger_ref.
            # No slider displacement in this input. Do not synthesize a press.
            q=np.column_stack((z['guide'],z['ig_pos'],z['ig_quat']))
            frames=z['frames']
            phases=z['phase'].tolist()
            hz=int(z['hz'])
            if (q.shape!=(J.EVAL['T'],88) or frames.shape!=(len(q),) or len(phases)!=len(q)
                    or hz!=J.EVAL['hz'] or not np.isfinite(frames).all() or (np.diff(frames)<0).any()
                    or not np.isfinite(q).all()):
                raise ValueError('无效的 T2a 参考时钟或姿态')
            return dict(key=key,kind='training_reference',source=str(source),sha256=digest,hz=hz,
                        qpos=q.tolist(),frames=frames.tolist(),phases=phases,slider_measured=False)
    if key=='press':
        from f501_lab import dynamic_cpu as task
        source=Path('Flow15/flow15_check.npz')
        digest=task.ARCHIVE_HASH
    elif key=='release':
        from f501_lab import return_session as task
        source=task.SOURCE
        digest=task.INPUTS[source]
    elif key=='chair':
        from f501_lab import chair_session as task
        source=task.W/'soft2400.npz'
        digest=task.SOURCES[source]
    else:
        raise ValueError('未知实验')
    with _read(root/source,digest) as z:
        if key=='chair':
            q=z['qpos']
            shape=(task.TOTAL//task.STRIDE+1,88)
            hz=1000//task.STRIDE
        else:
            q=z['q'][task.FIRST:task.FIRST+task.STEPS]
            shape=(task.STEPS,89)
            hz=round(1/task.DT)
        if q.shape!=shape or not np.isfinite(q).all():
            raise ValueError('归档控制轨迹不完整')
        return dict(key=key,kind='archived_control',source=str(source),sha256=digest,hz=hz,qpos=q.tolist())



def job_track(rid, key, episode=0):
    """Display this run's actual candidate or a verified, termination-masked rollout."""
    folder=E.run_path(rid)
    run=E.read(folder/"run.json")
    row=next((j for j in run.get("gpu",{}).get("jobs",[]) if j["id"]==key),None)
    if not row or row["status"] not in ("completed","partial"):
        raise ValueError("当前研究没有该项回执")
    path=G._file(key).with_suffix(".receipt.json")
    if E.sha(path)!=row["receipt_sha256"]:
        raise ValueError("作业回执摘要发生变化")
    doc=E.read(path)
    dest=E.home()/"exports"/key
    if row["action"] in J.TRAINERS:
        if not row.get("spec",{}).get("edits"):
            return reference("pickup")
        digest=doc["reference_sha256"]
        with _read(dest/"candidate.npz",digest) as z:
            q=np.column_stack((z["guide"],z["ig_pos"],z["ig_quat"]))
            if q.shape!=(423,88) or not np.isfinite(q).all():
                raise ValueError("候选训练轨迹无效")
            return dict(key="pickup",kind="training_reference",source=key,sha256=digest,hz=50,
                        qpos=q.tolist(),frames=z["frames"].tolist(),phases=z["phase"].tolist(),slider_measured=False)
    if row["action"] not in ("probe","recheck") or not 0<=episode<J.EVAL["episodes"]:
        raise ValueError("未找到该回合")
    stat=doc["metrics"]["trained"]
    if E.sha(dest/"eval.json")!=stat["eval_json_sha256"]:
        raise ValueError("复验结果校验失败")
    end=E.read(dest/"eval.json")["first_termination"][episode]
    if type(end) is not int or not -1<=end<422:
        raise ValueError("缺少有效的终止时刻")
    orig=reference("pickup")
    with _read(dest/"eval.npz",stat["eval_npz_sha256"]) as z:
        if not np.array_equal(z["frames"],orig["frames"][1:]):
            raise ValueError("复验与原始时钟不同")
        length=end if end>=0 else 422
        q=np.vstack((z["initial_qpos"][episode],z["qpos"][episode,:length]))
        if q.shape!=(length+1,89) or not np.isfinite(q).all():
            raise ValueError("复验轨迹无效")
    return dict(key="pickup",kind="sim_replay",source=key,episode=episode,hz=50,sha256=stat["eval_npz_sha256"],
                qpos=q.tolist(),frames=orig["frames"][:length+1],phases=orig["phases"][:length+1],
                slider_measured=True,terminated=end>=0,combined=episode in stat["combined_ids"],
                development=row["action"]=="probe")

