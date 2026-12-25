"""Who may change the sharing of an object through the create and edit forms.

The edit form sends one ``permission_<user id>`` field per friend, the create form one
``share_with_<user id>`` field. Who may change what is checked on every shareable object type, for
normal and HTMX requests. How a malformed submission is read is the same code for every type: all
of its cases run on one type, and one case on each other type.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

import pytest
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from gift_manager.models import Event
from gift_manager.models import Gift
from gift_manager.models import GiftTag
from gift_manager.models import PermissionLevel
from gift_manager.models import Person
from gift_manager.models import PersonGroup
from gift_manager.models import PersonGroupPermission
from gift_manager.models import Relation
from gift_manager.models import RelationStatus
from gift_manager.services import PermissionService
from gift_manager.sharing_service import SharingService
from gift_manager.tests.factories import EventFactory
from gift_manager.tests.factories import GiftFactory
from gift_manager.tests.factories import GiftTagFactory
from gift_manager.tests.factories import PersonFactory
from gift_manager.tests.factories import PersonGroupFactory
from gift_manager.tests.factories import RelationFactory
from gift_manager.tests.factories import UserFactory

pytestmark = pytest.mark.django_db

VIEWER = PermissionLevel.VIEWER
EDITOR = PermissionLevel.EDITOR
OWNER = PermissionLevel.OWNER
NOT_SHARED = "not_shared"

EDITED = "Edited text"
UNKNOWN_USER_ID = 99999999


@dataclass
class Shared:
    """An object with an edit form: its URL, a valid submission and the text that one changes."""

    obj: object
    route: str
    id_field: str
    text_field: str
    data: dict

    @property
    def url(self) -> str:
        return reverse(
            f"gift_manager:{self.route}_edit", kwargs={"pk": getattr(self.obj, self.id_field)}
        )

    @property
    def objects(self) -> list:
        """The object and what sharing it also shares."""
        return [self.obj, *SharingService.related_objects(self.obj)]

    def grant(self, user, level: int) -> None:
        for obj in self.objects:
            PermissionService.create_or_update_permission(user, obj, permission_level=level)

    def levels(self) -> list[dict[int, int]]:
        """Every direct permission on the object and on what it shares."""
        return [PermissionService.get_permission_map(obj) for obj in self.objects]

    def level(self, user) -> int:
        return PermissionService.get_permission(self.obj, user)

    def text(self) -> str:
        return type(self.obj).objects.values_list(self.text_field, flat=True).get(pk=self.obj.pk)


def _person() -> Shared:
    data = {"first_name": EDITED, "family_name": "Doe", "email_address": ""}
    return Shared(PersonFactory(), "person", "person_id", "first_name", data)


def _group() -> Shared:
    return Shared(PersonGroupFactory(), "person_group", "group_id", "name", {"name": EDITED})


def _gift() -> Shared:
    return Shared(GiftFactory(), "gift", "gift_id", "name", {"name": EDITED})


def _tag() -> Shared:
    return Shared(GiftTagFactory(), "gift_tag", "tag_id", "name", {"name": EDITED})


def _event() -> Shared:
    data = {"name": EDITED, "schedule_type": Event.ScheduleType.UNSCHEDULED}
    return Shared(EventFactory(), "event", "event_id", "name", data)


def _plan() -> Shared:
    plan = RelationFactory()
    data = {
        "recipient": plan.recipient_key,
        "gift": plan.gift_id,
        "event": plan.event_id,
        "status": plan.status_id,
        "due_date": date(2030, 1, 1).isoformat(),
        "comment": EDITED,
    }
    return Shared(plan, "relation", "relation_id", "comment", data)


BUILDERS: dict[str, Callable[[], Shared]] = {
    "person": _person,
    "group": _group,
    "gift": _gift,
    "tag": _tag,
    "event": _event,
    "plan": _plan,
}


OTHER_TYPES = [kind for kind in BUILDERS if kind != "gift"]


def make_friends(user, *others) -> None:
    for other in others:
        user.profile.friends.add(other.profile)


def deactivate(user):
    user.is_active = False
    user.save(update_fields=["is_active"])
    return user


def in_full_on_one_type(fixture: str, name: str, values: list, sample):
    """Run every value on gifts with a normal request, and ``sample`` on the other types with HTMX.

    ``fixture`` is the one that builds the object: ``shared`` or ``new_object``.
    """
    cases = [("gift", False, value) for value in values]
    cases += [(kind, True, sample) for kind in OTHER_TYPES]
    ids = [f"{kind}-{'htmx' if htmx else 'normal'}-{value}" for kind, htmx, value in cases]
    return pytest.mark.parametrize(
        (fixture, "htmx", name), cases, indirect=[fixture, "htmx"], ids=ids
    )


@pytest.fixture(params=[False, True], ids=["normal", "htmx"])
def htmx(request) -> bool:
    return request.param


@pytest.fixture
def owner():
    return UserFactory()


@pytest.fixture
def friend(owner):
    user = UserFactory()
    make_friends(owner, user)
    return user


@pytest.fixture(params=list(BUILDERS))
def shared(request, owner) -> Shared:
    """An object of each type, owned by ``owner`` only."""
    built = BUILDERS[request.param]()
    built.grant(owner, OWNER)
    return built


@pytest.fixture
def collaborator(shared):
    """Give a new user, who is nobody's friend, a level on the object."""

    def create(level: int):
        user = UserFactory()
        shared.grant(user, level)
        return user

    return create


