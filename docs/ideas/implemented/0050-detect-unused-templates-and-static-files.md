# Idea: Detect Unused Templates And Static Files

## Status

Implemented

## Summary

Add a small test that fails when nothing in the application mentions a template, script or
stylesheet any more. Files are then removed with the change that stops using them, instead of
piling up until a large cleanup.

## Motivation

#109 had to remove 50 dead files. They stayed because nothing reports a template or a static
file that is no longer used, and rules for contributors ("Clean Code" in `AGENTS.md`) can be
forgotten. Generic tools do not help: Ruff does not look at these files, and vulture only reads
Python and gives too many false results in a Django project.

A first trial, which searched the application for the name of each file, looks practical: out of
259 templates, scripts and stylesheets, only 20 were not mentioned, and all of them are loaded in
another way.

## User Value

Maintainers and AI agents learn at once that they left an unused file behind, while they still
know why. Users see no change.

## Possible Scope

- One test that lists the templates, scripts and stylesheets of `gift_manager/`, and fails for each one whose file name appears in no other application file.
- A short list of exceptions for the files loaded in another way, with the reason for each.
- A failure message that names the unused files and says what to do.

## Out Of Scope

- Unused Python code, CSS rules, JavaScript functions and translations.
- Vendor files and images.
- Groups of unused files that only mention each other.
- A new dependency.

## Implementation Notes For AI Agent

Search in the Python, HTML, JavaScript and CSS files, without the tests: a file that only a test
uses is unused. Do not count a file that mentions its own name.

The files that the trial did not find mentioned are:

- `gift_manager/templates/account/` and `gift_manager/templates/allauth/elements/`: these
  templates replace those of django-allauth, which loads them by name.
- `gift_manager/templates/gift_manager/help/topics/`: `gift_manager/help_topics.py` builds the
  name from the topic.
- `gift_manager/templates/gift_manager/email/`: `gift_manager/secret_santa/emails.py` builds the
  name from the kind of email.

Where the code builds a name, checking the file against its source is better than excluding the
whole folder, if it stays simple: a help page without a topic is unused too.

The test needs neither a database nor a browser and should take about a second.

Recommended starting context:

- `docs/ai/testing.md`
- `gift_manager/tests/test_phase5_frontend_contracts.py`
- `gift_manager/help_topics.py`
- `gift_manager/secret_santa/emails.py`

## Acceptance Criteria

- The test passes on the current code, or the unused files that it finds are removed in the same change.
- Adding a template, script or stylesheet that nothing mentions makes the test fail and name the file.
- A file mentioned only by tests, or only by itself, counts as unused.
- Each exception has a reason, and a new unused file outside the exceptions is always reported.
- The test runs with the normal test suite, so CI reports the problem.

## Dependencies Or Related Ideas

Follow-up of #109 and of the clean code rules (#116). Related to `0048`, which removes other
leftovers, and to `0025`, which plans to clean up the static asset folders.

## Open Questions

None identified.

## Implementation Notes

- The test is `gift_manager/tests/test_unused_frontend_files.py`. It found no unused file.
- It searches for the full name (`gift_manager/includes/list.html`), not only the file name: a new
  `list.html` would otherwise count as used because of `grid_list.html`.
- It also searches the `GiftManager/` package, whose views use the pages that confirm the
  deactivation and the deletion of an account.
- No folder is excluded as a whole, except the vendor files. Help pages are checked against
  `HELP_TOPICS`, Secret Santa emails against the kinds of email, and the templates of
  django-allauth against those of the installed version.
