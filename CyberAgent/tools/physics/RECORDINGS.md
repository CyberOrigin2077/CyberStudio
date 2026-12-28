# Synchronized human recordings

These 30 recordings pair human observations with sampled 3D motion.
The archive is independent of the Apollo CyberHand benchmark and is
excluded from its wheel and from the input discovery path.

From `CyberAgent`, start the static viewer on loopback with

```bash
python -m http.server 8047 --bind 127.0.0.1 --directory cyberstudio/web
```

Open [the recordings](http://127.0.0.1:8047/recordings.html) or link to
[a specific take](http://127.0.0.1:8047/recordings.html?group=kitchen&take=164907).
Drag on the right to orbit, Shift-drag to pan and scroll to zoom.
Grip follows the recorded hand. Both panes use the media clock. The MP4
download keeps the original composite layout. That video is also the
fallback when 3D playback is unavailable.

The regular Git files are sufficient for playback. Separate downloadable
object archives, Blender projects and scene bundles use Git LFS. To check
those downloads and their digests as well, run `git lfs pull` and then
`python tools/physics/check_recordings.py` in an LFS-enabled checkout.
See [NOTICE](../../../NOTICE) for the restrictions on recorded media.

## Archive format

Each `motion/<group>/<take>.bin` file contains gzip data. Serve it as a binary file without a Content-Encoding header. On inflation its first four bytes contain the little-endian length of a space-padded UTF-8 JSON header. The remaining bytes store four-byte-aligned little-endian arrays. An array descriptor contains the relative byte offset, element count and dtype. Units are metres with Y up. Matrices are column-major. Static meshes can reference a GLB. Fixed-topology meshes can store all frames of positions with shared indices. Variable-topology surfaces have a mesh per sample, or null when absent. Quantized positions use origin plus scale times the unsigned coordinate.

## Chopstick contact fit

The scene covers camera frames 340–639, with transfer contact at 434–567 inclusive. Wrist, palm and finger roots retain their captured positions. The finger fit pairs thumb and index with one shaft, thumb and middle finger with the other. The 3D player uses the 4,631-vertex right glove evaluated in Blender, quantized for delivery. The nominal pad clearance is 0.15 mm. The approach includes a slightly larger clearance on the middle finger. Scene ZIP contains the original observations, the fitted poses, replay scripts and sampled collision checks. These are fitted contacts with inverse dynamics. The tactile data do not provide an independent measurement of grip force.
