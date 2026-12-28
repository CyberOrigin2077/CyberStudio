"""Build a read-only, source-aligned viewer from one sealed cohort."""

import hashlib
import io
import re
from concurrent.futures import ProcessPoolExecutor

import mujoco as mj
import numpy as np

from . import body_observations, full_body
from . import cyberhand as native
from . import fused as capture_fit
from .calibration import DIGEST, FUSED_DIGEST, NATIVE_DIGEST, calibration
from .common import DT, STRIDE, plain, project, read, require, rows, save, sha
from .freeze import arrays, hashes
from .geometry_view import geometry, pack
from .paths import INPUTS as WORK
from .review_contacts import contact_data
from .source import inputs
from .tactile import tactile_metrics

HAND_MARKERS = [0, 4, 8, 12, 16, 20]


def cohort(folder):
    """Read only complete, hash-linked results. Refuse mixed trials."""
    receipt = read(folder / "ready.json")
    paths = {
        "start.json",
        "raw/ready.json",
        "scenes/ready.json",
        "run/ready.json",
        "report.json",
    }
    require(
        receipt["files"].keys() == paths
        and all(
            (folder / k).is_file()
            and not (folder / k).is_symlink()
            and sha(folder / k) == receipt["files"][k]
            for k in paths
        ),
        "Changed cohort",
    )
    report = read(folder / "report.json")
    scenes = read(folder / "scenes/ready.json")
    done = read(folder / "run/ready.json")
    plan = folder / "run/start.json"
    ledger = receipt["files"]
    require(
        receipt["counts"] == report["counts"]
        and scenes["raw"] == ledger["raw/ready.json"]
        and report["run"] == ledger["run/ready.json"]
        and done["start"] == sha(plan)
        and read(plan)["scenes"] == ledger["scenes/ready.json"],
        "Broken trial chain",
    )
    keys = [r["track"] for r in report["rows"]]
    require(
        len(keys) == len(set(keys)) == report["counts"]["n"] == 22
        and set(keys) == scenes["windows"].keys() == done["windows"].keys()
        and all(re.fullmatch(r"[0-9]{2}_[a-zA-Z0-9_]+", k) for k in keys),
        "Incomplete cohort",
    )
    raw = folder / "raw"
    source = read(raw / "ready.json")
    capture = read(raw / "inputs.json")
    reference = capture.get("motionReference", "optical")
    paired = reference == "fused"
    require(
        report.get("motionReference", "optical") == reference
        and source["inputs"] == sha(raw / "inputs.json")
        and source["body"] == hashes(raw / "footing")
        and [r["track"] for r in source["hands"]] == keys
        and {r["track"] + ".npz": r["sha256"] for r in source["hands"]}
        == hashes(raw / "hands")
        and capture["rawCaptureVerified"] is True
        and [r["track"] for r in capture["clips"]] == keys
        and capture.get("handModel") == native.MODEL
        and report.get("handReferenceSha256")
        == (FUSED_DIGEST if paired else NATIVE_DIGEST)
        and all(r.get("handModel") == native.MODEL for r in report["rows"])
        and inputs(reference) == capture["inputs"],
        "Changed capture",
    )
    for key in keys:
        require(
            read(folder / "scenes" / key / "scene.json").get(
                "motionReference", "optical"
            )
            == reference,
            "Mixed motion references",
        )
        for name, proof in [("scenes", scenes), ("run", done)]:
            require(
                hashes(folder / name / key) == proof["windows"][key],
                "Changed " + name + "/" + key,
            )
    return report


def transitions(events, lags):
    """Keep the measured edges, including those with no simulated match."""
    by_kind = {k: iter(times) for k, (times, _) in lags.items()}
    result = []
    for event in events:
        kind = event["transition"]
        require(kind in by_kind, "Unknown glove event")
        lag = next(by_kind[kind], False)
        require(lag is None or type(lag) is int, "Missing timing evidence")
        result.append(
            dict(frame=event["frame"], hand=event["handIndex"], kind=kind, lag=lag)
        )
    require(
        all(not list(rest) for rest in by_kind.values()), "Unassigned timing evidence"
    )
    return result


