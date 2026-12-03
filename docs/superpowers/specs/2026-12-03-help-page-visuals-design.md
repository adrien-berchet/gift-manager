# Help Page Visuals: Design

Date: 2026-12-03.

## Intent

The Help pages (`gift_manager/help_topics.py`, templates in
`gift_manager/templates/gift_manager/help/topics/`) are text only. A reader learns that a
"gift plan" links a recipient, a gift and an occasion, but cannot picture what a gift plan looks
like in the app, or where the guest link or bookmarklet button actually is. This work adds
images so that a reader can connect each concept to what they see on screen.

## Goals

- About one visual per concept or feature where a picture adds something; none where it doesn't.
- Visuals match what the user actually sees: their language (English or French) and their theme
  (light or dark).
- Keeping the visuals current after a UI change costs one command.

## Non-goals

- Automatic detection that a screenshot is out of date (no visual diff in CI).
- Mobile-specific captures. Images are captured at desktop width and scale down.
- Rewriting the Help text. Only captions and alt text are added.
- Live (server-rendered) app components inside Help pages, except the status badges (see below).

## Anti-goals

- A Help page whose anchors land in the wrong place because images load late and push content
  down (the getting-started checklist links to `how-it-works` section anchors,
  `CORE_SECTION_IDS`).
- A bright light-theme screenshot on a dark page, or English screenshots on a French page.
- A reader downloading every theme's images: only the images for the active theme should load.
- Any real user data in the images.

## Approaches considered

- **A. Generated screenshots for everything (chosen).** A Playwright script captures every
  visual from a seeded sample account. One mechanism, exactly what the user sees (including
  Grid.js-rendered lists), regenerated with one command. Cost: images are stale until the script
  is rerun; 40 image files.
- **B. Live components where a server-side partial exists, screenshots elsewhere.** About half
  the visuals would never go stale, but it means two mechanisms, hand-built sample objects tied
  to each partial's view-model (`card` objects with fake pks, inert links and buttons), and
  clickable-looking buttons that do nothing. Rejected: the benefit covers only half the visuals.
- **C. Live components only.** Ruled out: the recipient and gift lists are rendered client-side
  by Grid.js, and page-level "where is it" shots cannot be live components.

Exception within A: the status badges are rendered as real HTML, because they are only text plus
a CSS class (no data, no links needed), so they follow theme and language for free.

## The visuals

Rule: a close-up of the element by default; a wider page shot with a highlight only where the text
tells the reader to go find something; nothing where a picture adds nothing. Each figure sits
right after the paragraph introducing the concept, with a short caption saying where it appears
in the app.

### How Gift Manager works (`how-it-works.html`): close-ups

| Section anchor | Figure name | Content |
|---|---|---|
| `gift-plans` | `gift-plan-card` | One gift plan card (`includes/gift_plan_card.html`) as shown in the gift plans list: status, due date, gift, recipient, occasion |
| `recipients` | `recipient-card` | One recipient in the recipients list's **card view**, with a group |
| `gifts` | `gift-card` | One gift in the gifts list's **card view**, with tags |
| `occasions` | none | The gift plan card already shows the due date |
| `statuses` | none (live HTML) | The real status badges in a row: Idea, Planned, Purchased, Given, plus Abandoned, using the same markup and classes as the gift plan card's status badge |
| `suggestions` | `gift-suggestion` | One catalogue suggestion item on a recipient page, with its Accept action (catalogue rather than AI, so capture does not depend on an AI provider) |
| `typical-workflow` | none | The numbered list is enough |

### Feature topics: one visual each

| Topic | Figure name | Kind | Content |
|---|---|---|---|
| `wishlist` | `wishlist-guest-link` | Page shot, highlighted | The wishlist page, with the guest link section highlighted |
| `friends-and-sharing` | `gift-plan-claimed` | Close-up | The coordination section of a shared gift plan showing "Claimed by <friend>" (`includes/relation_coordination_partial.html`) |
| `secret-santa` | `secret-santa-participant` | Page shot | The participant page, what a participant sees when opening their personal link (`secret_santa/participant_page.html`) after the draw |
| `received-gifts` | `received-gift-card` | Close-up | One received gift card with the thank-you marker still to do (`includes/received_gift_card.html`) |
| `quick-capture` | `bookmarklet` | Page shot, highlighted | The profile's Browser bookmarklet section highlighted |
| `reminders` | `reminders-settings` | Page shot, highlighted | The profile's Reminders section highlighted |

