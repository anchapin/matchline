"""Fault-injection self-test harness for the validator (issue #1445, Phase 0).

The validator lives in the ``validate/`` package (``validate.run_checks``),
not in a root-level ``validate.py`` -- that file was split into a package by
d48781c (#259). This harness therefore drives ``validate.run_checks`` on a
known-good extraction, injects one fault class at a time, and records whether
the validator penalizes the fault.

Fixtures (both known-good extractions that live in this repo):

* ``linked_extraction`` -- the multi-discipline synthetic drawing set
  (``synth.multidiscipline.generate_building`` + ``link.build_model``): an
  architectural plan, a lighting plan, a mechanical plan, two south
  elevations and two schedule tables. The validator accepts it unchanged
  (0 errors, 0 warnings).
* ``clean_model`` -- the hand-built known-good model of
  ``tests/model_factory.py`` (plan + elevation + lighting sheets).

Fault classes (the issue's five kinds, mapped onto the model):

1. ``move_entity_between_categories`` -- an extracted entity is re-filed
   under another category (a window opening becomes a door opening).
2. ``delete_texts`` -- a textual fact is deleted (room name, room number,
   opening tag, schedule description / note / lamp type).
3. ``change_one_digit_in_values`` -- one digit of a numeric fact is changed
   (opening width / height, schedule width / height / watts, fixture watts,
   space area, envelope wall length / area).
4. ``swap_two_categories`` -- two whole schedule categories exchange their
   labels: every row filed under category A is now filed under B and every
   row under B under A.
5. ``whole_page_shift`` -- the HARMLESS transform: every page coordinate
   moves by the same offset. Nothing about the drawing changed, so the
   validator must stay silent (false-alarm rate).

Every mutation runs against a fresh deep copy of the fixture, so faults
never leak into the baseline. The random seed is fixed (``SEED``), so the
harness is reproducible.

Shared-value recall (``test_shared_value_recall_*``) measures whether a
value that is stated in more than one representation of the same drawing
(plan / elevation / schedule) survives into the output model unchanged and
uncontradicted. See ``docs/validate-fault-injection-phase0.md``.
"""

from __future__ import annotations

import copy
import random
from dataclasses import dataclass

import pytest

from link import build_model
from synth.multidiscipline import generate_building
from tests.model_factory import make_clean_model
from validate import run_checks

SEED = 1445
TRIALS = 8
SHARE = 0.5

CONTENT_KINDS = (
    "move_entity_between_categories",
    "delete_texts",
    "change_one_digit_in_values",
    "swap_two_categories",
)
HARMLESS_KIND = "whole_page_shift"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def linked_extraction():
    """The linked multi-discipline extraction (plan/lighting/mech/elev + schedules)."""
    bldg = generate_building(101, open_office_span=False)
    model, _report = build_model(
        bldg, elevation_key="elev_grid", building_name=bldg["building_id"]
    )
    return bldg, model


@pytest.fixture(scope="module")
def clean_model():
    """The hand-built known-good model from tests/model_factory.py."""
    return make_clean_model()


def _severities(report):
    return {r.check_id: r.severity for r in report.results}


def _newly_firing(baseline: dict, report) -> dict:
    """Checks whose severity got worse than in the baseline."""
    out = {}
    for r in report.results:
        was = baseline.get(r.check_id, "skip")
        if r.severity in ("error", "warn") and was not in ("error", "warn"):
            out[r.check_id] = r.severity
    return out


def _detect(baseline: dict, model) -> tuple[bool, dict]:
    """Run the validator on ``model``; did it penalize anything new?"""
    report = run_checks(model)
    fired = _newly_firing(baseline, report)
    return bool(fired), fired


# ---------------------------------------------------------------------------
# The fault catalogue
# ---------------------------------------------------------------------------


class Fault:
    """One injected fault: a label, the ids it touches, and the mutation."""

    def __init__(self, kind: str, label: str, ids: list, mutate, family: str = ""):
        self.kind = kind
        self.label = label
        self.ids = list(ids)
        self.mutate = mutate
        self.family = family


