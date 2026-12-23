"""Regression test for #1436 — the no-sklearn triage fallback must warn, not crash.

``BuildingModel._triage_item`` catches any failure of the local triage
classifier (which needs scikit-learn) and warns instead of failing the run.
The warning used to interpolate ``item.sheet_id`` — an attribute
``ReviewItem`` does not have (the sheet lives on ``item.provenance.sheet_id``)
— so the fallback itself raised ``AttributeError`` and aborted an otherwise
working IFC import.
"""

from __future__ import annotations

import sys

import pytest

from building_model import BuildingModel, Provenance, ReviewItem


def _item() -> ReviewItem:
    """A review item whose provenance carries the sheet id."""
    return ReviewItem(
        id="RVW-001",
        kind="fixture_assignment",
        description="fixture F1 could not be placed in a space",
        confidence=0.42,
        provenance=Provenance(
            sheet_id="arch_A101",
            revision=1,
            method="test",
            confidence=0.42,
        ),
    )


@pytest.fixture()
def no_classifier(monkeypatch):
    """Make importing the triage classifier fail, as it does without sklearn.

    ``review_classifier.triage`` pulls in ``review_classifier.model``, which
    imports scikit-learn; without it the import raises and the caller has to
    fall back to a warning.
    """
    monkeypatch.setitem(sys.modules, "review_classifier.triage", None)
    return None


def test_triage_fallback_warns_instead_of_raising(no_classifier):
    """Classifier unavailable -> one warning, no exception, safe defaults kept."""
    item = _item()
    model = BuildingModel(name="t")

    with pytest.warns(UserWarning) as records:
        model._triage_item(item)

    messages = [str(r.message) for r in records]
    assert any("Triage classifier unavailable" in m for m in messages)
    # The warning must name the item by an attribute ReviewItem really has.
    assert any("RVW-001" in m for m in messages)

    # Safe defaults survive the fallback: the item still asks for a human.
    assert item.needs_human == 1.0
    assert item.urgency == 1
    assert item.auto_resolved is False
    assert item.resolution == ""


def test_triage_fallback_does_not_touch_sheet_id_attribute(no_classifier):
    """The warning path must not assume ``ReviewItem.sheet_id`` exists."""
    item = _item()
    assert not hasattr(item, "sheet_id")

    model = BuildingModel(name="t")
    with pytest.warns(UserWarning):
        model._triage_item(item)


def test_flag_for_review_survives_missing_classifier(no_classifier):
    """Queueing a low-confidence item still works without sklearn."""
    model = BuildingModel(name="t", auto_triage=True)
    prov = Provenance(sheet_id="arch_A101", revision=1, method="test", confidence=0.42)

    with pytest.warns(UserWarning):
        item = model.flag_for_review(
            kind="fixture_assignment",
            description="fixture F1 could not be placed in a space",
            confidence=0.42,
            provenance=prov,
        )

    assert item is not None
    assert model.review_queue == [item]
    assert item.needs_human == 1.0
    assert item.urgency == 1
