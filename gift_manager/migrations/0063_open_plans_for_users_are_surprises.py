"""Turn the open plans for people who have an account into surprises.

A plan made before its recipient was linked to an account was never a surprise. The plans that
a recipient can already see are left alone: hiding them would make them vanish without a word.
"""

from collections import defaultdict

from django.db import migrations

GIVEN = 4
ABANDONED = 5
OWNER = 30


def _accounts_by_group(group_model, person_model) -> dict[int, set[int]]:
    """Return the accounts of the members of each group, nested groups included."""
    accounts = defaultdict(set)
    for group_id, account_id in person_model.objects.filter(
        account__isnull=False, groups__isnull=False
    ).values_list("groups", "account"):
        accounts[group_id].add(account_id)
    edges = list(
        group_model.parent_groups.through.objects.values_list(
            "from_persongroup_id", "to_persongroup_id"
        )
    )
    changed = True
    while changed:
        changed = False
        for child_id, parent_id in edges:
            if not accounts[child_id] <= accounts[parent_id]:
                accounts[parent_id] |= accounts[child_id]
                changed = True
    return accounts


def mark_surprises(apps, schema_editor):
    person_model = apps.get_model("gift_manager", "Person")
    group_model = apps.get_model("gift_manager", "PersonGroup")
    relation_model = apps.get_model("gift_manager", "Relation")
    permission_model = apps.get_model("gift_manager", "RelationPermission")

    owners = defaultdict(set)
    viewers = defaultdict(set)
    for relation_id, user_id, level in permission_model.objects.values_list(
        "relation", "user", "permission_type"
    ):
        (owners if level == OWNER else viewers)[relation_id].add(user_id)
    accounts_by_group = _accounts_by_group(group_model, person_model)
    pks = []
    for pk, account_id, group_id in (
        relation_model.objects.filter(is_surprise=False)
        .exclude(status__in=(GIVEN, ABANDONED))
        .values_list("pk", "person__account", "group")
    ):
        recipients = accounts_by_group[group_id] if group_id else {account_id} - {None}
        recipients = recipients - owners[pk]
        if recipients and recipients.isdisjoint(viewers[pk]):
            pks.append(pk)
    relation_model.objects.filter(pk__in=pks).update(is_surprise=True)


class Migration(migrations.Migration):
    dependencies = [
        ("gift_manager", "0062_profile_reminder_offer_open"),
    ]

    operations = [
        migrations.RunPython(mark_surprises, migrations.RunPython.noop),
    ]
