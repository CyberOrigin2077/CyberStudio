"""Christmas assembly, rendered as plain terminal cells without a graphics protocol."""
from __future__ import annotations

import os
import select
import shutil
import sys
import time
import unicodedata
from contextlib import contextmanager
from itertools import zip_longest

from cyberstudio import __version__
from .assembly import SETTLED, scene

# Mac Terminal often omits COLORFGBG. Use its native foreground for the
# first half of the wordmark and body copy when the background is unknown.
_DEFAULT = -1
_DARK = dict(W=231, H=152, G=109, D=240, B=237, M=121, T=42, g=35, h=23,
             Y=221, y=214, b=130, R=160, r=203, n=66, N=152, L=230, P=217)
_LIGHT = dict(_DARK, W=152, H=109, G=66, D=240, B=235, M=43, T=35, g=29, h=23,
              Y=214, y=172, r=196, n=152, N=109, L=220, P=203)
# Text colours are independent of the little lights on the tree.
# (heading, accent, secondary text, divider)
_TEXT = {True: (130, 23, 240, 249), False: (221, 121, 109, 240),
         None: (_DEFAULT, 29, _DEFAULT, 245)}


def background() -> bool | None:
    theme = os.environ.get("CYBERSTUDIO_THEME", "").lower()
    if theme in ("dark", "light"):
        return theme == "light"
    bg = os.environ.get("COLORFGBG", "").split(";")[-1]
    if bg in ("7", "15", "231", "255"):
        return True
    if bg in ("0", "8", "16", "232"):
        return False
    return None


_NAME = """\
 WW     W            MM           M M
W       W           M    M        M
W   W W WW  WWW W W M   MMM M M  MM M MMM
W   W W W W W W WW  MMM  M  M M M M M M M
W   W W W W WWW W     M  M  M M M M M M M
W   W W W W W   W     M  M  M M M M M M M
 WW WWW WW  WWW W   MM   MM MMM  MM M MMM
      W
    WW""".splitlines()


def _pixels(bitmap: list[str], palette: dict[str, int]) -> list[str]:
    rows = []
    for top, bottom in zip_longest(bitmap[::2], bitmap[1::2], fillvalue=""):
        cells = []
        previous = ""
        for a, b in zip_longest(top, bottom, fillvalue=" "):
            fg, bg = palette.get(a), palette.get(b)
            if fg is None and bg is None:
                code, char = "", " "
            elif _DEFAULT in (fg, bg):
                # The monochrome part of the wordmark uses the native ink.
                code = ""
                char = "█" if fg == bg else ("▀" if fg == _DEFAULT else "▄")
            elif fg is None:
                code, char = f"38;5;{bg}", "▄"
            elif fg == bg:
                code, char = f"38;5;{fg}", "█"
            else:
                code, char = f"38;5;{fg}", "▀"
                if bg is not None:
                    code += f";48;5;{bg}"
            if code != previous:
                cells.append(f"\033[0;{code}m" if code else "\033[0m")
                previous = code
            cells.append(char)
        rows.append("".join(cells) + ("\033[0m" if previous else ""))
    return rows


def artwork(columns: int, lines: int, light: bool | None, elapsed: float) -> list[str]:
    if columns >= 64 and lines >= 20:
        small = False
    elif columns >= 44 and lines >= 15:
        small = True
    else:
        return []
    return _pixels(scene(elapsed, small), _DARK if light is False else _LIGHT)



def _grid(columns: int, lines: int) -> bool:
    return columns >= 80 and lines >= 20


def _width(label: str) -> int:
    return sum(2 if unicodedata.east_asian_width(c) in "FW" else 1 for c in label)


