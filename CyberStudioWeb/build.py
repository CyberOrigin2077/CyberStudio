"""Build a self-contained static site from the versioned assets."""
from pathlib import Path
import gzip
import hashlib
import json
import shutil
import tempfile

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"


def build():
    DIST.mkdir(exist_ok=True)
    for src in (ROOT / "web").iterdir():
        if src.is_file():
            shutil.copyfile(src, DIST / src.name)
    assets = ROOT / "assets"
    manifest = json.loads((ROOT / "SHA256.json").read_text())
    for name, expected in manifest.items():
        src = assets / name
        files = [src] if src.exists() else sorted(src.parent.glob(src.name + ".part*"))
        dst = DIST / name
        if src.suffix == ".gz":
            dst = dst.with_suffix(".bin")
        dst.parent.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256()
        with tempfile.TemporaryFile(dir=ROOT) as raw:
            for part in files:
                with part.open("rb") as f:
                    for block in iter(lambda: f.read(1024 * 1024), b""):
                        digest.update(block)
                        raw.write(block)
            if digest.hexdigest() != expected:
                raise ValueError(f"Missing or corrupt asset: {name}")
            raw.seek(0)
            with dst.open("wb") as out:
                if src.suffix == ".gz":
                    with gzip.GzipFile(fileobj=raw) as z:
                        shutil.copyfileobj(z, out, 1024 * 1024)
                else:
                    shutil.copyfileobj(raw, out, 1024 * 1024)
    print(f"Verified {len(manifest)} assets. Built {DIST}", flush=True)


if __name__ == "__main__":
    build()
