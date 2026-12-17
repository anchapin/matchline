"""Render a BIMCraft IFC fixture as a plan sheet (#1446 Phase 0).

The BIMCraft corpus (#1433) is the repo's real-corpus complement: three IFC
fixtures whose ground truth is known by construction (a scripted two-room
model, the sample house, and a variant of it with a moved divider). This
module turns one of those IFC files into a **plan sheet** in the same format
the synthetic recipe writes (``synth.plan_recipe``), so the *same* plan
detector can be run over synthetic and real-corpus material.

The rendering is geometry-driven and independent of the pipeline's IFC
importer: wall centrelines and thicknesses come from the wall solids' plan
footprints, opening rectangles from the wall voids, room polygons from the
space solids. The IFC's own ground truth (space areas, wall and opening
counts) is what the detector is scored against.

Entry points:

* ``plan_from_ifc(path)`` -> ``(Plan, ground_truth_dict)``
* ``save_bimcraft_plan(ifc_path, outdir)`` -> ``(pdf_path, gt_path)``
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from shapely.geometry import MultiPoint, Polygon

from .plan_recipe import (
    M_PER_PT,
    SHEET_H_PT,
    SHEET_W_PT,
    Opening,
    Plan,
    Room,
    Wall,
    sheet_mapping,
)

SCHEMA = "matchline.synth_bimcraft_plan/1"


def _settings():
    import ifcopenshell.geom as G

    s = G.settings()
    try:
        s.set("use-world-coords", True)
    except Exception:  # pragma: no cover - older/newer bindings
        pass
    return s


def _footprint(element) -> Optional[Polygon]:
    """The plan footprint (XY convex hull) of an element's solid."""
    import ifcopenshell.geom as G
    import numpy as np

    try:
        shape = G.create_shape(_settings(), element)
    except Exception:
        return None
    verts = np.array(shape.geometry.verts, dtype=float).reshape(-1, 3)
    if len(verts) == 0:
        return None
    pts = [(float(x), float(y)) for x, y, _ in verts]
    hull = MultiPoint(pts).convex_hull
    if hull.geom_type != "Polygon" or hull.area <= 0:
        return None
    return hull


def _rect_axes(
    poly: Polygon,
) -> Optional[Tuple[Tuple[float, float], Tuple[float, float], float, float]]:
    """Centreline endpoints, thickness and length of a rectangular footprint.

    The long edge of the footprint's rotated rectangle gives the wall's
    direction and the rectangle's centre gives the centreline's middle. The
    two short edges share a direction but not a midpoint, so the centre must
    come from the rectangle, not from either short edge.
    """
    rect = poly.minimum_rotated_rectangle
    coords = list(rect.exterior.coords)[:4]
    edges = []
    for i in range(4):
        a, b = coords[i], coords[(i + 1) % 4]
        edges.append((math.dist(a, b), a, b))
    lengths = sorted(e[0] for e in edges)
    t = lengths[0]
    length = lengths[-1]
    long = max(edges, key=lambda e: e[0])
    ux, uy = (long[2][0] - long[1][0]) / length, (long[2][1] - long[1][1]) / length
    cx = sum(p[0] for p in coords) / 4.0
    cy = sum(p[1] for p in coords) / 4.0
    a = (cx - ux * length / 2, cy - uy * length / 2)
    b = (cx + ux * length / 2, cy + uy * length / 2)
    return a, b, t, length


