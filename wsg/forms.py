from django import forms
from django.forms import inlineformset_factory

from catalogue.models import MeasurementField
from training.forms import SignalForm, StyledFormMixin
from training.models import SignalFile
from .models import GeneratorMapping, ReferenceMapping, SOURCES
from .references import mapped_values


class CaptureReferenceForm(SignalForm):
    def __init__(self, *args, capture, mapping, **kwargs):
        kwargs['instance'] = SignalFile(modulation=mapping.modulation)
        # SignalForm builds dynamic measurement fields from bound modulation
        # data. Supply the server-owned mapping even though the selector is
        # disabled and therefore omitted by browsers when the form is posted.
        data = args[0] if args else kwargs.get('data')
        if data is not None:
            data = data.copy()
            data['modulation'] = str(mapping.modulation_id)
            if args:
                args = (data, *args[1:])
            else:
                kwargs['data'] = data
        super().__init__(*args, **kwargs)
        self.fields['modulation'].disabled = True
        self.initial['name'] = str(capture)
        self.initial['description'] = 'Generated training capture. Reference values reviewed by the Instructor.'
        for field_id, value in mapped_values(capture, mapping).items():
            self.initial[f'value_{field_id}'] = value
        for binding in mapping.bindings.select_related('field'):
            name = f'value_{binding.field_id}'
            if name in self.fields:
                self.fields[name].help_text = f'Generator source: {dict(SOURCES)[binding.source]}. Conversion multiplier: {binding.multiplier}. Confirm this matches the configured field unit.'
        for field in self.measurement_definitions:
            if field.key == 'modulation-type' and field.data_type == 'choice':
                choice = field.choices.filter(value=mapping.modulation.name).first()
                if choice:
                    self.initial[f'value_{field.pk}'] = choice.value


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

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['field'].queryset = MeasurementField.objects.filter(data_type__in=['decimal', 'integer'])
        self.style_fields()


BindingFormSet = inlineformset_factory(GeneratorMapping, ReferenceMapping, form=BindingForm, extra=1, can_delete=True, max_num=32, validate_max=True)
