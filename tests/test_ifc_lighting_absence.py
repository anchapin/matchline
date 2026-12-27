"""No lighting data in an IFC is not a per-space parse failure (#1435).

An architectural IFC export usually carries no Pset_SpaceLighting at all.
Importing such a file must not raise a "Could not parse lighting power"
review item for every space; only a space that *has* the pset but whose
LightingPower is missing or unparseable is a real parse failure.
"""

from __future__ import annotations

from building_model import BuildingModel, Provenance
from ifc.ifc_import import _read_lighting


class _FakeNominalValue:
    def __init__(self, wrapped_value):
        self.wrappedValue = wrapped_value


class _FakeProp:
    def __init__(self, name, wrapped_value=None, ifc_class="IfcPropertySingleValue"):
        self.Name = name
        self._ifc_class = ifc_class
        self.NominalValue = _FakeNominalValue(wrapped_value)

    def is_a(self, name):
        return name == self._ifc_class


class _FakePset:
    def __init__(self, name, properties=()):
        self.Name = name
        self.HasProperties = list(properties)

    def is_a(self, name):
        return name == "IfcPropertySet"


class _FakeRel:
    def __init__(self, pset):
        self.RelatingPropertyDefinition = pset

    def is_a(self, name):
        return name == "IfcRelDefinesByProperties"


class _FakeSpace:
    def __init__(self, name="ROOM 1", psets=()):
        self.Name = name
        self.id = 1
        self.IsDefinedBy = [_FakeRel(p) for p in psets]


def _model():
    return BuildingModel(auto_triage=False)


def _prov():
    return Provenance(sheet_id="sheet_007", revision=0, method="lighting_import", confidence=0.3)


def test_space_without_lighting_pset_is_not_flagged():
    """No Pset_SpaceLighting at all: no lighting data, so no review item."""
    model = _model()
    space = _FakeSpace(psets=[])

    assert _read_lighting(space, model, _prov()) is None
    assert model.review_queue == [], "absence of lighting data must not be a review item"


def test_space_with_unrelated_pset_is_not_flagged():
    """A space with other property sets but no lighting pset: still no review item."""
    model = _model()
    space = _FakeSpace(psets=[_FakePset("Pset_SpaceCommon", [_FakeProp("IsExternal", True)])])

    assert _read_lighting(space, model, _prov()) is None
    assert model.review_queue == []


def test_lighting_pset_without_lighting_power_is_flagged():
    """The pset is there but LightingPower is missing: a real parse failure."""
    model = _model()
    space = _FakeSpace(psets=[_FakePset("Pset_SpaceLighting", [_FakeProp("Other", 1.0)])])

    assert _read_lighting(space, model, _prov()) is None
    assert len(model.review_queue) == 1
    item = model.review_queue[0]
    assert item.kind == "fixture_schedule"
    assert item.confidence == 0.3
    assert item.description == "Could not parse lighting power for space ROOM 1"


def test_lighting_pset_with_unparseable_power_is_flagged():
    """LightingPower present but not a number: still a real parse failure."""
    model = _model()
    space = _FakeSpace(psets=[_FakePset("Pset_SpaceLighting", [_FakeProp("LightingPower", "abc")])])

    assert _read_lighting(space, model, _prov()) is None
    assert len(model.review_queue) == 1
    item = model.review_queue[0]
    assert item.kind == "fixture_schedule"
    assert item.confidence == 0.3
    assert item.description == "Could not parse lighting power for space ROOM 1"


def test_parseable_lighting_power_is_returned_without_flag():
    """Unchanged happy path: the value comes back and nothing is flagged."""
    model = _model()
    space = _FakeSpace(psets=[_FakePset("Pset_SpaceLighting", [_FakeProp("LightingPower", 120.0)])])

    lighting = _read_lighting(space, model, _prov())
    assert lighting is not None
    assert lighting.total_w == 120.0
    assert model.review_queue == []
