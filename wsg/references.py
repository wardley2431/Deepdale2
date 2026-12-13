"""Administrator-editable conversions from generator settings to reviewed references."""
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction

from catalogue.models import CatalogueImport, MeasurementField, ModulationType
from .engine import ensure_sps, is_pow2
from .models import GeneratorMapping, ReferenceMapping


DEFAULT_NAMES = {'fsk': 'FSK', 'psk': 'PSK', 'mfsk': 'MFSK', 'multitone': 'Multitone'}


def review_modulation(config, mapping):
    """Resolve a stock generator family without overriding a custom destination."""
    mode = mapping.mode
    base = mapping.modulation
    if base.name != DEFAULT_NAMES[mode]:
        return base
    name = None
    if mode == 'psk':
        name = {2: 'BPSK', 4: 'QPSK'}.get(config['m_value'])
    elif mode == 'mfsk' and not is_pow2(config['m_value']):
        name = 'MFC'
    elif mode == 'multitone':
        name = {'psk': 'MTPSK', 'fsk': 'MTFSK'}.get(config['mt_mod'])
    return (ModulationType.objects.filter(name=name, active=True).first() or base) if name else base


def source_values(config):
    """Use the actual rounded symbol length and native units before any conversion."""
    mode = config['mode']
    sps = ensure_sps(config['fs'], config['baud'])
    rate = Decimal(config['fs']) / sps
    frequency = Decimal(str(config['fc']))
    values = {'frequency': frequency, 'rate': rate}
    if mode in ('fsk', 'mfsk') or (mode == 'multitone' and config['mt_mod'] == 'fsk'):
        values['etd'] = Decimal(1000 * sps) / config['fs']
    if mode == 'fsk' or (mode == 'multitone' and config['mt_mod'] == 'fsk'):
        excursion = Decimal(str(config['exc' if mode == 'fsk' else 'mt_exc']))
        values.update(excursion=excursion, smi=excursion / rate)
    if mode in ('mfsk', 'psk'):
        levels = config['m_value']
        if is_pow2(levels):
            bits = levels.bit_length() - 1
            values.update(bits_per_baud=bits, data_rate=rate * bits)
        if mode == 'mfsk':
            shift = Decimal(str(config['spacing']))
            values.update(tone_count=levels, tone_spacing=shift, excursion=(levels - 1) * shift,
                          centre_frequency=frequency, simultaneous_levels=1)
        else:
            values.update(phase_states=levels, null_bandwidth=2 * rate)
    if mode == 'multitone':
        count = config['mt_ncar']
        spacing = Decimal(str(config['mt_spacing']))
        bandwidth = (count - 1) * spacing
        centre = Decimal(str(config['mt_start'])) + bandwidth / 2
        values.update(frequency=centre, centre_frequency=centre, carrier_count=count,
                      carrier_spacing=spacing, simultaneous_levels=count, overall_bandwidth=bandwidth)
        if config['mt_mod'] == 'psk':
            values['tone_count'] = count
            if config['mt_psk_m'] in (2, 4):
                values['power_break'] = config['mt_psk_m']
        elif config['mt_mod'] == 'fsk':
            # Adjacent carriers may share one of the two frequencies.
            half = values['excursion'] / 2
            values['tone_count'] = len({index * spacing + delta for index in range(count) for delta in (-half, half)})
    return values


def mapped_values(capture, mapping):
    sources = source_values(capture.config)
    values = {}
    for binding in mapping.bindings.select_related('field'):
        if binding.source in sources and binding.field.data_type in ('decimal', 'integer'):
            value = (Decimal(sources[binding.source]) * binding.multiplier).quantize(Decimal('0.00000001'), rounding=ROUND_HALF_UP)
            # Never round a fractional conversion into a whole count or insert
            # a value the measurement form cannot represent.
            if abs(value) >= Decimal('1e16'):
                continue
            if binding.field.data_type == 'integer':
                if value != value.to_integral_value():
                    continue
                value = int(value)
            values[binding.field_id] = value
    return values


# Bindings from the first WSG2 release. Never recreate deleted rows on an upgrade.
ORIGINAL = {
    'fsk': [('excursion', 'excursion')],
    'psk': [('phase-states', 'phase_states')],
    'mfsk': [('tone-count', 'tone_count'), ('tone-spacing', 'tone_spacing')],
    'multitone': [('carrier-count', 'carrier_count'), ('carrier-spacing', 'carrier_spacing')],
}

BIT_RATE = [('bits-per-baud', 'bits_per_baud'), ('data-rate', 'data_rate')]
SIDEBAND = [('centre-frequency', 'centre_frequency'), ('simultaneous-levels', 'simultaneous_levels')]
COMMENT_BINDINGS = {
    'fsk': [('etd', 'etd'), ('smi', 'smi')],
    'psk': BIT_RATE + [('null-to-null-bandwidth', 'null_bandwidth')],
    'mfsk': SIDEBAND + BIT_RATE + [('etd', 'etd'), ('excursion', 'excursion')],
    'multitone': SIDEBAND + [('etd', 'etd'), ('excursion', 'excursion'), ('smi', 'smi'),
                              ('overall-bandwidth', 'overall_bandwidth'), ('power-break', 'power_break'),
                              ('tone-count', 'tone_count')],
}


@transaction.atomic
def seed_defaults():
    """Install once, including on existing Pis, without resetting operator edits."""
    if not CatalogueImport.objects.filter(name='mod1-comments-v1').exists():
        # Deliberately disabled on some installations. Retry after seed_catalogue.
        return False
    _, first_import = CatalogueImport.objects.get_or_create(name='wsg-mod1-v1')
    if not first_import:
        return True
    fields = MeasurementField.objects.in_bulk(field_name='key')
    for mode, name in DEFAULT_NAMES.items():
        mapping = GeneratorMapping.objects.filter(mode=mode).select_related('modulation').first()
        if mapping is None:
            modulation = ModulationType.objects.filter(name=name).first()
            if modulation is None:
                continue
            mapping = GeneratorMapping.objects.create(mode=mode, modulation=modulation)
            initial = [('frequency', 'frequency'), ('modulation-rate', 'rate')] + ORIGINAL[mode]
            for key, source in initial:
                field = fields.get(key)
                if field and field.data_type in ('decimal', 'integer'):
                    ReferenceMapping.objects.create(mapping=mapping, field=field, source=source)
        if mapping.modulation.name != name:
            continue
        for key, source in COMMENT_BINDINGS[mode]:
            field = fields.get(key)
            if field and field.data_type in ('decimal', 'integer'):
                ReferenceMapping.objects.get_or_create(mapping=mapping, field=field, defaults={'source': source})
    return True
