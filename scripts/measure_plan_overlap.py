"""Measure the plan reader over the #1446 synthetic fixtures and the BIMCraft corpus.

This is the measurement harness of issue #1446 Phase 0. For every
``<name>.pdf`` / ``<name>.gt.json`` pair in a fixture directory it runs the
reader the pipeline runs -- ``ingest.pdf_ingest`` -> ``plan_walls.extract_walls``
-- and compares the result with the ground truth using the same comparison the
clinic validation uses (``plan_walls.compare_rooms``,
``plan_walls.wall_length_error``). Nothing here edits the reader or the
validator; it only measures them.

Every fixture gets a list of **failure modes**, the taxonomy the Phase 0
report's overlap table is built from:

``no_walls``
    the reader found no wall at all on the sheet
``room_count_mismatch``
    the reader found a different number of rooms than the model has
``room_area_error``
    a matched room's gross area is off by more than 1 %
``wall_length_error``
    the total wall length is off by more than 2 %
``door_miss`` / ``window_miss``
    the reader found fewer doors / windows than the model has
``opening_unclassified``
    a gap was read as an opening but not classified as door or window
``review:<kind>``
    the reader raised a review item of that kind (``unlabeled_face``,
    ``air_wall``, ``maybe_glazing``, ``room``, ...)

Usage::

    python scripts/measure_plan_overlap.py tests/fixtures/plan_recipe \
        --json /tmp/overlap.json
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ingest.pdf_ingest import ingest_pdf  # noqa: E402
from plan_walls import compare_rooms, extract_walls, wall_length_error  # noqa: E402

ROOM_AREA_TOL = 0.01  # 1 % gross-area error on a matched room
WALL_LENGTH_TOL = 0.02  # 2 % total wall length error


def _sheet_dict(sheet) -> dict:
    return sheet.to_dict() if hasattr(sheet, "to_dict") else sheet


def _shift(points, offset):
    dx, dy = offset
    return [[round(float(x) + dx, 4), round(float(y) + dy, 4)] for x, y in points]


def measure_fixture(pdf: Path, gt_path: Path, m_per_pt: float) -> dict:
    """Read one fixture with the pipeline's reader and compare with its truth."""
    gt = json.loads(gt_path.read_text(encoding="utf-8"))
    res = ingest_pdf(pdf)
    sheet = _sheet_dict(res.sheets[0])
    pw = extract_walls(sheet, m_per_pt)

    # the truth is in plan metres; the reader reports sheet metres
    offset = gt.get("plan_to_sheet_m", [0.0, 0.0])
    truth_rooms = [_shift(r["polygon_m"], offset) for r in gt.get("rooms", [])]
    pred_rooms = [r.polygon_m for r in pw.rooms]
    cmp = compare_rooms(pred_rooms, truth_rooms)
    cmp.pop("per_room", None)

    truth_wall_len = sum(float(w["length_m"]) for w in gt.get("walls", []))
    pred_wall_len = float(pw.stats.get("wall_length_m", 0.0))
    werr = wall_length_error(pred_wall_len, truth_wall_len) if truth_wall_len else None

    truth_doors = int(gt.get("expected", {}).get("n_doors", 0))
    truth_windows = int(gt.get("expected", {}).get("n_openings", 0)) - truth_doors
    det_doors = sum(1 for o in pw.openings if o.get("kind") == "door")
    det_windows = sum(1 for o in pw.openings if o.get("kind") == "window")
    det_unclassified = sum(1 for o in pw.openings if not o.get("kind"))

    modes = []
    if not pw.walls:
        modes.append("no_walls")
    if cmp["n_pred"] != cmp["n_truth"]:
        modes.append("room_count_mismatch")
    if cmp["area_err_max"] is not None and cmp["area_err_max"] > ROOM_AREA_TOL:
        modes.append("room_area_error")
    if werr is not None and werr > WALL_LENGTH_TOL:
        modes.append("wall_length_error")
    if det_doors < truth_doors:
        modes.append("door_miss")
    if det_windows < truth_windows:
        modes.append("window_miss")
    if det_unclassified:
        modes.append("opening_unclassified")
    review_kinds = Counter(item.get("kind", "?") for item in pw.review)
    for kind, n in sorted(review_kinds.items()):
        modes.append(f"review:{kind}")

    return {
        "fixture": pdf.stem,
        "pdf": str(pdf),
        "gt": str(gt_path),
        "seed": gt.get("seed"),
        "rooms": cmp,
        "wall_length_m": {
            "pred": round(pred_wall_len, 3),
            "truth": round(truth_wall_len, 3),
            "err": None if werr is None else round(werr, 4),
        },
        "openings": {
            "pred_doors": det_doors,
            "truth_doors": truth_doors,
            "pred_windows": det_windows,
            "truth_windows": truth_windows,
            "unclassified": det_unclassified,
        },
        "review": dict(review_kinds),
        "modes": modes,
    }


def measure_dir(fixture_dir: Path, m_per_pt: float) -> list:
    out = []
    for pdf in sorted(fixture_dir.glob("*.pdf")):
        gt_path = pdf.with_suffix("").with_suffix(".gt.json")
        if not gt_path.exists():
            gt_path = pdf.with_suffix(".gt.json")
        if not gt_path.exists():
            continue
        out.append(measure_fixture(pdf, gt_path, m_per_pt))
    return out


def summarise(records: list) -> dict:
    by_mode = defaultdict(list)
    for rec in records:
        for mode in rec["modes"]:
            by_mode[mode].append(rec["fixture"])
    return {
        "n_fixtures": len(records),
        "n_clean": sum(1 for r in records if not r["modes"]),
        "modes": {m: sorted(v) for m, v in sorted(by_mode.items())},
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("fixture_dir", type=Path, nargs="+", help="dir(s) with *.pdf + *.gt.json")
    ap.add_argument("--json", type=Path, help="write the full measurement here")
    ap.add_argument("--m-per-pt", type=float, default=None, help="override the sheet scale")
    args = ap.parse_args(argv)

    out = {}
    for d in args.fixture_dir:
        m_per_pt = args.m_per_pt
        if m_per_pt is None:
            gt_files = sorted(d.glob("*.gt.json"))
            if not gt_files:
                print(f"{d}: no ground truth found", file=sys.stderr)
                continue
            m_per_pt = float(json.loads(gt_files[0].read_text())["scale_m_per_pt"])
        records = measure_dir(d, m_per_pt)
        out[str(d)] = {"records": records, "summary": summarise(records)}
        print(f"== {d} ({len(records)} fixtures)")
        for rec in records:
            print(
                f"  {rec['fixture']:<28} rooms {rec['rooms']['n_pred']}/{rec['rooms']['n_truth']} "
                f"area_err_max {rec['rooms']['area_err_max']} "
                f"wall_err {rec['wall_length_m']['err']} "
                f"doors {rec['openings']['pred_doors']}/{rec['openings']['truth_doors']} "
                f"windows {rec['openings']['pred_windows']}/{rec['openings']['truth_windows']} "
                f"modes {','.join(rec['modes']) or '-'}"
            )
        print(json.dumps(out[str(d)]["summary"], indent=2))
    if args.json:
        args.json.write_text(json.dumps(out, indent=2, sort_keys=True), encoding="utf-8")
        print(f"wrote {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