def draw(columns: int, lines: int, *, color: bool, light: bool | None,
         elapsed: float = SETTLED, selected: int = 0, navigation: bool = True) -> str:
    """Draw the four controls in the same spatial order used by the arrow keys."""
    gold, accent, secondary, divider = _TEXT[light]
    art = artwork(columns, lines, light, elapsed) if color else []
    wide = _grid(columns, lines)

    def ink(text: str, index: int) -> str:
        return f"\033[38;5;{index}m{text}\033[0m" if color and index != _DEFAULT else text

    def item(index: int, label: str) -> str:
        active = index == selected
        text = ("› " if active else "  ") + f"[{index + 1}] {label}"
        if wide:
            text += " " * ((21 if index % 2 == 0 else 18) - _width(text))
        if color and active:
            # The selected row owns both its foreground and its background.
            fg, bg = (16, 121) if light is False else (231, 23)
            return f"\033[1;38;5;{fg};48;5;{bg}m{text}\033[0m"
        return text

    edition = ink("✦  CHRISTMAS EDITION", gold)
    version = ink("v" + __version__, secondary)
    name = "\033[1mCyberStudio\033[0m" if color else "CyberStudio"
    labels = ("Claude Code", "Codex", "本机动力学演练", "打开工作台")
    fresh=os.getenv("CYBERSTUDIO_FIRST_USE")=="1"
    if fresh:labels=("Claude Code","Codex","查看原始示范","查看实验记录")
    if columns < 24:
        labels = ("Claude", "Codex", "示范" if fresh else "演练", "记录" if fresh else "工作台")
    options = [item(i, label) for i, label in enumerate(labels)]
    if wide:
        options = [options[0] + "  " + options[1], options[2] + "  " + options[3]]
    if not navigation:
        keys = "1–4 回车  [q] 退出"
    elif wide:
        keys = "↑ ↓ ← → 选择    ↵ 确认    [q] 退出"
    else:
        keys = "↑↓ 选择 ↵ 确认 [q] 退出" if columns >= 28 else "↑↓  ↵ 确认  [q]"
    hint = ink(keys, secondary)
    if wide and art:
        logo = _pixels(_NAME, {"W": _DEFAULT, "M": accent})
        right = ["", edition + " " * 15 + version, "", *logo,
                 ink("A robotics lab for your coding agent.", secondary), "",
                 options[0], "", options[1], "", hint]
        gap = 3
    elif len(art) == 15:
        right = ["", edition, "", name + "  " + version, "",
                 ink("A robotics lab for", secondary), ink("your coding agent.", secondary),
                 "", *options, "", hint, ""]
        gap = 3
    elif art:
        right = [edition, name + "  " + version, "", *options, hint]
        gap = 1
    else:
        head = [f"  * {name} *"]
        if columns >= 32 and lines >= 14:
            head = [f"     *     {name}  {version}", r"    /o\    Christmas Edition",
                    r"   /_o_\   F501", "     |"]
        rows = [*head, *("  " + option for option in options), "  " + hint]
        if lines >= 12 and columns >= 32:
            rows.append("  宿主会收到指令与工具摘要")
        return "\n".join(rows)

    rows = [""] if lines >= 22 else []
    for picture, label in zip(art, right, strict=True):
        rows.append("  " + picture + " " * gap + label)
    if lines >= 22:
        rows.append("")
    rows.append("  " + ink("─" * min(77, columns - 4), divider))
    caption = ink("F501", accent) + "  /  Apollo + CyberHand"
    if columns >= 64:
        caption += ink("     新研究  ·  从示范开始" if fresh else "     本机 MuJoCo  ·  T2a 强化学习", secondary)
    rows.append("  " + caption)
    notice = ("连接后，宿主会收到你的任务指令和必要的工具摘要。"
              if columns >= 54 else "连接后，宿主会收到指令和工具摘要。")
    rows.append("  " + ink(notice, secondary))
    return "\n".join(rows)


def _update(previous: list[str], current: list[str], distance: int) -> str:
    """Replace changed rows only. The cursor rests on the line after the banner."""
    cursor = distance
    moves = []
    for row in reversed(range(len(current))):
        if previous[row] != current[row]:
            moves.append(f"\033[{cursor-row}A\r{current[row]}\033[K")
            cursor = row
    return "\0337" + "".join(moves) + "\0338" if moves else ""


def _color() -> bool:
    return sys.stdout.isatty() and "NO_COLOR" not in os.environ and os.getenv("TERM") != "dumb"


def show() -> None:
    """Static fallback for a stream without terminal control."""
    print(draw(*shutil.get_terminal_size(), color=_color(), light=background(), navigation=False))