def _openings(model):
    for sid, sp in model.spaces.items():
        for o in sp.openings:
            yield sid, o


def _fixtures(model):
    for sid, sp in model.spaces.items():
        for f in sp.lighting.fixtures:
            yield sid, f


# --- fault 1: move an entity between categories -----------------------------


def _move_between_category_faults(model):
    """Re-file an extracted entity under another category.

    Two carriers exist in the model: an opening's ``category``
    (window / door / skylight) and a schedule row's ``category``
    (window / door / lighting). Both are extraction decisions, so both are
    faulted.
    """
    faults = []
    for _sid, o in _openings(model):
        if o.category != "window":
            continue
        faults.append(
            Fault(
                "move_entity_between_categories",
                f"opening {o.id}: window -> door",
                [o.id],
                lambda m, oid=o.id: _set_opening(m, oid, "category", "door"),
                family="opening",
            )
        )
    for tag, row in model.schedules.items():
        cat = row.get("category", "")
        if cat not in ("window", "door", "lighting"):
            continue
        new = "door" if cat != "door" else "window"
        faults.append(
            Fault(
                "move_entity_between_categories",
                f"schedule {tag}: {cat} -> {new}",
                [tag],
                lambda m, t=tag, c=new: m.schedules[t].__setitem__("category", c),
                family="schedule",
            )
        )
    return faults


# --- fault 2: delete texts --------------------------------------------------


def _delete_text_faults(model):
    """Delete one textual fact of the extraction."""
    faults = []
    for sid, sp in model.spaces.items():
        if sp.name:
            faults.append(
                Fault(
                    "delete_texts",
                    f"space {sid}: name deleted",
                    [sid],
                    lambda m, s=sid: setattr(m.spaces[s], "name", ""),
                    family="space_name",
                )
            )
        if sp.number:
            faults.append(
                Fault(
                    "delete_texts",
                    f"space {sid}: room number deleted",
                    [sid],
                    lambda m, s=sid: setattr(m.spaces[s], "number", ""),
                    family="room_number",
                )
            )
    for _sid, o in _openings(model):
        if o.tag:
            faults.append(
                Fault(
                    "delete_texts",
                    f"opening {o.id}: tag deleted",
                    [o.id],
                    lambda m, oid=o.id: _set_opening(m, oid, "tag", ""),
                    family="opening_tag",
                )
            )
    for tag, row in model.schedules.items():
        for field in ("description", "lamp_type", "note"):
            if row.get(field):
                faults.append(
                    Fault(
                        "delete_texts",
                        f"schedule {tag}: {field} deleted",
                        [tag],
                        lambda m, t=tag, fld=field: m.schedules[t].__setitem__(fld, ""),
                        family=f"schedule_{field}",
                    )
                )
    return faults


# --- fault 3: change one digit in a value -----------------------------------


