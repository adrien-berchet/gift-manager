"""Sort keys for lists of gift plans.

Lists of gift plans show the newest plans first, by ``Relation.plan_date``: the due date of a
plan in progress, the day a given plan was given and the day an abandoned plan was abandoned.
A list may sort by other keys first (status, recipient...) and use the date to order the plans
those keys leave tied. Plans without a date come after the dated ones.

These keys sort plans already loaded. A query that keeps only its first plans sorts in the
database instead, with ``Relation.objects.order_by_plan_date()``.
"""

from gift_manager.models import Relation


def newest_first(relation: Relation) -> tuple[bool, int]:
    """Return a sort key putting the plans with the latest ``plan_date`` first, undated last."""
    plan_date = relation.plan_date
    if plan_date is None:
        return (True, 0)
    return (False, -plan_date.toordinal())


def text_key(value) -> str:
    """Return a case-insensitive sort key for a name."""
    return str(value or "").casefold()


def by_plan_date(relations) -> list[Relation]:
    """Return the plans newest first, then by gift name."""
    return sorted(relations, key=lambda r: (newest_first(r), text_key(r.gift.name)))


def by_status_then_plan_date(relations) -> list[Relation]:
    """Return the plans by status, then newest first, then by gift name."""
    return sorted(relations, key=lambda r: (r.status_id, newest_first(r), text_key(r.gift.name)))
