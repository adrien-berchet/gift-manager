"""Alphabetical order of names, ignoring case and accents.

The order of a text column depends on the collation of the database: some hosts sort by
character code, which puts "anna" and "Élodie" after "Zoé". Short lists that people read, such as
the entries of a selector, are sorted with these helpers instead.
"""

import unicodedata

from django import forms
from django.forms.models import ModelChoiceIterator

# Letters that Unicode does not decompose into a base letter and an accent. Keep in step with
# static/gift_manager/js/text-match.js, which matches the same names.
_UNDECOMPOSED_LETTERS = str.maketrans(
    {
        "œ": "oe",
        "æ": "ae",
        "ø": "o",
        "đ": "d",
        "ł": "l",
        "\N{LATIN SMALL LETTER DOTLESS I}": "i",
        "\N{RIGHT SINGLE QUOTATION MARK}": "'",
    }
)


def name_sort_key(name: str | None) -> tuple[str, str]:
    """Return a sort key ignoring case and accents, which only separate names otherwise equal."""
    name = name or ""
    decomposed = unicodedata.normalize("NFKD", name.casefold())
    letters = "".join(char for char in decomposed if not unicodedata.combining(char))
    return letters.translate(_UNDECOMPOSED_LETTERS), name


def person_sort_key(person) -> tuple:
    """Return a sort key by family name, then first name; people without a family name last."""
    return (
        not person.family_name,
        name_sort_key(person.family_name),
        name_sort_key(person.first_name),
    )


class _NameOrderedIterator(ModelChoiceIterator):
    """Yield the blank choice, then the objects by label."""

    def __iter__(self):
        if self.field.empty_label is not None:
            yield ("", self.field.empty_label)
        choices = [self.choice(obj) for obj in self.queryset]
        yield from sorted(choices, key=lambda choice: name_sort_key(str(choice[1])))


class NameOrderedModelChoiceField(forms.ModelChoiceField):
    """A model choice field that lists its choices by name, whatever its queryset's order."""

    iterator = _NameOrderedIterator
