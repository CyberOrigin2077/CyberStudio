# Synchronized 3D recordings

Run `git lfs pull` before serving or packaging this checkout. Object archives, Blender projects and scene bundles in the three catalogs use Git LFS. The playback files themselves are ordinary Git blobs. Run `python tools/physics/check_recordings.py` from the CyberAgent directory to check the motion buffers, model paths and download digests.

Open `/physics/recordings?object=ivory-chopstick&view=recording&take=164907`. Drag on the right to orbit, Shift-drag to pan and scroll to zoom. Grip follows the hand. The transport controls affect both panes. The MP4 download retains the original composite layout. A browser without WebGL or gzip stream support uses that composite as a fallback.

The left pane crops the sensor views and tactile plot from the recording. Its media clock also selects a 3D sample and any available fill history. Short clips from the library include a real-time pass and a 4× slow replay. The 3D pane replays exported poses and surface meshes. Live object interaction runs separately.

## Archive format

Each `motion/<group>/<take>.bin` file contains gzip data. Serve it as a binary file without a Content-Encoding header. On inflation its first four bytes contain the little-endian length of a space-padded UTF-8 JSON header. The remaining bytes store four-byte-aligned little-endian arrays. An array descriptor contains the relative byte offset, element count and dtype. Units are metres with Y up. Matrices are column-major. Static meshes can reference a GLB. Fixed-topology meshes can store all frames of positions with shared indices. Variable-topology surfaces have a mesh per sample, or null when absent. Quantized positions use origin plus scale times the unsigned coordinate.

## Chopstick contact fit

The scene covers camera frames 340–639, with transfer contact at 434–567 inclusive. Wrist, palm and finger roots retain their captured positions. The finger fit pairs thumb and index with one shaft, thumb and middle finger with the other. The 3D player uses the 4,631-vertex right glove evaluated in Blender, quantized for delivery. The nominal pad clearance is 0.15 mm. The approach includes a slightly larger clearance on the middle finger. Scene ZIP contains the original observations, the fitted poses, replay scripts and sampled collision checks. These are fitted contacts with inverse dynamics. The tactile data do not provide an independent measurement of grip force.
