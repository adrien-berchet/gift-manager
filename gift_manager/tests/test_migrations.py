from datetime import UTC
from datetime import date
from datetime import datetime
from datetime import time
from datetime import timedelta
from importlib import import_module

import pytest
from django.apps import apps
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from gift_manager.models import Event
from gift_manager.models import Relation
from gift_manager.statuses import RelationStatus
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import RelationFactory


@pytest.fixture
def apps_with_status_table(transactional_db):
    """Return the models as they were when statuses were rows of a table, with their rows."""
    executor = MigrationExecutor(connection)
    leaf_nodes = executor.loader.graph.leaf_nodes()
    before = [("gift_manager", "0056_canonical_status_names")]
    try:
        executor.migrate(before)
        yield executor.loader.project_state(before).apps
    finally:
        executor = MigrationExecutor(connection)
        executor.migrate(leaf_nodes)


def _create_plan(apps, status):
    """Create a gift plan with a row of the removed status table."""
    gift = apps.get_model("gift_manager", "Gift").objects.create(name="Gift")
    person = apps.get_model("gift_manager", "Person").objects.create(first_name="Ada")
    relation = apps.get_model("gift_manager", "Relation")
    return relation.objects.create(gift=gift, person=person, status=status)


class TestNormalizeAbandonedStatusSpellingMigration:
    """Regression tests for the abandoned-status data repair migration."""

    @staticmethod
    def _run_migration(apps):
        migration = import_module(
            "gift_manager.migrations.0025_normalize_abandoned_status_spelling"
        )
        migration.normalize_abandoned_status_spelling(apps, None)

    def test_renames_existing_typo_status(self, apps_with_status_table):
        status_model = apps_with_status_table.get_model("gift_manager", "RelationStatus")
        typo_status = status_model.objects.get(status_en="Abandoned")
        typo_status.status = "Abandonned"
        typo_status.status_en = "Abandonned"
        typo_status.save()

        self._run_migration(apps_with_status_table)

        typo_status.refresh_from_db()
        assert typo_status.status == "Abandoned"
        assert typo_status.status_en == "Abandoned"
        assert typo_status.status_fr == "Abandonné"

    def test_keeps_existing_canonical_status(self, apps_with_status_table):
        status_model = apps_with_status_table.get_model("gift_manager", "RelationStatus")
        status = status_model.objects.get(status_en="Abandoned")

        self._run_migration(apps_with_status_table)

        status.refresh_from_db()
        assert status.status == "Abandoned"
        assert status.status_en == "Abandoned"
        assert status.status_fr == "Abandonné"
        assert status_model.objects.filter(status="Abandoned").count() == 1

    def test_merges_typo_duplicate_and_repoints_relations(self, apps_with_status_table):
        status_model = apps_with_status_table.get_model("gift_manager", "RelationStatus")
        canonical = status_model.objects.get(status_en="Abandoned")
        typo_status = status_model.objects.create(
            status="Abandonned",
            status_en="Abandonned",
            status_fr="Legacy abandoned",
        )
        canonical_relation = _create_plan(apps_with_status_table, canonical)
        typo_relation = _create_plan(apps_with_status_table, typo_status)

        self._run_migration(apps_with_status_table)

        canonical_relation.refresh_from_db()
        typo_relation.refresh_from_db()
        assert canonical_relation.status_id == canonical.pk
        assert typo_relation.status_id == canonical.pk
        assert not status_model.objects.filter(status="Abandonned").exists()
        assert not status_model.objects.filter(status_en="Abandonned").exists()
        assert status_model.objects.filter(status="Abandoned").count() == 1


