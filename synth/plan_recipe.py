"""Architectural recipe family: seeded single-story rectangular plans (#1446 Phase 0).

One recipe family, one seed, two artefacts:

* a **rendered plan** (a vector PDF sheet) in the format the pipeline's plan
  detector already ingests (``ingest.pdf_ingest`` -> ``plan_walls.extract_walls``),
  drawn the way CAD exports a plan: the outline of the wall mass as stroked
  lines, door gaps with a leaf and a swing arc, window glazing lines inside the
  wall band, room name + number labels and a few dimension strings;
* a **ground-truth JSON** in Matchline's takeoff/validation schema: wall
  segments (centreline + thickness), openings with their **host wall**,
  rooms with gross (centreline) and net (inside the wall faces) areas, and the
  expected totals the detector is scored against.

The recipe is deliberately narrow -- one building type, rectangular footprint,
axis-aligned partitions -- so that a detector failure can be attributed to the
plan itself and not to layout variety. Everything is a pure function of the
seed: same seed -> byte-identical PDF and byte-identical ground truth.

Coordinate frame: plan metres, x to the right, y up (the PDF frame). The
sheet is 1:100 (``M_PER_PT``).

Entry points:

* ``synthesize_recipe(seed)`` -> ``Recipe`` (the seeded layout)
* ``recipe_ground_truth(recipe)`` -> ``dict`` (the ground-truth record)
* ``render_plan_pdf(path, plan)`` -> ``Path`` (the rendered sheet)
* ``save_recipe(seed, outdir)`` -> ``(pdf_path, gt_path)``
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union

SCHEMA = "matchline.synth_plan_recipe/1"
RECIPE_ID = "single_story_rect_v1"

M_PER_PT = 100.0 * 0.0254 / 72.0  # 1:100
SHEET_W_PT, SHEET_H_PT = 1190.0, 842.0  # A3 landscape
ORIGIN_PT = (90.0, 90.0)  # plan origin (0,0) on the sheet, PDF points
SHEET_MARGIN_M = 1.0  # the plan's lower-left corner sits this far from the sheet margin
LABEL_PT = 8.0
DIM_PT = 6.0
STROKE_PT = 0.5
GLAZING_STROKE_PT = 0.3
LEAF_STROKE_PT = 0.3

ROOM_NAMES = [
    "OFFICE",
    "CONFERENCE",
    "LOBBY",
    "STORAGE",
    "KITCHEN",
    "WORKSHOP",
    "MEETING",
    "STUDIO",
]

Pt = Tuple[float, float]


# ---------------------------------------------------------------------------
# layout records


@dataclass(frozen=True)
class Wall:
    """One wall segment: centreline, thickness, and what it is."""

    id: str
    a: Pt
    b: Pt
    thickness_m: float
    kind: str  # "exterior" | "interior"

    @property
    def length_m(self) -> float:
        return math.dist(self.a, self.b)

    def point_at(self, s: float) -> Pt:
        """Point at arc length ``s`` along the centreline from ``a``."""
        t = s / self.length_m if self.length_m else 0.0
        return (self.a[0] + (self.b[0] - self.a[0]) * t, self.a[1] + (self.b[1] - self.a[1]) * t)

    def unit(self) -> Pt:
        L = self.length_m
        return ((self.b[0] - self.a[0]) / L, (self.b[1] - self.a[1]) / L)


@dataclass(frozen=True)
class Opening:
    """One door or window, hosted on a wall."""

    id: str
    kind: str  # "door" | "window"
    wall_id: str
    center: Pt  # on the host wall's centreline
    width_m: float
    s_m: float  # distance along the host wall from its start

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "kind": self.kind,
            "host_wall_id": self.wall_id,
            "center_m": [round(self.center[0], 4), round(self.center[1], 4)],
            "width_m": round(self.width_m, 4),
            "s_m": round(self.s_m, 4),
        }


@dataclass(frozen=True)
class Room:
    """One room: centreline (gross) polygon, net polygon and its label."""

    id: str
    name: str
    number: str
    polygon_m: List[Pt]
    net_polygon_m: List[Pt]
    area_m2: float
    net_area_m2: float
    label_pos: Pt


@dataclass(frozen=True)
class Recipe:
    """The seeded layout plus the text the sheet carries."""

    seed: int
    width_m: float
    depth_m: float
    t_ext_m: float
    t_int_m: float
    walls: List[Wall]
    openings: List[Opening]
    rooms: List[Room]
    dimension_texts: List[str]

    @property
    def plan(self) -> "Plan":
        return Plan(
            walls=list(self.walls),
            openings=list(self.openings),
            rooms=list(self.rooms),
            dimension_texts=list(self.dimension_texts),
        )


@dataclass(frozen=True)
class Plan:
    """A drawable plan: geometry only (used by the BIMCraft renderer too)."""

    walls: List[Wall]
    openings: List[Opening]
    rooms: List[Room]
    dimension_texts: List[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# the recipe family


def _rng(seed: int) -> np.random.Generator:
    return np.random.default_rng(int(seed))


def _cells(w: float, d: float, vx: Sequence[float], vy: Sequence[float]):
    """Rectangular cells cut by the partition centrelines."""
    xs = [0.0, *vx, w]
    ys = [0.0, *vy, d]
    out = []
    for i in range(len(xs) - 1):
        for j in range(len(ys) - 1):
            out.append((xs[i], ys[j], xs[i + 1], ys[j + 1]))
    return out


def _wall_mass(walls: Sequence[Wall], doors: Sequence[Opening]) -> Polygon:
    """The wall mass in plan: wall bands minus the door gaps."""
    mass = unary_union(
        [
            LineString([w.a, w.b]).buffer(w.thickness_m / 2, cap_style="square", join_style="mitre")
            for w in walls
        ]
    )
    by_id = {w.id: w for w in walls}
    for d in doors:
        wall = by_id[d.wall_id]
        ux, uy = wall.unit()
        nx, ny = -uy, ux
        hw = d.width_m / 2
        ht = wall.thickness_m / 2 + 0.02
        cx, cy = d.center
        corners = [
            (cx - ux * hw - nx * ht, cy - uy * hw - ny * ht),
            (cx + ux * hw - nx * ht, cy + uy * hw - ny * ht),
            (cx + ux * hw + nx * ht, cy + uy * hw + ny * ht),
            (cx - ux * hw + nx * ht, cy - uy * hw + ny * ht),
        ]
        mass = mass.difference(Polygon(corners))
    return mass


def synthesize_recipe(seed: int) -> Recipe:
    """Build the seeded plan: walls, openings, rooms and dimension strings."""
    rng = _rng(seed)
    w = round(float(rng.uniform(8.0, 13.0)), 2)
    d = round(float(rng.uniform(6.0, 9.5)), 2)
    t_ext = float(rng.choice([0.20, 0.25, 0.30, 0.35]))
    t_int = float(rng.choice([0.10, 0.12, 0.15]))
    n_part = int(rng.choice([1, 1, 2]))

    vx: List[float] = []
    vy: List[float] = []
    if n_part >= 1:
        vx.append(round(float(rng.uniform(0.30, 0.70)) * w, 2))
    if n_part >= 2:
        vy.append(round(float(rng.uniform(0.35, 0.65)) * d, 2))

    walls: List[Wall] = []
    walls.append(Wall("W1", (0.0, 0.0), (w, 0.0), t_ext, "exterior"))
    walls.append(Wall("W2", (w, 0.0), (w, d), t_ext, "exterior"))
    walls.append(Wall("W3", (w, d), (0.0, d), t_ext, "exterior"))
    walls.append(Wall("W4", (0.0, d), (0.0, 0.0), t_ext, "exterior"))
    for i, x in enumerate(vx):
        walls.append(Wall(f"P{i + 1}", (x, 0.0), (x, d), t_int, "interior"))
    for i, y in enumerate(vy):
        walls.append(Wall(f"Q{i + 1}", (0.0, y), (w, y), t_int, "interior"))

    openings: List[Opening] = []
    n_door = 0
    # one interior door per partition
    for wall in [x for x in walls if x.kind == "interior"]:
        wd = float(rng.choice([0.9, 1.0]))
        s = float(rng.uniform(0.30, 0.70)) * wall.length_m
        n_door += 1
        openings.append(Opening(f"D{n_door}", "door", wall.id, wall.point_at(s), wd, s))
    # an exterior door on one facade, half the time
    if rng.random() < 0.5:
        wall = walls[int(rng.integers(0, 4))]
        wd = 0.9
        s = float(rng.uniform(0.25, 0.75)) * wall.length_m
        n_door += 1
        openings.append(Opening(f"D{n_door}", "door", wall.id, wall.point_at(s), wd, s))

    # windows on the exterior walls, clear of corners, doors and each other
    n_win = int(rng.integers(1, 4))
    placed: List[Tuple[str, float, float]] = []  # (wall id, s0, s1)
    tries = 0
    while len(placed) < n_win and tries < 60:
        tries += 1
        wall = walls[int(rng.integers(0, 4))]
        ww = float(rng.choice([1.2, 1.5, 1.8]))
        s = float(rng.uniform(0.15, 0.85)) * wall.length_m
        s0, s1 = s - ww / 2, s + ww / 2
        if s0 < 0.6 or s1 > wall.length_m - 0.6:
            continue
        clash = False
        for op in openings:
            if op.wall_id == wall.id and not (
                s1 < op.s_m - op.width_m / 2 - 0.3 or s0 > op.s_m + op.width_m / 2 + 0.3
            ):
                clash = True
        for wid, a0, a1 in placed:
            if wid == wall.id and not (s1 < a0 - 0.4 or s0 > a1 + 0.4):
                clash = True
        if clash:
            continue
        placed.append((wall.id, s0, s1))
        openings.append(Opening(f"W{len(placed)}", "window", wall.id, wall.point_at(s), ww, s))

    mass = _wall_mass(walls, [o for o in openings if o.kind == "door"])

    rooms: List[Room] = []
    cells = _cells(w, d, vx, vy)
    for i, (x0, y0, x1, y1) in enumerate(cells):
        poly = Polygon([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])
        # the net polygon is the cell inside the wall faces
        net = poly.difference(mass)
        name = ROOM_NAMES[(seed + i) % len(ROOM_NAMES)]
        number = str(101 + i)
        rooms.append(
            Room(
                id=f"R{i + 1}",
                name=name,
                number=number,
                polygon_m=[(x0, y0), (x1, y0), (x1, y1), (x0, y1)],
                net_polygon_m=[(round(x, 4), round(y, 4)) for x, y in net.exterior.coords],
                area_m2=round(poly.area, 4),
                net_area_m2=round(net.area, 4),
                label_pos=((x0 + x1) / 2, (y0 + y1) / 2),
            )
        )

    dim_texts = [f"{int(round(w * 1000))}", f"{int(round(d * 1000))}"]
    if len(rooms) > 2:
        dim_texts.append(f"{int(round((vx[0]) * 1000))}" if vx else "")

    return Recipe(
        seed=int(seed),
        width_m=w,
        depth_m=d,
        t_ext_m=t_ext,
        t_int_m=t_int,
        walls=walls,
        openings=openings,
        rooms=rooms,
        dimension_texts=[t for t in dim_texts if t],
    )


# ---------------------------------------------------------------------------
# ground truth


def recipe_ground_truth(recipe: Recipe) -> dict:
    """The ground-truth record: wall segments, openings with hosts, areas."""
    wall_records = []
    for wall in recipe.walls:
        wall_records.append(
            {
                "id": wall.id,
                "kind": wall.kind,
                "a_m": [round(wall.a[0], 4), round(wall.a[1], 4)],
                "b_m": [round(wall.b[0], 4), round(wall.b[1], 4)],
                "thickness_m": round(wall.thickness_m, 4),
                "length_m": round(wall.length_m, 4),
            }
        )
    rooms = [
        {
            "id": r.id,
            "name": r.name,
            "number": r.number,
            "polygon_m": [[round(x, 4), round(y, 4)] for x, y in r.polygon_m],
            "net_polygon_m": [[round(x, 4), round(y, 4)] for x, y in r.net_polygon_m],
            "area_m2": round(r.area_m2, 4),
            "net_area_m2": round(r.net_area_m2, 4),
        }
        for r in recipe.rooms
    ]
    n_doors = sum(1 for o in recipe.openings if o.kind == "door")
    n_windows = sum(1 for o in recipe.openings if o.kind == "window")
    return {
        "schema": SCHEMA,
        "recipe_id": RECIPE_ID,
        "seed": recipe.seed,
        "scale_m_per_pt": M_PER_PT,
        "sheet_size_pt": [SHEET_W_PT, SHEET_H_PT],
        "plan_to_sheet_m": sheet_mapping(recipe.plan)["plan_to_sheet_m"],
        "params": {
            "width_m": recipe.width_m,
            "depth_m": recipe.depth_m,
            "t_ext_m": recipe.t_ext_m,
            "t_int_m": recipe.t_int_m,
        },
        "walls": wall_records,
        "openings": [o.to_dict() for o in recipe.openings],
        "rooms": rooms,
        "dimension_texts": list(recipe.dimension_texts),
        "expected": {
            "n_walls": len(recipe.walls),
            "n_openings": len(recipe.openings),
            "n_doors": n_doors,
            "n_windows": n_windows,
            "n_rooms": len(recipe.rooms),
            "floor_area_m2": round(sum(r.area_m2 for r in recipe.rooms), 4),
            "net_floor_area_m2": round(sum(r.net_area_m2 for r in recipe.rooms), 4),
            "wall_area_m2": round(sum(w.length_m * w.thickness_m for w in recipe.walls), 4),
        },
    }


# ---------------------------------------------------------------------------
# rendering (vector PDF, the format the plan detector ingests)


def _pt(x_m: float, y_m: float) -> Tuple[float, float]:
    return (ORIGIN_PT[0] + x_m / M_PER_PT, ORIGIN_PT[1] + y_m / M_PER_PT)


def _pdf_escape(s: str) -> str:
    return s.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")


def _stroke_line(a: Pt, b: Pt, width: float) -> str:
    x0, y0 = _pt(*a)
    x1, y1 = _pt(*b)
    return f"{width} w {x0:.3f} {y0:.3f} m {x1:.3f} {y1:.3f} l S\n"


def _stroke_curve(p0: Pt, c1: Pt, c2: Pt, p1: Pt, width: float) -> str:
    a = _pt(*p0)
    b = _pt(*c1)
    c = _pt(*c2)
    d = _pt(*p1)
    return (
        f"{width} w {a[0]:.3f} {a[1]:.3f} m {b[0]:.3f} {b[1]:.3f} "
        f"{c[0]:.3f} {c[1]:.3f} {d[0]:.3f} {d[1]:.3f} c S\n"
    )


def _text(x_m: float, y_m: float, s: str, size: float) -> str:
    x, y = _pt(x_m, y_m)
    return f"BT /F1 {size} Tf {x:.3f} {y:.3f} Td ({_pdf_escape(s)}) Tj ET\n"


def _mass_outline(mass) -> str:
    out = ""
    geoms = getattr(mass, "geoms", [mass])
    for poly in geoms:
        for ring in [poly.exterior, *poly.interiors]:
            coords = list(ring.coords)
            for a, b in zip(coords, coords[1:]):
                out += _stroke_line((a[0], a[1]), (b[0], b[1]), STROKE_PT)
    return out


def _wall_band(wall: Wall) -> Polygon:
    """The wall's plan footprint: its centreline band, half the thickness each way."""
    ux, uy = wall.unit()
    nx, ny = -uy, ux
    ht = wall.thickness_m / 2
    corners = [
        (wall.a[0] - nx * ht, wall.a[1] - ny * ht),
        (wall.b[0] - nx * ht, wall.b[1] - ny * ht),
        (wall.b[0] + nx * ht, wall.b[1] + ny * ht),
        (wall.a[0] + nx * ht, wall.a[1] + ny * ht),
    ]
    return Polygon(corners)