def submit(user, url: str, data: dict, *, htmx: bool):
    client = Client()
    client.force_login(user)
    return client.post(url, data, headers={"HX-Request": "true"} if htmx else {})


def save(user, shared: Shared, levels: dict | None = None, *, htmx: bool):
    """Submit the edit form with these sharing fields, given as {user or user id: value}."""
    fields = {
        f"permission_{getattr(target, 'pk', target)}": value
        for target, value in (levels or {}).items()
    }
    return submit(user, shared.url, {**shared.data, **fields}, htmx=htmx)


def assert_saved(response, *, htmx: bool) -> None:
    if htmx:
        assert response.status_code == 200
        assert response["HX-Reswap"] == "none"
    else:
        assert response.status_code == 302


def assert_refused(user, shared: Shared, levels: dict, *, htmx: bool) -> None:
    """The whole submission is refused: neither the sharing nor the object changes."""
    before = shared.levels()
    text = shared.text()

    response = save(user, shared, levels, htmx=htmx)

    assert response.status_code == 403
    assert shared.levels() == before
    assert shared.text() == text


# --- the sharing log -------------------------------------------------------------------------


def test_each_sharing_change_is_logged_with_ids_only(
    shared, owner, friend, collaborator, htmx, caplog, django_capture_on_commit_callbacks
):
    removed, unchanged = collaborator(EDITOR), collaborator(VIEWER)
    levels = {friend: VIEWER, removed: NOT_SHARED, unchanged: VIEWER}

    with (
        caplog.at_level("INFO", "gift_manager.sharing"),
        django_capture_on_commit_callbacks(execute=True),
    ):
        assert_saved(save(owner, shared, levels, htmx=htmx), htmx=htmx)

    # Sharing a plan also shares what it shows, but ending it leaves the access to these items
    items = [f"{type(obj).__name__} {obj.pk}" for obj in shared.objects]
    assert [record.getMessage() for record in caplog.records] == [
        *(
            f"Sharing change: user {owner.pk} set user {friend.pk} on {item} from 0 to 10"
            for item in items
        ),
        f"Sharing change: user {owner.pk} set user {removed.pk} on {items[0]} from 20 to 0",
    ]


def test_a_refused_submission_logs_no_sharing_change(
    shared, owner, friend, htmx, caplog, django_capture_on_commit_callbacks
):
    levels = {friend: VIEWER, UserFactory(): VIEWER}

    with (
        caplog.at_level("INFO", "gift_manager.sharing"),
        django_capture_on_commit_callbacks(execute=True),
    ):
        assert_refused(owner, shared, levels, htmx=htmx)

    assert not caplog.records


