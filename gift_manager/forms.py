import contextlib
from collections.abc import Iterator
from datetime import date
from decimal import Decimal

from django import forms
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Model
from django.db.models import Q
from django.db.models import QuerySet
from django.utils import formats
from django.utils import timezone
from django.utils.dates import MONTHS
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy

from .email_encoding import decode_email
from .email_encoding import encode_email
from .gift_plan_dates import OTHER_OCCASION
from .gift_plan_dates import OccasionPage
from .gift_plan_dates import chosen_gift_day
from .gift_plan_dates import chosen_occasion
from .gift_plan_dates import gift_day_distance
from .gift_plan_dates import occasion_choices
from .gift_plan_dates import occasion_page
from .group_hierarchy_service import GroupHierarchyService
from .models import Event
from .models import Gift
from .models import GiftTag
from .models import PermissionLevel
from .models import Person
from .models import PersonGroup
from .models import Profile
from .models import ReceivedGift
from .models import Relation
from .models import Wish
from .name_ordering import by_name
from .person_profile import append_person_provenance_note
from .person_profile import promote_tags_to_person_interests
from .person_profile import promotion_target
from .plan_coordination import can_be_surprise
from .plan_coordination import can_be_surprise_for_owners
from .plan_coordination import default_surprise_for
from .plan_coordination import is_recipient_of_plan
from .services import PermissionService
from .sharing_service import RelationExposureDenied
from .sharing_service import SharingService
from .statuses import TERMINAL_STATUSES
from .statuses import can_rate_status
from .statuses import is_abandoned_status
from .statuses import is_given_status
from .statuses import is_terminal_status
from .validators import parse_day
from .validators import validate_http_url
from .validators import validate_year


class BaseFormMixin:
    """Mixin to apply CSS classes to form fields."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Apply CSS classes to form fields based on the widget type
        for field in self.fields.values():
            if isinstance(field.widget, (forms.TextInput | forms.EmailInput)):
                field.widget.attrs.update({"class": "form-input-text"})
            elif isinstance(field.widget, forms.Textarea):
                field.widget.attrs.update({"class": "form-textarea"})
            elif isinstance(field.widget, forms.DateInput):
                field.widget.attrs.update({"class": "form-date-input", "type": "date"})


def type_filter_select() -> forms.Select:
    """Return the widget of a single choice among the user's own objects (recipient, gift, event).

    The browser lets the user type part of a name to narrow the list (type-filter-select.js). Fixed
    lists (status, priority...) keep a plain select.
    """
    return forms.Select(attrs={"class": "form-select", "data-type-filter": ""})


def link_price_widgets() -> dict:
    """Return the widgets of the optional link and price fields."""
    return {
        "url": forms.URLInput(attrs={"class": "form-input-text", "placeholder": "https://"}),
        "price": forms.NumberInput(
            attrs={"class": "form-input-text", "step": "0.01", "min": "0", "inputmode": "decimal"}
        ),
    }


def _format_price_placeholder(price) -> str:
    return "" if price is None else f"{price:.2f}"


class GiftDefaultsPlaceholderMixin:
    """Show the gift's link and price as placeholders of a gift plan's override fields."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk and self.instance.gift_id:
            self.set_gift_placeholders(self.instance.gift)

    def set_gift_placeholders(self, gift) -> None:
        if gift is None:
            return
        if gift.url:
            self.fields["url"].widget.attrs["placeholder"] = gift.url
        if gift.price is not None:
            self.fields["price"].widget.attrs["placeholder"] = _format_price_placeholder(gift.price)


def build_recipient_choices(user) -> list:
    """Build typed recipient choices for person/group backed gift plans."""
    choices = [("", gettext_lazy("Select a recipient"))]

    if not user or not user.is_authenticated:
        return choices

    persons = Person.objects.accessible_by(user).order_by(
        by_name("family_name"), by_name("first_name")
    )
    groups = PersonGroup.objects.accessible_by(user).order_by(by_name("name"))
    return [*choices, *person_group_choices(persons, groups)]


def person_group_choices(persons, groups) -> list:
    """Typed ``person:<id>`` / ``group:<id>`` choices in a "People" and a "Groups" section.

    Shared by the gift plan recipient selector and the received gift giver selector.
    Empty sections are left out.
    """
    sections = [
        (
            gettext_lazy("People"),
            [(f"person:{person.person_id}", str(person)) for person in persons],
        ),
        (gettext_lazy("Groups"), [(f"group:{group.group_id}", group.name) for group in groups]),
    ]
    return [(label, options) for label, options in sections if options]


def resolve_recipient_choice(
    recipient_value: str, user
) -> tuple[Person | None, PersonGroup | None]:
    """Map a typed recipient value to the accessible (person, group) it designates."""
    if not recipient_value:
        raise forms.ValidationError(gettext_lazy("Select a recipient."))

    recipient_type, separator, object_id = recipient_value.partition(":")
    if separator != ":" or not object_id:
        raise forms.ValidationError(gettext_lazy("Choose a valid recipient."))

    if not user or not user.is_authenticated:
        raise forms.ValidationError(gettext_lazy("Choose a valid recipient."))

    try:
        if recipient_type == "person":
            return Person.objects.accessible_by(user).get(person_id=object_id), None
        if recipient_type == "group":
            return None, PersonGroup.objects.accessible_by(user).get(group_id=object_id)
    except (DjangoValidationError, Person.DoesNotExist, PersonGroup.DoesNotExist, ValueError):
        raise forms.ValidationError(gettext_lazy("Choose a valid recipient.")) from None

    raise forms.ValidationError(gettext_lazy("Choose a valid recipient."))


def apply_recipient_choice(instance: Relation, recipient_value: str, user) -> None:
    """Map a typed recipient value back to the current Relation fields."""
    instance.person, instance.group = resolve_recipient_choice(recipient_value, user)


PERSON_NOTES_MAX_LENGTH = 5000
BIRTHDAY_FIRST_YEAR = 1900
BIRTHDAY_YEAR_PLACEHOLDER = gettext_lazy("Year")


def birthday_field_names() -> list[str]:
    """Return the birthday field names in the order the active locale writes a date.

    The year always comes last. The month comes before the day when the locale's
    "month day" format does (English "F j"), otherwise the day comes first (French "j F").
    """
    month_day = formats.get_format("MONTH_DAY_FORMAT")
    day_position = min((month_day.find(char) for char in "dj" if char in month_day), default=-1)
    month_position = min((month_day.find(char) for char in "FMmn" if char in month_day), default=-1)
    month_first = month_position != -1 and (day_position == -1 or month_position < day_position)
    first, second = (
        ("birthday_month", "birthday_day")
        if month_first
        else (
            "birthday_day",
            "birthday_month",
        )
    )
    return [first, second, "birthday_year"]


def _birthday_select(label, placeholder, choices) -> forms.TypedChoiceField:
    """Return an optional integer select whose first option is the unset placeholder.

    The label stays available to screen readers; sighted users read the placeholder.
    """
    return forms.TypedChoiceField(
        required=False,
        label=label,
        coerce=int,
        empty_value=None,
        choices=[("", placeholder), *choices],
        widget=forms.Select(attrs={"class": "form-select birthday-select"}),
    )