def _merge_intervals(ivs: List[Tuple[float, float]]) -> List[Tuple[float, float]]:
    if not ivs:
        return []
    ivs = sorted(ivs)
    merged: List[List[float]] = [list(ivs[0])]
    for lo, hi in ivs[1:]:
        if lo <= merged[-1][1] + 1e-9:
            merged[-1][1] = max(merged[-1][1], hi)
        else:
            merged.append([lo, hi])
    return [(a, b) for a, b in merged]


def _subtract_intervals(
    span: Tuple[float, float], cuts: List[Tuple[float, float]]
) -> List[Tuple[float, float]]:
    """The parts of ``span`` left after removing ``cuts``."""
    segs = [span]
    for c0, c1 in cuts:
        nxt: List[Tuple[float, float]] = []
        for s0, s1 in segs:
            if c1 <= s0 or c0 >= s1:
                nxt.append((s0, s1))
                continue
            if c0 > s0:
                nxt.append((s0, c0))
            if c1 < s1:
                nxt.append((c1, s1))
        segs = nxt
    return segs


def _covered_intervals(walls: Sequence[Wall]) -> Dict[str, List[Tuple[float, float]]]:
    """For each wall, the parts of its centreline another wall stands on.

    A CAD plan draws every wall between its neighbours' faces, so the stretch
    of a wall that runs into another wall is drawn once, by the wall that
    covers it. The drawn length of a wall is what is left of its centreline.
    """
    bands = {w.id: _wall_band(w) for w in walls}
    out: Dict[str, List[Tuple[float, float]]] = {}
    for w in walls:
        ux, uy = w.unit()
        ivs: List[Tuple[float, float]] = []
        for other in walls:
            if other.id == w.id:
                continue
            inter = bands[w.id].intersection(bands[other.id])
            if inter.is_empty:
                continue
            pts: List[Pt] = []
            for geom in getattr(inter, "geoms", [inter]):
                pts += [(float(x), float(y)) for x, y in geom.exterior.coords]
            proj = [(p[0] - w.a[0]) * ux + (p[1] - w.a[1]) * uy for p in pts]
            lo = max(min(proj), 0.0)
            hi = min(max(proj), w.length_m)
            if hi > lo:
                ivs.append((lo, hi))
        out[w.id] = _merge_intervals(ivs)
    return out


