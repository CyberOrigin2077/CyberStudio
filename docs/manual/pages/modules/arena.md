---
screen: /arena
summary: Boards that the environment scores. Season 0 runs on the practice model, tests the mechanics and carries no ranking weight.
note: Boards that the environment scores
nav: Arena
kind: guide
source: docs/ARENA.md
---
# Arena

In the arena you do not submit a score. You enter settings or a policy, and the environment scores them, with seeds you did not choose. A gap smaller than the sampling noise is a tie, and the board says so.

> [!IMPORTANT]
> Season 0 is a skeleton. It runs on the practice model, its best settings are published in each skill package, and most single-policy boards reach 100%. It tests the pipeline and nothing else. The physics board is empty.

The tutorial [Practice, verify, enter the arena](../tutorials/practice-and-verify.md) enters the chain board once.

<!-- include: docs/ARENA.md noheading -->

## In the package

| Where | What |
|---|---|
| [`cyberstudio.arena`](../reference/python/cyberstudio.arena.md) | The season, the units, scoring, ties and the entry file |
| [`cyberstudio.play.board`](../reference/python/cyberstudio.play.board.md) | The board of the physics level: every entry is played again on this machine |
| [`cyberstudio.play.public`](../reference/python/cyberstudio.play.public.md) | The mechanics of one public board. That board is not open yet |
| `cyberstudio/web/arena.html` | The Arena screen, at `/arena` |

Commands: [`cyberstudio arena`](../reference/cli.md#cyberstudio-arena). Tools: [`get_arena`](../reference/mcp.md#get_arena) and [`submit_to_arena`](../reference/mcp.md#submit_to_arena).
