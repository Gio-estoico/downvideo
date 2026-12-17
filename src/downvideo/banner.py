"""Welcome banner: a shaded pixel-art gear with a play button, drawn at runtime.

Each terminal cell shows two vertical pixels with the half-block character
(foreground = top pixel, background = bottom pixel), so pixels come out square.
"""
import math

SIZE = 36            # pixels per side (36 px = 36 columns x 18 rows)
TEETH = 10
LIGHT = (-0.55, -0.83)  # light from the top-left


def _mix(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _shade(base, f):
    f = max(0.0, f)
    if f <= 1:
        return _mix((10, 0, 0), base, f)
    return _mix(base, (255, 214, 190), min(1.0, f - 1))


def _inside_play(x, y, c, s):
    """Play triangle centred on c, height s (slightly right-shifted, looks centred)."""
    px, py = x - c - s * 0.08, y - c
    left = -s * 0.42
    return px >= left and abs(py) <= (s * 0.42 - (px - left) * 0.5) and px <= s * 0.42


def pixels(size: int = SIZE):
    """2D grid of (r,g,b) or None (transparent)."""
    c = (size - 1) / 2
    R_TIP, R_BODY, R_RING, R_HOLE = size * 0.49, size * 0.39, size * 0.315, size * 0.255
    crimson, steel = (196, 24, 32), (70, 14, 18)
    grid = []
    for y in range(size):
        row = []
        for x in range(size):
            dx, dy = x - c, y - c
            r = math.hypot(dx, dy)
            a = math.atan2(dy, dx)
            # tooth profile: trapezoid, wider at the root
            phase = (a * TEETH / (2 * math.pi)) % 1.0
            dist = abs(phase - 0.5) * 2              # 0 at tooth centre, 1 between teeth
            reach = R_BODY + (R_TIP - R_BODY) * max(0.0, min(1.0, (0.58 - dist) / 0.14))
            nx, ny = (dx / r, dy / r) if r else (0.0, 0.0)
            lam = nx * LIGHT[0] + ny * LIGHT[1]   # 1 = facing the light
            col = None
            if r <= R_HOLE:
                # recessed hub: dark, lit from the opposite side, with the play button
                col = _shade(steel, 0.55 - 0.35 * lam)
                if _inside_play(x, y, c, R_HOLE * 1.45):
                    col = _shade((236, 232, 228), 0.95 + 0.25 * (-dy / R_HOLE))
            elif r <= R_RING:
                # inner bevel ring
                col = _shade(crimson, 0.55 - 0.45 * lam)
            elif r <= reach:
                edge = reach - r                      # distance to the outer silhouette
                f = 0.95 + 0.35 * lam * (1 if edge < 1.6 else 0.45)
                f += 0.12 * math.cos(a * 2 - 0.8)     # brushed-metal sheen
                col = _shade(crimson, f)
                if edge < 0.8:                        # dark outline
                    col = _shade(crimson, 0.35 + 0.25 * lam)
            row.append(col)
        grid.append(row)
    return grid


def gear_text():
    from rich.text import Text
    g = pixels()
    hexc = lambda c: "#%02x%02x%02x" % c  # noqa: E731
    t = Text()
    for y in range(0, len(g), 2):
        top = g[y]
        bot = g[y + 1] if y + 1 < len(g) else [None] * len(top)
        for a, b in zip(top, bot):
            if a and b:
                t.append("▀", style=f"{hexc(a)} on {hexc(b)}")
            elif a:
                t.append("▀", style=hexc(a))
            elif b:
                t.append("▄", style=hexc(b))
            else:
                t.append(" ")
        t.append("\n")
    return t
