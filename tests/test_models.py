from django.core.exceptions import ValidationError
from django.contrib.auth.models import Group
from django.db import IntegrityError, transaction
from django.test import TestCase

from catalogue.models import FieldChoice, MeasurementField, ModulationField, ModulationType
from training.models import AssessmentGroup, Log, Task, TaskField

from .base import DomainTestCase


class DatabaseRoleBootstrapTests(TestCase):
    def test_initial_migrations_create_role_permissions_without_assigning_a_user(self):
        trainee = Group.objects.get(name='Trainee')
        instructor = Group.objects.get(name='Instructor')
        administrator = Group.objects.get(name='Administrator')
        self.assertTrue(trainee.permissions.filter(codename='use_training', content_type__app_label='training').exists())
        self.assertTrue(instructor.permissions.filter(codename='manage_training', content_type__app_label='training').exists())
        self.assertTrue(administrator.permissions.filter(codename='change_scoringsettings', content_type__app_label='catalogue').exists())


class RelationshipTests(DomainTestCase):
    def test_user_task_signal_and_historical_course_relationships(self):
        log = self.make_log()
        self.trainee.current_course = self.other_course
        self.trainee.save()
        log.refresh_from_db()
        self.assertEqual(log.course, self.course)
        self.assertEqual(self.task.course, self.course)
        self.assertEqual(self.task.signal_file, self.signal)
        self.assertEqual(self.signal.modulation, self.modulation)

    def test_one_measurement_can_apply_to_multiple_modulations(self):
        second = ModulationType.objects.create(name='Another Modulation')
        ModulationField.objects.create(modulation=second, field=self.numeric)
        self.assertEqual(ModulationField.objects.filter(field=self.numeric).count(), 2)

    def test_text_choice_and_integer_catalogue_do_not_require_new_models(self):
        for data_type in ('text', 'integer', 'choice', 'datetime'):
            field = MeasurementField.objects.create(key=f'field-{data_type}', name=data_type, data_type=data_type)
            if data_type == 'choice':
                FieldChoice.objects.create(field=field, value='a', label='Choice A')
            ModulationField.objects.create(modulation=self.modulation, field=field)
        self.assertEqual(ModulationField.objects.filter(modulation=self.modulation).count(), 5)

    def test_one_log_per_trainee_task_database_constraint(self):
        self.make_log()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Log.objects.create(trainee=self.trainee, task=self.task, course=self.course)

    def test_duplicate_task_field_database_constraint(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            TaskField.objects.create(task=self.task, field=self.numeric)

    def test_assessment_group_must_match_task_course(self):
        group = AssessmentGroup.objects.create(name='Assessment', course=self.other_course, creator=self.instructor)
        self.task.assessment_group = group
        with self.assertRaises(ValidationError):
            self.task.full_clean()
