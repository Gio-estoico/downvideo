"""Welcome banner: a shaded pixel-art gear with a play button, drawn at runtime.

Modern terminals get 2x2 pixels per cell (quadrant blocks); the old Windows
console gets the half-block character (2 pixels per cell). Two colours per cell.
"""

import math
import os

COLS, ROWS = 28, 14  # size in terminal cells
SIZE = 36  # design units per side; the shapes below are measured in these
TEETH = 10
LIGHT = (-0.55, -0.83)  # light from the top-left

CENTER = (SIZE - 1) / 2
R_TIP, R_BODY, R_RING, R_HOLE = SIZE * 0.49, SIZE * 0.39, SIZE * 0.315, SIZE * 0.255

# Flat tones only: with two colours per cell, gradients turn into noise.
PLAY, HUB, BEVEL = (242, 238, 234), (34, 6, 10), (104, 10, 18)
TOOTH_LIT, TOOTH, TOOTH_SHADE = (228, 54, 52), (190, 24, 32), (142, 14, 24)


def _inside_play(x, y, c, s):
    """Play triangle centred on c, height s (slightly right-shifted, looks centred)."""
    px, py = x - c - s * 0.08, y - c
    left = -s * 0.42
    return px >= left and abs(py) <= (s * 0.42 - (px - left) * 0.5) and px <= s * 0.42


def color(x: float, y: float):
    """(r, g, b) at a point of the design grid, or None outside the gear."""
    dx, dy = x - CENTER, y - CENTER
    r = math.hypot(dx, dy)
    # Tooth profile: a trapezoid, wider at the root.
    phase = (math.atan2(dy, dx) * TEETH / (2 * math.pi)) % 1.0
    dist = abs(phase - 0.5) * 2  # 0 at a tooth centre, 1 between teeth
    reach = R_BODY + (R_TIP - R_BODY) * max(0.0, min(1.0, (0.58 - dist) / 0.14))
    facing = (dx * LIGHT[0] + dy * LIGHT[1]) / r if r else 0.0  # 1 = towards the light
    if r <= R_HOLE:
        return PLAY if _inside_play(x, y, CENTER, R_HOLE * 1.45) else HUB
    if r <= R_RING:
        return BEVEL
    if r > reach:
        return None
    if facing > 0.4:
        return TOOTH_LIT
    return TOOTH if facing > -0.4 else TOOTH_SHADE


def _mean(colors):
    return tuple(round(sum(c[k] for c in colors) / len(colors)) for k in range(3))


def pixels(width: int, height: int, n: int = 4):
    """width x height pixels; None where less than half covered."""
    grid = []
    for py in range(height):
        row = []
        for px in range(width):
            hit = []
            for j in range(n):
                for i in range(n):
                    col = color(
                        (px + (i + 0.5) / n) * SIZE / width - 0.5,
                        (py + (j + 0.5) / n) * SIZE / height - 0.5,
                    )
                    if col:
                        hit.append(col)
            row.append(max(set(hit), key=hit.count) if len(hit) * 2 >= n * n else None)
        grid.append(row)
    return grid


def _dist(a, b):
    return sum((a[k] - b[k]) ** 2 for k in range(3))


def _cell(px):
    """Reduce a cell's pixels to (mask, fg, bg); bit i of mask = pixel i uses fg."""
    solid = [c for c in px if c]
    if len(solid) < len(px):  # silhouette: one colour on the terminal background
        mask = sum(1 << i for i, c in enumerate(px) if c)
        return mask, _mean(solid) if solid else None, None
    fg, bg = max(((a, b) for a in px for b in px), key=lambda ab: _dist(*ab))
    for _ in range(3):
        near = [c for c in px if _dist(c, fg) <= _dist(c, bg)]
        far = [c for c in px if _dist(c, fg) > _dist(c, bg)]
        fg, bg = _mean(near), _mean(far or near)
    mask = sum(1 << i for i, c in enumerate(px) if _dist(c, fg) <= _dist(c, bg))
    return mask, fg, bg


def cells(sub_w: int, sub_h: int):
    """ROWS x COLS cells, each sampled as sub_w x sub_h pixels."""
    g = pixels(COLS * sub_w, ROWS * sub_h)
    return [
        [
            _cell([g[y * sub_h + j][x * sub_w + i] for j in range(sub_h) for i in range(sub_w)])
            for x in range(COLS)
        ]
        for y in range(ROWS)
    ]


def _half(mask: int) -> str:
    # bit 0 top, 1 bottom
    return " ▀▄█"[mask]


def _quadrant(mask: int) -> str:
    # bit 0 top-left, 1 top-right, 2 bottom-left, 3 bottom-right
    return " ▘▝▀▖▌▞▛▗▚▐▜▄▙▟█"[mask]


def has_quadrants() -> bool:
    """The classic console font (Consolas) lacks them; modern terminals have them."""
    return "TERM_PROGRAM" in os.environ or "WT_SESSION" in os.environ


def _hex(rgb: tuple) -> str:
    return "#{:02x}{:02x}{:02x}".format(*rgb)


def gear_text():
    """The gear as a Rich Text, using the best glyphs the terminal can show."""
    from rich.text import Text

    sub_w, sub_h, glyph = (2, 2, _quadrant) if has_quadrants() else (1, 2, _half)
    t = Text()
    for row in cells(sub_w, sub_h):
        for mask, fg, bg in row:
            if not fg:
                t.append(" ")
            else:
                t.append(glyph(mask), style=_hex(fg) + (f" on {_hex(bg)}" if bg else ""))
        t.append("\n")
    return t
