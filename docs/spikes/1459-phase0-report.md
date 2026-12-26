# #1459 Phase 0 report — dimension-grounded drawing benchmark (DraftForge-mined)

Phase 0 measurement only. Nothing here is wired into the regular bench or
the production pipeline. Method and numbers from
`scripts/measure_dimension_grounding.py`; supervisor re-ran the script
end-to-end at collection and the tables below are that run's output
(command: `uv run --no-sync python scripts/measure_dimension_grounding.py`).

## What was measured

Per sheet: of the values the extraction path produces, what share trace to
a value actually printed on that sheet (untraced = hallucination bucket),
and what share of printed values never reach the extraction output
(dropped; dimension callouts tracked separately). The same measurement
runs on a programmatically raster-degraded ("dirty") copy of each sheet
with unchanged ground truth, giving the clean-to-dirty delta.

Definitions and labelling (load-bearing):

- Printed value: every string recorded at fixture-generation time. The
  repo ships no committed rendered-plan PDF fixture set, so the sheets
  are generated deterministically inside the measurement script from the
  same PIL/DejaVu primitives `room_labels.synthesize_test_plan` uses;
  printed ground truth is therefore exact by construction.
- Extraction path: the production parsing/assignment functions
  (`room_labels.looks_like_dimension`, `parse_room_label`,
  `label_spaces_from_sheet`) over text boxes from a reader.
- Reader caveat: production OCR (`room_labels.detect_text`,
  rapidocr_onnxruntime) is not installable in this offline environment,
  so text boxes come from a deterministic glyph-template fallback reader
  that emits `room_labels.TextBox` objects. All numbers below are
  labelled with that reader; they measure the production parsing layer
  plus this reader, NOT production OCR.

## Headline numbers

| set | variant | printed | extracted | traced | untraced | dropped | dim dropped |
|---|---|---|---|---|---|---|---|
| ALL | clean | 66 | 64 | 78.1% | 13 | 22.7% | 23.1% |
| ALL | dirty | 66 | 92 | 20.7% | 73 | 71.2% | 96.2% |

Per sheet (clean):

| sheet | printed | extracted | traced | dropped | dim dropped | spaces exact |
|---|---|---|---|---|---|---|
| part_000 | 14 | 14 | 100.0% | 0.0% | 0/8 | n/a |
| part_001 | 14 | 14 | 100.0% | 0.0% | 0/8 | n/a |
| plan_000 | 14 | 13 | 53.8% | 50.0% | 3/5 | 5/6 |
| plan_001 | 14 | 13 | 53.8% | 50.0% | 3/5 | 5/6 |
| prod_plan_000 | 10 | 10 | 80.0% | 10.0% | 0/0 | 7/10 |

Clean untraced examples on the plan sheets are architectural dimension
strings and label merges, e.g. `17'-6"`, `12' 4"`, `1/2"`, `OPEN OFF CE 201`
(the printed `OPEN OFFICE 201` read with a dropped glyph), and a merged
`1/2" -- 1'-0"` segment. On the synthetic part sheets (DraftForge-style
explicit callouts) clean tracing is 100%.

Clean-to-dirty delta: traced share falls 78.1% -> 20.7% and dimension
drops rise 23.1% -> 96.2%. This delta is dominated by the fallback
glyph-template reader disintegrating under raster degradation (dirty
untraced output is mostly glyph fragments), so it is an upper bound on
reader fragility, not a measurement of production OCR robustness. The
one family where the dirty run still reads through the production
synthesized plan (`prod_plan_000`) degrades much less: 80.0% -> 70.0%
traced, 10.0% -> 30.0% dropped.

## Bar verdict

The issue's pre-registered bar: proceed to wiring only if Phase 0 shows a
real gap. It does, narrowly:

- PROCEED (dimension-string tracing on architectural sheets): on the
  plan sheets, clean dimension strings trace at only 53.8% with 3/5
  printed dimensions dropped per sheet. Feet/inch strings are exactly
  the values a dimension-grounded bench exists to catch, and they are
  the weakest family measured. A bench that scores extracted values
  against printed dimension strings is worth wiring for this family.
- DO NOT PROCEED on the dirty-restyle delta as measured here: with the
  fallback reader, the delta measures the reader, not the extraction
  method. Re-measure clean-vs-dirty with production OCR available
  before letting the delta change fixture policy.

## Domain caveat (from the issue, confirmed by the numbers)

DraftForge drawings are single mechanical parts with explicit dimension
callouts; on synthetic sheets built that way, tracing is perfect
(100%, 0 drops). Architectural sheets carry dimensions differently —
dimension strings (`17'-6"`), schedules, and notes — and that is
precisely where tracing breaks: the pairing method transfers cleanly to
callout-style text and does NOT transfer to architectural dimension
strings without a string-aware normalisation step (splitting merged
segments, parsing feet/inch composites). Any Phase 1 should be scoped
to that normalisation + scoring for dimension strings, not to a generic
re-implementation of the DraftForge pairing.

## Limitations

- Fallback reader, not production OCR (see above); absolute traced
  shares will move when rapidocr is available. The relative ordering
  (callouts >> dimension strings) is a parsing-layer result and is the
  part of this report to rely on.
- Fixtures are synthetic and small (5 sheets, 66 printed values);
  ground truth is exact, but sheet diversity is low.
- The worker run hit its 60-step cap while polishing reader thresholds;
  the supervisor verified the script end-to-end, fixed one ruff E501,
  and authored this report from the verified run.