def drawn_segments(plan: Plan) -> Dict[str, List[Tuple[float, float]]]:
    """The stretches of each wall's centreline the plan draws as wall.

    A door breaks the run: the faces stop at the jambs and the gap is the
    opening. A window does not: the glazing line is drawn inside the run.
    """
    covered = _covered_intervals(plan.walls)
    doors: Dict[str, List[Tuple[float, float]]] = {}
    for op in plan.openings:
        if op.kind == "door":
            doors.setdefault(op.wall_id, []).append(
                (op.s_m - op.width_m / 2, op.s_m + op.width_m / 2)
            )
    out: Dict[str, List[Tuple[float, float]]] = {}
    for w in plan.walls:
        cuts = list(covered.get(w.id, [])) + doors.get(w.id, [])
        segs = _subtract_intervals((0.0, w.length_m), cuts)
        out[w.id] = segs
    return out


def _door_symbol(opening: Opening, wall: Wall, into: Pt) -> str:
    """Leaf plus quarter-arc swing, the way a plan draws a door."""
    ux, uy = wall.unit()
    nx, ny = into
    hw = opening.width_m / 2
    hinge = (opening.center[0] - ux * hw, opening.center[1] - uy * hw)
    leaf_to = (hinge[0] + nx * opening.width_m, hinge[1] + ny * opening.width_m)
    swing_end = (opening.center[0] + ux * hw, opening.center[1] + uy * hw)
    c1 = (
        leaf_to[0] + (2 / 3) * (hinge[0] - leaf_to[0]),
        leaf_to[1] + (2 / 3) * (hinge[1] - leaf_to[1]),
    )
    c2 = (
        swing_end[0] + (2 / 3) * (hinge[0] - swing_end[0]),
        swing_end[1] + (2 / 3) * (hinge[1] - swing_end[1]),
    )
    return _stroke_line(hinge, leaf_to, LEAF_STROKE_PT) + _stroke_curve(
        leaf_to, c1, c2, swing_end, LEAF_STROKE_PT
    )