def pressure(joint, result, ref, row):
    """Use the evaluator's original, masked pressure scale and active frames."""
    target = np.asarray(joint["targetRelative"])
    mask = np.asarray(joint["used"], bool)
    _, sim = tactile_metrics(
        dict(target=target, mask=mask, denom=np.asarray(joint["tactile"]["loadP95"])),
        result["normal"],
    )
    load = result["digit_mean"].sum(-1)
    on = ref["glove_on"]
    require(
        on.sum() == row["positive"]
        and (on & (load >= 0.05)).sum() == row["hits"]
        and mask.sum() == row["covered"]
        and np.isclose(np.abs(sim - target)[mask].sum(), row["error"]),
        "Pressure display differs from verifier",
    )
    return np.stack(
        [np.where(mask, target, np.nan), np.where(mask, sim, np.nan), load, on], axis=-1
    )


def low_load(signal, valid):
    """The glove can be quiet while a fingertip is still touching the object."""
    quiet = valid & np.isfinite(signal[..., 0]) & (signal[..., 3] == 0)
    return dict(frames=quiet.sum(), contacts=(quiet & (signal[..., 2] >= 0.05)).sum())


def body_skeleton(raw, obs):
    """Show the 22 measured body joints in capture coordinates, never fitted arms."""
    source = body_observations.load(raw, obs)
    joints = source["joints"]
    valid = source["original_exposure"] & source["joint_valid"].all(axis=1)
    valid &= np.isfinite(joints).all(axis=(1, 2))
    return np.where(valid[:, None, None], joints, np.nan)


def fusion_hands(path, raw):
    """Check the original paired estimate against the frozen body and clock."""
    payload = path.read_bytes()
    require(
        hashlib.sha256(payload).hexdigest() == body_observations.LINEAGE["fusion"],
        "Changed body-hand fusion",
    )
    with (
        np.load(io.BytesIO(payload), allow_pickle=False) as fit,
        np.load(raw / "footing/body.npz", allow_pickle=False) as frozen,
    ):
        return capture_fit.paired(fit, frozen)


def project_landmarks(cam, lens, points):
    """Project left/right wrist and five fingertips for each display layer."""
    count = int(np.prod(points.shape[1:-1]))
    uv = project(points.reshape(-1, 3), np.repeat(cam, count, axis=0), lens)
    visible = (uv >= 0).all(axis=1) & (uv < [960, 600]).all(axis=1)
    uv[~visible] = np.nan
    return uv.reshape(*points.shape[:-1], 2)


def landmarks(cam, lens, optical, wrists, tips):
    """Project the measured and simulated wrists and fingertips onto the left view."""
    n = len(cam)
    require(
        optical.shape == (n, 2, 21, 3)
        and wrists.shape == (n, 2, 3)
        and tips.shape == (n, 2, 5, 3),
        "Different landmark clocks",
    )
    measured = optical[:, :, HAND_MARKERS]
    simulated = np.concatenate([wrists[:, :, None], tips], axis=2)
    return project_landmarks(cam, lens, np.stack([measured, simulated], axis=1))


