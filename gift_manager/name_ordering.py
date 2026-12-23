"""Alphabetical order of names, ignoring case and accents.

The order of a text column depends on the collation of the database: some hosts sort by
character code, which puts "anna" and "Élodie" after "Zoé". Lists that people read sort with
these helpers instead: ``by_name`` in a query, ``name_sort_key`` for objects already loaded.
"""

import unicodedata

from django.db.models import F
from django.db.models.functions import Collate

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


class by_name(Collate):  # noqa: N801  # pylint: disable=invalid-name
    """Order a query by a text field: ``order_by(by_name("family_name"), "pk")``.

    Uses the language-neutral ICU collation that PostgreSQL provides.
    """

    def __init__(self, field: str):
        super().__init__(F(field), "und-x-icu")

    def as_sqlite(self, compiler, connection, **extra_context):
        """Ignore the case of unaccented letters only: SQLite has no better collation."""
        nocase = self.copy()
        nocase.collation = "NOCASE"
        return super(by_name, nocase).as_sql(compiler, connection, **extra_context)


def name_sort_key(name) -> tuple[str, str]:
    """Return a sort key ignoring case and accents, which only separate names otherwise equal."""
    name = str(name or "")
    decomposed = unicodedata.normalize("NFKD", name.casefold())
    letters = "".join(char for char in decomposed if not unicodedata.combining(char))
    return letters.translate(_UNDECOMPOSED_LETTERS), name
