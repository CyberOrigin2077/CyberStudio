# Blender render masters

These 14 lossless video tracks contain the full-resolution simulation views used in ten comparison films. Every scene includes its main Blender render. Bottle, onset, pour and scoop also include a synchronized fluid side view. The files contain only rendered simulations. Camera recordings, sensor feeds, titles, graphs and audio are outside this archive.

The archive covers **18,097 frames** across 13,175 main-view frames and 4,922 side-view frames. The original PNGs occupied 27.425 GB. The lossless tracks occupy 6.748 GB (24.6% of the PNG size). GB and MB use decimal units.

| Scene | View | Source frames, inclusive | Frames | Pixels | MB |
|---|---|---|---:|---:|---:|
| bottle | main | 0116–1095 | 980 | 848 × 680 | 371.4 |
| bottle | side | 0116–1095 | 980 | 528 × 600 | 84.3 |
| box | main | 0259–1069 | 811 | 848 × 680 | 353.1 |
| bread | main | 0128–1775 | 1,648 | 960 × 768 | 1117.2 |
| eggplant | main | 0024–3893 | 3,870 | 848 × 680 | 1690.4 |
| key | main | 0591–1150 | 560 | 848 × 680 | 238.2 |
| onset | main | 0090–1205 | 1,116 | 848 × 680 | 465.3 |
| onset | side | 0090–1205 | 1,116 | 460 × 522 | 199.0 |
| plate | main | 0054–0843 | 790 | 848 × 680 | 322.8 |
| pour | main | 0081–1800 | 1,720 | 848 × 680 | 677.2 |
| pour | side | 0081–1800 | 1,720 | 460 × 522 | 307.5 |
| scoop | main | 0087–1192 | 1,106 | 848 × 680 | 454.7 |
| scoop | side | 0087–1192 | 1,106 | 460 × 522 | 199.0 |
| spatula | main | 0157–0730 | 574 | 848 × 680 | 267.6 |

## Restore and verify

Use Python 3.8 or newer with FFmpeg on PATH. The script uses the Python standard library. Run these commands in the directory containing this file.

```sh
python3 restore.py --list
python3 restore.py --verify-only
python3 restore.py --scene bottle --view side --first 116 --last 120 --output restored
python3 restore.py --scene eggplant --output restored
```

To restore every frame, use a fresh directory with approximately 31 GB of available space.

```sh
python3 restore.py --output all-frames
```

Output paths follow `all-frames/<scene>/<view>/<frame>.png`. The original frame number uses at least four digits. For example, the first bottle side frame is `all-frames/bottle/side/0116.png`. Existing PNGs are protected from replacement. The optional `--compression 0` writes larger PNGs faster. Any selected range is inclusive and applies only to PNG output. The script always verifies the whole selected track. For a partial download, keep this script, `manifest.json`, the selected MKV and its matching CSV in their original relative locations, and specify the scene and view.

## Timing and correspondence

Frame indices increase by one. Source frame `first + i` corresponds to video frame `i` in both the matching Full.mp4 comparison film and the render master. Each track starts at zero. The exact interval is 519/15625 s (33.216 ms), or 15625/519 frames per second. Matroska presentation times use millisecond ticks, so the stored timestamps are rounded by at most 0.5 ms. Use the source frame index for exact alignment.

The manifest records the SHA-256 of each corresponding Full.mp4, checked against its composition audit, plus the first and last source frames, dimensions, frame counts, bit depth, alpha status and archive checksums. Source directories and ranges follow the input selection used by the film compositor. The final films crop, resize and compress the render panels. The masters preserve each complete input image before composition.

## Pixel integrity

All original files are 8-bit RGB PNGs (color type 2) with no alpha channel. Each Matroska file carries one full-range H.264 RGB track encoded by libx264rgb in lossless mode with CRF 0, the veryfast preset and a maximum keyframe interval of 180 frames. FFmpeg reports the decoded planar data as gbrp. The script requests packed rgb24 output. Some consumer video players have limited support for this H.264 profile. Use FFmpeg for pixel-accurate decoding.

Each companion CSV lists the source frame, presentation timestamp in milliseconds and SHA-256 of its RGB samples. The hash covers consecutive red, green and blue bytes from left to right, rows from top to bottom, without row padding or PNG headers. All 18,097 decoded frames matched the original PNG pixel hashes, with 0 mismatches. The first, middle and last frame of every source view were also cross-checked with an independent OpenCV decode.

The restoration preserves all RGB samples and source frame numbers. PNG compression, ancillary chunks and file metadata can differ, so a restored PNG file may have a different file-level hash. The script checks the SHA-256 of each MKV and its CSV before decoding and compares every frame with its original RGB hash.
