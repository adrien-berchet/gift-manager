# Testing Notes For Assistants

## Targeted Checks

Use the smallest check that covers the change first:

```bash
tox run -e py312 -- gift_manager/tests/test_permissions.py
tox run -e py312 -- gift_manager/tests/views/test_base.py
tox run -e py312 -- -k "permission"
tox run -e lint
```

Browser/UI behavior:

```bash
tox run -e e2e -- gift_manager/tests/e2e/test_crud_workflows.py
tox run -e e2e-mobile
tox run -e py312-playwright
```

The browser environments (`e2e`, `e2e-mobile`, `py3xx-playwright`) run tests in parallel with
`pytest-xdist`, by default one worker per CPU up to 8 (`MAX_AUTO_XDIST_WORKERS` in
`gift_manager/tests/conftest.py`: more is no faster and makes timing races likelier). Each
worker has its own live server and test database (`test_<DB_NAME>_gw<N>`), so tests must not
depend on the order they run in or share files. Set the number of workers with `E2E_WORKERS`,
or run serially (easier to follow while debugging) with `E2E_WORKERS=0`. `e2e-debug` always
runs serially. CI runs the timing-based `performance` benchmarks in a separate serial step, so
other workers do not slow the pages they time.

```bash
E2E_WORKERS=4 tox run -e e2e
E2E_WORKERS=0 tox run -e e2e -- gift_manager/tests/e2e/test_crud_workflows.py
```

A test that only fails in parallel is usually a race that more load exposes: repeat it on
several workers (for example `--count 48 -n 8` with `pytest-repeat`, installed by hand in the
tox environment) and record a trace with `--tracing retain-on-failure`.

The browser tox environments download the browsers but do not install the operating-system
libraries they need (that step uses `sudo`). On a new machine, install them once:

```bash
sudo "$(uv run which playwright)" install-deps
```

## Locked Dependencies

tox installs the versions pinned in `uv.lock` (via `tox-uv`), the same ones that are deployed.
After changing dependencies in `pyproject.toml`, run `uv lock`, or tox fails with an outdated
lock. Renovate (`renovate.json`) refreshes `uv.lock` once a month in its own pull request.

## Direct Django Checks

```bash
python manage.py check
python manage.py makemigrations --check --dry-run
```

## Database Notes

- `GiftManager.settings.testing` is the default pytest settings module.
- PostgreSQL is recommended for all integration, Grid.js, JSONB, permission, and e2e work.
- SQLite fallback is only for quick local checks that do not depend on PostgreSQL behavior.

## Translations

After changing a user-facing string, update the French catalogue, translate the new empty entries
in `locale/fr/LC_MESSAGES/django.po`, then compile it:

```bash
python manage.py makemessages -l fr
python manage.py compilemessages -l fr
```

The project's `makemessages` records file names without line numbers and never guesses a
translation, so the diff only holds the strings that changed. `test_locale_coverage.py` fails on a
string without a French translation.

## Help Screenshots

The Help pages show screenshots registered in `gift_manager/help_figures.py`. They are
generated from a fictional sample account, in English and French and in the light and dark
themes, by an e2e module that is skipped unless `HELP_SCREENSHOTS=1`:

```bash
HELP_SCREENSHOTS=1 tox run -e e2e -- gift_manager/tests/e2e/help_screenshots/
```

Rerun it after a UI change to any captured element (gift plan, recipient, gift and received
gift cards, suggestions, plan coordination, wishlist share link, Secret Santa participant page,
profile bookmarklet and reminders sections), look at the images, and commit them with
`gift_manager/static/gift_manager/images/help/manifest.json`. The capture freezes the server
clock (`FROZEN_NOW`), so a figure only changes when its UI does: read dates through
`django.utils.timezone` in code those pages use, or the freeze will not cover them. To add a
figure, register it in
`help_figures.py`, add its capture to `test_capture_help_screenshots.py`, and place it in a
Help topic with `{% help_figure "<name>" %}`.

## Coverage And Reports

tox writes reports under `reports/`, including:

- `reports/coverage-<env>.xml`
- `reports/coverage-<env>/`
- `reports/pytest-<env>.xml`
- `reports/pytest-<env>.html`

Do not rely on root-level `coverage.xml`, `htmlcov/`, or `test-results.xml`
unless a workflow explicitly creates them.
