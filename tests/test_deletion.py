from pathlib import Path

from django.core.exceptions import PermissionDenied, ValidationError

from accounts.models import User
from audit.models import AuditEntry
from services.deletion import delete_object
from training.models import Course, Evidence, Log, SignalFile, Task

from .base import DomainTestCase


class DestructiveDeletionTests(DomainTestCase):
    def prepare_evidence(self):
        self.require_evidence()
        log = self.make_log()
        evidence = self.upload(log)
        self.submit(log)
        self.image_path = Path(evidence.image.path)
        self.assertTrue(self.image_path.exists())
        return log

    def remove(self, obj, actor):
        with self.captureOnCommitCallbacks(execute=True):
            delete_object(obj, actor)

    def assert_log_removed(self, log_id):
        self.assertFalse(Log.objects.filter(pk=log_id).exists())
        self.assertFalse(Evidence.objects.filter(log_id=log_id).exists())
        self.assertFalse(self.image_path.exists())

    def test_log_deletion_physically_removes_screenshot(self):
        log = self.prepare_evidence()
        identity = log.pk
        self.remove(log, self.instructor)
        self.assert_log_removed(identity)

    def test_task_deletion_cascades_logs_and_files(self):
        log = self.prepare_evidence()
        identity = log.pk
        task_id = self.task.pk
        self.remove(self.task, self.cover)
        self.assertFalse(Task.objects.filter(pk=task_id).exists())
        self.assert_log_removed(identity)

    def test_trainee_deletion_cascades_own_logs_and_files(self):
        log = self.prepare_evidence()
        identity = log.pk
        trainee_id = self.trainee.pk
        self.remove(self.trainee, self.admin)
        self.assertFalse(User.objects.filter(pk=trainee_id).exists())
        self.assertTrue(Task.objects.filter(pk=self.task.pk).exists())
        self.assert_log_removed(identity)

    def test_instructor_deletion_cascades_owned_tasks_logs_and_files(self):
        log = self.prepare_evidence()
        identity = log.pk
        task_id = self.task.pk
        self.remove(self.instructor, self.admin)
        self.assertFalse(Task.objects.filter(pk=task_id).exists())
        self.assert_log_removed(identity)
        self.signal.refresh_from_db()
        self.assertIsNone(self.signal.creator)

    def test_course_deletion_removes_trainees_but_keeps_aligned_instructors(self):
        log = self.prepare_evidence()
        identity = log.pk
        course_id = self.course.pk
        trainee_id = self.trainee.pk
        instructor_id = self.instructor.pk
        self.remove(self.course, self.admin)
        self.assertFalse(Course.objects.filter(pk=course_id).exists())
        self.assertFalse(User.objects.filter(pk=trainee_id).exists())
        survivor = User.objects.get(pk=instructor_id)
        self.assertIsNone(survivor.current_course)
        self.assert_log_removed(identity)

    def test_course_deletion_includes_inactive_trainees(self):
        identity = self.trainee.pk
        self.trainee.is_active = False
        self.trainee.save()
        self.remove(self.course, self.admin)
        self.assertFalse(User.objects.filter(pk=identity).exists())

    def test_referenced_signal_blocks_instructor_and_admin_can_force_cascade(self):
        log = self.prepare_evidence()
        identity = log.pk
        signal_id = self.signal.pk
        with self.assertRaises(ValidationError):
            self.remove(self.signal, self.instructor)
        self.assertTrue(Task.objects.filter(pk=self.task.pk).exists())
        self.remove(self.signal, self.admin)
        self.assertFalse(SignalFile.objects.filter(pk=signal_id).exists())
        self.assert_log_removed(identity)

    def test_instructor_can_delete_unreferenced_signal(self):
        signal = SignalFile.objects.create(name='Unused', modulation=self.modulation, creator=self.instructor)
        identity = signal.pk
        self.remove(signal, self.cover)
        self.assertFalse(SignalFile.objects.filter(pk=identity).exists())

    def test_instructor_cannot_delete_course_or_account(self):
        for obj in (self.course, self.trainee, self.cover):
            with self.subTest(model=type(obj).__name__), self.assertRaises(PermissionDenied):
                self.remove(obj, self.instructor)

    def test_trainee_cannot_delete_submitted_log(self):
        log = self.submit(self.make_log())
        with self.assertRaises(PermissionDenied):
            self.remove(log, self.trainee)

    def test_admin_self_deletion_is_blocked(self):
        with self.assertRaises(ValidationError):
            self.remove(self.admin, self.admin)

    def test_audit_identity_survives_target_and_actor_deletion(self):
        log = self.prepare_evidence()
        identity = log.pk
        self.remove(log, self.cover)
        deletion = AuditEntry.objects.filter(object_id=str(identity), object_type='Log').order_by('-pk').first()
        self.assertIsNotNone(deletion)
        self.assertTrue(deletion.object_label)
        self.assertTrue(deletion.actor_name)
        actor_name = deletion.actor_name
        self.remove(self.cover, self.admin)
        deletion.refresh_from_db()
        self.assertIsNone(deletion.actor)
        self.assertEqual(deletion.actor_name, actor_name)
        self.assertTrue(deletion.object_label)

    def test_submission_audit_does_not_preserve_deleted_result_scores(self):
        log = self.submit(self.make_log())
        entry = AuditEntry.objects.get(action='log.submitted', object_id=str(log.pk))
        for data in (entry.before, entry.after, entry.context):
            self.assertNotIn('automatic_score', data)
            self.assertNotIn('percentage', data)
            self.assertNotIn('results', data)
