# Concept Idea Finder Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the Tag Explorer into "Find ideas", where a user moves between concepts, for a chosen recipient or not, and asks the AI for gift ideas about the current concept.

**Architecture:** Concepts are public `GiftTag` rows with a French name and sideways links, loaded from a reviewed JSON file by an idempotent command. The explorer view is rewritten on top of a small navigation module, and keeps its path in the query string instead of the session. AI ideas go through the existing `GiftSuggestionService`, which learns about a concept.

**Tech Stack:** Python 3.12, Django 6, PostgreSQL 16, HTMX, Bootstrap 5.3, pytest, Playwright.

**Spec:** `docs/superpowers/specs/2027-01-01-concept-idea-finder-design.md`

## Global Constraints

- No new dependency. Code, comments and docstrings in English; comments say why, and never mention this plan or its tasks.
- Access goes through `accessible_by` and `PermissionService`. No tag, gift or recipient the user cannot access may be shown, sent to the AI, or revealed by an error.
- Every new user-facing string has a French translation in `locale/fr/LC_MESSAGES/django.po`, compiled with `compilemessages -l fr`, in the same commit.
- Map: 70 to 90 concepts, 10 to 12 broad themes, at least two links per concept, taxonomy release `v2026-11`.
- URL names `gift_tag_explorer` and `gift_tag_explorer_with_tag`, and their paths, do not change: bookmarks keep working.
- When something is replaced, remove the old code, styles, tests and translations in the same commit.
- Commit subjects follow `commitlint.config.js` (`Feat: Sentence case`, at most 100 characters). No AI attribution in commits or pull requests.
- Checks: `tox run -e py312 -- <path>` and `tox run -e lint`. PostgreSQL must be running.

## Review Focus

1. A path in the address that is malformed, very long, or names a tag the user cannot access: the page opens and those steps are silently dropped (Task 5).
2. A recipient in the address that was deleted or is no longer shared: the page opens with no recipient, never with an error or the name (Task 6).
3. An admin renames a concept, then the map is loaded again at the next release: the new name stays (Task 3).
4. The user has a private tag with the same name as a concept, or reads the app in French: a tag name returned by the AI still resolves, and the shared concept wins (Task 4).
5. A private tag whose only parent is no longer shared with the user: it is listed among their top-level tags instead of becoming unreachable (Task 5).

## File Structure

| File | Responsibility |
| --- | --- |
| `gift_manager/concepts/concept_map.json` | The reviewed map |
| `gift_manager/concepts/SHOPIFY_LICENSE` | MIT notice of the taxonomy the map derives from |
| `gift_manager/concepts/loader.py` | Reads the map and creates what is missing |
| `gift_manager/concepts/navigation.py` | Path, neighbours and starting concepts of the page |
| `gift_manager/management/commands/load_concept_map.py` | Command run after `migrate` |
| `gift_manager/models.py` | New `GiftTag` fields, translated name |
| `gift_manager/suggestions/` | Ideas about a concept |
| `gift_manager/views/gift_tag.py`, `gift_tag_explorer.html` | The page |

---

### Task 1: Draft the map of concepts

**Files:**
- Create: `gift_manager/concepts/__init__.py`, `gift_manager/concepts/concept_map.json`, `gift_manager/concepts/SHOPIFY_LICENSE`
- Modify: `MANIFEST.in` (add `recursive-include gift_manager/concepts *`)
- Test: `gift_manager/tests/concepts/__init__.py`, `gift_manager/tests/concepts/test_concept_map.py`

**Interfaces:**
- Produces: a JSON list of concepts, in this exact shape. `broader` and `related` hold keys; `taxonomy_id` is `""` when there is no Shopify category. A related link is written on one side only.

```json
{
  "key": "japanese-cuisine",
  "name_en": "Japanese cuisine",
  "name_fr": "Cuisine japonaise",
  "broader": ["cooking"],
  "related": ["travel-in-japan", "ceramics"],
  "taxonomy_id": ""
}
```

- [ ] **Step 1: Write the failing tests** on the file, one rule each:

