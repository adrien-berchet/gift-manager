"""Type-to-filter selectors: matching rules (text-match.js) and the form fields that opt in."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from django.urls import reverse

from gift_manager.forms import GiftRelationForm
from gift_manager.forms import PersonGroupRelationForm
from gift_manager.forms import PersonRelationForm
from gift_manager.forms import ReceivedGiftForm
from gift_manager.forms import RelationForm
from gift_manager.guided_plan import GuidedGiftForm
from gift_manager.guided_plan import GuidedOccasionForm
from gift_manager.guided_plan import GuidedRecipientForm

JS_ROOT = Path(__file__).resolve().parents[1] / "static/gift_manager/js"
NODE_BIN = shutil.which("node")

MATCH_SCRIPT = r"""
const fs = require("fs");
const vm = require("vm");
const context = { window: {} };
vm.createContext(context);
vm.runInContext(fs.readFileSync(process.argv[1], "utf8"), context);
const [label, query] = JSON.parse(process.argv[2]);
const ranges = context.window.TextMatch.findRanges(label, query);
const parts = ranges && ranges.map(([start, end]) => label.slice(start, end));
process.stdout.write(JSON.stringify(parts));
"""


def matched_parts(label: str, query: str) -> list[str] | None:
    """Return the parts of ``label`` highlighted for ``query`` (None: the label does not match)."""
    result = subprocess.run(  # noqa: S603 - fixed Node.js test harness with no shell.
        [NODE_BIN, "-e", MATCH_SCRIPT, str(JS_ROOT / "text-match.js"), json.dumps([label, query])],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(result.stdout)


@pytest.mark.skipif(NODE_BIN is None, reason="Node.js is not installed")
@pytest.mark.parametrize(
    ("label", "query", "expected"),
    [
        pytest.param("Marie Dupont", "dup", ["Dup"], id="middle-of-the-label"),
        pytest.param("Cooking book", "BOOK", ["book"], id="ignores-case"),
        pytest.param("Hélène Martin", "helene", ["Hélène"], id="accents-in-the-label"),
        pytest.param("Helene Martin", "hélène", ["Helene"], id="accents-in-the-query"),
        pytest.param("He\u0301le\u0300ne", "hele", ["He\u0301le\u0300"], id="combining-accents"),
        pytest.param("Anna Hannah", "ann", ["Ann", "ann"], id="every-occurrence"),
        pytest.param("Grand cœur", "coeur", ["cœur"], id="ligature"),
        pytest.param("Grand cœur", "co", ["cœ"], id="part-of-a-ligature"),
        pytest.param("L’anniversaire", "l'anni", ["L’anni"], id="typographic-apostrophe"),
        pytest.param("🎁 Écharpe", "echa", ["Écha"], id="after-an-emoji"),
        pytest.param("Marie Dupont", "  marie   dupont ", ["Marie Dupont"], id="extra-spaces"),
        pytest.param("Marie Dupont", "", [], id="empty-query-matches-all"),
        pytest.param("Marie Dupont", "   ", [], id="blank-query-matches-all"),
        pytest.param("Marie Dupont", "paul", None, id="no-match"),
        pytest.param("a.c", "abc", None, id="not-a-pattern"),
        pytest.param("50 % (cadeau)", "% (", ["% ("], id="special-characters"),
    ],
)
def test_matching_rules(label, query, expected):
    assert matched_parts(label, query) == expected


@pytest.mark.django_db
def test_gift_plan_selectors_are_marked_for_filtering(seed_data):
    user = seed_data.alice
    marked = {
        RelationForm(user=user): {"recipient", "gift", "event"},
        GiftRelationForm(user=user): {"recipient", "event"},
        PersonRelationForm(user=user): {"gift", "event"},
        PersonGroupRelationForm(user=user): {"gift", "event"},
        GuidedRecipientForm(user=user): {"recipient"},
        GuidedGiftForm(user=user): {"gift"},
        GuidedOccasionForm(user=user): {"event"},
        ReceivedGiftForm(user=user): set(),
    }
    for form, expected in marked.items():
        names = {
            name for name, field in form.fields.items() if "data-type-filter" in field.widget.attrs
        }
        assert names == expected, type(form).__name__


@pytest.mark.django_db
def test_help_text_and_errors_are_linked_to_the_recipient_selector(client, seed_data):
    client.force_login(seed_data.alice)

    html = client.post(reverse("gift_manager:relation_create"), {}).content.decode()

    select = re.search(r'<select name="recipient".*?>', html, re.DOTALL).group()
    described_by = re.search(r'aria-describedby="([^"]+)"', select).group(1).split()
    assert described_by == ["id_recipient_helptext", "id_recipient_error"]
    for element_id in described_by:
        assert html.count(f'id="{element_id}"') == 1