def _digit_faults(model, rng):
    """Change exactly one digit of one numeric fact."""
    faults = []

    def one_digit(value):
        text = f"{value:.6f}".rstrip("0")
        if text.endswith("."):
            text += "0"
        digits = [i for i, ch in enumerate(text) if ch.isdigit()]
        if not digits:
            return value
        pos = rng.choice(digits)
        old = text[pos]
        new = str((int(old) + rng.randint(1, 8)) % 10)
        if new == old:
            new = str((int(old) + 1) % 10)
        out = float(text[:pos] + new + text[pos + 1 :])
        return out if out > 0 else abs(out)

    for _sid, o in _openings(model):
        for field in ("width_m", "height_m", "area_m2"):
            val = getattr(o, field)
            if val is None:
                continue
            faults.append(
                Fault(
                    "change_one_digit_in_values",
                    f"opening {o.id}: {field} digit changed",
                    [o.id],
                    lambda m, oid=o.id, fld=field, v=val, f=one_digit: _set_opening(
                        m, oid, fld, f(v)
                    ),
                    family="opening",
                )
            )
    for tag, row in model.schedules.items():
        for field in ("width_m", "height_m", "watts"):
            val = row.get(field)
            if val is None:
                continue
            faults.append(
                Fault(
                    "change_one_digit_in_values",
                    f"schedule {tag}: {field} digit changed",
                    [tag],
                    lambda m, t=tag, fld=field, v=val, f=one_digit: m.schedules[t].__setitem__(
                        fld, f(v)
                    ),
                    family="schedule",
                )
            )
    for _sid, fx in _fixtures(model):
        if fx.watts is None:
            continue
        faults.append(
            Fault(
                "change_one_digit_in_values",
                f"fixture {fx.id}: watts digit changed",
                [fx.id],
                lambda m, fid=fx.id, v=fx.watts, f=one_digit: _set_fixture_watts(m, fid, f(v)),
                family="fixture",
            )
        )
    for sid, sp in model.spaces.items():
        if sp.area_m2 is None:
            continue
        faults.append(
            Fault(
                "change_one_digit_in_values",
                f"space {sid}: area_m2 digit changed",
                [sid],
                lambda m, s=sid, v=sp.area_m2, f=one_digit: setattr(m.spaces[s], "area_m2", f(v)),
                family="space",
            )
        )
    for w in model.envelope:
        for field in ("length_m", "area_m2"):
            val = getattr(w, field)
            if val is None:
                continue
            faults.append(
                Fault(
                    "change_one_digit_in_values",
                    f"envelope {w.id}: {field} digit changed",
                    [w.id],
                    lambda m, wid=w.id, fld=field, v=val, f=one_digit: _set_wall(
                        m, wid, fld, f(v)
                    ),
                    family="envelope",
                )
            )
    return faults


# --- fault 4: swap two categories -------------------------------------------


def _swap_category_faults(model):
    """Exchange the category labels of two whole schedule categories."""
    groups: dict = {}
    for tag, row in model.schedules.items():
        groups.setdefault(row.get("category", ""), []).append(tag)
    labels = sorted(c for c, tags in groups.items() if c and tags)
    faults = []
    for i, a in enumerate(labels):
        for b in labels[i + 1 :]:
            faults.append(
                Fault(
                    "swap_two_categories",
                    f"schedule categories {a} <-> {b}",
                    groups[a] + groups[b],
                    _swap_groups(groups[a], groups[b]),
                    family=f"{a}<->{b}",
                )
            )
    return faults


def _swap_groups(tags_a, tags_b):
    def mutate(model):
        for ta in tags_a:
            for tb in tags_b:
                if ta in model.schedules and tb in model.schedules:
                    ca = model.schedules[ta]["category"]
                    cb = model.schedules[tb]["category"]
                    model.schedules[ta]["category"] = cb
                    model.schedules[tb]["category"] = ca

    return mutate


# --- fault 5: the harmless whole-page shift ---------------------------------


def _page_shift_faults(model, rng):
    """Translate every page coordinate by the same offset (harmless)."""
    dx = rng.uniform(3.0, 40.0)
    dy = rng.uniform(-30.0, 30.0)
    return [
        Fault(
            HARMLESS_KIND,
            f"page shift dx={dx:.2f} dy={dy:.2f}",
            [],
            lambda m, dx=dx, dy=dy: _shift_page(m, dx, dy),
            family="page_shift",
        )
    ]


def _set_opening(model, opening_id, field, value):
    for _sid, o in _openings(model):
        if o.id == opening_id:
            setattr(o, field, value)
            return


def _set_fixture_watts(model, fixture_id, value):
    for _sid, f in _fixtures(model):
        if f.id == fixture_id:
            f.watts = value


def _set_wall(model, wall_id, field, value):
    for w in model.envelope:
        if w.id == wall_id:
            setattr(w, field, value)
            return