class PersonForm(BaseFormMixin, forms.ModelForm):
    # The birthday is three optional selects (day, month, year); Person.clean() is the
    # source of truth for which combinations are valid.
    birthday_day = _birthday_select(
        gettext_lazy("Day"), gettext_lazy("Day"), [(day, day) for day in range(1, 32)]
    )
    birthday_month = _birthday_select(
        gettext_lazy("Month"), gettext_lazy("Month"), list(MONTHS.items())
    )
    # Choices are built in __init__ so the newest year never goes stale
    birthday_year = _birthday_select(gettext_lazy("Year (optional)"), BIRTHDAY_YEAR_PLACEHOLDER, [])

    # Use a separate field for the decoded email to display properly in the form
    email_address = forms.EmailField(
        required=False,
        label=gettext_lazy("Email address"),
        error_messages={
            "invalid": gettext_lazy("Enter a valid email address."),
        },
    )
    # Declared (not a Meta field) so ModelForm does not blindly .set() memberships:
    # they are saved through GroupHierarchyService, which checks group authority.
    groups = forms.ModelMultipleChoiceField(
        queryset=PersonGroup.objects.none(),
        required=False,
        label=gettext_lazy("Groups"),
    )
    # Declared for the same reason: only the tags the user can access are offered, and the
    # interests they were never offered must survive an edit (see _interest_selection).
    interests = forms.ModelMultipleChoiceField(
        queryset=GiftTag.objects.none(),
        required=False,
        label=gettext_lazy("Interests"),
        help_text=gettext_lazy("Gift tags describing what this person likes."),
    )

    class Meta:
        model = Person
        fields = [
            "first_name",
            "family_name",
            "email_address",
            "birthday_day",
            "birthday_month",
            "birthday_year",
            "notes",
        ]
        labels = {
            "first_name": gettext_lazy("First name"),
            "family_name": gettext_lazy("Family name"),
            "notes": gettext_lazy("Notes"),
        }
        help_texts = {
            "notes": gettext_lazy("Sizes, allergies, things to avoid, ideas mentioned in passing."),
        }
        widgets = {
            "first_name": forms.TextInput(attrs={"rows": 1}),
            "family_name": forms.TextInput(attrs={"rows": 1}),
            "notes": forms.Textarea(attrs={"rows": 4}),
        }

    def __init__(self, *args, **kwargs):
        user = kwargs.pop("user", None)
        super().__init__(*args, **kwargs)
        self.user = None
        if user is not None:
            self.set_user(user)
        self._set_birthday_year_choices()
        # Decode the email address for display in the form
        if self.instance and self.instance.pk:
            self.initial["email_address"] = decode_email(self.instance.email_address)
            self.initial.setdefault("groups", list(self.instance.groups.all()))
            self.initial.setdefault("interests", list(self.instance.interests.all()))

    def _set_birthday_year_choices(self) -> None:
        """Offer the years from now back to 1900, plus a stored year outside that range."""
        years = set(range(BIRTHDAY_FIRST_YEAR, timezone.localdate().year + 1))
        if self.instance.birthday_year is not None:
            years.add(self.instance.birthday_year)  # never drop a value that is already stored
        field = self.fields["birthday_year"]
        field.choices = [
            ("", BIRTHDAY_YEAR_PLACEHOLDER),
            *((year, year) for year in sorted(years, reverse=True)),
        ]

    @property
    def birthday_fields(self) -> list:
        """Return the bound birthday fields in the order of the active locale."""
        return [self[name] for name in birthday_field_names()]

    def set_user(self, user) -> None:
        """Bind the acting user: only groups they can edit are offered as choices."""
        self.user = user
        self.fields["groups"].queryset = _editable_by(
            PersonGroup.objects.accessible_by(user), user
        ).order_by(by_name("name"))
        self.fields["interests"].queryset = GiftTag.objects.accessible_by(user).order_by(
            by_name("name")
        )
        if (
            self.instance
            and self.instance.pk
            and self.instance.account_id is not None
            and self.instance.account_id == user.id
        ):
            self.fields["email_address"].disabled = True
            self.fields["email_address"].help_text = gettext_lazy(
                "Your email address is managed from your profile settings."
            )
            if not self.initial.get("email_address"):
                self.initial["email_address"] = decode_email(user.email) if user.email else ""

    def clean_notes(self):
        notes = self.cleaned_data.get("notes")
        if notes and len(notes) > PERSON_NOTES_MAX_LENGTH:
            raise forms.ValidationError(gettext_lazy("These notes are too long."))
        return notes

    def _interest_selection(self) -> set:
        """Return the interests to store: the selected ones plus those never offered."""
        selected = set(self.cleaned_data.get("interests", []))
        offered = set(self.fields["interests"].queryset)
        current = set(self.instance.interests.all()) if self.instance.pk else set()
        return selected | (current - offered)

    def _group_changes(self) -> tuple[set, set]:
        """Return (add, remove) groups; groups not offered as choices are left untouched."""
        selected = set(self.cleaned_data.get("groups", []))
        offered = set(self.fields["groups"].queryset)
        current = set(self.instance.groups.all()) if self.instance.pk else set()
        return selected - current, (current & offered) - selected

    def clean(self):
        cleaned_data = super().clean()
        if self.user is not None and not self.errors:
            add, remove = self._group_changes()
            try:
                GroupHierarchyService.check_person_group_changes(
                    self.user,
                    self.instance,
                    add=add,
                    remove=remove,
                    person_is_new=self.instance.pk is None,
                )
            except PermissionDenied as error:
                self.add_error("groups", str(error))
        return cleaned_data

    def _save_m2m(self) -> None:
        """Save group memberships and interests.

        ``save(commit=False)`` callers reach this through ``form.save_m2m()`` once the person
        is saved. Both are declared fields, so Django's own many-to-many saving skips them.
        """
        super()._save_m2m()
        if self.user is None:
            return
        add, remove = self._group_changes()
        GroupHierarchyService.change_person_groups(
            self.user, self.instance, add=add, remove=remove, person_is_new=self._person_is_new
        )
        self.instance.interests.set(self._interest_selection())

    def save(self, *, commit=True):  # pylint: disable=arguments-differ
        instance = super().save(commit=False)
        # Encode the email address before saving
        email = self.cleaned_data.get("email_address")
        instance.email_address = encode_email(email)
        # Remembered now: by the time the many-to-many data is saved the person has a pk
        self._person_is_new = instance.pk is None
        if commit:
            with transaction.atomic():
                instance.save()
                self.save_m2m()
        return instance


def _denial(check, user, group, add, remove, group_is_new) -> str | None:
    """Return the denial message if check rejects the changes, else None."""
    try:
        check(user, group, add=add, remove=remove, group_is_new=group_is_new)
    except PermissionDenied as error:
        return str(error)
    return None


def _accessible_or_none(model, user) -> QuerySet:
    """Return the model's objects the user can access, or nothing without an authenticated user."""
    if user is None or not user.is_authenticated:
        return model.objects.none()
    return model.objects.accessible_by(user)


def _editable_by(queryset, user) -> QuerySet:
    """Restrict a queryset to the objects the user can edit."""
    return queryset.filter(pk__in=GroupHierarchyService.editable_pks(user, queryset))


