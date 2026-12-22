# System identification source supplement

This directory accompanies ten interaction studies. It contains the reconstruction code, numerical kernels, compact model inputs, fitted intermediate results, and extra checks that complete the matching Simulation.zip and Blender.zip releases. The packaged forward solvers remain the supported entry points for simulation.

## Start here

Use Python 3.10 or later and NumPy. Run the following commands from this directory. The default layout is a sibling folder named cases with one folder per case. Every case folder should contain the two original ZIP files. Pass --cards to use another location. No extraction of the full archives is required for these commands.

    python3 restore.py --cards ../cases
    python3 restore.py --cards ../cases --out ../study-work --blender onset plate

The first command verifies the supplement, all 180 file references, the archived control arrays and the rigid meshes and poses. It checks the availability of each listed Blender project. It reads selected archive members and does not verify every byte in the movie or animation caches. The second command creates an editable working copy, reconstructs the object inputs for all eight rigid scenes, and expands hand surfaces and liquid caches only for the selected Blender builds. The output directory must be new. To prepare every supported Blender build, give --blender key plate box spatula onset pour scoop in a single command. Allow approximately 2 GB of temporary disk space for all seven.

Run the verifier with normal Python assertions enabled. Use the extracted case's own README.md to run the forward solver for bread, eggplant, or the liquid phase. To replay any delivered native Blender project, extract its entire Blender.zip first and preserve the relative path of every cache. CASES.csv gives the main project name within each archive.

## Rebuild the rigid models

The following commands use a restored study-work directory. Install NumPy, SciPy, trimesh and MuJoCo. The rebuild was checked on Linux with MuJoCo 3.3.7. The builder writes to deliver/simulator in the working copy.

    cd ../study-work
    python3 common/mj_assets.py
    python3 common/mj_audit.py

To build only one scene, use python3 common/mj_assets.py plate. The full audit expects all eight scenes. The builder recreates MJCF models, visual and collision geometry, trajectory states, engine parameters, and validation results. Keep the case archives for their additional fluid modules, launchers and the combined parameter catalogue. Restored bottle geometry is preferred when available. The historical converter remains in common/mj_bottle_input.py.

The replay uses recorded poses. The passive release starts each model at the first recorded pose with zero generalized velocity. These two experiments answer different questions. A freely released body can fall or slide if it started in the air. A small contact overlap may occur in compliant time stepping. See qa/mj_assets_audit.json in the restored tree for the original checks.

## Rebuild Blender scenes and render one frame

The scene builder uses Blender 4.5 LTS with Alembic support. Run in study-work after preparing the selected cases with --blender. One example uses a fluid scene and the other uses a rigid scene.

    blender -b --factory-startup --python-exit-code 1 -P common/build.py -- onset
    blender -b --factory-startup --python-exit-code 1 -P common/build.py -- plate

Each case receives a project/scene.blend and companion hand caches. Water scenes also receive project/side.blend. The following example assumes this supplement is named sources and is a sibling of study-work. Adjust the path to render_frame.py for a different layout.

    blender -b onset/project/scene.blend --python-exit-code 1 -P ../sources/render_frame.py -- 965 onset_frame.png --samples 8 --scale 50

The render helper uses the saved camera, the source frame number and CPU Cycles. It refuses to overwrite an output image. It can also render a project opened directly from a fully extracted Blender.zip.

## Where to look in the restored layout

| Study | Reconstruction and fitting | Other inputs and checks |
| --- | --- | --- |
| Key ring | key/solve.py, key/geo.py and key/export.py | Key landmarks, hinge motion and the plane fit in key/rig |
| Plate | plate/track.py, plate/fit.py and plate/solve.py | Plane calibration, sliding fit and motion in plate/rig |
| Lunch box | box/fit.py and box/solve.py | Stereo fit and seated lid constraints in box/rig |
| Spatula | spatula/tool.py, dimensions.py, fit.py and solve.py | Tool dimensions and tracked poses in spatula/rig |
| Pour, onset and scoop | Shared vessel geometry, event calibration, conservation and surface construction in onset/flow | Each case has its own scene.json, flow/state.npz, trajectory and per-frame solid and water checks |
| Capped bottle | legacy/cap for cap rotation, landmarks, wrist evidence and screw motion | legacy/fluid and legacy/study/bottle for fluid forcing and contact repair. The original portable experiment lives in Bottle/experiment inside Blender.zip |
| Bread | legacy/bread for the shared rest shape, calibration windows, contact and material code | legacy/study/bread for audits. Bread_project/scripts in Blender.zip contains the portable repair and rebuild workflow |
| Eggplant | legacy/egg for knife fitting, legacy/veg for contact dynamics, legacy/study/obs for cut observations | legacy/study for fracture, contact projection, cut surface export, hand repair and playback checks |

