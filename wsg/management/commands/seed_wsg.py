from django.core.management.base import BaseCommand
from django.db import transaction
from wsg.references import seed_defaults


class Command(BaseCommand):
    help = 'Add missing WSG modulation/reference mappings without replacing administrator edits.'

    @transaction.atomic
    def handle(self, *args, **options):
        seed_defaults()
        self.stdout.write(self.style.SUCCESS('WSG mappings ready; existing settings preserved.'))