class PersonGroupForm(BaseFormMixin, forms.ModelForm):
    parent_groups = forms.ModelMultipleChoiceField(
        queryset=PersonGroup.objects.none(),
        required=False,
        widget=forms.SelectMultiple(
            attrs={
                "class": "form-select searchable-select",
                "size": "8",
            }
        ),
        label=gettext_lazy("Parent groups"),
        help_text=gettext_lazy("Hold Ctrl/Cmd to select multiple. Use the search box to filter."),
    )

    persons = forms.ModelMultipleChoiceField(
        queryset=Person.objects.none(),
        required=False,
        widget=forms.SelectMultiple(
            attrs={
                "class": "form-select searchable-select",
                "size": "10",
            }
        ),
        label=gettext_lazy("Members"),
        help_text=gettext_lazy("Hold Ctrl/Cmd to select multiple. Use the search box to filter."),
    )

    child_groups = forms.ModelMultipleChoiceField(
        queryset=PersonGroup.objects.none(),
        required=False,
        widget=forms.SelectMultiple(
            attrs={
                "class": "form-select searchable-select",
                "size": "8",
            }
        ),
        label=gettext_lazy("Child groups"),
        help_text=gettext_lazy("Hold Ctrl/Cmd to select multiple. Use the search box to filter."),
    )

    class Meta:
        model = PersonGroup
        # Links are declared above and saved by GroupHierarchyService, not by
        # ModelForm's unconditional many-to-many .set()
        fields = ["name"]
        labels = {
            "name": gettext_lazy("Name"),
        }
        widgets = {
            "name": forms.TextInput(attrs={"rows": 1}),
        }

    def __init__(self, *args, **kwargs):
        # Extract user from kwargs before calling super().__init__
        user = kwargs.pop("user", None)

        super().__init__(*args, **kwargs)
        self.user = user

        if user:
            # Show only groups the user can edit: linking a group changes who can access it
            available_groups = _editable_by(PersonGroup.objects.accessible_by(user), user)
            available_child_groups = _editable_by(PersonGroup.objects.accessible_by(user), user)

            # If editing an existing group, exclude self and descendants to prevent cycles
            # for parent_groups field
            if self.instance and self.instance.pk:
                descendants = self.instance.get_descendants()
                descendant_ids = [self.instance.pk] + [d.pk for d in descendants]
                available_groups = available_groups.exclude(pk__in=descendant_ids)

            self.fields["parent_groups"].queryset = available_groups.order_by(by_name("name"))

            # Logic for child_groups
            # Exclude ancestors (and self) to prevent cycles
            if self.instance and self.instance.pk:
                ancestors = self.instance.get_ancestors()
                ancestor_ids = [self.instance.pk] + [a.pk for a in ancestors]
                available_child_groups = available_child_groups.exclude(pk__in=ancestor_ids)

            self.fields["child_groups"].queryset = available_child_groups.order_by(by_name("name"))

            # Set initial value if editing
            if self.instance and self.instance.pk:
                self.fields["parent_groups"].initial = self.instance.parent_groups.all()
                self.fields["child_groups"].initial = self.instance.child_groups.all()

            # Show only persons accessible by the user
            self.fields["persons"].queryset = _editable_by(
                Person.objects.accessible_by(user), user
            ).order_by(by_name("family_name"), by_name("first_name"))

            # Set initial value if editing
            if self.instance and self.instance.pk:
                self.fields["persons"].initial = self.instance.person_set.all()

    def save(self, *, commit=True):  # pylint: disable=arguments-differ
        """Save the group and update the many-to-many relationships."""
        is_new = self.instance.pk is None
        with transaction.atomic():
            instance = super().save(commit=commit)
            if commit and self.user:
                self._save_relationships(instance, is_new=is_new)

        return instance

    def _relationship_changes(self, instance, *, is_new) -> Iterator[tuple]:
        """Yield (field, check, change, add, remove) for each submitted link field.

        Only links whose other end was offered as a choice are touched, so links
        to objects the user cannot edit survive the save.
        """
        for field, related_name, check, change in (
            (
                "parent_groups",
                "parent_groups",
                GroupHierarchyService.check_parent_changes,
                GroupHierarchyService.change_parents,
            ),
            (
                "child_groups",
                "child_groups",
                GroupHierarchyService.check_child_changes,
                GroupHierarchyService.change_children,
            ),
            (
                "persons",
                "person_set",
                GroupHierarchyService.check_member_changes,
                GroupHierarchyService.change_members,
            ),
        ):
            if field not in self.cleaned_data:
                continue
            selected = set(self.cleaned_data[field])
            offered = set(self.fields[field].queryset)
            current = set() if is_new else set(getattr(instance, related_name).all())
            yield field, check, change, selected - current, (current & offered) - selected

    def _check_relationship_permissions(self) -> None:
        """Report unauthorized link changes as form errors instead of failing on save."""
        if not self.user or self.errors:
            return
        is_new = self.instance.pk is None
        for field, check, _change, add, remove in self._relationship_changes(
            self.instance, is_new=is_new
        ):
            error = _denial(check, self.user, self.instance, add, remove, is_new)
            if error:
                self.add_error(field, error)

    def _save_relationships(self, instance, *, is_new) -> None:
        """Apply the submitted links through the authorization-aware service."""
        for _field, _check, change, add, remove in self._relationship_changes(
            instance, is_new=is_new
        ):
            change(self.user, instance, add=add, remove=remove, group_is_new=is_new)

    def clean_parent_groups(self):
        """Validate that adding parent groups won't create a cycle."""
        parent_groups = self.cleaned_data.get("parent_groups")

        if not self.instance or not self.instance.pk or not parent_groups:
            # For new groups or empty selection, no cycle check needed
            return parent_groups

        for parent in parent_groups:
            if parent.pk == self.instance.pk:
                raise forms.ValidationError(
                    gettext_lazy(
                        "Adding '%(parent)s' as a parent would create a cycle in the group "
                        "hierarchy."
                    )
                    % {"parent": parent.name}
                )

        descendant_ids = {d.pk for d in self.instance.get_descendants()}
        for parent in parent_groups:
            if parent.pk in descendant_ids:
                raise forms.ValidationError(
                    gettext_lazy(
                        "Adding '%(parent)s' as a parent would create a cycle in the group "
                        "hierarchy."
                    )
                    % {"parent": parent.name}
                )

        return parent_groups

    def clean(self):
        cleaned_data = super().clean()
        self._check_relationship_permissions()
        parent_groups = cleaned_data.get("parent_groups", [])
        child_groups = cleaned_data.get("child_groups", [])

        if parent_groups and child_groups:
            # Check for direct intersection: a group cannot be both a parent and a child
            intersection = set(parent_groups).intersection(set(child_groups))
            if intersection:
                names = ", ".join([g.name for g in intersection])
                raise forms.ValidationError(
                    gettext_lazy("The following groups cannot be both parent and child: %(names)s")
                    % {"names": names}
                )

            # Check for deep/indirect cycles via new relationships in a single query:
            # Scenario: Adding Parent P and Child C, where C is already an ancestor of P.
            # This creates G -> C -> ... -> P -> G (Cycle).
            # We need to ensure no selected child is an ancestor of any selected parent.
            parent_subquery_start = (
                parent_groups.order_by().values("pk")
                if isinstance(parent_groups, QuerySet)
                else parent_groups
            )
            child_pks = {c.pk for c in child_groups}
            has_cycle = (
                PersonGroup.objects.filter(pk__in=child_pks)
                .filter(
                    pk__in=PersonGroup.hierarchy_subquery(parent_subquery_start, ancestors=True)
                )
                .exists()
            )

            if has_cycle:
                children_set = set(child_groups)
                for parent in parent_groups:
                    parent_ancestors = set(parent.get_ancestors())
                    cycle_children = children_set.intersection(parent_ancestors)

                    if cycle_children:
                        names = ", ".join([c.name for c in cycle_children])
                        raise forms.ValidationError(
                            gettext_lazy(
                                "Cannot add parent '%(parent)s' and child(ren) '%(children)s' "
                                "simultaneously because the child(ren) are ancestors of the parent "
                                "(Cycle: Group -> Child -> ... -> Parent -> Group)."
                            )
                            % {"parent": parent.name, "children": names}
                        )

        return cleaned_data

    def clean_child_groups(self):
        """Validate that adding child groups won't create a cycle."""
        child_groups = self.cleaned_data.get("child_groups")

        if not self.instance or not self.instance.pk or not child_groups:
            return child_groups

        for child in child_groups:
            if child.pk == self.instance.pk:
                raise forms.ValidationError(gettext_lazy("A group cannot be a child of itself."))

        ancestor_ids = {a.pk for a in self.instance.get_ancestors()}
        for child in child_groups:
            if child.pk in ancestor_ids:
                raise forms.ValidationError(
                    gettext_lazy(
                        "Adding '%(child)s' as a child would create a cycle in the group "
                        "hierarchy (it is already an ancestor)."
                    )
                    % {"child": child.name}
                )

        return child_groups


class PersonGroupAddMultiplePersonsForm(forms.Form):
    persons = forms.ModelMultipleChoiceField(
        queryset=Person.objects.none(),
        widget=forms.CheckboxSelectMultiple,
        label="Persons",
    )

    def __init__(self, *args, **kwargs):
        user = kwargs.pop("user", None)  # Get the user from the kwargs
        group = kwargs.pop("group", None)  # Get the group from the kwargs
        super().__init__(*args, **kwargs)
        self.user = user
        # Filter the persons the user can edit
        if user:
            query = Q(shared_with=user)
            # Filter the persons not in the group if a group is given
            if group:
                query &= ~Q(groups=group)
            self.fields["persons"].queryset = _editable_by(
                Person.objects.filter(query), user
            ).order_by(by_name("family_name"), by_name("first_name"))

    def save(self, group: PersonGroup):
        """Add all selected persons to the group."""
        GroupHierarchyService.change_members(self.user, group, add=self.cleaned_data["persons"])


class PersonGroupAddMultipleChildGroupsForm(forms.Form):
    child_groups = forms.ModelMultipleChoiceField(
        queryset=PersonGroup.objects.none(),
        widget=forms.CheckboxSelectMultiple,
        label=gettext_lazy("Child groups"),
        help_text=gettext_lazy("Select groups to add as children of this group"),
    )

    def __init__(self, *args, **kwargs):
        user = kwargs.pop("user", None)
        parent_group = kwargs.pop("group", None)
        super().__init__(*args, **kwargs)
        self.user = user
        self.parent_group = parent_group

        if user and parent_group:
            # Get all accessible groups
            available_groups = _editable_by(PersonGroup.objects.accessible_by(user), user)

            # Exclude groups that would create cycles:
            # 1. The parent group itself
            # 2. Current children (already added)
            # 3. All ancestors of the parent (would create cycle)
            exclude_ids = [parent_group.pk]

            # Add current children
            exclude_ids.extend([child.pk for child in parent_group.get_children()])

            # Add ancestors (adding them as children would create a cycle)
            exclude_ids.extend([ancestor.pk for ancestor in parent_group.get_ancestors()])

            available_groups = available_groups.exclude(pk__in=exclude_ids)

            self.fields["child_groups"].queryset = available_groups.order_by(by_name("name"))

    def clean(self):
        cleaned_data = super().clean()
        children = cleaned_data.get("child_groups")
        if self.user and self.parent_group and children:
            try:
                GroupHierarchyService.check_child_changes(
                    self.user, self.parent_group, add=children
                )
            except PermissionDenied as error:
                self.add_error("child_groups", str(error))
        return cleaned_data

    def save(self, parent_group: PersonGroup):
        """Add all selected groups as children of the parent group."""
        GroupHierarchyService.change_children(
            self.user, parent_group, add=self.cleaned_data["child_groups"]
        )
        parent_group.save()


# Longest name of a gift created from a gift plan form
NEW_GIFT_NAME_MAX_LENGTH = 150


