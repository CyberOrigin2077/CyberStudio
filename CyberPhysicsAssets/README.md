# CyberPhysics · Physical parameter identification

Ten everyday interactions pair recorded observations with simulated motion. Start with the [105-second film](film/CyberPhysics_10_Film.mp4) or the [smaller preview](film/Preview.mp4). Open [index.html](index.html) from a local checkout to step through the individual studies. Each card includes a ten-second highlight and a full take, with both eye cameras, both wrist cameras, normalized tactile traces and task metrics. The four liquid studies include an additional simulation view.

## Get the files

This asset branch uses Git LFS. Access requires read permission to the private CyberStudio repository. To download just the water pouring study, run the following commands with Git LFS installed. The first two Git commands keep the other large files as pointers.

```sh
git lfs install
GIT_LFS_SKIP_SMUDGE=1 git clone --filter=blob:none --single-branch --branch gitlarge --sparse https://github.com/CyberOrigin2077/CyberStudio.git CyberStudio-physics
cd CyberStudio-physics
GIT_LFS_SKIP_SMUDGE=1 git sparse-checkout set CyberPhysicsAssets
git lfs pull --include="CyberPhysicsAssets/cases/pour/**" --exclude=""
cd CyberPhysicsAssets
python3 verify.py cases/pour
```

From the CyberPhysicsAssets directory, use the following commands to retrieve all ten studies and verify the entire export. For a smaller download, replace the include path with `CyberPhysicsAssets/film/**` or `CyberPhysicsAssets/cases/bread/**` and pass the matching relative folder to the verifier.

```sh
git lfs pull --include="CyberPhysicsAssets/**" --exclude=""
python3 verify.py
```

## Case files

Open an object folder for compact, portable object exports. The whole-scene simulation bundles contain the meshes, collision models, constraints, solver inputs, trajectories and case-specific liquid or deformable data. The physical parameter files record units, origin, confidence and usage. [catalog.csv](catalog.csv) lists frame ranges, counts by evidence type and the main Blender path.

| Study | Full take | Downloads | Objects and data |
|---|---:|---|---|
| 01 · [Water pouring](cases/pour/) | 57.13 s | [Simulation](cases/pour/Simulation.zip) · [Blender](cases/pour/Blender.zip) · [Full MP4](cases/pour/Full.mp4) · [10 s](cases/pour/Highlight.mp4) | [Objects](cases/pour/objects/) · [Parameters](cases/pour/parameters.json) · [Timeline](cases/pour/timeline.csv) |
| 02 · [Pour onset](cases/onset/) | 37.07 s | [Simulation](cases/onset/Simulation.zip) · [Blender](cases/onset/Blender.zip) · [Full MP4](cases/onset/Full.mp4) · [10 s](cases/onset/Highlight.mp4) | [Objects](cases/onset/objects/) · [Parameters](cases/onset/parameters.json) · [Timeline](cases/onset/timeline.csv) |
| 03 · [Water scooping](cases/scoop/) | 36.74 s | [Simulation](cases/scoop/Simulation.zip) · [Blender](cases/scoop/Blender.zip) · [Full MP4](cases/scoop/Full.mp4) · [10 s](cases/scoop/Highlight.mp4) | [Objects](cases/scoop/objects/) · [Parameters](cases/scoop/parameters.json) · [Timeline](cases/scoop/timeline.csv) |
| 04 · [Bottle cap twisting](cases/bottle/) | 32.55 s | [Simulation](cases/bottle/Simulation.zip) · [Blender](cases/bottle/Blender.zip) · [Full MP4](cases/bottle/Full.mp4) · [10 s](cases/bottle/Highlight.mp4) | [Objects](cases/bottle/objects/) · [Parameters](cases/bottle/parameters.json) · [Timeline](cases/bottle/timeline.csv) |
| 05 · [Key selection](cases/key/) | 18.60 s | [Simulation](cases/key/Simulation.zip) · [Blender](cases/key/Blender.zip) · [Full MP4](cases/key/Full.mp4) · [10 s](cases/key/Highlight.mp4) | [Objects](cases/key/objects/) · [Parameters](cases/key/parameters.json) · [Timeline](cases/key/timeline.csv) |
| 06 · [Lunch box opening](cases/box/) | 26.94 s | [Simulation](cases/box/Simulation.zip) · [Blender](cases/box/Blender.zip) · [Full MP4](cases/box/Full.mp4) · [10 s](cases/box/Highlight.mp4) | [Objects](cases/box/objects/) · [Parameters](cases/box/parameters.json) · [Timeline](cases/box/timeline.csv) |
| 07 · [Spatula lift](cases/spatula/) | 19.07 s | [Simulation](cases/spatula/Simulation.zip) · [Blender](cases/spatula/Blender.zip) · [Full MP4](cases/spatula/Full.mp4) · [10 s](cases/spatula/Highlight.mp4) | [Objects](cases/spatula/objects/) · [Parameters](cases/spatula/parameters.json) · [Timeline](cases/spatula/timeline.csv) |
| 08 · [Plate sliding](cases/plate/) | 26.24 s | [Simulation](cases/plate/Simulation.zip) · [Blender](cases/plate/Blender.zip) · [Full MP4](cases/plate/Full.mp4) · [10 s](cases/plate/Highlight.mp4) | [Objects](cases/plate/objects/) · [Parameters](cases/plate/parameters.json) · [Timeline](cases/plate/timeline.csv) |
| 09 · [Bread compression](cases/bread/) | 54.74 s | [Simulation](cases/bread/Simulation.zip) · [Blender](cases/bread/Blender.zip) · [Full MP4](cases/bread/Full.mp4) · [10 s](cases/bread/Highlight.mp4) | [Objects](cases/bread/objects/) · [Parameters](cases/bread/parameters.json) · [Timeline](cases/bread/timeline.csv) |
| 10 · [Eggplant slicing](cases/eggplant/) | 128.55 s | [Simulation](cases/eggplant/Simulation.zip) · [Blender](cases/eggplant/Blender.zip) · [Full MP4](cases/eggplant/Full.mp4) · [10 s](cases/eggplant/Highlight.mp4) | [Objects](cases/eggplant/objects/) · [Parameters](cases/eggplant/parameters.json) · [Timeline](cases/eggplant/timeline.csv) |

