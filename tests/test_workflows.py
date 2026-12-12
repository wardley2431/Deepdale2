from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from audit.models import AuditEntry
from services.scoring import group_result
from services.workflows import (
    release_group, release_task, reopen_log, review_evidence, set_comment, submit_log,
)
from training.models import AssessmentGroup, Log

from .base import DomainTestCase


class LogWorkflowTests(DomainTestCase):
    def test_submission_locks_and_reopening_reuses_existing_log(self):
        log = self.submit(self.make_log())
        identity = log.pk
        self.assertEqual(log.state, 'submitted')
        self.assertIsNotNone(log.submitted_at)
        with self.assertRaises(ValidationError):
            submit_log(log, self.trainee)
        reopen_log(log, self.cover)
        log.refresh_from_db()
        self.assertEqual(log.pk, identity)
        self.assertEqual(log.state, 'draft')
        self.assertEqual(log.results.count(), 0)
        self.assertEqual(Log.objects.filter(trainee=self.trainee, task=self.task).count(), 1)
        self.answer(log, self.numeric, Decimal('999'))
        self.submit(log)
        self.assertEqual(log.percentage, 0)

    def test_exam_cannot_reopen_even_if_task_later_changed_to_normal(self):
        self.task.exam_mode = True
        self.task.save()
        log = self.submit(self.make_log())
        self.task.exam_mode = False
        self.task.save()
        with self.assertRaises(ValidationError):
            reopen_log(log, self.instructor)

    def test_other_trainee_cannot_submit_log(self):
        with self.assertRaises(PermissionDenied):
            submit_log(self.make_log(), self.other_trainee)

    def test_moved_trainee_cannot_submit_old_course_draft(self):
        log = self.make_log()
        self.trainee.current_course = self.other_course
        self.trainee.save()
        with self.assertRaises((PermissionDenied, ValidationError)):
            submit_log(log, self.trainee)

    def test_reopening_retains_images_and_resets_review(self):
        self.require_evidence()
        log = self.make_log()
        self.upload(log)
        self.submit(log)
        evidence = log.evidence.get()
        image_name = evidence.image.name
        review_evidence(evidence, self.instructor, True, 'Approved')
        reopen_log(log, self.instructor)
        evidence.refresh_from_db()
        self.assertEqual(evidence.image.name, image_name)
        self.assertEqual(evidence.status, 'pending')
        self.assertFalse(evidence.comment)

    def test_instructor_comment_and_meaningful_actions_are_audited(self):
        log = self.submit(self.make_log())
        set_comment(log, self.cover, 'Good analysis')
        log.refresh_from_db()
        self.assertEqual(log.instructor_comment, 'Good analysis')
        self.assertGreaterEqual(AuditEntry.objects.count(), 2)
        with self.assertRaises(PermissionDenied):
            set_comment(log, self.trainee, 'Change feedback')


class ExamReleaseTests(DomainTestCase):
    def setUp(self):
        super().setUp()
        self.task.exam_mode = True
        self.task.save()

    def test_results_hidden_until_instructor_release(self):
        log = self.submit(self.make_log())
        self.assertFalse(log.feedback_released)
        with self.assertRaises(PermissionDenied):
            release_task(self.task, self.trainee)
        release_task(self.task, self.cover)
        log.refresh_from_db()
        self.assertTrue(log.feedback_released)

    def test_release_blocked_by_any_pending_required_evidence(self):
        self.require_evidence(count=2)
        log = self.make_log()
        self.upload(log, 1)
        self.upload(log, 2)
        self.submit(log)
        with self.assertRaises(ValidationError):
            release_task(self.task, self.instructor)
        for evidence in log.evidence.all():
            review_evidence(evidence, self.instructor, True)
        release_task(self.task, self.instructor)
        log.refresh_from_db()
        self.assertTrue(log.feedback_released)

    def test_grouped_exam_has_one_release_workflow(self):
        group = AssessmentGroup.objects.create(name='Grouped Exam', course=self.course, creator=self.instructor)
        self.task.assessment_group = group
        self.task.save()
        log = self.submit(self.make_log())
        second = self.make_task(name='Second Exam', exam_mode=True, assessment_group=group)
        second_log = self.submit(self.make_log(task=second))
        with self.assertRaises(ValidationError):
            release_task(self.task, self.instructor)
        release_group(group, self.cover)
        for result in (log, second_log):
            result.refresh_from_db()
            self.assertTrue(result.feedback_released)

    def test_group_release_is_atomic_when_other_task_has_pending_review(self):
        group = AssessmentGroup.objects.create(name='Pending Exam', course=self.course, creator=self.instructor)
        self.task.assessment_group = group
        self.task.save()
        log = self.submit(self.make_log())
        second = self.make_task(name='Pending Evidence', exam_mode=True, assessment_group=group)
        self.require_evidence(second)
        second_log = self.submit(self.make_log(task=second))
        with self.assertRaises(ValidationError):
            release_group(group, self.instructor)
        for result in (log, second_log):
            result.refresh_from_db()
            self.assertFalse(result.feedback_released)


class GroupAverageTests(DomainTestCase):
    def setUp(self):
        super().setUp()
        self.group = AssessmentGroup.objects.create(name='Assessment A', course=self.course, creator=self.instructor)
        self.task.assessment_group = self.group
        self.task.save()

    def result_log(self, task, percentage, available, threshold=80):
        return Log.objects.create(
            trainee=self.trainee, task=task, course=self.course, state='submitted',
            submitted_at=timezone.now(), total_available=available,
            total_awarded=Decimal(str(percentage)) * Decimal(str(available)) / 100,
            percentage=percentage, pass_percentage=threshold,
        )

    def test_equal_percentage_weighting_and_pass_at_exactly_eighty(self):
        self.result_log(self.task, 90, 100)
        second = self.make_task(name='Small Task', assessment_group=self.group)
        third = self.make_task(name='Large Task', assessment_group=self.group)
        self.result_log(second, 70, 10)
        self.result_log(third, 80, 1000)
        result = group_result(self.group, self.trainee)
        self.assertEqual(result['percentage'], 80)
        self.assertTrue(result['passed'])
        self.assertTrue(result['complete'])

    def test_admin_pass_setting_at_submission_is_honoured(self):
        from catalogue.models import MeasurementField
        from training.models import TaskField
        self.numeric.default_marks = 9
        self.numeric.save()
        second = MeasurementField.objects.create(key='second-mark', name='Second', default_marks=1)
        TaskField.objects.create(task=self.task, field=second)
        self.reference(second, Decimal('100'))
        self.settings.pass_percentage = 95
        self.settings.save()
        log = self.make_log()
        self.answer(log, second, Decimal('999'))
        self.submit(log)
        self.assertEqual(log.percentage, 90)
        self.assertEqual(log.pass_percentage, 95)
        result = group_result(self.group, self.trainee)
        self.assertFalse(result['passed'])
        self.settings.pass_percentage = 0
        self.settings.save()
        self.assertFalse(group_result(self.group, self.trainee)['passed'])

    def test_missing_submission_is_incomplete_without_final_percentage(self):
        self.result_log(self.task, 100, 10)
        self.make_task(name='Not Submitted', assessment_group=self.group)
        result = group_result(self.group, self.trainee)
        self.assertFalse(result['complete'])
        self.assertIsNone(result['percentage'])

    def test_pending_evidence_has_no_final_group_percentage(self):
        self.require_evidence()
        self.submit(self.make_log())
        result = group_result(self.group, self.trainee)
        self.assertTrue(result['pending_review'])
        self.assertIsNone(result['percentage'])
