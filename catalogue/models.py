from decimal import Decimal
from django.core.validators import MinValueValidator, MaxValueValidator
from django.db import models

NONNEGATIVE = [MinValueValidator(Decimal('0'))]

class ModulationType(models.Model):
    name = models.CharField(max_length=80, unique=True)
    description = models.TextField(blank=True)
    active = models.BooleanField(default=True)
    order = models.PositiveIntegerField(default=0)
    fields = models.ManyToManyField('MeasurementField', through='ModulationField', related_name='modulations')
    class Meta:
        ordering = ['order', 'name']
    def __str__(self):
        return self.name

class MeasurementField(models.Model):
    class DataType(models.TextChoices):
        DECIMAL = 'decimal', 'Decimal'
        INTEGER = 'integer', 'Integer'
        TEXT = 'text', 'Text'
        CHOICE = 'choice', 'Predefined choices'
        DATETIME = 'datetime', 'Zulu date/time'
    key = models.SlugField(max_length=80, unique=True)
    name = models.CharField(max_length=100)
    data_type = models.CharField(max_length=12, choices=DataType.choices, default=DataType.DECIMAL)
    unit = models.CharField(max_length=40, blank=True)
    default_marks = models.DecimalField(max_digits=10, decimal_places=3, default=Decimal('2'), validators=NONNEGATIVE)
    tolerance = models.DecimalField(max_digits=18, decimal_places=6, default=Decimal('0'), validators=NONNEGATIVE)
    common = models.BooleanField(default=False)
    active = models.BooleanField(default=True)
    order = models.PositiveIntegerField(default=0)
    class Meta:
        ordering = ['order', 'name']
        permissions = [('manage_configuration', 'Manage measurement and scoring configuration')]
        constraints = [models.CheckConstraint(condition=models.Q(default_marks__gte=0, tolerance__gte=0), name='field_nonnegative')]
    def __str__(self):
        return self.name

class FieldChoice(models.Model):
    field = models.ForeignKey(MeasurementField, on_delete=models.CASCADE, related_name='choices')
    value = models.CharField(max_length=120)
    label = models.CharField(max_length=120)
    order = models.PositiveIntegerField(default=0)
    class Meta:
        ordering = ['order', 'label']
        constraints = [models.UniqueConstraint(fields=['field', 'value'], name='unique_field_choice')]
    def __str__(self):
        return f'{self.field}: {self.label}'

class ModulationField(models.Model):
    modulation = models.ForeignKey(ModulationType, on_delete=models.CASCADE, related_name='applicabilities')
    field = models.ForeignKey(MeasurementField, on_delete=models.PROTECT)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['modulation', 'field'], name='unique_modulation_field')]
    def __str__(self):
        return f'{self.modulation} / {self.field}'

class ScoringSettings(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    irrelevant_penalty = models.DecimalField(max_digits=10, decimal_places=3, default=Decimal('2'), validators=NONNEGATIVE,
        help_text='Positive magnitude deducted for each selected field with a blank reference and a nonblank answer.')
    screenshot_marks = models.DecimalField(max_digits=10, decimal_places=3, default=Decimal('2'), validators=NONNEGATIVE)
    pass_percentage = models.DecimalField(max_digits=6, decimal_places=3, default=Decimal('80'),
        validators=[MinValueValidator(0), MaxValueValidator(100)])
    class Meta:
        verbose_name_plural = 'Scoring settings'
        constraints = [models.CheckConstraint(condition=models.Q(id=1, irrelevant_penalty__gte=0, screenshot_marks__gte=0,
            pass_percentage__gte=0, pass_percentage__lte=100), name='scoring_settings_valid')]
    @classmethod
    def load(cls):
        return cls.objects.get_or_create(pk=1)[0]
    def __str__(self):
        return 'Global scoring defaults'


class CatalogueImport(models.Model):
    """Remember one-time installs so removing a default survives restarts."""
    name = models.CharField(max_length=80, primary_key=True)
    installed_at = models.DateTimeField(auto_now_add=True)
