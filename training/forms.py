from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.forms import formset_factory

from accounts.models import Rank, User
from catalogue.mod1 import DEFINITIONS, calculate_references, suggested_references
from catalogue.models import FieldChoice, MeasurementField, ModulationField, ModulationType, ScoringSettings
from training.models import AssessmentGroup, Course, SignalFile, Task


class StyledFormMixin:
    def style_fields(self):
        for field in self.fields.values():
            if isinstance(field.widget, forms.CheckboxSelectMultiple):
                continue
            field.widget.attrs.setdefault('class', 'form-check-input' if isinstance(field.widget, forms.CheckboxInput) else 'form-select' if isinstance(field.widget, forms.Select) else 'form-control')


class CourseForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Course
        fields = ['name', 'description', 'start_date', 'end_date', 'active']
        widgets = {'description': forms.Textarea(attrs={'rows': 3}), 'start_date': forms.DateInput(attrs={'type': 'date'}), 'end_date': forms.DateInput(attrs={'type': 'date'})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.style_fields()

    def clean(self):
        data = super().clean()
        if data.get('start_date') and data.get('end_date') and data['end_date'] < data['start_date']:
            self.add_error('end_date', 'End date must be on or after the start date.')
        return data


class TraineeRowForm(StyledFormMixin, forms.Form):
    rank = forms.ModelChoiceField(queryset=Rank.objects.filter(active=True), required=False)
    first_name = forms.CharField(max_length=150)
    last_name = forms.CharField(max_length=150)
    username = forms.CharField(max_length=150, validators=User._meta.get_field('username').validators)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.style_fields()

    def clean_username(self):
        username = self.cleaned_data['username']
        if User.objects.filter(username=username).exists():
            raise ValidationError('This username already exists.')
        return username


class UniqueTraineeFormSet(forms.BaseFormSet):
    def clean(self):
        if any(self.errors):
            return
        usernames = [form.cleaned_data.get('username') for form in self.forms if form.cleaned_data and not form.cleaned_data.get('DELETE')]
        if len(usernames) != len(set(usernames)):
            raise ValidationError('Every trainee must have a different username.')


TraineeFormSet = formset_factory(TraineeRowForm, formset=UniqueTraineeFormSet, extra=3, can_delete=True, max_num=100, validate_max=True)


def applicable_fields(modulation_id, active=True):
    queryset = MeasurementField.objects.all()
    if active:
        queryset = queryset.filter(active=True)
    specific_ids = ModulationField.objects.filter(modulation_id=modulation_id).values_list('field_id', flat=True)
    return queryset.filter(Q(common=True) | Q(pk__in=specific_ids)).order_by('order', 'name')


def safe_id(value):
    try:
        value = int(value)
        return value if 0 < value <= 9223372036854775807 else None
    except (TypeError, ValueError, OverflowError):
        return None


def measurement_form_field(field):
    label = f'{field.name} ({field.unit})' if field.unit else field.name
    common = {'label': label, 'required': False}
    if field.data_type == 'decimal':
        result = forms.DecimalField(max_digits=24, decimal_places=8, **common)
    elif field.data_type == 'integer':
        result = forms.IntegerField(min_value=-9999999999999999, max_value=9999999999999999, **common)
    elif field.data_type == 'datetime':
        result = forms.DateTimeField(input_formats=['%Y-%m-%dT%H:%M', '%Y-%m-%d %H:%M', '%Y-%m-%dT%H:%M:%S'], widget=forms.DateTimeInput(format='%Y-%m-%dT%H:%M', attrs={'type': 'datetime-local'}), help_text='Zulu / UTC. Enter the date and time to the minute.', **common)
    elif field.data_type == 'choice':
        result = forms.ChoiceField(choices=[('', '---------')] + list(FieldChoice.objects.filter(field=field).order_by('order', 'label').values_list('value', 'label')), **common)
    else:
        result = forms.CharField(max_length=500, **common)
    return result


class SignalForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = SignalFile
        fields = ['name', 'description', 'modulation']
        widgets = {'description': forms.Textarea(attrs={'rows': 3})}

    def __init__(self, *args, modulation_id=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['modulation'].queryset = ModulationType.objects.filter(Q(active=True) | Q(pk=self.instance.modulation_id))
        chosen = safe_id(self.data.get('modulation') if self.is_bound else modulation_id or self.instance.modulation_id)
        definitions = applicable_fields(chosen) if chosen else MeasurementField.objects.none()
        if self.instance.pk and chosen == self.instance.modulation_id:
            existing_ids = self.instance.values.values_list('field_id', flat=True)
            definitions = MeasurementField.objects.filter(Q(pk__in=definitions.values('pk')) | Q(pk__in=existing_ids)).order_by('order', 'name')
        self.measurement_definitions = definitions
        values = {value.field_id: value.value for value in self.instance.values.select_related('field')} if self.instance.pk else {}
        self.mode = ModulationType.objects.filter(pk=chosen).values_list('name', flat=True).first() if chosen else None
        hints = suggested_references(self.mode) if self.mode and not self.instance.pk else {}
        for field in self.measurement_definitions:
            control = measurement_form_field(field)
            self.fields[f'value_{field.pk}'] = control
            suggestion = hints.get(field.key)
            if field.data_type == 'choice' and suggestion not in dict(control.choices):
                suggestion = None
            self.initial[f'value_{field.pk}'] = values.get(field.pk, suggestion)
            if field.key == 'etd' and field.unit == 'ms':
                control.help_text = 'Enter milliseconds. For example, 20 ms corresponds to 50 baud.'
            if field.key == 'modulation-rate' and self.mode in ('MSK', 'BPSK', 'QPSK', 'MTPSK'):
                control.help_text = 'Use the modulation rate measured in AM Detect.'
        self.style_fields()

    @property
    def measurements(self):
        return [self[f'value_{field.pk}'] for field in self.measurement_definitions]

    def fill_calculations(self):
        """Preview calculated references. Preserve invalid, custom and nonempty inputs."""
        from decimal import Decimal, ROUND_HALF_UP

        stock = {key: (kind, unit) for key, _, kind, unit in DEFINITIONS}
        entered, targets = {}, {}
        for field in self.measurement_definitions:
            if not field.active or field.data_type not in ('decimal', 'integer'):
                continue
            if (field.data_type, field.unit) != stock.get(field.key):
                continue
            name = f'value_{field.pk}'
            raw = self.data.get(name)
            if not raw:
                targets[field.key] = name
                continue
            try:
                entered[field.key] = self.fields[name].clean(raw)
            except ValidationError:
                continue
        data = self.data.copy()
        filled = []
        for key, value in calculate_references(self.mode, entered).items():
            name = targets.get(key)
            if not name or abs(value) >= 10 ** 16:
                continue
            rounded = Decimal(value).quantize(Decimal('0.00000001'), rounding=ROUND_HALF_UP)
            data[name] = format(rounded, 'f').rstrip('0').rstrip('.')
            filled.append(self.fields[name].label)
        self.data = data
        return filled

    def clean_modulation(self):
        modulation = self.cleaned_data['modulation']
        if self.instance.pk and modulation.pk != self.instance.modulation_id and self.instance.tasks.exists():
            raise ValidationError('A Signal File used by Tasks cannot change modulation. Create another Signal File for that modulation.')
        return modulation


class TaskForm(StyledFormMixin, forms.ModelForm):
    selected_fields = forms.ModelMultipleChoiceField(queryset=MeasurementField.objects.none(), widget=forms.CheckboxSelectMultiple, required=False, label='Comments assessed')
    screenshot_1_label = forms.CharField(max_length=200, required=False, label='Screenshot 1 instruction')
    screenshot_2_label = forms.CharField(max_length=200, required=False, label='Screenshot 2 instruction')
    assessment_fields = ['course', 'signal_file', 'selected_fields', 'exam_mode', 'assessment_group', 'time_mode', 'reference_time', 'lookback_minutes', 'screenshot_1_label', 'screenshot_2_label']

    class Meta:
        model = Task
        fields = ['name', 'description', 'course', 'signal_file', 'active', 'exam_mode', 'assessment_group', 'time_mode', 'reference_time', 'lookback_minutes']
        widgets = {'description': forms.Textarea(attrs={'rows': 4}), 'reference_time': forms.DateTimeInput(format='%Y-%m-%dT%H:%M', attrs={'type': 'datetime-local'})}
        help_texts = {'reference_time': 'Zulu / UTC. Required for recent-window scoring.', 'lookback_minutes': 'Optional duration in minutes: 30, 360, 1440, 10080, or another positive duration.'}

    def __init__(self, *args, actor=None, signal_id=None, **kwargs):
        super().__init__(*args, **kwargs)
        if actor and not self.instance.pk:
            self.initial['course'] = actor.current_course_id
        self.fields['course'].queryset = Course.objects.all()
        chosen = safe_id(self.data.get('signal_file') if self.is_bound else signal_id or self.instance.signal_file_id)
        signal = SignalFile.objects.filter(pk=chosen).select_related('modulation').first() if chosen else None
        self.comment_signal = signal
        self.relevant_ids = set(signal.available_fields().values_list('pk', flat=True)) if signal else set()
        same_signal = self.instance.pk and chosen == self.instance.signal_file_id
        self.saved_rules = {}
        if self.instance.pk:
            rules = dict(self.instance.selected_fields.values_list('field_id', 'expect_blank'))
            self.initial['selected_fields'] = list(rules)
            if same_signal:
                self.saved_rules = rules
            for requirement in self.instance.evidence_requirements.all():
                self.initial[f'screenshot_{requirement.position}_label'] = requirement.label

        if signal:
            # Allow any active comment, plus previously selected inactive ones
            # while editing the same Signal File. Never default a bound form.
            self.fields['selected_fields'].queryset = MeasurementField.objects.filter(
                Q(active=True) | Q(pk__in=self.saved_rules)
            ).order_by('order', 'name', 'pk')
            if not self.is_bound:
                self.initial['signal_file'] = signal.pk
                if not same_signal:
                    self.initial['selected_fields'] = sorted(self.relevant_ids)
        self.style_fields()

    def expects_blank(self, field_id):
        return self.saved_rules.get(field_id, field_id not in self.relevant_ids)

    @property
    def grouped_choices(self):
        if not self.comment_signal:
            return []
        reference_ids = {
            value.field_id for value in self.comment_signal.values.select_related('field')
            if value.value is not None
        }
        groups = {
            'common': ('Common comments', []),
            'specific': (f'{self.comment_signal.modulation.name} comments', []),
            'extra': ('Other active comments', []),
            'inactive': ('Previously selected inactive comments', []),
        }
        for choice in self['selected_fields']:
            field = choice.data['value'].instance
            if not field.active:
                group = 'inactive'
            elif field.common:
                group = 'common'
            elif field.pk in self.relevant_ids:
                group = 'specific'
            else:
                group = 'extra'
            blank = self.expects_blank(field.pk) or field.pk not in reference_ids
            groups[group][1].append((choice, field, blank))
        return [
            (kind, title, rows, any(choice.data['selected'] for choice, _, _ in rows))
            for kind, (title, rows) in groups.items() if rows
        ]

    def clean(self):
        data = super().clean()
        loaded = self.data.get('loaded_signal')
        if loaded is not None and safe_id(loaded) != getattr(data.get('signal_file'), 'pk', None):
            self.add_error('selected_fields', 'Reload the comments for the selected Signal File before saving.')
        group = data.get('assessment_group')
        if group and group.course_id != getattr(data.get('course'), 'pk', None):
            self.add_error('assessment_group', 'Assessment Group must belong to the selected Course.')
        if data.get('time_mode') == 'recent' and not data.get('reference_time'):
            self.add_error('reference_time', 'Set a reference Zulu date/time for recent-window scoring.')
        if data.get('screenshot_2_label') and not data.get('screenshot_1_label'):
            self.add_error('screenshot_1_label', 'Provide Screenshot 1 instruction before Screenshot 2.')
        if not data.get('selected_fields') and not data.get('screenshot_1_label'):
            raise ValidationError('Select at least one comment or require screenshot evidence.')
        if data.get('lookback_minutes') is not None and data['lookback_minutes'] <= 0:
            self.add_error('lookback_minutes', 'Look-back duration must be positive, or leave it blank for the reference minute only.')
        if self.instance.pk and self.instance.logs.filter(state='submitted').exists():
            if any(name in self.changed_data for name in self.assessment_fields):
                raise ValidationError('Assessment configuration is locked after a submitted Log exists. Create another Task for a changed assessment.')
        return data


class LogForm(StyledFormMixin, forms.Form):
    def __init__(self, *args, task, log, **kwargs):
        super().__init__(*args, **kwargs)
        self.measurement_definitions = [selection.field for selection in task.selected_fields.select_related('field').order_by('field__order', 'field__name')]
        values = {value.field_id: value.value for value in log.values.all()}
        for field in self.measurement_definitions:
            self.fields[f'value_{field.pk}'] = measurement_form_field(field)
            self.initial[f'value_{field.pk}'] = values.get(field.pk)
        for requirement in task.evidence_requirements.order_by('position'):
            self.fields[f'evidence_{requirement.position}'] = forms.FileField(required=False, label=requirement.label, widget=forms.ClearableFileInput(attrs={'accept': 'image/png,image/jpeg', 'data-evidence-input': str(requirement.position)}), help_text='Upload PNG/JPEG, or focus the paste area and press Ctrl+V. Save the draft to upload.')
            self.fields[f'remove_evidence_{requirement.position}'] = forms.BooleanField(required=False, label='Remove saved screenshot')
        self.style_fields()

    @property
    def measurements(self):
        return [self[f'value_{field.pk}'] for field in self.measurement_definitions]


class GroupForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = AssessmentGroup
        fields = ['name', 'course', 'description']
        widgets = {'description': forms.Textarea(attrs={'rows': 3})}

    def __init__(self, *args, actor=None, **kwargs):
        super().__init__(*args, **kwargs)
        if actor and not self.instance.pk:
            self.initial['course'] = actor.current_course_id
        self.style_fields()

    def clean_course(self):
        course = self.cleaned_data['course']
        if self.instance.pk and course.pk != self.instance.course_id and Task.objects.filter(assessment_group=self.instance).exists():
            raise ValidationError('A group with Tasks cannot be moved to another Course.')
        return course


class DefaultCourseForm(StyledFormMixin, forms.Form):
    course = forms.ModelChoiceField(queryset=Course.objects.all(), required=False, label='Default Course')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.style_fields()


class RankForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Rank
        fields = ['name', 'order', 'active']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.style_fields()


class ModulationForm(StyledFormMixin, forms.ModelForm):
    applicable_fields = forms.ModelMultipleChoiceField(queryset=MeasurementField.objects.filter(common=False), widget=forms.CheckboxSelectMultiple, required=False)

    class Meta:
        model = ModulationType
        fields = ['name', 'description', 'order', 'active']
        widgets = {'description': forms.Textarea(attrs={'rows': 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.initial['applicable_fields'] = list(ModulationField.objects.filter(modulation=self.instance).values_list('field_id', flat=True))
        self.style_fields()


class MeasurementFieldForm(StyledFormMixin, forms.ModelForm):
    applicable_modulations = forms.ModelMultipleChoiceField(
        queryset=ModulationType.objects.all(), widget=forms.CheckboxSelectMultiple, required=False,
        label='Relevant for', help_text='Select every modulation that uses this comment. Common comments apply to all modulations.',
    )
    choices_text = forms.CharField(required=False, widget=forms.Textarea(attrs={'rows': 5}), label='Predefined choices', help_text='One choice per line: value | label. Required for choice fields.')

    class Meta:
        model = MeasurementField
        fields = ['key', 'name', 'data_type', 'unit', 'default_marks', 'tolerance', 'common', 'active', 'order']
        help_texts = {
            'key': 'A unique identifier, for example pulse-width. Keep the key stable for existing mappings.',
            'unit': 'Use ms for measured durations. Start and stop are UTC timestamps.',
            'tolerance': 'Plus/minus tolerance, inclusive. For example ±5 accepts 95–105 when the reference is 100.',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.initial['applicable_modulations'] = list(self.instance.modulations.values_list('pk', flat=True))
            self.initial['choices_text'] = '\n'.join(f'{choice.value} | {choice.label}' for choice in FieldChoice.objects.filter(field=self.instance).order_by('order'))
        self.style_fields()

    def clean(self):
        data = super().clean()
        parsed = []
        for line in data.get('choices_text', '').splitlines():
            if not line.strip():
                continue
            value, _, label = line.partition('|')
            value, label = value.strip(), label.strip() or value.strip()
            if not value or len(value) > 120 or len(label) > 120:
                self.add_error('choices_text', 'Each value and label must contain 1–120 characters.')
            parsed.append((value, label))
        if len({value for value, label in parsed}) != len(parsed):
            self.add_error('choices_text', 'Choice values must be unique.')
        if data.get('data_type') == 'choice' and not parsed:
            self.add_error('choices_text', 'Add at least one predefined choice.')
        if self.instance.pk and self.instance.data_type != data.get('data_type'):
            from training.models import LogValue, SignalValue, TaskField
            if SignalValue.objects.filter(field=self.instance).exists() or LogValue.objects.filter(field=self.instance).exists() or TaskField.objects.filter(field=self.instance).exists():
                self.add_error('data_type', 'Data type is locked once this field is used. Create a new field for a different type.')
        self.parsed_choices = parsed
        return data


class ScoringSettingsForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = ScoringSettings
        fields = ['irrelevant_penalty', 'screenshot_marks', 'pass_percentage']
        labels = {'irrelevant_penalty': 'Irrelevant-field penalty magnitude (deducted)', 'screenshot_marks': 'Marks per required screenshot', 'pass_percentage': 'Assessment Group pass percentage'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.style_fields()
