"""Render the ATLASD descent module as a spinning phosphor wireframe.

Source of truth is assets/lander.stl (GitHub opens that file in its own 3D
viewer, so drag-to-rotate is one click away). This draws the same mesh as a
tmux pane: the mesh is projected at FRAMES angles around its vertical axis and
CSS steps through them, so it spins inside a README image with no script.
Edges shared by two coplanar facets are dropped (the triangulation of a flat
face is not a feature of the craft), and depth sets the brightness of each
edge so the near side reads lit and the far side reads as phosphor afterglow.
Reduced motion shows the first frame, still.

These never change between runs, so CI does not call this. Re-run it by hand
after touching lander.stl or phosphor.py, and commit assets/lander*.svg:
    python3 scripts/render_lander.py
"""

from __future__ import annotations

import math
import re
from pathlib import Path

import phosphor as ph

STL = Path("assets/lander.stl")
OUT = Path("assets")
FRAMES = 48
PERIOD = 9.6  # seconds per revolution: slow enough to read as a turntable, not a fan
ELEVATION = math.radians(24)  # camera tilt above the horizon
VERTEX = re.compile(r"vertex\s+(\S+)\s+(\S+)\s+(\S+)")
NORMAL = re.compile(r"facet normal\s+(\S+)\s+(\S+)\s+(\S+)")

Point = tuple[float, float, float]


def load_mesh(path: Path = STL) -> list[tuple[Point, Point, Point]]:
    text = path.read_text(encoding="utf-8")
    coords = [tuple(float(v) for v in m) for m in VERTEX.findall(text)]
    if not coords or len(coords) % 3:
        raise ValueError(f"{path}: expected whole triangles, got {len(coords)} vertices")
    return [tuple(coords[i:i + 3]) for i in range(0, len(coords), 3)]  # type: ignore[misc]


def normal(tri: tuple[Point, Point, Point]) -> Point:
    (ax, ay, az), (bx, by, bz), (cx, cy, cz) = tri
    ux, uy, uz = bx - ax, by - ay, bz - az
    vx, vy, vz = cx - ax, cy - ay, cz - az
    nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
    length = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
    return nx / length, ny / length, nz / length


def feature_edges(mesh: list[tuple[Point, Point, Point]]) -> list[tuple[Point, Point]]:
    """Every triangle edge except those between two coplanar facets."""
    key = lambda p: tuple(round(c, 3) for c in p)  # noqa: E731
    faces: dict[tuple, list[Point]] = {}
    ends: dict[tuple, tuple[Point, Point]] = {}
    for tri in mesh:
        n = normal(tri)
        for a, b in ((tri[0], tri[1]), (tri[1], tri[2]), (tri[2], tri[0])):
            edge = tuple(sorted((key(a), key(b))))
            faces.setdefault(edge, []).append(n)
            ends[edge] = (a, b)
    keep = []
    for edge, normals in faces.items():
        if len(normals) == 2 and sum(x * y for x, y in zip(*normals)) > 0.999:
            continue
        keep.append(ends[edge])
    return keep


def project(p: Point, theta: float) -> tuple[float, float, float]:
    """(screen x, screen y up, depth toward the viewer) for a z-up model."""
    x, y, z = p
    rx = x * math.cos(theta) - y * math.sin(theta)
    ry = x * math.sin(theta) + y * math.cos(theta)
    sy = z * math.cos(ELEVATION) + ry * math.sin(ELEVATION)
    depth = -ry * math.cos(ELEVATION) + z * math.sin(ELEVATION)
    return rx, sy, depth


def frame_paths(edges: list[tuple[Point, Point]], theta: float, cx: float, cy: float,
                scale: float, bands: int = 3) -> list[str]:
    """Path data per depth band, nearest band last (drawn on top, brightest)."""
    projected = []
    for a, b in edges:
        (ax, ay, ad), (bx, by, bd) = project(a, theta), project(b, theta)
        projected.append(((ax, ay), (bx, by), (ad + bd) / 2))
    depths = [d for *_, d in projected]
    lo, hi = min(depths), max(depths)
    out = [[] for _ in range(bands)]
    for (ax, ay), (bx, by), d in projected:
        band = min(int((d - lo) / ((hi - lo) or 1) * bands), bands - 1)
        out[band].append(f"M{ph.fmt(cx + ax * scale)} {ph.fmt(cy - ay * scale)}"
                         f"L{ph.fmt(cx + bx * scale)} {ph.fmt(cy - by * scale)}")
    return ["".join(segments) for segments in out]