# --- who may change the sharing --------------------------------------------------------------


@pytest.mark.parametrize("value", [VIEWER, EDITOR, OWNER])
def test_owner_shares_with_a_friend(shared, owner, friend, value, htmx):
    assert_saved(save(owner, shared, {friend: value}, htmx=htmx), htmx=htmx)

    assert shared.level(friend) == value
    assert shared.level(owner) == OWNER
    assert shared.text() == EDITED


@pytest.mark.parametrize("value", [VIEWER, OWNER])
def test_owner_changes_the_level_of_a_friend(shared, owner, friend, value, htmx):
    shared.grant(friend, EDITOR)

    assert_saved(save(owner, shared, {friend: value}, htmx=htmx), htmx=htmx)

    assert shared.level(friend) == value


def test_owner_stops_sharing_with_a_friend(shared, owner, friend, htmx):
    shared.grant(friend, EDITOR)

    assert_saved(save(owner, shared, {friend: NOT_SHARED}, htmx=htmx), htmx=htmx)

    assert shared.level(friend) == PermissionLevel.NONE
    assert not shared.obj.shared_with.filter(pk=friend.pk).exists()


def test_editor_saves_the_form_with_unchanged_sharing_fields(shared, owner, collaborator, htmx):
    """The form always sends every field, so an unchanged one is not a sharing change."""
    editor, friend, stranger = collaborator(EDITOR), collaborator(VIEWER), UserFactory()
    make_friends(editor, owner, friend, stranger)
    before = shared.levels()

    fields = {owner: OWNER, friend: VIEWER, stranger: NOT_SHARED}
    assert_saved(save(editor, shared, fields, htmx=htmx), htmx=htmx)

    assert shared.levels() == before
    assert shared.text() == EDITED


@pytest.mark.parametrize("value", [VIEWER, EDITOR, OWNER])
def test_editor_cannot_share(shared, collaborator, value, htmx):
    """Neither below, at nor above the editor's own level."""
    editor, friend = collaborator(EDITOR), UserFactory()
    make_friends(editor, friend)

    assert_refused(editor, shared, {friend: value}, htmx=htmx)


@pytest.mark.parametrize("value", [NOT_SHARED, VIEWER, OWNER])
def test_editor_cannot_change_their_own_level(shared, collaborator, value, htmx):
    editor = collaborator(EDITOR)

    assert_refused(editor, shared, {editor: value}, htmx=htmx)


@pytest.mark.parametrize("value", [NOT_SHARED, VIEWER, EDITOR])
def test_editor_cannot_lower_or_remove_an_owner(shared, owner, collaborator, value, htmx):
    """Refused for the lack of authority: another owner would remain."""
    editor = collaborator(EDITOR)
    collaborator(OWNER)
    make_friends(editor, owner)

    assert_refused(editor, shared, {owner: value}, htmx=htmx)


@pytest.mark.parametrize("value", [NOT_SHARED, EDITOR, OWNER])
def test_viewer_cannot_change_any_sharing(shared, owner, collaborator, value, htmx):
    viewer, friend = collaborator(VIEWER), UserFactory()
    collaborator(OWNER)
    make_friends(viewer, owner, friend)

    for target in (viewer, owner, friend):
        assert_refused(viewer, shared, {target: value}, htmx=htmx)


@pytest.mark.parametrize("value", [NOT_SHARED, VIEWER, OWNER])
def test_user_without_access_gets_not_found(shared, owner, value, htmx):
    """Not a refusal: a guessed address does not tell that the object exists."""
    stranger = UserFactory()
    make_friends(stranger, owner)
    before, text = shared.levels(), shared.text()

    for target in (stranger, owner):
        response = save(stranger, shared, {target: value}, htmx=htmx)
        assert response.status_code == 404

    assert shared.levels() == before
    assert shared.text() == text


def test_an_invalid_form_changes_no_sharing(shared, owner, friend, htmx):
    before = shared.levels()

    response = submit(owner, shared.url, {f"permission_{friend.pk}": VIEWER}, htmx=htmx)

    assert response.status_code == (422 if htmx else 200)
    assert response.context["form"].errors
    assert shared.levels() == before


