"""What people decided about images, read from the records."""

from collections.abc import Iterable

from gloptem.core.models import AnyRecord, ImageDecision


def removed(records: Iterable[AnyRecord]) -> set[str]:
    """Ids of the images that are removed now. Expects records in the order they were saved."""
    gone: set[str] = set()
    for r in records:
        if isinstance(r, ImageDecision) and r.removed is not None:
            (gone.update if r.removed else gone.difference_update)(r.acquisition_ids)
    return gone
