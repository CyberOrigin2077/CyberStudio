"""
Room twin of recording F501 for the Scene view of CyberData.

The showcase repository (CyberStudioWeb) holds a hand-built twin of the room the recording was made in: the room and
its furniture, the objects the person handles, and the pose of each object over the whole recording, on the clock of
the body capture. This script packs the part the Studio shows:

    python room.py --src <CyberStudioWeb>/assets/library/human

It writes two files into cyberstudio/web/assets/scene/:
  f501-room.json   what is in the binary, the objects, which objects move in which subtask
  f501-room.bin    low-poly meshes, the tracks of the moving bodies and the person's 64 joints, at 10 Hz

Effect particles of the showcase (glue lines, flames, drops) are left out. Nothing is fitted or changed here.
"""

import argparse
import gzip
import json
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "cyberstudio" / "web" / "assets" / "scene"
SEGMENTS = ROOT / "cyberstudio" / "web" / "assets" / "scribe" / "scribe-segments.json"
STRIDE = 3           # the capture runs at 30.1 Hz; every third frame is kept
LAST_BODY = 25       # bodies above this are effect particles
MOVES_M = 0.01       # an object counts as moved in a subtask when it travels further than this

# The things a person handles in the recording, as the twin names them. A thing may be more than one rigid body.
OBJECTS = [
    ("receiver", "Phone receiver", ["receiver"]),
    ("lighter", "Long lighter", ["igniter", "ig_trigger"]),
    ("chair", "Chair", ["chair0"]),
    ("boxes", "Stacked gift boxes", ["box0", "box1"]),
    ("box", "Gift box", ["box2"]),   # carried on top of the other two, then opened, filled and closed on its own
    ("lid", "Box lid", ["lid"]),
    ("gluegun", "Glue gun", ["gluegun_body", "gg_trigger"]),
    ("bottle", "Bottle", ["bottle"]),
]

# Subtasks that CyberMimic, Whole body, plays with CyberDex hands (body.py).
EXECUTIONS = [
    {"from": "S02", "to": "S06", "what": "Light three candles and put the lighter down"},
    {"from": "S07", "to": "S07", "what": "Pull the chair back and let go"},
    {"from": "S08", "to": "S11", "what": "Carry the boxes and take the lid off"},
    {"from": "S20", "to": "S20", "what": "Pour two glasses, changing hands"},
]


def skeleton_parents():
    body = [-1, 0, 0, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 9, 9, 12, 13, 14, 16, 17, 18, 19]
    hands = []
    for base, wrist in ((22, 20), (43, 21)):
        for j in range(21):
            hands.append(wrist if j == 0 else (base if j % 4 == 1 else base + j - 1))
    return body + hands


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", required=True, help="the `human` clip folder of the showcase repository")
    args = ap.parse_args()
    src = Path(args.src)
    detail = json.loads((src / "detail.json").read_text())
    meta = json.loads((src / "meta.json").read_text())
    blob = gzip.open(src / "detail.gz").read()
    n, nb = meta["count"], detail["bodies"]
    motion = np.frombuffer(gzip.open(src / "motion.gz").read(), "<f4").reshape(n, nb, 7)
    person = np.frombuffer(gzip.open(src / "person.gz").read(), "<f4").reshape(n, 64, 3)
    seg = json.loads(SEGMENTS.read_text())
    assert seg["frames"] == n, "the twin and the recording must share one clock"

    names = {}
    for it in detail["items"]:
        names.setdefault(it[0], it[1])
    step = np.linalg.norm(np.diff(motion[:, :LAST_BODY + 1, :3], axis=0), axis=2)
    moving = [b for b in range(LAST_BODY + 1) if (step[:, b] > 1e-5).any()]
    slot = {b: i for i, b in enumerate(moving)}

    out = bytearray()

    def put(arr, align):
        while len(out) % align:
            out.append(0)
        at = len(out)
        out.extend(arr.tobytes())
        return at

    # Items of the room and its objects. The back wall of the showcase room is left out so the view stays open.
    items, used = [], []
    for body, _name, kind, mesh, pos, quat, size, rgba in detail["items"]:
        if body > LAST_BODY or (body == 0 and pos[1] < -3):
            continue
        if kind == 7 and mesh not in used:
            used.append(mesh)
        items.append([body, kind, used.index(mesh) if kind == 7 else -1, [round(v, 5) for v in pos], [round(v, 6) for v in quat],
                      [round(v, 5) for v in size], [round(v, 3) for v in rgba]])
    meshes = []
    for mesh in used:
        off, nv, nt = detail["meshes"][str(mesh)]
        pos = np.frombuffer(blob, "<f4", nv * 3, off)
        idx = np.frombuffer(blob, "<u4", nt * 3, off + nv * 12)
        assert nv < 65536 and idx.max() < nv
        meshes.append([put(pos, 4), nv, put(idx.astype("<u2"), 2), nt])

    frames = np.arange(0, n, STRIDE)
    tracks = motion[frames][:, moving, :].astype("<f4")
    joints = np.round(person[frames] * 1000).astype("<i2")
    doc = {
        "schema": "cyberstudio.scene/v1",
        "recording": seg["recording"],
        "source": "the `human` clip of the showcase repository, CyberStudioWeb/assets/library/human",
        "what": {
            "person": "recorded: 64 joints of the body capture, 22 of the body and 21 of each hand",
            "room": "modelled to match the recording; not scanned",
            "objects": "poses played in the twin on the clock of the recording. How each pose was obtained is not recorded, so take them as part of the twin and not as measured",
        },
        "frame": "z up, metres, the floor at z = 0",
        "fps": round(meta["fps"] / STRIDE, 6), "frames": len(frames), "source_frames": n, "stride": STRIDE,
        "bodies": [{"id": b, "name": names[b], "track": slot.get(b),
                    "pose": None if b in slot else [round(float(v), 6) for v in motion[0, b]]} for b in range(LAST_BODY + 1)],
        "items": items, "meshes": meshes,
        "tracks": {"offset": put(tracks, 4), "bodies": len(moving), "width": 7, "type": "float32", "layout": "x y z, quaternion w x y z"},
        "person": {"offset": put(joints, 2), "joints": 64, "type": "int16", "unit_m": 0.001, "parents": skeleton_parents(),
                   "wrists": {"left": 20, "right": 21}},
        "objects": [], "moves": {}, "executions": EXECUTIONS,
    }
    by_name = {v: k for k, v in names.items()}
    for oid, label, parts in OBJECTS:
        doc["objects"].append({"id": oid, "name": label, "bodies": [by_name[p] for p in parts]})
    for st in seg["subtasks"]:
        a, b = st["frames"]
        doc["moves"][st["id"]] = [o["id"] for o in doc["objects"]
                                  if float(step[a:max(a + 1, b), o["bodies"][0]].sum()) > MOVES_M]
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "f501-room.bin").write_bytes(bytes(out))
    (OUT / "f501-room.json").write_text(json.dumps(doc, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"{len(items)} items, {len(meshes)} meshes, {len(moving)} moving bodies, {len(frames)} frames at {doc['fps']:.2f} Hz")
    print(f"f501-room.bin {len(out) / 1e6:.2f} MB, f501-room.json {(OUT / 'f501-room.json').stat().st_size / 1e3:.0f} kB")
    for sid, ids in doc["moves"].items():
        print(sid, ids)


if __name__ == "__main__":
    main()