The four rigid fitting scripts share modules from key. Include that directory on the Python import path when inspecting them. The three open-water cases share onset/flow. The original hand projection code lives in common. Key files include registration.py, relax.py, solve.py, tight.py, final.py, grasp.py and the C++ kernels. The common Blender assembly uses build.py, cloth.py and look.py. Parameter compilation is documented by common/catalog.py and legacy/study/parameters. For the published values, use each case's parameters.json and retain its kind, source, confidence and used_in_run fields. Assumed transfer settings do not establish measured material properties.

The original fitting programs are research references. Several expect upstream camera streams, hand reconstruction arrays, tactile data, stereo intermediates, or prior calibration caches. These inputs are intentionally excluded. The reference code alone cannot rerun raw acquisition through identification. Some stages also require OpenCV, PyAV, MCAP, PyYAML, PyTorch, manifold3d or a C++17 compiler with OpenMP. Bread calibration checks the specific upstream header identified by the hash in legacy/bread/compile.py. Its portable forward kernel is already in bread/Simulation.zip. No platform-specific compiled libraries are supplied here.

For the common contact modules on Linux, compile in study-work/common. The projection, mapping and exact queries include their shared implementation by relative path.

    g++ -std=c++17 -O3 -shared -fPIC -fopenmp collide.cpp -o libcollide.so
    g++ -std=c++17 -O3 -shared -fPIC -fopenmp self.cpp -o self2.so
    for k in proj map exact; do g++ -std=c++17 -O3 -shared -fPIC -fopenmp "$k.cpp" -o "$k.so"; done

## Data conventions

- In the eight rigid studies, objects.npz stores body-local vertices and translations in millimetres. For a row vector v, the world point is v @ R.T + P. World +Y is up. Triangle and material indices are zero based. Guard meshes provide extra hand exclusion surfaces and are not visible geometry.
- Simulation.zip stores motion under scene/trajectory.npz. Its object_names array defines the body order. pos_m uses metres, rotation contains 3 by 3 matrices, t uses seconds and frame preserves source indices. The clock in the restored camera.npz contains ids and ns. For the seven new builds it also contains virtual camera transforms and intrinsics. No camera images are supplied.
- The three open-water simulations reuse their archived boundaries.npz and reference.npz. The supplement adds guard geometry and the remaining transport fields, including discharge velocity, arrival rate, free flight time and flow regime. Modelled volumes and inferred flow are simulation outputs. The recorded evidence and fit settings are tracked separately.
- Bread uses a 585-node solid over frames 128 through 1775. Eggplant uses driven cutting and independently evolving pieces over frames 24 through 3893. Their native coordinate conventions and solver assets are defined by their own packaged scripts. The full deforming trajectories remain in the MDD or Alembic caches.

## Inventory and validation

- CASES.csv maps each scene to source frames, body names, simulation controls and the native Blender project. Its round-trip columns compare the sourced object transforms with the values recovered from Simulation.zip.
- ARCHIVES.csv counts members, script files and bytes for all 20 companion archives. REFERENCES.csv maps duplicate content to its existing archive member or a canonical file inside tree. Each entry has a byte count and SHA-256 digest.
- MANIFEST.csv records the size and SHA-256 of each supplied file except the manifest itself. The supplement contains source text and numerical arrays. The data tree omits raw camera media, input archives, trained weights, original sensor packets, machine launchers and compiled binaries.
- ROUNDTRIP.csv compares regenerated and released rigid trajectories, including generalized coordinates and velocities for the complete scenes and isolated models. VERIFICATION.json summarizes the rebuild. All 29 MJCF models passed replay and release checks. The 8 scenes cover 7,657 source frames. All seven eligible Blender scenes were rebuilt, including three side views. Each build checked hand positions and projection at nine frames. One low-resolution CPU frame was rendered as a smoke test. The supplied bread and eggplant controls were checked for coverage here. This verification did not repeat the original full material search or rerender every video.

