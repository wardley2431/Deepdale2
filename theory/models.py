from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator, MaxValueValidator
from django.db import models


MARK_VALIDATORS = [MinValueValidator(Decimal('0.001')), MaxValueValidator(Decimal('1000'))]
PERCENT_VALIDATORS = [MinValueValidator(0), MaxValueValidator(100)]


class Question(models.Model):
    class Kind(models.TextChoices):
        SINGLE = 'single', 'Multiple choice — one answer'
        MULTIPLE = 'multiple', 'Multiple choice — select all correct answers'
        BOOLEAN = 'boolean', 'True / false'
        NUMBER = 'number', 'Numerical answer'
        TEXT = 'text', 'Accepted short text'

    prompt = models.TextField(max_length=2000)
    kind = models.CharField(max_length=12, choices=Kind.choices)
    explanation = models.TextField(blank=True, max_length=4000)
    default_marks = models.DecimalField(max_digits=10, decimal_places=3, default=1, validators=MARK_VALIDATORS)
    expected_number = models.DecimalField(max_digits=24, decimal_places=8, null=True, blank=True)
    tolerance = models.DecimalField(max_digits=24, decimal_places=8, default=0, validators=[MinValueValidator(0)])
    case_sensitive = models.BooleanField(default=False)
    active = models.BooleanField(default=True)
    creator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='theory_questions')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at', 'pk']

    def __str__(self):
        return self.prompt[:100]


class Choice(models.Model):
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name='choices')
    position = models.PositiveSmallIntegerField()
    text = models.CharField(max_length=500)
    correct = models.BooleanField(default=False)

    class Meta:
        ordering = ['position', 'pk']
        constraints = [models.UniqueConstraint(fields=['question', 'position'], name='theory_question_choice_position')]

    def __str__(self):
        return self.text


class AcceptedAnswer(models.Model):
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name='accepted_answers')
    text = models.CharField(max_length=500)

    class Meta:
        ordering = ['pk']


class Test(models.Model):
    title = models.CharField(max_length=150)
    instructions = models.TextField(blank=True, max_length=6000)
    pass_percentage = models.DecimalField(max_digits=6, decimal_places=3, default=80, validators=PERCENT_VALIDATORS)
    active = models.BooleanField(default=True)
    creator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='theory_tests')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['title', 'pk']

    def __str__(self):
        return self.title


class TestQuestion(models.Model):
    test = models.ForeignKey(Test, on_delete=models.CASCADE, related_name='questions')
    question = models.ForeignKey(Question, on_delete=models.PROTECT, related_name='test_entries')
    position = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(100)])
    marks = models.DecimalField(max_digits=10, decimal_places=3, default=1, validators=MARK_VALIDATORS)

    class Meta:
        ordering = ['position', 'pk']
        constraints = [
            models.UniqueConstraint(fields=['test', 'position'], name='theory_test_question_position'),
            models.UniqueConstraint(fields=['test', 'question'], name='theory_test_question_once'),
        ]


class Assignment(models.Model):
    """An immutable assessment version copied from the bank when assigned."""
    test = models.ForeignKey(Test, on_delete=models.PROTECT, related_name='assignments')
    course = models.ForeignKey('training.Course', on_delete=models.CASCADE, related_name='theory_assignments')
    title = models.CharField(max_length=150)
    instructions = models.TextField(blank=True)
    pass_percentage = models.DecimalField(max_digits=6, decimal_places=3)
    active = models.BooleanField(default=True)
    creator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='theory_assignments')
    created_at = models.DateTimeField(auto_now_add=True)
    released_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at', '-pk']

    def __str__(self):
        return f'{self.title} / {self.course}'


class AssignmentQuestion(models.Model):
    assignment = models.ForeignKey(Assignment, on_delete=models.CASCADE, related_name='questions')
    source_question = models.ForeignKey(Question, on_delete=models.SET_NULL, null=True, related_name='snapshots')
    position = models.PositiveSmallIntegerField()
    prompt = models.TextField()
    kind = models.CharField(max_length=12, choices=Question.Kind.choices)
    explanation = models.TextField(blank=True)
    marks = models.DecimalField(max_digits=10, decimal_places=3)
    expected_number = models.DecimalField(max_digits=24, decimal_places=8, null=True, blank=True)
    tolerance = models.DecimalField(max_digits=24, decimal_places=8)
    case_sensitive = models.BooleanField(default=False)

    class Meta:
        ordering = ['position', 'pk']
        constraints = [models.UniqueConstraint(fields=['assignment', 'position'], name='theory_snapshot_question_position')]


class AssignmentChoice(models.Model):
    question = models.ForeignKey(AssignmentQuestion, on_delete=models.CASCADE, related_name='choices')
    position = models.PositiveSmallIntegerField()
    text = models.CharField(max_length=500)
    correct = models.BooleanField(default=False)

    class Meta:
        ordering = ['position', 'pk']
        constraints = [models.UniqueConstraint(fields=['question', 'position'], name='theory_snapshot_choice_position')]


class AssignmentAcceptedAnswer(models.Model):
    question = models.ForeignKey(AssignmentQuestion, on_delete=models.CASCADE, related_name='accepted_answers')
    text = models.CharField(max_length=500)

    class Meta:
        ordering = ['pk']


class Attempt(models.Model):
    class State(models.TextChoices):
        DRAFT = 'draft', 'Draft'
        SUBMITTED = 'submitted', 'Submitted'

    assignment = models.ForeignKey(Assignment, on_delete=models.CASCADE, related_name='attempts')
    trainee = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='theory_attempts')
    state = models.CharField(max_length=12, choices=State.choices, default=State.DRAFT)
    created_at = models.DateTimeField(auto_now_add=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    released_at = models.DateTimeField(null=True, blank=True)
    total_available = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    total_awarded = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    percentage = models.DecimalField(max_digits=7, decimal_places=3, default=0)
    pass_percentage = models.DecimalField(max_digits=6, decimal_places=3, default=80)

    class Meta:
        ordering = ['-created_at', '-pk']
        constraints = [models.UniqueConstraint(fields=['assignment', 'trainee'], name='theory_one_attempt_per_assignment')]

    @property
    def feedback_released(self):
        return self.state == self.State.SUBMITTED and self.released_at is not None

    @property
    def passed(self):
        return self.percentage >= self.pass_percentage

    def __str__(self):
        return f'{self.trainee} / {self.assignment.title} / {self.get_state_display()}'


class Answer(models.Model):
    attempt = models.ForeignKey(Attempt, on_delete=models.CASCADE, related_name='answers')
    question = models.ForeignKey(AssignmentQuestion, on_delete=models.CASCADE, related_name='answers')
    selected_choices = models.ManyToManyField(AssignmentChoice, blank=True, related_name='answers')
    number_value = models.DecimalField(max_digits=24, decimal_places=8, null=True, blank=True)
    text_value = models.CharField(max_length=500, blank=True)
    correct = models.BooleanField(null=True, blank=True)
    awarded_marks = models.DecimalField(max_digits=10, decimal_places=3, default=0)

    class Meta:
        ordering = ['question__position', 'pk']
        constraints = [models.UniqueConstraint(fields=['attempt', 'question'], name='theory_answer_once')]
