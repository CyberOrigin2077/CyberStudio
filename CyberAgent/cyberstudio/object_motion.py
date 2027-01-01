"""Local playback of Wuji practice trials. Stored tracks never participate in ranking."""
import base64
import json
from pathlib import Path

from .attributes import spec, library


def recorded_trials(scene, plan, recording):
    """Same rollout order as matrix._trials. Sample positions before and after each pair of control steps."""
    import numpy as np
    from .attributes import grasp

    trials, poses = [], []
    for mu in spec.PAD_FRICTION:
        for x, y in spec.SCORE_STARTS_MM:
            offset = (x / 1000, y / 1000)
            scene.place_object(offset)
            scene.d.qpos[scene.qadr[6:]] = plan["q_open"]
            initial = scene.d.qpos.copy()
            frames = []
            measured = grasp.rollout(scene, plan, mu, offset, poses=frames, every=1)
            trials.append(dict(pad_friction=mu, start_mm=[x, y], **measured))
            poses.append([initial, *frames[1::2]])
    q = np.asarray(poses, dtype="<f4")
    if q.shape == (20, 101, 33) and scene.oq == 26 and np.isfinite(q).all():
        peak = (q[:, :, scene.oq+2].max(axis=1) - q[:, 0, scene.oq+2]) * 1000
        recording.update(base=np.r_[scene.m.body_pos[scene.base], scene.m.body_quat[scene.base]].tolist(),
                         axis=plan["axis"].tolist(), peak_mm=peak.astype(float).round(1).tolist(),
                         frames=base64.b64encode(q.tobytes()).decode("ascii"))
    return trials


def read_review(job, directory: Path):
    """Resolve only fixed local filenames for the already validated session."""
    from . import object_trial
    item = library.ITEMS[job["task"]]
    model = {k: item[k] for k in ("slug", "category", "asset_id")}
    output = dict(id=job["id"], object=model, rounds=[], experiments=[])
    for result in job["results"]:
        n = result["round"]
        if type(n) is not int or n not in (1, 2, 3):
            raise ValueError("Unexpected round")
        path = directory / f"motion-{n}.json"
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 500000:
            continue
        track = json.loads(path.read_bytes())
        if track.get("run") != result["run"]:
            continue
        saved = object_trial._read(job["task"], result["run"])
        output["rounds"].append(dict(round=n, run=saved["run"], trials=saved["trials"],
                                    **{k: track[k] for k in ("base","axis","peak_mm","frames")}))
    # A case study can accompany a session. Its poses and scores are deliberately
    # separate from job.results, so they cannot be submitted as a practice round.
    path = directory / "study.json"
    if not path.is_symlink() and path.is_file() and path.stat().st_size <= 2000000:
        study = json.loads(path.read_bytes())
        if study.get("job") == job["id"] and study.get("version") == job["object_version"]:
            output["experiments"] = study["experiments"]
            output["observations"] = study.get("observations", {})
    return output
