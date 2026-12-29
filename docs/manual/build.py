#!/usr/bin/env python3
"""
Build the CyberStudio manual: a static site of tutorials, guides and reference.

    python3 docs/manual/build.py                 # writes docs/manual/_site
    python3 docs/manual/build.py --serve 8830    # and serves it at http://127.0.0.1:8830/
    python3 docs/manual/build.py --check         # build, and fail on any warning
    python3 docs/manual/build.py --app ../       # the manual as the folder manual/ of the app: its pages open the screens

The pages are Markdown files in `pages/`, listed in `manual.json`. Two comments in a page pull text in:

    <!-- include: docs/IN_DEPTH.md#the-pipeline -->     a section of another file of this repository, by its heading
    <!-- generate: mcp -->                       a reference written from the code (mcp, cli, events, python, routes)
    <!-- generate: map part=Reference -->        the pages of the manual as a tree, each with the note its file gives

A block fenced as ```tree is a structure with a note at the end of each line: two spaces deeper is one level down,
and the note starts two spaces after the name. A listing drawn with ├── and └── is shown the same way.

A section that is included stays in one place, so the manual and the repository cannot drift apart. The reference
is read from the code each time, so it cannot drift either. Standard library only.
"""

import argparse
import ast
import functools
import html
import http.server
import json
import os
import posixpath
import re
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
PKG = REPO / "CyberAgent"
PAGES = HERE / "pages"
THEME = HERE / "theme"
PAGES_REL = PAGES.relative_to(REPO).as_posix()
MEDIA = {".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp", ".mp4"}
EXTERNAL = re.compile(r"^(?:[a-z][a-z0-9+.-]*:|//)", re.I)
MARKER = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+")
FENCE = re.compile(r"^(\s{0,3})(`{3,}|~{3,})\s*([\w+-]*)")
TREE_LINE = re.compile(r"^((?:│   |    )*)(?:├── |└── )(.*)$")
RAW = re.compile(r"^\s{0,3}</?(?:details|summary|p|div|img|a|picture|video|table|figure|br|section)\b", re.I)
CALLOUTS = {"NOTE": "Note", "TIP": "Tip", "IMPORTANT": "Important", "STATUS": "Where it stands", "WARNING": "Warning", "CAUTION": "Caution"}
CURRENT_TAB, CURRENT_PAGE, EXT, TASK = ' aria-current="true"', ' aria-current="page"', ' class="ext" rel="noopener"', ' class="task"'
UNDESCRIBED = "*Not described in the source yet.*"
warnings: List[str] = []


def warn(text: str) -> None:
    if text not in warnings:
        warnings.append(text)


def strip_tags(text: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", text))


def slug(text: str) -> str:
    """The id GitHub gives a heading, so that a link written for GitHub finds the same place here."""
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = text.replace("`", "").replace("*", "")
    return re.sub(r"[^\w\- ]", "", text.strip().lower()).replace(" ", "-")


def headings(lines: List[str]) -> List[Tuple[int, int, str, str]]:
    """Every heading outside a code block: (line, level, text, id). A repeated id gets -1, -2, as on GitHub."""
    out, seen, fence = [], {}, ""
    for i, line in enumerate(lines):
        m = FENCE.match(line)
        if m:
            fence = "" if fence and m.group(2)[0] == fence else (fence or m.group(2)[0])
            continue
        if fence:
            continue
        m = re.match(r"^(#{1,6})\s+(.*?)\s*$", line)
        if m:
            s = slug(m.group(2))
            n = seen.get(s, 0)
            seen[s] = n + 1
            out.append((i, len(m.group(1)), m.group(2), s if not n else f"{s}-{n}"))
    return out


class Segment:
    """A run of lines that came from one file. Links inside it are read from where that file is."""

    def __init__(self, src: str, lines: List[str], shift: int = 0) -> None:
        self.src, self.lines, self.shift = src, lines, shift


class Page:
    def __init__(self, path: str, src: str, text: str, section: str) -> None:
        self.path, self.src, self.section = path, src, section      # path: "tutorials/first-policy", "" for the first page
        self.meta: Dict[str, str] = {}
        self.children: List["Page"] = []
        self.parent: Optional["Page"] = None
        lines = text.splitlines()
        if lines and lines[0].strip() == "---":
            end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), 0)
            for line in lines[1:end]:
                key, _, value = line.partition(":")
                if value.strip():
                    self.meta[key.strip()] = value.strip()
            lines = lines[end + 1:]
        self.title = self.meta.get("title", "")
        for i, line in enumerate(lines):
            m = re.match(r"^#\s+(.*?)\s*$", line)
            if m:
                self.title = self.title or m.group(1)
                lines = lines[:i] + lines[i + 1:]
                break
            if line.strip() and not line.startswith("<!--"):
                break
        self.lines = lines
        self.nav = self.meta.get("nav") or strip_tags(Renderer.plain(self.title))
        self.html, self.toc, self.sections = "", [], []

    @property
    def out(self) -> str:
        path = self.path[:-len("/index")] if self.path.endswith("/index") else self.path   # the first page of a part is the part's address
        return (path + "/" if path else "") + "index.html"

    def to(self, other: "Page", frag: str = "") -> str:
        here = posixpath.dirname(self.out) or "."
        there = posixpath.relpath(posixpath.dirname(other.out) or ".", here)
        return ("./" if there == "." else there + "/") + ("#" + frag if frag else "")

    def root(self) -> str:
        depth = self.out.count("/")
        return "../" * depth or "./"


