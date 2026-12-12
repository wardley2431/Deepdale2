import uuid
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


MODES = (('fsk', '2-FSK'), ('psk', 'M-PSK'), ('mfsk', 'M-FSK'), ('multitone', 'Multitone'))
SOURCES = (
    ('frequency', 'Carrier / multitone centre frequency (Hz)'),
    ('rate', 'Actual modulation rate (Bauds)'),
    ('excursion', 'FSK peak-to-peak excursion (Hz)'),
    ('tone_count', 'MFSK tone count'),
    ('tone_spacing', 'MFSK tone spacing (Hz)'),
    ('phase_states', 'PSK phase states'),
    ('carrier_count', 'Multitone carrier count'),
    ('carrier_spacing', 'Multitone carrier spacing (Hz)'),
)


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
            specific = {'fsk': {'excursion'}, 'mfsk': {'tone_count', 'tone_spacing'}, 'psk': {'phase_states'}, 'multitone': {'carrier_count', 'carrier_spacing'}}
            if self.source not in {'frequency', 'rate'} | specific[self.mapping.mode]:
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
