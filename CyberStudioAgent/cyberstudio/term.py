"""Terminal output shared by the one-shot commands and the interactive session: colour that knows when to stay off,
aligned tables and bars. Standard library only."""

import os
import re
import shutil
import sys
import unicodedata
from typing import List, Optional, Sequence, Tuple, Union

_CODES = {"bold": "1", "dim": "2", "red": "31", "green": "32", "yellow": "33", "cyan": "36"}
_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")

# A table cell is its text, or the text followed by the style names to paint it with.
Cell = Union[str, Tuple[str, ...]]


def strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text)


def display_width(text: str) -> int:
    """Columns a string takes on screen: colour codes take none, Chinese characters take two."""
    text = _ANSI_RE.sub("", text)
    return sum(0 if unicodedata.combining(ch) else 2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


class Style:
    """What the stream being written to can show. `tty` picks the terminal layout; `color` adds ANSI codes to it."""

    def __init__(self, tty: bool = False, color: bool = False, unicode: bool = True, width: int = 100) -> None:
        self.tty = tty
        self.color = color
        self.unicode = unicode
        self.width = width

    @classmethod
    def detect(cls, stream=None, no_color: bool = False) -> "Style":
        """Colour only on a terminal, and not when `NO_COLOR` is set, `--no-color` was given or the terminal is dumb."""
        stream = sys.stdout if stream is None else stream
        try:
            tty = bool(stream.isatty())
        except (AttributeError, ValueError):
            tty = False
        color = tty and not no_color and not os.environ.get("NO_COLOR") and os.environ.get("TERM") != "dumb"
        encoding = getattr(stream, "encoding", None)
        unicode_ok = encoding is None or encoding.lower().replace("-", "").startswith("utf")
        width = shutil.get_terminal_size((100, 24)).columns if tty else 100
        return cls(tty=tty, color=color, unicode=unicode_ok, width=max(60, width))

    def paint(self, text: str, *names: str) -> str:
        if not self.color or not names or not text:
            return text
        return "\033[" + ";".join(_CODES[n] for n in names) + "m" + text + "\033[0m"

    def bold(self, text: str) -> str:
        return self.paint(text, "bold")

    def dim(self, text: str) -> str:
        return self.paint(text, "dim")

    def ok(self, text: str) -> str:
        return self.paint(text, "green")

    def warn(self, text: str) -> str:
        return self.paint(text, "yellow")

    def bad(self, text: str) -> str:
        return self.paint(text, "red")

    def accent(self, text: str) -> str:
        return self.paint(text, "cyan")

    def dot(self) -> str:
        return "·" if self.unicode else "-"


def _cell(cell: Cell) -> Tuple[str, Tuple[str, ...]]:
    return (cell, ()) if isinstance(cell, str) else (str(cell[0]), tuple(cell[1:]))


def table(st: Style, headers: Sequence[str], rows: Sequence[Sequence[Cell]], right: Sequence[int] = (),
          indent: int = 2, gap: int = 2) -> List[str]:
    """Aligned columns. Widths are measured on the plain text, so colour never shifts a column."""
    cells = [[_cell(c) for c in row] for row in rows]
    cols = max([len(headers)] + [len(r) for r in cells]) if (headers or cells) else 0
    widths = [0] * cols
    for i, h in enumerate(headers):
        widths[i] = display_width(h)
    for row in cells:
        for i, (txt, _) in enumerate(row):
            widths[i] = max(widths[i], display_width(txt))

    def line(row: Sequence[Tuple[str, Tuple[str, ...]]]) -> str:
        parts = []
        for i, (txt, names) in enumerate(row):
            pad = " " * (widths[i] - display_width(txt))
            painted = st.paint(txt, *names)
            parts.append(pad + painted if i in right else painted + pad)
        return (" " * indent + (" " * gap).join(parts)).rstrip()

    out = [line([(h, ("dim",)) for h in headers])] if any(headers) else []
    return out + [line(row) for row in cells]


def bar(st: Style, fraction: float, cells: int = 16, tone: Optional[str] = None) -> str:
    """A horizontal bar for a share between 0 and 1. `tone` is a style name; without one the bar is green at or
    above 75%, yellow from 40% and red below."""
    fraction = max(0.0, min(1.0, float(fraction)))
    if not st.unicode:
        full = int(round(fraction * cells))
        filled, rest = "#" * full, "." * (cells - full)
    else:
        eighths = int(round(fraction * cells * 8))
        full, part = divmod(eighths, 8)
        filled = "█" * full + (" ▏▎▍▌▋▊▉"[part] if part else "")
        rest = "░" * (cells - len(filled))
    if tone is None:
        tone = "green" if fraction >= 0.75 else "yellow" if fraction >= 0.4 else "red"
    return st.paint(filled, tone) + st.dim(rest)


def wrap(text: str, width: int, indent: str = "") -> List[str]:
    """Word wrap that counts wide characters and never splits inside a word."""
    out: List[str] = []
    for para in str(text).split("\n"):
        line = ""
        for word in para.split(" "):
            candidate = word if not line else line + " " + word
            if line and display_width(indent + candidate) > width:
                out.append(indent + line)
                line = word
            else:
                line = candidate
        out.append((indent + line).rstrip())
    return out
