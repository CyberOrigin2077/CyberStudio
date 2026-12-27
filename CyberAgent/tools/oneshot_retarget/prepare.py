"""Construct measurement archives from existing external inputs."""

import tempfile
from pathlib import Path

STAGES = ("media", "optical", "glove", "geometry", "stereo")


def prepare(selected=None):
    from .paths import INPUTS

    if selected is None:
        selected = STAGES[1:] if (INPUTS / "media").exists() else STAGES
    if len(set(selected)) != len(selected) or not set(selected) <= set(STAGES):
        raise ValueError("Expected distinct preparation stages")
    # Build the eye videos before stereo, regardless of CLI argument order.
    targets = {
        key: (INPUTS if key == "media" else INPUTS / "derived") / key
        for key in STAGES
        if key in selected
    }
    for dest in targets.values():
        if dest.parent.is_symlink() or dest.exists() or dest.is_symlink():
            raise FileExistsError(f"Refusing to overwrite {dest}")
    for key, dest in targets.items():
        print(f"Preparing {key}", flush=True)
        dest.parent.mkdir(exist_ok=True)
        if key == "media":
            from . import media

            media.build()
        elif key == "optical":
            from . import optical

            optical.build()
        elif key == "glove":
            from . import sensors

            sensors.build()
        else:
            with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".stage-") as temp:
                staging = Path(temp) / key
                if key == "geometry":
                    from .objects import build_catalog

                    build_catalog(staging)
                else:
                    from . import stereo

                    stereo.build(staging)
                staging.rename(dest)
        print(f"Prepared {dest}", flush=True)
