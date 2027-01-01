"""Send the emails of the day: the reminder digests, then the Secret Santa wish updates.

Designed to run from a plain scheduler (cron, systemd timer), once a day::

    python manage.py send_gift_digest

On Vercel, where no command can be scheduled, the same work is triggered by the cron endpoint
``/cron/send-gift-digest/`` (see ``docs/operations/reminders.md``). The rules (weekly digests on
Mondays with a catch-up, at most one email per user and per day, links built from
``SITE_BASE_URL``) live in ``gift_manager.digest_sending``, and those of the updates in
``gift_manager.secret_santa.emails``.
"""

from django.contrib.auth.models import User
from django.core.exceptions import ImproperlyConfigured
from django.core.management.base import BaseCommand
from django.core.management.base import CommandError

from gift_manager.digest_sending import send_digests
from gift_manager.public_lists.service import erase_old_addresses
from gift_manager.reminders import absolute_url
from gift_manager.secret_santa.emails import send_wish_updates


class Command(BaseCommand):
    help = (
        "Send the gift reminder digest to the users who opted in, and tell each Secret Santa "
        "whose recipient changed their wishes. Also erase the email addresses of the guests of "
        "the public lists closed long ago."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report who would receive an email without sending anything.",
        )
        parser.add_argument(
            "--include-weekly",
            action="store_true",
            help="Send the digest of every weekly user, whatever the weekday.",
        )
        parser.add_argument(
            "--user",
            metavar="USERNAME",
            help="Only send the digest of this user, and no Secret Santa email.",
        )

    def handle(self, *args, **options):
        username = options["user"]
        if username and not User.objects.filter(username=username).exists():
            msg = f"User {username!r} does not exist."
            raise CommandError(msg)

        try:
            run = send_digests(
                include_weekly=options["include_weekly"],
                username=username,
                dry_run=options["dry_run"],
            )
        except ImproperlyConfigured as error:
            raise CommandError(str(error)) from error

        verb = "Would send" if run.dry_run else "Sent"
        self.stdout.write(
            f"{verb} {run.sent} digest(s); {run.skipped} skipped (nothing to report); "
            f"{run.already_sent} already sent today."
        )
        failed = run.failed
        if not username:
            updates = send_wish_updates(absolute_url, dry_run=run.dry_run)
            self.stdout.write(f"{verb} {len(updates.sent)} Secret Santa wish update(s).")
            failed += len(updates.failed)
            if not run.dry_run:
                erase_old_addresses()
        if failed:
            msg = f"{failed} email(s) could not be sent (see the log)."
            raise CommandError(msg)
