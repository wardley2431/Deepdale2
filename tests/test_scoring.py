from datetime import datetime, timedelta, timezone
from decimal import Decimal

from django.test import SimpleTestCase

from catalogue.models import MeasurementField
from services.scoring import calculate_log, score_field
from training.models import Task, TaskField

from .base import DomainTestCase


class IndividualScoringTests(SimpleTestCase):
    def setUp(self):
        self.field = MeasurementField(
            key='rate', name='Rate', default_marks=Decimal('10'), tolerance=Decimal('5'),
        )

    def score(self, expected, submitted, **kwargs):
        return score_field(self.field, expected, submitted, **kwargs)

    def test_numeric_tolerance_inclusive_and_precise(self):
        for value in ('95', '105', '95.001', '104.999', '100'):
            with self.subTest(value=value):
                self.assertEqual(self.score(Decimal('100'), Decimal(value))['awarded_marks'], 10)
        for value in ('94.999', '105.001', '200'):
            with self.subTest(value=value):
                self.assertEqual(self.score(Decimal('100'), Decimal(value))['awarded_marks'], 0)

    def test_missing_expected_answer_has_no_additional_penalty(self):
        result = self.score(Decimal('100'), None)
        self.assertEqual(result['awarded_marks'], 0)
        self.assertEqual(result['penalty'], 0)
        self.assertEqual(result['available_marks'], 10)

    def test_intentionally_blank_reference_left_blank_is_unpenalised(self):
        result = self.score(None, None)
        self.assertEqual(result['awarded_marks'], 0)
        self.assertEqual(result['penalty'], 0)

    def test_data_in_intentionally_blank_reference_is_penalised(self):
        result = self.score(None, Decimal('0'), penalty=Decimal('2'))
        self.assertEqual(abs(result['penalty']), 2)

    def test_fixed_time_compares_utc_minute(self):
        self.field.data_type = 'datetime'
        expected = datetime(2026, 10, 2, 14, 30, 0, tzinfo=timezone.utc)
        same_minute = expected.replace(second=59)
        local_equivalent = same_minute.astimezone(timezone(timedelta(hours=1)))
        for value in (same_minute, local_equivalent):
            self.assertEqual(self.score(expected, value)['awarded_marks'], 10)
        for value in (expected - timedelta(minutes=1), expected + timedelta(minutes=1)):
            self.assertEqual(self.score(expected, value)['awarded_marks'], 0)

    def test_recent_time_window_includes_both_edges_and_rejects_outside(self):
        self.field.data_type = 'datetime'
        reference = datetime(2026, 10, 2, 14, 0, tzinfo=timezone.utc)
        for duration in (30, 360, 1440, 10080):
            task = Task(time_mode='recent', reference_time=reference, lookback_minutes=duration)
            for value in (reference, reference - timedelta(minutes=duration)):
                with self.subTest(duration=duration, value=value):
                    self.assertEqual(self.score(reference, value, task=task)['awarded_marks'], 10)
            for value in (reference + timedelta(minutes=1), reference - timedelta(minutes=duration + 1)):
                self.assertEqual(self.score(reference, value, task=task)['awarded_marks'], 0)


class SubmissionScoringTests(DomainTestCase):
    def test_completely_correct_submission(self):
        log = self.submit(self.make_log())
        self.assertEqual(log.automatic_score, 10)
        self.assertEqual(log.total_available, 10)
        self.assertEqual(log.percentage, 100)

    def test_unselected_fields_are_completely_ignored(self):
        from catalogue.models import MeasurementField
        hidden = MeasurementField.objects.create(key='hidden', name='Hidden', default_marks=100)
        log = self.make_log()
        self.answer(log, hidden, Decimal('999'))
        self.submit(log)
        self.assertEqual(log.results.count(), 1)
        self.assertEqual(log.percentage, 100)

    def test_multiple_irrelevant_fields_accumulate_and_cap_total_at_zero(self):
        from catalogue.models import MeasurementField
        log = self.make_log(value=Decimal('999'))
        for index in range(3):
            field = MeasurementField.objects.create(key=f'blank-{index}', name=f'Blank {index}')
            TaskField.objects.create(task=self.task, field=field)
            self.reference(field, None)
            self.answer(log, field, Decimal('1'))
        self.submit(log)
        self.assertEqual(sum(abs(result.penalty) for result in log.results.all()), 6)
        self.assertEqual(log.total_awarded, 0)
        self.assertEqual(log.percentage, 0)

    def test_irrelevant_penalty_reduces_marks_earned_elsewhere(self):
        from catalogue.models import MeasurementField
        blank = MeasurementField.objects.create(key='blank', name='Blank')
        TaskField.objects.create(task=self.task, field=blank)
        self.reference(blank, None)
        log = self.make_log()
        self.answer(log, blank, Decimal('1'))
        self.submit(log)
        self.assertEqual(log.total_awarded, 8)

    def test_snapshot_survives_catalogue_signal_task_and_setting_changes(self):
        log = self.submit(self.make_log(value=Decimal('105')))
        result = log.results.get()
        historical = (result.expected_text, result.tolerance, result.available_marks, log.percentage)
        self.numeric.default_marks = 100
        self.numeric.tolerance = 0
        self.numeric.name = 'Renamed field'
        self.numeric.save()
        self.reference(self.numeric, Decimal('700'))
        self.settings.irrelevant_penalty = 20
        self.settings.screenshot_marks = 50
        self.settings.pass_percentage = 99
        self.settings.save()
        self.task.time_mode = 'recent'
        self.task.exam_mode = True
        self.task.save()
        calculate_log(log)
        log.refresh_from_db()
        result.refresh_from_db()
        self.assertEqual((result.expected_text, result.tolerance, result.available_marks, log.percentage), historical)
        self.assertEqual(log.irrelevant_penalty, 2)
        self.assertEqual(log.screenshot_marks, 2)
        self.assertEqual(log.pass_percentage, 80)
        self.assertFalse(log.exam_mode_snapshot)