@pytest.mark.django_db(transaction=True)
class TestEventScheduleModelMigration:
    """Regression tests for the event schedule data migration."""

    migrate_from = [("gift_manager", "0026_relation_exactly_one_recipient_constraint")]
    migrate_to = [("gift_manager", "0027_event_schedule_model")]

    def test_maps_legacy_event_dates_to_schedule_contract(self):
        executor = MigrationExecutor(connection)
        leaf_nodes = executor.loader.graph.leaf_nodes()

        try:
            executor.migrate(self.migrate_from)
            old_apps = executor.loader.project_state(self.migrate_from).apps
            legacy_event = old_apps.get_model("gift_manager", "Event")

            legacy_event.objects.create(
                name="Graduation",
                usual_date=date(2026, 6, 1),
                absolute_date=date(2026, 6, 20),
                recurrence="yearly",
            )
            legacy_event.objects.create(
                name="Birthday",
                usual_date=date(2000, 5, 15),
                recurrence="yearly",
            )
            legacy_event.objects.create(
                name="Visit",
                usual_date=date(2026, 8, 2),
            )
            legacy_event.objects.create(name="Someday")

            executor = MigrationExecutor(connection)
            executor.migrate(self.migrate_to)
            new_apps = executor.loader.project_state(self.migrate_to).apps
            Event = new_apps.get_model("gift_manager", "Event")

            schedules = {
                event.name: (event.schedule_type, event.date, event.recurrence)
                for event in Event.objects.order_by("name")
            }

            assert schedules == {
                "Birthday": ("recurring", date(2000, 5, 15), "yearly"),
                "Graduation": ("one_time", date(2026, 6, 20), None),
                "Someday": ("unscheduled", None, None),
                "Visit": ("one_time", date(2026, 8, 2), None),
            }
        finally:
            executor = MigrationExecutor(connection)
            executor.migrate(leaf_nodes)


ARCHIVE_TABLE = "gift_manager_relation_0026_archive"


def _archive_rows():
    if ARCHIVE_TABLE not in connection.introspection.table_names():
        return []
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT comment, reason FROM {ARCHIVE_TABLE} ORDER BY comment")  # noqa: S608
        return cursor.fetchall()


@pytest.mark.django_db(transaction=True)
class TestRelationRecipientCleanupMigration:
    """GM-AUD-010: dirty legacy relations are archived, not silently discarded."""

    before = [("gift_manager", "0025_normalize_abandoned_status_spelling")]
    after = [("gift_manager", "0026_relation_exactly_one_recipient_constraint")]

    def _migrate_across_0026(self, comments):
        """Seed relations before 0026, migrate, and report what survived and was archived."""
        executor = MigrationExecutor(connection)
        leaf_nodes = executor.loader.graph.leaf_nodes()
        try:
            executor.migrate(self.before)
            old_apps = executor.loader.project_state(self.before).apps
            self._seed(old_apps, comments)

            executor = MigrationExecutor(connection)
            executor.migrate(self.after)
            new_apps = executor.loader.project_state(self.after).apps
            relation = new_apps.get_model("gift_manager", "Relation")
            surviving = {
                r.comment: (r.person_id is not None, r.group_id is not None)
                for r in relation.objects.all()
            }
            return surviving, _archive_rows()
        finally:
            with connection.cursor() as cursor:
                cursor.execute(f"DROP TABLE IF EXISTS {ARCHIVE_TABLE}")
            executor = MigrationExecutor(connection)
            executor.migrate(leaf_nodes)

    @staticmethod
    def _seed(old_apps, comments):
        gift = old_apps.get_model("gift_manager", "Gift").objects.create(name="Gift")
        person = old_apps.get_model("gift_manager", "Person").objects.create(first_name="Ada")
        group = old_apps.get_model("gift_manager", "PersonGroup").objects.create(name="Family")
        status_model = old_apps.get_model("gift_manager", "RelationStatus")
        status = status_model.objects.first() or status_model.objects.create(status="Idea")
        relation = old_apps.get_model("gift_manager", "Relation")

        if "clean" in comments:
            relation.objects.create(gift=gift, person=person, status=status, comment="clean")
        if "both" in comments:
            relation.objects.create(
                gift=gift, person=person, group=group, status=status, comment="both"
            )
        if "neither" in comments:
            relation.objects.create(gift=gift, status=status, comment="neither")

    def test_dirty_rows_are_archived_with_their_reason_and_then_repaired(self):
        surviving, archived = self._migrate_across_0026({"clean", "both", "neither"})

        assert surviving == {"clean": (True, False), "both": (True, False)}
        assert [
            (comment, "both" in reason or "no recipient" in reason) for comment, reason in archived
        ] == [
            ("both", True),
            ("neither", True),
        ]
        reasons = dict(archived)
        assert reasons["both"] != reasons["neither"]

    def test_clean_data_creates_no_archive(self):
        surviving, archived = self._migrate_across_0026({"clean"})

        assert surviving == {"clean": (True, False)}
        assert archived == []