class SurpriseFieldMixin:
    """Add the ``is_surprise`` checkbox to a gift plan form.

    New plans start with ``default_surprise_for`` the recipient known when the form is built.
    The checkbox is dropped for users who may not change the flag (below editor on an existing
    plan) and where it cannot apply (the recipient is one of the plan's owners); in that last
    case a stored ``True`` is cleared on save whatever was submitted. Must come first in the
    bases; subclasses set ``self.user`` before calling ``super().__init__``.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        user = getattr(self, "user", None)
        editable = bool(user and user.is_authenticated)
        if editable and self.instance.pk:
            editable = PermissionService.get_effective_permission(
                self.instance, user
            ) >= PermissionLevel.EDITOR and can_be_surprise(self.instance)
        elif editable:
            recipient = self._surprise_recipient()
            editable = can_be_surprise_for_owners(recipient, [user.id])
            if editable:
                self.initial.setdefault("is_surprise", default_surprise_for(recipient, user))
        if not editable:
            self.fields.pop("is_surprise", None)

    def _surprise_recipient(self) -> Person | PersonGroup | None:
        """Return the recipient known when a new plan form is built (if any)."""
        try:
            person, group = resolve_recipient_choice(self.initial.get("recipient", ""), self.user)
        except DjangoValidationError:
            return None
        return person or group

    def _surprise_owner_ids(self) -> set[int]:
        """Return the users who own the plan: the creator while the plan is new."""
        if self.instance.pk:
            return PermissionService.owner_user_ids(self.instance)
        return {self.user.id} if self.user and self.user.is_authenticated else set()

    def _post_clean(self) -> None:
        # The instance only carries the submitted recipient once the ModelForm built it
        super()._post_clean()
        if self.errors or not self.instance.is_surprise:
            return
        if not can_be_surprise_for_owners(self.instance.recipient, self._surprise_owner_ids()):
            self.instance.is_surprise = False


class RelationReassignmentMixin:
    """Refuse edits that would show a shared relation's new objects to its audience.

    Other users with access to an existing relation see its gift, recipient and event,
    so changing them goes through the same checks and cascade as sharing (GM-AUD-004).
    Must precede the ModelForm in the bases; subclasses set ``self.user`` before
    calling ``super().__init__``.
    """

    # Form field reporting a change of each relation attribute (a non-field error if absent)
    reassignment_error_fields = {
        "gift": "gift",
        "person": "recipient",
        "group": "recipient",
        "event": "event",
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.previous_related_ids = (
            SharingService.relation_related_ids(self.instance) if self.instance.pk else None
        )

    def _post_clean(self) -> None:
        # The instance only carries every submitted value once the ModelForm built it
        super()._post_clean()
        if self.previous_related_ids is None or self.errors:
            return
        try:
            SharingService.relation_reassignment_grants(
                self.user, self.instance, self.previous_related_ids
            )
        except RelationExposureDenied as exc:
            field = self.reassignment_error_fields.get(exc.attribute)
            self.add_error(field if field in self.fields else None, exc.message)

    def save(self, *, commit=True):  # pylint: disable=arguments-differ
        if not commit or self.previous_related_ids is None:
            return super().save(commit=commit)
        with transaction.atomic():
            SharingService.cascade_relation_reassignment(
                self.user, self.instance, self.previous_related_ids
            )
            return super().save(commit=commit)


class OccasionSelect(forms.Select):
    """List of occasions whose last choice stands for a date typed in without JavaScript."""

    # Shown when the form was sent before there was an occasion to choose
    default: date | None = None

    def value_from_datadict(self, data, files, name):  # noqa: ARG002
        return chosen_occasion(data, name)

    def format_value(self, value):
        chosen = super().format_value(value or self.default)
        offered = {str(choice) for choice, _ in self.choices}
        return chosen if offered.intersection(chosen) else [OTHER_OCCASION]


def follow_new_occasion(form: forms.Form, cleaned_data: dict) -> None:
    """Empty the gift day that was filled in from the previous occasion: saving fills it in again.

    Without JavaScript, that day is sent with the new occasion. The day of a finished plan is a
    fact: it stays.
    """
    if is_terminal_status(cleaned_data.get("status")):
        return
    cleaned_data["gift_date"] = None
    # When the form is refused, it shows the day of the new occasion
    form.data = form.data.copy()
    form.data["gift_date"] = form.offered_occasion
    form.gift_day_distance = ""


class BaseRelationScopedForm(
    SurpriseFieldMixin,
    GiftDefaultsPlaceholderMixin,
    RelationReassignmentMixin,
    BaseFormMixin,
    forms.ModelForm,
):
    """Base form providing shared fields, widgets, and access scoping for gift plans."""

    class Meta:
        model = Relation
        fields = [
            "gift",
            "comment",
            "url",
            "price",
            "event",
            "occasion_date",
            "gift_date",
            "status",
            "is_surprise",
        ]
        widgets = {
            "gift": type_filter_select(),
            "event": type_filter_select(),
            "status": forms.Select(attrs={"class": "form-select"}),
            "comment": forms.Textarea(attrs={"rows": 3}),
            **link_price_widgets(),
            "occasion_date": OccasionSelect(attrs={"class": "form-select"}),
            # ISO format: an <input type="date"> ignores values in the locale's format
            "gift_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        }
        labels = {
            "gift": gettext_lazy("Gift"),
            "comment": gettext_lazy("Comment"),
            "event": gettext_lazy("Event"),
            "status": gettext_lazy("Status"),
            "occasion_date": gettext_lazy("Occasion"),
            "gift_date": gettext_lazy("Gift day"),
            "is_surprise": gettext_lazy("Surprise"),
        }

    def __init__(self, *args, **kwargs):
        self.user = kwargs.pop("user", None)
        super().__init__(*args, **kwargs)
        if "gift" in self.fields:
            self.fields["gift"].queryset = _accessible_or_none(Gift, self.user).order_by(
                by_name("name")
            )
            if not self.instance.pk:
                self._offer_new_gift()
        if "event" in self.fields:
            self.fields["event"].queryset = _accessible_or_none(Event, self.user).order_by(
                by_name("name")
            )
        self._offer_dates()

    def _offer_dates(self) -> None:
        """Offer the occasions of the chosen event, and fill in the dates of an unsent form."""
        event = self._chosen_event()
        field = self.fields["occasion_date"]
        for name in ("occasion_date", "gift_date"):
            self.fields[name].validators.append(validate_year)
        self.offered_occasion = None
        self.gift_day_distance = ""
        choices = []
        if event is not None:
            person = self._chosen_person()
            gift_day = parse_day(self._entered("gift_date"))
            occasion = parse_day(self._entered("occasion_date"))
            # The event may have moved since: the occasion the plan was made for stays
            is_stored = (event.pk, person, occasion) == (
                self.instance.event_id,
                self.instance.person,
                self.instance.occasion_date,
            )
            if occasion is None or not (is_stored or event.is_occasion(person, occasion)):
                occasion = event.default_occasion(person, gift_day)
            if gift_day is None and not is_terminal_status(self.instance.status):
                gift_day = occasion
            if occasion and gift_day:
                self.gift_day_distance = gift_day_distance(event, occasion, gift_day)
            choices = occasion_choices(event, person, occasion)
            self.initial.update(occasion_date=occasion, gift_date=gift_day)
            self.offered_occasion = occasion
        if choices:
            field.widget.choices = choices
            field.widget.default = occasion
        else:
            field.widget = forms.DateInput(format="%Y-%m-%d")
            field.widget.input_type = "hidden"
            # A date typed for the previous event does not count
            field.disabled = self._occasion_is_typed

    def other_occasions(self, day: date | None) -> OccasionPage | None:
        """Return the page of the event's dates around ``day``, by default the chosen occasion."""
        event = self._chosen_event()
        if event is None or self.fields["occasion_date"].widget.is_hidden:
            return None
        return occasion_page(event, self._chosen_person(), day or self.offered_occasion)

    def _entered(self, name: str) -> object:
        """Return the submitted value of a field, or its initial one while nothing is submitted."""
        if not self.is_bound:
            return self.initial.get(name)
        widget = self.fields[name].widget
        return widget.value_from_datadict(self.data, self.files, self.add_prefix(name))

    def _chosen_event(self) -> Event | None:
        try:
            return self.fields["event"].clean(self._entered("event"))
        except DjangoValidationError:
            return None

    def _chosen_person(self) -> Person | None:
        """Return the recipient when it is a person: a birthday is an occasion of a person."""
        try:
            return resolve_recipient_choice(self._entered("recipient") or "", self.user)[0]
        except DjangoValidationError:
            return self.instance.person

    def _offer_new_gift(self) -> None:
        """Let a new plan name a gift that does not exist yet, instead of choosing one."""
        self.fields["gift"].required = False
        self.fields["new_gift_name"] = forms.CharField(
            required=False,
            max_length=NEW_GIFT_NAME_MAX_LENGTH,
            label=gettext_lazy("Or a new gift"),
            help_text=gettext_lazy("Name a gift that is not in your list yet: it is added to it."),
            widget=forms.TextInput(attrs={"class": "form-input-text w-100", "autocomplete": "off"}),
        )

    @property
    def _occasion_is_typed(self) -> bool:
        return self.data.get(self.add_prefix("occasion_date")) == OTHER_OCCASION

    def _check_typed_occasion(self, event: Event | None, day: date | None) -> None:
        """Refuse a typed date that is not one of the event's, and name the closest one."""
        if (
            not self._occasion_is_typed
            or day is None
            or self.fields["occasion_date"].widget.is_hidden
        ):
            return
        person = self._chosen_person()
        if not event.is_occasion(person, day):
            self.add_error(
                "occasion_date",
                gettext("%(event)s is not on this day. The closest date is %(date)s.")
                % {
                    "event": event.name,
                    "date": formats.date_format(event.nearest_occasion(person, day)),
                },
            )

    def clean(self):
        cleaned_data = super().clean()
        self._check_typed_occasion(cleaned_data.get("event"), cleaned_data.get("occasion_date"))
        if chosen_gift_day(self.data):
            self.instance.gift_day_is_chosen = True
        else:
            follow_new_occasion(self, cleaned_data)
        if "new_gift_name" in self.fields:
            name = (cleaned_data.get("new_gift_name") or "").strip()
            cleaned_data["new_gift_name"] = name
            if name and cleaned_data.get("gift"):
                self.add_error(
                    "new_gift_name",
                    gettext("Choose an existing gift or name a new one, not both."),
                )
            elif not name and not cleaned_data.get("gift") and "gift" not in self.errors:
                self.add_error("gift", gettext("Choose a gift or name a new one."))
        return cleaned_data

    def save(self, *, commit=True):  # pylint: disable=arguments-differ
        """Save the plan, creating the gift it names first (owned by the user).

        The gift exists and belongs to the user before the plan is saved, so sharing the new
        plan (``CreatePermissionMixin``) cascades to it like to any gift the user owns.
        """
        name = self.cleaned_data.get("new_gift_name") if "new_gift_name" in self.fields else ""
        # A second save() (after save(commit=False)) must not create the gift twice
        if not name or self.instance.gift_id:
            return super().save(commit=commit)
        with transaction.atomic():
            gift = Gift.objects.create(name=name)
            PermissionService.create_or_update_permission(
                self.user, gift, permission_level=PermissionLevel.OWNER, object_attr="gift"
            )
            self.instance.gift = gift
            return super().save(commit=commit)


