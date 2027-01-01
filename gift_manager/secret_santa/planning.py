"""The "Plan a gift" shortcut of a Santa with an account: what the gift plan starts from.

The recipient is a person the Santa can already see, and so choose in the form: the one the
organizer imported the recipient from, or one linked to the recipient's account. Without any, it is
a new person named after the recipient, never linked to the recipient's account.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db.models import Q
from django.utils.translation import gettext

from gift_manager.models import Person
from gift_manager.secret_santa.models import ExchangeParticipant
from gift_manager.services import PermissionService
from gift_manager.templatetags.custom_filters import format_price

if TYPE_CHECKING:
    from django.contrib.auth.models import User


def _known_person(recipient: ExchangeParticipant, user: User) -> Person | None:
    """Return the person ``user`` has the most rights on, and the imported one when equal."""
    is_recipient = Q(pk=recipient.source_person_id)
    if recipient.linked_account_id is not None:
        is_recipient |= Q(account_id=recipient.linked_account_id)
    persons = list(Person.objects.accessible_by(user).filter(is_recipient).order_by("pk"))
    levels = PermissionService.get_effective_permissions(persons, user)
    return max(
        persons,
        key=lambda person: (levels[person.pk], person.pk == recipient.source_person_id),
        default=None,
    )


def _plan_comment(santa: ExchangeParticipant) -> str:
    """Name the exchange and its budget, which is a limit and not the price of the gift."""
    exchange = santa.exchange
    comment = gettext('Secret Santa "%(exchange)s"') % {"exchange": exchange.name}
    if exchange.budget is None:
        return comment
    budget = format_price(exchange.budget, exchange.currency)
    return "\n".join([comment, gettext("Budget: %(budget)s") % {"budget": budget}])


def plan_prefill(santa: ExchangeParticipant, user: User) -> dict[str, str]:
    """Return the query-string values of the new gift plan for ``santa``'s recipient."""
    recipient = (
        ExchangeParticipant.objects.filter(pk=santa.gives_to_id, exchange_id=santa.exchange_id)
        .only("name", "source_person_id", "linked_account_id")
        .get()
    )
    prefill = {
        "gift_date": santa.exchange.exchange_date.isoformat(),
        "comment": _plan_comment(santa),
    }
    person = _known_person(recipient, user)
    if person is not None:
        return {**prefill, "recipient": f"person:{person.person_id}"}
    first_name, _, family_name = recipient.name.partition(" ")
    prefill["new_person-first_name"] = first_name
    if family_name.strip():
        prefill["new_person-family_name"] = family_name.strip()
    return prefill