class Site:
    def __init__(self, out: Path, app: Optional[str] = None, static: bool = False, without: Sequence[str] = ()) -> None:
        self.out = out
        self.app, self.static, self.without = app, static, set(without)
        self.screens = screens_of_app() if app is not None else set()
        self.config = json.loads((HERE / "manual.json").read_text(encoding="utf-8"))
        self.repo, self.branch = self.config["repo"], self.config["branch"]
        self.pages: List[Page] = []
        self.by_src: Dict[str, Page] = {}
        self.registry: Dict[Tuple[str, str], Tuple[Page, str]] = {}
        self.media: Dict[str, str] = {}
        self.files: Dict[str, List[str]] = {}
        self.stats: Dict[str, Any] = {}
        sys.path.insert(0, str(PKG))
        for section in self.config["sections"]:
            for name in section["pages"]:
                src = f"{PAGES_REL}/{name}.md"
                page = Page("" if name == "index" else name, src, (REPO / src).read_text(encoding="utf-8"), section["title"])
                self.add(page)
                if any(re.match(r"^<!--\s*generate:\s*python\s*-->", line) for line in page.lines):
                    for child in python_pages(self, page):
                        child.parent = page
                        page.children.append(child)
                        self.add(child)

    def alias(self, rel: str, frag: str) -> Optional[Tuple[Page, str]]:
        """A heading of a repository file that the manual answers with a page of its own, named in manual.json."""
        to = (self.config.get("aliases") or {}).get(f"{rel}#{frag}")
        if not to:
            return None
        name, _, there = to.partition("#")
        page = self.by_src.get(f"{PAGES_REL}/{name}.md")
        if page is None:
            warn(f"manual.json: the alias {rel}#{frag} names the page {name}, which is not in the manual")
            return None
        return page, there

    def add(self, page: Page) -> None:
        self.pages.append(page)
        self.by_src[page.src] = page

    def read(self, rel: str) -> List[str]:
        if rel not in self.files:
            target = REPO / rel
            if not target.is_file():
                raise SystemExit(f"manual: {rel} is named by an include and is not a file of this repository")
            self.files[rel] = target.read_text(encoding="utf-8").splitlines()
        return self.files[rel]

    # --- sources -------------------------------------------------------------------------------------------------

    def section_of(self, rel: str, anchor: str, noheading: bool) -> Tuple[List[str], int]:
        """The lines under one heading of a file, each heading marked with the id it has there, and its level."""
        lines = self.read(rel)
        found = headings(lines)
        marked = list(lines)
        for i, _level, _text, hid in found:
            marked[i] = f"{lines[i].rstrip()} {{#{hid}}}"
        if not anchor:
            start, end, level = 0, len(lines), min((h[1] for h in found), default=1)
            if noheading and found:
                start = found[0][0] + 1
        else:
            at = next((k for k, h in enumerate(found) if h[3] == anchor), None)
            if at is None:
                raise SystemExit(f"manual: {rel} has no heading with the id #{anchor}")
            start, level = found[at][0], found[at][1]
            end = next((h[0] for h in found[at + 1:] if h[1] <= level), len(lines))
            if noheading:
                start += 1
        body = [line for line in marked[start:end] if "Back to top" not in line]
        inner = [h[1] for h in found if start <= h[0] < end]
        return body, min(inner, default=level)

    def segments(self, page: Page) -> List[Segment]:
        out, own = [], []
        for line in page.lines:
            m = re.match(r"^<!--\s*(include|generate):\s*(\S+)((?:\s+[\w=+-]+)*)\s*-->\s*$", line)
            if not m:
                own.append(line)
                continue
            if own:
                out.append(Segment(page.src, own))
                own = []
            options = dict((o.partition("=")[0], o.partition("=")[2]) for o in m.group(3).split())
            if m.group(1) == "generate":
                out.append(Segment(page.src, GENERATORS[m.group(2)](self, page, options).splitlines()))
                continue
            rel, _, anchor = m.group(2).partition("#")
            body, top = self.section_of(rel, anchor, "noheading" in options)
            shift = int(options["shift"]) if options.get("shift") else 2 - top
            out.append(Segment(rel, body, shift))
            if not anchor:
                self.registry.setdefault((rel, ""), (page, ""))
        if own:
            out.append(Segment(page.src, own))
        return out

    # --- links ---------------------------------------------------------------------------------------------------

    def resolve(self, url: str, src: str, page: Page) -> Tuple[str, bool]:
        """Where a link written in `src` goes from `page`, and whether that is outside the manual."""
        if EXTERNAL.match(url):
            return url, True
        path, _, frag = url.partition("#")
        if not path:
            if src == page.src:
                return "#" + frag, False
            hit = self.alias(src, frag) or self.registry.get((src, frag))
            if hit:
                return page.to(hit[0], hit[1]), False
            return f"{self.repo}/blob/{self.branch}/{src}#{frag}", True
        target = posixpath.normpath(path[1:] if path.startswith("/") else posixpath.join(posixpath.dirname(src), path))
        if target.startswith(".."):
            warn(f"{src}: the link {url} leaves the repository")
            return url, True
        if target in self.by_src:
            return page.to(self.by_src[target], frag), False
        if posixpath.splitext(target)[1].lower() in MEDIA:
            return page.root() + self.keep(target, src), False
        hit = self.alias(target, frag) or self.registry.get((target, frag))
        if hit:
            return page.to(hit[0], hit[1]), False
        there = REPO / target
        if not there.exists():
            warn(f"{src}: the link {url} names {target}, which is not in the repository")
        return f"{self.repo}/{'tree' if there.is_dir() else 'blob'}/{self.branch}/{target}" + ("#" + frag if frag else ""), True

    def keep(self, target: str, src: str) -> str:
        """Copy a picture into the site and return its address from the top of the site."""
        if target not in self.media:
            there = REPO / target
            if not there.is_file():
                warn(f"{src}: the picture {target} is not in the repository")
                self.media[target] = "media/missing"
                return self.media[target]
            name = posixpath.basename(target)
            if any(v == "media/" + name for v in self.media.values()):
                name = target.replace("/", "-")
            self.media[target] = "media/" + name
        return self.media[target]

    def screen(self, page: Page, route: str = "/") -> Optional[str]:
        """The address of a screen of the app from `page`. None when this build has no app next to it, or the app
        next to it does not have that screen."""
        if self.app is None or route in self.without:
            return None
        name = route.strip("/")
        base = self.app if EXTERNAL.match(self.app) else page.root() + self.app
        return base + name + ("/" if self.static and name else "")

    # --- build ---------------------------------------------------------------------------------------------------

    def render(self) -> None:
        for _ in range(2):   # the first round learns where every included heading ended up, the second uses it
            for page in self.pages:
                r = Renderer(self, page)
                page.html = "".join(r.blocks(seg.lines, seg) for seg in self.segments(page))
                page.toc = r.toc
        for page in self.pages:
            page.sections = sections_of(page)

    def write(self) -> None:
        if self.out.exists():
            shutil.rmtree(self.out)
        (self.out / "assets").mkdir(parents=True)
        (self.out / "media").mkdir()
        for name in ("manual.css", "manual.js"):
            shutil.copy(THEME / name, self.out / "assets" / name)
        assets = PKG / "cyberstudio" / "web" / "assets"
        for name in ("fonts/inter-latin-wght-normal.woff2", "fonts/jetbrains-mono-latin-wght-normal.woff2", "cyberorigin-mark.svg"):
            shutil.copy(assets / name, self.out / "assets" / posixpath.basename(name))
        for target, name in self.media.items():
            if name != "media/missing":
                shutil.copy(REPO / target, self.out / name)
        order = self.pages
        for i, page in enumerate(order):
            target = self.out / page.out
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(self.shell(page, order[i - 1] if i else None, order[i + 1] if i + 1 < len(order) else None), encoding="utf-8")
        index = [{"u": p.out[:-len("index.html")] + ("#" + sid if sid else ""), "p": p.nav, "s": p.section, "h": head, "x": text}
                 for p in order for sid, head, text in p.sections]
        (self.out / "search.json").write_text(json.dumps(index, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    def shell(self, page: Page, before: Optional[Page], after: Optional[Page]) -> str:
        e, root = html.escape, page.root()
        firsts = {s["title"]: self.by_src[f"{PAGES_REL}/{s['pages'][0]}.md"] for s in self.config["sections"]}
        tabs = "".join(f'<a href="{page.to(first)}"{CURRENT_TAB if title == page.section else ""}>{e(title)}</a>' for title, first in firsts.items())
        side = []
        for s in self.config["sections"]:
            side.append(f'<p class="group">{e(s["title"])}</p><ul>')
            for p in (q for q in self.pages if q.section == s["title"] and not q.parent):
                here = p is page or page.parent is p
                side.append(f'<li><a data-guide-key="{e(p.out[:-len("index.html")].rstrip("/"))}" data-label="{e(p.nav)}" data-no-i18n href="{page.to(p)}"{CURRENT_PAGE if p is page else ""}>{e(p.nav)}</a>')
                if p.children and here:
                    # The modules of a folder sit under it, one step in, with the name they have inside it.
                    names = {c.nav for c in p.children}
                    above = lambda c: [u for u in (c.nav.rsplit(".", k)[0] for k in range(1, c.nav.count(".") + 1)) if u in names]
                    side.append('<ul class="sub" data-no-i18n>' + "".join(
                        f'<li style="--d:{len(above(c))}"><a href="{page.to(c)}"{CURRENT_PAGE if c is page else ""}>{e(c.nav[len(above(c)[0]) + 1:] if above(c) else c.nav)}</a></li>'
                        for c in p.children) + "</ul>")
                side.append("</li>")
            side.append("</ul>")
        toc = "".join(f'<li class="l{level}"><a href="#{hid}">{e(text)}</a></li>' for level, hid, text in page.toc)
        chips = "".join(f'<span class="chip"><b>{label}</b> {Renderer.plain(page.meta[key])}</span>'
                        for key, label in (("time", "Time"), ("needs", "Needs"), ("evidence", "Evidence")) if page.meta.get(key))
        crumb = e(page.section) + (f' <span>/</span> <a href="{page.to(page.parent)}">{e(page.parent.nav)}</a>' if page.parent else "")
        pager = "".join(f'<a class="{cls}" href="{page.to(p)}"><span>{word}</span><b data-guide-key="{e(p.out[:-len("index.html")].rstrip("/"))}" data-no-i18n data-label="{e(p.nav)}">{e(p.nav)}</b></a>' if p else "<i></i>"
                        for p, cls, word in ((before, "prev", "Previous"), (after, "next", "Next")))
        source = page.meta.get("source") or page.src
        shown = f'<a href="{self.repo}/blob/{self.branch}/{source}">{e(source)}</a>' if (REPO / source).is_file() else e(page.meta.get("made", "written from the code when the manual is built"))
        summary = page.meta.get("summary", "")
        app = self.screen(page)
        outward = (f'<a class="out app" id="to-app" href="{e(app)}">Open the Studio</a>' if app
                   else f'<a class="out" href="{e(self.config["live"])}">Live demo</a>')
        route = page.meta.get("screen", "")
        there = self.screen(page, route) if route else None
        if there:
            opener = f'<p class="go"><a id="open-screen" href="{e(there)}">Open this screen <code>{e(route)}</code><i>→</i></a></p>'
        elif route and app:
            opener = f'<p class="go"><span>The screen <code>{e(route)}</code> opens in the local app only.</span></p>'
        else:
            opener = ""
        # Only the local application supplies the shared language switcher.
        locale_assets = """<link rel="stylesheet" href="/assets/locale.css">
<script src="/assets/locale.js"></script>
<script src="/assets/locale-common.js"></script>
<script src="/assets/locale-manual.js"></script>""" if self.app == "../" and not self.static else ""
        return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title data-no-i18n>{e(strip_tags(Renderer.plain(page.title)))} · {e(self.config["title"])}</title>
<meta name="description" content="{e(strip_tags(Renderer.plain(summary)), quote=True)}">
<link rel="icon" href="{root}assets/cyberorigin-mark.svg">
<link rel="stylesheet" href="{root}assets/manual.css">
{locale_assets}
</head>
<body data-root="{root}" data-manual-path="{e(page.out[:-len('index.html')].rstrip('/'))}">
<a class="skip" href="#content">Skip to the page</a>
<header class="top">
  <button type="button" id="menu" aria-label="Contents" aria-expanded="false" aria-controls="side"><span></span></button>
  <a class="brand" href="{root}"><img src="{root}assets/cyberorigin-mark.svg" alt="" width="22" height="22"><b>CyberStudio</b><span>Manual</span></a>
  <nav class="tabs" aria-label="Parts of the manual">{tabs}</nav>
  <button type="button" id="search-open" class="find"><span>Search the manual</span><kbd>/</kbd></button>
  {outward}
  <a class="out" href="{e(self.repo)}">GitHub</a>
</header>
<div class="shell">
  <aside class="side" id="side">{f'<a class="back-app" href="{e(app)}">← Back to the Studio</a>' if app else ""}<nav aria-label="Contents">{"".join(side)}</nav></aside>
  <main id="content">
    <article class="{e(page.meta.get("kind", "page"))}">
      <p class="crumb">{crumb}</p>
      <h1 id="manual-title" data-no-i18n>{Renderer.plain(page.title)}</h1>
      <section id="manual-guide" lang="zh-CN" data-no-i18n hidden></section>
      <button type="button" id="manual-toggle" aria-controls="manual-original" aria-expanded="false" hidden data-no-i18n>展开英文原文</button>
      <div id="manual-original" lang="en" data-no-i18n>
      {f'<p class="lede">{Renderer.plain(summary)}</p>' if summary else ""}
      {f'<div class="chips">{chips}</div>' if chips else ""}
      {opener}
      {page.html}
      </div>
      <nav class="pager" aria-label="Previous and next page">{pager}</nav>
      <footer><p>From a real recording, through simulation, to a real hand. Today the robot side of CyberStudio runs in simulation.</p>
      <p>Source of this page: {shown} · CyberStudio {e(self.stats.get("version", ""))}</p></footer>
    </article>
  </main>
  <aside class="toc" aria-label="On this page">{f'<p>On this page</p><ul data-no-i18n>{toc}</ul>' if len(page.toc) > 1 else ""}</aside>
</div>
<div id="search" hidden><div class="box" role="dialog" aria-label="Search the manual"><input type="search" id="q" placeholder="Search tools, commands, functions, pages" autocomplete="off" spellcheck="false"><ol id="hits"></ol><p class="hint"><kbd>↑</kbd><kbd>↓</kbd> to move · <kbd>Enter</kbd> to open · <kbd>Esc</kbd> to close</p></div></div>
<div id="zoom" hidden></div>
<script src="{root}assets/manual.js"></script>
</body>
</html>
"""


def sections_of(page: Page) -> List[Tuple[str, str, str]]:
    """The page cut at its headings, as text, for the search."""
    parts = re.split(r'<h[23] id="([^"]+)">(.*?)</h[23]>', page.html, flags=re.S)
    clean = lambda t: re.sub(r"\s+", " ", strip_tags(re.sub(r'<a class="anchor".*?</a>|<button.*?</button>', "", t, flags=re.S))).strip()
    out = [("", page.nav, (clean(page.meta.get("summary", "")) + " " + clean(parts[0])).strip()[:600])]
    for k in range(1, len(parts), 3):
        out.append((parts[k], clean(parts[k + 1]), clean(parts[k + 2])[:600]))
    return out


def screens_of_app() -> set:
    """The addresses of the screens of the app, read from the table of the server."""
    tree = ast.parse((PKG / "cyberstudio" / "server.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "PAGES" for t in node.targets):
            return {route for route in ast.literal_eval(node.value) if route != "/" and not route.endswith(".html")}
    return set()


class Renderer:
    """Markdown as GitHub reads it, as far as the files of this repository use it."""

    def __init__(self, site: Site, page: Page) -> None:
        self.site, self.page = site, page
        self.ids: set = set()
        self.toc: List[Tuple[int, str, str]] = []
        self.seg = Segment(page.src, [])

    # --- inline --------------------------------------------------------------------------------------------------

    @staticmethod
    def plain(text: str) -> str:
        """Inline Markdown without links: for titles and summaries."""
        text = html.escape(text, quote=False)
        text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
        return re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)

    def inline(self, text: str) -> str:
        stash: List[str] = []

        def keep(piece: str) -> str:
            stash.append(piece)
            return f"\x00{len(stash) - 1}\x00"

        def link(m: "re.Match[str]") -> str:
            url, outside = self.site.resolve(html.unescape(m.group(2)), self.seg.src, self.page)
            return keep(f'<a href="{html.escape(url, quote=True)}"{EXT if outside else ""}>') + m.group(1) + keep("</a>")

        def image(m: "re.Match[str]") -> str:
            url, _ = self.site.resolve(html.unescape(m.group(2)), self.seg.src, self.page)
            return keep(f'<img src="{html.escape(url, quote=True)}" alt="{html.escape(html.unescape(m.group(1)), quote=True)}" loading="lazy">')

        def code(m: "re.Match[str]") -> str:
            inner = m.group(2).strip()
            piece = "<code>" + html.escape(inner, quote=False) + "</code>"
            route = inner.rstrip("/")
            # A screen named in running text opens that screen, when the manual sits next to the app.
            if route in self.site.screens and raw.count("[", 0, m.start()) <= raw.count("]", 0, m.start()):
                there = self.site.screen(self.page, route)
                if there:
                    piece = f'<a class="screen" href="{html.escape(there, quote=True)}">{piece}</a>'
            return keep(piece)

        raw = text
        text = re.sub(r"(`+)(.+?)\1", code, text)
        text = re.sub(r"</?(?:b|i|em|strong|sub|sup|kbd|br|span)\b[^>]*>", lambda m: keep(m.group(0)), text, flags=re.I)
        text = html.escape(text, quote=False)
        text = re.sub(r"!\[([^\]]*)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)", image, text)
        text = re.sub(r"\[((?:[^\[\]]|\[[^\[\]]*\])*)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)", link, text)
        text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
        text = re.sub(r"(?<![\w*])\*(?![\s*])(.+?)(?<![\s*])\*(?![\w*])", r"<em>\1</em>", text)
        text = re.sub(r"(?<![\"'=\x00\w/])(https?://[^\s<)]+[^\s<).,;:])", lambda m: keep(f'<a class="ext" rel="noopener" href="{m.group(1)}">{m.group(1)}</a>'), text)
        while "\x00" in text:
            text = re.sub(r"\x00(\d+)\x00", lambda m: stash[int(m.group(1))], text)
        return text

    # --- blocks --------------------------------------------------------------------------------------------------

    def starts(self, line: str) -> bool:
        return bool(FENCE.match(line) or re.match(r"^#{1,6}\s", line) or line.lstrip().startswith(">") or MARKER.match(line) or RAW.match(line)
                    or line.lstrip().startswith("<!--") or re.match(r"^\s{0,3}([-*_])(\s*\1){2,}\s*$", line))

    def blocks(self, lines: List[str], seg: Optional[Segment] = None) -> str:
        if seg is not None:
            self.seg = seg
        out, i, n = [], 0, len(lines)
        while i < n:
            line = lines[i]
            if not line.strip():
                i += 1
                continue
            m = FENCE.match(line)
            if m:
                indent, fence, lang = m.group(1), m.group(2), m.group(3)
                close = re.compile(r"^\s{0,3}" + re.escape(fence[0]) + "{" + str(len(fence)) + r",}\s*$")
                j, body = i + 1, []
                while j < n and not close.match(lines[j]):
                    body.append(lines[j][len(indent):] if lines[j].startswith(indent) else lines[j].lstrip())
                    j += 1
                rows = self.tree_rows(body) if lang == "tree" else text_tree(body) if lang in ("", "text") else None
                out.append(self.tree(rows, plain=lang != "tree") if rows else code("\n".join(body), lang))
                i = j + 1
                continue
            if line.lstrip().startswith("<!--"):
                while i < n and "-->" not in lines[i]:
                    i += 1
                i += 1
                continue
            m = re.match(r"^(#{1,6})\s+(.*?)\s*$", line)
            if m:
                out.append(self.heading(len(m.group(1)), m.group(2)))
                i += 1
                continue
            if re.match(r"^\s{0,3}([-*_])(\s*\1){2,}\s*$", line):
                out.append("<hr>")
                i += 1
                continue
            if "|" in line and i + 1 < n and re.match(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$", lines[i + 1]) and "-" in lines[i + 1]:
                j = i + 2
                while j < n and lines[j].strip() and "|" in lines[j]:
                    j += 1
                out.append(self.table(lines[i:j]))
                i = j
                continue
            if line.lstrip().startswith(">"):
                j, body = i, []
                while j < n and lines[j].lstrip().startswith(">"):
                    body.append(re.sub(r"^\s*> ?", "", lines[j]))
                    j += 1
                out.append(self.quote(body))
                i = j
                continue
            if MARKER.match(line):
                piece, i = self.list(lines, i)
                out.append(piece)
                continue
            if RAW.match(line):
                j = i
                while j < n and lines[j].strip():
                    j += 1
                out.append(self.raw("\n".join(lines[i:j])))
                i = j
                continue
            j, para = i + 1, [line.strip()]
            while j < n and lines[j].strip() and not self.starts(lines[j]):
                para.append(lines[j].strip())
                j += 1
            text = self.inline(" ".join(para))
            alone = re.fullmatch(r'<img src="([^"]*)" alt="([^"]*)" loading="lazy">', text)
            if alone:
                caption = f"<figcaption>{alone.group(2)}</figcaption>" if len(alone.group(2)) > 24 else ""
                out.append(f'<figure>{text}{caption}</figure>')
            else:
                out.append(f"<p>{text}</p>")
            i = j
        return "\n".join(out) + "\n"

    def heading(self, level: int, text: str) -> str:
        key = ""
        m = re.search(r"\s*\{#([\w-]+)\}\s*$", text)
        if m:
            key, text = m.group(1), text[:m.start()]
        level = min(6, max(2, level + self.seg.shift))
        base = key or slug(text) or "section"
        hid, k = base, 1
        while hid in self.ids:
            hid, k = f"{base}-{k}", k + 1
        self.ids.add(hid)
        if key and self.seg.src != self.page.src:
            self.site.registry[(self.seg.src, key)] = (self.page, hid)
        inner = self.inline(text)
        step = re.match(r"^Step (\d+)\s*[.:·]?\s*(.*)$", strip_tags(inner))
        if level in (2, 3):
            self.toc.append((level, hid, strip_tags(inner)))
        if step and level == 2:
            return f'<h2 id="{hid}" class="step"><span class="n">{step.group(1)}</span>{html.escape(step.group(2), quote=False)}<a class="anchor" href="#{hid}" aria-label="Link to this step">#</a></h2>'
        return f'<h{level} id="{hid}">{inner}<a class="anchor" href="#{hid}" aria-label="Link to this section">#</a></h{level}>'

    def table(self, lines: List[str]) -> str:
        def cells(row: str) -> List[str]:
            out, cell, tick, k = [], "", False, 0
            row = row.strip()
            while k < len(row):
                ch = row[k]
                if ch == "\\" and k + 1 < len(row) and row[k + 1] == "|":
                    cell, k = cell + "|", k + 2
                    continue
                if ch == "`":
                    tick = not tick
                if ch == "|" and not tick:
                    out.append(cell.strip())
                    cell = ""
                else:
                    cell += ch
                k += 1
            out.append(cell.strip())
            if row.startswith("|"):
                out = out[1:]
            if row.endswith("|") and not row.endswith("\\|"):
                out = out[:-1]
            return out

        head = cells(lines[0])
        align = ["center" if c.startswith(":") and c.endswith(":") else "right" if c.endswith(":") else "" for c in cells(lines[1])]
        at = lambda k: f' style="text-align:{align[k]}"' if k < len(align) and align[k] else ""
        rows = ["<tr>" + "".join(f"<th{at(k)}>{self.inline(c)}</th>" for k, c in enumerate(head)) + "</tr>"]
        body = ["<tr>" + "".join(f"<td{at(k)}>{self.inline(c)}</td>" for k, c in enumerate(cells(row)[:len(head)] + [""] * (len(head) - len(cells(row))))) + "</tr>"
                for row in lines[2:]]
        return f'<div class="table"><table><thead>{rows[0]}</thead><tbody>{"".join(body)}</tbody></table></div>'

    def quote(self, body: List[str]) -> str:
        m = re.match(r"^\[!(\w+)\]\s*$", body[0].strip()) if body else None
        if m and m.group(1).upper() in CALLOUTS:
            kind = m.group(1).upper()
            return f'<div class="callout {kind.lower()}"><p class="label">{CALLOUTS[kind]}</p>{self.blocks(body[1:])}</div>'
        return f"<blockquote>{self.blocks(body)}</blockquote>"

    def list(self, lines: List[str], i: int) -> Tuple[str, int]:
        first = MARKER.match(lines[i])
        base, ordered = len(first.group(1)), first.group(2)[0].isdigit()
        same = lambda line: (lambda m: bool(m) and len(m.group(1)) == base and m.group(2)[0].isdigit() == ordered)(MARKER.match(line))
        indent = lambda line: len(line) - len(line.lstrip())
        items, n = [], len(lines)
        while i < n and same(lines[i]):
            width = len(MARKER.match(lines[i]).group(0))
            body = [lines[i][width:]]
            i += 1
            while i < n:
                line = lines[i]
                if not line.strip():
                    k = i
                    while k < n and not lines[k].strip():
                        k += 1
                    if k < n and indent(lines[k]) > base and not same(lines[k]):
                        body.append("")
                        i += 1
                        continue
                    break
                if indent(line) <= base:
                    if same(line) or indent(line) < base or self.starts(line):
                        break
                    body.append(line.strip())
                else:
                    body.append(line[min(indent(line), width):])
                i += 1
            items.append(body)
            k = i
            while k < n and not lines[k].strip():
                k += 1
            if k < n and same(lines[k]):
                i = k
        out = []
        for body in items:
            box = ""
            m = re.match(r"^\[([ xX])\]\s+", body[0])
            if m:
                done = m.group(1) != " "
                box = f'<span class="box{" on" if done else ""}" aria-label="{"done" if done else "not done"}"></span>'
                body = [body[0][m.end():]] + body[1:]
            inner = self.blocks(body).strip()
            if inner.startswith("<p>") and inner.count("<p>") == 1:
                inner = inner.replace("<p>", "", 1).replace("</p>", "", 1)
            out.append(f'<li{TASK if m else ""}>{box}{inner}</li>')
        start = re.match(r"\d+", first.group(2))
        tag = "ol" if ordered else "ul"
        first = ' start="' + start.group() + '"' if ordered and start.group() != "1" else ""
        return f'<{tag}{first}>{"".join(out)}</{tag}>', i

    def tree_rows(self, body: List[str]) -> List[Tuple[int, str, str]]:
        """The lines of a ```tree block: two spaces deeper is one level down, and what follows two spaces after
        the name is the note of that line."""
        rows = []
        for line in body:
            if line.strip():
                parts = re.split(r"\s{2,}", line.strip(), 1)
                rows.append(((len(line) - len(line.lstrip(" "))) // 2, parts[0], parts[1] if len(parts) > 1 else ""))
        return rows

    def tree(self, rows: List[Tuple[int, str, str]], plain: bool = False) -> str:
        """A structure with a note at the end of each line. `plain` rows are file names as they were typed."""
        if plain:
            shown = [(d, f'<span class="f">{html.escape(name, quote=False)}</span>', html.escape(note, quote=False)) for d, name, note in rows]
        else:
            shown = [(d, self.inline(name), self.inline(note)) for d, name, note in rows]
        # The notes start in one column: as wide as the longest name with a note needs, and never most of the line.
        wide = [d * 22 + len(strip_tags(name)) * (8.0 if "<code>" in name or plain else 7.3) for d, name, note in shown if note]
        out, level = [f'<div class="tree" style="--nc:{min(340, max(96, int(max(wide, default=96)) + 34))}px">'], -1
        for k, (depth, name, note) in enumerate(shown):
            depth = min(depth, level + 1)
            out.append("<ul>" if depth > level else "</li>" + "</ul></li>" * (level - depth))
            branch = k + 1 < len(shown) and shown[k + 1][0] > depth
            tail = f'<i></i></span><span class="note">{note}</span>' if note else "</span>"
            out.append(f'<li><div class="row{" branch" if branch else ""}{"" if note else " solo"}" style="--d:{depth}"><span class="name"><span>{name}</span>{tail}</div>')
            level = depth
        return "".join(out) + "</li>" + "</ul></li>" * level + "</ul></div>"

    def raw(self, block: str) -> str:
        def fix(m: "re.Match[str]") -> str:
            url, outside = self.site.resolve(html.unescape(m.group(2)), self.seg.src, self.page)
            return f'{m.group(1)}="{html.escape(url, quote=True)}"'
        return re.sub(r'\b(src|href)="([^"]*)"', fix, block)


def text_tree(body: List[str]) -> Optional[List[Tuple[int, str, str]]]:
    """A listing drawn with ├── and └──, as (depth, name, note) rows. None when the block is anything else."""
    lines = [line.rstrip() for line in body if line.strip()]
    if len(lines) < 3 or TREE_LINE.match(lines[0]) or not all(TREE_LINE.match(line) for line in lines[1:]):
        return None
    # The notes of a listing start in one column. A line with several names and no note has no gap that ends there.
    gaps = [[m.end() for m in re.finditer(r"(?<=\S) {2,}(?=\S)", line)] for line in lines]
    seen = [c for found in gaps for c in found]
    column = max(set(seen), key=seen.count) if seen and max(seen.count(c) for c in set(seen)) > 1 else -1
    rows = []
    for line, found in zip(lines, gaps):
        m = TREE_LINE.match(line)
        depth, start = (len(m.group(1)) // 4 + 1, m.start(2)) if m else (0, 0)
        wide = next((m2.end() for m2 in re.finditer(r"(?<=\S) {3,}(?=\S)", line)), -1)
        cut = column if column in found else wide
        rows.append((depth, re.sub(r" {2,}", "  ", line[start:cut].strip() if cut > 0 else line[start:].strip()), line[cut:].strip() if cut > 0 else ""))
    return rows


def code(body: str, lang: str) -> str:
    lang = (lang or "text").lower()
    text = html.escape(body, quote=False)
    if lang in ("bash", "sh", "shell", "zsh", "console"):
        text = re.sub(r"(^|\s)(#.*)$", r'\1<span class="c">\2</span>', text, flags=re.M)
        text = re.sub(r"^(\$ )", r'<span class="c">\1</span>', text, flags=re.M)
    elif lang == "json":
        text = re.sub(r'("(?:[^"\\]|\\.)*")(\s*:)', r'<span class="k">\1</span>\2', text)
    elif lang in ("python", "py"):
        text = re.sub(r"(#.*)$", r'<span class="c">\1</span>', text, flags=re.M)
        text = re.sub(r"\b(def|class|return|import|from|if|else|elif|for|in|while|with|as|None|True|False|not|and|or|raise|try|except)\b(?![^<]*</span>)", r'<span class="k">\1</span>', text)
    if lang == "mermaid":
        return ""
    return f'<div class="code" data-lang="{html.escape(lang)}"><button type="button" class="copy">Copy</button><pre><code>{text}</code></pre></div>'


# --- reference written from the code ------------------------------------------------------------------------------

def cell(text: Any) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ").strip()


def first_sentence(text: str, stops: str = ".:") -> str:
    """The first sentence of a description, on one line, for a list where each thing gets one line."""
    return re.split(rf"(?<=[{stops}])\s", " ".join(text.split()), 1)[0].rstrip(":") if text else ""


def gen_mcp(site: Site, page: Page, options: Dict[str, str]) -> str:
    from cyberstudio import mcp_server
    tools = {t["name"]: t for t in mcp_server.TOOLS_SCHEMA}
    groups = site.config["mcp_groups"]
    named = {name for g in groups for name in g["tools"]}
    groups = groups + ([{"title": "Other tools", "say": "", "tools": [n for n in tools if n not in named]}] if set(tools) - named else [])
    site.stats["tools"] = len(tools)
    out = [f"The server has **{len(tools)} tools**. This page is written from `TOOLS_SCHEMA` in "
           "[`cyberstudio/mcp_server.py`](/CyberAgent/cyberstudio/mcp_server.py) each time the manual is built, so it lists what the server lists.", "",
           "```tree"]
    for g in groups:
        held = [name for name in g["tools"] if name in tools]
        out.append(f"[**{g['title']}**](#{slug(g['title'])})  {len(held)} {'tool' if len(held) == 1 else 'tools'}")
        for name in held:
            ro = (tools[name].get("annotations") or {}).get("readOnlyHint")
            out.append(f"  [`{name}`](#{name})  {first_sentence(tools[name].get('description', ''))} " + ('<i class="ro">reads only</i>' if ro else '<i class="rw">changes state</i>'))
    out.append("```")
    for g in groups:
        out += ["", f"## {g['title']}", "", g.get("say", ""), ""]
        for name in g["tools"]:
            tool = tools.get(name)
            if not tool:
                warn(f"manual.json names the MCP tool {name}, which the server does not have")
                continue
            ro = (tool.get("annotations") or {}).get("readOnlyHint")
            schema = tool.get("inputSchema") or {}
            props, required = schema.get("properties") or {}, set(schema.get("required") or [])
            out += [f"### `{name}`", "", f'<p class="tags"><span class="tag {"ro" if ro else "rw"}">{"reads only" if ro else "changes files or state"}</span></p>', "", tool.get("description", ""), ""]
            if props:
                out += ["| Argument | Type | Default | Meaning |", "|---|---|---|---|"]
                for key, spec in props.items():
                    kind = spec.get("type", "")
                    if isinstance(kind, list):
                        kind = " or ".join(kind)
                    if spec.get("enum"):
                        kind = "one of " + ", ".join(f"`{v}`" for v in spec["enum"])
                    elif "minimum" in spec or "maximum" in spec:
                        kind += f" ({spec.get('minimum', '')} to {spec.get('maximum', '')})"
                    default = f"`{json.dumps(spec['default'])}`" if "default" in spec else ("required" if key in required else "")
                    out.append(f"| `{key}` | {cell(kind)} | {default} | {cell(spec.get('description', '')) or UNDESCRIBED} |")
            else:
                out.append("It takes no arguments.")
            out.append("")
    return "\n".join(out)


def gen_cli(site: Site, page: Page, options: Dict[str, str]) -> str:
    os.environ["COLUMNS"] = "92"
    from cyberstudio.cli import build_parser
    parser = build_parser()
    out: List[str] = []

    def options(p: argparse.ArgumentParser) -> List[str]:
        rows = []
        for a in p._actions:
            if isinstance(a, (argparse._HelpAction, argparse._SubParsersAction)) or a.help == argparse.SUPPRESS:
                continue
            name = ", ".join(f"`{s}`" for s in a.option_strings) or f"`{a.metavar or a.dest}`"
            takes = "one of " + ", ".join(f"`{c}`" for c in a.choices) if a.choices else ("" if a.nargs == 0 or isinstance(a, (argparse._StoreTrueAction, argparse._StoreFalseAction)) else (a.metavar or a.dest.upper() if a.option_strings else ""))
            default = "" if a.default in (None, False, argparse.SUPPRESS) or isinstance(a, argparse._StoreTrueAction) else f"`{a.default}`"
            rows.append(f"| {name} | {cell(takes)} | {default} | {cell((a.help or '').replace('%(default)s', str(a.default))) or UNDESCRIBED} |")
        return (["| Argument | Takes | Default | Meaning |", "|---|---|---|---|"] + rows + [""]) if rows else []

    def walk(p: argparse.ArgumentParser, name: str, level: int, said: str) -> None:
        out.extend([f"{'#' * level} `{name}`", "", said or p.description or "", "", "```text", p.format_usage().replace("usage: ", "").rstrip(), "```", ""])
        out.extend(options(p))
        for a in p._actions:
            if isinstance(a, argparse._SubParsersAction):
                helps = {c.dest: c.help or "" for c in a._choices_actions}
                seen: Dict[int, str] = {}
                for sub, sp in a.choices.items():
                    if id(sp) in seen:
                        continue
                    seen[id(sp)] = sub
                    also = [k for k, v in a.choices.items() if v is sp and k != sub]
                    walk(sp, f"{name} {sub}", min(level + 1, 4), helps.get(sub, "") + (f" Also `{'`, `'.join(also)}`." if also else ""))

    top = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    helps = {c.dest: c.help or "" for c in top._choices_actions}
    names = [k for k, v in top.choices.items() if k == next(n for n, w in top.choices.items() if w is v)]
    site.stats["commands"] = len(names)
    out += [f"`cyberstudio` has **{len(names)} commands**. This page is written from the argument parser in "
            "[`cyberstudio/cli.py`](/CyberAgent/cyberstudio/cli.py) each time the manual is built. From a checkout, "
            "`python3 run.py <command>` in `CyberAgent/` runs the same commands without an install.", "",
            "```tree", f"`cyberstudio`  {len(names)} commands"]

    def branch(p: argparse.ArgumentParser, name: str, depth: int, said: str) -> None:
        out.append("  " * depth + f"[`{name.split()[-1]}`](#{slug(name)})  {first_sentence(said or p.description or '')}")
        for a in p._actions:
            if isinstance(a, argparse._SubParsersAction):
                said_of = {c.dest: c.help or "" for c in a._choices_actions}
                for sub in [k for k, v in a.choices.items() if k == next(n for n, w in a.choices.items() if w is v)]:
                    branch(a.choices[sub], f"{name} {sub}", depth + 1, said_of.get(sub, ""))

    for n in names:
        branch(top.choices[n], f"cyberstudio {n}", 1, helps.get(n, ""))
    out += ["```", ""]
    out += ["## Options of every command", ""] + options(parser)
    for n in names:
        also = [k for k, v in top.choices.items() if v is top.choices[n] and k != n]
        walk(top.choices[n], f"cyberstudio {n}", 2, helps.get(n, "") + (f" Also `{'`, `'.join(also)}`." if also else ""))
    return "\n".join(out)


def gen_events(site: Site, page: Page, options: Dict[str, str]) -> str:
    from cyberstudio import events
    out = ["| Event | When it is noted |", "|---|---|"] + [f"| `{n}` | {cell(events.WHAT.get(n, ''))} |" for n in events.NAMES]
    out += ["", "Every event may carry these fields and no others. A field the code does not know is dropped.", "", ", ".join(f"`{f}`" for f in events.FIELDS) + "."]
    return "\n".join(out)


def gen_routes(site: Site, page: Page, options: Dict[str, str]) -> str:
    """Every address of the page as a tree, under the heading that describes it. A warning in place of the tree
    when the server answers an address the page does not describe."""
    source = (PKG / "cyberstudio" / "server.py").read_text(encoding="utf-8")
    found = sorted(set(re.findall(r'"(/(?:api|mcp)[\w/]*)"', source)))
    text = "\n".join(page.lines)
    missing = [r for r in found if f"`{r}`" not in text and not re.search(r"`(?:GET|POST) " + re.escape(r) + r"[`?]", text)
               and not any(r == posixpath.dirname(known) + "/" + posixpath.basename(r) and f"`/{posixpath.basename(r)}`" in text for known in found)]
    site.stats["routes"] = len(found)
    if not missing:
        # Every address of the page on one line, under the heading that describes it.
        groups: Dict[str, List[str]] = {}
        head = ""
        for line in page.lines:
            m = re.match(r"^##\s+(.*?)\s*$", line)
            if m:
                head = m.group(1)
            m = re.match(r"^\|\s*(`(?:GET|POST) /[^|]*?)\s*\|.*\|\s*([^|]+?)\s*\|\s*$", line)
            if m and head:
                note = first_sentence(m.group(2), stops=".").rstrip(".")
                cut = note.find(": ", 20)
                groups.setdefault(head, []).append(f"  {m.group(1)}  {note[:cut] if len(note) > 90 and cut > 0 else note}")
        tree = [row for head, rows in groups.items() for row in [f"[**{head}**](#{slug(head)})  {len(rows)} addresses"] + rows]
        return (f"The server answers {len(found)} addresses under `/api` and `/mcp`, and every one of them is on this page. The build checks that against `server.py`.\n\n"
                + "\n".join(["```tree"] + tree + ["```"]))
    for r in missing:
        warn(f"reference/http: {r} is answered by server.py and not described on the page")
    return "> [!WARNING]\n> These addresses are answered by the server and not described here yet: " + ", ".join(f"`{r}`" for r in missing) + "."


def doc_md(doc: Optional[str]) -> List[str]:
    """A docstring as Markdown: prose stays prose, an indented block stays as it was typed."""
    if not doc:
        return ["*Not described in the source yet.*", ""]
    out: List[str] = []
    for para in re.split(r"\n\s*\n", doc.strip("\n")):
        lines = para.split("\n")
        if all(line.startswith("  ") or not line.strip() for line in lines) or (len(lines) > 1 and all(re.search(r"\S {3,}\S", line) for line in lines)):
            out += ["```text"] + [line[2:] if line.startswith("  ") else line for line in lines] + ["```", ""]
        else:
            out += [" ".join(line.strip() for line in lines), ""]
    return out


def signature(node: ast.AST, prefix: str = "") -> str:
    args = ast.unparse(node.args) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) else ", ".join(ast.unparse(b) for b in getattr(node, "bases", []))
    returns = f" -> {ast.unparse(node.returns)}" if getattr(node, "returns", None) else ""
    name = prefix + node.name
    one = f"{name}({args}){returns}"
    if isinstance(node, ast.ClassDef):
        return f"class {name}({args})" if args else f"class {name}"
    if len(one) <= 96:
        return one
    parts, depth, piece = [], 0, ""
    for ch in args:
        depth += ch in "([{"
        depth -= ch in ")]}"
        if ch == "," and depth == 0:
            parts.append(piece.strip())
            piece = ""
        else:
            piece += ch
    parts.append(piece.strip())
    return f"{name}(\n    " + ",\n    ".join(p for p in parts if p) + f"\n){returns}"


def python_modules() -> List[Dict[str, Any]]:
    root = PKG / "cyberstudio"
    mods = []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        if "__pycache__" in rel or rel == "__main__.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        dotted = "cyberstudio." + rel[:-3].replace("/", ".")
        dotted = dotted[:-len(".__init__")] if dotted.endswith(".__init__") else dotted
        public = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and not n.name.startswith("_")]
        consts = []
        for n in tree.body:
            if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name) and re.fullmatch(r"[A-Z][A-Z0-9_]+", n.targets[0].id):
                try:
                    value = ast.literal_eval(n.value)
                except (ValueError, SyntaxError):
                    continue
                shown = json.dumps(value, ensure_ascii=False) if isinstance(value, (str, int, float, bool, list, tuple)) else ""
                if shown and len(shown) <= 110:
                    consts.append((n.targets[0].id, shown))
        imports = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names} | \
                  {(n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and not n.level}
        mods.append({"name": dotted, "rel": "CyberAgent/cyberstudio/" + rel, "doc": ast.get_docstring(tree), "public": public, "consts": consts,
                     "needs": sorted(imports & {"numpy", "mujoco"}), "lines": len(path.read_text(encoding="utf-8").splitlines())})
    return [m for m in mods if m["doc"] or m["public"]]


def python_pages(site: Site, index: Page) -> List[Page]:
    pages = []
    for m in python_modules():
        out = [f"# `{m['name']}`", ""]
        out += doc_md(m["doc"])
        out += [f'<p class="tags"><span class="tag">{m["lines"]} lines</span>{"<span class=" + chr(34) + "tag rw" + chr(34) + ">imports " + " and ".join(m["needs"]) + "</span>" if m["needs"] else ""}</p>', "",
                f"Source: [`{m['rel']}`](/{m['rel']})", ""]
        if m["consts"]:
            out += ["## Constants", "", "| Name | Value |", "|---|---|"] + [f"| `{k}` | `{cell(v)}` |" for k, v in m["consts"]] + [""]
        funcs = [n for n in m["public"] if not isinstance(n, ast.ClassDef)]
        classes = [n for n in m["public"] if isinstance(n, ast.ClassDef)]
        if funcs:
            out += ["## Functions", ""]
            for n in funcs:
                out += [f"### `{n.name}`", "", "```python", signature(n), "```", ""] + doc_md(ast.get_docstring(n))
        if classes:
            out += ["## Classes", ""]
            for n in classes:
                out += [f"### `{n.name}`", "", "```python", signature(n), "```", ""] + doc_md(ast.get_docstring(n))
                methods = [f for f in n.body if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)) and not f.name.startswith("_")]
                for f in methods:
                    out += [f"#### `{n.name}.{f.name}`", "", "```python", signature(f), "```", ""] + doc_md(ast.get_docstring(f))
        path = "reference/python/" + m["name"]
        page = Page(path, f"{PAGES_REL}/{path}.md", "\n".join(out), index.section)
        page.nav = m["name"].replace("cyberstudio.", "", 1) if m["name"] != "cyberstudio" else "cyberstudio"
        page.meta.update({"kind": "reference", "source": m["rel"], "summary": ""})
        pages.append(page)
    return pages


