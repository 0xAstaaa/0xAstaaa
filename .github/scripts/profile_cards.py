#!/usr/bin/env python3
"""Render pixel-art profile cards for the GitHub profile README.

Everything is drawn from scratch: a built-in 5x7 bitmap font, hand-drawn
icons, a pixelated avatar and the contribution grid all become plain SVG
shapes, so the cards look the same everywhere and load no external fonts
or images.

Data comes from the GitHub GraphQL API as the authenticated user, which
includes private contributions. Only aggregate numbers and language names
are written out: never repository names, commit messages or code.

Environment:
  GH_TOKEN     Personal access token (classic) with the read:user scope.
               Add the repo scope as well if languages from private
               repositories should count.
  GH_USERNAME  Login to report on (defaults to the token's owner).
  OUT_DIR      Output directory (default: assets).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import io
import json
import math
import os
import sys
import time
import urllib.error
import urllib.request

# Text for the header banner. Edit freely; the bitmap font is uppercase.
HEADER_GREETING = "HEY, I'M "
HEADER_NAME = "0XASTA"
# Shown under the name when no language data is available yet.
HEADER_FALLBACK = "I LOVE TECHNOLOGY NO MATTER WHO IS THE PUBLISHER."

API_URL = "https://api.github.com/graphql"
USER_AGENT = "pixel-profile-cards"

# --------------------------------------------------------------------------
# Palette (GitHub dark, so the cards sit naturally on the profile page)
# --------------------------------------------------------------------------

C = {
    "bg": "#0d1117",
    "panel": "#161b22",
    "border": "#30363d",
    "shadow": "#0e4429",
    "text": "#e6edf3",
    "muted": "#7d8590",
    "dim": "#30363d",
    "green": "#39d353",
    "blue": "#58a6ff",
    "purple": "#bc8cff",
    "orange": "#f0883e",
    "yellow": "#e3b341",
    "pink": "#f778ba",
}
LEVELS = ["#161b22", "#0e4429", "#006d32", "#26a641", "#39d353"]
SHINE = [None, "#1a6b34", "#1f9e4a", "#5ad66f", "#a6f0b0"]

# --------------------------------------------------------------------------
# 5x7 bitmap font. Rows are separated by "/", "#" is a lit pixel.
# --------------------------------------------------------------------------

_FONT = {
    "A": ".###./#...#/#...#/#####/#...#/#...#/#...#",
    "B": "####./#...#/#...#/####./#...#/#...#/####.",
    "C": ".###./#...#/#..../#..../#..../#...#/.###.",
    "D": "####./#...#/#...#/#...#/#...#/#...#/####.",
    "E": "#####/#..../#..../####./#..../#..../#####",
    "F": "#####/#..../#..../####./#..../#..../#....",
    "G": ".###./#...#/#..../#.###/#...#/#...#/.####",
    "H": "#...#/#...#/#...#/#####/#...#/#...#/#...#",
    "I": "###/.#./.#./.#./.#./.#./###",
    "J": "..###/...#./...#./...#./...#./#..#./.##..",
    "K": "#...#/#..#./#.#../##.../#.#../#..#./#...#",
    "L": "#..../#..../#..../#..../#..../#..../#####",
    "M": "#...#/##.##/#.#.#/#.#.#/#...#/#...#/#...#",
    "N": "#...#/#...#/##..#/#.#.#/#..##/#...#/#...#",
    "O": ".###./#...#/#...#/#...#/#...#/#...#/.###.",
    "P": "####./#...#/#...#/####./#..../#..../#....",
    "Q": ".###./#...#/#...#/#...#/#.#.#/#..#./.##.#",
    "R": "####./#...#/#...#/####./#.#../#..#./#...#",
    "S": ".####/#..../#..../.###./....#/....#/####.",
    "T": "#####/..#../..#../..#../..#../..#../..#..",
    "U": "#...#/#...#/#...#/#...#/#...#/#...#/.###.",
    "V": "#...#/#...#/#...#/#...#/#...#/.#.#./..#..",
    "W": "#...#/#...#/#...#/#.#.#/#.#.#/#.#.#/.#.#.",
    "X": "#...#/#...#/.#.#./..#../.#.#./#...#/#...#",
    "Y": "#...#/#...#/.#.#./..#../..#../..#../..#..",
    "Z": "#####/....#/...#./..#../.#.../#..../#####",
    "0": ".###./#...#/#..##/#.#.#/##..#/#...#/.###.",
    "1": ".#./##./.#./.#./.#./.#./###",
    "2": ".###./#...#/....#/...#./..#../.#.../#####",
    "3": "#####/...#./..#../...#./....#/#...#/.###.",
    "4": "...#./..##./.#.#./#..#./#####/...#./...#.",
    "5": "#####/#..../####./....#/....#/#...#/.###.",
    "6": "..##./.#.../#..../####./#...#/#...#/.###.",
    "7": "#####/....#/...#./..#../.#.../.#.../.#...",
    "8": ".###./#...#/#...#/.###./#...#/#...#/.###.",
    "9": ".###./#...#/#...#/.####/....#/...#./.##..",
    ".": "././././././#",
    ",": "../../../../../.#/#.",
    ":": "././#/././#/.",
    "!": "#/#/#/#/#/./#",
    "?": ".###./#...#/....#/...#./..#../...../..#..",
    "-": ".../.../.../###/.../.../...",
    "+": "...../..#../..#../#####/..#../..#../.....",
    "/": "....#/...#./...#./..#../.#.../.#.../#....",
    "%": "##..#/##..#/...#./..#../.#.../#..##/#..##",
    "#": ".#.#./.#.#./#####/.#.#./#####/.#.#./.#.#.",
    "(": "..#/.#./#../#../#../.#./..#",
    ")": "#../.#./..#/..#/..#/.#./#..",
    "[": "##/#./#./#./#./#./##",
    "]": "##/.#/.#/.#/.#/.#/##",
    "_": "...../...../...../...../...../...../#####",
    "&": ".##../#..#./#.#../.#.../#.#.#/#..#./.##.#",
    "@": ".###./#...#/#.###/#.#.#/#.###/#..../.###.",
    "<": "...#/..#./.#../#.../.#../..#./...#",
    ">": "#.../.#../..#./...#/..#./.#../#...",
    "=": "...../...../#####/...../#####/...../.....",
    "*": "...../#.#.#/.###./#####/.###./#.#.#/.....",
    "'": "#/#/././././.",
    "|": "#/#/#/#/#/#/#",
    "\u00b7": "./././#/././.",
}
FONT = {ch: tuple(src.split("/")) for ch, src in _FONT.items()}
FONT[" "] = ("...",) * 7
for _ch, _rows in FONT.items():
    assert len(_rows) == 7 and len({len(r) for r in _rows}) == 1, _ch

# --------------------------------------------------------------------------
# 9x9 icons. "#" takes the colour passed in; other letters are fixed.
# --------------------------------------------------------------------------

ICONS = {
    "commit": ".........|.........|...###...|..#...#..|###...###|"
              "..#...#..|...###...|.........|.........",
    "pr": ".#.......|###..#...|.#..####.|.#...#.#.|.#.....#.|"
          ".#.....#.|.#.....#.|###...###|.#.....#.",
    "issue": "..#####..|.#.....#.|#.......#|#...#...#|#..###..#|"
             "#...#...#|#.......#|.#.....#.|..#####..",
    "eye": ".........|...###...|.##...##.|#...#...#|#..###..#|"
           "#...#...#|.##...##.|...###...|.........",
    "star": "....#....|...###...|...###...|#########|.#######.|"
            "..#####..|..#####..|.###.###.|.##...##.",
    "lock": "...###...|..#...#..|..#...#..|.#######.|.#######.|"
            ".###.###.|.###.###.|.#######.|.#######.",
    "bolt": ".....##..|....##...|...##....|..######.|.....##..|"
            "....##...|...##....|..#......|.........",
    "calendar": "..#...#..|#########|#########|#.......#|#.#.#.#.#|"
                "#.......#|#.#.#.#.#|#.......#|#########",
    "flame": "....o....|....oo...|...ooo...|..oooo.o.|.oooyooo.|"
             ".ooyyyoo.|oooyyyooo|.ooyyyoo.|..ooooo..",
    "trophy": ".yyyyyyy.|y.yyyyy.y|y.yyyyy.y|.y.yyy.y.|...yyy...|"
              "....y....|....y....|..ooooo..|..ooooo..",
}
ICONS["linkedin"] = ("bbbbbbbbb|bwbbbbbbb|bbbbbbbbb|bwbwwwbbb|bwbwbbwbb|"
                     "bwbwbbwbb|bwbwbbwbb|bwbwbbwbb|bbbbbbbbb")
ICONS["mail"] = (".........|#########|##.....##|#.#...#.#|#..#.#..#|"
                 "#...#...#|#.......#|#########|.........")
ICON_FIXED = {"o": C["orange"], "y": C["yellow"], "b": "#0a66c2",
              "w": "#ffffff"}

# --------------------------------------------------------------------------
# Low-level drawing
# --------------------------------------------------------------------------


def pixel_grid(grid, x, y, s):
    """Draw a grid of colours (None = transparent) as merged row runs."""
    by_colour = {}
    for r, row in enumerate(grid):
        c = 0
        while c < len(row):
            colour = row[c]
            start = c
            while c < len(row) and row[c] == colour:
                c += 1
            if colour:
                run = (c - start) * s
                by_colour.setdefault(colour, []).append(
                    "M%d %dh%dv%dh-%dz" % (x + start * s, y + r * s, run, s, run))
    return "".join('<path fill="%s" d="%s"/>' % (colour, "".join(d))
                   for colour, d in by_colour.items())


def text_rows(text):
    rows = [""] * 7
    for index, ch in enumerate(text.upper()):
        glyph = FONT.get(ch, FONT["?"])
        sep = "." if index else ""
        rows = [row + sep + part for row, part in zip(rows, glyph)]
    return rows


def text_w(text, s):
    return len(text_rows(text)[0]) * s


def text(value, x, y, s, fill, anchor="start"):
    rows = text_rows(str(value))
    width = len(rows[0]) * s
    if anchor == "end":
        x -= width
    elif anchor == "middle":
        x -= width // 2
    grid = [[fill if px == "#" else None for px in row] for row in rows]
    return pixel_grid(grid, x, y, s)


def icon(name, x, y, s, colour):
    rows = ICONS[name].split("|")
    palette = dict(ICON_FIXED, **{"#": colour})
    grid = [[palette.get(px) for px in row] for row in rows]
    return pixel_grid(grid, x, y, s)


def dotted(x0, x1, y, colour, step=6, size=2):
    d = "".join("M%d %dh%dv%dh-%dz" % (x, y, size, size, size)
                for x in range(int(x0), int(x1), step))
    return '<path fill="%s" d="%s"/>' % (colour, d) if d else ""


def fmt(number):
    number = int(number)
    if number >= 100000:
        return "%dK" % round(number / 1000)
    if number >= 10000:
        return "%.1fK" % (number / 1000)
    return format(number, ",")


def stepped(x, y, w, h, u):
    """Polygon points for a rectangle with two-step pixel corners."""
    pts = [
        (x + 2 * u, y), (x + w - 2 * u, y), (x + w - 2 * u, y + u),
        (x + w - u, y + u), (x + w - u, y + 2 * u), (x + w, y + 2 * u),
        (x + w, y + h - 2 * u), (x + w - u, y + h - 2 * u),
        (x + w - u, y + h - u), (x + w - 2 * u, y + h - u),
        (x + w - 2 * u, y + h), (x + 2 * u, y + h), (x + 2 * u, y + h - u),
        (x + u, y + h - u), (x + u, y + h - 2 * u), (x, y + h - 2 * u),
        (x, y + 2 * u), (x + u, y + 2 * u), (x + u, y + u),
        (x + 2 * u, y + u),
    ]
    return " ".join("%d,%d" % p for p in pts)


STYLE = (
    "<style>"
    ".cur{animation:blink 1.1s steps(1) infinite}"
    "@keyframes blink{50%{opacity:0}}"
    ".pop{animation:pop .35s steps(3) both}"
    "@keyframes pop{0%{opacity:0}100%{opacity:1}}"
    ".tw{animation:tw 3.2s steps(1) infinite}"
    "@keyframes tw{50%{opacity:.15}}"
    ".typ{animation:typ .12s linear both}"
    "@keyframes typ{0%,90%{opacity:0}100%{opacity:1}}"
    "@media (prefers-reduced-motion:reduce){.cur,.pop,.tw,.typ"
    "{animation:none}}"
    "</style>"
)

SHADOW = 6
BODY_Y = 50


def frame(w, h, label, defs=""):
    """Opening tags plus the shadow, border and background of a window."""
    u = 3
    return [
        '<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" '
        'viewBox="0 0 %d %d" shape-rendering="crispEdges" role="img" '
        'aria-label="%s">' % (w + SHADOW, h + SHADOW, w + SHADOW,
                              h + SHADOW, label),
        STYLE,
        '<defs><pattern id="dots" width="8" height="8" '
        'patternUnits="userSpaceOnUse"><rect width="2" height="2" '
        'fill="#ffffff" fill-opacity="0.04"/></pattern>'
        '<clipPath id="inner"><polygon points="%s"/></clipPath>%s</defs>'
        % (stepped(3, 3, w - 6, h - 6, u), defs),
        '<polygon points="%s" fill="%s"/>' % (
            stepped(SHADOW, SHADOW, w, h, u), C["shadow"]),
        '<polygon points="%s" fill="%s"/>' % (stepped(0, 0, w, h, u),
                                               C["border"]),
        '<polygon points="%s" fill="%s"/>' % (
            stepped(3, 3, w - 6, h - 6, u), C["bg"]),
    ]


def shell(w, h, title, right, body, label):
    """Wrap card content in the shared pixel window frame."""
    out = frame(w, h, label) + [
        '<rect x="9" y="9" width="%d" height="%d" fill="url(#dots)"/>' % (
            w - 18, h - 18),
        # Title bar.
        '<rect x="9" y="9" width="%d" height="28" fill="%s"/>' % (
            w - 18, C["panel"]),
        text(">", 18, 16, 2, C["green"]),
    ]
    title_x = 18 + text_w(">", 2) + 8
    out.append(text(title, title_x, 16, 2, C["text"]))
    cursor_x = title_x + text_w(title, 2) + 4
    out.append('<rect class="cur" x="%d" y="16" width="10" height="14" '
               'fill="%s"/>' % (cursor_x, C["green"]))
    if right:
        out.append(text(right, w - 18, 16, 2, C["muted"], anchor="end"))
    out.extend(body)
    out.append("</svg>\n")
    return "\n".join(out)


# --------------------------------------------------------------------------
# Cards
# --------------------------------------------------------------------------

SMALL_W, SMALL_H = 420, 238


def level_of(total):
    """Playful level derived from lifetime contributions."""
    lv = int(math.sqrt(max(total, 0) / 5))
    low, high = 5 * lv * lv, 5 * (lv + 1) ** 2
    return min(lv, 99), (total - low) / (high - low)


def render_stats(stats):
    w, h = SMALL_W, SMALL_H
    body = []

    # Avatar, pixelated.
    grid = stats["avatar"]
    ps = 5
    size = len(grid) * ps
    ax, ay = 22, BODY_Y + 4
    body.append('<rect x="%d" y="%d" width="%d" height="%d" fill="%s"/>' % (
        ax - 3, ay - 3, size + 6, size + 6, C["border"]))
    body.append(pixel_grid(grid, ax, ay, ps))

    # Level and XP bar.
    lv, progress = level_of(stats["lifetime"]["contributions"])
    ly = ay + size + 14
    body.append(text("LV", ax, ly, 2, C["muted"]))
    body.append(text("%02d" % lv, ax + size, ly, 2, C["yellow"],
                     anchor="end"))
    by = ly + 22
    filled = min(10, int(progress * 10 + 0.5))
    for k in range(10):
        colour = C["yellow"] if k < filled else C["panel"]
        cls = ' class="pop" style="animation-delay:%dms"' % (400 + k * 60) \
            if k < filled else ""
        body.append('<rect%s x="%d" y="%d" width="6" height="8" '
                    'fill="%s"/>' % (cls, ax + 1 + k * 8, by, colour))
    body.append(text("XP " + fmt(stats["lifetime"]["contributions"]),
                     ax, by + 16, 1, C["muted"]))

    # Stat rows.
    life = stats["lifetime"]
    rows = [
        ("commit", C["green"], "COMMITS", life["commits"]),
        ("pr", C["purple"], "PULL REQUESTS", life["pull_requests"]),
        ("issue", C["orange"], "ISSUES", life["issues"]),
        ("eye", C["blue"], "REVIEWS", life["reviews"]),
        ("star", C["yellow"], "STARS EARNED", stats["stars"]),
        ("lock", C["pink"], "PRIVATE", life["private"]),
    ]
    cx = 132
    for index, (name, colour, label, value) in enumerate(rows):
        y = BODY_Y + 6 + index * 26
        value_text = fmt(value)
        label_end = cx + 26 + text_w(label, 2)
        value_start = w - 22 - text_w(value_text, 2)
        body.append('<g class="pop" style="animation-delay:%dms">'
                    % (index * 70))
        body.append(icon(name, cx, y - 2, 2, colour))
        body.append(text(label, cx + 26, y, 2, C["text"]))
        body.append(dotted(label_end + 8, value_start - 6, y + 12, C["dim"]))
        body.append(text(value_text, w - 22, y, 2, colour, anchor="end"))
        body.append("</g>")

    since = "SINCE " + stats["member_since"][:4]
    return shell(w, h, stats["username"], since, body,
                 "%s GitHub stats" % stats["username"])


def render_languages(stats):
    w, h = SMALL_W, SMALL_H
    body = []
    languages = stats["languages"][:6]

    if not languages:
        body.append(text("NO LANGUAGE DATA YET", w // 2, h // 2, 2,
                         C["muted"], anchor="middle"))

    bar_x, segments = 176, 20
    for index, lang in enumerate(languages):
        y = BODY_Y + 6 + index * 26
        colour = lang["color"] or C["muted"]
        name = lang["name"].upper()
        while text_w(name, 2) > 128:
            name = name[:-1]
        lit = max(1, int(lang["percent"] / 5 + 0.5))
        on = "".join("M%d %dh6v12h-6z" % (bar_x + k * 8, y + 1)
                     for k in range(lit))
        off = "".join("M%d %dh6v12h-6z" % (bar_x + k * 8, y + 1)
                      for k in range(lit, segments))
        body.append('<g class="pop" style="animation-delay:%dms">'
                    % (index * 90))
        body.append('<rect x="22" y="%d" width="10" height="10" '
                    'fill="%s"/>' % (y + 2, colour))
        body.append(text(name, 40, y, 2, C["text"]))
        if off:
            body.append('<path fill="%s" d="%s"/>' % (C["panel"], off))
        body.append('<path fill="%s" d="%s"/>' % (colour, on))
        body.append(text("%.1f%%" % lang["percent"], w - 22, y, 2,
                         C["muted"], anchor="end"))
        body.append("</g>")

    scope = ("PUBLIC + PRIVATE REPOS" if stats["repos"]["private_seen"]
             else "PUBLIC REPOS")
    body.append(text("BY CODE SIZE · " + scope, 22, BODY_Y + 6 + 6 * 26, 1,
                     C["muted"]))
    return shell(w, h, "LANGUAGES", "TOP %d" % len(languages), body,
                 "%s top languages" % stats["username"])


def quartiles(counts):
    active = sorted(count for count in counts if count > 0)
    if not active:
        return (1, 2, 3)

    def at(fraction):
        return active[min(len(active) - 1, int(len(active) * fraction))]

    first = at(0.25)
    second = max(at(0.50), first + 1)
    third = max(at(0.75), second + 1)
    return (first, second, third)


def bucket(count, cutoffs):
    if count <= 0:
        return 0
    for level, cutoff in enumerate(cutoffs, start=1):
        if count <= cutoff:
            return level
    return 4


def render_activity(stats):
    weeks = stats["weeks"]
    cell, pitch = 13, 15
    w = 880
    grid_w = len(weeks) * pitch - 2
    label_w = 26
    gx = (w - (label_w + grid_w)) // 2 + label_w
    body = []

    # Headline tiles.
    streak = stats["streak"]
    tiles = [
        ("bolt", C["yellow"], fmt(stats["last_year"]["contributions"]), "",
         "CONTRIBUTIONS"),
        ("flame", C["orange"], str(streak["current"]), "DAYS",
         "CURRENT STREAK"),
        ("trophy", C["yellow"], str(streak["longest"]), "DAYS",
         "LONGEST STREAK"),
        ("calendar", C["blue"], str(stats["active_days"]), "/ 365",
         "ACTIVE DAYS"),
    ]
    tile_w = (w - 44) // 4
    ty = BODY_Y + 4
    for index, (name, colour, value, unit, label) in enumerate(tiles):
        tx = 22 + index * tile_w
        body.append('<g class="pop" style="animation-delay:%dms">'
                    % (index * 90))
        body.append(icon(name, tx, ty, 3, colour))
        body.append(text(value, tx + 38, ty + 3, 3, C["text"]))
        if unit:
            body.append(text(unit, tx + 38 + text_w(value, 3) + 8, ty + 10,
                             2, C["muted"]))
        body.append(text(label, tx, ty + 40, 2, C["muted"]))
        body.append("</g>")

    sep_y = ty + 68
    body.append(dotted(22, w - 22, sep_y, C["dim"]))

    # Month and weekday labels.
    my = sep_y + 14
    gy = my + 14
    months = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN",
              "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
    seen = set()
    for index, week in enumerate(weeks):
        year, month, day = (int(p) for p in week[0]["date"].split("-"))
        if day <= 7 and month not in seen and index < len(weeks) - 2:
            seen.add(month)
            body.append(text(months[month - 1], gx + index * pitch, my, 1,
                             C["muted"]))
    for weekday, label in ((1, "MON"), (3, "WED"), (5, "FRI")):
        body.append(text(label, gx - label_w, gy + weekday * pitch + 3, 1,
                         C["muted"]))

    # Contribution grid, one column per week.
    counts = [d["count"] for week in weeks for d in week]
    cutoffs = quartiles(counts)
    for index, week in enumerate(weeks):
        x = gx + index * pitch
        cells = []
        for day in week:
            level = bucket(day["count"], cutoffs)
            y = gy + day["weekday"] * pitch
            cells.append('<rect x="%d" y="%d" width="%d" height="%d" '
                         'fill="%s"/>' % (x, y, cell, cell, LEVELS[level]))
            if level:
                cells.append('<rect x="%d" y="%d" width="3" height="3" '
                             'fill="%s"/>' % (x + 2, y + 2, SHINE[level]))
        body.append('<g class="pop" style="animation-delay:%dms">%s</g>'
                    % (300 + index * 14, "".join(cells)))

    # Footer: note and legend.
    fy = gy + 7 * pitch + 10
    body.append(text("PUBLIC + PRIVATE ACTIVITY · REPO NAMES AND CODE "
                     "NEVER EXPOSED", gx - label_w, fy + 1, 1, C["muted"]))
    right = gx + grid_w
    more_w = text_w("MORE", 1)
    lx = right - more_w - 6 - 5 * 12
    body.append(text("LESS", lx - 6, fy + 1, 1, C["muted"], anchor="end"))
    for level in range(5):
        body.append('<rect x="%d" y="%d" width="9" height="9" fill="%s"/>'
                    % (lx + level * 12, fy, LEVELS[level]))
    body.append(text("MORE", right, fy + 1, 1, C["muted"], anchor="end"))

    h = fy + 9 + 22
    updated = "UPDATED " + stats["generated_at"][:10]
    return shell(w, h, "ACTIVITY", updated, body,
                 "%s contribution activity" % stats["username"])


def typed(value, x, y, s, fill, start_ms, step_ms):
    """Text that appears one character at a time, like it is being typed."""
    out = []
    cursor = x
    for index, ch in enumerate(value.upper()):
        if index:
            cursor += s  # letter spacing
        if ch != " ":
            out.append('<g class="typ" style="animation-delay:%dms">%s</g>'
                       % (start_ms + index * step_ms,
                          text(ch, cursor, y, s, fill)))
        cursor += text_w(ch, s)
    return "".join(out), cursor


def moon(x, y, s):
    """Pixel crescent: a disc with an offset disc taken out of it."""
    n = 12
    grid = []
    for r in range(n):
        row = []
        for c in range(n):
            inside = (c - 5.5) ** 2 + (r - 5.5) ** 2 <= 5.6 ** 2
            bite = (c - 8.4) ** 2 + (r - 3.6) ** 2 <= 5.0 ** 2
            row.append("#e8dfc4" if inside and not bite else None)
        grid.append(row)
    return pixel_grid(grid, x, y, s)


def render_header(stats=None):
    """Wide pixel banner: night sky, skyline, name and a typed tagline."""
    import random

    rng = random.Random(1337)  # fixed seed: the scene never jumps around
    w, h = 880, 250
    sky = [("#0a0e17", 0), ("#0c1220", 60), ("#0f182b", 112),
           ("#121e35", 166)]

    # Checkerboard dither patterns where one sky band meets the next.
    defs = "".join(
        '<pattern id="d%d" width="4" height="4" patternUnits="userSpaceOnUse">'
        '<rect width="4" height="4" fill="%s"/><rect width="2" height="2" '
        'fill="%s"/><rect x="2" y="2" width="2" height="2" fill="%s"/>'
        '</pattern>' % (i, sky[i][0], sky[i + 1][0], sky[i + 1][0])
        for i in range(len(sky) - 1))

    title = HEADER_GREETING + HEADER_NAME
    languages = (stats or {}).get("languages") or []
    tagline = (" \u00b7 ".join(l["name"] for l in languages[:4])
               if languages else HEADER_FALLBACK)

    out = frame(w, h, "Hey, I'm %s" % HEADER_NAME.title(), defs)
    scene = []
    for index, (colour, top) in enumerate(sky):
        bottom = sky[index + 1][1] if index + 1 < len(sky) else h
        scene.append('<rect x="0" y="%d" width="%d" height="%d" fill="%s"/>'
                     % (top, w, bottom - top, colour))
        if index:
            scene.append('<rect x="0" y="%d" width="%d" height="8" '
                         'fill="url(#d%d)"/>' % (top - 4, w, index - 1))

    # Keep stars off the text so nothing ever overlaps it.
    scale = 7
    title_w = text_w(title, scale)
    tx = (w - title_w) // 2
    ty = 50
    tag_w = text_w(tagline, 2)
    gx = (w - tag_w) // 2
    gy = 128
    keep_out = [(tx - 16, ty - 12, tx + title_w + 24, ty + 7 * scale + 14),
                (gx - 16, gy - 10, gx + tag_w + 30, gy + 24),
                (742, 18, 812, 82)]

    def clear(x, y):
        return not any(a <= x <= c and b <= y <= d for a, b, c, d in keep_out)

    placed = 0
    while placed < 90:
        x, y = rng.randrange(12, w - 12), rng.randrange(12, 160)
        if not clear(x, y):
            continue
        placed += 1
        big = rng.random() < 0.16
        colour = rng.choice(["#e6edf3", "#c9d1d9", "#a5d6ff", "#ffe8a3"])
        delay = rng.randrange(0, 3200)
        cls = ' class="tw" style="animation-delay:%dms"' % delay \
            if rng.random() < 0.55 else ""
        if big:  # four-point sparkle
            d = ("M%d %dh2v2h-2z M%d %dh2v2h-2z M%d %dh2v2h-2z "
                 "M%d %dh2v2h-2z M%d %dh2v2h-2z" % (
                     x, y - 2, x - 2, y, x, y, x + 2, y, x, y + 2))
        else:
            d = "M%d %dh2v2h-2z" % (x, y)
        scene.append('<path%s fill="%s" d="%s"/>' % (cls, colour, d))

    scene.append(moon(752, 26, 4))

    # Skyline: a hazy back row, then a darker front row with lit windows.
    for layer, (colour, low, high) in enumerate(
            (("#0b1322", 34, 74), ("#070b13", 16, 52))):
        x = -rng.randrange(0, 20)
        while x < w:
            bw = rng.randrange(26, 60) if layer == 0 else rng.randrange(30, 72)
            bh = rng.randrange(low, high)
            scene.append('<rect x="%d" y="%d" width="%d" height="%d" '
                         'fill="%s"/>' % (x, h - bh, bw, bh, colour))
            if layer == 1:
                for wy in range(h - bh + 6, h - 6, 9):
                    for wx in range(x + 5, x + bw - 6, 9):
                        if rng.random() < 0.16:
                            cls = (' class="tw" style="animation-delay:%dms"'
                                   % rng.randrange(0, 6000)
                                   if rng.random() < 0.25 else "")
                            scene.append(
                                '<rect%s x="%d" y="%d" width="4" height="4" '
                                'fill="%s"/>' % (cls, wx, wy, rng.choice(
                                    ["#e3b341", "#f0883e", "#ffe8a3"])))
            x += bw + rng.randrange(0, 6)

    out.append('<g clip-path="url(#inner)">%s</g>' % "".join(scene))

    # Name with a hard pixel shadow; the name itself in terminal green.
    out.append(text(title, tx + 6, ty + 6, scale, C["shadow"]))
    out.append(text(HEADER_GREETING, tx, ty, scale, C["text"]))
    name_x = tx + text_w(HEADER_GREETING, scale) + scale
    out.append(text(HEADER_NAME, name_x, ty, scale, C["green"]))

    typed_svg, end_x = typed(tagline, gx, gy, 2, "#9da7b3", 500, 45)
    out.append(typed_svg)
    out.append('<rect class="cur" x="%d" y="%d" width="10" height="14" '
               'fill="%s"/>' % (end_x + 6, gy, C["green"]))
    out.append("</svg>\n")
    return "\n".join(out)


def render_button(icon_name, label, colour):
    """Small pixel button for a contact link."""
    w, h = 196, 46
    out = frame(w, h, label.title())
    out.append(icon(icon_name, 18, 14, 2, colour))
    out.append(text(label, 48, 16, 2, C["text"]))
    out.append(text(">", w - 18, 16, 2, C["green"], anchor="end"))
    out.append("</svg>\n")
    return "\n".join(out)


def static_graphics(stats=None):
    """Graphics that need no API data (the header can use it if present)."""
    return {
        "header.svg": render_header(stats),
        "btn-linkedin.svg": render_button("linkedin", "LINKEDIN", ""),
        "btn-email.svg": render_button("mail", "EMAIL", C["orange"]),
    }


# --------------------------------------------------------------------------
# Avatar
# --------------------------------------------------------------------------

AVATAR_PIXELS = 16


def identicon(login, n=AVATAR_PIXELS):
    """Symmetric 8x8 pattern from the login, doubled to n x n."""
    digest = hashlib.md5(login.lower().encode()).digest()
    colour = "#%02x%02x%02x" % tuple(90 + b % 140 for b in digest[:3])
    bits = int.from_bytes(digest[3:7], "big")
    half = [[bool(bits >> (r * 4 + c) & 1) for c in range(4)]
            for r in range(8)]
    rows = [row + row[::-1] for row in half]
    scale = n // 8
    grid = []
    for row in rows:
        line = []
        for on in row:
            line.extend([colour if on else C["panel"]] * scale)
        grid.extend([list(line) for _ in range(scale)])
    return grid


def pixel_avatar(url, login, n=AVATAR_PIXELS):
    try:
        from PIL import Image

        request = urllib.request.Request(url, headers={"User-Agent":
                                                       USER_AGENT})
        with urllib.request.urlopen(request, timeout=20) as response:
            data = response.read()
        image = Image.open(io.BytesIO(data)).convert("RGB")
        side = min(image.size)
        left = (image.width - side) // 2
        top = (image.height - side) // 2
        image = image.crop((left, top, left + side, top + side))
        image = image.resize((n, n), Image.BOX)
        image = image.quantize(colors=12).convert("RGB")
        return [["#%02x%02x%02x" % image.getpixel((x, y)) for x in range(n)]
                for y in range(n)], "avatar"
    except Exception as error:  # Pillow missing, network, bad image...
        print("Avatar unavailable (%s); using an identicon instead" % error,
              file=sys.stderr)
        return identicon(login, n), "identicon"


# --------------------------------------------------------------------------
# GitHub API
# --------------------------------------------------------------------------

PROFILE_QUERY = """
query($login: String!, $cursor: String) {
  user(login: $login) {
    login
    createdAt
    avatarUrl(size: 96)
    followers { totalCount }
    repositories(first: 100, after: $cursor, ownerAffiliations: OWNER,
                 isFork: false) {
      totalCount
      pageInfo { hasNextPage endCursor }
      nodes {
        isPrivate
        stargazerCount
        languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
          edges { size node { name color } }
        }
      }
    }
  }
}
"""

WINDOW_QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      totalCommitContributions
      totalPullRequestContributions
      totalIssueContributions
      totalPullRequestReviewContributions
      restrictedContributionsCount
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date weekday contributionCount } }
      }
    }
  }
}
"""