| Test | Assertion |
| --- | --- |
| `test_map_size` | 70 to 90 concepts, 10 to 12 with an empty `broader` |
| `test_keys_and_names_are_unique` | `key`, `name_en` and `name_fr` have no duplicate, ignoring case; none is blank |
| `test_links_point_to_other_concepts` | every `broader` and `related` key exists and differs from the concept's own key |
| `test_broader_links_have_no_cycle` | walking `broader` from any concept never returns to it |
| `test_every_concept_has_two_links` | narrower + broader + related, counted in both directions, is at least 2 |
| `test_taxonomy_ids_look_valid` | each non-empty id matches `^[a-z]{2}(-\d+)*$` |

- [ ] **Step 2: Run** `tox run -e py312 -- gift_manager/tests/concepts/test_concept_map.py`. Expected: FAIL, file not found.
- [ ] **Step 3: Draft the map.** Download `dist/en/categories.txt`, `dist/fr/categories.txt` and `LICENSE` of `https://github.com/Shopify/product-taxonomy` at tag `v2026-11` into a temporary folder; only the license is committed. Each line reads `gid://shopify/TaxonomyCategory/<id> : <ancestors> > <name>`; `taxonomy_id` is `<id>`.
  - Skip what is not a gift theme: Business & Industrial, Hardware consumables, Mature, Product Add-Ons, Gift Cards, spare parts, care supplies, tobacco, cannabis.
  - Regroup by what a person enjoys, not by shop shelf: `hg-12-1` Gardening is a concept, "Lawn & Garden" is not.
  - Reword names that read like a shelf. French example: `hg-11-2` is "Matériel de cuisson et de pâtisserie", which becomes "Cuisine" or "Pâtisserie".
  - Add concepts that are not products: workshops, travel, shows, well-being days.
  - Add related links a person would find natural, across themes rather than inside one.
- [ ] **Step 4: Check every non-empty `taxonomy_id`** against the downloaded English file with a throwaway script. Expected: 0 unknown ids. Then run the tests. Expected: PASS.
- [ ] **Step 5: Commit** `Feat: Add a map of gift concepts in English and French`.
- [ ] **Step 6: Stop for Adrien's review.** Post the map as an outline (themes, narrower concepts, related links, both names). Tasks 2 to 5 do not depend on the answer; the release does.

---

### Task 2: French names and related links on tags

**Files:**
- Modify: `gift_manager/models.py` (`EventNameDescriptor`, `EventNameField`, `GiftTag`), `gift_manager/name_ordering.py`, `gift_manager/views/common.py` (tag search), `gift_manager/views/gift.py` (grid), `gift_manager/suggestions/history.py`, `gift_manager/suggestions/catalogue.py`, `gift_manager/suggestions/ai/prompt.py`, `gift_manager/suggestions/ai/strategy.py`, `gift_manager/person_profile.py`, `gift_manager/forms.py`, `gift_manager/gift_plan_creation.py`, `gift_manager/views/gift_tag.py`, `gift_manager/views/person.py`
- Create: the next migration, `00NN_gift_tag_concepts.py`
- Test: `gift_manager/tests/models/test_gift_tag.py`, `gift_manager/tests/views/test_grid_data_serialization.py`, `gift_manager/tests/views/test_common.py`

**Interfaces:**
- Produces, on `GiftTag`:
  - `name_fr: TextField(blank=True, default="")`
  - `related_tags: ManyToManyField("self", symmetrical=True, blank=True)`
  - `concept_key: CharField(max_length=60, null=True, blank=True, unique=True, editable=False)`
  - `taxonomy_id: CharField(max_length=40, blank=True, default="", editable=False)`
  - reading `tag.name` returns `name_fr` when the active language is French and `name_fr` is set, else the stored name
- Produces: `tag_name_expression(prefix: str = "") -> Expression` in `models.py`, the same rule for queries (`prefix="tags__"` from a gift); `by_name` accepts an expression as well as a field name.

- [ ] **Step 1: Write the failing tests**