def gen_python(site: Site, page: Page, options: Dict[str, str]) -> str:
    mods = python_modules()
    public = sum(len(m["public"]) for m in mods)
    described = sum(1 for m in mods for n in m["public"] if ast.get_docstring(n))
    site.stats.update({"modules": len(mods), "functions": public, "described": described})
    out = [f"The package has **{len(mods)} modules** with **{public} public functions and classes**. {described} of them say in the source what they do; "
           f"the other {public - described} are listed with their signature and marked as not described yet. This index and every page under it are read from the "
           "source files each time the manual is built. Nothing is imported or run to make them.", ""]
    out += ["## The package as a tree", "", "Every line is one module. The number at its end counts its public functions and classes; a module with none shows no number.", "", "```tree"]
    listed, folders = {m["name"] for m in mods}, set()
    for m in sorted(mods, key=lambda m: m["name"]):
        parts = m["name"].split(".")
        for k in range(1, len(parts)):   # a folder that says nothing about itself still holds its modules
            above = ".".join(parts[:k])
            if above not in listed and above not in folders:
                folders.add(above)
                out.append("  " * (k - 1) + f"`{parts[k - 1]}`")
        tail = " · ".join(([str(len(m["public"]))] if m["public"] else []) + (["imports " + " and ".join(m["needs"])] if m["needs"] else []))
        out.append("  " * (len(parts) - 1) + f"[`{parts[-1]}`](python/{m['name']}.md)  {first_sentence(m['doc'] or '') or 'Not described in the source yet.'}" + (f" <i>{tail}</i>" if tail else ""))
    out += ["```", ""]
    return "\n".join(out)


