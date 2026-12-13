from django.core.management.base import BaseCommand
from django.db import transaction

from accounts.permissions import create_role_groups
from catalogue.mod1 import APPLICABLE, CHOICES, COMMON, DEFINITIONS, OLD_LABELS
from catalogue.models import CatalogueImport, FieldChoice, MeasurementField, ModulationField, ModulationType, ScoringSettings


class Command(BaseCommand):
    help = 'Install MOD1 comments once. Keep existing tasks, scoring settings and later catalogue edits.'

    @transaction.atomic
    def handle(self, *args, **options):
        create_role_groups()
        ScoringSettings.load()
        _, install = CatalogueImport.objects.get_or_create(name='mod1-comments-v1')
        if not install:
            self.stdout.write('MOD1 comments already installed. Existing catalogue preserved.')
            return

        fields = {}
        for order, (key, name, kind, unit) in enumerate(DEFINITIONS):
            field, created = MeasurementField.objects.get_or_create(key=key, defaults={
                'name': name, 'data_type': kind, 'unit': unit, 'common': key in COMMON, 'order': order,
            })
            fields[key] = field
            if not created and field.name == OLD_LABELS.get(key) and field.data_type == kind:
                field.name = name
                if field.key == 'db-drop' and field.unit == 'DB':
                    field.unit = 'dB'
                field.save(update_fields=['name', 'unit'])
            if field.data_type == 'choice':
                for index, value in enumerate(CHOICES.get(key, ())):
                    FieldChoice.objects.get_or_create(field=field, value=value, defaults={'label': value, 'order': index})

        for index, (name, keys) in enumerate(APPLICABLE.items()):
            modulation, _ = ModulationType.objects.get_or_create(name=name, defaults={'order': index})
            for key in keys:
                ModulationField.objects.get_or_create(modulation=modulation, field=fields[key])
        self.stdout.write(self.style.SUCCESS('MOD1 comments and role permissions ready.'))
