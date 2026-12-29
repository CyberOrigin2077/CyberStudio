# CyberHand-Bench local viewer

The five task descriptions and scoring criteria are available under **Challenges → Mimic**. Videos, synchronized signals and downloads are optional. CyberStudio only reads these files locally. The source link opens Hugging Face when selected.

For new policies and local scores, see [Set up the known-layout leaderboard](handboard.md). The evaluation 1.0.0 snapshot retains the demonstration index, previews and trajectories used by this viewer.

## Prepare a local snapshot

1. Obtain the [4agi/CyberHand-Bench v0.3-rc snapshot](https://huggingface.co/datasets/4agi/CyberHand-Bench/tree/4c51c9c4fc1139f383765889ee359e95254c2f6f) as a complete local dataset. Keep the original `metadata/`, `schema/`, `videos/` and `data/` folders. This release contains 300 selected simulation demonstrations and one video per task.
2. Install FFmpeg and make its `ffmpeg` executable available on your PATH. Install NumPy and PyArrow in the Python environment used for the one-time import. These packages are optional for serving the viewer.
3. From the repository root, set the dataset path and run the importer.

```sh
export CYBERSTUDIO_BENCH_DIR="/path/to/CyberHand-Bench"
python3 -m pip install numpy pyarrow
python3 CyberAgent/tools/prepare_handbench.py
python3 CyberAgent/run.py run
```

Keep the variable set in the terminal that starts CyberStudio. Open **Mimic → CyberHand-Bench**, or visit `/mimic/bench?task=A4` on your local server. If the server is already using this directory, select **Check again** after import.

The importer verifies the pinned index and preview metadata, checks each trajectory and video hash, then writes the catalogue, 300 signal files and five poster images to `$CYBERSTUDIO_BENCH_DIR/web/assets/hand-bench/`. It leaves the source files unchanged. Use a writable snapshot outside the Git checkout. To update a different dataset copy, select that directory and rerun the importer.

## Paths and compatibility

Without `CYBERSTUDIO_BENCH_DIR`, both tools use `../bench` relative to the **repository root**. Legacy previews may also read existing generated files in `CyberAgent/cyberstudio/web/assets/hand-bench/` when no directory was configured. The importer never writes into the application package by default.

The static site provides task descriptions and setup guidance. The local Python server supplies the data endpoints. A missing snapshot leaves the rest of CyberStudio available.