def python_parts() -> List[Tuple[str, str, int]]:
    """The folders of the package that hold modules of their own: (name, what its first lines say, how many modules)."""
    mods = python_modules()
    names = sorted({".".join(m["name"].split(".")[:2]) for m in mods if m["name"].count(".") > 1})
    said = {m["name"]: first_sentence(m["doc"] or "") for m in mods}
    return [(name, said.get(name, ""), sum(1 for m in mods if m["name"].startswith(name + "."))) for name in names]


def gen_map(site: Site, page: Page, options: Dict[str, str]) -> str:
    """The pages of the manual as one tree, each with the note its own file gives. `part=Reference` draws one part,
    and goes one level into the pages that are written from the code."""
    part = options.get("part", "").replace("-", " ")
    counts = {key: str(value) for key, value in site.stats.items()}
    to = lambda p: posixpath.relpath(p.src, posixpath.dirname(page.src))

    def note(p: Page) -> str:
        text = p.meta.get("note", "")
        if not text:
            warn(f"{p.src}: the page has no note, and the map of the manual needs one line about it")
        return re.sub(r"\{(\w+)\}", lambda m: counts.get(m.group(1), ""), text)

    out = ["```tree"]
    for section in site.config["sections"]:
        if part and section["title"] != part:
            continue
        pages = [site.by_src[f"{PAGES_REL}/{name}.md"] for name in section["pages"]]
        first = next((p for p in pages if p.path == "" or p.path.endswith("/index")), None)
        depth = 0 if part else 1
        if not part:
            title = f"**{section['title']}**"
            out.append((f"[{title}]({to(first)})" if first and first is not page else title) + f"  {section.get('say', '')}")
        for p in pages:
            if p is first or p is page:
                continue
            out.append("  " * depth + f"[{p.nav}]({to(p)})  {note(p)}")
            if part and p.path == "reference/mcp":
                out += ["  " * (depth + 1) + f"[{g['title']}]({to(p)}#{slug(g['title'])})  {len(g['tools'])} tools" for g in site.config["mcp_groups"]]
            if part and p.path == "reference/python":
                out += ["  " * (depth + 1) + (f"[`{name}`](python/{name}.md)" if f"{PAGES_REL}/reference/python/{name}.md" in site.by_src else f"`{name}`") + f"  {said} <i>{n} modules</i>"
                        for name, said, n in python_parts()]
    return "\n".join(out + ["```"])


