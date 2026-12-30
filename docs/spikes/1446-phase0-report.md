# #1446 Phase 0 report: synthetic plan fixtures — overlap check

Status: Phase 0 complete. Verdict: **KILL** (narrowly scoped — see §4).
Authorship note: two worker runs (balanced, MiniMax-M2.7) built the
generator, the BIMCraft plan renderer, the fixtures, and the measurement
harness, each hitting the 60-step cap before writing this report. The
supervisor ran the harness, added the determinism tests, fixed lint
fallout, and authored this report from the measured output. All numbers
below are from `scripts/measure_plan_overlap.py` run by the supervisor on
2026-12-15 against the fixtures in this PR; the JSON output is
reproducible with the commands in §5.

## 1. What was built

- `synth/plan_recipe.py` — one architectural recipe family: single-story
  rectangular plans, parameterized wall lengths/thicknesses, door and
  window openings at seeded positions, room labels, dimension strings.
  Each seed co-generates a rendered plan PDF (in the format the plan
  reader ingests) and a ground-truth JSON (wall segments, opening counts
  and host-wall links, room areas), so the two cannot drift apart.
- `synth/bimcraft_plan.py` — renders plans from BIMCraft IFC geometry
  (the house, house-variant-a, and tworoom models) into the same PDF +
  ground-truth pair shape, so the same reader and comparison run over
  both corpora.
- Fixtures: 20 seeded synthetic plans (`tests/fixtures/plan_recipe/`)
  and 3 BIMCraft-geometry plans (`tests/fixtures/plan_recipe/bimcraft/`),
  plus the IFC sources under `tests/fixtures/bimcraft/`.
- `scripts/measure_plan_overlap.py` — runs the pipeline's own reader
  (`ingest.pdf_ingest` → `plan_walls.extract_walls`) over every fixture
  and classifies failures into a fixed taxonomy (no_walls,
  room_count_mismatch, room_area_error, wall_length_error, door_miss,
  window_miss, opening_unclassified, review:<kind>), using the clinic
  comparison (`plan_walls.compare_rooms`, `plan_walls.wall_length_error`).
- Determinism: `tests/test_plan_recipe_determinism.py` (3 tests, pass) —
  same seed → identical ground truth and identical rendered content.

## 2. Corpus caveat (read before the verdict)

PR #1438, the BIMCraft fixture corpus this issue names as the real-corpus
side of the overlap check, is still OPEN; `tests/fixtures/bimcraft/` does
not exist on develop. The BIMCraft side here is therefore the worker's
own IFC fixtures rendered to plans by `synth/bimcraft_plan.py` — real
building geometry, but rendered by the same hand that built the synthetic
renderer. The overlap check below is thus weaker than the issue's design:
it compares two rendered corpora, not synthetic fixtures against the
merged real corpus. Re-running the harness against PR #1438's corpus
once it lands is a one-command follow-up (§5).

## 3. Measured results

Synthetic set (20 seeds): 3 clean, 17 with at least one failure mode.
BIMCraft-geometry set (3 plans): 0 clean, all 3 with exactly one mode.

| Failure mode | Synthetic (of 20) | BIMCraft-geometry (of 3) |
|---|---|---|
| wall_length_error (>2% total) | 15 | 3 |
| window_miss | 8 | 0 |
| opening_unclassified | 5 | 0 |
| door_miss | 4 | 0 |
| room_count_mismatch | 2 | 0 |
| review:unclosed_wall | 2 | 0 |
| room_area_error (>1%) | 1 | 0 |

Rooms are the synthetic set's blind spot, exactly the circular-validation
failure the issue warned about: matched-room area error is 0.0 on 19 of
20 synthetic plans (the generator and the reader share the same rectangle
assumptions), so the synthetic fixtures can say almost nothing about
room-formation failures on real drawings.

The one shared mode is real but confounded. Wall length is under-read on
both corpora (synthetic error 1.8–5.9%, BIMCraft-geometry 5.6–7.4%,
always pred < truth). However, ground truth counts full wall length
including opening spans, while the reader measures drawn segments; part
of the gap is a definition difference, not a reader failure, and the
share is not separated in this run. The correspondence is suggestive,
not proven.

The synthetic-only modes (door_miss, window_miss, opening_unclassified on
4–8 of 20 seeds, zero on the BIMCraft-geometry plans) trace to how the
recipe renderer draws door swings and window symbols — the BIMCraft
plans' openings were all read and classified correctly (4 doors/5
windows on both house plans, 1/1 on tworoom). These modes measure the
renderer, not the reader, and there is no evidence they occur on real
corpus sheets.

## 4. Verdict

**KILL** for the recipe as a proxy for real-corpus failures, per the
issue's own kill condition ("if the overlap check fails, this is circular
validation"):

- Of the 7 distinct synthetic failure modes, only 1 (wall_length_error)
  appears on the BIMCraft-geometry side, and that one carries an
  unresolved ground-truth definition confound.
- Room behaviour — the highest-value signal a fixture corpus could
  provide — is trivially perfect on synthetic plans by construction.
- The synthetic-only opening modes are renderer artifacts with no
  real-corpus counterpart in the measured set.

What survives the kill: the co-generation pattern itself is sound and
cheap, the harness (`scripts/measure_plan_overlap.py`) is corpus-agnostic
and should be re-run against PR #1438's BIMCraft corpus when it lands,
and the wall-length under-read is worth one scoped follow-up with
drawn-length ground truth (the generator already computes drawn
segments) to separate the definition gap from a real reader shortfall.
Per the issue, effort belongs on expanding the BIMCraft corpus, not on
more synthetic recipe families.

## 5. Reproduce

```bash
uv run --no-sync python scripts/measure_plan_overlap.py tests/fixtures/plan_recipe --json /tmp/overlap-synth.json
uv run --no-sync python scripts/measure_plan_overlap.py tests/fixtures/plan_recipe/bimcraft --json /tmp/overlap-bimcraft.json
uv run --no-sync python -m pytest tests/test_plan_recipe_determinism.py -q
```

## 6. Limitations

- BIMCraft side is 3 plans rendered by this spike's own renderer, not
  the PR #1438 corpus (see §2). Small n; percentages are indicative.
- The reader measured is the vector plan reader (`plan_walls`), not the
  YOLO detector in `detector/` — the issue's "detector" language maps to
  the ingest path these fixtures can actually feed.
- validate.py's battery was not separately scored per fixture; the
  measurement covers the reader comparison the overlap table is built
  from. The review-item modes (`review:<kind>`) are the validate-side
  signal the harness does capture.
- Ground-truth wall length counts opening spans (see §3 confound).