```python
def test_concept_name_follows_the_language():
    tag = GiftTagFactory(name="Cooking", name_fr="Cuisine", is_public=True)
    with override("fr"):
        assert GiftTag.objects.get(pk=tag.pk).name == "Cuisine"
    with override("en"):
        assert GiftTag.objects.get(pk=tag.pk).name == "Cooking"


def test_saving_in_french_keeps_the_english_name():
    tag = GiftTagFactory(name="Cooking", name_fr="Cuisine")
    with override("fr"):
        loaded = GiftTag.objects.get(pk=tag.pk)
        loaded.save()
    assert GiftTag.objects.filter(pk=tag.pk, name="Cooking").exists()


def test_a_tag_without_a_french_name_keeps_its_name():
    tag = GiftTagFactory(name="Mes idées")
    with override("fr"):
        assert GiftTag.objects.get(pk=tag.pk).name == "Mes idées"
```

  Also: in French, the gifts grid data holds "Cuisine" for that tag; the global search finds the concept with "cuis"; a list ordered by name sorts on the French names; a private tag never appears in `related_tags` results filtered with `accessible_by`.
- [ ] **Step 2: Run them.** Expected: FAIL, unknown field `name_fr`.
- [ ] **Step 3: Generalize the event name field** into one `TranslatedNameField` whose descriptor asks the instance for its translation through `translated_name() -> str | None`. `Event.translated_name` returns `gettext("Birthday")` for the birthday event. `GiftTag.translated_name` reads `name_fr` from `self.__dict__`, so a deferred field costs no query. `deconstruct`, `pre_save` and `value_from_object` keep their behaviour.
- [ ] **Step 4: Add the fields, generate the migration** with `python manage.py makemigrations gift_manager -n gift_tag_concepts`, and read it: only the four fields, no change on `Event`.
- [ ] **Step 5: Replace every query that reads or orders a tag's raw name.** Find them with `grep -rnE 'tags__name|values_list\("(pk|id)", "name"\)|by_name\("name"\)' gift_manager --include=*.py` and keep only those on `GiftTag`. Each uses `tag_name_expression`. The tag search matches the stored name or the French name.
- [ ] **Step 6: Run** the three test files, `gift_manager/tests/suggestions`, `gift_manager/tests/test_name_ordering.py` and the birthday event tests. Expected: PASS.
- [ ] **Step 7: Commit** `Feat: Give gift tags a French name and related tags`.

---

### Task 3: Load the map

**Files:**
- Create: `gift_manager/concepts/loader.py`, `gift_manager/management/commands/load_concept_map.py`
- Modify: `docker-compose.prod.yml` (`migrate` service), `docker-compose.yml` (web command), `README.md` (setup steps), `gift_manager/seed_data.py` ("Books" reuses an existing public tag)
- Test: `gift_manager/tests/concepts/test_loader.py`

**Interfaces:**
- Consumes: the JSON shape of Task 1, the fields of Task 2.
- Produces: `load_concept_map(concepts: list[dict] | None = None) -> int`, which returns the number of concepts created or adopted. `None` reads the shipped file.

Rules: the whole load is one transaction. A concept whose `concept_key` exists is left untouched. Otherwise, a public tag without a key whose stored name matches `name_en`, ignoring case, is adopted: it gets the key, the French name if empty, and the taxonomy id. Otherwise the tag is created as public. Links are added only when at least one end was created or adopted in this run, so a link removed by an admin stays removed. Private tags are never touched.

- [ ] **Step 1: Write the failing tests** with a three-concept map (`cooking`, `japanese-cuisine` below it, `ceramics` related to it):
  - `test_first_load_creates_public_concepts_and_links`: returns 3; the parent and related links exist, and the related link reads from both sides
  - `test_second_load_changes_nothing`: returns 0
  - `test_load_keeps_the_changes_of_an_admin`: rename `cooking` and remove the related link, load again, both changes stay
  - `test_load_adopts_a_public_tag_with_the_same_name`: a public "cooking" keeps its pk and its gifts, and gets the key
  - `test_load_ignores_private_tags`: a private "Cooking" stays private and without a key
  - `test_shipped_map_loads`: `load_concept_map()` returns the number of entries in the file
