"""Replay one local result using the same model and a separate graphics context."""
from __future__ import annotations

import subprocess
import sys
from urllib.parse import urlencode
from . import object_trial, bench_codex


def replay_path(slug,run,index):
    object_trial._required_slug(slug)
    if type(index) is not int or not 0<=index<20:
        raise ValueError("Invalid test index")
    record=object_trial._read(slug,run)
    if index>=len(record["trials"]):
        raise ValueError("Missing condition")
    return object_trial._folder(slug)/"replay"/f"{run}-{index}.mp4"


def create(slug,run,index):
    file=replay_path(slug,run,index)
    file.parent.mkdir(parents=True,exist_ok=True)
    try:
        bench_codex.render(file,"object_replay.py",
                          ["--object",slug,"--run",run,"--index",str(index)])
    except (OSError,subprocess.SubprocessError) as exc:
        raise ValueError("The saved condition could not be reproduced. The original score is unchanged.") from exc
    return "/api/object-trial/replay?"+urlencode({"object":slug,"run":run,"index":index})
