"""The host wall's GlobalId, carried on every imported opening (#1442).

Issue #1434 (split: #1442 here, #1443 for the envelope side) recorded that
an opening imported from IFC kept no structured link to the wall that
hosts it: ``SpaceOpening`` carried the facade and the along-wall interval,
but the host wall's GlobalId survived only as text inside the opening's
provenance note. The importer now copies the host element's GlobalId onto
the opening (``SpaceOpening.host_global_id``); an opening with no host
keeps the field ``None``.

The acceptance fixture is the BIMCraft sample house (``house.ifc``, corpus
PR #1438): its ground truth is known by construction -- every door and
window fills a void in a wall (9 ``IfcRelVoidsElement`` and 9
``IfcRelFillsElement``) -- so the host map below is the fixture's own
void-to-wall relationships, pinned here and cross-checked against the file
at test time, so a regenerated fixture cannot silently change the ground
truth the importer is pinned against.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from building_model import BuildingModel
from ifc.ifc_import import _attach_openings_to_spaces, _ensure_ifc, import_ifc

_ensure_ifc()  # bootstraps the vendored IfcOpenShell before this import
import ifcopenshell  # noqa: E402

from tests.test_ifc_import import _two_room_model  # noqa: E402

_CORPUS = Path(__file__).parent / "fixtures" / "bimcraft"
_HOUSE = _CORPUS / "house.ifc"

#: Ground truth by construction: the house fixture's void -> host wall
#: relationships (read from the file's IfcRelVoidsElement), pinned so the
#: structured link the importer writes is checked against the model, not
#: against the importer's own output.
_HOUSE_HOST_WALLS = {
    "0VGEN2zeH9NJu72V5MeE4B": "0N5LoDJEnBaewvD1uselgO",  # door, south wall
    "33kET5kBRTw$8B8D9VzOfc": "0N5LoDJEnBaewvD1uselgO",  # window, south wall
    "3XP3EWNVV6uu0KSwsr_GsQ": "0N5LoDJEnBaewvD1uselgO",  # window, south wall
    "1Q2dpRrRuGOWtLK6_$DUZj": "1j2yZTcZ13UfKE5Obr29st",  # door, interior wall
    "0E4pTtn8ZhHQvuRWrcqQ59": "1j2yZTcZ13UfKE5Obr29st",  # door, interior wall
    "1hTG66bDNQGFKbz7tPNyB8": "1ALIulx1j8s8zuodKVDD6F",  # door, interior wall
    "1uTttDycuvq1V4vfK84i9Q": "0ANUbkFn51lR7QwDAzNSWq",  # window, north wall
    "3xp7KDb1Hv37jJJt_ZGZPt": "0ANUbkFn51lR7QwDAzNSWq",  # window, north wall
    "3esUb5qVsZ7Wbyqa3zHmBI": "1V_53uTFbC0f5XMS61Skzx",  # window, east wall
}


@pytest.fixture(scope="module")
def house():
    """The imported BIMCraft sample house (imported once per module)."""
    return import_ifc(_HOUSE)


def _openings(model):
    return [op for sp in model.spaces.values() for op in sp.openings]


def test_pinned_host_map_is_the_fixture_own_ground_truth():
    """The pinned map IS the file's void -> host wall relationships."""
    f = ifcopenshell.open(str(_HOUSE))
    voids = {
        rel.RelatedOpeningElement.GlobalId: rel.RelatingBuildingElement.GlobalId
        for rel in f.by_type("IfcRelVoidsElement")
    }
    assert voids == _HOUSE_HOST_WALLS


def test_house_openings_carry_the_host_wall_global_id(house):
    """All 9 house openings carry the ground-truth host wall GlobalId (#1442)."""
    openings = _openings(house)
    assert len(openings) == 9
    assert {op.id for op in openings} == set(_HOUSE_HOST_WALLS)
    assert {op.id: op.host_global_id for op in openings} == _HOUSE_HOST_WALLS


def test_house_opening_categories_match_the_golden_record(house):
    """The 9 hosted openings are the golden record's 4 doors + 5 windows."""
    import json

    golden = json.loads((_CORPUS / "house.golden.json").read_text())
    counts = {"door": 0, "window": 0}
    for op in _openings(house):
        counts[op.category] += 1
    assert counts["door"] == golden["openings"]["doors"]
    assert counts["window"] == golden["openings"]["windows"]


def test_space_opening_host_is_the_bim_opening_host(house):
    """The structured link is the BimOpening's host, carried one step on."""
    hosts = {bo.id: bo.host_global_id for el in house.bim_elements for bo in el.openings}
    for op in _openings(house):
        assert op.host_global_id == hosts[op.id]


def test_opening_without_a_host_imports_with_none(monkeypatch):
    """An opening whose host is unknown keeps the field empty (None)."""
    import ifc.ifc_import as ifc_import

    monkeypatch.setattr(ifc_import, "_wall_direction_from_entity", lambda el: (0.0, 1.0))
    m = _two_room_model()
    assert m.bim_elements[0].openings[0].host_global_id == ""
    _attach_openings_to_spaces(m)
    [op] = _openings(m)
    assert op.host_global_id is None


def test_host_global_id_is_copied_from_the_bim_opening(monkeypatch):
    """A named host reaches the SpaceOpening unchanged."""
    import ifc.ifc_import as ifc_import

    monkeypatch.setattr(ifc_import, "_wall_direction_from_entity", lambda el: (0.0, 1.0))
    m = _two_room_model()
    m.bim_elements[0].openings[0].host_global_id = "wall-42"
    _attach_openings_to_spaces(m)
    [op] = _openings(m)
    assert op.host_global_id == "wall-42"


def test_host_global_id_survives_the_model_round_trip(house):
    """Serialize -> deserialize keeps the structured host link."""
    back = BuildingModel.from_json(house.to_json())
    assert {op.id: op.host_global_id for op in _openings(back)} == _HOUSE_HOST_WALLS


def test_payload_written_before_the_field_loads_with_none(house):
    """The field is additive: an older payload loads with the default None."""
    import json

    doc = json.loads(house.to_json())
    for sp in doc["model"]["spaces"].values():
        for op in sp["openings"]:
            op.pop("host_global_id", None)
    restored = BuildingModel.from_dict(doc)
    assert [op.host_global_id for op in _openings(restored)] == [None] * 9
