"""Envelope walls carry the openings hosted in their host wall (#1443).

Issue #1434 (split: #1442 for the opening side, #1443 for the envelope
side) left an imported opening without a structured link to the wall that
hosts it. #1442 carried the host element's GlobalId on the opening
(``SpaceOpening.host_global_id``); #1443 carries the same GlobalId on the
envelope wall (``EnvelopeWall.host_global_id``) and hangs the hosted
openings on it (``EnvelopeWall.openings``). The two meet on one structured
key -- no provenance text is parsed.

The acceptance fixture is the BIMCraft sample house (corpus PR #1438):
9 openings, every one of them hosted (9 ``IfcRelVoidsElement`` and 9
``IfcRelFillsElement`` in the file). Six of them sit in the four exterior
walls, which the importer keeps in the envelope; the other three are
interior doors, whose walls Tier 1 drops from the envelope, so they attach
to no envelope wall.

The ground truth here is read from the fixture itself (the file's
``IfcRelVoidsElement`` relationships and the wall names), so the importer
is pinned against the model and not against its own output.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from building_model import BuildingModel, EnvelopeWall
from ifc.ifc_import import (
    _attach_openings_to_envelope_walls,
    _ensure_ifc,
    import_ifc,
)

_ensure_ifc()  # bootstraps the vendored IfcOpenShell before this import
import ifcopenshell  # noqa: E402

_CORPUS = Path(__file__).parent / "fixtures" / "bimcraft"
_HOUSE = _CORPUS / "house.ifc"

#: The exterior wall type in the BIMCraft fixtures (the golden records name
#: it: 4 exterior walls, 3 interior ones).
_EXTERIOR_NAME = "Exterior - 300mm"


@pytest.fixture(scope="module")
def house():
    """The imported BIMCraft sample house (imported once per module)."""
    return import_ifc(_HOUSE)


@pytest.fixture(scope="module")
def ground_truth():
    """The fixture's own void -> host wall map, read from the file."""
    f = ifcopenshell.open(str(_HOUSE))
    voids = {
        rel.RelatedOpeningElement.GlobalId: rel.RelatingBuildingElement.GlobalId
        for rel in f.by_type("IfcRelVoidsElement")
    }
    wall_name = {w.GlobalId: (w.Name or "") for w in f.by_type("IfcWall")}
    return {
        "voids": voids,
        "exterior_hosts": {g for g, n in wall_name.items() if n == _EXTERIOR_NAME},
        "wall_name": wall_name,
    }


def _space_openings(model):
    return [op for sp in model.spaces.values() for op in sp.openings]


def test_the_fixture_hosts_all_nine_openings(ground_truth):
    """The house fixture's own ground truth: 9 openings, 9 hosts."""
    assert len(ground_truth["voids"]) == 9
    assert len(ground_truth["exterior_hosts"]) == 4


def test_envelope_walls_carry_their_host_element_global_id(house, ground_truth):
    """Every envelope wall names the element it was built from."""
    for w in house.envelope:
        assert w.host_global_id
        assert w.host_global_id in ground_truth["wall_name"]


def test_house_envelope_walls_report_their_hosted_openings(house, ground_truth):
    """Each envelope wall reports the openings hosted in its host wall.

    The wall's host GlobalId and the opening's ``host_global_id`` are the
    same key, so the report is checked against the file's void -> wall map.
    """
    voids = ground_truth["voids"]
    for w in house.envelope:
        expected = {oid for oid, host in voids.items() if host == w.host_global_id}
        assert {op.id for op in w.openings} == expected, w.id
        for op in w.openings:
            assert op.host_global_id == w.host_global_id
            assert voids[op.id] == w.host_global_id


def test_every_exterior_hosted_opening_is_reported_once_per_host_wall(house, ground_truth):
    """The 9 hosted openings: 6 on envelope walls, 3 on walls outside it."""
    voids = ground_truth["voids"]
    envelope_hosts = {w.host_global_id for w in house.envelope}
    on_envelope = {oid for oid, host in voids.items() if host in envelope_hosts}
    assert len(voids) == 9
    assert len(on_envelope) == 6
    reported = {op.id for w in house.envelope for op in w.openings}
    assert reported == on_envelope
    # the interior doors attach to no envelope wall
    interior = {oid for oid, host in voids.items() if host not in envelope_hosts}
    assert len(interior) == 3
    assert not (reported & interior)


def test_envelope_walls_without_hosted_openings_report_zero(house, ground_truth):
    """A wall that hosts no opening still reports an empty list."""
    voids = ground_truth["voids"]
    without = [w for w in house.envelope if not any(h == w.host_global_id for h in voids.values())]
    assert without, "the fixture has an exterior wall with no opening"
    for w in without:
        assert w.openings == []
        assert all(op.id not in voids for op in w.openings)


def test_segments_of_one_wall_report_the_same_hosted_openings(house):
    """One wall split into segments: every segment reports the wall's openings.

    The segments are pieces of one host element, not separate hosts, so the
    opening set is the wall's -- the same on each piece.
    """
    by_host: dict[str, list[set[str]]] = {}
    for w in house.envelope:
        by_host.setdefault(w.host_global_id, []).append({op.id for op in w.openings})
    shared = {h: sets for h, sets in by_host.items() if len(sets) > 1}
    assert shared, "the fixture has a wall split into several segments"
    for sets in shared.values():
        assert all(s == sets[0] for s in sets)


def test_the_envelope_opening_report_survives_the_model_round_trip(house):
    """Serialize -> deserialize keeps the openings on the envelope walls."""
    back = BuildingModel.from_json(house.to_json())
    assert [(w.id, sorted(op.id for op in w.openings)) for w in back.envelope] == [
        (w.id, sorted(op.id for op in w.openings)) for w in house.envelope
    ]
    assert any(w.openings for w in back.envelope)


def test_an_opening_without_a_host_attaches_to_no_envelope_wall():
    """An opening whose host is unknown hangs on no envelope wall."""
    wall = EnvelopeWall(id="L1-EW1", facade="south", host_global_id="wall-1")
    other = EnvelopeWall(id="L1-EW2", facade="north", host_global_id="wall-2")
    m = BuildingModel(envelope=[wall, other])
    from building_model import Space, SpaceOpening

    op = SpaceOpening(
        id="o1",
        tag="",
        category="window",
        width_m=1.0,
        height_m=1.0,
        host_global_id=None,
    )
    m.spaces["L1-1"] = Space(id="L1-1", level_id="L1", openings=[op])
    _attach_openings_to_envelope_walls(m)
    assert wall.openings == []
    assert other.openings == []


def test_the_aggregation_matches_on_the_structured_fields_only():
    """An opening reaches the wall that names it, and no other."""
    wall = EnvelopeWall(id="L1-EW1", facade="south", host_global_id="wall-1")
    other = EnvelopeWall(id="L1-EW2", facade="north", host_global_id="wall-2")
    m = BuildingModel(envelope=[wall, other])
    from building_model import Space, SpaceOpening

    hosted = SpaceOpening(
        id="o1", tag="", category="window", width_m=1.0, height_m=1.0, host_global_id="wall-2"
    )
    m.spaces["L1-1"] = Space(id="L1-1", level_id="L1", openings=[hosted])
    assert _attach_openings_to_envelope_walls(m) == 1
    assert wall.openings == []
    assert [op.id for op in other.openings] == ["o1"]


def test_an_envelope_wall_starts_with_no_openings():
    """The field is additive: a wall built without openings carries none."""
    assert EnvelopeWall(id="L1-EW1", facade="south").openings == []