class BaseRecipientBoundRelationForm(BaseRelationScopedForm):
    """Base form for gift plans bound to a specific recipient type (person or group)."""

    recipient_param: str
    recipient_model: type[Model]
    recipient_attr: str
    other_recipient_attr: str
    recipient_error_message: str

    def __init__(self, *args, **kwargs):
        self.recipient_id = kwargs.pop(self.recipient_param, None)
        super().__init__(*args, **kwargs)

    @property
    def fixed_recipient_key(self) -> str:
        """Return the typed key of the recipient, which has no field in the form."""
        return f"{self.recipient_attr}:{self.recipient_id}" if self.recipient_id else ""

    def _surprise_recipient(self) -> Model | None:
        if not (self.recipient_id and self.user and self.user.is_authenticated):
            return None
        return (
            self.recipient_model.objects.accessible_by(self.user)
            .filter(**{self.recipient_param: self.recipient_id})
            .first()
        )

    def _chosen_person(self) -> Person | None:
        recipient = self._surprise_recipient()
        return recipient if isinstance(recipient, Person) else None

    def clean(self):
        cleaned_data = super().clean()
        setattr(self.instance, self.other_recipient_attr, None)

        if self.recipient_id:
            try:
                queryset = (
                    self.recipient_model.objects.accessible_by(self.user)
                    if self.user and self.user.is_authenticated
                    else self.recipient_model.objects.none()
                )
                setattr(
                    self.instance,
                    self.recipient_attr,
                    queryset.get(**{self.recipient_param: self.recipient_id}),
                )
            except (DjangoValidationError, self.recipient_model.DoesNotExist):
                raise forms.ValidationError(self.recipient_error_message) from None

        return cleaned_data


class PersonRelationForm(BaseRecipientBoundRelationForm):
    recipient_param = "person_id"
    recipient_model = Person
    recipient_attr = "person"
    other_recipient_attr = "group"
    recipient_error_message = gettext_lazy("The specified person does not exist.")


class PersonGroupRelationForm(BaseRecipientBoundRelationForm):
    recipient_param = "group_id"
    recipient_model = PersonGroup
    recipient_attr = "group"
    other_recipient_attr = "person"
    recipient_error_message = gettext_lazy("The specified person group does not exist.")


class GiftForm(BaseFormMixin, forms.ModelForm):
    class Meta:
        model = Gift
        fields = ["name", "comment", "url", "price", "tags"]
        labels = {
            "name": gettext_lazy("Name"),
            "comment": gettext_lazy("Comment"),
            "tags": gettext_lazy("Tags"),
        }
        widgets = {
            "name": forms.TextInput(attrs={"rows": 1}),
            "comment": forms.Textarea(attrs={"rows": 3}),
            **link_price_widgets(),
        }

    def _save_m2m(self) -> None:
        """Save tags without dropping the ones the user was never offered.

        Views restrict the ``tags`` choices to the tags the user can access; the
        gift's other tags belong to other users and must survive the edit.
        """
        offered = set(self.fields["tags"].queryset)
        hidden = (set(self.instance.tags.all()) - offered) if self.instance.pk else set()
        super()._save_m2m()
        if hidden:
            self.instance.tags.add(*hidden)


class GiftTagForm(BaseFormMixin, forms.ModelForm):
    class Meta:
        model = GiftTag
        fields = ["name", "parent_tags"]
        widgets = {
            "parent_tags": forms.SelectMultiple(attrs={"class": "form-control"}),
        }

    def clean(self):
        cleaned_data = super().clean()
        # If the form is in edit mode, check that the parent tags do not create a cycle
        if self.instance and self.instance.pk:
            for parent in cleaned_data.get("parent_tags", []):
                if self.instance.has_cycle_with(parent):
                    self.add_error(
                        "parent_tags",
                        gettext_lazy(
                            "Adding this parent would create a cycle in the tag hierarchy."
                        ),
                    )
        return cleaned_data


class GiftRelationForm(BaseRelationScopedForm):
    recipient = forms.ChoiceField(
        label=gettext_lazy("Recipient"),
        required=True,
        widget=type_filter_select(),
        help_text=gettext_lazy("Choose the person or group this gift plan is for."),
    )

    class Meta(BaseRelationScopedForm.Meta):
        fields = [
            "recipient",
            "comment",
            "url",
            "price",
            "event",
            "occasion_date",
            "gift_date",
            "status",
            "is_surprise",
        ]

    def __init__(self, *args, **kwargs):
        self.gift_id = kwargs.pop("gift_id", None)
        super().__init__(*args, **kwargs)
        self.fields["recipient"].choices = build_recipient_choices(self.user)
        if self.instance and self.instance.pk:
            self.initial["recipient"] = self.instance.recipient_key
        if self.gift_id and self.user and self.user.is_authenticated:
            with contextlib.suppress(DjangoValidationError):
                self.set_gift_placeholders(
                    Gift.objects.accessible_by(self.user).filter(gift_id=self.gift_id).first()
                )

    def clean(self):
        """Validate and map the typed recipient choice to person/group fields."""
        cleaned_data = super().clean()
        try:
            apply_recipient_choice(self.instance, cleaned_data.get("recipient"), self.user)
        except forms.ValidationError as exc:
            self.add_error("recipient", exc)

        # Set the gift from the gift_id parameter
        if self.gift_id:
            try:
                queryset = (
                    Gift.objects.accessible_by(self.user)
                    if self.user and self.user.is_authenticated
                    else Gift.objects.none()
                )
                self.instance.gift = queryset.get(gift_id=self.gift_id)
            except (DjangoValidationError, Gift.DoesNotExist):
                raise forms.ValidationError(
                    gettext_lazy("The specified gift does not exist.")
                ) from None

        return cleaned_data