# --- the last owner --------------------------------------------------------------------------


@pytest.mark.parametrize("value", [NOT_SHARED, VIEWER, EDITOR])
def test_the_last_owner_cannot_be_lowered_or_removed(shared, owner, collaborator, value, htmx):
    collaborator(EDITOR)

    assert_refused(owner, shared, {owner: value}, htmx=htmx)


@pytest.mark.parametrize("value", [NOT_SHARED, EDITOR])
def test_an_owner_can_step_down_while_another_remains(shared, owner, collaborator, value, htmx):
    other = collaborator(OWNER)

    assert_saved(save(owner, shared, {owner: value}, htmx=htmx), htmx=htmx)

    assert shared.level(owner) == (PermissionLevel.NONE if value == NOT_SHARED else value)
    assert shared.level(other) == OWNER


@pytest.mark.parametrize("value", [NOT_SHARED, VIEWER])
def test_one_submission_cannot_remove_every_owner(shared, owner, collaborator, value, htmx):
    """Each change is allowed alone; together they would leave no owner, so none is applied."""
    other = collaborator(OWNER)

    assert_refused(owner, shared, {other: value, owner: value}, htmx=htmx)
    assert_refused(owner, shared, {owner: value, other: value}, htmx=htmx)


@pytest.mark.parametrize("value", [NOT_SHARED, EDITOR])
def test_a_deactivated_owner_does_not_let_the_last_active_one_step_down(
    shared, owner, friend, collaborator, value, htmx
):
    deactivate(collaborator(OWNER))

    assert_refused(owner, shared, {owner: value}, htmx=htmx)

    # Another active owner makes it possible
    assert_saved(save(owner, shared, {friend: OWNER}, htmx=htmx), htmx=htmx)
    assert_saved(save(owner, shared, {owner: value}, htmx=htmx), htmx=htmx)
    assert shared.level(owner) == (PermissionLevel.NONE if value == NOT_SHARED else value)


def test_a_deactivated_owner_can_be_removed(shared, owner, collaborator, htmx):
    former_owner = deactivate(collaborator(OWNER))

    assert_saved(save(owner, shared, {former_owner: NOT_SHARED}, htmx=htmx), htmx=htmx)

    assert shared.level(former_owner) == PermissionLevel.NONE
    assert shared.level(owner) == OWNER


# --- whom an object can be shared with -------------------------------------------------------


@pytest.mark.parametrize("value", [VIEWER, EDITOR, OWNER])
def test_owner_cannot_share_with_someone_who_is_not_a_friend(shared, owner, value, htmx):
    assert_refused(owner, shared, {UserFactory(): value}, htmx=htmx)


def test_owner_cannot_raise_a_collaborator_who_is_not_a_friend(shared, owner, collaborator, htmx):
    assert_refused(owner, shared, {collaborator(VIEWER): EDITOR}, htmx=htmx)


@pytest.mark.parametrize("value", [NOT_SHARED, VIEWER])
def test_owner_can_reduce_a_collaborator_who_is_not_a_friend(
    shared, owner, collaborator, value, htmx
):
    former_friend = collaborator(EDITOR)

    assert_saved(save(owner, shared, {former_friend: value}, htmx=htmx), htmx=htmx)

    expected = PermissionLevel.NONE if value == NOT_SHARED else value
    assert shared.level(former_friend) == expected


@in_full_on_one_type(
    "shared",
    "levels",
    [
        {user_id: value}
        for user_id in (UNKNOWN_USER_ID, "abc", "", "-1")
        for value in (NOT_SHARED, VIEWER)
    ],
    sample={UNKNOWN_USER_ID: VIEWER},
)
def test_unknown_or_malformed_user_id_is_refused(shared, owner, levels, htmx):
    assert_refused(owner, shared, levels, htmx=htmx)


@in_full_on_one_type("shared", "value", ["999", "0", "15", "-1", "abc", "20.0"], sample="999")
def test_invalid_level_is_refused(shared, owner, friend, value, htmx):
    assert_refused(owner, shared, {friend: value}, htmx=htmx)