def _shift_page(model, dx: float, dy: float):
    """Translate every page coordinate of the extraction by (dx, dy).

    A page shift moves the drawing as a whole: spaces, envelope walls,
    daylight zone polygons, fixtures and components all move by the same
    offset. Nothing about the building changes.
    """
    for sp in model.spaces.values():
        sp.polygon_m = [[x + dx, y + dy] for x, y in sp.polygon_m]
        for group in (sp.daylight.primary, sp.daylight.secondary, sp.daylight.toplit):
            for z in group:
                z.polygon_m = [[x + dx, y + dy] for x, y in z.polygon_m]
    for w in model.envelope:
        w.from_m = [w.from_m[0] + dx, w.from_m[1] + dy]
        w.to_m = [w.to_m[0] + dx, w.to_m[1] + dy]
    for _sid, f in _fixtures(model):
        f.x_m = f.x_m + dx
        f.y_m = f.y_m + dy
    for z in model.zones.values():
        for comp in list(z.diffusers) + list(z.sensors):
            comp.x_m = comp.x_m + dx
            comp.y_m = comp.y_m + dy
        if z.terminal_unit is not None:
            z.terminal_unit.x_m = z.terminal_unit.x_m + dx
            z.terminal_unit.y_m = z.terminal_unit.y_m + dy
    for sp in model.spaces.values():
        for comp in list(sp.hvac.diffusers) + list(sp.hvac.sensors) + list(sp.hvac.terminal_units):
            comp.x_m = comp.x_m + dx
            comp.y_m = comp.y_m + dy


# ---------------------------------------------------------------------------
# The catalogue
# ---------------------------------------------------------------------------


def build_faults(kind: str, model, seed: int = SEED) -> list:
    """The fault catalogue for one kind, on one fixture."""
    rng = random.Random(seed)
    if kind == "move_entity_between_categories":
        return _move_between_category_faults(model)
    if kind == "delete_texts":
        return _delete_text_faults(model)
    if kind == "change_one_digit_in_values":
        return _digit_faults(model, rng)
    if kind == "swap_two_categories":
        return _swap_category_faults(model)
    if kind == HARMLESS_KIND:
        return _page_shift_faults(model, rng)
    raise ValueError(f"unknown fault kind {kind!r}")


# ---------------------------------------------------------------------------
# Experiment 1: per-fault catch rate (one fault at a time, isolated)
# ---------------------------------------------------------------------------


def catch_rates(model, kinds=CONTENT_KINDS):
    """{kind: (detected, total, {check_id: severity})} with each fault isolated."""
    baseline = _severities(run_checks(model))
    out = {}
    for kind in kinds:
        faults = build_faults(kind, model)
        detected = 0
        fired: dict = {}
        for fault in faults:
            probe = copy.deepcopy(model)
            fault.mutate(probe)
            hit, checks = _detect(baseline, probe)
            if hit:
                detected += 1
                for cid, sev in checks.items():
                    fired[cid] = sev
        out[kind] = (detected, len(faults), fired)
    return out


def catch_rates_by_family(model, kinds=CONTENT_KINDS):
    """{kind: {family: (detected, total)}} -- the per-carrier breakdown."""
    baseline = _severities(run_checks(model))
    out: dict = {}
    for kind in kinds:
        families: dict = {}
        for fault in build_faults(kind, model):
            probe = copy.deepcopy(model)
            fault.mutate(probe)
            hit, _checks = _detect(baseline, probe)
            det, tot = families.get(fault.family, (0, 0))
            families[fault.family] = (det + (1 if hit else 0), tot + 1)
        out[kind] = families
    return out


# ---------------------------------------------------------------------------
# Experiment 2: share-batch detection (a share of the facts is faulted at once)
# ---------------------------------------------------------------------------


