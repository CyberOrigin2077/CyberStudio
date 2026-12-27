"""Split a supplied front stereo recording into synchronized seekable eyes."""

import json
import subprocess
import tempfile
from fractions import Fraction
from pathlib import Path

from .common import require, save, sha
from .paths import INPUTS, checked

FIRST, COUNT = 129, 7357
RATE = Fraction(15625, 519)


def probe(path):
    return json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height,nb_frames,r_frame_rate,avg_frame_rate,duration,time_base",
                "-of",
                "json",
                str(path),
            ]
        )
    )["streams"][0]


def codec(directory):
    test = directory / "test.mp4"
    common = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"testsrc2=size=960x600:rate={RATE}",
        "-frames:v",
        "2",
        "-an",
    ]
    nvenc = [
        "-c:v",
        "h264_nvenc",
        "-preset",
        "p4",
        "-rc",
        "vbr",
        "-cq",
        "25",
        "-b:v",
        "1400k",
        "-maxrate",
        "2500k",
        "-bufsize",
        "5M",
    ]
    result = subprocess.run(
        common + nvenc + ["-pix_fmt", "yuv420p", str(test)], capture_output=True
    )
    if result.returncode == 0:
        return nvenc
    return [
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "24",
        "-threads",
        "4",
        "-maxrate",
        "2500k",
        "-bufsize",
        "5M",
    ]


def verify(path):
    raw = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-threads",
                "2",
                "-select_streams",
                "v:0",
                "-show_packets",
                "-show_entries",
                "stream=width,height,nb_frames,r_frame_rate,avg_frame_rate,duration,time_base:packet=pts,duration,flags",
                "-of",
                "json",
                str(path),
            ]
        )
    )
    info = raw["streams"][0]
    packets = raw["packets"]
    stamps = sorted(int(p["pts"]) for p in packets)
    clock = Fraction(info["time_base"])
    if not (
        (info["width"], info["height"]) == (960, 600)
        and int(info["nb_frames"]) == len(stamps) == COUNT
        and Fraction(info["r_frame_rate"]) == Fraction(info["avg_frame_rate"]) == RATE
        and stamps[0] == 0
        and all((b - a) * clock == 1 / RATE for a, b in zip(stamps, stamps[1:]))
        and abs(float(info["duration"]) - float(Fraction(COUNT, 1) / RATE)) < 1e-6
    ):
        raise RuntimeError(f"Unexpected output timing or dimensions in {path}")
    keys = sorted(int(p["pts"]) for p in packets if "K" in p["flags"])
    if (
        not keys
        or keys[0] != 0
        or (stamps[-1] - keys[-1]) * clock >= Fraction(60, 1) / RATE
        or any((b - a) * clock > Fraction(60, 1) / RATE for a, b in zip(keys, keys[1:]))
    ):
        raise RuntimeError("Expected at most 60 frames between seek keyframes")
    return dict(
        **info,
        first_pts=stamps[0],
        last_pts=stamps[-1],
        keyframes=len(keys),
        max_gop_frames=60,
    )


def build():
    source = checked("capture/front.mp4")
    out = INPUTS / "media"
    if out.exists() or out.is_symlink():
        raise FileExistsError(f"Media directory already exists {out}")
    original = probe(source)
    require(
        (original["width"], original["height"], int(original["nb_frames"]))
        == (3840, 1200, FIRST + COUNT)
        and Fraction(original["r_frame_rate"]) == RATE,
        "Source sequence differs",
    )
    before = sha(source)
    with tempfile.TemporaryDirectory(dir=INPUTS, prefix=".encode-") as tmp:
        stage = Path(tmp) / "media"
        stage.mkdir()
        encoding = codec(Path(tmp))
        filters = (
            f"[0:v]trim=start_frame={FIRST}:end_frame={FIRST + COUNT},setpts=PTS-STARTPTS,split=2[a][b];"
            "[a]crop=1920:1200:0:0,scale=960:600:flags=lanczos,setsar=1[left];"
            "[b]crop=1920:1200:1920:0,scale=960:600:flags=lanczos,setsar=1[right]"
        )
        command = [
            "ffmpeg",
            "-nostdin",
            "-v",
            "warning",
            "-threads",
            "4",
            "-i",
            str(source),
            "-filter_complex_threads",
            "4",
            "-filter_complex",
            filters,
        ]
        for eye in ("left", "right"):
            command += [
                "-map",
                f"[{eye}]",
                "-an",
                *encoding,
                "-enc_time_base",
                str(1 / RATE),
                "-fps_mode",
                "passthrough",
                "-frames:v",
                str(COUNT),
                "-g",
                "60",
                "-bf",
                "2",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                "-video_track_timescale",
                "15625",
                str(stage / f"{eye}.mp4"),
            ]
        print("Encoder", encoding, flush=True)
        subprocess.run(command, check=True)
        outputs = {eye: verify(stage / f"{eye}.mp4") for eye in ("left", "right")}
        require(sha(source) == before, "Changed source video")
        save(
            stage / "media.json",
            dict(
                source=source.name,
                source_sha256=before,
                script_sha256=sha(__file__),
                source_frame_range=[FIRST, FIRST + COUNT],
                frames=COUNT,
                fps=str(RATE),
                size_wh=[960, 600],
                encoding=encoding,
                outputs=outputs,
                hashes={
                    eye + ".mp4": sha(stage / (eye + ".mp4"))
                    for eye in ("left", "right")
                },
            ),
        )
        stage.rename(out)
