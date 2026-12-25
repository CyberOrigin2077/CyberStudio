"""Check deployed recording assets with the Python standard library.

Run after git lfs pull. Only one motion stream is inflated at a time.
"""
import gzip
import hashlib
import json
from pathlib import Path
import struct

WEB = Path(__file__).resolve().parents[2] / "cyberstudio" / "web"
LIVE = WEB / "assets" / "physics" / "live"
DTYPES = {"u1": 1, "<u2": 2, "<u4": 4, "<f4": 4}


def check_take(group, take):
    path = LIVE / "motion" / group / (take + ".bin")
    with gzip.open(path, "rb") as stream:
        size, = struct.unpack("<I", stream.read(4))
        meta = json.loads(stream.read(size))
        length = 0
        while block := stream.read(1024 * 1024):
            length += len(block)
    n = meta["n"]
    assert size % 4 == 0 and meta["version"] == 1 and n > 0 and meta["fps"] > 0, path
    assert meta["width"] > 0 and len(meta["target"]) == len(meta["eye"]) == 3, path

    def array(spec, counts=None):
        offset, count, dtype = spec
        assert offset % 4 == 0 and offset >= 0 and count > 0, (path, spec)
        assert offset + count * DTYPES[dtype] <= length, (path, spec)
        assert counts is None or count in counts, (path, spec)
        return count

    if "grip" in meta:
        array(meta["grip"], (3 * n,))
    assert meta["parts"], path
    for part in meta["parts"]:
        if "m" in part:
            array(part["m"], (16, 16 * n))
        if "show" in part:
            array(part["show"], (n,))
        for key in ("texture", "url"):
            if key in part:
                url = part[key]
                assert url.startswith("/assets/physics/") and (WEB / url[1:]).is_file(), url
        if "url" in part:
            continue
        if "frames" in part:
            assert len(part["frames"]) == n, path
        for mesh in part.get("frames", [part]):
            if mesh is None:
                continue
            count = mesh["count"]
            array(mesh["v"], (3 * count, 3 * n * count))
            assert array(mesh["idx"]) % 3 == 0, path
            if "uv" in mesh:
                array(mesh["uv"], (2 * count,))
    movie = (LIVE.parent if group == "entries" else LIVE / group / "video") / (take + ".mp4")
    with movie.open("rb") as f:
        assert f.read(8)[4:] == b"ftyp", movie
    return n


def check_downloads(root, record):
    if isinstance(record, dict):
        if all(k in record for k in ("download", "bytes", "sha256")):
            path = root / record["download"]
            assert path.stat().st_size == record["bytes"], f"{path}: run git lfs pull"
            digest = hashlib.sha256()
            with path.open("rb") as f:
                while block := f.read(1024 * 1024):
                    digest.update(block)
            assert digest.hexdigest() == record["sha256"], path
        for value in record.values():
            check_downloads(root, value)
    elif isinstance(record, list):
        for item in record:
            check_downloads(root, item)


if __name__ == "__main__":
    for group in ("entries", "library", "kitchen"):
        manifest = json.loads((LIVE / group / "manifest.json").read_text(encoding="utf-8"))
        takes = {t for obj in manifest["objects"] for t in obj["scenes"]}
        assert takes == {p.stem for p in (LIVE / "motion" / group).glob("*.bin")}, group
        for take in sorted(takes):
            print(group, take, check_take(group, take), flush=True)
        check_downloads(LIVE / group, manifest)