def export_track(job):
    folder, out, row, asset, fused = job
    key = row["track"]
    scene, run = folder / "scenes" / key, folder / "run" / key
    info = read(scene / "scene.json")
    obs = arrays(scene / "observed.npz")
    n = info["frames"]
    first = int(asset["source_first"])
    require(
        np.array_equal(obs["source_frame"], np.arange(first, first + n))
        and first + n == int(asset["source_end_exclusive"])
        and float(obs["dt"]) == DT
        and row["steps"] == n * STRIDE,
        "Wrong display clock",
    )
    raw, joint, events, _ = calibration(key, arrays(scene / "reference.npz"), info)
    result = arrays(run / "result.npz")
    dense = arrays(run / "dense.npz")
    model = mj.MjModel.from_xml_path(str(scene / "scene.xml"))
    # The unbounded ground plane has no display mesh. Keep all finite supports.
    model.geom_group[model.geom_type == mj.mjtGeom.mjGEOM_PLANE] = 5
    names = info["names"]
    desc, binary, objects = geometry(model, result["qpos"], obs["target"], names, names)
    native.validate_layout(model)
    require(info.get("handModel") == native.MODEL, "Expected an Apollo CyberHand scene")
    np.testing.assert_allclose(
        objects[..., :3], result["object_pose"][..., :3], rtol=0, atol=1e-9
    )
    require(desc["frames"] == n and desc["dt"] == DT, "Inconsistent scene")
    skeleton = np.where(raw["valid"][:, :, None, None], obs["hand21_world_m"], np.nan)
    estimate = body_skeleton(folder / "raw", obs)
    body_valid = np.isfinite(estimate[:, 0, 0])
    cmd = arrays(run / "command.npz")
    require(np.array_equal(dense["wrist"], cmd["wrist"]), "Different wrist commands")
    upper = {
        k: dense[k][::STRIDE] for k in ("neck", "torso", "shoulder", "elbow", "wrist")
    }
    if "scapula_m" in dense:
        upper["scapula_m"] = dense["scapula_m"][::STRIDE]
    solved = full_body.solve(estimate, upper, DT)
    body = np.stack(
        [upper[k][:, :, :3] for k in ("shoulder", "elbow", "wrist")], axis=2
    )
    measured = pressure(joint, result, raw, row["tactile"])
    paired = info.get("motionReference") == "fused"
    if paired:
        require(
            fused is not None and np.array_equal(fused, obs["hand21_world_m"]),
            "Different motion and display hands",
        )
        lens = capture_fit.lens()
    else:
        with np.load(WORK / "derived/optical/hands.npz", allow_pickle=False) as f:
            lens = f["lens"]
        desc["opticalOffset"] = pack(binary, skeleton, "<f4")
    tips = (
        np.frombuffer(binary, "<f4", 30 * n, desc["tipsOffset"])
        .reshape(n, 2, 5, 3)
        .copy()
    )
    pixels = landmarks(obs["cam"], lens, skeleton, body[:, :, 2], tips)
    desc.update(
        schema="f501_observed_scene_v1",
        track=key,
        first=first,
        armsOffset=pack(binary, body, "<f4"),
        pressureOffset=pack(binary, measured, "<f4"),
        leftPixelsOffset=pack(binary, pixels, "<f4"),
        body22Offset=pack(binary, estimate, "<f4"),
        ik22Offset=pack(binary, solved, "<f4"),
    )
    if fused is not None:
        # Preserve missing exposures and the validity of each measured hand.
        fused = np.where(body_valid[:, None, None, None], fused, np.nan)
        require(
            np.array_equal(fused[:, :, 0], estimate[:, 20:22], equal_nan=True),
            "Different body and hand windows",
        )
        if paired:
            fused = np.where(raw["valid"][:, :, None, None], fused, np.nan)
        markers = project_landmarks(obs["cam"], lens, fused[:, :, HAND_MARKERS])
        desc.update(
            fusedOffset=pack(binary, fused, "<f4"),
            fusedPixelsOffset=pack(binary, markers, "<f4"),
        )
    channels, contacts, vectors = contact_data(
        model, cmd, obs, result, names, sensors=capture_fit.SENSORS if paired else None
    )
    desc.update(
        channelsOffset=pack(binary, channels, "<f4"),
        contactsOffset=pack(binary, contacts, "<f4"),
        forceVectorsOffset=pack(binary, vectors, "<f4"),
    )
    desc["bytes"] = len(binary)
    with (out / (key + ".bin")).open("xb") as f:
        f.write(binary)
    save(out / (key + ".json"), desc)
    policy = read(run / "plan.json")["policy"]
    evidence = row["mechanismEvidence"]
    dispensing = evidence.get("dispensing")
    focus = n // 2
    if dispensing and dispensing.get("firstJointFrame") is not None:
        focus = dispensing["firstJointFrame"]
    elif "switch" in evidence and evidence["switch"]["enabled"]["events"]:
        focus = evidence["switch"]["enabled"]["events"][0]["frame"]
    elif "seating" in evidence:
        focus = int(obs["timeline"][:, 1].max())
    return plain(
        dict(
            track=key,
            title=asset["action"],
            first=first,
            frames=n,
            bodyFrames=int(body_valid.sum()),
            ikFrames=len(solved),
            focus=focus,
            forecasts=policy["forecasts"],
            selected=policy["selected"],
            motion=row["hand"]["passed"],
            common=row["commonDynamics"],
            joint=row["handAndDynamics"],
            withMelt=row["jointWithMoltenAdhesive"],
            hands=[
                {
                    k: h[k]
                    for k in (
                        "medianWristMm",
                        "medianRootDeg",
                        "medianLocalTipMm",
                        "medianJointDeg",
                        "observedFrames",
                        "status",
                    )
                }
                for h in row["hand"]["hands"]
            ],
            peakN=row["maxHandForce"],
            overlapMm=row["overlap"],
            steps=row["steps"],
            endContact=bool((measured[-1, :, 2] >= 0.05).any()),
            lowLoad=low_load(measured, raw["valid"]),
            tactile={
                k: row["tactile"][k] for k in ("positive", "hits", "covered", "error")
            },
            events=transitions(events, row["tactile"]["events"]),
            retainedUl=dispensing["nominal"]["retainedUl"] if dispensing else None,
            attempts=[
                {
                    k: h[k]
                    for k in (
                        "round",
                        "reason",
                        "forecastPhysics",
                        "forecastMotion",
                        "forecastInteraction",
                        "positionRMSE",
                        "missed",
                    )
                }
                | {
                    k: h[k]
                    for k in (
                        "pressureFrom",
                        "pressM",
                        "steady",
                        "timingFrom",
                        "holdFrom",
                        "maintainFrom",
                        "reachFrom",
                        "withdrawalFrom",
                        "placementMm",
                        "sagM",
                        "unsupportedFrames",
                        "passiveContacts",
                    )
                    if h.get(k)
                }
                for h in policy["history"]
            ],
        )
    )