def swing_sides(plan: Plan) -> Dict[str, Pt]:
    """The side each door swings to: into the rooms, not into the wall."""
    rooms = [Polygon(r.polygon_m) for r in plan.rooms]
    out: Dict[str, Pt] = {}
    for op in plan.openings:
        if op.kind != "door":
            continue
        wall = next((w for w in plan.walls if w.id == op.wall_id), None)
        if wall is None:
            continue
        ux, uy = wall.unit()
        best: Optional[Tuple[int, Pt]] = None
        for c in ((-uy, ux), (uy, -ux)):
            p = (op.center[0] + c[0] * op.width_m, op.center[1] + c[1] * op.width_m)
            inside = sum(1 for r in rooms if r.contains(Point(p)))
            if best is None or inside > best[0]:
                best = (inside, c)
        if best is not None:
            out[op.id] = best[1]
    return out


def plan_content(plan: Plan, swing_side: Optional[Dict[str, Pt]] = None) -> str:
    """The PDF content stream of a plan: wall faces, swings, glazing, text.

    The walls are drawn the way a CAD plan draws them: every wall is two
    parallel face lines a thickness apart, running between the neighbouring
    walls' faces, with a door gap in the run and a glazing line inside a
    window's stretch.
    """
    walls = {w.id: w for w in plan.walls}
    segs = drawn_segments(plan)
    out = ""
    for wall in plan.walls:
        ux, uy = wall.unit()
        nx, ny = -uy, ux
        ht = wall.thickness_m / 2
        for s0, s1 in segs.get(wall.id, []):
            if s1 - s0 < 1e-6:
                continue
            p0 = wall.point_at(s0)
            p1 = wall.point_at(s1)
            for side in (-1.0, 1.0):
                a = (p0[0] + nx * ht * side, p0[1] + ny * ht * side)
                b = (p1[0] + nx * ht * side, p1[1] + ny * ht * side)
                out += _stroke_line(a, b, STROKE_PT)
    for op in plan.openings:
        wall = walls[op.wall_id]
        if op.kind == "door":
            side = (swing_side or {}).get(op.id)
            if side is None:
                side = (-wall.unit()[1], wall.unit()[0])
            out += _door_symbol(op, wall, side)
        else:  # window: a glazing line inside the wall band
            ux, uy = wall.unit()
            hw = op.width_m / 2
            a = (op.center[0] - ux * hw, op.center[1] - uy * hw)
            b = (op.center[0] + ux * hw, op.center[1] + uy * hw)
            out += _stroke_line(a, b, GLAZING_STROKE_PT)
    for room in plan.rooms:
        lx, ly = room.label_pos
        out += _text(lx, ly + 0.12, room.name, LABEL_PT)
        out += _text(lx, ly - 0.12, room.number, LABEL_PT)
    for i, txt in enumerate(plan.dimension_texts):
        out += _text(-1.4, -0.9 - 0.35 * i, txt, DIM_PT)
    return out


