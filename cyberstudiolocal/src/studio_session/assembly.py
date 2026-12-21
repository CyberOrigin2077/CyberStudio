"""Pixel scene for the Christmas menu. Coordinates are half terminal rows."""
from __future__ import annotations

import math

# The star travels with the wrist until it reaches the tree. Its socket stays
# fixed while the jaws open and the wrist lifts clear.
PLACED = 1.65
RELEASED = PLACED + .36
SETTLED = RELEASED + 1.35
_TREE = (
    "W", "WMH", "MTrgM", "Tgghg", "TgrggYh", "MMggghhMM",
    "Tgghg", "TgYggrh", "MTgrggggM", "TgggggMrghh", "MggYMMggggghM",
    "MWgghhhhgWM", "TgghYgh", "TgYggggrh", "Tggrggghggh", "TggghYggrgghh",
    "MMHHHghhhggHHMM", "ybb", "ybb",
)
_MINI_TREE = ("M", "TrM", "TgYgh", "MgggrgM", "Tgg", "TgrYg", "Tgggggh", "MrgYgggMM", "yb", "yb")


def _ease(x: float) -> float:
    t = min(1.0, max(0.0, x))
    return t * t * (3 - 2 * t)


def _wrist(t: float, small: bool) -> tuple[int, int, int]:
    """Reach across, lower the star, open, lift, then retract."""
    approach = _ease((t - .15) / .91)
    down = _ease((t - 1.06) / (PLACED - 1.06))
    lift = _ease((t - RELEASED) / .43)
    back = _ease((t - RELEASED - .43) / .92)
    x = 1 - approach + back
    y = down - lift
    gap = _ease((t - PLACED) / .30)
    if small:
        return 5 + round(4*x), 1 + round(y), 2 + round(gap)
    return 9 + round(9*x), 1 + round(3*y), 3 + round(2*gap)


def scene(t: float, small: bool = False) -> list[str]:
    """Render a deterministic frame. Snow is behind the arm, never in the menu."""
    w, h = (17, 16) if small else (33, 30)
    pixels = [[" "] * w for _ in range(h)]

    def put(x: int, y: int, color: str) -> None:
        if 0 <= x < w and 0 <= y < h:
            pixels[y][x] = color

    def stamp(x: int, y: int, *rows: str) -> None:
        for j, row in enumerate(rows, y):
            for i, pixel in enumerate(row, x):
                if pixel != " ":
                    put(i, j, pixel)

    for i in range(9 if small else 22):
        # Two depths, with independent fall speeds and a gentle lateral drift.
        x = (i * 13 + 1 + round(1.4 * math.sin(.96*t + i))) % w
        y = (i * 7 + int(t * (2.2 + i % 5 * .61))) % h
        if not small and i % 8 == 0:
            stamp(x-1, y-1, " n ", "nNn", " n ")
        else:
            put(x, y, "n" if i % 3 else "N")

    tx, ty = (5, 6) if small else (9, 11)
    tree = _MINI_TREE if small else _TREE
    for row, pattern in enumerate(tree):
        for i, pixel in enumerate(pattern):
            x = tx - len(pattern)//2 + i
            if pixel in "Yr":
                age = t - RELEASED - row * (.095 if small else .058)
                if age < 0:
                    pixel = "h"
                elif age < .17 or (age + x * .31) % 3.2 < .32:
                    pixel = "L" if pixel == "Y" else "P"
            put(x, ty + row, pixel)

    wx, wy, gap = _wrist(t, small)
    # The two equal-length links meet at the outward solution for the elbow.
    bx, by, reach, length = (12, 13, 5, 6.4) if small else (23, 24, 11, 12)
    ax, ay = wx + reach, wy
    dx, dy = ax - bx, ay - by
    bend = math.sqrt(max(0., length**2 / (dx*dx + dy*dy) - .25))
    ex, ey = round((ax+bx)/2 - dy*bend), round((ay+by)/2 + dx*bend)

    def link(x0: int, y0: int, x1: int, y1: int) -> None:
        # Both links run upwards. Horizontal scanlines keep the metal shading
        # continuous on the small pixel grid as the joints change angle.
        for y in range(y1, y0 + 1):
            f = (y - y0) / (y1 - y0)
            x = round(x0 + (x1 - x0) * f)
            band = .43 < f < .59
            if small:
                stamp(x-1, y, "gD" if band else "HD")
            else:
                stamp(x-2, y, "gMTgB" if band else "HWHGD")

    link(bx, by, ex, ey)
    link(ex, ey, ax, ay)
    if small:
        stamp(0, 12, "Y Y", "rYr", "rYr", "RYR")
        stamp(10, 14, "GHHHHG", "DBTTBD")
        stamp(wx, wy-1, "HHHHH", "DDGGG")
        for x, y in [(bx, by), (ex, ey), (ax, ay)]:
            stamp(x-1, y-1, " H ", "HTD", " D ")
        stamp(wx-1, wy, "GDG")
        stamp(wx-gap, wy+1, "H", "G")
        stamp(wx+gap, wy+1, "H", "G")
    else:
        stamp(0, 25, " Y Y ", "rrYrr", "rRYRr", "rRYRr", "RRYRR")
        stamp(13, 26, "Y Y", "rrYrr", "rRYRr", "RRYRR")
        stamp(wx, wy-1, "H" * reach, "WWWGGWWWWWW", "GGGDDGGGGGG")
        for x, y in [(bx, by), (ex, ey), (ax, ay)]:
            stamp(x-2, y-2, " GHG ", "GHWHD", "HDTgB", "GDMgB", " BDB ")
        stamp(19, 26, " GHHHHHHHHHG ", "GWWWWWWWWWWHG", "DHHDDDDDDDHHD", "DBBTTTTBBBBBD")
        stamp(wx-1, wy-1, "HHH", "WgH", "GDG")
        stamp(wx-gap+1, wy+2, "D" * (2*gap - 1))
        stamp(wx-gap, wy+3, "H", "G", "D")
        stamp(wx+gap, wy+3, "H", "G", "D")

    sx, sy = (wx, wy + (2 if small else 5)) if t < PLACED else (tx, ty - 2)
    if small:
        stamp(sx-1, sy-1, " Y ", "YLY", "y y")
    else:
        stamp(sx-2, sy-2, "  Y  ", "  L  ", "YYLYY", " YYY ", "y   y")
        if RELEASED < t < RELEASED + .65:
            r = 4 + round((t - RELEASED) * 5)
            for side in (-1, 1):
                put(sx + side*r, sy, "L")
                put(sx + side*(r-1), sy-2, "Y")
    return ["".join(row) for row in pixels]