def test_one_refused_change_cancels_the_others(shared, owner, friend, htmx):
    assert_refused(owner, shared, {friend: VIEWER, UserFactory(): VIEWER}, htmx=htmx)


# --- locking ---------------------------------------------------------------------------------


@pytest.mark.skipif(connection.vendor != "postgresql", reason="Row locks need PostgreSQL")
@pytest.mark.parametrize("value", [NOT_SHARED, VIEWER])
def test_permissions_are_checked_and_written_under_the_row_lock(shared, owner, friend, value):
    """Once the object is saved, no permission is read or written before its row is locked."""
    shared.grant(friend, OWNER)  # lowering an owner also counts the owners
    object_table = f'"{shared.obj._meta.db_table}"'
    permission_table = f'"{shared.obj.shared_with.through._meta.db_table}"'

    with CaptureQueriesContext(connection) as captured:
        assert_saved(save(owner, shared, {friend: value}, htmx=False), htmx=False)

    queries = [query["sql"] for query in captured]
    saved = next(i for i, sql in enumerate(queries) if sql.startswith(f"UPDATE {object_table}"))
    after_save = queries[saved + 1 :]
    lock = next(
        i
        for i, sql in enumerate(after_save)
        if "FOR UPDATE" in sql and f"FROM {object_table}" in sql
    )
    write = next(
        i
        for i, sql in enumerate(after_save)
        if sql.startswith(("UPDATE", "DELETE")) and permission_table in sql
    )
    assert lock < write
    assert [sql for sql in after_save[:lock] if permission_table in sql] == []
    checks = [sql for sql in after_save[lock:write] if f"FROM {permission_table}" in sql]
    assert any(f'"user_id" = {owner.pk}' in sql for sql in checks), "the owner's own level"
    assert any(f'"permission_type" = {OWNER}' in sql for sql in checks), "the remaining owners"


# --- what a change also affects --------------------------------------------------------------


def _group_plan(owner) -> Shared:
    plan = RelationFactory(person=None, group=PersonGroupFactory())
    built = _plan()
    built.obj = plan
    built.data.update(recipient=plan.recipient_key, gift=plan.gift_id, event=plan.event_id)
    built.grant(owner, OWNER)
    return built


@pytest.mark.parametrize("for_group", [False, True], ids=["person", "group"])
def test_sharing_a_plan_shares_what_it_shows(owner, friend, for_group, htmx):
    if for_group:
        plan = _group_plan(owner)
    else:
        plan = _plan()
        plan.grant(owner, OWNER)

    assert_saved(save(owner, plan, {friend: EDITOR}, htmx=htmx), htmx=htmx)

    assert [levels.get(friend.pk) for levels in plan.levels()] == [EDITOR] * 4


@pytest.mark.parametrize("attribute", ["gift", "person", "event"])
def test_a_plan_is_not_shared_when_the_owner_cannot_share_what_it_shows(
    owner, friend, attribute, htmx
):
    plan = _plan()
    plan.grant(owner, OWNER)
    PermissionService.create_or_update_permission(
        owner, getattr(plan.obj, attribute), permission_level=EDITOR
    )

    assert_refused(owner, plan, {friend: VIEWER}, htmx=htmx)


def test_losing_access_to_a_plan_releases_its_claim(owner, friend, htmx):
    plan = _plan()
    plan.grant(owner, OWNER)
    plan.grant(friend, EDITOR)
    claim = Relation.objects.filter(pk=plan.obj.pk)
    claim.update(claimed_by=friend, claimed_at=timezone.now())

    assert_saved(save(owner, plan, {friend: VIEWER}, htmx=htmx), htmx=htmx)
    assert claim.get().claimed_by == friend

    assert_saved(save(owner, plan, {friend: NOT_SHARED}, htmx=htmx), htmx=htmx)
    assert claim.get().claimed_by is None
    assert claim.get().claimed_at is None