def share_batches(model, kind: str, trials: int = TRIALS, share: float = SHARE):
    """(detected_trials, trials, {check_id: severity}) for a share-sized batch."""
    baseline = _severities(run_checks(model))
    faults = build_faults(kind, model)
    detected = 0
    fired: dict = {}
    for t in range(trials):
        rng = random.Random(SEED + t)
        n = max(1, int(round(len(faults) * share)))
        picked = rng.sample(faults, n) if n < len(faults) else list(faults)
        probe = copy.deepcopy(model)
        for fault in picked:
            fault.mutate(probe)
        hit, checks = _detect(baseline, probe)
        if hit:
            detected += 1
            for cid, sev in checks.items():
                fired[cid] = sev
    return detected, trials, fired


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fixture_name", ["linked_extraction", "clean_model"])
def test_known_good_fixtures_are_accepted(fixture_name, request):
    """Both fixtures start green -- the baseline every fault is compared to."""
    if fixture_name == "linked_extraction":
        _bldg, model = request.getfixturevalue("linked_extraction")
    else:
        model = request.getfixturevalue("clean_model")
    report = run_checks(model)
    assert report.ok, [f"{e.check_id}: {e.message}" for e in report.errors]
    assert not report.warnings, [f"{w.check_id}: {w.message}" for w in report.warnings]


@pytest.mark.parametrize("fixture_name", ["linked_extraction", "clean_model"])
def test_fault_catch_rates(fixture_name, request):
    """Per-fault-kind catch rate: share of injected faults the validator penalizes."""
    if fixture_name == "linked_extraction":
        _bldg, model = request.getfixturevalue("linked_extraction")
    else:
        model = request.getfixturevalue("clean_model")
    rates = catch_rates(model)
    print(f"\nCATCH RATES ({fixture_name}):")
    for kind, (detected, total, fired) in rates.items():
        rate = (detected / total) if total else 0.0
        print(f"  {kind}: {detected}/{total} = {rate:.0%}  checks={sorted(fired)}")
    assert set(rates) == set(CONTENT_KINDS)
    for kind, (detected, total, _fired) in rates.items():
        assert total > 0, f"no faults built for {kind}"
        assert 0 <= detected <= total


@pytest.mark.parametrize("fixture_name", ["linked_extraction", "clean_model"])
def test_harmless_whole_page_shift_is_not_penalised(fixture_name, request):
    """The whole-page shift changes no meaning: the validator must stay silent."""
    if fixture_name == "linked_extraction":
        _bldg, model = request.getfixturevalue("linked_extraction")
    else:
        model = request.getfixturevalue("clean_model")
    baseline = _severities(run_checks(model))
    faults = build_faults(HARMLESS_KIND, model)
    assert len(faults) == 1
    false_alarms = 0
    for fault in faults:
        probe = copy.deepcopy(model)
        fault.mutate(probe)
        hit, checks = _detect(baseline, probe)
        if hit:
            false_alarms += 1
            print(f"  FALSE ALARM on whole-page shift: {checks}")
    print(f"\nfalse-alarm rate (whole-page shift, {fixture_name}): {false_alarms}/{len(faults)}")
    assert false_alarms == 0, "a whole-page shift must not be penalised"


def test_share_batch_detection(linked_extraction):
    """A share-sized batch of each fault class: detection rate + which check fires."""
    _bldg, model = linked_extraction
    for kind in CONTENT_KINDS:
        detected, trials, fired = share_batches(model, kind)
        print(f"  share-batch {kind}: {detected}/{trials} detected, checks={sorted(fired)}")
        assert 0 <= detected <= trials


# ---------------------------------------------------------------------------
# Shared-value recall
# ---------------------------------------------------------------------------


@dataclass
class SharedValue:
    """A source value stated by more than one representation of one entity.

    ``reps`` maps the representation name ("schedule", "plan", "elev_grid",
    ...) to the value that representation states. ``channel`` names the place
    in the OUTPUT where the value has to reappear for the output to have
    recalled it: "schedule" (the model's schedule map, under the same tag)
    or "geometry" (the model's own opening / space geometry).
    """

    reps: dict
    channel: str