- [ ] **Step 2: Run.** Expected: FAIL, no module `loader`.
- [ ] **Step 3: Implement** the loader and the command. The command prints `Concepts added: <n>`.
- [ ] **Step 4: Run it on deployment.** In `docker-compose.prod.yml`, the `migrate` service runs `sh -c "python manage.py migrate --noinput && python manage.py load_concept_map"`; the development command runs it between `migrate` and `runserver`. It is a command and not a data migration so that later maps need no migration and tests start without 80 tags.
- [ ] **Step 5: Run** the loader tests and `gift_manager/tests/test_seed_data.py`. Expected: PASS. Run `docker compose config -q`. Expected: no output.
- [ ] **Step 6: Commit** `Feat: Load the gift concepts after the migrations`.

---

### Task 4: AI ideas about a concept

**Files:**
- Modify: `gift_manager/suggestions/types.py`, `gift_manager/suggestions/service.py`, `gift_manager/suggestions/ai/prompt.py`, `gift_manager/suggestions/ai/strategy.py`
- Test: `gift_manager/tests/suggestions/test_ai_service.py`, `gift_manager/tests/suggestions/test_ai_prompt.py`

**Interfaces:**
- Produces:
  - `GiftSuggestionService.ai_block(concept: GiftTag | None = None) -> AIBlock`
  - `GiftSuggestionService.request_more_ideas(..., concept_path: Sequence[GiftTag] = ()) -> AIBlock`; the last item is the current concept
  - `SuggestionContext.concept_path: tuple[str, ...] = ()`, tag names
  - payload keys `concept` (the last name) and `explored_path` (the names before it, at most 5), absent without a concept

- [ ] **Step 1: Write the failing tests** with `FakeAIClient`:

```python
def test_ideas_about_a_concept_carry_it_and_stay_on_its_page(user, share):
    person = PersonFactory()
    share(user, person)
    cooking = GiftTagFactory(name="Cooking", is_public=True)
    ramen = GiftTagFactory(name="Ramen", is_public=True)
    idea = {"name": "Ramen workshop", "description": "D", "reason": "R", "tags": []}
    client = FakeAIClient(canned_responses=[{"ideas": [idea]}])
    service = GiftSuggestionService(user, person, ai_client=client)

    block = service.request_more_ideas(count=1, concept_path=[cooking, ramen])

    assert client.payload["concept"] == "Ramen"
    assert client.payload["explored_path"] == ["Cooking"]
    assert [tag.name for tag in block.ideas[0].tags.all()] == ["Ramen"]
    assert service.ai_block(concept=cooking).ideas == []
    assert len(service.ai_block().ideas) == 1
```

  Also:
  - without a concept, the payload has neither key
  - the idea accepted from a concept creates a gift with that tag
  - with a private "Cooking" created before the public one, an idea tagged "cooking" gets the public tag
  - in French, an idea tagged "Cuisine" gets the concept stored as "Cooking"
  - the daily-limit and provider-error blocks also show only the ideas of the concept
- [ ] **Step 2: Run.** Expected: FAIL, unexpected argument `concept_path`.
- [ ] **Step 3: Implement.** Every `_get_pending_ai_ideas` call passes the concept, which filters on `tags`. The concept is added to `cand.tag_ids` when the idea is stored. In `AIStrategy.suggest`, public tags are read first, so they win a name conflict.
- [ ] **Step 4: Add guideline 14 to `SYSTEM_PROMPT`** and set `PROMPT_VERSION = 7`:

```
14. Concept: When 'concept' is provided, every idea must clearly belong to it. This takes priority
over guideline 3: vary the kind of gift within the concept, not the theme. 'explored_path' lists the
broader or neighbouring concepts the user came through; use it only to understand what they look for.
```

- [ ] **Step 5: Run** `tox run -e py312 -- gift_manager/tests/suggestions`. Expected: PASS.
- [ ] **Step 6: Commit** `Feat: Ask the AI for gift ideas about a concept`.

---

### Task 5: Navigation between concepts

**Files:**
- Create: `gift_manager/concepts/navigation.py`
- Test: `gift_manager/tests/concepts/test_navigation.py`

