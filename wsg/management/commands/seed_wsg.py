from django.core.management.base import BaseCommand
from django.db import transaction
from wsg.references import seed_defaults


class Command(BaseCommand):
    help = 'Install WSG2 comment mappings once while preserving administrator edits.'

    @transaction.atomic
    def handle(self, *args, **options):
        if not seed_defaults():
            self.stdout.write(self.style.WARNING('WSG comment import skipped. Run seed_catalogue, then seed_wsg.'))
            return
        self.stdout.write(self.style.SUCCESS('WSG mappings ready; existing settings preserved.'))