def write_pdf(
    path: Path, content: str, width: float = SHEET_W_PT, height: float = SHEET_H_PT
) -> Path:
    """Write a one-page PDF with the given content stream (Helvetica, no deps)."""
    objects: List[bytes] = []

    def add(obj: bytes) -> int:
        objects.append(obj)
        return len(objects)

    font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    contents = add(
        f"<< /Length {len(content.encode('latin-1'))} >>\nstream\n".encode("latin-1")
        + content.encode("latin-1")
        + b"\nendstream"
    )
    page = add(
        (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width} {height}] "
            f"/Resources << /Font << /F1 {font} 0 R >> >> /Contents {contents} 0 R >>"
        ).encode("latin-1")
    )
    pages = add(f"<< /Type /Pages /Kids [{page} 0 R] /Count 1 >>".encode("latin-1"))
    add(f"<< /Type /Catalog /Pages {pages} 0 R >>".encode("latin-1"))

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode("latin-1") + obj + b"\nendobj\n"
    xref_at = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode("latin-1")
    out += b"0000000000 65535 f \n"
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode("latin-1")
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root {len(objects)} 0 R >>\n"
        f"startxref\n{xref_at}\n%%EOF\n"
    ).encode("latin-1")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(out))
    return path


def plan_bounds(plan: Plan) -> Tuple[float, float, float, float]:
    """The plan's bounding box in metres (walls and openings)."""
    xs: List[float] = []
    ys: List[float] = []
    for w in plan.walls:
        xs += [w.a[0], w.b[0]]
        ys += [w.a[1], w.b[1]]
    for o in plan.openings:
        xs.append(o.center[0])
        ys.append(o.center[1])
    if not xs:
        return (0.0, 0.0, 0.0, 0.0)
    return (min(xs), min(ys), max(xs), max(ys))


