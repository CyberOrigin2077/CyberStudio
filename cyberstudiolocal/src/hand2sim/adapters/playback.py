"""并排回放：左边是人手的录像，右边是仿真里的机器人手（一个或两个，可以是两只不同的手），同一时刻对齐。
小球是人手指尖折算过来的位置。人手与（第一只）机器人手不是同一侧的，录像左右翻过来放。"""
from __future__ import annotations

import cv2
import numpy as np

from .. import human
from ..hand import Hand
from ..job import Job, fail
from ..view import Stage

SIZE, FPS = 400, 25
CODECS = (("avc1", "mp4", "video/mp4"), ("VP80", "webm", "video/webm"))      # 浏览器放得了的，先试前一个


def crop(track: dict, width: int, height: int) -> tuple[int, int, int]:
    """整段录像里手到过的范围，取一个正方形：左上角与边长。track 是关键点在画面里的位置。"""
    values = [v for v in track["values"] if v]
    p = np.array(values).reshape(-1, 2) * (width, height)
    lo, hi = p.min(axis=0), p.max(axis=0)
    side = int(min(1.15 * (hi - lo).max(), width, height))
    x, y = np.clip((lo + hi) / 2 - side / 2, 0, (width - side, height - side)).astype(int)
    return int(x), int(y), side


def label(img: np.ndarray, head: str, sub: str = "") -> np.ndarray:
    cv2.rectangle(img, (0, 0), (SIZE, 46 if sub else 28), (255, 255, 255), -1)
    cv2.putText(img, head, (10, 20), cv2.FONT_HERSHEY_SIMPLEX, .52, (30, 30, 30), 1, cv2.LINE_AA)
    if sub:
        cv2.putText(img, sub, (10, 39), cv2.FONT_HERSHEY_SIMPLEX, .44, (110, 110, 110), 1, cv2.LINE_AA)
    return img


def title(run: dict) -> str:
    """画面上只能写 ASCII。"""
    return f"{run['robot']}  {run['producer']}"


def settings(run: dict) -> str:
    return "  ".join(f"{name}={run['labels'][k]}" for k, name in (("scaling", "scaling"), ("low_pass_alpha", "low_pass")) if k in run["labels"])


def picture(stage: Stage, run: dict, k: int) -> np.ndarray:
    marks = {f: run["scale"] * np.array(p) for f, p in zip(run["fingers"], run["human_tips"][k])}
    return cv2.cvtColor(stage.frame(np.array(run["q"][k]), marks), cv2.COLOR_RGB2BGR)


def main() -> None:
    job = Job()
    runs = [job.json(n) for n in ("rollout", "other") if job.has(n)]
    hands = [Hand(job.path(n)) for n in ("robot", "other_robot") if job.has(n)]
    hands = (hands * 2)[:len(runs)]                           # 没有给 other_robot，两段都是同一只手的
    for h, r in zip(hands, runs):
        if r["robot"] != h.info["robot"]:
            fail(f"这段执行是 {r['robot']} 的，给的模型是 {h.info['robot']}。两段是不同的手时，other 那只的模型写在 other_robot")
        if "fingers" not in r:
            fail("这段执行是旧版评测（0.4 以前）做的，重新评测一次再回放")
    episode, cap = job.json("episode"), cv2.VideoCapture(str(job.path("video")))
    own = human.side_of(episode, hands[0].side)
    flip = own != hands[0].side
    stages, x = [Stage(h, SIZE) for h in hands], crop(episode["data"][f"{human.TRACKS[own]}_image"], int(cap.get(3)), int(cap.get(4)))
    seconds, fps = min(r["t"][-1] for r in runs), cap.get(cv2.CAP_PROP_FPS)
    for codec, ext, media in CODECS:
        name = f"playback.{ext}"
        out = cv2.VideoWriter(str(job.out / name), cv2.VideoWriter_fourcc(*codec), FPS, (SIZE * (1 + len(runs)), SIZE))
        if out.isOpened():
            break
        (job.out / name).unlink(missing_ok=True)
    else:
        fail("这台机器的 OpenCV 写不出浏览器能放的视频")
    at, image = -1, None
    total = int(seconds * FPS)
    for i in range(total):
        while at < round(i / FPS * fps):
            ok, shot = cap.read()
            if not ok:
                break
            at, image = at + 1, shot
        left, top, side = x
        shot = cv2.resize(image[top:top + side, left:left + side], (SIZE, SIZE), interpolation=cv2.INTER_AREA)
        row = [label(cv2.flip(shot, 1) if flip else shot, "Human video (mirrored)" if flip else "Human video")]
        for stage, run in zip(stages, runs):
            k = min(round(i / FPS * run["hz"]), len(run["q"]) - 1)
            row.append(label(picture(stage, run, k), title(run), f"{settings(run)}  fingertip error {run['tip_error_mm'][k]:.0f} mm"))
        out.write(np.hstack(row))
        if i % 50 == 0:
            job.progress(i / total, f"{i}/{total} 帧")
    out.release()
    job.put("video", "Playback", name, media_type=media,
            summary={"seconds": round(seconds, 1), "panels": ["人手录像"] + [f"{r['robot']} · {r['producer']}" for r in runs]})
    job.log(f"回放 {seconds:.1f} 秒：" + "、".join(["人手录像"] + [f"{title(r)} {settings(r)}" for r in runs]))
    job.finish()


if __name__ == "__main__":
    main()