def repeat_check(folder, report, other):
    """Check both launches end to end, allowing different checkout paths."""
    require(folder.resolve() != other.resolve(), "One run cannot be its own repeat")
    repeated = cohort(other)
    require(
        report.get("benchmarkSha256") == DIGEST
        and {k: v for k, v in report.items() if k != "run"}
        == {k: v for k, v in repeated.items() if k != "run"}
        and read(folder / "start.json")["code"] == read(other / "start.json")["code"]
        and sha(folder / "raw/inputs.json") == sha(other / "raw/inputs.json"),
        "Different inputs, generator or verification",
    )
    for path in ("scenes/ready.json", "run/start.json", "run/ready.json"):
        a, b = (read(p / path) for p in (folder, other))
        for attr in ("windows", "version", "code", "policy"):
            require(a.get(attr) == b.get(attr), f"Changed {path} {attr}")
    for path in ("raw/footing", "raw/hands"):
        a, b = (hashes(p / path) for p in (folder, other))
        require(a == b, "Different raw observations")
    for r in report["rows"]:
        key = r["track"]
        require(
            not (folder / "run" / key / "command.npz").samefile(
                other / "run" / key / "command.npz"
            ),
            "Shared control file",
        )
    return sha(other / "ready.json")


def export(folder, out, jobs, repeat=None):
    report = cohort(folder)
    replica = repeat_check(folder, report, repeat) if repeat else None
    receipt = sha(folder / "ready.json")
    actions = {r["track"]: r for r in rows()}
    ledger = read(folder / "raw/inputs.json")["inputs"]
    paired = report.get("motionReference") == "fused"
    if paired:
        require(
            ledger.get(capture_fit.FILE) == body_observations.LINEAGE["fusion"],
            "Different paired capture",
        )
        fusion = capture_fit.SOURCE
    else:
        fusion = WORK / "review/fusion.npz"
        if not fusion.exists():
            fusion = None
    meta = "clips.csv"
    require(sha(WORK / meta) == ledger[meta], "Changed track order")
    hands = fusion_hands(fusion, folder / "raw") if fusion is not None else None

    def job(row):
        asset = actions[row["track"]]
        window = slice(int(asset["source_first"]), int(asset["source_end_exclusive"]))
        return (
            folder,
            out,
            row,
            asset,
            None if hands is None else hands[window],
        )

    out.mkdir()
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        entries = list(pool.map(export_track, map(job, report["rows"])))
    require(
        sha(folder / "ready.json") == receipt and cohort(folder) == report,
        "Changed export source",
    )
    index = dict(
        schema="f501_observed_review_v1",
        version=("V12.16" if paired else "V12.15") if replica else None,
        repeat=replica,
        dt=DT,
        counts=report["counts"],
        receipt=receipt,
        entries=entries,
    )
    if paired:
        index["motionReference"] = "fused"
    if hands is not None:
        index["fusionSha256"] = body_observations.LINEAGE["fusion"]
    index["contacts"] = "glove_and_contact_forces_v1"
    index["forceVectors"] = "hand_to_object_world_n_v1"
    index["handModel"] = native.review_model(
        sha(folder / "scenes/ready.json"), ledger["assets/Apollo_CyberHand/robot.xml"]
    )

    save(out / "index.json", index)
    save(out / "ready.json", dict(files=hashes(out), receipt=receipt))
