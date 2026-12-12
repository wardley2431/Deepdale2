from django.core.management.base import BaseCommand
from accounts.permissions import create_role_groups
from catalogue.models import ModulationType, MeasurementField, ModulationField, FieldChoice, ScoringSettings

class Command(BaseCommand):
    help = 'Add only the initial FSK/PSK catalogue, scoring defaults and named roles. Existing settings are preserved.'
    def handle(self, *args, **options):
        create_role_groups()
        ScoringSettings.load()
        definitions = [
            ('start-time', 'Start Time', 'datetime', '', True),
            ('stop-time', 'Stop Time', 'datetime', '', True),
            ('frequency', 'Frequency', 'decimal', '', True),
            ('modulation-type', 'Modulation Type', 'choice', '', True),
            ('modulation-rate', 'Modulation Rate', 'decimal', 'Bauds', False),
            ('excursion', 'Excursion', 'decimal', 'Hz', False),
            ('smi', 'SMI', 'decimal', '', False),
            ('etd', 'ETD', 'decimal', 'ms', False),
            ('null-to-null-bandwidth', 'Null to Null Bandwidth', 'decimal', 'Hz', False),
            ('db-drop', 'DB Drop', 'decimal', 'DB', False),
            ('power-break', 'Power Break', 'decimal', '', False),
        ]
        fields = {}
        for order, (key, name, kind, unit, common) in enumerate(definitions):
            fields[key], _ = MeasurementField.objects.get_or_create(key=key, defaults={
                'name': name, 'data_type': kind, 'unit': unit, 'common': common, 'order': order})
        for name, keys in [('FSK', ['modulation-rate', 'excursion', 'smi', 'etd']),
                           ('PSK', ['modulation-rate', 'null-to-null-bandwidth', 'db-drop', 'power-break'])]:
            modulation, _ = ModulationType.objects.get_or_create(name=name)
            for key in keys:
                ModulationField.objects.get_or_create(modulation=modulation, field=fields[key])
            FieldChoice.objects.get_or_create(field=fields['modulation-type'], value=name, defaults={'label': name})
        self.stdout.write(self.style.SUCCESS('Initial catalogue and role permissions ready; existing values preserved.'))
