"""Explicit, administrator-editable conversions from generator settings."""
from decimal import Decimal, ROUND_HALF_UP

from catalogue.models import FieldChoice, MeasurementField, ModulationField, ModulationType
from .models import GeneratorMapping, ReferenceMapping


def source_values(config):
    mode = config['mode']
    centre = config['fc'] if mode != 'multitone' else config['mt_start'] + (config['mt_ncar'] - 1) * config['mt_spacing'] / 2
    values = {'frequency': centre, 'rate': config['fs'] / round(config['fs'] / config['baud'])}
    if mode == 'fsk':
        values['excursion'] = config['exc']
    if mode == 'mfsk':
        values.update(tone_count=config['m_value'], tone_spacing=config['spacing'])
    if mode == 'psk':
        values['phase_states'] = config['m_value']
    if mode == 'multitone':
        values.update(carrier_count=config['mt_ncar'], carrier_spacing=config['mt_spacing'])
    return values


def mapped_values(capture, mapping):
    sources = source_values(capture.config)
    values = {}
    for binding in mapping.bindings.select_related('field'):
        if binding.source in sources and binding.field.data_type in ('decimal', 'integer'):
            value = (Decimal(str(sources[binding.source])) * binding.multiplier).quantize(Decimal('0.00000001'), rounding=ROUND_HALF_UP)
            values[binding.field_id] = value
    return values


def seed_defaults():
    """Only missing records are inserted; administrators' mappings are retained."""
    definitions = {
        'frequency': ('Frequency', 'decimal', '', True),
        'modulation-type': ('Modulation Type', 'choice', '', True),
        'modulation-rate': ('Modulation Rate', 'decimal', 'Bauds', False),
        'excursion': ('Excursion', 'decimal', 'Hz', False),
        'tone-count': ('Tone Count', 'integer', '', False),
        'tone-spacing': ('Tone Spacing', 'decimal', 'Hz', False),
        'phase-states': ('Phase States', 'integer', '', False),
        'carrier-count': ('Carrier Count', 'integer', '', False),
        'carrier-spacing': ('Carrier Spacing', 'decimal', 'Hz', False),
    }
    fields = {}
    for key, (name, kind, unit, common) in definitions.items():
        fields[key], _ = MeasurementField.objects.get_or_create(key=key, defaults={'name': name, 'data_type': kind, 'unit': unit, 'common': common})
    modes = (
        ('fsk', 'FSK', [('frequency', 'frequency'), ('modulation-rate', 'rate'), ('excursion', 'excursion')]),
        ('psk', 'PSK', [('frequency', 'frequency'), ('modulation-rate', 'rate'), ('phase-states', 'phase_states')]),
        ('mfsk', 'MFSK', [('frequency', 'frequency'), ('modulation-rate', 'rate'), ('tone-count', 'tone_count'), ('tone-spacing', 'tone_spacing')]),
        ('multitone', 'Multitone', [('frequency', 'frequency'), ('modulation-rate', 'rate'), ('carrier-count', 'carrier_count'), ('carrier-spacing', 'carrier_spacing')]),
    )
    for mode, name, bindings in modes:
        modulation, _ = ModulationType.objects.get_or_create(name=name)
        mapping, created = GeneratorMapping.objects.get_or_create(mode=mode, defaults={'modulation': modulation})
        if created:
            if fields['modulation-type'].data_type == 'choice':
                FieldChoice.objects.get_or_create(field=fields['modulation-type'], value=name, defaults={'label': name})
            for key, source in bindings:
                field = fields[key]
                ReferenceMapping.objects.create(mapping=mapping, field=field, source=source)
                if not field.common:
                    ModulationField.objects.get_or_create(modulation=modulation, field=field)
