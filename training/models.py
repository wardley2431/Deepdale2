import uuid
from pathlib import Path
from decimal import Decimal, InvalidOperation
from datetime import datetime, timezone as datetime_timezone
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, MaxValueValidator
from django.db import models
from django.utils import timezone

class Course(models.Model):
    name = models.CharField(max_length=120, unique=True)
    description = models.TextField(blank=True)
    start_date = models.DateField()
    end_date = models.DateField()
    active = models.BooleanField(default=True)
    class Meta:
        ordering = ['-start_date', 'name']
    def clean(self):
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValidationError({'end_date': 'End date must be on or after the start date.'})
    def __str__(self):
        return self.name

class SignalFile(models.Model):
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    modulation = models.ForeignKey('catalogue.ModulationType', on_delete=models.PROTECT, related_name='signal_files')
    creator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='created_signals')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta:
        ordering = ['name', 'pk']
    def available_fields(self):
        from catalogue.models import MeasurementField
        return MeasurementField.objects.filter(active=True).filter(models.Q(common=True) | models.Q(modulations=self.modulation)).distinct()
    def __str__(self):
        return self.name

class TypedValue(models.Model):
    field = models.ForeignKey('catalogue.MeasurementField', on_delete=models.PROTECT)
    decimal_value = models.DecimalField(max_digits=24, decimal_places=8, null=True, blank=True)
    text_value = models.CharField(max_length=500, blank=True)
    datetime_value = models.DateTimeField(null=True, blank=True)
    class Meta:
        abstract = True
    @property
    def value(self):
        if self.field.data_type in ('decimal', 'integer'):
            return self.decimal_value
        if self.field.data_type == 'datetime':
            return self.datetime_value
        return self.text_value or None
    def set_value(self, value):
        self.decimal_value, self.text_value, self.datetime_value = None, '', None
        if value is None or value == '':
            return
        kind = self.field.data_type
        if kind in ('decimal', 'integer'):
            try:
                number = Decimal(str(value))
            except (InvalidOperation, ValueError):
                raise ValidationError(f'{self.field.name} must be numeric.')
            if not number.is_finite() or (kind == 'integer' and number != number.to_integral_value()):
                raise ValidationError(f'{self.field.name} is not a valid {kind} value.')
            self.decimal_value = number
        elif kind == 'datetime':
            if isinstance(value, str):
                try:
                    value = datetime.fromisoformat(value.replace('Z', '+00:00'))
                except ValueError:
                    raise ValidationError(f'{self.field.name} must be a Zulu date/time.')
            if timezone.is_naive(value):
                value = timezone.make_aware(value, datetime_timezone.utc)
            self.datetime_value = value.astimezone(datetime_timezone.utc)
        else:
            value = str(value)
            if kind == 'choice' and not self.field.choices.filter(value=value).exists():
                raise ValidationError(f'Choose a configured value for {self.field.name}.')
            if len(value) > 500:
                raise ValidationError('Measurement text must be at most 500 characters.')
            self.text_value = value

class SignalValue(TypedValue):
    signal_file = models.ForeignKey(SignalFile, on_delete=models.CASCADE, related_name='values')
    class Meta:
        constraints = [models.UniqueConstraint(fields=['signal_file', 'field'], name='unique_signal_value')]

class AssessmentGroup(models.Model):
    name = models.CharField(max_length=120)
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='assessment_groups')
    description = models.TextField(blank=True)
    creator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    released_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ['name']
    def __str__(self):
        return self.name

class Task(models.Model):
    class TimeMode(models.TextChoices):
        FIXED = 'fixed', 'Fixed Zulu minute'
        RECENT = 'recent', 'Recent time window'
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='tasks')
    creator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='created_tasks')
    signal_file = models.ForeignKey(SignalFile, on_delete=models.PROTECT, related_name='tasks')
    active = models.BooleanField(default=True)
    exam_mode = models.BooleanField(default=False)
    assessment_group = models.ForeignKey(AssessmentGroup, on_delete=models.SET_NULL, null=True, blank=True, related_name='tasks')
    time_mode = models.CharField(max_length=8, choices=TimeMode.choices, default=TimeMode.FIXED)
    reference_time = models.DateTimeField(null=True, blank=True)
    lookback_minutes = models.PositiveIntegerField(null=True, blank=True)
    released_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta:
        ordering = ['course__name', 'name']
        permissions = [('manage_training', 'Manage all course training and submitted work'),
                       ('use_training', 'Use assigned course training')]
    def clean(self):
        if self.assessment_group_id and self.course_id != self.assessment_group.course_id:
            raise ValidationError({'assessment_group': 'Assessment Group and Task must belong to the same Course.'})
        if self.time_mode == self.TimeMode.RECENT and not self.reference_time:
            raise ValidationError({'reference_time': 'Recent time scoring requires a reference time.'})
    def __str__(self):
        return self.name

