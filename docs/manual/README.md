# The CyberStudio manual

A static site with tutorials, module guides and a reference, built from the files of this repository. It is published with the static copy of the screens: **https://cyberorigin2077.github.io/CyberStudio/manual/**

![The first page of the manual: three steps from a real recording through simulation to a real hand, then every page of the manual in one tree with a short note after each](../readme/manual.jpg)

```bash
python3 docs/manual/build.py                 # writes docs/manual/_site
python3 docs/manual/build.py --serve 8830    # the same, then served on http://127.0.0.1:8830/
python3 docs/manual/build.py --check         # exit 1 when a page names something that is not there
```

It needs Python 3.9 or newer and nothing else. `numpy` and `mujoco` are not needed to build it.

## Three ways it is built

| Built as | Command | What changes |
|---|---|---|
| A site of its own | `build.py` | The header links to the live demo. A page names a screen and does not link to it |
| A folder of the local app | `build.py --app ../` | The header says **Open the Studio**. A tutorial or a guide that is about one screen gets a button that opens it, and a screen named in the text, such as `/pinch`, is a link |
| A folder of the static copy | `build.py --app ../ --static --without /workspace,/replay,/arena` | The same, with screens addressed as folders (`/pinch/`). A screen the copy does not have is named as one that opens in the local app only |

You rarely run the second and third by hand:

- **The local app** serves the manual at `/manual/`. Started from a checkout, it builds the manual the first time a page is asked for, into a folder of its own under the system's temporary folder, and builds it again when a file it is made from has changed. `CYBERSTUDIO_MANUAL=<folder>` serves a copy you built yourself. An app with neither answers `/manual/` with a page that links to the same page of the manual online.
- **The static copy** (`CyberAgent/packaging/pages.py`) builds the manual into its `manual/` folder. `--no-manual` leaves it out.

Every screen of the app has a **Docs** button that opens the page about that screen.

## How it is put together

| Part | Where it comes from |
|---|---|
| Get started, tutorials, milestones | Written by hand, in `pages/`. Every command in a tutorial was run, and its output is copied from that run |
| Module guides, status, architecture, tests, questions | A short page in `pages/` that pulls sections of `README.md`, `MILESTONES.md` and `docs/*.md` in with `<!-- include: FILE#heading -->`, so the manual and those files cannot drift apart |
| MCP tools, command line, events, Python package | Written from the code when the manual is built, with `<!-- generate: NAME -->` |
| HTTP addresses | Written by hand, and checked against `server.py` when the manual is built |

`manual.json` lists the pages in order, says in one line what each part is for, groups the MCP tools, and names the headings of repository files that the manual answers with a page of its own. `theme/` holds the one style sheet and the one script. The site uses the fonts and the mark of the package, and loads nothing from another host.

## Structure as a tree

Anything that is a structure is drawn the same way: one line per thing, with a short note at the end of the line.

````markdown
```tree
[**Tutorials**](tutorials/index.md)  Do one small thing from start to end
  [Score a policy](tutorials/first-policy.md)  Laptop · 10 min
  [Connect an AI agent](tutorials/connect-agent.md)  Laptop · 10 min
```
````

Two spaces deeper is one level down. What follows two or more spaces after the name is the note. Both may hold links, `code` and **bold**. A listing drawn with `├──` and `└──` in a `text` block, such as a folder of files, is drawn as the same tree, so the files of the repository do not have to change.

`<!-- generate: map -->` writes the whole manual as one tree from `manual.json` and the `note` of each page, and `<!-- generate: map part=Reference -->` writes one part of it. The first page and the index of each part use it, so a page that is added shows up there by itself. The indexes of the MCP tools, the command line, the HTTP addresses and the Python package are trees too.

## Adding a page

1. Write `pages/<part>/<name>.md`. The first `# heading` is the title. The lines between `---` at the top may give `summary`, `note`, `nav`, `time`, `needs`, `evidence`, `kind`, `source` and `screen`. `note` is the short line that follows the page in the tree of the manual; keep it under 50 characters, and the check fails when a page has none. `screen: /pinch` names the screen the page is about, and the page gets the button that opens it.
2. Add `<part>/<name>` to its part in `manual.json`.
3. Link to other pages by their file, for example `[Install](../start/install.md)`, and to files of the repository from its root, for example `/docs/readme/try-task.jpg`.
4. Run `python3 docs/manual/build.py --check`.

A tutorial ends with a section that says what it showed and what it did not.