def translate_plan(plan: Plan, dx: float, dy: float) -> Plan:
    """The same plan, moved by ``(dx, dy)`` metres."""
    walls = [
        Wall(
            w.id,
            (w.a[0] + dx, w.a[1] + dy),
            (w.b[0] + dx, w.b[1] + dy),
            w.thickness_m,
            w.kind,
        )
        for w in plan.walls
    ]
    openings = [
        Opening(
            o.id,
            o.kind,
            o.wall_id,
            (o.center[0] + dx, o.center[1] + dy),
            o.width_m,
            o.s_m,
        )
        for o in plan.openings
    ]
    rooms = [
        Room(
            r.id,
            r.name,
            r.number,
            [(x + dx, y + dy) for x, y in r.polygon_m],
            [(x + dx, y + dy) for x, y in r.net_polygon_m],
            r.area_m2,
            r.net_area_m2,
            (r.label_pos[0] + dx, r.label_pos[1] + dy),
        )
        for r in plan.rooms
    ]
    return Plan(
        walls=walls,
        openings=openings,
        rooms=rooms,
        dimension_texts=list(plan.dimension_texts),
    )


def plan_offset(plan: Plan) -> Tuple[float, float]:
    """The shift applied to a plan so that it sits on the sheet."""
    minx, miny, _maxx, _maxy = plan_bounds(plan)
    return (SHEET_MARGIN_M - minx, SHEET_MARGIN_M - miny)