def floor_grid(cx: float, cy: float, scale: float, half: float = 22, step: float = 5.5) -> str:
    """A perspective-free pad under the craft, tilted with the camera."""
    lines = []
    n = int(half / step)
    for i in range(-n, n + 1):
        v = i * step
        for a, b in (((v, -half, 0), (v, half, 0)), ((-half, v, 0), (half, v, 0))):
            (ax, ay, _), (bx, by, _) = project(a, 0), project(b, 0)
            lines.append(f"M{ph.fmt(cx + ax * scale)} {ph.fmt(cy - ay * scale)}"
                         f"L{ph.fmt(cx + bx * scale)} {ph.fmt(cy - by * scale)}")
    return f'<path d="{"".join(lines)}" class="ln" stroke-width="1" opacity=".6"/>'


def spin_css() -> str:
    """Frame i shows for 1/FRAMES of the period. Negative delays start every
    frame mid-cycle, so the craft is already turning when the image loads."""
    slot = 100 / FRAMES
    step = PERIOD / FRAMES
    rules = [f".lf{{opacity:0;animation:lspin {PERIOD}s steps(1) infinite}}.lf0{{opacity:1}}",
             f"@keyframes lspin{{0%{{opacity:1}}{ph.fmt(slot)}%,100%{{opacity:0}}}}"]
    rules += [f".lf{i}{{animation-delay:{ph.fmt(i * step - PERIOD)}s}}" for i in range(FRAMES)]
    return "".join(rules)


def lander_svg(mode: str, phone: bool = False) -> str:
    w = ph.WP if phone else ph.W
    h = 300 if phone else 290
    size = ph.SIZE_CHROME
    edges = feature_edges(load_mesh())
    scale = 4.4 if phone else 5.6
    cx = w / 2 if phone else w * 0.36
    cy = h - (96 if phone else 64)

    body = [ph.panel(0.5, 0.5, w - 1, h - 1),
            ph.pane_title(0, w, 12, "0 lander.stl", "ATLASD descent module", active=True, inset=8),
            floor_grid(cx, cy, scale)]
    classes = ("accd-s", "acc-s", "acc-s")
    widths = ("1", "1.4", "1.8")
    fades = (' opacity=".55"', "", "")
    for i in range(FRAMES):
        theta = 2 * math.pi * i / FRAMES
        paths = frame_paths(edges, theta, cx, cy, scale)
        group = "".join(f'<path d="{d}" class="{classes[b]}" stroke-width="{widths[b]}" '
                        f'stroke-linecap="round"{fades[b]}/>'
                        for b, d in enumerate(paths) if d)
        body.append(f'<g class="lf lf{i}{" glow" if mode == "dark" else ""}">{group}</g>')

    # Telemetry, the way a descent console would print it.
    rows = [("mesh", f"{len(load_mesh())} facets, {len(edges)} edges"),
            ("attitude", "yaw: free. pitch: committed."),
            ("altitude", "0 m. it already landed. twice."),
            ("thrust", "coffee-limited")]
    if phone:
        y = h - 18
        body.append(ph.runs(16, y, [("% ", "acc"), ("open lander.stl", "fg"), ("  # drag me", "mu")], size))
    else:
        x, y = w * 0.62, 70
        for label, value in rows:
            body.append(ph.text(x, y, label, "mu", size))
            body.append(ph.text(x + 9 * ph.CW * size, y, value, "fg", size))
            y += 22
        y += 10
        body.append(ph.runs(x, y, [("% ", "acc"), ("open lander.stl", "fg")], size))
        body.append(ph.text(x, y + 20, "# github's viewer: drag to rotate", "mu", size))
    label = ("ATLASD descent module: a wireframe lander spinning slowly on a landing pad, drawn from "
             "assets/lander.stl. Open the file to rotate it yourself.")
    return ph.svg(w, h, "".join(body), label, mode, extra_css=spin_css())


def main() -> None:
    changed = 0
    for mode, suffix in (("dark", ""), ("light", "-light")):
        changed += ph.write_svg(OUT / f"lander{suffix}.svg", lander_svg(mode))
    changed += ph.write_svg(OUT / "lander-phone.svg", lander_svg("dark", phone=True))
    print(f"lander: {changed} file(s) changed in {OUT}")


if __name__ == "__main__":
    main()