## Replay a study

Extract the complete Simulation.zip and enter the folder containing demo.py. In a Python 3.10 or 3.11 environment, run the following commands.

```sh
python3 -m pip install -r requirements.txt
python3 demo.py --verify --steps 20
```

The rigid scenes use MuJoCo 3.3.7. Bread and the bottle particle solver require a C++17 compiler. Eggplant uses SciPy and manifold3d 4.0.0. Rebuilding liquid surfaces for pouring, onset and scooping also requires a C++17 compiler and manifold3d. See the instructions inside the selected archive for additional options.

Extract the complete Blender.zip before opening a scene. Preserve the relative paths of the hand, liquid and deformation caches. The [project list](sources/CASES.csv) gives the main project within each archive. The four liquid cases have a second .blend for the side view. Blender 4.5.16 LTS was used for the portability checks.

The [source supplement](sources/README.md) contains the reconstruction scripts, numerical kernels, model inputs, fitting results and additional checks. It resolves 180 shared inputs from the per-case packages. The scripts can recover the rigid poses and rebuild seven studio scenes. Bread and eggplant include their recorded controls and forward models. Their original material fitting was not repeated during packaging.

## Restore full-resolution render frames

The [render archive](renders/README.md) contains 10 main views and 4 side views. RGB-lossless H.264 brought 27.425 GB of PNGs down to 6.748 GB. Each of the 18,097 decoded frames matches the original RGB hash. The PNG container, compression and optional metadata may differ. Source frame numbers are preserved.

```sh
python3 renders/restore.py --list
python3 renders/restore.py --scene bottle --view side --first 116 --last 120 --output restored
```

Use [the film project](film/README.md) to edit the timeline, title sequence or original music. Rebuilding the film uses the main render tracks.

## Reading the evidence

* All 939 run records are labeled by origin. There are 27 measurements, 62 fits, 345 derived quantities, 226 priors and 279 numerical settings. Extra transfer assumptions are kept in a separate array. A fitted quantity can have multiple plausible values.
* The timelines preserve source indices at 15,625 / 519 frames per second. Each highlight presents 300 consecutive frames at 30 fps. The tactile signals are relative within each recording and have no force calibration. Empty cells indicate missing data. In the eggplant take, wrist synchronization is approximate. The first 11 left and 10 right wrist images and the first 12 left and 11 right tactile samples are missing.
* Liquid flow and volume can be inferred. The liquid follows the prescribed rigid motion without returning forces to the vessel. The deformable examples use observation-driven loading and prescribed cutting interfaces where applicable. Some Blender caches include additional geometry corrections.
* The [asset audit](verification/asset_audit.json) covers 20 archives, 10 example runs, 29 MuJoCo models and 14 Blender projects. Checks on recorded frames do not establish continuous collision clearance. A separate free-motion test reached 0.492 mm overlap in the scooping scene.
* The [film audit](verification/film-audit.json) records the full decode and frame checks. This export covers the processed studies and selected editorial camera views. The original raw acquisition archives and machine-specific environments are excluded.