@pytest.mark.django_db(transaction=True)
class TestPersonAccountLinkMigration:
    """Regression tests for the Person.user_link -> Person.account migration."""

    migrate_from = [("gift_manager", "0040_giftsuggestion_dismiss_comment_and_more")]
    migrate_to = [("gift_manager", "0041_person_account_link")]

    def _migrate_and_get_apps(self, seed_fn):
        """Helper to run pre-0041 seed, execute 0041 migration, and return new_apps."""
        executor = MigrationExecutor(connection)
        leaf_nodes = executor.loader.graph.leaf_nodes()
        try:
            executor.migrate(self.migrate_from)
            old_apps = executor.loader.project_state(self.migrate_from).apps
            seed_data = seed_fn(old_apps)

            executor = MigrationExecutor(connection)
            executor.migrate(self.migrate_to)
            new_apps = executor.loader.project_state(self.migrate_to).apps
            return new_apps, seed_data
        finally:
            executor = MigrationExecutor(connection)
            executor.migrate(leaf_nodes)

    def test_backfills_missing_owner_permission(self):
        def seed(old_apps):
            User = old_apps.get_model("auth", "User")
            Person = old_apps.get_model("gift_manager", "Person")
            u = User.objects.create(username="linked_user")
            p = Person.objects.create(first_name="Alice", user_link=u)
            return u.id, p.id

        new_apps, (user_id, person_id) = self._migrate_and_get_apps(seed)
        PersonPermission = new_apps.get_model("gift_manager", "PersonPermission")
        perms = PersonPermission.objects.filter(person_id=person_id, user_id=user_id)
        assert perms.count() == 1
        assert perms.first().permission_type == 30

    def test_does_not_duplicate_existing_owner_permission(self):
        def seed(old_apps):
            User = old_apps.get_model("auth", "User")
            Person = old_apps.get_model("gift_manager", "Person")
            PersonPermission = old_apps.get_model("gift_manager", "PersonPermission")
            u = User.objects.create(username="linked_user")
            p = Person.objects.create(first_name="Alice", user_link=u)
            PersonPermission.objects.create(person=p, user=u, permission_type=30)
            return u.id, p.id

        new_apps, (user_id, person_id) = self._migrate_and_get_apps(seed)
        PersonPermission = new_apps.get_model("gift_manager", "PersonPermission")
        perms = PersonPermission.objects.filter(person_id=person_id, user_id=user_id)
        assert perms.count() == 1
        assert perms.first().permission_type == 30

    @pytest.mark.parametrize("initial_level", [10, 20])
    def test_upgrades_existing_non_owner_permission(self, initial_level):
        def seed(old_apps):
            User = old_apps.get_model("auth", "User")
            Person = old_apps.get_model("gift_manager", "Person")
            PersonPermission = old_apps.get_model("gift_manager", "PersonPermission")
            u = User.objects.create(username=f"linked_user_{initial_level}")
            p = Person.objects.create(first_name="Alice", user_link=u)
            PersonPermission.objects.create(person=p, user=u, permission_type=initial_level)
            return u.id, p.id

        new_apps, (user_id, person_id) = self._migrate_and_get_apps(seed)
        PersonPermission = new_apps.get_model("gift_manager", "PersonPermission")
        perms = PersonPermission.objects.filter(person_id=person_id, user_id=user_id)
        assert perms.count() == 1
        assert perms.first().permission_type == 30

    def test_preserves_other_users_permissions(self):
        def seed(old_apps):
            User = old_apps.get_model("auth", "User")
            Person = old_apps.get_model("gift_manager", "Person")
            PersonPermission = old_apps.get_model("gift_manager", "PersonPermission")
            creator = User.objects.create(username="creator")
            linked = User.objects.create(username="linked")
            viewer = User.objects.create(username="viewer")
            p = Person.objects.create(first_name="Alice", user_link=linked)
            PersonPermission.objects.create(person=p, user=creator, permission_type=30)
            PersonPermission.objects.create(person=p, user=viewer, permission_type=10)
            return creator.id, linked.id, viewer.id, p.id

        new_apps, (creator_id, linked_id, viewer_id, person_id) = self._migrate_and_get_apps(seed)
        PersonPermission = new_apps.get_model("gift_manager", "PersonPermission")
        assert (
            PersonPermission.objects.get(person_id=person_id, user_id=creator_id).permission_type
            == 30
        )
        assert (
            PersonPermission.objects.get(person_id=person_id, user_id=linked_id).permission_type
            == 30
        )
        assert (
            PersonPermission.objects.get(person_id=person_id, user_id=viewer_id).permission_type
            == 10
        )

    def test_same_user_linked_on_multiple_persons(self):
        def seed(old_apps):
            User = old_apps.get_model("auth", "User")
            Person = old_apps.get_model("gift_manager", "Person")
            u = User.objects.create(username="linked_multi")
            p1 = Person.objects.create(first_name="Alice", user_link=u)
            p2 = Person.objects.create(first_name="Bob", user_link=u)
            return u.id, p1.id, p2.id

        new_apps, (user_id, p1_id, p2_id) = self._migrate_and_get_apps(seed)
        PersonPermission = new_apps.get_model("gift_manager", "PersonPermission")
        assert PersonPermission.objects.get(person_id=p1_id, user_id=user_id).permission_type == 30
        assert PersonPermission.objects.get(person_id=p2_id, user_id=user_id).permission_type == 30

    def test_unlinked_person_gets_no_permission_created(self):
        def seed(old_apps):
            Person = old_apps.get_model("gift_manager", "Person")
            p = Person.objects.create(first_name="Unlinked", user_link=None)
            return p.id

        new_apps, person_id = self._migrate_and_get_apps(seed)
        PersonPermission = new_apps.get_model("gift_manager", "PersonPermission")
        assert PersonPermission.objects.filter(person_id=person_id).count() == 0

    def test_clears_every_account(self):
        def seed(old_apps):
            User = old_apps.get_model("auth", "User")
            Person = old_apps.get_model("gift_manager", "Person")
            u1 = User.objects.create(username="u1")
            u2 = User.objects.create(username="u2")
            p1 = Person.objects.create(first_name="Alice", user_link=u1)
            p2 = Person.objects.create(first_name="Bob", user_link=u2)
            p3 = Person.objects.create(first_name="Charlie", user_link=None)
            return [p1.id, p2.id, p3.id]

        new_apps, person_ids = self._migrate_and_get_apps(seed)
        Person = new_apps.get_model("gift_manager", "Person")
        for person_id in person_ids:
            p = Person.objects.get(id=person_id)
            assert p.account_id is None

    def test_new_columns_exist_and_are_null(self):
        def seed(old_apps):
            User = old_apps.get_model("auth", "User")
            Person = old_apps.get_model("gift_manager", "Person")
            Invitation = old_apps.get_model("gift_manager", "Invitation")
            u = User.objects.create(username="sender")
            p = Person.objects.create(first_name="Alice")
            inv = Invitation.objects.create(sender=u, recipient_email="encoded_email")
            return p.id, inv.id

        new_apps, (person_id, inv_id) = self._migrate_and_get_apps(seed)
        Person = new_apps.get_model("gift_manager", "Person")
        Invitation = new_apps.get_model("gift_manager", "Invitation")
        p = Person.objects.get(id=person_id)
        inv = Invitation.objects.get(id=inv_id)
        assert hasattr(p, "link_suggestion_dismissed_account_id")
        assert p.link_suggestion_dismissed_account_id is None
        assert hasattr(inv, "person_id")
        assert inv.person_id is None