Total: 11 visuals: 10 captured figures plus the live status badges (40 image files).

**Card view, not table view (decided by the user).** The recipient and gift lists have a
list/card toggle. Card view is about to become the default, with the table kept for advanced
users, so the Help shows cards. The script forces card view before loading those pages, by
setting the `view-preference-*` localStorage keys and `sessionStorage.viewPreferencesCleared`
(otherwise `js/app-bootstrap.js` wipes the preference once per session).

## How it is built

### Capture script

- A Playwright test module under `gift_manager/tests/e2e/help_screenshots/`, **skipped unless**
  the environment variable `HELP_SCREENSHOTS=1` is set, so normal e2e and CI runs never touch
  the images. Run with:
  `HELP_SCREENSHOTS=1 tox run -e e2e -- gift_manager/tests/e2e/help_screenshots/`.
  The tox `e2e` env must pass `HELP_SCREENSHOTS` through to the test process.
- It reuses the e2e live server and fixtures (fresh database per run), and logs in through the
  existing e2e login helper.
- **Sample data is translated (decided by the user).** A reader can switch both theme and
  language on the Help pages, and the screenshots follow both, so the content in the images
  must be in the reader's language too: French captures show "Noël", French first names,
  French gift titles and tags. The sample data is defined once with a per-language set of
  strings, and seeded separately for each language (fresh data per language run, so dates and
  the drawn Secret Santa state are rebuilt each time).
- The sample data covers: fictional people, gifts, events, a friend, a shared plan claimed
  by that friend, a Secret Santa exchange already drawn, a received gift without a thank-you yet,
  and enough data for a suggestion to appear. Dates are relative to the capture day so wording
  like "Due in 12 days" stays plausible.
- For each figure it captures 2 languages (`en`, `fr`) x 2 themes (`light`, `dark`), at a fixed
  desktop viewport, with a fixed device scale factor.
- Theme: set `localStorage.theme` (and `data-theme` on `<html>`) before the page loads, the way
  `theme-toggle.js` and the inline head script read it. Language: through the URL language
  prefix or the language cookie, as the app already supports.
- Close-ups: element screenshot of the target with a small padding. Page shots: the script adds a
  temporary outline style around the target section (injected only during capture, not in app
  CSS), then screenshots a region around it.
- The capture must be stable: wait for Grid.js to finish rendering, disable animations and
  transitions, hide the caret and transient UI (toasts, debug toolbar).
- Playwright writes PNG; the script converts to WebP with Pillow. Pillow is added to the `test`
  extra only. Production dependencies do not change.
- Output: `gift_manager/static/gift_manager/images/help/<lang>/<theme>/<figure>.webp`, plus
  `gift_manager/static/gift_manager/images/help/manifest.json` recording each figure's width and
  height (the same for all languages and themes of a figure is not guaranteed: record per file,
  or the largest; the builder decides).
- Images are committed to the repository.

### Help pages

- A template tag, for example `{% help_figure "gift-plan-card" _("caption") %}`, renders a
  `<figure>` containing:
  - two `<img>` elements, one per theme, for the current language, each with `loading="lazy"`,
    `width` and `height` from the manifest, and translated alt text;
  - a translated `<figcaption>`.
- CSS in `help.css` hides the image whose theme does not match `html[data-theme]` (hidden lazy
  images are not downloaded). Images get `max-width: 100%; height: auto` and a subtle border so
  they read as pictures of the app.
- Status badges in the `statuses` section are written as real badge markup with the existing
  classes.
- New captions and alt texts are translated in the French catalogue (hand-edited, per the
  project's `.po` editing practice).

### Safety net

- A unit test parses the Help topic templates for `help_figure` names and checks that every name
  exists in the manifest and as a file for every language and theme.
- The template tag fails loudly in tests (and degrades to rendering nothing in production) when a
  figure is missing.

## Left to the builder

- Exact viewport size, device scale factor, padding, and outline style for highlights.
- WebP quality setting, within a target of roughly 20-40 KB per image.
- Exact sample data content and names, as long as they are clearly fictional.
- Template tag name and signature, and where it lives in `gift_manager/templatetags/`.
- Caption and alt text wording.
- How the manifest is structured.
- Documenting the regeneration command in `docs/ai/testing.md`.
