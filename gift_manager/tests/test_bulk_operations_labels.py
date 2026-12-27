"""The bulk operations toolbar (bulk-operations.js) shows the page's translations."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
NODE_BIN = shutil.which("node")
SCRIPT = PROJECT_ROOT / "gift_manager/static/gift_manager/js/bulk-operations.js"
TRANSLATIONS_TEMPLATE = (
    PROJECT_ROOT / "gift_manager/templates/gift_manager/includes/grid-translations.html"
)

HARNESS = r"""
const fs = require("fs");
const vm = require("vm");

const classes = () => ({ add() {}, remove() {} });
const inserted = [];
const container = {
  parentNode: { insertBefore: (node) => inserted.push(node.innerHTML || node.outerHTML || "") },
  insertAdjacentHTML: (position, html) => inserted.push(html),
};
const toggle = { innerHTML: "", classList: classes() };
const context = {
  window: { gridTranslations: TRANSLATIONS },
  document: {
    getElementById: (id) => (id.startsWith("toggle-selection-") ? toggle : container),
    createElement: () => ({ set innerHTML(v) { this.html = v; }, get innerHTML() { return this.html; },
      get firstElementChild() { return { outerHTML: this.html }; } }),
    querySelector: () => null,
  },
  console,
};
vm.createContext(context);
vm.runInContext(fs.readFileSync(SCRIPT_PATH, "utf8"), context);
const bulk = context.window.BulkOperations;
bulk.gridId = "gift-grid";
bulk.options = { enableBulkDelete: true, enableBulkShare: true, bulkStatusLabels: {}, bulkPanels: [] };
bulk.addBulkToolbar();
bulk.updateToggleButton(true);
const active = toggle.innerHTML;
bulk.updateToggleButton(false);
console.log(JSON.stringify({ toolbar: inserted.join(""), active, idle: toggle.innerHTML }));
"""


def render(translations):
    script = HARNESS.replace("TRANSLATIONS", json.dumps(translations)).replace(
        "SCRIPT_PATH", json.dumps(str(SCRIPT))
    )
    result = subprocess.run(  # noqa: S603 - fixed Node.js test harness with no shell.
        [NODE_BIN, "-e", script], check=True, capture_output=True, text=True
    )
    return json.loads(result.stdout)


@pytest.mark.skipif(NODE_BIN is None, reason="Node.js is required")
def test_toolbar_uses_the_translations_of_the_page():
    html = render(
        {
            "bulkItemsSelected": "éléments sélectionnés",
            "bulkDelete": "Supprimer la sélection",
            "bulkShare": "Partager la sélection",
            "cancel": "Annuler",
            "select": "Sélectionner",
        }
    )
    for label in ("éléments sélectionnés", "Supprimer la sélection", "Partager la sélection"):
        assert label in html["toolbar"]
    assert "Annuler" in html["toolbar"]
    assert "Annuler" in html["active"]
    assert "Sélectionner" in html["idle"]
    for english in ("Delete selected", "Share selected", "items selected", "Cancel"):
        assert english not in html["toolbar"]


@pytest.mark.skipif(NODE_BIN is None, reason="Node.js is required")
def test_toolbar_falls_back_to_english_and_uses_the_shared_button_styles():
    html = render({})["toolbar"]
    assert "Delete selected" in html
    assert "Share selected" in html
    assert "btn-outline-danger" in html
    assert "fa-share-nodes" in html
    assert "btn-success" not in html


def test_every_label_of_the_script_is_translated_by_the_page():
    """A key used by the script but not defined by the template stays in English."""
    keys = set(re.findall(r'\blabel\(\s*"(\w+)"', SCRIPT.read_text(encoding="utf-8")))
    defined = set(
        re.findall(r"^\s+(\w+):", TRANSLATIONS_TEMPLATE.read_text(encoding="utf-8"), re.MULTILINE)
    )
    assert keys
    assert keys <= defined