**Interfaces:**
- Produces:
  - `MAX_PATH_LENGTH = 10`
  - `read_path(user, raw: str, current: GiftTag) -> list[GiftTag]`: `raw` is comma-separated `tag_id`s, oldest first. Returns the accessible steps in order, ending with `current`. Invalid and inaccessible ids are dropped. If `current` is already in the path, the path is cut there. Only the last `MAX_PATH_LENGTH` steps are kept.
  - `path_value(path: Sequence[GiftTag]) -> str`, the reverse
  - `Neighbours(narrower, related, wider)`, a frozen dataclass of lists ordered by name, and `neighbours(user, tag) -> Neighbours`
  - `broad_themes(user) -> list[GiftTag]`: public tags without a parent
  - `own_top_tags(user) -> list[GiftTag]`: private tags without a parent the user can access
  - `concepts_for(user, recipient) -> list[GiftTag]`: interests, public interests of a friend, and tags of gifts rated 4 or 5, without duplicates, ordered by name

- [ ] **Step 1: Write the failing tests**
  - `test_path_drops_bad_and_inaccessible_steps`: `"not-an-id,<private tag of another user>,<cooking>"` with `ramen` gives `[cooking, ramen]`
  - `test_going_back_to_a_step_cuts_the_path`: path `cooking,ramen` with current `cooking` gives `[cooking]`
  - `test_long_path_keeps_the_last_steps`: 50 valid ids give 10 steps, `current` last, with one query
  - `test_neighbours_hide_private_tags_of_others`, for each of the three directions
  - `test_tag_with_an_inaccessible_parent_is_a_top_tag`
  - `test_concepts_for_a_person`: an interest, a gift rated 5 and a gift rated 2 give the first two tags only
  - `test_hidden_rating_gives_no_concept`: a rating the user may not see adds nothing
- [ ] **Step 2: Run.** Expected: FAIL, no module `navigation`.
- [ ] **Step 3: Implement.** `concepts_for` reads `build_recipient_history` (`interest_tag_ids`, `public_interest_tag_ids`, and `direct_tag_ids` of items whose `rating` is at least 4), which already applies the visibility rules. Top-level means no accessible parent, written as a `NOT EXISTS` subquery.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `Feat: Compute the steps between gift concepts`.

---

### Task 6: The "Find ideas" page

**Files:**
- Modify: `gift_manager/views/gift_tag.py` (`GiftTagExplorerView`), `gift_manager/views/suggestions.py`, `gift_manager/templates/gift_manager/gift_tag_explorer.html`, `gift_manager/templates/gift_manager/includes/gift_suggestions_ai_block.html`, `gift_manager/templates/gift_manager/includes/gift_suggestion_item.html`, `gift_manager/templates/gift_manager/includes/gift_tag_detail_partial.html`, `gift_manager/templates/gift_manager/base.html`, `gift_manager/static/gift_manager/css/explorer.css`, `gift_manager/models.py` (remove `with_gift_count`), `locale/fr/LC_MESSAGES/django.po` and `.mo`
- Test: create `gift_manager/tests/views/test_find_ideas.py`; modify `gift_manager/tests/views/test_gift_tag_authorization.py`, `gift_manager/tests/test_name_ordering.py`, `gift_manager/tests/test_live_hierarchy.py`, `gift_manager/tests/views/test_related_metadata_visibility.py`

**Interfaces:**
- Consumes: Task 4 service arguments, all of Task 5.
- Produces: query parameters `for` (`person:<uuid>` or `group:<uuid>`, as in `build_recipient_choices`) and `path`. The suggestion forms post `surface=explorer`, `concept=<tag_id>` and `path`.

Behaviour to build:

- The recipient selector is a GET form with `build_recipient_choices` and the `type_filter_select` widget, and a submit button. It keeps the current path. An unusable `for` value is ignored.
- Every concept link carries `for` and the new `path`. "Start over" keeps `for` and drops the path.
- "From your gifts" lists `tag.get_all_gifts(user)`. With a recipient, each gift posts to the existing accept route, except the gifts in `history.planned_gift_ids`, which show "Already planned".
- "New ideas" includes `gift_suggestions_ai_block.html` with the block of `ai_block(concept=...)`. Rename `_ai_block_context` to `ai_block_context`, since a second view uses it, and give it the concept path. The ideas route reads `concept` and `path` with `read_path`; an inaccessible concept is a 404.
- With `surface=explorer`, accepting and dismissing answer 204 with `HX-Refresh: true`, as accepting already does for `surface=page`. Dismissing on the person page keeps its current answer. Without HTMX, both keep redirecting to the recipient.
- `gift_suggestion_item.html` takes optional `accept_label` and `dismiss_label`; other pages keep "Add as idea" and "Dismiss". The name in the labels is the person's first name, or the full name without one, or the group's name.
- The start page shows, in order: concepts for the recipient, broad themes, "Your tags", untagged gifts.
- Page title and menu entry: "Find ideas" / "Trouver des idées", icon `fa-lightbulb`.

