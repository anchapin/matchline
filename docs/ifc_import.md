# IFC import frontend (Tier 0)

`ifc/ifc_import.py`: `import_ifc(path) -> BuildingModel`. Reads an IFC4 file into
the canonical building model **without** `IfcRelSpaceBoundary` (ROADMAP.md
item 7). The drawing pipeline and the IFC pipeline converge on the same
`BuildingModel`; everything downstream (simplify → validate → export) is
shared.

**Supported schemas (#1351):** IFC4 (native), IFC4X3 including IFC4X3_ADD2
(native read — the Tier-0 reader's entity/attribute usage is a safe subset
of 4X3, so no translation is applied and no entity can be dropped by a
schema mapping; the model records `source_schema = "IFC4X3"`), and IFC2X3
(upgraded in memory to IFC4 first, #929). The installed IfcOpenShell
registers only the `IFC4X3_ADD2` identifier, so a file declaring plain
`IFC4X3` is opened from a temporary copy whose header identifier alone is
relabeled to `IFC4X3_ADD2` — entity data untouched — and the model records
`source_schema = "IFC4X3 (opened as IFC4X3_ADD2)"`.

## What Tier 0 recovers

| IFC source | Recovered as | Notes |
|---|---|---|
| `IfcProject`→`IfcSite`→`IfcBuilding`→`IfcBuildingStorey` via `IfcRelAggregates` | `Level` per storey (id `L1..Ln` by elevation) | model name from `IfcBuilding`/`IfcProject` |
| `IfcSpace` + own solid geometry | `Space` + footprint polygon, area, volume | polygon from `IfcExtrudedAreaSolid`/`IfcArbitraryClosedProfileDef`; room number parsed from trailing token of `Name` (`"OPEN OFFICE 101"` → name/number) |
| `IfcSpace` without geometry | `Space` with area from `Qto_SpaceBaseQuantities` quantities | quantity fallback order: solid → curve set → face set → Gross quantities (`GrossFloorArea`/`GrossVolume`, confidence 0.6, method `...:quantity`) → Net quantities (`NetFloorArea`/`NetVolume`, confidence 0.5, method `...:quantity_net` — net excludes walls/partitions, so it is kept distinguishable from Gross) + `space_no_geometry` review item either way |
| `IfcWall` (+StandardCase) | `BimElement` **and** `EnvelopeWall` (centerline segment) | dims from rectangle profile, else local extents via geometry kernel |
| `IfcSlab` / `IfcRoof` / `IfcColumn` / `IfcBeam` / `IfcCurtainWall` / `IfcDuctSegment` | `BimElement` inventory | placement-only elements recorded with confidence 0.5 |
| `IfcOpeningElement` + `IfcRelVoidsElement` + `IfcRelFillsElement` | `BimOpening` on the host wall's `BimElement` | width/height/sill/`s_center` from the opening solid mapped into the wall frame; category from fill class; tag parsed from fill `Name` |
| `IfcRelAssociatesMaterial` → `IfcMaterialLayerSet` | `BimElement.material_layers` + total thickness | the analytical wall-thickness answer (roadmap item 1, BIM path) |
| `IfcRelContainedInSpatialStructure` | element → storey assignment | |
| `IfcZone` via `IfcRelAssignsToGroup` | `Zone` with `space_ids` | opportunistic; skipped when absent |
| `IfcUnitAssignment` | length → meters scale | SI prefixes + `IfcConversionBasedUnit` (e.g. feet); defaults to 1.0 |

Every fact carries `Provenance(method="ifc_import:tier0:<aspect>")` and the
source `GlobalId` in its note, so IFC → model → gbXML/IFC round-trips stay
traceable. `model.log_revision(..., "ingest", ...)` records the import.

Deliberately **not** attached in Tier 0: openings to spaces, and facade
(N/S/E/W) classification of envelope walls — both need adjacency, which is
Tier 1.

### Roof U-value

`IfcRoof` (`Pset_RoofCommon`) and `IfcSlab` with PredefinedType ROOF
(`Pset_SlabCommon`) are read for a stated `ThermalTransmittance`; the value
is never coerced from another property. When every roof element that states
one agrees (within 1e-6), one `IFC-RU<value>` construction is made
(`ifc_import:tier0:roof_u`, confidence 0.9) and set as
`BuildingModel.roof_construction_id`. Disagreeing values are not averaged:
the roof stays generic and the import revision note says why.

With no stated roof U anywhere, it is derived from roof layer sets with the
same rules as walls but ISO 6946 upward heat flow (Rsi 0.10, Rse 0.04; air
layers from the Table 2 upward column, 0.16 m²K/W at 25-300 mm):
`IFC-RUL<value>` (`roof_u_layers`, 0.8) from the file's own conductivities,
`IFC-RUM<value>` (`roof_u_lookup`, 0.6) when any layer needed the materials
table. Every roof element that has a layer set must yield a value and all
must agree, otherwise the roof stays generic with a note: one roof
construction would otherwise guess for the element it could not derive.
Roof elements without a layer set (an `IfcRoof` aggregating its slabs) are
skipped. Upward flow is the heating-season case; ISO 6946 Table 1 note 1
suggests horizontal values when a direction-independent U is wanted.

### Ground slab U-value

`IfcSlab` with PredefinedType BASESLAB is read for a stated
`Pset_SlabCommon.ThermalTransmittance`. Agreeing values make one
`IFC-SU<value>` construction (`ifc_import:tier0:slab_u`, confidence 0.9) set
as `BuildingModel.slab_construction_id`; disagreeing values leave the slab
generic with a revision note. FLOOR slabs are not assumed to touch the
ground. Slab U is never derived from layers: a slab on grade's U depends on
the ground and its perimeter (ISO 13370), which ISO 6946 layer sums ignore.

## Coordinate frame

IFC is Z-up. The canonical model is y-down (drawing frame); `bem_export`
flips y on the way out (north-up), so the importer mirrors it back:
`canonical = (x_ifc, -y_ifc, z_ifc)`. For foreign IFC files this is a
documented handedness choice, recorded in provenance.

## Confidence rationale

| Aspect | Confidence | Why |
|---|---|---|
| Spatial hierarchy / containment | 1.0 | explicit relationships, no inference |
| Space identity from solid | 0.95 | authored geometry |
| Space number from `Name` parse | 0.85 | convention-dependent heuristic |
| Space area from quantity fallback | 0.6 (Gross) / 0.5 (Net) + review | no geometry; quantity may be stale; Net figures exclude walls/partitions, hence the lower step |
| Element dims (profile or kernel) | 0.95 | measured from the solid |
| Element placement-only | 0.5 | inventory, no dims |
| Material layers | 0.95 | authored; thickness is exact |
| Openings (void+fill+solid) | 0.95 | measured in the wall frame |
| Opening tag from fill `Name` | 0.8 | convention-dependent parse |
| Zones from group assignment | 0.9 | explicit, but grouping intent varies |

## Known gaps

- **Thermal properties** (`Pset_MaterialThermal`) are usually absent in
  practice — the same material→property lookup table the drawing path needs.
  Wall U-values are read when the wall carries
  `Pset_WallCommon.ThermalTransmittance`: one `IFC-U<value>` construction per
  distinct positive U (`ifc_import:tier0:wall_u`, conf 0.9), each envelope
  segment names it, and `apply_wall_u_rollup` runs after Tier 1 assigns
  spaces. Zero, negative or non-numeric values are ignored, never coerced.
  When the pset is absent, U is derived from the wall's single
  `IfcMaterialLayerSet` as 1 / (Rsi + Σ tᵢ/kᵢ + Rse), ISO 6946 Rsi 0.13 and
  Rse 0.04 m²K/W, using `Pset_MaterialThermal.ThermalConductivity` per layer
  material: one `IFC-UL<value>` construction per distinct U
  (`ifc_import:tier0:wall_u_layers`, conf 0.8). Any layer without a
  conductivity, a ventilated layer, or more than one layer set means no value
  (never guessed); a stated `ThermalTransmittance` always wins.
  When a layer has no `Pset_MaterialThermal`, its conductivity falls back to
  `materials.lookup_conductivity` by material name (ASHRAE HOF 2005 values as
  published in EnergyPlus `datasets/ASHRAE_2005_HOF_Materials.idf`): one
  `IFC-UM<value>` construction per distinct U (`ifc_import:tier0:wall_u_lookup`,
  conf 0.6, the note lists each looked-up material and its table entry). A
  file-stated conductivity always wins per layer. Matching is all-keywords,
  most-specific-wins; names that match entries with different conductivities
  or match nothing give no value.
  Air layers without a stated conductivity (`IsVentilated` UNKNOWN, which IFC4
  defines as an air gap without air exchange, or a material/layer name saying
  air/cavity/void/gap) get the ISO 6946:2007 Table 2 resistance for
  unventilated layers, horizontal heat flow (0.11 at 5 mm rising to 0.18 m²K/W
  from 25 mm, linearly interpolated), on the same `IFC-UM` tier; the note cites
  the standard. `IsVentilated` TRUE (open to outside air) and air layers
  thicker than 0.3 m (no single U per ISO 6946 5.3.1) give no value. The table
  assumes high-emissivity faces (≥ 0.8); reflective foil-faced cavities would
  be overstated in U terms and are not detected.
- **MEP quality varies wildly**: ducts/zones are opportunistic, never
  load-bearing.
- **Multi-storey**: the hierarchy walk handles N storeys; the fixture only
  covers one (test-coverage gap, not a code gap).
- **Openings in curtain walls**, non-rectangular openings, `IfcBooleanClippingResult`
  / mapped representations: skipped in v1 (placement-level record only).
- **Space name→number** parsing is convention-dependent (`"101"`,
  `"A101"` work; exotic schemes won't).
- Facade classification and opening→space attachment are Tier 1 (below).

## Tier 1 / Tier 2 plan

**Tier 1 — geometric adjacency inference** (done, #666 and #681). There is no
single `infer_adjacency()` entry point; `import_ifc` runs the Tier 1 steps
directly after Tier 0: `_attach_openings_to_spaces` (opening → space, side
probes), `_classify_envelope` (exterior vs interior, facade from the outward
normal) and `_facades_onto_openings` (host wall facade onto its openings).
Every inference carries method + confidence; ambiguous cases go to the review
queue. Proximity/clash queries on IfcOpenShell solids were not needed: 2-D
probes against the space footprints settle every case the fixtures cover.

**Tier 2 — authored boundaries as cross-check**: when `IfcRelSpaceBoundary`
exists, run Tier 1 independently and flag disagreements for review.
Inferred-vs-authored agreement becomes a validation check, not a
load-bearing dependency.

### Tier 1 completion criteria

Tier 1 is done when all of the following are true.

#### Minimum viable feature set

| # | Criterion | What must be true |
|---|---|---|
| # | Criterion | Status |
|---|---|---|
| 1 | Tier 1 runs inside `import_ifc` after Tier 0 | done: `_attach_openings_to_spaces`, `_classify_envelope`, `_facades_onto_openings` (no `infer_adjacency` stub remains) |
| 2 | Every `Space` with an exterior wall has `space.openings` populated | done (#666); openings no room holds are counted and queued as `opening_attachment` |
| 3 | `SpaceOpening.host_facade` is set on every attached wall opening | done: copied from the host wall's classified envelope segment |
| 4 | `SpaceOpening.host_interval_m` is set on every attached opening with a width | done (#681): `[s_center_m − w/2, s_center_m + w/2]` along the **host wall from its origin** (the same frame as `s_center_m`), clamped to `[0, length_m]` |
| 5 | Every exterior envelope wall has a facade | done: nearest cardinal of the outward normal; a normal within 5° of a diagonal keeps that facade but drops to confidence 0.5 and is queued as `facade_unclear` (#681). Walls with no room on either side stay unclassified (empty facade, confidence 0.5) |
| 6 | Inferred facts carry `Provenance` with a Tier 1 method | done: `ifc_import:tier1:facade`, `ifc_ref_direction`, `ifc_import:tier1:opening_attachment` |
| 7 | Ambiguous cases go to the review queue | done: `opening_attachment` (unattached), `facade_unclear` (diagonal wall), `adjacency_ambiguous` (an opening whose edge reaches a room its centre does not, #681) |

**Algorithm note:** The fallback `_attach_openings_to_spaces` (currently at the end of `import_ifc`) implements a basic polygon-containment test: the opening's along-wall center point is projected into world coordinates and tested against each space polygon. Tier 1 replaces this with a proper proximity/clash query using IfcOpenShell geometry but the same data-flow: `BimOpening` → `SpaceOpening` on the correct `Space`.

**Host-wall axis resolution (#505).** Projecting the along-wall center needs the host wall's own axis, resolved in this order:

1. `_wall_direction_from_envelope` — the wall is matched to its envelope edge by *position*: an edge qualifies only if one of its endpoints coincides with the wall's placement, which is exactly how envelope edges are built from walls. Length only breaks ties between edges that share an endpoint, and the returned direction is oriented to start at the wall's placement, so its sign is geometric rather than a function of export order.
2. `_wall_direction_from_entity` — the wall's own `RefDirection`, used when no envelope edge coincides. Interior walls never match an envelope edge, so this is their normal path. Openings placed this way attach with confidence **0.85** and method `ifc_ref_direction` (just above the 0.80 review threshold) and are counted in `opening_attachment_summary.ref_direction_fallback` (#666).
3. Neither → the openings are left **unattached** and the wall is raised to the review queue as `opening_attachment`. The opening's world position is unknown in that case, and attaching it to whichever space contains a guessed point would silently mis-attribute it; openings feed the BEM takeoff via `datasets_adapter.rollup_takeoff`, so a wrong attachment becomes a wrong schedule.

Two defects fixed together here, because they mask each other:

- **Length-only matching.** The previous matcher took the first envelope edge within 0.1 m of the wall's length. Length is not an identity: every rectangle has two pairs of equal edges, so the winner depended on `model.envelope` ordering, and `ifc_export` writes walls in a nondeterministic set-derived order. A wrong edge yields a wrong direction, which puts the reconstructed point on the wrong side of the wall.
- **Off-by-half-a-wall projection.** `s_center_m` is measured from the wall's own origin along its local X axis — `_read_opening` validates it against `0 <= s <= length_m` — and `BimElement.placement_m` is that same origin. The reconstruction nevertheless subtracted `length_m / 2`, displacing every opening by half a wall along its own axis. On a 12 m wall that is 6 m, which dropped openings outright and could land them in a neighbouring space. This affected *every* wall, not only ambiguous ones.

The combination is what the #504 fixture was really measuring: with both present, the offset alone put the reconstructed point outside its space, and the ambiguity alone flipped which side it landed on.

Facade classification (`_classify_envelope`): the wall's outward normal is the side with no room; the facade is the cardinal axis with the largest absolute component. For a unit normal that component is never below cos 45° ≈ 0.707, so a "|dot| < 0.7" rule could never fire. Instead a normal whose larger component is below cos 40° ≈ 0.766, i.e. within 5° of a diagonal, is flagged `facade_unclear` (#681). The nearest cardinal is **kept** rather than left empty: `ifc_export` orders walls by `FACADE_ORDER.index(facade)` and the facade area budget sums gross wall area per facade, so an empty facade on an exterior wall would break export instead of asking a question. The review item carries the normal so the reviewer can re-file it.

#### Test buildings

| Building | Purpose | Why |
|---|---|---|
| `test_ifc_import.py` fixture (3-room, 6 openings, 4 walls) | Primary Tier 1 validation | All six openings (A, B, D1, D2) sit on the four exterior walls; each must land on exactly one space with no `adjacent_space_id` |
| `test_ifc_import.py` two-room model (#666) | Interior-wall and level cases | A door on the shared wall lands once, on the lower-id room, with `adjacent_space_id` naming the other; a wall on another level never attaches to these rooms |
| `bldg_3room` (synth, pipeline fixture) | IFC-import + link + validate round-trip | Confirms that Tier 1 output feeds the full pipeline (simplify → validate → export) without regression |

The IFC fixture is preferred for unit-level assertions (exact opening counts per space, exact `host_facade` values). The `bldg_3room` model is preferred for integration-level checks (validation battery passes end-to-end after Tier 1).

The interior-wall case lives in the small two-room model because the IFC fixture has no interior wall openings.

#### Side probes and interior openings (#666)

**Openings that straddle a room boundary (#681).** After the centre probes, the same two-sided probe runs 5 cm inside each end of the opening's `host_interval_m`. A room found at an edge but not at the centre means the opening crosses a partition line, so which room it opens into is a judgement call. It is attached by its centre (as before), marked `needs_review`, counted in `opening_attachment_summary.adjacency_ambiguous` (not an unattached reason) and queued as `adjacency_ambiguous`. Openings narrower than 10 cm are not edge-probed.

Once the opening's point on the wall centreline is known, Tier 1 probes half the wall thickness plus 5 cm out along the wall normal on **both** sides and looks for a space on the wall's own level at each probe. Exterior openings find one room. Interior openings find two: the opening is stored **once**, on the lower-id space, and `SpaceOpening.adjacent_space_id` names the other (model version 1.2), so a door is never counted twice. When neither probe lands in a room (a wall of unknown thickness drawn away from the room edge) the centre point itself is tried, as before. An opening with no room at all is counted in `opening_attachment_summary.outside_spaces` and raised as an `opening_attachment` review item.

#### validate/ guards

Tier 1 is blocked from shipping if any of these fire at error severity:

| Check | What it catches |
|---|---|
| `facade_opening_closure` | `SUM(space openings per facade) > gross wall area` — detects double-attachment or misclassified facade |
| `takeoff_counts_reconcile` | `count × schedule dims ≠ sum of recorded opening areas` — detects geometry-derived area vs schedule mismatches from incorrect attachment |
| `space_opening_attachment` (#666, **warn** only) | per level, IFC wall openings that no space holds; the message carries the `opening_attachment_summary` breakdown. Warn, not error: an unattached opening is still in the takeoff, it just has no room yet |
| `review_queue_acknowledged` (existing, **error**) | any unacknowledged `needs_review` item, which includes `facade_unclear` and `adjacency_ambiguous` |

Two checks were planned here and dropped in #681. `adjacency_review_acknowledged` would duplicate `review_queue_acknowledged`, which already blocks export on every unacknowledged review item of any kind. `facade_classification_complete` (no empty facade) does not fit the data: exterior walls always get a facade, and the only empty ones are walls with no room on either side, which are not known to be exterior at all. Those are reported in the import summary's "unclassified" count. `N_CHECKS` stays 49 (the live count; see `docs/validation.md`, #1375). `facade_opening_closure` and `takeoff_counts_reconcile` act as regression guards on the attached openings.

## IfcOpenShell notes (0.8.5, vendored)

- `create_shape` returns **product-local** vertices (placements not applied);
  the importer composes `IfcLocalPlacement` chains itself
  (`_placement_transform` / `_compose` / `_invert` / `_apply`).
- `add_wall_representation` emits `IfcArbitraryClosedProfileDef`, not
  `IfcRectangleProfileDef` — dims come from local extents via the kernel,
  with the rectangle-profile path kept as a fast path for other tools.
- Geometry-kernel vertices are in **file units**; the unit scale is applied
  by callers.
- `assign_representation` takes the `IfcShapeRepresentation` (it wraps the
  `IfcProductDefinitionShape` itself).
- `IfcConversionBasedUnit` (foot, inch -- the US-imperial shape) is read
  through its `ConversionFactor`: the factor's `ValueComponent` is a measure
  entity, so its number is unwrapped from `wrappedValue` before it is scaled
  by the factor's own SI unit (#1371).

## Tests

`tests/test_ifc_import.py` (count its tests with `pytest tests/test_ifc_import.py --collect-only`): the fixture is our own
`bem_export.write_ifc4` output enriched in test code (space solids, material
layer sets, opening/fill solids, an `IfcZone`, a placement-only duct, one
geometry-less space). Round-trip fidelity: space areas/volumes exact to
1e-6, wall lengths exact, opening dims/sills/tags exact, material layers
exact, zone membership exact.

## Limitations

- **Schema coverage is partial**: The importer handles `IfcSpace`, `IfcWall`, `IfcDoor`, `IfcWindow`, `IfcSlab`, `IfcZone`, and basic material layer sets. Structural elements (beams, columns, foundations), MEP systems, and custom property sets are not parsed.
- **Polygon-based adjacency inference**: Tier 1 uses 2-D probes against space footprints for opening attachment and exterior/interior classification. Non-planar walls, curved geometry, and complex openings may produce incorrect attachments.
- **Facade classification threshold is heuristic**: walls within 5° of a diagonal are flagged `facade_unclear` (cos 40° cut-off). It is not validated against real buildings with oblique facades.
- **IFC `host_interval_m` is wall-relative**: drawing-derived openings measure `[s0, s1]` along the whole facade; IFC openings measure it along their host wall from the wall origin. `opening_identity` uses `s_center_m` first, and the facade-frame daylight code (`compute_daylit_zones`) only runs in the drawing pipeline, so nothing mixes the two today.
- **No IfcOpenShell geometry for Tier 1**: Opening attachment in Tier 1 uses a fallback polygon-containment test; proper 3D clash detection is deferred to future tiers.
- **Host-wall matching relies on an import-side invariant**: the positional envelope match assumes an envelope edge endpoint coincides with the wall's placement, which holds because `_read_bim_elements` builds envelope edges from walls and openings attach before segments move onto centrelines (#579). After that, a wall's own segment is matched by GlobalId with its placement within the wall thickness of one end. A model whose envelope was populated some other way — with edges offset from wall centrelines, or split into sub-segments — will not match positionally, and those openings fall through to `RefDirection` or are left unattached and flagged. The 0.1 m endpoint tolerance is also a tolerance on that assumption, not a measured survey tolerance.
- **Refusing to guess loses openings**: when several same-length edges share a wall's origin, or none coincides, the wall direction resolves to `None` and its openings are dropped rather than mis-attributed. This trades completeness for correctness. The loss is counted per reason in `opening_attachment_summary`, appended to the import's revision note, and reported per level by the `space_opening_attachment` check (#666).
- **Geometry-less spaces are not handled**: Spaces without geometry are currently skipped; they do not appear in the BIM model output.
- **No IFC4 multi-level spatial structure**: The importer flattens the spatial hierarchy into a single building model; site, building, and floor levels are not preserved as separate entities.


## Daylight area under skylights

After skylights are attached to the space under them, each space with
skylights gets `daylight.toplit` zones (roadmap item 3, toplighting), per
ASHRAE 90.1 Section 3.2 "daylight area under skylights" as revised by the
addenda package t ... co to 90.1-2016 (Figure 3.2-2): the opening beneath the
skylight, extended horizontally in each direction by the smaller of 0.7 x
ceiling height and the distance to an opaque obstruction. `toplit_m2` is the
union of the zones, so overlaps are not double counted. Code:
`daylight_skylights.compute_skylight_daylight`.

- Ceiling height is the storey wall height (IFC spaces here carry no
  separate ceiling).
- Obstructions: only full-height ones, i.e. the space's own boundary walls
  (the zone is clipped to the space polygon). Partial-height obstructions
  inside a space are not in the model, so zones may be optimistic there.
- Multistory spaces (Figure 3.2-5) are not handled.
- A skylight with no plan position or size goes in
  `daylight.unplaced_skylights`, never placed by guess. On the drawing path,
  takeoff skylights carry a count and no position, so nothing is computed yet.

## Wall centrelines (#579)

An IFC wall's axis (its placement and RefDirection) is a reference line
the author chose: Revit puts it on the centre, a face, or a core face, and
matchline's own exporter puts it on the exterior face with the body
inward. After openings attach, each Tier 0 envelope segment is moved onto
the wall's **body centreline**, the line every later step assumes (end
joins #575, linings #577, unclaimed loops #581).

- The centre comes from the body profile's extents across the wall
  (geometry), or else from `IfcMaterialLayerSetUsage` (only when
  `LayerSetDirection` is `AXIS2`; POSITIVE spans `[offset, offset+total]`,
  NEGATIVE `[offset−total, offset]`). Geometry wins; a disagreement over
  1 mm is noted on the segment. With neither, the axis is kept and noted.
- Moved segments are counted in the import summary
  (`wall centrelines: N segments moved off the reference line`).
- Exterior-face walls lose half a wall at each corner once the joins close
  them, so envelope areas on a round trip of our own export come back at
  centreline length (a 20 m face wall of 0.2 m returns 19.8 m).
- Shading devices are hosted after the move; `ShadingSurface.offset_m`
  keeps the gap from the centreline out to the face the plate touches, so
  `depth_m` stays measured from the face and re-export puts the plate back
  on the same quad.
- `envelope_area_matches_perimeter` compares against the footprint offset
  by ±t/2 as well, since spaces may be drawn to either face.

## Junction splits and in-line continuations (#576)

After end joins, two passes run on the Tier 0 IFC segments of each level
(`ifc_wall_split.py`, idea from Pascal's `joinInLineEnds` and
`splitCrossingWalls`, MIT):

- **In-line continuations.** A thinner wall continuing a thicker one flush
  with one face ends beside the other's end, offset sideways by half the
  thickness difference. Its end moves onto the thicker wall's end so the
  two form one continuous run: near-parallel (sine ≤ 0.03), lateral offset
  within the thicker half-thickness + 0.01 m, along-axis gap ≤ 0.1 m, move
  ≤ 10% of the wall's length. Only the thinner wall moves; unknown
  thickness or two equally near candidates leave it as-is (tie noted).
- **Junction splits.** Two segments crossing mid-span (X) both split at the
  crossing; a segment end landing mid-span on another (T) splits the
  through segment. Junctions within the thicker half-thickness + 0.05 m of
  an end are corners, not splits. Pieces are `<id>.1`, `<id>.2`, … and keep
  the wall's GlobalId, construction and provenance, so facade
  classification names one space behind each piece (a 20 m exterior wall
  behind two rooms now gives each its own `space_id`). The BimElement
  inventory is untouched.
- Summary lines: `in-line walls: N ends joined`, `wall splits: N at X/T junctions`.
- Interior pieces still leave the envelope at classification, so interior
  shared-wall bookkeeping has no home in the model yet.

## Elements outside any storey (#585)

Elements are normally read from their storey's
`IfcRelContainedInSpatialStructure`. Walls, slabs, roofs, columns, beams,
curtain walls and duct/distribution elements contained in the IfcBuilding
or IfcSite instead, or not contained anywhere, are now placed by height
(idea from Pascal's `storey-semantics.ts`):

- A storey's band runs from its elevation less 0.1 m up to the next
  storey's elevation less 0.1 m; the top band is open.
- When exactly one storey fits, the element goes there with
  `storey_method="elevation"`, confidence at most 0.6 and a provenance
  note. Elements already in a storey keep `storey_method=""`.
- Below the lowest band, or two storeys at the fitting elevation, the
  element is not read and is listed as unassigned with its GlobalId and
  reason. There is no fallback to the lowest storey.
- Summary line: `storey fallback: N by elevation, M unassigned: <GlobalId (reason)>, ...`.
- Elements contained in an IfcSpace are out of scope here.

## Determinism (#586)

The same IFC file imports to byte-identical model JSON in every process.
Ties are broken by GlobalId (or another stable key), never by object id or
set/dict order. `tests/test_ifc_determinism.py` imports each IFC fixture in
separate interpreters with different `PYTHONHASHSEED` values and compares
the JSON. All fixtures passed with no code change when the test was added;
any new tie-break must keep it green.

## Fragmented walls and doubled openings (#578)

Defect-injection tests (`tests/test_ifc_fragment_parity.py`, cases modelled
on Pascal's `cleanup.test.ts`) compare the fixture with versions whose
south wall is exported as three collinear fragments, as fragments of
different height, or with a window doubled on itself.

- Fragments already conserve wall area, opening counts and opening
  attachment, so there is **no fragment merge**. Fragments of different
  height keep their own heights and areas.
- A doubled window did not: it counted twice. Openings in one host wall
  that share category and tag and agree on width, height, sill and position
  along the wall within 0.05 m are now copies; the one whose GlobalId sorts
  first is kept. Any of those values missing means never a copy. Summary
  line: `duplicate openings: N doubled copies dropped`.

## Lining and hidden walls (#577)

Exporters often write tiles, skirting, rainscreen panels and furring as their
own `IfcWall` on a real wall's face, or leave a short wall buried inside a
thicker one. Before wall ends are joined, `ifc_wall_linings.exclude_linings`
takes such walls out of the envelope, so they add no opaque area, take no part
in facade classification, U averaging or wall-loop detection, and cannot be
joined onto. A wall on the same level, parallel to a host, is a lining when:

- **embedded**: the host is thicker and the wall's body lies inside it;
- **face to face**: the wall is shorter than the host and lies against its face
  (or runs through its body) over at least 90% of its length;
- **cladding**: the wall is at most 35 mm thick, the host more than twice as
  thick, and at least half its length lies on such hosts' faces.

The `BimElement` stays in the inventory with `role="lining"` and a provenance
note naming the host and the test that matched. Never guessed: a wall with
unknown thickness is neither lining nor host, and a lining that hosts openings
stays in the envelope with a note. The import summary reports
`linings: N walls kept out of the envelope`. A lining's own material layers are
not added to its host's U-value yet. Tests and tolerances follow
`redundantWallIds` in the Pascal editor IFC converter (MIT, commit 67f8041).

## Finish floors on structural slabs (#584)

A slab no thicker than 0.06 m whose bottom sits within 2 cm of the top of a
thicker slab on the same level, with at least 95% of its plan on that slab,
is a finish floor (a Revit "Finish Floor", screed, tile). It keeps its
`BimElement` with `role="finish"`, never adds floor area or a floor surface,
and never takes part in the ground-slab U (so a screed typed `BASESLAB` with
its own U does not knock the slab back to generic). Each space whose floor it
covers by at least half records it in `Space.floor_finishes` as
`{"global_id", "thickness_m"}`. A thin slab with nothing under it (a
mezzanine deck) or one mostly off the slab stays an ordinary slab. Plans are
the convex hulls of the solids. The import summary reports
`finish slabs: N on structural floors`. Idea from Pascal's `room-first.ts`
(MIT, Copyright (c) 2026 Pascal Group Inc., commit 67f8041).

## Ceilings and plenums (#583)

`IfcCovering` with PredefinedType `CEILING` sets two fields per space:
`ceiling_height_m` (the covering's underside above the level elevation) and
`plenum_depth_m` (from the covering's top face to the underside of the lowest
flat slab or roof above it over that space). A covering serves the spaces
named by `IfcRelCoversSpaces`, otherwise the spaces on its storey whose floor
it covers by at least half. Both stay `None` when a space has no covering,
and `plenum_depth_m` stays `None` when nothing flat lies above. A sloped
covering, or coverings over one space more than 1 cm apart, leave the space
at `None` with a `ceiling` review item: heights are never averaged. Each
resolved ceiling adds an `ifc_import:tier0:ceiling` entry (conf 0.9) to the
space's history. The import summary reports
`ceilings: N spaces from M IfcCovering CEILING, K without`. Idea from
Pascal's ceiling handling (MIT, Copyright (c) 2026 Pascal Group Inc., commit
67f8041).

## Open-plan borders between spaces (#582)

An open floor split into several IfcSpaces has no wall between them, so the
envelope alone never says the spaces touch. The importer now records each
wall-less border as a `SpaceAdjacency` with `boundary="virtual"` in
`BuildingModel.space_adjacencies`.

- Two spaces on the same level share a border when their edges run parallel
  (sine ≤ 0.05), sit within 0.35 m of each other and overlap along their
  length. The border runs on the midline between the two edges.
- Any part of that midline inside an IFC wall or curtain-wall footprint is
  walled and dropped. A border that meets a crossing wall (an exterior wall at
  its end) stops at that wall's face. Pieces under 0.08 m are dropped.
- A virtual border adds no wall area, no envelope segment and no U-value.
- When the file models an `IfcVirtualElement` along the border (covering at
  least half of it), the adjacency names its GlobalId and carries provenance
  `ifc_import:tier0:virtual_element` at conf 0.9. A border found from the
  space polygons alone is `ifc_import:tier1:space_border` at conf 0.7.
- The import summary reports `space borders: N virtual (M from
  IfcVirtualElement), L m`.

Not covered yet: curtain-wall facades that close a space's open side, and
using virtual borders in the closet/shaft merge. Idea from Pascal's
room-first.ts (MIT, Copyright (c) 2026 Pascal Group Inc., commit 67f8041); no
code ported verbatim.

## Lining walls in series with their host (#597)

A lining wall kept out of the envelope (#577) still counts toward its host's U:

- Only face-to-face and cladding linings add resistance. Embedded and
  run-through walls sit inside the host's body and add nothing (a note on the
  host says so).
- A host whose U is stated (`Pset_WallCommon.ThermalTransmittance`, IFC-U)
  keeps it. The file's value is for the whole assembly and may already include
  the lining; a provenance note records that a lining is present.
- A host whose U came from its layers (IFC-UL / IFC-UM) gets
  `U = 1 / (Rsi + R_host + sum R_lining + Rse)` with one Rsi 0.13 and one
  Rse 0.04. The result is a new construction: `IFC-ULL<U>` when every
  conductivity is from the file (conf 0.8), `IFC-UML<U>` when any came from
  the materials lookup (conf 0.6). Provenance lists the host and lining
  GlobalIds and each R.
- A lining's R comes from its own layer set (file conductivities, then the
  lookup), else from one directly associated IfcMaterial over the wall's
  thickness.
- Coverage is the lining's share of the host's face area: run overlap times
  the lower of the two heights. The host's run reaches into the corner walls
  that cross it, so a strip between the host's end and the lining's end that
  lies inside one crossing wall's body counts as covered.
- A single lining covering part of the face gives the parallel-path,
  area-weighted `U = f * U_lined + (1 - f) * U_bare` (a full-length 1.2 m
  wainscot on a 3 m wall is f = 0.4). Provenance records f and both U's.
- A lining with no usable material or no height, one covering under 25% of
  the host's area, or several linings on one host when any is partial (their
  zones may overlap), leave the host U as it was and add a `lining_u` review
  item.
- A cladding run adds its resistance to every host it lies on.
- Summary: `lining U: N host walls with linings in series, M left for review`.

Documented gap: a ventilated rainscreen cavity between cladding and host that
is in neither layer set is not modelled (same as foil-faced cavities).

## Test builder and plan handedness (#587)

`tests/ifc_builder.py` writes tiny IFC4 files per test with IfcOpenShell:
one storey in metres, spaces as extruded footprints, walls centred on a
start->end axis (optional layer set), doors and windows (opening + fill,
voids/fills, OperationType), slabs and ceiling coverings. `mirror_x=True`
builds the mirror image of the same plan. `box_plan` is a one-room plan
with a door on the south wall and a window on the east wall.

`tests/test_ifc_handedness.py` checks that the canonical frame stays
`(X, -Y)`: walls and space polygons keep the IFC plan orientation, openings
keep their distance from the wall start, and a mirrored plan imports
mirrored, with equal areas, east and west facades swapped and every opening
on its mirrored facade.

**Bug found and fixed.** `_read_opening` composed the wall-to-opening
transform backwards, so an opening not placed relative to an unrotated wall
at the origin landed off its wall: wrong `s_center_m`, "outside wall extent"
flags, and on a mirrored plan the south door dropped off its space. Files
whose openings are placed relative to their wall (our exporter) were hit
on every wall not at 0 degrees. Idea from Pascal's `tests/ifc-builder.ts`
and `handedness.test.ts` (MIT, Copyright (c) 2026 Pascal Group Inc., commit
67f8041); no code ported.

## Matchline identity round trip (#588)

IFC files matchline exports carry a `Matchline_Identity` property set on every
space, opening and opening fill: `MatchlineId`, `SourceMethod`, `Confidence`,
and on spaces `MergedFrom` (comma-separated) and `PolyType`. The name avoids the
`Pset_` prefix, which buildingSMART reserves for its own sets.

On import, an element carrying a `MatchlineId` keeps that id instead of a
derived one (spaces) or its GlobalId (openings), and its provenance note says
so. Those elements were authored, not reconstructed, so import skips the
heuristics for them: no name-based closet/shaft classification (the written
`PolyType` is kept), no closet/shaft merging away, and no duplicate-opening
removal. `merged_from` comes back as written.

An id that is already taken in the file keeps the derived id or GlobalId and
adds a `matchline_identity` review item; it is never renamed or guessed. Files
without the set import exactly as before.

Idea from Pascal's "Pascal round trip" and `isPascalAuthored` (MIT, Copyright
(c) 2026 Pascal Group Inc., commit 67f8041).

## Export, import, export again (#609)

Walls in matchline's IFC export are centred on the footprint ring edge, so the
centreline import reads back from each wall body (#579) is the ring that was
exported. Before #609 the whole wall body sat on one side of the edge, the
re-imported ring shrank by half a wall thickness (60 to 56.8 m2 on a 10 x 6 m
box with 0.2 m walls), and the second export failed BEM volume conservation by
5.6%. The check was not loosened. Files exported before this fix still import,
with that smaller ring; re-export them to get the full footprint back.

## Shading plates on the wall face (#611)

`write_ifc4` centres walls on the ring edge (#609), while the BEM shade quad
(the gbXML Shade surface) sits `offset_m` off that line. The IFC adapter moves
each IfcShadingDevice out along its host wall's outward normal by
`max(0, t/2 - offset_m)`, so the plate's inner edge lands on the wall's
exterior face. It never moves a plate inward. gbXML is unchanged: its walls are
zero-thickness surfaces on the ring.

A drawn shade (offset 0) therefore comes back from its first IFC round trip
with `offset_m = t/2` and its quad half a wall further out, same width, depth
and height. After that, export and import leave it where it is.

## Roof planes from roof geometry (#614)

Every `IfcSlab` with `PredefinedType` ROOF, every slab an `IfcRoof` aggregates,
and every `IfcRoof` with its own body is meshed in world coordinates
(`ifc_roof_planes.py`). Upward-facing triangles that are coplanar and
edge-connected become one `RoofPlane`: its outer boundary on the plane, in the
canonical frame (x east, y down, z above the host's level elevation), with
tilt, azimuth and true sloped area from `roof_geometry.roof_plane`. Provenance
is `ifc_import:tier0:roof_plane` (0.9) with the host GlobalId; ids are
`RF-<GlobalId>-<n>`.

- A flat roof slab gives one tilt-0 plane with no azimuth.
- A thick pitched slab's upslope cut edge also faces up; a face perpendicular
  to a larger face and no wider than 0.6 m is treated as that edge and dropped.
- Openings cut through the slab do not shrink the plane: it keeps its gross
  outline, the way BEM hosts a skylight in its roof surface.
- An `IfcRoof` that aggregates slabs is not meshed itself, so nothing is
  counted twice.
- A roof element the kernel cannot mesh, or with no upward face, gives no
  plane and a `roof_plane` review item (conf 0.4). Nothing is fitted.
- Skylights take the tilt and azimuth of the plane under their plan centre
  (their host's plane first); a skylight over no plane stays None.

The revision summary reports `roof planes: N from M roof element(s)`.

## Site latitude (#615)

`IfcSite.RefLatitude` (degrees, minutes, seconds, millionths) is read into
`BuildingModel.site_latitude_deg` as decimal degrees. A missing or out-of-range
value leaves it None; no latitude is ever assumed.
