"""``makemessages`` with the options that keep the diffs of the catalogue small."""

from django.core.management.commands import makemessages


class Command(makemessages.Command):
    # A guess copies the translation of a similar text, to be checked one by one
    msgmerge_options = [*makemessages.Command.msgmerge_options, "--no-fuzzy-matching"]

    def add_arguments(self, parser):
        super().add_arguments(parser)
        # Line numbers change with every edit of the code, and git finds the text anyway
        parser.set_defaults(add_location="file")
