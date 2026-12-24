# Arena (season 0, skeleton)

The arena ranks entries per unit: one board for each of the seven policies and one for the full 12-stage chain. A model or a person does not have to solve the whole task to take part. They can enter one stage group and be compared on it.

Season 0 is a skeleton. It runs on the practice model (evidence `surrogate`). The reference settings of that model are published in every skill package, so the ceiling is known and a place on the board carries no weight. What season 0 fixes is the mechanics a season that counts will need.

```bash
cyberstudio arena rules                      # units, rules and known limits
cyberstudio arena board [--unit chain]       # the boards, rebuilt from the entry files
cyberstudio practice --skill cut-tape        # practice first
cyberstudio arena submit --unit cut-tape --author <name> [--agent-model <model>]
cyberstudio arena verify <entry.json>        # score an entry file again and compare
cyberstudio arena add <entry.json>           # put someone else's entry file on this machine's board
```

The same is available to an agent (`get_arena`, `submit_to_arena`), over HTTP (`GET /api/arena`, `POST /api/arena/submit`) and as a page at `/arena`.

## Units

| Unit | Kind | Trials | Starts from |
|---|---|---|---|
| `cut-tape` | policy | 1536 | the demonstrated start |
| `open-box`, `lift-box`, `pour-parts`, `tidy-up`, `glue-base`, `assemble-tree` | policy | 1536 | what the previous policy leaves behind |
| `chain` | all 12 stages, no reset | 512 | a randomized start (a fixed-start result is shown next to it) |

## Rules

1. **The environment scores, not the submitter.** Every score on a board is recomputed from the entry's own settings each time the board is built. A score written in an entry file is never used.
2. **Nobody picks the evaluation seed.** It is derived from the season and the entry's settings, so the same settings always get the same trials.
3. **Real hand-offs.** A policy starts from what the previous policy actually leaves behind. The chain is ranked on randomized starts with no reset.
4. **Listed once.** A second entry with identical settings is refused, whoever submits it.
5. **One evidence level per board.** Practice-model scores and physics evaluations are never ranked together.
6. **Noise is a tie.** Each row shows its 95% noise band. A gap smaller than the noise is marked as tied with the leader.
7. **Attribution is declared.** Author and directing model are shown as the submitter declared them. The arena does not check them.

## Entry file (`cyberstudio.arena-entry/v1`)

```json
{
  "schema": "cyberstudio.arena-entry/v1",
  "season": "s0",
  "unit": "cut-tape",
  "evidence": "surrogate",
  "params": [0.6, 0.5, 0.7, 0.65, 0.55, 0.6],
  "author": { "name": "alice", "declared": true },
  "agent": { "via": "mcp", "client": "some-client", "client_version": "1.2", "model": "some-model", "declared": true },
  "entry_id": "ec5ef43e607d589c",
  "score": { "success_rate_pct": 100.0, "successes": 1536, "trials": 1536, "noise_pp": 0.1, "start": "actual hand-off", "rerun": true },
  "env_sha256": "<hash of the practice model, the arena code, the season and the hub>",
  "submitted_utc": "2026-12-21T23:50:06Z"
}
```

- What decides the score and the identity is `season`, `unit`, `evidence` and the settings: six `params` for a policy, or `policies` with six numbers for each of the seven policies for the chain. Each number is between 0 and 1.
- `entry_id` is a hash of exactly those fields. Author and agent are left out on purpose, so the same settings cannot be listed twice under two names.
- `score` and `env_sha256` record what the environment computed where the entry was made. `cyberstudio arena verify` recomputes the score and reports any field that differs. The board always shows the recomputed score and flags an entry whose stated score differs.
- Entries on this machine are stored in `$CYBERSTUDIO_HOME/arena/s0/entries/`. The 32 bundled baselines (four per unit: practice, published reference, short practice, untrained) carry settings only.

## Physics entries

```bash
cyberstudio arena submit --unit cut-tape --physics-log eval.log --checkpoint <name> --author <name>
```

A physics entry carries the output of CyberMimic's `eval_track.py` and the name of the evaluated checkpoint. It goes on the `policy_evaluation` board of its unit and is marked "parsed from a log, not re-run". It is accepted only for a unit whose skill has a physics task (`cut-tape`, `open-box`), and not for `chain`, because no physics task covers all 12 stages yet. No physics entry exists today.

## The board of the physics level

The physics level (`cyberstudio play`, evidence `physics_rollout`) has a board of its own. It is not a unit of season 0 and is never ranked with the boards above.

```bash
cyberstudio play submit policy.json --author <name> [--agent-model <model>]
cyberstudio play board
```

- An entry is a policy written as data (`cyberstudio.play-entry/v1`). A policy written as code cannot be entered.
- The board plays every entry again on the machine it runs on: 12 starts drawn from a seed derived from the policy, at each of the seven fingertip frictions. A score cannot be typed in, and the nine public starts of the level cannot be learned by heart.
- A row is marked as tied with the leader when the gap between them is inside the sampling noise of both.
- The same policy is listed once.
- It has the limits of season 0: it runs on your machine, the draw is reproducible, and resubmitting slightly different policies can mine the noise. Author and model are declared.

The same is available to an agent (`get_physics_board`, `submit_physics_policy`), over HTTP (`GET /api/play/board`, `POST /api/play/submit`) and on the page at `/play`.

## Known limits

- **Season 0 has no ranking weight.** The best settings are public. On most single-policy boards the practice and reference baselines both reach 100%.
- **Noise can be mined.** The arena runs entirely on your machine and is fully reproducible, so resubmitting slightly different settings can find a lucky draw. Rankings that count need a hosted arena that re-scores with held-back seeds.
- **No contact-level rules yet.** A rule such as "a tipped carton does not count as opened" needs physics contact logs. It is planned with physics evaluation.
- **Physics entries are not re-run.** The score is parsed from the log inside the entry.
- **The model board is a placeholder.** On the practice model a directing model changes a score only through the settings it chose.
- **Author and model are not checked.** Signing is planned with the hosted arena.

## What comes next

| When | What |
|---|---|
| With physics evaluation | Real physics entries, contact-level success rules, entries re-run by the arena |
| Hosted arena | Held-back seeds, a submission limit per author, signed attribution |
| Season 1 | The first season with ranking weight, on physics evidence only |
