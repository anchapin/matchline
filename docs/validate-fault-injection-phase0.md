# Validate fault-injection + shared-value recall — Phase 0 report (#1445)

Phase 0 (measurement first, gated) for the two CivilCADBench-mined methods
aimed at the validator. Naming note: the issue says "validate.py"; on this
base the validator is the `validate/` package. Nothing was renamed and no
production code was changed in this run.

Harness: `tests/test_validate_fault_injection.py` (8 tests, all passing).
Fixtures: two known-good extractions built in-repo
(`synth.multidiscipline.generate_building` + `link.build_model`), referred
to below as `linked_extraction` and `clean_model`. Faults are injected one
at a time with a fixed seed; a fault counts as caught when the validator's
penalty set (checks fired / errors vs the clean baseline) changes.

## 1. Fault-injection catch rates (isolated, one fault at a time)

| Fault kind | linked_extraction | clean_model | Checks that fired |
|---|---|---|---|
| Move entity between categories | 0/10 = 0% | 0/4 = 0% | none |
| Delete texts (share) | 5/20 = 25% | 4/8 = 50% | area_conservation, window_tag_coverage |
| Change one digit in values (share) | 2/41 = 5% | 14/22 = 64% | area_closure, area_conservation, area_definitions_reconcile, elevation_placement_consistency, envelope_area_matches_perimeter, facade_opening_closure, space_area_matches_polygon, space_volume_matches_area_height, takeoff_counts_reconcile |
| Swap two categories | 0/1 = 0% | 0/1 = 0% | none |

Share-batch arm (a share-sized batch of each class at once):
category move 0/8 detected, category swap 0/8 detected, delete-texts 8/8
detected, digit-change 7/8 detected.

Headline gap: **category faults are invisible to the validator.** Moving an
opening between categories (e.g. window to door) or swapping two categories
is caught 0% of the time in every arm: no check cross-references an
opening's category against the schedule category or the takeoff rollup, so
a reclassified opening silently leaves one rollup and joins another.

## 2. Harmless transform (false alarms)

Whole-page shift: 0/1 false alarms on each fixture (0%). The validator
stays silent on the harmless transform, as required.

## 3. Shared-value recall

Definition: for a value that appears for the same entity in more than one
representation (schedule, elevation grid, elevation no-grid), recall is the
share of those repeated source values that the extracted model also
carries, consistently. Measured on the linked-extraction fixture: 7 shared
values (window width/height for the scheduled windows).

- Strict (channel-matched, i.e. the value must land in the model's
  corresponding field): 3/7 = 42.9%
- Lenient (value present anywhere in the model): 7/7 = 100%
- Cross-representation disagreements in the source representations: 0

The 4 strict misses are the schedule-channel window width/height values:
the source repeats them identically across schedule and both elevation
representations, but the model carries no corresponding value
(`model=None`). That is an extraction-completeness gap surfaced by the
recall definition, not a cross-sheet disagreement.

## 4. Verdict against the pre-registered Phase 0 bar

PROCEED-worthy gap, on both arms of the bar:

- Injected content faults pass undetected: category move and category
  swap faults are caught 0% across both fixtures and both arms.
- Cross-representation measurement is now defined and shows a real
  strict-recall shortfall (42.9%) driven by schedule-channel window
  dimensions not carried into the model.

Phase 1 wiring (a category cross-check in the validator, and/or carrying
schedule window dimensions through) is a separate brief and was NOT done
here, per the gate.

## Limitations

- Two synthetic fixtures only; catch rates on real drawing extractions
  may differ. The swap arm has n=1 per fixture in the isolated arm (the
  share-batch arm, n=8, is the stronger signal and agrees: 0% caught).
- The harness measures the validator's penalty set, not export outcomes;
  a fault the validator penalizes only as a warning counts as caught.

## 5. Verification (manager re-run at collection)

- `python3 -m pytest tests/test_validate_fault_injection.py -q -s` →
  8 passed (numbers above are from that run's printed tables).
- New tests add 8 collected tests: CI's `EXPECTED_TEST_COUNT` 4370 →
  4378. The ci.yml bump is a workflow-file change and is deliberately NOT
  in this PR; it goes through the desktop-push route like the #1438–#1441
  bumps.
- Environment note: this VM has no `uv` and no `ruff` module, so the
  contract's `uv run` Verify set could not be run locally; pytest ran on
  the system interpreter with user site-packages. Ruff/format status of
  the new file is CI's to report.
