---
summary: Turn every screen into plain files that any host can serve, and see exactly what the copy can and cannot do.
note: Laptop · 5 min · every screen as plain files
nav: 7 · Build the static copy
time: 5 minutes
needs: A checkout of the repository
evidence: Recordings of simulations that were made when the copy was built
kind: tutorial
---
# Build the static copy

The public demo is not a server. It is a folder of files, built from the same screens the local app serves. This tutorial builds that folder on your machine, so you can host the screens anywhere and know what a visitor of such a copy gets.

## Step 1 · Build and serve it

From the `CyberAgent` folder of a checkout:

```bash
python3 packaging/pages.py --out /tmp/cyberstudio-site --serve 8080
```

Open `http://127.0.0.1:8080/`. You see the Pipeline screen, and from it every screen of the flow, the first screen at `/try/` and the level at `/play/`. This manual is in the copy too, at `/manual/`, and the **Docs** button of a screen opens it.

| Option | What it does |
|---|---|
| `--out <folder>` | Where the copy is written. The folder is replaced. Left out, it is `dist/pages` |
| `--base /CyberStudio` | The path the host serves the copy under. Leave it out for the root of a host |
| `--serve <port>` | Serve the copy on this port after building it |
| `--events <address>` | Where the first screen sends its events. Left out, the copy sends nothing |
| `--no-manual` | Leave the manual out of the copy |

## Step 2 · See what the copy answers with

The local app answers some addresses with a program, for example `/api/flow` and `/api/play/level`. The copy has no program. When it is built, each of those addresses is asked once from an app on an empty home folder, and the answer is written as a file. A small script added to every screen sends the page to that file.

So the copy shows what was true on the machine that built it, at the moment it was built.

## Step 3 · Find what it cannot do

Open `/try/` in the copy and look for the differences from the local app:

| In the local app | In the static copy |
|---|---|
| A grip can be run again on this machine | It replays the rollouts that were recorded. Nothing is computed, and the page says `RECORDED SIMULATION` |
| A search can try inside a budget | The card is not there. The page says that nothing can try on its own here |
| The workspace, the teacher replay and the arena | Not in the copy, because they change a body on disk |
| The MCP address and every other address that runs a program | Not in the copy. A static host only hands out files |
| A link to a challenge may open on this machine only | A link is the address of the copy, and opens in any browser |

The object scenes are the exception: their rigid bodies are stepped in the browser by MuJoCo WebAssembly, so they move in the copy too.

## Step 4 · Publish it, if you want

The folder is plain files. Any static host serves it. In this repository a workflow builds the copy and publishes it to GitHub Pages on every push to `main` that touches `CyberAgent/` or what the manual is built from.

If you serve it under a path, build it with that path:

```bash
python3 packaging/pages.py --base /my-path --out ./site
```

## What this showed, and what it did not

It showed that every screen can be served without a program behind it, and where that stops. A static copy is a recording of the screens. It proves nothing by itself: the way to check a number is still `cyberstudio verify` on a machine that runs the simulation.

You have reached the end of the tutorials. From here, read a [module guide](../modules/index.md), or look something up in the [reference](../reference/index.md).
