"""The headers that let a mail program offer its own "Unsubscribe" button (RFC 8058)."""

from email.policy import Policy


class ListUnsubscribe(str):
    """Value of a ``List-Unsubscribe`` header that is sent on one line.

    The email package encodes the values that hold no space to fold at, like our links, once they
    are longer than a line. Many mail programs do not decode this header and ignore the link.
    """

    __slots__ = ()

    # The email package keeps the values that have a name as they are, and folds them with ``fold``
    name = "List-Unsubscribe"

    def fold(self, *, policy: Policy) -> str:
        return f"{self.name}: {self}{policy.linesep}"


def unsubscribe_headers(url: str) -> dict[str, str]:
    """Return the headers for a link that unsubscribes with a single POST."""
    return {
        ListUnsubscribe.name: ListUnsubscribe(f"<{url}>"),
        "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
    }