Removed with the old page: the session key `tag_navigation_history`, `from_tag`, `_get_accessible_related_referring_tag`, the gift counts with `with_gift_count`, and the `explorer.css` rules that `person_group_explorer.html` does not use either.

- [ ] **Step 1: Write the failing tests** in `test_find_ideas.py`:
  - `test_start_page_lists_the_concepts_of_the_person_first`
  - `test_concept_page_links_keep_the_person_and_the_path`
  - `test_recipient_without_access_is_ignored`: status 200, no recipient selected, the name absent from the page; same for a malformed value
  - `test_gifts_of_narrower_concepts_are_listed`, with a gift of another user absent
  - `test_planned_gift_has_no_plan_button`
  - `test_ai_part_needs_a_recipient` and `test_ai_part_is_hidden_without_a_provider`
  - `test_requested_ideas_are_about_the_concept`: posting to `person_suggestion_ideas` with `concept` and `path` sends both to the fake client
  - `test_inaccessible_concept_cannot_be_requested`: 404 and no AI call
  - `test_keeping_or_rejecting_refreshes_the_page`: 204 and `HX-Refresh` for both routes
  - `test_rejecting_on_the_person_page_still_returns_the_section`
  - `test_queries_do_not_grow_with_concepts`: same count with 2 and 12 neighbours
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Move the existing explorer tests.** Private steps in the session or `from_tag` are now covered by `test_path_drops_bad_and_inaccessible_steps`: delete those two tests. Delete the gift count tests. Adapt the others to the new context names; keep what they check.
- [ ] **Step 4: Implement** the view, the templates, the styles and the translations.
- [ ] **Step 5: Run** the modified test files, `gift_manager/tests/suggestions`, `gift_manager/tests/views/test_suggestions_views.py` and `tox run -e lint`. Expected: PASS.
- [ ] **Step 6: Commit** `Feat: Find gift ideas by exploring concepts`.

---

### Task 7: Browser check and documentation

**Files:**
- Create: `gift_manager/tests/e2e/test_find_ideas_e2e.py`
- Modify: `gift_manager/tests/e2e/test_group_tree_and_explorers_refresh.py`, `gift_manager/tests/e2e/test_theme_contrast_e2e.py`, `gift_manager/templates/gift_manager/help/topics/how-it-works.html` with its French translation, `docs/ai/architecture.md`

- [ ] **Step 1: Write the browser test** `test_find_an_idea_for_a_person`: choose a person, open a theme, a narrower concept, then a related one; go back once with the browser and check the path; ask for ideas with a fake provider, as `test_gift_suggestions.py` does; keep one and check that the person has a plan whose gift has the concept. Run the same steps at a phone width of 390 px and check that the page does not scroll sideways.
- [ ] **Step 2: Adapt the two existing browser tests** to the new page. The contrast test covers the concept links in both themes.
- [ ] **Step 3: Run** `tox run -e e2e -- gift_manager/tests/e2e/test_find_ideas_e2e.py gift_manager/tests/e2e/test_group_tree_and_explorers_refresh.py gift_manager/tests/e2e/test_theme_contrast_e2e.py`. Expected: PASS.
- [ ] **Step 4: Document.** The help topic says in two sentences what "Find ideas" does. `architecture.md` says where the map lives, that loading never overwrites an admin's change, and that removing a concept means removing it from the file too, since the next load would create it again.
- [ ] **Step 5: Run** `tox run -e py312` and `tox run -e lint` once. Expected: PASS.
- [ ] **Step 6: Commit** `Docs: Explain how to find ideas by concept`.
- [ ] **Step 7: Try the real AI provider** on three concepts for two people and read the ideas: they must stay within the concept. Report the result; the automated tests use a fake provider and cannot tell.

## Before the release

Adrien has approved the map of Task 1.
