from django.contrib import admin
from .models import Course, SignalFile, SignalValue, AssessmentGroup, Task, TaskField, EvidenceRequirement, Log, LogValue, FieldResult, Evidence
admin.site.register([Course, SignalFile, SignalValue, AssessmentGroup, Task, TaskField, EvidenceRequirement, Log, LogValue, FieldResult, Evidence])