GENERATORS = {"mcp": gen_mcp, "cli": gen_cli, "events": gen_events, "routes": gen_routes, "python": gen_python, "map": gen_map}


def main() -> int:
    ap = argparse.ArgumentParser(description="Build the CyberStudio manual as a static site.")
    ap.add_argument("--out", default=str(HERE / "_site"), help="Folder to write. It is emptied first")
    ap.add_argument("--serve", type=int, metavar="PORT", help="Serve the folder on 127.0.0.1 after building")
    ap.add_argument("--check", action="store_true", help="Exit with 1 when the build has a warning")
    ap.add_argument("--app", metavar="ADDRESS", help="Where the screens of the app are, seen from the top of the manual: ../ when the manual "
                    "is the folder manual/ of the app, or a full address. Without it the manual stands alone and names no screen")
    ap.add_argument("--static", action="store_true", help="The app next to the manual is a static copy: its screens are folders")
    ap.add_argument("--without", default="", metavar="ROUTES", help="Screens the app next to the manual does not have, for example /workspace,/arena")
    args = ap.parse_args()
    site = Site(Path(args.out).resolve(), app=args.app, static=args.static, without=[r for r in args.without.split(",") if r])
    try:
        from cyberstudio import __version__
        site.stats["version"] = __version__
    except ImportError:
        pass
    site.render()
    site.write()
    words = sum(len(strip_tags(p.html).split()) for p in site.pages)
    print(f"manual: {len(site.pages)} pages, about {words:,} words, {len(site.media)} pictures -> {site.out}")
    print("  " + ", ".join(f"{k} {v}" for k, v in site.stats.items()))
    for w in warnings:
        print("  warning:", w)
    if args.check and warnings:
        return 1
    if args.serve:
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(site.out))
        with http.server.ThreadingHTTPServer(("127.0.0.1", args.serve), handler) as server:
            print(f"  http://127.0.0.1:{args.serve}/")
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