def graphql(query, variables, token, attempts=4):
    payload = json.dumps({"query": query, "variables": variables}).encode()
    headers = {"Authorization": "bearer " + token,
               "Content-Type": "application/json",
               "User-Agent": USER_AGENT}
    last_error = None
    for attempt in range(attempts):
        request = urllib.request.Request(API_URL, data=payload,
                                         headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                body = json.loads(response.read().decode())
            if body.get("errors"):
                raise RuntimeError("GraphQL error: "
                                   + json.dumps(body["errors"]))
            return body["data"]
        except urllib.error.HTTPError as error:
            detail = error.read().decode(errors="replace")[:400]
            if error.code in (401, 403) and "rate limit" not in detail.lower():
                raise RuntimeError(
                    "GitHub rejected the token (HTTP %d). Check that the "
                    "STATS_TOKEN secret is a classic token with the "
                    "read:user scope.\n%s" % (error.code, detail)) from None
            last_error = RuntimeError("HTTP %d: %s" % (error.code, detail))
        except (urllib.error.URLError, TimeoutError,
                json.JSONDecodeError) as error:
            last_error = error
        if attempt < attempts - 1:
            time.sleep(2 ** attempt)
    raise RuntimeError("GitHub API request failed after %d attempts: %s"
                       % (attempts, last_error))


def iso(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def year_windows(created_at, now):
    """Calendar-year windows: the API caps each query at one year."""
    for year in range(created_at.year, now.year + 1):
        start = max(created_at, dt.datetime(year, 1, 1,
                                            tzinfo=dt.timezone.utc))
        end = min(now, dt.datetime(year, 12, 31, 23, 59, 59,
                                   tzinfo=dt.timezone.utc))
        if start < end:
            yield start, end


def compute_streaks(days, today):
    """Current and longest run of days with at least one contribution."""
    if not days:
        return {"current": 0, "longest": 0}
    first = dt.date.fromisoformat(min(days))
    last = dt.date.fromisoformat(today)

    longest = run = 0
    cursor = first
    while cursor <= last:
        if days.get(cursor.isoformat(), 0) > 0:
            run += 1
            longest = max(longest, run)
        else:
            run = 0
        cursor += dt.timedelta(days=1)

    # Today still counts as "in progress", so start from yesterday if empty.
    cursor = last
    if days.get(cursor.isoformat(), 0) == 0:
        cursor -= dt.timedelta(days=1)
    current = 0
    while days.get(cursor.isoformat(), 0) > 0:
        current += 1
        cursor -= dt.timedelta(days=1)
    return {"current": current, "longest": longest}


def collect(login, token):
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)

    # Profile, stars and languages (paged over owned, non-fork repos).
    stars = 0
    languages = {}
    private_seen = 0
    repo_count = 0
    cursor = None
    profile = None
    while True:
        data = graphql(PROFILE_QUERY, {"login": login, "cursor": cursor},
                       token)["user"]
        if data is None:
            raise RuntimeError("No such GitHub user: %s" % login)
        profile = profile or data
        repos = data["repositories"]
        repo_count = repos["totalCount"]
        for repo in repos["nodes"]:
            stars += repo["stargazerCount"]
            private_seen += 1 if repo["isPrivate"] else 0
            for edge in repo["languages"]["edges"]:
                entry = languages.setdefault(
                    edge["node"]["name"],
                    {"size": 0, "color": edge["node"]["color"]})
                entry["size"] += edge["size"]
        if not repos["pageInfo"]["hasNextPage"]:
            break
        cursor = repos["pageInfo"]["endCursor"]

    login = profile["login"]
    created_at = dt.datetime.strptime(
        profile["createdAt"], "%Y-%m-%dT%H:%M:%SZ"
    ).replace(tzinfo=dt.timezone.utc)

    total_size = sum(entry["size"] for entry in languages.values()) or 1
    ranked = sorted(languages.items(), key=lambda item: -item[1]["size"])
    language_list = [
        {"name": name, "color": entry["color"],
         "percent": round(100 * entry["size"] / total_size, 1)}
        for name, entry in ranked
    ]

    # Lifetime totals and every day of activity, a calendar year at a time.
    lifetime = {"commits": 0, "pull_requests": 0, "issues": 0,
                "reviews": 0, "private": 0, "contributions": 0}
    days = {}
    for start, end in year_windows(created_at, now):
        col = graphql(WINDOW_QUERY, {"login": login, "from": iso(start),
                                     "to": iso(end)},
                      token)["user"]["contributionsCollection"]
        lifetime["commits"] += col["totalCommitContributions"]
        lifetime["pull_requests"] += col["totalPullRequestContributions"]
        lifetime["issues"] += col["totalIssueContributions"]
        lifetime["reviews"] += col["totalPullRequestReviewContributions"]
        lifetime["private"] += col["restrictedContributionsCount"]
        lifetime["contributions"] += \
            col["contributionCalendar"]["totalContributions"]
        lo, hi = start.date().isoformat(), end.date().isoformat()
        for week in col["contributionCalendar"]["weeks"]:
            for day in week["contributionDays"]:
                if lo <= day["date"] <= hi:
                    days[day["date"]] = max(days.get(day["date"], 0),
                                            day["contributionCount"])
        print("  %d: %d commits, %d private contributions"
              % (start.year, col["totalCommitContributions"],
                 col["restrictedContributionsCount"]))

    # The trailing year drives the heatmap.
    recent = graphql(WINDOW_QUERY, {"login": login,
                                    "from": iso(now - dt.timedelta(days=364)),
                                    "to": iso(now)},
                     token)["user"]["contributionsCollection"]
    weeks = [[{"date": d["date"], "weekday": d["weekday"],
               "count": d["contributionCount"]}
              for d in week["contributionDays"]]
             for week in recent["contributionCalendar"]["weeks"]]
    for week in weeks:
        for day in week:
            days[day["date"]] = max(days.get(day["date"], 0), day["count"])
    today = weeks[-1][-1]["date"]

    avatar, avatar_source = pixel_avatar(profile["avatarUrl"], login)

    return {
        "username": login,
        "member_since": created_at.date().isoformat(),
        "generated_at": iso(now),
        "lifetime": lifetime,
        "last_year": {
            "commits": recent["totalCommitContributions"],
            "pull_requests": recent["totalPullRequestContributions"],
            "issues": recent["totalIssueContributions"],
            "reviews": recent["totalPullRequestReviewContributions"],
            "private": recent["restrictedContributionsCount"],
            "contributions":
                recent["contributionCalendar"]["totalContributions"],
        },
        "streak": compute_streaks(days, today),
        "active_days": sum(1 for week in weeks for d in week
                           if d["count"] > 0),
        "stars": stars,
        "followers": profile["followers"]["totalCount"],
        "repos": {"owned": repo_count, "private_seen": private_seen},
        "languages": language_list,
        "avatar_source": avatar_source,
        "avatar": avatar,
        "weeks": weeks,
    }


def write_cards(stats, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    cards = {
        "stats.svg": render_stats(stats),
        "languages.svg": render_languages(stats),
        "activity.svg": render_activity(stats),
    }
    cards.update(static_graphics(stats))
    for name, svg in cards.items():
        with open(os.path.join(out_dir, name), "w", encoding="utf-8") as f:
            f.write(svg)
    public = {k: v for k, v in stats.items() if k != "avatar"}
    with open(os.path.join(out_dir, "profile.json"), "w",
              encoding="utf-8") as f:
        json.dump(public, f, indent=2)
        f.write("\n")
    return list(cards) + ["profile.json"]


def main():
    out_dir = os.environ.get("OUT_DIR", "assets")
    if "--static" in sys.argv:
        # Header and buttons only; reuse saved data for the tagline if any.
        saved = os.path.join(out_dir, "profile.json")
        stats = None
        if os.path.exists(saved):
            with open(saved, encoding="utf-8") as handle:
                stats = json.load(handle)
        os.makedirs(out_dir, exist_ok=True)
        for name, svg in static_graphics(stats).items():
            with open(os.path.join(out_dir, name), "w",
                      encoding="utf-8") as handle:
                handle.write(svg)
            print("Wrote " + os.path.join(out_dir, name))
        return 0

    token = os.environ.get("GH_TOKEN", "").strip()
    if not token:
        print("GH_TOKEN is not set. Pass the STATS_TOKEN secret in as "
              "GH_TOKEN.", file=sys.stderr)
        return 1
    login = os.environ.get("GH_USERNAME", "").strip()
    if not login:
        login = graphql("query { viewer { login } }", {},
                        token)["viewer"]["login"]

    print("Collecting data for %s" % login)
    stats = collect(login, token)
    written = write_cards(stats, out_dir)

    life = stats["lifetime"]
    print("\n%s: %s commits, %s contributions, %s private, streak %d "
          "(best %d), %d languages, avatar from %s"
          % (stats["username"], fmt(life["commits"]),
             fmt(life["contributions"]), fmt(life["private"]),
             stats["streak"]["current"], stats["streak"]["longest"],
             len(stats["languages"]), stats["avatar_source"]))
    if life["private"] == 0:
        print("WARNING: private contributions came back as 0. Check the "
              "token's read:user scope and the profile's private "
              "contributions setting.", file=sys.stderr)
    print("Wrote " + ", ".join(os.path.join(out_dir, n) for n in written))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RuntimeError as error:
        print("ERROR: %s" % error, file=sys.stderr)
        sys.exit(1)
