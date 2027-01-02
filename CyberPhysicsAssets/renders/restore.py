#!/usr/bin/env python3
"""Check the archived render views and optionally restore their numbered PNGs."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import zlib

ROOT = Path(__file__).resolve().parent


def sha256(path):
    h = hashlib.sha256()
    with path.open("rb") as src:
        for block in iter(lambda: src.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def chunk(tag, data):
    crc = zlib.crc32(data, zlib.crc32(tag)) & 0xffffffff
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)


def write_rgb_png(path, width, height, rgb, level):
    # PNG color type 2, filter 0. Preserve the exact decoded channel values.
    row = 3 * width
    rows = b"".join(b"\0" + rgb[i:i+row] for i in range(0, len(rgb), row))
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    with path.open("xb") as out:
        out.write(b"\x89PNG\r\n\x1a\n")
        out.write(chunk(b"IHDR", header))
        out.write(chunk(b"IDAT", zlib.compress(rows, level)))
        out.write(chunk(b"IEND", b""))


def check_view(v, args):
    label = v["scene"] + "/" + v["view"]
    movie = ROOT / v["video"]
    ledger = ROOT / v["checksums"]
    if movie.stat().st_size != v["video_bytes"] or sha256(movie) != v["sha256"]:
        raise RuntimeError("Video checksum mismatch for " + label)
    if sha256(ledger) != v["checksums_sha256"]:
        raise RuntimeError("Frame ledger checksum mismatch for " + label)
    with ledger.open(encoding="utf-8", newline="") as src:
        rows = list(csv.DictReader(src))
    start = v["source_frame_first"]
    end = v["source_frame_last"]
    if len(rows) != v["frames"] or len(rows) != end - start + 1:
        raise RuntimeError("Inconsistent frame count for " + label)
    first = max(start, args.first if args.first is not None else start)
    last = min(end, args.last if args.last is not None else end)
    if args.output:
        dst = args.output / label
        dst.mkdir(parents=True, exist_ok=True)
        for f in range(first, last + 1):
            path = dst / f"{f:04d}.png"
            if path.exists():
                raise FileExistsError(f"Refusing to replace {path}")
    w, h = v["width"], v["height"]
    size = w * h * 3
    cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-xerror",
           "-filter_threads", "1", "-threads", "3", "-i", str(movie),
           "-map", "0:v:0", "-vsync", "0", "-c:v", "rawvideo",
           "-threads:v", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"]
    saved = 0
    with subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE) as proc:
        try:
            for frame, meta in enumerate(rows, start=start):
                if int(meta["source_frame"]) != frame:
                    raise RuntimeError(f"Invalid frame sequence in {label} at {frame}")
                data = proc.stdout.read(size)
                if len(data) != size or hashlib.sha256(data).hexdigest() != meta["rgb24_sha256"]:
                    raise RuntimeError(f"RGB mismatch or missing data in {label} at {frame}")
                if args.output and first <= frame <= last:
                    write_rgb_png(dst / f"{frame:04d}.png", w, h, data, args.compression)
                    saved += 1
            if proc.stdout.read(1):
                raise RuntimeError("Unexpected extra frame in " + label)
            if proc.wait():
                raise RuntimeError("FFmpeg failed to decode " + label)
        except BaseException:
            if proc.poll() is None:
                proc.kill()
            raise
    print(f"{label}   F{start}–F{end}   {len(rows):,} RGB frames verified   {saved:,} PNGs written",
          flush=True)


def main():
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    views = manifest["views"]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="List the views and source frame ranges, then exit")
    parser.add_argument("--scene", choices=sorted({v["scene"] for v in views}))
    parser.add_argument("--view", choices=("main", "side"))
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--verify-only", action="store_true", help="Verify every selected frame. This is the default.")
    action.add_argument("--output", "--out", type=Path, help="Restore under OUTPUT/scene/view without overwriting existing PNGs")
    parser.add_argument("--first", type=int, help="First source frame to restore, inclusive")
    parser.add_argument("--last", type=int, help="Last source frame to restore, inclusive")
    parser.add_argument("--compression", type=int, choices=range(10), default=1, help="PNG compression level from 0 to 9")
    args = parser.parse_args()
    if args.first is not None or args.last is not None:
        if not args.scene or args.output is None:
            parser.error("Use --scene and --output to restore a frame range.")
        if args.first is not None and args.last is not None and args.first > args.last:
            parser.error("--first must be less than or equal to --last.")
    selected = [v for v in views if (not args.scene or v["scene"] == args.scene)
                and (not args.view or v["view"] == args.view)]
    if not selected:
        parser.error("No matching render view.")
    if args.list:
        for v in selected:
            print(f"{v['video']:20}  {v['width']}x{v['height']}  "
                  f"F{v['source_frame_first']}–F{v['source_frame_last']}  {v['frames']} frames")
        return
    if not shutil.which("ffmpeg"):
        parser.error("Install FFmpeg and put ffmpeg on PATH.")
    for v in selected:
        for edge in (args.first, args.last):
            if edge is not None and not v["source_frame_first"] <= edge <= v["source_frame_last"]:
                parser.error(f"Requested frame {edge} is outside the range of {v['video']}.")
        check_view(v, args)


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError, KeyError) as error:
        sys.exit(f"Error: {error}")