@pytest.mark.parametrize("inherits", [True, False])
def test_an_owner_of_the_parent_group_counts_only_when_access_is_inherited(owner, inherits, htmx):
    child, parent = _group(), PersonGroupFactory()
    child.grant(owner, OWNER)
    child.obj.parent_groups.add(parent)
    PersonGroupPermission.objects.create(
        user=UserFactory(), group=parent, permission_type=OWNER, inherit_permissions=inherits
    )

    if inherits:
        assert_saved(save(owner, child, {owner: NOT_SHARED}, htmx=htmx), htmx=htmx)
        assert child.level(owner) == PermissionLevel.NONE
    else:
        assert_refused(owner, child, {owner: NOT_SHARED}, htmx=htmx)


def test_an_inherited_level_decides_who_may_share_a_child_group(owner, htmx):
    child, parent = _group(), PersonGroupFactory()
    child.grant(owner, OWNER)
    child.obj.parent_groups.add(parent)
    child.data["parent_groups"] = [parent.pk]
    manager, editor, friend = UserFactory(), UserFactory(), UserFactory()
    make_friends(friend, manager, editor)
    for user, level in ((manager, OWNER), (editor, EDITOR)):
        PersonGroupPermission.objects.create(
            user=user, group=parent, permission_type=level, inherit_permissions=True
        )

    assert_refused(editor, child, {friend: VIEWER}, htmx=htmx)
    assert_saved(save(manager, child, {friend: VIEWER}, htmx=htmx), htmx=htmx)
    assert child.level(friend) == VIEWER


# --- surprise plans --------------------------------------------------------------------------


@pytest.mark.parametrize("level", [VIEWER, EDITOR])
def test_the_recipient_of_a_surprise_cannot_find_it_through_the_form(owner, friend, level, htmx):
    plan = _plan()
    plan.grant(owner, OWNER)
    plan.grant(friend, level)
    Person.objects.filter(pk=plan.obj.person_id).update(account=friend)
    Relation.objects.filter(pk=plan.obj.pk).update(is_surprise=True)
    before, text = plan.levels(), plan.text()

    response = save(friend, plan, {friend: OWNER}, htmx=htmx)

    assert response.status_code == 404
    assert plan.obj.gift.name not in response.content.decode()
    assert plan.levels() == before
    assert plan.text() == text


def test_sharing_a_surprise_with_its_recipient_does_not_show_it_to_them(owner, friend, htmx):
    plan = _plan()
    plan.grant(owner, OWNER)
    plan.data["is_surprise"] = "on"
    Person.objects.filter(pk=plan.obj.person_id).update(account=friend)
    Relation.objects.filter(pk=plan.obj.pk).update(is_surprise=True)

    assert_saved(save(owner, plan, {friend: EDITOR}, htmx=htmx), htmx=htmx)

    assert plan.level(friend) == EDITOR
    assert not Relation.objects.accessible_by(friend).exists()
    recipient = Client()
    recipient.force_login(friend)
    detail = reverse("gift_manager:relation_detail", kwargs={"pk": plan.obj.relation_id})
    assert recipient.get(detail).status_code == 404
    home = recipient.get(reverse("gift_manager:home"))
    assert home.status_code == 200
    assert "will not be able to see" not in home.content.decode()
    assert detail not in home.content.decode()


# --- parameters the edit form does not know ---------------------------------------------------

# Single-change requests that the edit addresses used to answer. ``user_id`` is added to each.
RETIRED_REQUESTS = {
    "permission": {"permission": OWNER},
    "permission_not_shared": {"permission": NOT_SHARED},
    "update_permission": {"update_permission": "1", "permission": OWNER},
    "update_permission_not_shared": {"update_permission": "1", "permission": NOT_SHARED},
    "remove_share": {"remove_share": "1"},
    "share_with": {"share_with": "1", "permission": OWNER},
    "share_with_default_level": {"share_with": "1"},
    "all": {"update_permission": "1", "remove_share": "1", "share_with": "1", "permission": VIEWER},
}
# This name starts like the form's own permission_<user id> fields
RETIRED_LEVEL_REQUESTS = {
    "permission_level": {"permission_level": OWNER},
    "permission_level_not_shared": {"permission_level": NOT_SHARED},
    "all_with_level": {**RETIRED_REQUESTS["all"], "permission_level": VIEWER},
}
ALL_RETIRED_REQUESTS = {**RETIRED_REQUESTS, **RETIRED_LEVEL_REQUESTS}
RETIRED_HEADERS = {
    "normal": {},
    "htmx": {"HX-Request": "true"},
    "ajax": {"X-Permission-Update": "true", "X-Requested-With": "XMLHttpRequest"},
}