@pytest.mark.django_db
def test_deleting_linked_account_keeps_the_person(user_factory, person_factory):
    account = user_factory()
    person = person_factory(account=account)
    person_id = person.id
    account.delete()
    person.refresh_from_db()
    assert person.account is None
    from gift_manager.models import Person

    assert Person.objects.filter(id=person_id).exists()


class TestGivenStatusFrenchLabelMigration:
    """The Given status reads "Offert" in French, like the "Offert le …" badge."""

    @staticmethod
    def _run_migration(apps):
        migration = import_module("gift_manager.migrations.0055_given_status_french_label")
        migration.use_offert_for_given_status(apps, None)

    def test_renames_the_legacy_french_label(self, apps_with_status_table):
        status_model = apps_with_status_table.get_model("gift_manager", "RelationStatus")
        given, _ = status_model.objects.get_or_create(status_en="Given")
        given.status_fr = "Donné"
        given.save()
        other = status_model.objects.get(status_en="Abandoned")

        self._run_migration(apps_with_status_table)

        given.refresh_from_db()
        other.refresh_from_db()
        assert given.status_fr == "Offert"
        assert other.status_fr == "Abandonné"


class TestCanonicalStatusNamesMigration:
    """Statuses saved under older English names are recognized again."""

    @staticmethod
    def _run_migration(apps):
        migration = import_module("gift_manager.migrations.0056_canonical_status_names")
        migration.use_canonical_status_names(apps, None)

    @pytest.mark.parametrize(
        ("legacy_name", "french_label", "canonical_name"),
        [
            ("To buy / prepare", "À acheter / préparer", "Planned"),
            ("To give", "À donner", "Purchased"),
        ],
    )
    def test_renames_the_legacy_english_name_only(
        self, apps_with_status_table, legacy_name, french_label, canonical_name
    ):
        status_model = apps_with_status_table.get_model("gift_manager", "RelationStatus")
        status_model.objects.filter(status_en=canonical_name).delete()
        status = status_model.objects.create(
            status=legacy_name, status_en=legacy_name, status_fr=french_label
        )
        relation = _create_plan(apps_with_status_table, status)

        self._run_migration(apps_with_status_table)

        status.refresh_from_db()
        relation.refresh_from_db()
        assert status.status_en == canonical_name
        assert status.status_fr == french_label
        assert relation.status_id == status.pk

    def test_moves_the_plans_when_both_names_exist(self, apps_with_status_table):
        status_model = apps_with_status_table.get_model("gift_manager", "RelationStatus")
        planned = status_model.objects.get(status_en="Planned")
        legacy = status_model.objects.create(
            status="To buy / prepare", status_en="To buy / prepare"
        )
        relation = _create_plan(apps_with_status_table, legacy)

        self._run_migration(apps_with_status_table)

        relation.refresh_from_db()
        assert relation.status == planned
        assert not status_model.objects.filter(pk=legacy.pk).exists()

    def test_leaves_other_statuses_unchanged(self, apps_with_status_table):
        status_model = apps_with_status_table.get_model("gift_manager", "RelationStatus")
        status_model.objects.get_or_create(status_en="Idea")
        before = list(status_model.objects.order_by("pk").values())

        self._run_migration(apps_with_status_table)

        assert list(status_model.objects.order_by("pk").values()) == before