def _move(index: int, key: str, grid: bool) -> int:
    if grid and key in ("up", "down", "left", "right"):
        # Two rows, two columns. Wrap along the requested axis only.
        return index ^ (2 if key in ("up", "down") else 1)
    return (index + (-1 if key in ("up", "left", "backtab") else 1)) % 4


def _read_key(fd: int) -> str:
    """Read one key, including split CSI and SS3 sequences from terminal emulators."""
    key = os.read(fd, 1)
    if key != b"\x1b":
        if key in (b"", b"q", b"Q", b"\x03", b"\x04"):
            return "quit"
        if key in (b"\r", b"\n"):
            return "enter"
        if key in (b"\x7f", b"\x08"):
            return "back"
        if key == b"\t":
            return "tab"
        return key.decode("ascii") if key in b"123456789" else ""
    # Swallow the full escape sequence. A parameter such as 1 in ESC[1;2C
    # must never become a numeric shortcut.
    seq = bytearray()
    while len(seq) < 32:
        if not select.select([fd], [], [], .12)[0]:
            return "back" if not seq else ""
        char = os.read(fd, 1)
        if not char:
            return "quit"
        seq.extend(char)
        if len(seq) == 1:
            if char not in (b"[", b"O"):
                return ""
        elif b"@" <= char <= b"~":
            if seq == b"[200~":
                # Pasting a terminal command must not launch a model or a training run.
                tail = bytearray()
                while not tail.endswith(b"\x1b[201~"):
                    if not select.select([fd], [], [], .25)[0]:
                        break
                    chunk = os.read(fd, 1)
                    if not chunk:
                        return "quit"
                    tail = tail[-5:] + chunk
                return ""
            return {b"A": "up", b"B": "down", b"C": "right", b"D": "left", b"Z": "backtab"}.get(char, "")
    return ""


@contextmanager
def _screen(fd: int):
    """Keep terminal changes scoped to the menu, including quit and exceptions."""
    import termios

    original = termios.tcgetattr(fd)
    attrs = termios.tcgetattr(fd)
    attrs[3] &= ~(termios.ECHO | termios.ICANON | termios.IEXTEN | termios.ISIG)
    attrs[6][termios.VMIN], attrs[6][termios.VTIME] = 1, 0
    try:
        termios.tcsetattr(fd, termios.TCSANOW, attrs)
        sys.stdout.write("\033[?1049h\033[?25l\033[?2004h")
        yield
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, original)
        sys.stdout.write("\033[?2004l\033[?25h\033[?1049l")
        sys.stdout.flush()


def choose() -> str:
    """Handle navigation and animation in one event loop, without echoing input."""
    try:
        fd = sys.stdin.fileno()
    except (AttributeError, OSError):
        fd = -1
    if os.name != "posix" or not sys.stdout.isatty() or not os.isatty(fd) or os.getenv("TERM") == "dumb":
        show()
        while True:
            reply = input("  CyberStudio › ").strip().lower()
            if reply in ("", "1", "2", "3", "4"):
                return reply or "1"
            if reply in ("q", "quit", "exit"):
                return "q"

    color, light = _color(), background()
    animate = color and os.environ.get("CYBERSTUDIO_MOTION") != "0"
    index = 0
    size = None
    previous = []
    dirty = True
    started = time.monotonic()
    with _screen(fd):
        while True:
            dimensions = shutil.get_terminal_size()
            elapsed = time.monotonic() - started if animate else SETTLED
            if dimensions != size or dirty or animate:
                frame = draw(*dimensions, color=color, light=light, elapsed=elapsed, selected=index)
                rows = frame.split("\n")
                if size != dimensions:
                    sys.stdout.write("\033[H\033[2J" + frame + "\n")
                else:
                    sys.stdout.write(_update(previous, rows, len(rows)))
                sys.stdout.flush()
                previous, size, dirty = rows, dimensions, False
            interval = 1/12 if animate and elapsed < SETTLED else .2
            if not select.select([fd], [], [], interval)[0]:
                continue
            key = _read_key(fd)
            if key in ("quit","back"):
                return "q"
            if key == "enter":
                return str(index + 1)
            if key in ("1", "2", "3", "4"):
                return key
            if key:
                index = _move(index, key, _grid(*size))
                dirty = True