@pytest.fixture(params=list(RETIRED_HEADERS))
def retired_post(request):
    """Post to the edit address in one of the ways the retired requests were sent."""
    headers = RETIRED_HEADERS[request.param]
    clients = {}

    def post(user, shared: Shared, data: dict):
        if user not in clients:
            clients[user] = Client()
            clients[user].force_login(user)
        response = clients[user].post(shared.url, data, headers=headers)
        assert response.status_code < 500
        return response

    post.htmx = request.param == "htmx"
    return post


@pytest.fixture
def people(shared, owner, friend, collaborator) -> dict:
    """Two owners, an editor, a viewer and a user without access, all friends of each other.

    An owner could therefore make any of the retired changes: no other rule would refuse them.
    """
    users = {
        "owner": owner,
        "second_owner": collaborator(OWNER),
        "editor": collaborator(EDITOR),
        "viewer": collaborator(VIEWER),
        "outsider": friend,
    }
    for user in users.values():
        make_friends(user, *(other for other in users.values() if other != user))
    return users


@pytest.mark.parametrize(
    ("shared", "name"),
    [("gift", name) for name in ALL_RETIRED_REQUESTS]
    + [(kind, "all_with_level") for kind in OTHER_TYPES],
    indirect=["shared"],
)
def test_retired_requests_change_no_permission(shared, people, retired_post, name):
    before, text = shared.levels(), shared.text()
    invalid = 422 if retired_post.htmx else 200  # the form's own fields are missing
    # The level of the actor is checked before the parameters are read
    expected = {
        "owner": (invalid, ["second_owner", "outsider"]),
        "editor": (invalid, ["owner", "editor", "outsider"]),
        "viewer": (403, ["viewer"]),
        "outsider": (404, ["outsider"]),
    }

    for actor, (status, targets) in expected.items():
        for target in targets:
            data = {**ALL_RETIRED_REQUESTS[name], "user_id": people[target].pk}
            assert retired_post(people[actor], shared, data).status_code == status

    assert shared.levels() == before
    assert shared.text() == text


@pytest.mark.parametrize(
    ("shared", "retired_post", "actor", "name"),
    [("gift", sent, "owner", name) for name in RETIRED_REQUESTS for sent in ("normal", "htmx")]
    + [("gift", sent, "editor", "all") for sent in ("normal", "htmx")]
    + [(kind, "htmx", "owner", "all") for kind in OTHER_TYPES],
    indirect=["shared", "retired_post"],
)
def test_a_valid_form_saves_and_ignores_retired_parameters(
    shared, people, retired_post, actor, name
):
    before = shared.levels()

    for target in ("viewer", "outsider"):
        data = {**shared.data, **RETIRED_REQUESTS[name], "user_id": people[target].pk}
        response = retired_post(people[actor], shared, data)
        assert_saved(response, htmx=retired_post.htmx)

    assert shared.levels() == before
    assert shared.text() == EDITED


def test_the_form_fields_still_apply_next_to_retired_parameters(shared, people, retired_post):
    """The sharing fields decide, not the retired parameters sent with them."""
    data = {
        **shared.data,
        **RETIRED_REQUESTS["update_permission"],
        "user_id": people["viewer"].pk,
        f"permission_{people['outsider'].pk}": VIEWER,
    }

    assert_saved(retired_post(people["owner"], shared, data), htmx=retired_post.htmx)

    assert shared.level(people["outsider"]) == VIEWER
    assert shared.level(people["viewer"]) == VIEWER


