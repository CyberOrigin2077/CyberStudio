# CyberHand-Bench local leaderboard

**Challenges → CyberHand-Bench** compares policies on 60 published simulation layouts per task. The overall board runs a single policy on all 300 layouts and gives each task equal weight. Scoring follows [cyberdex-timed-v1](https://huggingface.co/datasets/4agi/CyberHand-Bench/blob/47c1979e608a9a4300ca574c08d28585fc659b06/evaluation/PROTOCOL.md). These scores describe performance on known layouts.

## Run a policy

Select a task and choose **Try with my Codex**. The local app checks Codex, shows the account's model and asks for a one-session budget of one to three rounds. The task, a public initial observation and summaries of measured attempts go to the model service. A read-only Codex thread drafts an act(obs) function. Each draft runs in an offline policy container with an independent physics judge. The chart shows sampled contact forces from that attempt. Expand the verdict to inspect the failed checks.

Choose a round to enter and confirm the separate 60-layout evaluation. Closing the page does not stop that background run. The app never submits practice automatically. One task can be entered from the browser. Use the CLI with one policy covering all five tasks for the overall board.

**Manual entry** retains the copy-and-paste prompt for an external Codex chat. This option does not start a model from the browser. For a group comparison, use the same host, protocol and worker image for all entries. Players can exchange the downloaded single-file policies and run the entry command below on the common machine, with a different name for each player. Treat downloaded policies as untrusted and use the isolated runner. Do not execute them directly. The board is local and names are self-declared.

### Practice replays

The optional video uses the case model and a sample of the policy's own observed poses. It is independent of grading. Heat and liquid quantities come from the evaluator, not the rendering. Each frame represents about 0.1 seconds. For video, install ffmpeg with libx264, and configure two Python 3.11+ environments with working OpenGL, NumPy and MuJoCo. Set `CYBERSTUDIO_REPLAY_PYTHON316` for 3.16.0 (A1) and `CYBERSTUDIO_REPLAY_PYTHON317` for 3.17.0 (A2 through A5). Use full paths to the respective Python executables and set them before starting the web server. A missing renderer leaves the measured result and charts available.

### CLI and external Codex

To run the same steps manually, work from the repository root. Use the same `CYBERSTUDIO_HOME` as the server. Replace the example path with the file printed by `init`.

```sh
python3 CyberAgent/tools/handbench.py init A2
# Edit act(obs) in the new policy.py. The initial hold policy is expected to fail.
POLICY=/path/to/policy.py
python3 CyberAgent/tools/handbench.py try A2 --policy "$POLICY"
python3 CyberAgent/tools/handbench.py enter A2 --policy "$POLICY" --name MyPolicy --background
python3 CyberAgent/tools/handbench.py board A2
```

A practice trial has no rank. Use `all` for the overall board. The runner snapshots a single Python file up to 8 MiB. A fresh offline policy container receives observations over JSON Lines and returns 74-dimensional actions. The evaluator runs separately and writes the receipts. Every layout must have a receipt for a score. Exact demonstration replays earn no points. Invalid actions and policy timeouts count as failures. For interrupted evaluations use the resume prompt or `python3 CyberAgent/tools/handbench.py resume SUBMISSION --background` with the original snapshot.

## Prepare a worker once

Use a Linux or macOS host with Python 3.9+, the repository checkout, and a running local Docker engine with Linux amd64 support. Make the snapshot and runtime locations available as Docker bind mounts. Allow at least 6 GiB of VM memory and ample disk space for the expanded models and runtime. For the optional video and trajectory viewer, follow [the viewer setup](handbench.md).

1. Obtain [the pinned release](https://huggingface.co/datasets/4agi/CyberHand-Bench/tree/47c1979e608a9a4300ca574c08d28585fc659b06) in a writable directory outside Git. Include `evaluation/**` (including `assets.zip`), `metadata/evaluation.json`, and the five sample Parquets listed there. Keep regular files in the snapshot, as the upstream verifier rejects symlinks. A separate viewer snapshot containing `data/` can supply the Parquets via `--dataset`.
2. Set paths and prepare a trusted worker image and wheels. Skip the image build or wheel download when these already exist locally. Only these preparation commands require network access.

```sh
export CYBERSTUDIO_HOME="$HOME/.cyberstudio-local"
SNAPSHOT=/path/to/CyberHand-Bench
WHEELS="$CYBERSTUDIO_HOME/wheels"
IMAGE=cyberdex-worker:1.0.0
mkdir -p "$WHEELS"

docker build --platform linux/amd64 -t "$IMAGE" - < "$SNAPSHOT/evaluation/tools/Dockerfile"
docker run --rm --platform linux/amd64 --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$SNAPSHOT/evaluation/requirements.txt:/requirements.txt:ro" \
  -v "$WHEELS:/wheels" "$IMAGE" bash -ec '
    python3.11 -m pip download --only-binary=:all: -d /wheels -r /requirements.txt
    for v in 3.16.0 3.17.0; do
      python3.11 -m pip download --no-deps --only-binary=:all: -d /wheels "mujoco==$v"
    done'
```

3. Run setup and launch the web server. Setup uses the upstream installer with networking disabled, verifies the evaluator files, checks the worker math and scoring rules, tests NumPy in the policy container, and replays one official layout per task. This can take several minutes. It writes `$CYBERSTUDIO_HOME/handbench/operator.json` only after all checks succeed.

```sh
python3 CyberAgent/tools/setup_handboard.py "$SNAPSHOT" --image "$IMAGE" --wheels "$WHEELS"
python3 CyberAgent/run.py run
```

Keep the same environment variable in future terminals. If your Docker engine uses a separate Unix socket, pass its filesystem path via `--socket` and optionally use `--docker-config` for its client configuration directory. The runner stores the inspected image ID, so keep that image installed. Its policy container needs read access to the runtime's `base/` directory.

Use `--runtime /path/to/runtime` in place of `--wheels` to reuse a trusted runtime installed at the container path `/runtime`, with the same image and extracted snapshot. To validate existing per-sample `CASE_ID.jsonl` files from the same worker, add `--checks /path/to/checks`. This option checks the recorded outcomes, identities and digests without running fresh physics. Never use participant-supplied reports. Use `--replace` to switch an existing operator profile after validation. Previous run directories remain on disk.

## Limits

This local preview trusts the machine owner. Keep the operator profile, data, runtimes and submissions outside version control. The five sample replays are a smoke test. Before public hosting, run the [full upstream regression](https://huggingface.co/datasets/4agi/CyberHand-Bench/blob/47c1979e608a9a4300ca574c08d28585fc659b06/evaluation/README.md) on the target workers and provide server-side isolation, authentication, quotas and protected storage. A generalization score requires separate private layouts.