def sheet_mapping(plan: Plan) -> Dict[str, object]:
    """How plan metres map to the metres the reader reports.

    The reader reports room polygons in sheet metres measured from the
    page's lower-left corner, so the truth has to be shifted by the same
    amount to be compared with it.
    """
    dx, dy = plan_offset(plan)
    return {
        "scale_m_per_pt": M_PER_PT,
        "sheet_size_pt": [SHEET_W_PT, SHEET_H_PT],
        "plan_to_sheet_m": [
            round(dx + ORIGIN_PT[0] * M_PER_PT, 4),
            round(dy + ORIGIN_PT[1] * M_PER_PT, 4),
        ],
    }


def render_plan_pdf(path: Path, plan: Plan, swing_side: Optional[Dict[str, Pt]] = None) -> Path:
    """Render a plan to a vector PDF sheet.

    The plan is moved so that its lower-left corner sits ``SHEET_MARGIN_M``
    from the sheet's lower-left margin: an IFC model's coordinates need not
    start at the origin (the BIMCraft fixtures run from about -4 m), and a
    plan drawn off the sheet is a plan the reader cannot see.
    """
    dx, dy = plan_offset(plan)
    return write_pdf(path, plan_content(translate_plan(plan, dx, dy), swing_side))


def save_recipe(seed: int, outdir: Path, name: Optional[str] = None) -> Tuple[Path, Path]:
    """Write ``<name>.pdf`` and ``<name>.gt.json`` for one seed."""
    recipe = synthesize_recipe(seed)
    stem = name or f"plan_seed_{seed:03d}"
    outdir = Path(outdir)
    pdf = render_plan_pdf(outdir / f"{stem}.pdf", recipe.plan)
    gt = outdir / f"{stem}.gt.json"
    gt.write_text(
        json.dumps(recipe_ground_truth(recipe), indent=2, sort_keys=True), encoding="utf-8"
    )
    return pdf, gt


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser(description="Generate the #1446 synthetic plan fixtures")
    ap.add_argument("--seeds", type=int, default=20, help="number of seeds (seed = base+i)")
    ap.add_argument("--base-seed", type=int, default=0)
    ap.add_argument("--out", default="tests/fixtures/plan_recipe")
    args = ap.parse_args()
    out = Path(args.out)
    for i in range(args.seeds):
        seed = args.base_seed + i
        pdf, gt = save_recipe(seed, out)
        print(f"{seed}: {pdf.name} {gt.name}")


if __name__ == "__main__":
    main()
