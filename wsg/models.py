import uuid
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


MODES = (('fsk', '2-FSK'), ('psk', 'M-PSK'), ('mfsk', 'M-FSK'), ('multitone', 'Multitone'))
SOURCES = (
    ('frequency', 'Carrier / multitone centre frequency (Hz)'),
    ('rate', 'Actual modulation rate (Bauds)'),
    ('excursion', 'Peak-to-peak excursion (Hz)'),
    ('tone_count', 'Number of frequency levels'),
    ('tone_spacing', 'Shift (Hz)'),
    ('phase_states', 'PSK phase states'),
    ('carrier_count', 'Multitone carrier count'),
    ('carrier_spacing', 'Multitone carrier spacing (Hz)'),
    ('etd', 'Element time duration (ms)'),
    ('smi', 'Shift modulation index'),
    ('bits_per_baud', 'Bits per baud'),
    ('data_rate', 'Data rate (bits/s)'),
    ('centre_frequency', 'Centre frequency (Hz)'),
    ('simultaneous_levels', 'Number of simultaneous levels'),
    ('overall_bandwidth', 'First to last tone centre (Hz)'),
    ('power_break', 'Tone collapse power (MTBPSK or MTQPSK)'),
    ('null_bandwidth', 'Nominal PSK null-to-null bandwidth (Hz)'),
)

# A source may apply only to a subset of a mode, e.g. ETD for all-FSK multitone.
MODE_SOURCES = {
    'fsk': {'excursion', 'etd', 'smi'},
    'mfsk': {'tone_count', 'tone_spacing', 'centre_frequency', 'simultaneous_levels',
             'excursion', 'etd', 'bits_per_baud', 'data_rate'},
    'psk': {'phase_states', 'bits_per_baud', 'data_rate', 'null_bandwidth'},
    'multitone': {'carrier_count', 'carrier_spacing', 'centre_frequency', 'simultaneous_levels',
                  'tone_count', 'overall_bandwidth', 'power_break', 'excursion', 'etd', 'smi'},
}


def allowed_sources(mode):
    return {'frequency', 'rate'} | MODE_SOURCES[mode]


class GeneratorMapping(models.Model):
    mode = models.CharField(max_length=12, choices=MODES, unique=True)
    modulation = models.ForeignKey('catalogue.ModulationType', on_delete=models.PROTECT)

    class Meta:
        ordering = ['mode']

    def __str__(self):
        return f'{self.get_mode_display()} → {self.modulation}'


class ReferenceMapping(models.Model):
    mapping = models.ForeignKey(GeneratorMapping, on_delete=models.CASCADE, related_name='bindings')
    field = models.ForeignKey('catalogue.MeasurementField', on_delete=models.PROTECT)
    source = models.CharField(max_length=20, choices=SOURCES)
    multiplier = models.DecimalField(max_digits=18, decimal_places=8, default=Decimal('1'), help_text='Multiply the source value to match the field unit. For Hz to MHz use 0.000001.')

    class Meta:
        ordering = ['field__order', 'field__name']
        constraints = [models.UniqueConstraint(fields=['mapping', 'field'], name='unique_wsg_field_mapping')]

    def clean(self):
        if self.field_id and self.field.data_type not in ('decimal', 'integer'):
            raise ValidationError({'field': 'Generator numeric sources require a decimal or integer measurement field.'})
        if self.mapping_id:
            if self.source not in allowed_sources(self.mapping.mode):
                raise ValidationError({'source': 'This source is not produced by the selected generator mode.'})


class GeneratedCapture(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    creator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    signal_file = models.OneToOneField('training.SignalFile', on_delete=models.CASCADE, null=True, blank=True, related_name='wsg_capture')
    created_at = models.DateTimeField(auto_now_add=True)
    config = models.JSONField()
    metadata = models.JSONField()
    plots = models.JSONField(default=dict)
    pcm = models.BinaryField()
    csv_preview = models.BinaryField()

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'Capture {str(self.pk)[:8]}'