def _elev_window_geometry(sheet_data):
    """Per-window (tag, width_m, height_m, facade_start_m) of one elevation sheet."""
    px_per_m = sheet_data["px_per_m"]
    wall_u0 = sheet_data["wall_u0_px"]
    out = []
    for w in sheet_data["windows"]:
        out.append(
            {
                "id": w["id"],
                "tag": w["tag"],
                "width_m": (w["u1_px"] - w["u0_px"]) / px_per_m,
                "height_m": (w["v_sill_px"] - w["v_head_px"]) / px_per_m,
                "facade_start_m": (w["u0_px"] - wall_u0) / px_per_m,
            }
        )
    return out


def _shared_values(bldg):
    """The source values stated in more than one representation of the drawing.

    A shared value is a (entity, attribute) pair whose value is stated by at
    least two representations of the same entity: the plan sheet, an
    elevation sheet, or a schedule table. For the synthetic multi-discipline
    set the window entities carry:

    * the window SCHEDULE  -- tag, width_m, height_m;
    * the PLAN             -- tag and the facade interval the window sits in;
    * the ELEVATION sheet  -- tag, width_m, height_m and facade interval.

    The plan and the two elevations are matched window by window, in the
    order they run along the facade. Room entities carry the room number on
    every plan sheet (arch / lighting / mechanical draw the same rooms).

    Each shared value is tagged with the CHANNEL the output has to repeat it
    in: a value the schedule table states must reappear in the model's
    schedule map under the same tag, a value the drawing states must
    reappear on the model's own geometry (the opening, the space).
    """
    shared: dict = {}
    sched_by_tag: dict = {}
    for row in bldg["window_schedule"]:
        sched_by_tag.setdefault(row["tag"], []).append(row)

    plan_windows = sorted(bldg["south_windows"], key=lambda w: w["s0_m"])
    elevs = []
    for key in ("elev_grid", "elev_nogrid"):
        if key in bldg["sheets"]:
            geom = _elev_window_geometry(bldg["sheets"][key]["data"])
            geom.sort(key=lambda g: g["facade_start_m"])
            elevs.append((key, geom))

    n = len(plan_windows)
    for i in range(min(n, *(len(g) for _k, g in elevs) if elevs else (n,))):
        plan_w = plan_windows[i]
        key = f"window:{i}:{plan_w['tag']}"
        for field in ("width_m", "height_m"):
            reps = {}
            rows = sched_by_tag.get(plan_w["tag"]) or []
            if rows:
                reps["schedule"] = rows[0][field]
            for ek, geom in elevs:
                reps[ek] = geom[i][field]
            if len(reps) >= 2:
                shared[f"{key}:{field}"] = SharedValue(
                    reps=reps,
                    channel="schedule" if "schedule" in reps else "geometry",
                )
        reps = {"plan": plan_w["s0_m"]}
        for ek, geom in elevs:
            reps[ek] = geom[i]["facade_start_m"]
        if len(reps) >= 2:
            shared[f"{key}:facade_start_m"] = SharedValue(reps=reps, channel="geometry")

    room_numbers = sorted({r["number"] for r in bldg["rooms"]})
    shared["room:number"] = SharedValue(
        reps={"arch_plan": room_numbers, "lighting_plan": room_numbers}, channel="geometry"
    )
    return shared


def _model_window_values(model, index: int, tag: str):
    """The model's own values for the index-th window of ``tag`` (facade order)."""
    outs = []
    for _sid, o in _openings(model):
        if o.tag != tag:
            continue
        iv = o.host_interval_m or []
        start = min(iv) if iv else None
        outs.append((start, o.width_m, o.height_m))
    outs.sort(key=lambda t: (t[0] is None, t[0]))
    if index >= len(outs):
        return None
    start, w, h = outs[index]
    return {"facade_start_m": start, "width_m": w, "height_m": h}


