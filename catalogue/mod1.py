"""Starter comment definitions. The database controls applicability after install."""

DIRECT = ('OOK', 'FSK', 'MSK', 'BPSK', 'QPSK')
SIDEBAND = ('MFSK', 'MFC', 'MTPSK', 'MTFSK')
MODULATIONS = ('OOK', 'FSK', 'MFSK', 'MFC', 'MSK', 'BPSK', 'QPSK', 'MTPSK', 'MTFSK')
# Higher order PSK, mixed captures and earlier tasks continue to use these.
FALLBACKS = ('PSK', 'Multitone')
COMMON = ('start-time', 'stop-time', 'frequency', 'modulation-type', 'carrier-modulation')

# Stable keys are also used in WSG mappings and scoring snapshots.
DEFINITIONS = (
    ('start-time', 'Start Time', 'datetime', ''),
    ('stop-time', 'Stop Time', 'datetime', ''),
    ('frequency', 'Frequency', 'decimal', ''),
    ('modulation-type', 'Modulation Type', 'choice', ''),
    ('carrier-modulation', 'Carrier modulation', 'choice', ''),
    ('subcarrier-modulation', 'Sub-carrier modulation', 'choice', ''),
    ('carrier-condition', 'Carrier condition', 'choice', ''),
    ('centre-frequency', 'Centre frequency', 'decimal', 'Hz'),
    ('tone-count', 'Number of frequency levels', 'integer', ''),
    ('simultaneous-levels', 'Number of simultaneous levels', 'integer', ''),
    ('etd', 'Element time duration (ETD)', 'decimal', 'ms'),
    ('modulation-rate', 'Modulation Rate', 'decimal', 'Bauds'),
    ('excursion', 'Excursion', 'decimal', 'Hz'),
    ('tone-spacing', 'Shift', 'decimal', 'Hz'),
    ('smi', 'SMI', 'decimal', ''),
    ('bits-per-baud', 'Bits per baud', 'integer', ''),
    ('data-rate', 'Data rate', 'decimal', 'bps'),
    ('null-to-null-bandwidth', 'Null-to-null bandwidth', 'decimal', 'Hz'),
    ('db-drop', 'Lobe drop', 'decimal', 'dB'),
    ('minor-lobes', 'Minor lobes per major lobe', 'integer', ''),
    ('power-break', 'Power collapse', 'decimal', ''),
    ('phase-states', 'Phase States', 'integer', ''),
    ('carrier-count', 'Number of modulated tones', 'integer', ''),
    ('tone-modulation', 'Tone modulation', 'choice', ''),
    ('all-levels-active', 'All levels simultaneously active', 'choice', ''),
    ('carrier-spacing', 'Shift between carriers', 'decimal', 'Hz'),
    ('overall-bandwidth', 'Overall bandwidth', 'decimal', 'Hz'),
    ('pilot-present', 'Pilot tone present', 'choice', ''),
    ('pilot-frequency', 'Pilot tone frequency', 'decimal', 'Hz'),
    ('additional-shift', 'Additional shift', 'decimal', 'Hz'),
    ('shift-from-tone', 'Additional shift from tone', 'integer', ''),
    ('shift-to-tone', 'Additional shift to tone', 'integer', ''),
    ('tonal-banks', 'Number of tonal banks', 'integer', ''),
)

CHOICES = {
    'modulation-type': MODULATIONS + FALLBACKS,
    'carrier-modulation': DIRECT + ('AM', 'PSK'),
    'subcarrier-modulation': tuple('SSB ' + name for name in SIDEBAND),
    'carrier-condition': ('Suppressed', 'Reduced', 'Full'),
    'tone-modulation': ('MTBPSK', 'MTQPSK'),
    'all-levels-active': ('Yes', 'No'),
    'pilot-present': ('Yes', 'No'),
}