class EventForm(BaseFormMixin, forms.ModelForm):
    class Meta:
        model = Event
        fields = ["name", "comment", "schedule_type", "date", "recurrence"]
        widgets = {
            "name": forms.TextInput(attrs={"rows": 1}),
            "comment": forms.Textarea(attrs={"rows": 3}),
            "schedule_type": forms.RadioSelect,
            "date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        }
        labels = {
            "name": gettext_lazy("Name"),
            "comment": gettext_lazy("Comment"),
            "schedule_type": gettext_lazy("Schedule"),
            "date": gettext_lazy("Date"),
            "recurrence": gettext_lazy("Recurrence"),
        }
        help_texts = {
            "date": gettext_lazy(
                "Use the event date for one-time events, or the typical date for repeating events."
            ),
        }

    def clean(self):
        """Normalize event schedule fields.

        Missing dates and recurrences are reported by ``Event.clean``, which model form
        validation runs next.
        """
        cleaned_data = super().clean()
        schedule_type = cleaned_data.get("schedule_type")

        if schedule_type == Event.ScheduleType.UNSCHEDULED:
            cleaned_data["date"] = None
            cleaned_data["recurrence"] = None
        elif schedule_type == Event.ScheduleType.ONE_TIME:
            cleaned_data["recurrence"] = None
        elif schedule_type != Event.ScheduleType.RECURRING:
            self.add_error("schedule_type", gettext_lazy("Choose a valid schedule."))
        return cleaned_data


REACTION_RATING_CHOICES = [(rating, str(rating)) for rating in range(1, 6)]
REACTION_FIELD_NAMES = ("reaction_rating", "reaction_note")
REACTION_NOTE_MAX_LENGTH = 1000


def build_reaction_rating_field() -> forms.TypedChoiceField:
    """Return the optional 1-5 rating field shared by the reaction forms."""
    return forms.TypedChoiceField(
        label=gettext_lazy("Rating"),
        choices=REACTION_RATING_CHOICES,
        coerce=int,
        empty_value=None,
        required=False,
        widget=forms.RadioSelect,
    )


def build_reaction_note_field() -> forms.CharField:
    """Return the optional reaction note field shared by the reaction forms."""
    return forms.CharField(
        label=gettext_lazy("Note"),
        required=False,
        max_length=REACTION_NOTE_MAX_LENGTH,
        widget=forms.Textarea(attrs={"rows": 3}),
    )


def _reaction_field_omitted(form, name: str) -> bool:
    """Return whether a reaction field was left out of the submitted data."""
    return form.fields[name].widget.value_omitted_from_data(
        form.data, form.files, form.add_prefix(name)
    )


class RelationReactionForm(BaseFormMixin, forms.ModelForm):
    """Rate how a recipient reacted to (or would have liked) a gift plan.

    The panel opens when a plan is marked as given: the day it was given can be corrected there.
    """

    reaction_rating = build_reaction_rating_field()
    reaction_note = build_reaction_note_field()

    class Meta:
        model = Relation
        fields = ["gift_date", *REACTION_FIELD_NAMES]
        labels = {"gift_date": gettext_lazy("Given on")}
        widgets = {"gift_date": BaseRelationScopedForm.Meta.widgets["gift_date"]}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if is_given_status(self.instance.status):
            self.fields["gift_date"].validators.append(validate_year)
        else:
            del self.fields["gift_date"]

    def clean(self):
        """Leave stored values untouched for fields the client did not submit."""
        cleaned_data = super().clean()
        for name in self.fields:
            if _reaction_field_omitted(self, name):
                cleaned_data.pop(name, None)
        return cleaned_data


class RelationGiftDayForm(BaseFormMixin, forms.ModelForm):
    """Change the gift day of a plan, whatever its occasion."""

    class Meta:
        model = Relation
        fields = ["gift_date"]
        labels = BaseRelationScopedForm.Meta.labels
        widgets = BaseRelationScopedForm.Meta.widgets

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["gift_date"].required = True
        self.fields["gift_date"].validators.append(validate_year)


class RelationOccasionForm(RelationReassignmentMixin, BaseFormMixin, forms.ModelForm):
    """Change the event a plan is for and which of its dates: ``Relation.save`` moves the day."""

    class Meta:
        model = Relation
        fields = ["event", "occasion_date"]
        widgets = BaseRelationScopedForm.Meta.widgets

    def __init__(self, *args, **kwargs):
        self.user = kwargs.pop("user")
        super().__init__(*args, **kwargs)
        self.fields["event"].queryset = _accessible_or_none(Event, self.user)
        self.fields["event"].required = True
        self.fields["occasion_date"].validators.append(validate_year)


class RelationForm(BaseRelationScopedForm):
    recipient = forms.ChoiceField(
        label=gettext_lazy("Recipient"),
        required=True,
        widget=type_filter_select(),
        help_text=gettext_lazy("Choose the person or group this gift plan is for."),
    )
    reaction_rating = build_reaction_rating_field()
    reaction_note = build_reaction_note_field()

    class Meta(BaseRelationScopedForm.Meta):
        fields = [
            "recipient",
            *BaseRelationScopedForm.Meta.fields,
            *REACTION_FIELD_NAMES,
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["recipient"].choices = build_recipient_choices(self.user)
        if self.instance and self.instance.pk:
            self.initial["recipient"] = self.instance.recipient_key
        self.rateable_status_ids = {str(status) for status in TERMINAL_STATUSES}
        self.fields["status"].widget.attrs["data-rateable-statuses"] = ",".join(
            sorted(self.rateable_status_ids)
        )
        target = (
            promotion_target(self.user, self.instance)
            if (self.instance and self.instance.pk)
            else None
        )
        if target:
            self.fields["promote_notes_to_profile"] = forms.BooleanField(
                required=False,
                label=gettext_lazy("Add reaction note to recipient's profile notes"),
                widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
            )
            self.fields["promote_tags_to_profile"] = forms.BooleanField(
                required=False,
                label=gettext_lazy("Add gift's tags to recipient's interests"),
                widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
            )

    @property
    def reaction_section_visible(self) -> bool:
        """Return whether the current status can carry a reaction rating."""
        return str(self["status"].value()) in self.rateable_status_ids

    def clean(self):
        """Validate and map the typed recipient choice to person/group fields."""
        cleaned_data = super().clean()
        try:
            apply_recipient_choice(self.instance, cleaned_data.get("recipient"), self.user)
        except forms.ValidationError as exc:
            self.add_error("recipient", exc)

        self._discard_inapplicable_reaction(cleaned_data)
        return cleaned_data

    def _discard_inapplicable_reaction(self, cleaned_data) -> None:
        """Leave the stored reaction untouched unless it applies to the submitted status."""
        rating_applies = can_rate_status(cleaned_data.get("status"))
        for name in REACTION_FIELD_NAMES:
            if not rating_applies or _reaction_field_omitted(self, name):
                cleaned_data.pop(name, None)

    def save(self, *, commit=True):
        instance = super().save(commit=commit)
        if commit:
            target = promotion_target(self.user, instance)
            if target:
                if self.cleaned_data.get("promote_notes_to_profile"):
                    reaction_note = (instance.reaction_note or "").strip()
                    if reaction_note:
                        source_label = (
                            gettext("Abandoned gift plan")
                            if is_abandoned_status(instance.status)
                            else gettext("Gift plan")
                        )
                        item_name = instance.gift.name if instance.gift else ""
                        append_person_provenance_note(
                            target,
                            source_label=source_label,
                            item_name=item_name,
                            text=reaction_note,
                        )
                if self.cleaned_data.get("promote_tags_to_profile") and instance.gift:
                    promote_tags_to_person_interests(
                        target,
                        instance.gift.tags.all(),
                        self.user,
                    )
        return instance


class ReminderPreferencesForm(forms.ModelForm):
    """Reminder email and language preferences of a user profile."""

    class Meta:
        model = Profile
        fields = [
            "preferred_language",
            "digest_frequency",
            "digest_lookahead_days",
            "currency",
            "ai_share_person_notes",
        ]
        widgets = {
            "preferred_language": forms.Select(attrs={"class": "form-select"}),
            "digest_frequency": forms.Select(attrs={"class": "form-select"}),
            "digest_lookahead_days": forms.Select(attrs={"class": "form-select"}),
            "currency": forms.Select(attrs={"class": "form-select"}),
            "ai_share_person_notes": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Forms posted without a currency keep the stored one
        self.fields["currency"].required = False
        # An empty language means "the site language"; say so instead of the default dashes
        language_field = self.fields["preferred_language"]
        language_field.choices = [("", gettext_lazy("Default")), *language_field.choices[1:]]

    def clean_currency(self) -> str:
        return self.cleaned_data.get("currency") or self.instance.currency


class InvitationForm(forms.Form):
    """Form used to invite someone by email address.

    Rules that depend on the sender (self-invite, existing friend, rate limit) are
    enforced by the view, which adds the matching errors to this form.
    """

    recipient_email = forms.EmailField(
        label=gettext_lazy("Recipient email"),
        error_messages={"invalid": gettext_lazy("Enter a valid email address.")},
        widget=forms.EmailInput(
            attrs={"class": "form-control", "autocomplete": "off", "autofocus": True}
        ),
    )
    person = forms.UUIDField(required=False, widget=forms.HiddenInput())

    def clean_recipient_email(self):
        """Normalize the address so pending invitations can be matched."""
        return self.cleaned_data["recipient_email"].casefold()


class ProfilePreferencesForm(forms.ModelForm):
    """Self-declared profile preferences and AI consent."""

    public_interests = forms.ModelMultipleChoiceField(
        queryset=GiftTag.objects.filter(is_public=True).order_by(by_name("name")),
        required=False,
        widget=forms.SelectMultiple(attrs={"class": "form-select", "size": "6"}),
        label=gettext_lazy("Public interests"),
        help_text=gettext_lazy("Select public tags describing topics and hobbies you enjoy."),
    )

    class Meta:
        model = Profile
        fields = [
            "preferences_notes",
            "avoid_notes",
            "public_interests",
            "ai_share_self_profile",
        ]
        widgets = {
            "preferences_notes": forms.Textarea(
                attrs={
                    "class": "form-textarea",
                    "rows": 3,
                    "placeholder": gettext_lazy(
                        "Clothing sizes, shoe size, favorite colors, preferred brands..."
                    ),
                }
            ),
            "avoid_notes": forms.Textarea(
                attrs={
                    "class": "form-textarea",
                    "rows": 3,
                    "placeholder": gettext_lazy(
                        "Allergies, dislikes, formats to avoid (e.g. no physical books)..."
                    ),
                }
            ),
            "ai_share_self_profile": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }


class WishForm(forms.ModelForm):
    """Form to create or update a personal wish."""

    class Meta:
        model = Wish
        fields = [
            "title",
            "url",
            "price_hint",
            "priority",
            "notes",
        ]
        widgets = {
            "title": forms.TextInput(
                attrs={
                    "class": "form-input-text",
                    "placeholder": gettext_lazy("What would you love to receive?"),
                }
            ),
            "url": forms.URLInput(
                attrs={
                    "class": "form-input-text",
                    "placeholder": "https://...",
                }
            ),
            "price_hint": forms.NumberInput(
                attrs={
                    "class": "form-input-text",
                    "step": "0.01",
                    "min": "0",
                    "placeholder": "0.00",
                    "inputmode": "decimal",
                }
            ),
            "priority": forms.Select(attrs={"class": "form-select"}),
            "notes": forms.Textarea(
                attrs={
                    "class": "form-textarea",
                    "rows": 3,
                    "placeholder": gettext_lazy("Sizes, colors, specifications or alternatives..."),
                }
            ),
        }


def get_eligible_collaborators(relation: Relation) -> QuerySet[User]:
    """Return users with >= VIEWER access on relation, excluding recipient and contributors."""
    if not relation or not relation.pk:
        return User.objects.none()

    perm_user_ids = {
        uid
        for uid, lvl in PermissionService.get_permission_map(relation).items()
        if lvl >= PermissionLevel.VIEWER
    }

    existing_contributor_user_ids = set(
        relation.contributions.filter(user__isnull=False).values_list("user_id", flat=True)
    )
    perm_user_ids -= existing_contributor_user_ids

    if relation.person_id:
        recip_id = relation.person.account_id
        eligible_user_ids = [uid for uid in perm_user_ids if uid != recip_id]
    elif relation.group_id:
        member_account_ids = set(
            relation.group.get_all_members(include_nested=True)
            .filter(account__isnull=False)
            .values_list("account_id", flat=True)
        )
        perm_map = PermissionService.get_permission_map(relation)
        eligible_user_ids = [
            uid
            for uid in perm_user_ids
            if uid not in member_account_ids or perm_map.get(uid, 0) >= PermissionLevel.OWNER
        ]
    else:
        eligible_user_ids = list(perm_user_ids)
    return User.objects.filter(pk__in=eligible_user_ids).order_by(by_name("username"))


class GroupGiftContributorForm(forms.Form):
    """Form to add a contributor to a group gift (collaborator or external name)."""

    user = forms.ModelChoiceField(
        queryset=User.objects.none(),
        required=False,
        empty_label=gettext_lazy("— Choose collaborator —"),
        widget=forms.Select(attrs={"class": "form-select", "id": "gg-contributor-user"}),
    )
    name = forms.CharField(
        max_length=150,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-input-text",
                "placeholder": gettext_lazy("e.g. Uncle Bob"),
                "id": "gg-contributor-name",
            }
        ),
    )
    amount = forms.DecimalField(
        required=False,
        min_value=Decimal("0.00"),
        decimal_places=2,
        max_digits=10,
        widget=forms.NumberInput(
            attrs={
                "class": "form-input-text",
                "step": "0.01",
                "min": "0",
                "placeholder": "0.00",
                "inputmode": "decimal",
                "id": "gg-contributor-amount",
            }
        ),
    )

    def __init__(self, *args, relation=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.relation = relation
        if relation:
            self.fields["user"].queryset = get_eligible_collaborators(relation)

    def clean(self):
        cleaned_data = super().clean()
        user = cleaned_data.get("user")
        name = (cleaned_data.get("name") or "").strip()
        amount = cleaned_data.get("amount")

        if user and name:
            raise DjangoValidationError(
                gettext("Choose a collaborator or enter an external name, not both.")
            )
        if not user and not name:
            raise DjangoValidationError(gettext("Choose a collaborator or enter an external name."))

        if user and self.relation:
            if is_recipient_of_plan(self.relation, user):
                raise DjangoValidationError(
                    gettext("The recipient cannot be a contributor to their own gift.")
                )
            if self.relation.contributions.filter(user=user).exists():
                raise DjangoValidationError(gettext("This user is already a contributor."))

        if not amount:
            cleaned_data["amount"] = Decimal("0.00")

        cleaned_data["name"] = name
        return cleaned_data


class GroupGiftCustomAmountForm(forms.Form):
    """Form to update custom contribution share amount."""

    amount = forms.DecimalField(
        required=True,
        min_value=Decimal("0.00"),
        decimal_places=2,
        max_digits=10,
        widget=forms.NumberInput(
            attrs={
                "class": "form-input-text",
                "step": "0.01",
                "min": "0",
                "inputmode": "decimal",
            }
        ),
    )


GIFT_MODE_NEW = "new"
GIFT_MODE_WISH = "wish"
GIVER_MODE_CONTACTS = "contacts"
GIVER_MODE_OTHER = "other"
OCCASION_MODE_EVENT = "event"
OCCASION_MODE_OTHER = "other"


# Received dates accept any day; the form only warns about a future one (form-initializer.js)
FUTURE_DATE_WARNING = gettext_lazy("This date is in the future.")


class ReceivedGiftForm(BaseFormMixin, forms.ModelForm):
    """Form to create and update a received gift.

    The gift is either new (``title`` and ``url`` typed) or a fulfilled ``wish`` (its title and
    link are copied), the giver either known people/groups (``givers``) or a free-text name
    (``giver_label``), and the occasion either a known ``event`` or a free-text
    ``occasion_text``. A radio per pair (``gift_mode``, ``giver_mode``, ``occasion_mode``)
    picks the side that is kept; the other side is cleared.
    """

    reaction_rating = build_reaction_rating_field()
    reaction_note = build_reaction_note_field()

    gift_mode = forms.ChoiceField(
        label=gettext_lazy("What did you receive?"),
        choices=[
            (GIFT_MODE_NEW, gettext_lazy("New gift")),
            (GIFT_MODE_WISH, gettext_lazy("Fulfilled wish")),
        ],
        required=False,
        widget=forms.RadioSelect,
    )
    giver_mode = forms.ChoiceField(
        label=gettext_lazy("Who gave this gift?"),
        choices=[
            (GIVER_MODE_CONTACTS, gettext_lazy("People or groups")),
            (GIVER_MODE_OTHER, gettext_lazy("Someone else")),
        ],
        required=False,
        widget=forms.RadioSelect,
    )
    givers = forms.MultipleChoiceField(
        label=gettext_lazy("Givers"),
        required=False,
        widget=forms.CheckboxSelectMultiple(attrs={"class": "form-check-input"}),
    )
    occasion_mode = forms.ChoiceField(
        label=gettext_lazy("Occasion"),
        choices=[
            (OCCASION_MODE_EVENT, gettext_lazy("Event")),
            (OCCASION_MODE_OTHER, gettext_lazy("Other occasion")),
        ],
        required=False,
        widget=forms.RadioSelect,
    )

    class Meta:
        model = ReceivedGift
        fields = [
            "title",
            "description",
            "url",
            "received_on",
            "occasion_text",
            "event",
            "giver_label",
            "reaction_rating",
            "reaction_note",
            "thank_you_sent",
            "wish",
            "fulfills_wish",
        ]
        widgets = {
            "title": forms.TextInput(
                attrs={"placeholder": gettext_lazy("e.g. Wireless Headphones")}
            ),
            "description": forms.Textarea(attrs={"rows": 3}),
            "url": forms.URLInput(attrs={"class": "form-input-text", "placeholder": "https://"}),
            "received_on": forms.DateInput(
                attrs={"type": "date", "data-future-date-warning": FUTURE_DATE_WARNING},
                format="%Y-%m-%d",
            ),
            "event": forms.Select(attrs={"class": "form-select"}),
            "wish": forms.Select(attrs={"class": "form-select"}),
            "occasion_text": forms.TextInput(
                attrs={"placeholder": gettext_lazy("e.g. Birthday, Christmas, Housewarming")}
            ),
            "giver_label": forms.TextInput(
                attrs={"placeholder": gettext_lazy("e.g. Aunt Marie and Uncle Paul")}
            ),
            "fulfills_wish": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }
        labels = {
            "giver_label": gettext_lazy("Giver name"),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        authenticated = bool(user and user.is_authenticated)
        if authenticated:
            events = Event.objects.accessible_by(user)
            if self.instance.pk and self.instance.event_id:
                # The event stays selectable after its sharing was revoked: saving keeps it
                events = Event.objects.filter(
                    Q(pk__in=events.values("pk")) | Q(pk=self.instance.event_id)
                )
            self.fields["event"].queryset = events.order_by(by_name("name"))
            wish_qs = Wish.objects.for_wisher(user).filter(is_archived=False)
            if self.instance.pk and self.instance.wish_id:
                wish_qs = Wish.objects.filter(
                    Q(pk__in=wish_qs.values("pk")) | Q(pk=self.instance.wish_id)
                )
            self.fields["wish"].queryset = wish_qs.order_by(by_name("title"))
        else:
            self.fields["event"].queryset = Event.objects.none()
            self.fields["wish"].queryset = Wish.objects.none()

        # Required in "new gift" mode only (checked in clean). The asterisk is kept, but not the
        # HTML attribute: it would block submitting in wish mode, where the input is hidden.
        self.fields["title"].required = False
        self.title_required = True
        # The wishes are all the user's own: show their title without the owner's username
        self.fields["wish"].label_from_instance = lambda wish: wish.title

        self._init_gift()
        self._init_givers(authenticated=authenticated)
        self._init_occasion()

    def _init_gift(self) -> None:
        self.wish_choices_available = self.fields["wish"].queryset.exists()
        has_wish = bool(self.instance.wish_id if self.instance.pk else self.initial.get("wish"))
        mode = GIFT_MODE_WISH if self.wish_choices_available and has_wish else GIFT_MODE_NEW
        self.initial.setdefault("gift_mode", mode)

    def _init_givers(self, *, authenticated: bool) -> None:
        """Offer accessible people and groups, plus the gift's current givers."""
        persons = (
            list(
                Person.objects.accessible_by(self.user).order_by(
                    by_name("family_name"), by_name("first_name")
                )
            )
            if authenticated
            else []
        )
        groups = (
            list(PersonGroup.objects.accessible_by(self.user).order_by(by_name("name")))
            if authenticated
            else []
        )
        current = []
        if self.instance.pk:
            # A giver stays selectable after its sharing was revoked: saving keeps it
            current_persons = list(self.instance.giver_persons.all())
            current_groups = list(self.instance.giver_groups.all())
            persons += [p for p in current_persons if p not in persons]
            groups += [g for g in current_groups if g not in groups]
            current = [f"person:{p.person_id}" for p in current_persons] + [
                f"group:{g.group_id}" for g in current_groups
            ]
            self.initial.setdefault("givers", current)

        self.giver_objects = {f"person:{p.person_id}": p for p in persons} | {
            f"group:{g.group_id}": g for g in groups
        }
        self._giver_person_count = len(persons)
        self.fields["givers"].choices = person_group_choices(persons, groups)
        self.giver_contacts_available = bool(self.giver_objects)
        self._init_snapshot_givers()

        if not self.giver_contacts_available or (
            self.instance.pk and not current and self.instance.giver_label
        ):
            mode = GIVER_MODE_OTHER
        else:
            mode = self.initial.get("giver_mode", GIVER_MODE_CONTACTS)
        self.initial["giver_mode"] = mode

    def _init_snapshot_givers(self) -> None:
        """Summarise the plan owners kept on a revealed gift; they count as its givers."""
        from gift_manager.received_gifts import annotate_snapshot_givers  # noqa: PLC0415
        from gift_manager.received_gifts import snapshot_givers_summary  # noqa: PLC0415

        self.has_snapshot_givers = bool(
            self.instance.pk and self.user and self.instance.giver_accounts.exists()
        )
        self.snapshot_givers_summary = ""
        if self.has_snapshot_givers:
            # A free-text giver only replaces the display: the hint still lists the plan givers
            annotate_snapshot_givers(self.user, [self.instance], ignore_label=True)
            self.snapshot_givers_summary = snapshot_givers_summary(self.instance)

    def _init_occasion(self) -> None:
        self.event_choices_available = self.fields["event"].queryset.exists()
        free_text_only = not self.event_choices_available
        saved_as_text = bool(
            self.instance.pk and not self.instance.event_id and self.instance.occasion_text
        )
        mode = OCCASION_MODE_OTHER if free_text_only or saved_as_text else OCCASION_MODE_EVENT
        self.initial.setdefault("occasion_mode", mode)

    @property
    def giver_sections(self) -> list:
        """The giver checkboxes split into their "People" and "Groups" sections."""
        options = list(self["givers"])
        count = self._giver_person_count
        sections = [(gettext("People"), options[:count]), (gettext("Groups"), options[count:])]
        return [(label, section) for label, section in sections if section]

    def clean(self):
        cleaned_data = super().clean()
        self._clean_gift(cleaned_data)
        self._clean_givers(cleaned_data)
        self._clean_occasion(cleaned_data)

        user = self.user
        if user:
            event = cleaned_data.get("event")
            if (
                event
                and event.pk != self.instance.event_id
                and not Event.objects.accessible_by(user).filter(pk=event.pk).exists()
            ):
                self.add_error("event", gettext("You do not have access to this event."))

            wish = cleaned_data.get("wish")
            if (
                wish
                and wish.pk != self.instance.wish_id
                and (wish.wisher_id != user.pk or wish.is_deleted_by_wisher)
            ):
                self.add_error("wish", gettext("Invalid wish selection."))

        return cleaned_data

    def _clean_gift(self, cleaned_data) -> None:
        """Keep only the side of the gift choice selected by ``gift_mode``."""
        mode = cleaned_data.get("gift_mode")
        wish = cleaned_data.get("wish")
        if mode == GIFT_MODE_WISH:
            self._errors.pop("title", None)
            self._errors.pop("url", None)
            if wish:
                # Also set on the instance: construct_instance skips an omitted url (it has a
                # model default), which would keep a stale link
                cleaned_data["title"] = self.instance.title = wish.title
                cleaned_data["url"] = self.instance.url = wish.url or ""
            elif "wish" in cleaned_data:
                self.add_error("wish", gettext("Select a wish."))
            return
        # The checkbox only counts on the wish side; older clients do not post it at all
        cleaned_data["fulfills_wish"] = True
        if mode == GIFT_MODE_NEW:
            self._errors.pop("wish", None)
            cleaned_data["wish"] = None
        if not (cleaned_data.get("title") or "").strip() and "title" in cleaned_data:
            self.add_error("title", forms.Field.default_error_messages["required"])

    def _clean_givers(self, cleaned_data) -> None:
        """Keep only the side of the giver choice selected by ``giver_mode``."""
        givers = cleaned_data.get("givers") or []
        label = (cleaned_data.get("giver_label") or "").strip()
        mode = cleaned_data.get("giver_mode")
        if mode not in {GIVER_MODE_CONTACTS, GIVER_MODE_OTHER}:
            # Not posted: infer it from what is filled
            mode = GIVER_MODE_CONTACTS if givers else GIVER_MODE_OTHER if label else None
        if mode is None:
            if self.has_snapshot_givers:
                return
            if "givers" in cleaned_data:  # an invalid choice already reported its own error
                raise DjangoValidationError(
                    gettext(
                        "Please specify who gave this gift (a person, a group, or an external "
                        "name)."
                    )
                )
            return

        cleaned_data["giver_mode"] = mode
        if mode == GIVER_MODE_CONTACTS:
            self._errors.pop("giver_label", None)
            cleaned_data["giver_label"] = ""
            if not givers and "givers" in cleaned_data and not self.has_snapshot_givers:
                self.add_error("givers", gettext("Select at least one person or group."))
        else:
            self._errors.pop("givers", None)
            cleaned_data["givers"] = []
            cleaned_data["giver_label"] = label
            # Without contacts, "other" is the only (hidden) mode: a revealed gift keeps its
            # plan givers, so a name is only needed when the user chose "Someone else"
            name_optional = self.has_snapshot_givers and not self.giver_contacts_available
            if not label and "giver_label" in cleaned_data and not name_optional:
                self.add_error("giver_label", gettext("Enter who gave this gift."))

    def _clean_occasion(self, cleaned_data) -> None:
        """Keep only the side of the occasion choice selected by ``occasion_mode``."""
        mode = cleaned_data.get("occasion_mode")
        if mode == OCCASION_MODE_EVENT:
            self._errors.pop("occasion_text", None)
            cleaned_data["occasion_text"] = ""
        elif mode == OCCASION_MODE_OTHER:
            self._errors.pop("event", None)
            cleaned_data["event"] = None

    def _save_m2m(self) -> None:
        super()._save_m2m()
        selected = [self.giver_objects[value] for value in self.cleaned_data.get("givers", [])]
        selected_persons = [obj for obj in selected if isinstance(obj, Person)]
        # Unticking a contact means that person did not give it; a free-text giver only
        # replaces the display, so the plan givers are kept (regift warnings, AI context)
        removed_accounts = (
            {
                person.account_id
                for person in self.instance.giver_persons.all()
                if person.account_id and person not in selected_persons
            }
            if self.cleaned_data.get("giver_mode") == GIVER_MODE_CONTACTS
            else set()
        )
        self.instance.giver_persons.set(selected_persons)
        self.instance.giver_groups.set([obj for obj in selected if isinstance(obj, PersonGroup)])
        if removed_accounts:
            # A revealed gift's plan owner whose contact was unticked is no longer a giver
            self.instance.giver_accounts.remove(*removed_accounts)


class RelationRevealForm(BaseFormMixin, forms.Form):
    """Form for previewing and editing a revealed gift snapshot before sending."""

    title = forms.CharField(
        label=gettext_lazy("Gift title"),
        max_length=255,
        help_text=gettext_lazy("The name of the gift as your recipient will see it."),
    )
    received_on = forms.DateField(
        label=gettext_lazy("Date given"),
        required=False,
        widget=forms.DateInput(
            attrs={"type": "date", "data-future-date-warning": FUTURE_DATE_WARNING},
            format="%Y-%m-%d",
        ),
    )
    occasion_text = forms.CharField(
        label=gettext_lazy("Occasion"),
        max_length=100,
        required=False,
    )
    url = forms.URLField(
        label=gettext_lazy("Link (optional)"),
        max_length=2000,
        required=False,
        assume_scheme="https",
        widget=forms.URLInput(attrs={"class": "form-input-text", "placeholder": "https://"}),
        help_text=gettext_lazy("Product or gift link for the recipient's reference."),
    )
    giver_note = forms.CharField(
        label=gettext_lazy("Personal note to recipient (optional)"),
        max_length=2000,
        required=False,
        widget=forms.Textarea(
            attrs={
                "rows": 3,
                "placeholder": gettext_lazy("e.g. Hope you loved celebrating with us!"),
            }
        ),
    )

    def clean_url(self) -> str:
        """Only accept http(s) links, checked once the link is a valid URL (a single error)."""
        url = self.cleaned_data.get("url") or ""
        if url:
            validate_http_url(url)
        return url