class TaskField(models.Model):
    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name='selected_fields')
    field = models.ForeignKey('catalogue.MeasurementField', on_delete=models.PROTECT)
    # Pin the choice at selection time. A later catalogue change must not
    # turn an extra comment into a marked reference, or vice versa.
    expect_blank = models.BooleanField(default=False, editable=False)

    class Meta:
        ordering = ['field__order', 'field__name']
        constraints = [models.UniqueConstraint(fields=['task', 'field'], name='unique_task_field')]
    def clean(self):
        if not self.task_id or not self.field_id:
            return
        if self.pk and TaskField.objects.filter(pk=self.pk, task_id=self.task_id, field_id=self.field_id).exists():
            return
        if not self.field.active:
            raise ValidationError({'field': 'Choose an active comment.'})
        self.expect_blank = not self.task.signal_file.available_fields().filter(pk=self.field_id).exists()


class EvidenceRequirement(models.Model):
    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name='evidence_requirements')
    position = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(2)])
    label = models.CharField(max_length=200)
    class Meta:
        ordering = ['position']
        constraints = [models.UniqueConstraint(fields=['task', 'position'], name='unique_evidence_requirement'),
            models.CheckConstraint(condition=models.Q(position__in=[1, 2]), name='requirement_position_valid')]

class Log(models.Model):
    class State(models.TextChoices):
        DRAFT = 'draft', 'Draft'
        SUBMITTED = 'submitted', 'Submitted'
    trainee = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='logs')
    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name='logs')
    course = models.ForeignKey(Course, on_delete=models.SET_NULL, null=True, related_name='historical_logs')
    state = models.CharField(max_length=12, choices=State.choices, default=State.DRAFT)
    created_at = models.DateTimeField(auto_now_add=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    automatic_score = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    total_available = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    total_awarded = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    percentage = models.DecimalField(max_digits=7, decimal_places=3, default=0)
    irrelevant_penalty = models.DecimalField(max_digits=10, decimal_places=3, default=0)
    screenshot_marks = models.DecimalField(max_digits=10, decimal_places=3, default=0)
    pass_percentage = models.DecimalField(max_digits=6, decimal_places=3, default=80)
    exam_mode_snapshot = models.BooleanField(default=False)
    released_at = models.DateTimeField(null=True, blank=True)
    instructor_comment = models.TextField(blank=True)
    time_mode_snapshot = models.CharField(max_length=8, default='fixed')
    reference_time_snapshot = models.DateTimeField(null=True, blank=True)
    lookback_minutes_snapshot = models.PositiveIntegerField(null=True, blank=True)
    class Meta:
        ordering = ['-created_at']
        constraints = [models.UniqueConstraint(fields=['trainee', 'task'], name='one_log_per_task')]
    @property
    def feedback_released(self):
        return not self.exam_mode_snapshot or self.released_at is not None
    @property
    def pending_review(self):
        return self.evidence.filter(status='pending').exists()
    def __str__(self):
        return f'{self.trainee} / {self.task} / {self.get_state_display()}'

class LogValue(TypedValue):
    log = models.ForeignKey(Log, on_delete=models.CASCADE, related_name='values')
    class Meta:
        constraints = [models.UniqueConstraint(fields=['log', 'field'], name='unique_log_value')]

class FieldResult(models.Model):
    log = models.ForeignKey(Log, on_delete=models.CASCADE, related_name='results')
    field = models.ForeignKey('catalogue.MeasurementField', on_delete=models.SET_NULL, null=True)
    field_key = models.CharField(max_length=80)
    field_name = models.CharField(max_length=100)
    data_type = models.CharField(max_length=12)
    unit = models.CharField(max_length=40, blank=True)
    expected_text = models.CharField(max_length=500, blank=True)
    submitted_text = models.CharField(max_length=500, blank=True)
    tolerance = models.DecimalField(max_digits=18, decimal_places=6, default=0)
    available_marks = models.DecimalField(max_digits=10, decimal_places=3, default=0)
    awarded_marks = models.DecimalField(max_digits=10, decimal_places=3, default=0)
    penalty = models.DecimalField(max_digits=10, decimal_places=3, default=0)
    status = models.CharField(max_length=30)
    scoring_mode = models.CharField(max_length=12, default='fixed')
    class Meta:
        ordering = ['pk']

def evidence_path(instance, filename):
    return f'evidence/{uuid.uuid4().hex}{Path(filename).suffix.lower()}'

class Evidence(models.Model):
    class Status(models.TextChoices):
        PENDING = 'pending', 'Awaiting Instructor Review'
        APPROVED = 'approved', 'Correct evidence'
        REJECTED = 'rejected', 'Rejected evidence'
    log = models.ForeignKey(Log, on_delete=models.CASCADE, related_name='evidence')
    position = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(2)])
    label = models.CharField(max_length=200)
    image = models.FileField(upload_to=evidence_path, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    marks_available = models.DecimalField(max_digits=10, decimal_places=3, default=0)
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    comment = models.TextField(blank=True)
    class Meta:
        ordering = ['position']
        constraints = [models.UniqueConstraint(fields=['log', 'position'], name='unique_log_evidence'),
            models.CheckConstraint(condition=models.Q(position__in=[1, 2]), name='evidence_position_valid')]