KEYING = ('etd', 'modulation-rate')
FSK = KEYING + ('excursion', 'smi')
STACK = ('subcarrier-modulation', 'carrier-condition', 'centre-frequency', 'tone-count', 'simultaneous-levels')
MULTILEVEL = STACK + KEYING + ('excursion', 'tone-spacing')
DATA = ('bits-per-baud', 'data-rate')
LOBES = ('db-drop', 'null-to-null-bandwidth')
PSK = LOBES + ('modulation-rate', 'minor-lobes', 'power-break') + DATA
ADDITIONAL = ('pilot-present', 'pilot-frequency', 'additional-shift', 'shift-from-tone', 'shift-to-tone', 'tonal-banks')
MULTITONE = STACK + ('carrier-count', 'all-levels-active', 'carrier-spacing', 'overall-bandwidth') + ADDITIONAL

APPLICABLE = {
    'OOK': KEYING,
    'FSK': FSK,
    'MFSK': MULTILEVEL + DATA,
    'MFC': MULTILEVEL,
    'MSK': LOBES + ('modulation-rate', 'excursion', 'smi'),
    'BPSK': PSK,
    'QPSK': PSK,
    'MTPSK': MULTITONE + ('modulation-rate', 'power-break', 'tone-modulation'),
    'MTFSK': MULTITONE + FSK,
    'PSK': LOBES + ('modulation-rate', 'power-break', 'phase-states'),
    'Multitone': ('modulation-rate', 'carrier-count', 'carrier-spacing'),
}

# Applied only on the first upgrade, only to the previous stock display labels.
OLD_LABELS = {
    'tone-count': 'Tone Count', 'tone-spacing': 'Tone Spacing',
    'carrier-count': 'Carrier Count', 'carrier-spacing': 'Carrier Spacing',
    'etd': 'ETD', 'null-to-null-bandwidth': 'Null to Null Bandwidth',
    'db-drop': 'DB Drop', 'power-break': 'Power Break',
}


def suggested_references(name):
    """Instructor-only starting values. Do not use these to score a log."""
    values = {'modulation-type': name}
    if name in DIRECT or name == 'PSK':
        values['carrier-modulation'] = name
    if name in SIDEBAND:
        values.update({'carrier-modulation': 'AM', 'subcarrier-modulation': 'SSB ' + name,
                       'carrier-condition': 'Suppressed'})
    if name == 'MFSK':
        values['simultaneous-levels'] = 1
    if name == 'MSK':
        values.update({'smi': '0.5', 'db-drop': '23.7'})
    if name in ('BPSK', 'QPSK'):
        values.update({'db-drop': '13.7', 'minor-lobes': 2,
                       'bits-per-baud': 1 if name == 'BPSK' else 2,
                       'power-break': 2 if name == 'BPSK' else 4})
    if name in ('MTPSK', 'MTFSK'):
        values['all-levels-active'] = 'Yes'
    return values


def calculate_references(mode, entered):
    """Fill gaps in a manual reference using stock units, never trainee inputs."""
    from decimal import Decimal

    result = dict(entered)
    if mode in ('OOK', 'FSK', 'MFSK', 'MFC', 'MTFSK'):
        if result.get('etd', 0) > 0:
            result.setdefault('modulation-rate', Decimal(1000) / result['etd'])
        if result.get('modulation-rate', 0) > 0:
            result.setdefault('etd', Decimal(1000) / result['modulation-rate'])

    levels = result.get('tone-count', 0)
    if mode == 'MFSK' and levels >= 2 and levels & (levels - 1) == 0:
        result.setdefault('bits-per-baud', levels.bit_length() - 1)
    if mode in ('MFSK', 'MFC') and levels > 1 and 'tone-spacing' in result:
        result.setdefault('excursion', (levels - 1) * result['tone-spacing'])

    rate = result.get('modulation-rate', 0)
    if rate > 0:
        if mode in ('FSK', 'MTFSK') and 'excursion' in result:
            result.setdefault('smi', result['excursion'] / rate)
        if mode == 'MSK':
            result.setdefault('excursion', rate / 2)
        if mode in ('BPSK', 'QPSK'):
            result.setdefault('null-to-null-bandwidth', 2 * rate)
        if mode in ('BPSK', 'QPSK', 'MFSK') and 'bits-per-baud' in result:
            result.setdefault('data-rate', rate * result['bits-per-baud'])
    return {key: value for key, value in result.items() if key not in entered}