@pytest.mark.parametrize(
    ("retired_post", "actor", "name"),
    [
        ("normal", "owner", "permission_level"),
        ("htmx", "owner", "permission_level"),
        ("ajax", "owner", "permission_level"),
        ("ajax", "owner", "permission_level_not_shared"),
        ("normal", "owner", "all_with_level"),
        ("htmx", "owner", "all_with_level"),
        ("normal", "editor", "permission_level"),
    ],
    indirect=["retired_post"],
)
@pytest.mark.parametrize("shared", ["gift"], indirect=True)
def test_a_malformed_sharing_field_name_refuses_the_form(shared, people, retired_post, actor, name):
    """``permission_level`` names no user: the form refuses it rather than guess its meaning."""
    before, text = shared.levels(), shared.text()

    data = {**shared.data, **RETIRED_LEVEL_REQUESTS[name], "user_id": people["viewer"].pk}
    response = retired_post(people[actor], shared, data)

    assert response.status_code == 403
    assert shared.levels() == before
    assert shared.text() == text


# --- the create form -------------------------------------------------------------------------


@dataclass
class NewObject:
    """A create form: a valid submission and the objects it creates."""

    route: str
    model: type
    data: dict

    def created(self):
        return self.model.objects.exclude(pk__in=self.existing)

    def submit(self, user, shares: dict, *, htmx: bool):
        self.existing = list(self.model.objects.values_list("pk", flat=True))
        fields = {
            f"share_with_{getattr(target, 'pk', target)}": value for target, value in shares.items()
        }
        url = reverse(f"gift_manager:{self.route}_create")
        return submit(user, url, {**self.data, **fields}, htmx=htmx)


@pytest.fixture(params=list(BUILDERS))
def new_object(request, owner) -> NewObject:
    if request.param == "plan":
        gift, person = GiftFactory(), PersonFactory()
        for obj in (gift, person):
            PermissionService.create_or_update_permission(owner, obj, permission_level=OWNER)
        status = RelationStatus.objects.get_or_create(status="Idea")[0]
        data = {
            "recipient": f"person:{person.person_id}",
            "gift": gift.pk,
            "status": status.pk,
        }
        return NewObject("relation", Relation, data)
    return {
        "person": NewObject("person", Person, {"first_name": "New", "family_name": "Person"}),
        "group": NewObject("person_group", PersonGroup, {"name": "New group"}),
        "gift": NewObject("gift", Gift, {"name": "New gift"}),
        "tag": NewObject("gift_tag", GiftTag, {"name": "New tag"}),
        "event": NewObject(
            "event",
            Event,
            {"name": "New event", "schedule_type": Event.ScheduleType.UNSCHEDULED},
        ),
    }[request.param]


@pytest.mark.parametrize("value", [VIEWER, EDITOR, OWNER])
def test_a_new_object_is_shared_with_the_chosen_friends_only(
    new_object, owner, friend, value, htmx
):
    not_chosen = UserFactory()
    make_friends(owner, not_chosen)

    response = new_object.submit(owner, {friend: value, not_chosen: ""}, htmx=htmx)

    assert_saved(response, htmx=htmx)
    created = new_object.created().get()
    assert PermissionService.get_permission_map(created) == {owner.pk: OWNER, friend.pk: value}


@in_full_on_one_type(
    "new_object", "target", ["stranger", "self", UNKNOWN_USER_ID, "abc", ""], sample="stranger"
)
def test_a_new_object_is_not_shared_with_anyone_but_a_friend(new_object, owner, target, htmx):
    named = {"stranger": UserFactory(), "self": owner}

    response = new_object.submit(owner, {named.get(target, target): VIEWER}, htmx=htmx)

    assert response.status_code == 403
    assert not new_object.created().exists()


@in_full_on_one_type(
    "new_object", "value", ["999", "0", "15", "-1", "abc", NOT_SHARED], sample="999"
)
def test_a_new_object_is_not_shared_with_an_invalid_level(new_object, owner, friend, value, htmx):
    response = new_object.submit(owner, {friend: value}, htmx=htmx)

    assert response.status_code == 403
    assert not new_object.created().exists()
