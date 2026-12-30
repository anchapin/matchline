# BIMCraft fixture corpus (#1433)

Scripted-BIM fixtures for the IFC importer, mined from BIMCraft
(IPedrax/BIMCraft, open-source clean-room Revit-style BIM in Rust,
MIT OR Apache-2.0). The point of the corpus is ground truth known by
construction: every fixture was generated from a script or a built-in
sample whose geometry is defined exactly, so the golden records below
come from the generating model, not from whatever the importer happens
to output. Phase 0 of #1433 verified the ground truth against the
BIMCraft model itself (0.0% area error on all 12 space checks); the
regression tests in `tests/test_ifc_bimcraft_corpus.py` pin the
importer against it.

## Provenance

- Tool: BIMCraft v0.12.0 release CLI (`bimcraft-cli`), checksum
  verified against the release SHA256SUMS.
- Source pin: `f902289cc037272254b51b834d9f81f97192520b`
  (IPedrax/BIMCraft, 2026-11-26).
- Generated: 2026-11-28, during #1433 Phase 0.
- Validation: all three IFC files pass IfcOpenShell 0.9.0 validation
  with zero errors (schema IFC4).

## Fixtures and generation

| Fixture | How it was generated |
|---|---|
| `tworoom.ifc` | `bimcraft-cli run --script tworoom.bimcraft.txt --save tworoom.ifc` (script committed alongside; two rooms, one interior wall, one door, one window) |
| `house.ifc` | `bimcraft-cli run --sample --save house.ifc` (BIMCraft's built-in sample house) |
| `house-variant-a.ifc` | `bimcraft-cli run house.bimc --cmd 'move {"ids": [100011], "by": [500, 0]}' --save house-variant-a.ifc` (the sample house with its interior divider wall, element 100011 in the pinned build, moved 500 mm in x) |

Regenerating `tworoom.ifc` from the committed script with the pinned
CLI does not need to be byte-identical; the tests pass on semantic
equality via the golden record.

## Ground truth

Areas are the model's own quantities (gross / net, m2). The importer
is a gross-area reporter, so the tests assert gross only.

| Fixture | Spaces (gross / net) | Walls | Doors | Windows | Slabs | Roofs | Levels |
|---|---|---|---|---|---|---|---|
| tworoom | Room A 20.0 / 17.86, Room B 20.0 / 17.86 | 5 (4 ext, 1 int) | 1 | 1 | 0 | 0 | 2 |
| house | Living 24.0 / 22.04, Kitchen 18.0 / 16.24, Bedroom 14.0 / 12.54, Study 14.0 / 12.54 | 7 (4 ext, 3 int) | 4 | 5 | 1 | 1 | 2 |
| house-variant-a | Living 26.0 / 23.94, Kitchen 19.5 / 17.64, Bedroom 12.25 / 10.89, Study 12.25 / 10.89 | 7 (4 ext, 3 int) | 4 | 5 | 1 | 1 | 2 |

Exterior walls are type "Exterior - 300mm" in all three fixtures,
with this layer set (outside to inside), carried on the wall elements:

| Material | Thickness (m) |
|---|---|
| Brick | 0.100 |
| Insulation | 0.050 |
| Concrete block | 0.140 |
| Plaster | 0.010 |

Interior walls ("Interior - 100mm") carry no material association in
the files, and the golden records say so (`interior_wall_layers: []`).

All openings are hosted: every door and window fills a void in a wall
(9 IfcRelFillsElement and 9 IfcRelVoidsElement in the house fixtures).

Of the 9 hosted openings in the house fixtures, 6 sit in the four
exterior walls (the importer keeps those walls in the envelope, so those
6 openings are reported on an envelope wall) and 3 are interior doors
(their walls leave the envelope, so those 3 attach to no envelope wall).
In `tworoom.ifc` both openings (1 door, 1 window) sit in exterior
walls. A wall split into several envelope segments shares one host
GlobalId, so every segment of that wall reports the wall's openings.

## Known gaps (not asserted by the tests)

Each golden record carries a `known_gaps` section. A fix to either gap
should show up as a deliberate golden-record diff:

- #1437: the synthesized Construction carries no layer thicknesses
  and no U-value (layers is None); thicknesses live only on the
  BimElements, which is what the tests assert.

#1434 is closed and no longer listed: #1442 carries the host wall's
GlobalId on the opening (`SpaceOpening.host_global_id`) and #1443 hangs
the openings hosted in a wall on the envelope wall that wall built
(`EnvelopeWall.host_global_id` / `EnvelopeWall.openings`), so the
structured host-wall link the gap recorded is there now. The host wall
GlobalId still also survives as provenance text; the structured fields
are what the link is built on.

Related findings with their own issues, not golden gaps: #1435
(spurious lighting review items), #1436 (triage fallback crash when
sklearn is unavailable).

## Manual render-back procedure

CI cannot run BIMCraft (external, unsigned binary), so render-back is
a manual check, proven in Phase 0:

```bash
bimcraft-cli run tests/fixtures/bimcraft/house.ifc --save /tmp/house-plan.png
```

Open the PNG and check, against the ground-truth table above:

- every room is labelled with name, number, and gross area;
- door swings and window wall-breaks are visible in the right walls;
- dimension strings and grid bubbles are present and legible.

The Phase 0 renders (sample house plan, and the two-room plan from
`tworoom.bimcraft.txt`) were judged drawing-quality and legible
enough for a reviewer to check a model against a source drawing.