def _model_carries(model, key: str, shared: "SharedValue"):
    """Does the output model repeat the shared value in its own channel?

    ``schedule`` channel -- the model's schedule map must carry the same
    value under the same tag (a schedule-stated dimension that the model
    dropped or contradicted is not recalled).
    ``geometry`` channel -- the model's own geometry (the opening, the
    space) must carry the same value.

    Returns ``(carried_in_channel, carried_anywhere, value)``. The second
    flag is the lenient reading: the value survives somewhere in the output
    even if not in the channel that stated it.
    """
    reps = shared.reps
    if key.startswith("window:"):
        rest = key[len("window:") :]
        idx_s, _, rest = rest.partition(":")
        tag, _, attr = rest.rpartition(":")
        idx = int(idx_s)
        row = model.schedules.get(tag) or {}
        in_schedule = row.get(attr)
        vals = _model_window_values(model, idx, tag)
        in_geometry = vals.get(attr) if vals else None
        if shared.channel == "schedule":
            carried = in_schedule is not None
        else:
            carried = in_geometry is not None
        anywhere = in_schedule is not None or in_geometry is not None
        return carried, anywhere, (in_schedule if shared.channel == "schedule" else in_geometry)
    if key == "room:number":
        got = sorted(str(sp.number) for sp in model.spaces.values() if str(sp.number))
        want = sorted(str(v) for v in reps["arch_plan"])
        return got == want, got == want, got
    return False, False, None


def test_shared_value_recall_is_defined_and_measured(linked_extraction):
    """Shared-value recall on the only multi-representation fixture in the repo.

    Two readings are reported:

    * STRICT recall -- the value reappears in the channel that stated it
      (a schedule-stated dimension in the model's schedule map, a drawn
      value on the model's geometry). This is the number the issue asks for.
    * LENIENT recall -- the value survives anywhere in the output.

    The gap between the two is the interesting part: a value can survive in
    the geometry while the schedule channel that stated it lost it.
    """
    bldg, model = linked_extraction
    shared = _shared_values(bldg)
    assert shared, "no shared values found in the fixture -- recall undefined"

    strict = 0
    lenient = 0
    disagreements = []
    missed = []
    for key, sv in sorted(shared.items()):
        values = list(sv.reps.values())
        if all(isinstance(v, (int, float)) for v in values):
            spread = max(values) - min(values)
        else:
            spread = 0.0
        if spread > 1e-6:
            disagreements.append((key, sv.reps))
            continue
        carried, anywhere, got = _model_carries(model, key, sv)
        if carried:
            strict += 1
        else:
            missed.append((key, sv.channel, sv.reps, got))
        if anywhere:
            lenient += 1
    n = len(shared)
    strict_recall = strict / n
    lenient_recall = lenient / n
    print(f"\nshared values: {n}")
    print(f"  strict (channel-matched) recall: {strict}/{n} = {strict_recall:.1%}")
    print(f"  lenient (anywhere) recall:      {lenient}/{n} = {lenient_recall:.1%}")
    print(f"  cross-representation disagreements: {len(disagreements)}")
    for key, reps in disagreements:
        print(f"  DISAGREE {key}: {reps}")
    for key, channel, reps, got in missed:
        print(f"  MISSED {key} (channel={channel}): source={reps} model={got}")

    # Locked Phase-0 measurement. The source states every shared value
    # consistently (no cross-sheet disagreement), but the model's schedule
    # map is keyed by RAW tag, so the window schedule row for tag "A" is
    # shadowed by the lighting schedule row of the same tag: the
    # schedule-stated window dimensions are not in the output's schedule
    # channel. The values themselves survive on the opening geometry, which
    # is why the lenient reading is higher.
    assert not disagreements, f"cross-representation disagreement: {disagreements}"
    assert strict_recall == 3 / 7, f"strict shared-value recall moved: {missed}"
    assert lenient_recall == 1.0, f"lenient shared-value recall regressed: {missed}"
