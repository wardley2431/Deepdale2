from django.contrib import admin
from .models import ModulationType, MeasurementField, FieldChoice, ModulationField, ScoringSettings
admin.site.register([ModulationType, MeasurementField, FieldChoice, ModulationField, ScoringSettings])
