from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError

from gloptem.core.models import Acquisition, GloptemRecord, Match, Note, Solution
from gloptem.core.store import Store

EXAMPLE = Path(__file__).parents[1] / "examples/session/records.jsonl"
U2 = (
    Path(__file__).parents[1] / "examples/u2/records.jsonl"
)  # placement cases for the map; its matches disagree


def load(path):
    return [GloptemRecord.model_validate_json(line).root for line in path.read_text().splitlines()]


@pytest.fixture
def records():
    return load(EXAMPLE)


def h(affine):
    return np.vstack([affine, [0, 0, 1]])


@pytest.mark.parametrize("path", [EXAMPLE, U2], ids=["example", "u2"])
def test_image_centre_is_the_stated_position(path):
    records = load(path)
    shapes = {r.id: r.shape for r in records if isinstance(r, Acquisition)}
    checked = 0
    for solution in (r for r in records if isinstance(r, Solution)):
        for p in solution.placements:
            if p.pixel_to_specimen is None:
                continue
            columns, rows = shapes[p.acquisition_id]
            centre = np.array(p.pixel_to_specimen) @ [columns / 2, rows / 2, 1]
            np.testing.assert_allclose(centre, p.position, atol=1e-15)
            checked += 1
    assert checked


def test_match_agrees_with_the_solved_placements(records):
    match = next(r for r in records if isinstance(r, Match))
    solution = next(r for r in records if isinstance(r, Solution) and match.id in r.match_ids)
    to_specimen = {p.acquisition_id: p.pixel_to_specimen for p in solution.placements}
    via_parent = h(to_specimen[match.parent_id]) @ h(match.child_to_parent)
    np.testing.assert_allclose(via_parent, h(to_specimen[match.child_id]), rtol=1e-6, atol=1e-15)


def test_store_returns_what_was_added_after_reopening(records, tmp_path):
    store = Store(tmp_path, create=True)
    for r in records:
        store.add(r)
    store.close()
    assert [s.record for s in Store(tmp_path).all()] == records


def test_store_refuses_to_replace_a_record(records, tmp_path):
    store = Store(tmp_path, create=True)
    store.add(records[0])
    with pytest.raises(Exception, match="UNIQUE"):
        store.add(records[0])


def test_opening_a_missing_session_does_not_create_one(tmp_path):
    with pytest.raises(FileNotFoundError):
        Store(tmp_path / "typo")
    assert not (tmp_path / "typo").exists()


@pytest.mark.parametrize("change", [{"time": "2027-01-20T10:00:00"}, {"txt": "unknown field"}])
def test_bad_records_are_rejected(change):
    good = {"time": "2027-01-20T10:00:00Z", "author": "a", "text": "b"}
    Note.model_validate(good)
    with pytest.raises(ValidationError):
        Note.model_validate(good | change)
