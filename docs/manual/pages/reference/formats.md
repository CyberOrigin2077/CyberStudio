---
summary: The files CyberStudio reads and writes, the schema each one carries, and where a body keeps its own.
note: The files it reads and writes, and their schemas
nav: Files and formats
kind: reference
source: docs/IN_DEPTH.md
---
# Files and formats

Every file CyberStudio writes carries a schema name and a version, such as `cyberstudio.arena-entry/v1`, so that a file can be told from one of another kind and from an older one. A file that does not validate is not used, and the program says which one.

## Where files are kept

Everything a user owns is under the home folder of this copy: `~/.cyberstudio` by default, or the folder named by `CYBERSTUDIO_HOME`.

```text
~/.cyberstudio/
├── workspaces/<body>/         one folder per body
├── arena/<season>/entries/    the entries made on this machine
├── play/                      runs, certificates, attempts and tasks of the physics level
├── real_eval_queue/           local tickets. Nothing in it is sent anywhere
├── mcp/                       which AI apps said hello to this copy
└── events.jsonl               what was done on the first screen of this machine
```

<!-- include: docs/IN_DEPTH.md#data-contracts -->

## Files of a body

<!-- include: CyberAgent/README.md#files-of-a-body noheading -->

## Data contracts, in detail

<!-- include: docs/ARCHITECTURE.md#data-contracts noheading -->

## Where things are stored

<!-- include: docs/ARCHITECTURE.md#where-things-are-stored noheading -->

## Related formats

| Format | Described in |
|---|---|
| Skill package, `cyberstudio.skill/v1`, and teacher reference, `cyberstudio.ref/v1` | [Skill packages](../modules/skill-packages.md) |
| Arena entry, `cyberstudio.arena-entry/v1` | [Arena](../modules/arena.md#entry-file-cyberstudioarena-entryv1) |
| A policy for the physics level | [`cyberstudio.play.policy`](python/cyberstudio.play.policy.md) and `cyberstudio play --help` |
| An event of the first screen | [Events](events.md) |