class TestFixedRelationStatusesMigration:
    """The status of each gift plan is kept when the status table is replaced by a number."""

    @staticmethod
    def _migrate(name):
        executor = MigrationExecutor(connection)
        executor.migrate([("gift_manager", name)])

    def test_keeps_the_status_of_each_plan_both_ways(self, apps_with_status_table):
        status_model = apps_with_status_table.get_model("gift_manager", "RelationStatus")
        plans = {
            _create_plan(apps_with_status_table, status).pk: status.status
            for status in status_model.objects.all()
        }

        self._migrate("0057_fixed_relation_statuses")

        statuses = dict(Relation.objects.values_list("pk", "status"))
        assert statuses == {pk: RelationStatus[name.upper()] for pk, name in plans.items()}
        assert len(statuses) == len(RelationStatus)

        self._migrate("0056_canonical_status_names")

        old_relation = apps_with_status_table.get_model("gift_manager", "Relation")
        assert dict(old_relation.objects.values_list("pk", "status__status")) == plans

    def test_ignores_an_unknown_status_without_plans(self, apps_with_status_table):
        status_model = apps_with_status_table.get_model("gift_manager", "RelationStatus")
        status_model.objects.create(status="Ordered", status_en="Ordered")

        self._migrate("0057_fixed_relation_statuses")

        assert Relation.objects.count() == 0

    def test_stops_on_an_unknown_status(self, apps_with_status_table):
        status_model = apps_with_status_table.get_model("gift_manager", "RelationStatus")
        ordered = status_model.objects.create(status="Ordered", status_en="Ordered")
        plan = _create_plan(apps_with_status_table, ordered)

        with pytest.raises(ValueError, match="Ordered"):
            self._migrate("0057_fixed_relation_statuses")

        plan.refresh_from_db()
        assert plan.status == ordered
        plan.delete()
        ordered.delete()