def plan_from_ifc(path: Path) -> Tuple[Plan, dict]:
    """Build a plan sheet (and its ground truth) from a BIMCraft IFC fixture."""
    import ifcopenshell
    import ifcopenshell.util.element as ue

    f = ifcopenshell.open(str(path))
    storeys = f.by_type("IfcBuildingStorey")
    if not storeys:
        raise ValueError(f"{path}: no building storey")
    # the ground storey: the one whose elements sit lowest
    chosen = None
    best_z = None
    for st in storeys:
        zs = []
        for el in ue.get_decomposition(st):
            if el.is_a("IfcElement"):
                zs.append(getattr(el, "Elevation", 0.0) or 0.0)
        z = min(zs) if zs else 0.0
        if best_z is None or z < best_z:
            best_z, chosen = z, st
    elements = [
        e for e in ue.get_decomposition(chosen) if e.is_a("IfcElement") or e.is_a("IfcSpace")
    ]

    walls: List[Wall] = []
    wall_foot: Dict[int, Polygon] = {}
    wall_elements = []
    for el in elements:
        if not el.is_a("IfcWall"):
            continue
        fp = _footprint(el)
        if fp is None:
            continue
        axes = _rect_axes(fp)
        if axes is None:
            continue
        a, b, t, length = axes
        wall = Wall(
            id=f"IFC{len(walls) + 1}",
            a=(a[0], a[1]),
            b=(b[0], b[1]),
            thickness_m=round(t, 4),
            kind="exterior" if "exterior" in (el.Name or "").lower() else "interior",
        )
        wall_elements.append(el)
        walls.append(wall)
        wall_foot[el.id()] = fp
    wall_of_element = {el.id(): w for el, w in zip(wall_elements, walls)}

    # openings: the voids cut in the walls
    openings: List[Opening] = []
    # the door/window that fills each void (the void is cut in the host wall)
    filler_of_void = {}
    for rel in f.by_type("IfcRelFillsElement"):
        filler_of_void[rel.RelatingOpeningElement.id()] = rel.RelatedBuildingElement
    for rel in f.by_type("IfcRelVoidsElement"):
        void = rel.RelatedOpeningElement
        host = rel.RelatingBuildingElement
        if host is None or host.id() not in wall_of_element:
            continue
        fp = _footprint(void)
        if fp is None:
            continue
        axes = _rect_axes(fp)
        if axes is None:
            continue
        a, b, t, length = axes
        centre = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        # host wall
        host_wall = wall_of_element.get(host.id())
        if host_wall is None:
            continue
        # position along the host wall
        ux, uy = host_wall.unit()
        rel_pos = (centre[0] - host_wall.a[0], centre[1] - host_wall.a[1])
        s = rel_pos[0] * ux + rel_pos[1] * uy
        filler = filler_of_void.get(void.id())
        kind = "window" if (filler is not None and filler.is_a("IfcWindow")) else "door"
        openings.append(
            Opening(
                id=f"O{len(openings) + 1}",
                kind=kind,
                wall_id=host_wall.id,
                center=centre,
                width_m=round(length, 4),
                s_m=round(s, 4),
            )
        )

    # rooms: the space footprints
    rooms: List[Room] = []
    for el in elements:
        if not el.is_a("IfcSpace"):
            continue
        fp = _footprint(el)
        if fp is None:
            continue
        poly = fp
        ring = list(poly.exterior.coords)
        area = poly.area
        cx = sum(p[0] for p in ring[:-1]) / (len(ring) - 1)
        cy = sum(p[1] for p in ring[:-1]) / (len(ring) - 1)
        name = getattr(el, "LongName", None) or el.Name or "ROOM"
        number = el.Name or str(len(rooms) + 1)
        rooms.append(
            Room(
                id=f"S{len(rooms) + 1}",
                name=str(name),
                number=str(number),
                polygon_m=[(round(x, 4), round(y, 4)) for x, y in ring[:-1]],
                net_polygon_m=[(round(x, 4), round(y, 4)) for x, y in ring[:-1]],
                area_m2=round(area, 4),
                net_area_m2=round(area, 4),
                label_pos=(cx, cy),
            )
        )

    plan = Plan(walls=walls, openings=openings, rooms=rooms, dimension_texts=[])
    gt = {
        "schema": SCHEMA,
        "source_ifc": Path(path).name,
        "storey": chosen.Name,
        "scale_m_per_pt": M_PER_PT,
        "sheet_size_pt": [SHEET_W_PT, SHEET_H_PT],
        "plan_to_sheet_m": sheet_mapping(plan)["plan_to_sheet_m"],
        "walls": [
            {
                "id": w.id,
                "kind": w.kind,
                "a_m": [round(w.a[0], 4), round(w.a[1], 4)],
                "b_m": [round(w.b[0], 4), round(w.b[1], 4)],
                "thickness_m": w.thickness_m,
                "length_m": round(w.length_m, 4),
            }
            for w in walls
        ],
        "openings": [o.to_dict() for o in openings],
        "rooms": [
            {
                "id": r.id,
                "name": r.name,
                "number": r.number,
                "polygon_m": r.polygon_m,
                "area_m2": r.area_m2,
            }
            for r in rooms
        ],
        "expected": {
            "n_walls": len(walls),
            "n_openings": len(openings),
            "n_doors": sum(1 for o in openings if o.kind == "door"),
            "n_windows": sum(1 for o in openings if o.kind == "window"),
            "n_rooms": len(rooms),
            "floor_area_m2": round(sum(r.area_m2 for r in rooms), 4),
        },
    }
    return plan, gt


def save_bimcraft_plan(ifc_path: Path, outdir: Path) -> Tuple[Path, Path]:
    """Write ``<stem>.plan.pdf`` and ``<stem>.plan.gt.json``."""
    from .plan_recipe import render_plan_pdf

    plan, gt = plan_from_ifc(ifc_path)
    outdir = Path(outdir)
    stem = Path(ifc_path).stem
    pdf = render_plan_pdf(outdir / f"{stem}.plan.pdf", plan)
    gt_path = outdir / f"{stem}.plan.gt.json"
    gt_path.write_text(json.dumps(gt, indent=2, sort_keys=True), encoding="utf-8")
    return pdf, gt_path


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser(description="Render BIMCraft IFC fixtures as plan sheets")
    ap.add_argument("ifc", nargs="+")
    ap.add_argument("--out", default="tests/fixtures/plan_recipe/bimcraft")
    args = ap.parse_args()
    for p in args.ifc:
        pdf, gt = save_bimcraft_plan(Path(p), Path(args.out))
        print(f"{pdf} {gt}")


if __name__ == "__main__":
    main()
