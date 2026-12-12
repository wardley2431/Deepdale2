import unicodedata
from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.forms import BaseInlineFormSet, inlineformset_factory

from training.forms import StyledFormMixin
from training.models import Course
from .models import Question, Test, TestQuestion


def normalized_text(value, case_sensitive=False):
    text = ' '.join(unicodedata.normalize('NFKC', str(value)).split())
    return text if case_sensitive else text.casefold()


class QuestionForm(StyledFormMixin, forms.ModelForm):
    choices_text = forms.CharField(required=False, widget=forms.Textarea(attrs={'rows': 7}), label='Answer choices', help_text='For single/select-all questions: one answer per line. Prefix each correct answer with *. Use 2–8 choices.')
    boolean_answer = forms.ChoiceField(required=False, choices=[('', 'Choose the correct value'), ('true', 'True'), ('false', 'False')], label='Correct true / false value')
    accepted_text = forms.CharField(required=False, widget=forms.Textarea(attrs={'rows': 4}), label='Accepted short answers', help_text='One accepted answer per line. Whitespace is normalized; case is ignored unless case-sensitive is selected. No fuzzy or manual marking.')

    class Meta:
        model = Question
        fields = ['prompt', 'kind', 'default_marks', 'explanation', 'expected_number', 'tolerance', 'case_sensitive', 'active']
        widgets = {'prompt': forms.Textarea(attrs={'rows': 4}), 'explanation': forms.Textarea(attrs={'rows': 3})}
        labels = {'tolerance': 'Numerical tolerance (±, inclusive)'}
        help_texts = {'default_marks': 'Suggested marks. Set the marks for each selected question in the Test builder.', 'explanation': 'Shown to trainees only after an Instructor releases their result.'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['tolerance'].required = False
        if self.instance.pk:
            self.initial['choices_text'] = '\n'.join(('* ' if choice.correct else '') + choice.text for choice in self.instance.choices.all())
            self.initial['boolean_answer'] = next(('true' if choice.position == 1 else 'false' for choice in self.instance.choices.all() if choice.correct), '')
            self.initial['accepted_text'] = '\n'.join(self.instance.accepted_answers.values_list('text', flat=True))
        self.style_fields()

    def clean(self):
        data = super().clean()
        self.parsed_choices, self.parsed_answers = [], []
        kind = data.get('kind')
        if kind != Question.Kind.NUMBER:
            data['expected_number'] = None
        data['tolerance'] = data.get('tolerance') or Decimal('0')
        if kind != Question.Kind.TEXT:
            data['case_sensitive'] = False
        if kind in (Question.Kind.SINGLE, Question.Kind.MULTIPLE):
            for line in data.get('choices_text', '').splitlines():
                if line.strip():
                    correct = line.lstrip().startswith('*')
                    text = line.lstrip()[1:].strip() if correct else line.strip()
                    if not text or len(text) > 500:
                        self.add_error('choices_text', 'Each choice must contain 1–500 characters.')
                    self.parsed_choices.append((text, correct))
            if not 2 <= len(self.parsed_choices) <= 8:
                self.add_error('choices_text', 'Provide 2–8 answer choices.')
            correct_count = sum(correct for text, correct in self.parsed_choices)
            if not correct_count or (kind == Question.Kind.SINGLE and correct_count != 1):
                self.add_error('choices_text', 'Single choice needs exactly one * correct answer; select-all needs at least one.')
            if len({normalized_text(text) for text, correct in self.parsed_choices}) != len(self.parsed_choices):
                self.add_error('choices_text', 'Answer choices must have different text.')
        elif kind == Question.Kind.BOOLEAN:
            if not data.get('boolean_answer'):
                self.add_error('boolean_answer', 'Choose True or False.')
            self.parsed_choices = [('True', data.get('boolean_answer') == 'true'), ('False', data.get('boolean_answer') == 'false')]
        elif kind == Question.Kind.NUMBER:
            if data.get('expected_number') is None:
                self.add_error('expected_number', 'Provide the expected numerical answer.')
        elif kind == Question.Kind.TEXT:
            self.parsed_answers = [line.strip() for line in data.get('accepted_text', '').splitlines() if line.strip()]
            if not 1 <= len(self.parsed_answers) <= 30 or any(len(text) > 500 for text in self.parsed_answers):
                self.add_error('accepted_text', 'Provide 1–30 accepted answers, each no longer than 500 characters.')
        return data


class TestForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Test
        fields = ['title', 'instructions', 'pass_percentage', 'active']
        widgets = {'instructions': forms.Textarea(attrs={'rows': 4})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.style_fields()


class TestQuestionForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = TestQuestion
        fields = ['question', 'position', 'marks']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['question'].queryset = Question.objects.filter(Q(active=True) | Q(pk=self.instance.question_id)).order_by('kind', 'prompt')
        self.style_fields()

    def validate_unique(self):
        # The complete formset validates both uniqueness rules before its ordered
        # rows are rebuilt in one transaction, so positions can be swapped.
        pass


class TestQuestionFormSet(BaseInlineFormSet):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.is_bound:
            for index, form in enumerate(self.forms, 1):
                if not form.instance.pk:
                    form.initial['position'] = index

    def clean(self):
        super().clean()
        if any(self.errors):
            return
        rows = [form.cleaned_data for form in self.forms if form.cleaned_data and not form.cleaned_data.get('DELETE')]
        if not rows:
            raise ValidationError('Select at least one question.')
        if len({row['question'].pk for row in rows}) != len(rows):
            raise ValidationError('Each question can appear only once in a Test.')
        if len({row['position'] for row in rows}) != len(rows):
            raise ValidationError('Give each question a different position.')


TestQuestions = inlineformset_factory(Test, TestQuestion, form=TestQuestionForm, formset=TestQuestionFormSet, extra=0, can_delete=True, min_num=1, validate_min=True, max_num=100, validate_max=True, absolute_max=200)


class AssignmentForm(StyledFormMixin, forms.Form):
    test = forms.ModelChoiceField(queryset=Test.objects.filter(active=True))
    course = forms.ModelChoiceField(queryset=Course.objects.filter(active=True))
    title = forms.CharField(max_length=150, required=False, help_text='Leave blank to use the Test title. Questions, marks, accepted answers and the pass threshold are frozen when assigned.')

    def __init__(self, *args, actor=None, **kwargs):
        super().__init__(*args, **kwargs)
        if actor:
            self.initial.setdefault('course', actor.current_course_id)
        self.style_fields()


class AnswerForm(StyledFormMixin, forms.Form):
    def __init__(self, *args, assignment, attempt, **kwargs):
        super().__init__(*args, **kwargs)
        self.questions = list(assignment.questions.prefetch_related('choices').all())
        answers = {answer.question_id: answer for answer in attempt.answers.prefetch_related('selected_choices')}
        for question in self.questions:
            common = {'label': question.prompt, 'required': False}
            choices = [(str(choice.pk), choice.text) for choice in question.choices.all()]
            if question.kind == Question.Kind.MULTIPLE:
                field = forms.MultipleChoiceField(choices=choices, widget=forms.CheckboxSelectMultiple, **common)
                field.help_text = 'Select all correct answers. Full marks require exactly the correct set; no partial or negative marks.'
            elif question.kind in (Question.Kind.SINGLE, Question.Kind.BOOLEAN):
                field = forms.ChoiceField(choices=[('', 'No answer selected')] + choices, widget=forms.RadioSelect, **common)
            elif question.kind == Question.Kind.NUMBER:
                field = forms.DecimalField(max_digits=24, decimal_places=8, **common)
            else:
                field = forms.CharField(max_length=500, **common)
            name = f'q_{question.pk}'
            self.fields[name] = field
            answer = answers.get(question.pk)
            if answer:
                if question.kind == Question.Kind.MULTIPLE:
                    self.initial[name] = [str(choice.pk) for choice in answer.selected_choices.all()]
                elif question.kind in (Question.Kind.SINGLE, Question.Kind.BOOLEAN):
                    self.initial[name] = next((str(choice.pk) for choice in answer.selected_choices.all()), '')
                else:
                    self.initial[name] = answer.number_value if question.kind == Question.Kind.NUMBER else answer.text_value
        self.style_fields()
        for field in self.fields.values():
            if isinstance(field.widget, forms.RadioSelect):
                field.widget.attrs.pop('class', None)

    @property
    def question_fields(self):
        return [(question, self[f'q_{question.pk}']) for question in self.questions]
