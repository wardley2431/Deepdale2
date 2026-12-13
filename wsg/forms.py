from django import forms
from django.forms import inlineformset_factory

from catalogue.models import MeasurementField
from training.forms import SignalForm, StyledFormMixin
from training.models import SignalFile
from .models import GeneratorMapping, ReferenceMapping, SOURCES, allowed_sources
from .references import COMMENT_BINDINGS, mapped_values, review_modulation


class CaptureReferenceForm(SignalForm):
    def __init__(self, *args, capture, mapping, **kwargs):
        modulation = review_modulation(capture.config, mapping)
        kwargs['instance'] = SignalFile(modulation=modulation)
        # SignalForm builds dynamic measurement fields from bound modulation
        # data. Supply the server-owned mapping even though the selector is
        # disabled and therefore omitted by browsers when the form is posted.
        data = args[0] if args else kwargs.get('data')
        if data is not None:
            data = data.copy()
            data['modulation'] = str(modulation.pk)
            if args:
                args = (data, *args[1:])
            else:
                kwargs['data'] = data
        super().__init__(*args, **kwargs)
        self.fields['modulation'].disabled = True
        self.initial['name'] = str(capture)
        self.initial['description'] = 'Generated training capture. Reference values reviewed by the Instructor.'
        # A removed generator binding must also suppress overlapping catalogue
        # suggestions, e.g. bits per baud for BPSK or the MFSK level count.
        source_keys = {key for key, _ in COMMENT_BINDINGS[mapping.mode]}
        for field in self.measurement_definitions:
            if field.key in source_keys:
                self.initial[f'value_{field.pk}'] = None
        values = mapped_values(capture, mapping)
        for binding in mapping.bindings.select_related('field'):
            name = f'value_{binding.field_id}'
            if name in self.fields and binding.field_id in values:
                self.initial[name] = values[binding.field_id]
                source = dict(SOURCES)[binding.source]
                self.fields[name].help_text = (
                    f'Generator source: {source}. Conversion multiplier: {binding.multiplier}. '
                    f'Confirm this matches the configured field unit. {self.fields[name].help_text}'
                ).strip()
        if modulation.name == 'MTPSK' and capture.config.get('mt_mod') == 'psk':
            subtype = {2: 'MTBPSK', 4: 'MTQPSK'}.get(capture.config.get('mt_psk_m'))
            for field in self.measurement_definitions:
                if field.key == 'tone-modulation' and field.data_type == 'choice' and field.choices.filter(value=subtype).exists():
                    self.initial[f'value_{field.pk}'] = subtype


class MappingForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = GeneratorMapping
        fields = ['modulation']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.style_fields()


class BindingForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = ReferenceMapping
        fields = ['field', 'source', 'multiplier']

    def __init__(self, *args, mode=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['field'].queryset = MeasurementField.objects.filter(data_type__in=['decimal', 'integer'])
        if mode:
            available = allowed_sources(mode)
            self.fields['source'].choices = [
                item for item in self.fields['source'].choices if not item[0] or item[0] in available
            ]
        self.style_fields()


BindingFormSet = inlineformset_factory(GeneratorMapping, ReferenceMapping, form=BindingForm, extra=1, can_delete=True, max_num=32, validate_max=True)