@pytest.mark.django_db
class TestRelationOccasionDateMigration:
    """Existing plans get the occasion their only date was most likely for."""

    TODAY = date(2026, 12, 27)

    @pytest.fixture(autouse=True)
    def _today(self, monkeypatch):
        monkeypatch.setattr(
            "django.utils.timezone.now", lambda: datetime(2026, 12, 27, 10, tzinfo=UTC)
        )

    @staticmethod
    def _convert(event, *, status=RelationStatus.IDEA, created, changed=None, **kwargs):
        """Return the dates of a plan saved before occasions were stored, once converted."""
        gift_date = kwargs.pop("gift_date", None)
        plan = RelationFactory(event=event, status=status, **kwargs)
        Relation.objects.filter(pk=plan.pk).update(
            occasion_date=None,
            gift_date=gift_date,
            creation_date=datetime.combine(created, time(12), tzinfo=UTC),
            status_changed_at=changed and datetime.combine(changed, time(12), tzinfo=UTC),
        )
        migration = import_module("gift_manager.migrations.0059_relation_occasion_date")
        migration.set_occasions(apps, None)
        plan = Relation.objects.get(pk=plan.pk)
        return plan.occasion_date, plan.gift_date

    @pytest.fixture
    def christmas(self):
        return EventFactory(name="Christmas", date=date(2020, 12, 25), recurrence="yearly")

    @pytest.mark.parametrize(
        ("gift_date", "occasion"),
        [
            (date(2026, 12, 25), date(2026, 12, 25)),
            (date(2026, 12, 28), date(2026, 12, 25)),
            (date(2026, 12, 10), date(2026, 12, 25)),
            (date(2026, 3, 1), date(2026, 12, 25)),
            (date(2019, 1, 1), date(2020, 12, 25)),
        ],
    )
    def test_a_dated_plan_keeps_its_day(self, christmas, gift_date, occasion):
        dates = self._convert(christmas, created=date(2026, 1, 1), gift_date=gift_date)

        assert dates == (occasion, gift_date)

    @pytest.mark.parametrize(
        ("status", "created", "year"),
        [
            (RelationStatus.IDEA, date(2026, 12, 26), 2027),
            (RelationStatus.IDEA, date(2025, 3, 1), 2027),
            (RelationStatus.PLANNED, date(2026, 11, 1), 2027),
            (RelationStatus.PURCHASED, date(2026, 11, 1), 2026),
            (RelationStatus.PURCHASED, date(2026, 12, 26), 2027),
        ],
    )
    def test_a_live_plan_without_a_day(self, christmas, status, created, year):
        occasion = date(year, 12, 25)

        assert self._convert(christmas, status=status, created=created) == (occasion, occasion)

    @pytest.mark.parametrize(
        ("changed", "year"),
        [(date(2026, 12, 26), 2026), (date(2026, 12, 20), 2026), (None, 2025)],
    )
    def test_a_given_plan_without_a_day(self, christmas, changed, year):
        dates = self._convert(
            christmas, status=RelationStatus.GIVEN, created=date(2025, 11, 1), changed=changed
        )

        assert dates == (date(year, 12, 25), None)

    def test_a_one_time_event_gives_its_date(self):
        event = EventFactory(schedule_type="one_time", recurrence=None, date=date(2026, 6, 13))

        assert self._convert(event, created=date(2026, 7, 1)) == (event.date, event.date)

    def test_birthdays(self):
        event = Event.objects.get_birthday_event()
        person = PersonFactory(birthday_day=29, birthday_month=2)

        assert self._convert(event, person=person, created=date(2026, 12, 1)) == (
            date(2027, 2, 28),
            date(2027, 2, 28),
        )
        without_birthday = PersonFactory(birthday_day=None, birthday_month=None)
        assert self._convert(event, person=without_birthday, created=date(2026, 12, 1)) == (
            None,
            None,
        )

    def test_a_day_without_a_next_occasion_does_not_stop_the_migration(self, christmas):
        day = date(9999, 12, 31)

        assert self._convert(christmas, created=date(2026, 1, 1), gift_date=day) == (None, day)

    def test_a_plan_without_event_is_unchanged(self):
        assert self._convert(None, created=date(2026, 1, 1), gift_date=self.TODAY) == (
            None,
            self.TODAY,
        )

    @pytest.mark.parametrize("recurrence", ["daily", "weekly", "monthly", "yearly"])
    @pytest.mark.parametrize("first", [date(2024, 1, 31), date(2024, 2, 29)])
    def test_finds_the_same_occasions_as_the_application(self, recurrence, first):
        migration = import_module("gift_manager.migrations.0059_relation_occasion_date")
        occasions = migration.Occasions(first, migration.PERIODS[recurrence])
        event = Event(schedule_type="recurring", recurrence=recurrence, date=first)

        for offset in range(-40, 1200, 7):
            day = first + timedelta(days=offset)
            assert occasions.for_gift_day(day) == event.occasion_for_gift_day(None, day)
            assert occasions.nearest(day) == event.nearest_occasion(None, day)

    def test_doubtful_plans_are_listed_without_names(self, christmas, capsys):
        plan = RelationFactory(event=christmas, person__first_name="Zebulon")
        Relation.objects.filter(pk=plan.pk).update(gift_date=date(2026, 3, 1))

        migration = import_module("gift_manager.migrations.0059_relation_occasion_date")
        migration.set_occasions(apps, None)

        printed = capsys.readouterr().out
        assert str(plan.relation_id) in printed
        assert "Zebulon" not in printed


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("gift_date", "marked_on", "occasion", "given_on"),
    [
        (date(2026, 1, 1), date(2026, 1, 3), None, date(2026, 1, 1)),
        (date(2026, 1, 9), date(2026, 1, 3), None, date(2026, 1, 3)),
        (None, date(2026, 1, 3), date(2025, 12, 25), date(2026, 1, 3)),
        (date(2026, 1, 1), None, None, date(2026, 1, 1)),
        (None, None, date(2025, 12, 25), date(2025, 12, 25)),
        (None, None, date(2999, 12, 25), None),
        (date(2999, 12, 25), None, date(2999, 12, 25), None),
        (None, None, None, None),
    ],
)
def test_given_plans_get_the_day_they_were_given(gift_date, marked_on, occasion, given_on):
    given, planned = (
        RelationFactory(status=status) for status in (RelationStatus.GIVEN, RelationStatus.PLANNED)
    )
    Relation.objects.filter(pk__in=[given.pk, planned.pk]).update(
        gift_date=gift_date,
        occasion_date=occasion,
        status_changed_at=marked_on and datetime.combine(marked_on, time(12), tzinfo=UTC),
    )

    import_module("gift_manager.migrations.0060_given_plans_gift_date").set_given_days(apps, None)

    given.refresh_from_db()
    planned.refresh_from_db()
    assert (given.gift_date, given.occasion_date) == (given_on, occasion)
    assert planned.gift_date == gift_date
