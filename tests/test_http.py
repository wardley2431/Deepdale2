import io
from decimal import Decimal
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse
from PIL import Image

from accounts.models import User
from audit.models import AuditEntry
from services.workflows import release_group, release_task, review_evidence, set_comment
from training.models import AssessmentGroup, Course, Log, SignalFile, Task

from .base import DomainTestCase, png_bytes


class AuthenticationHTTPTests(DomainTestCase):
    def test_login_and_post_logout(self):
        response = self.client.post(reverse('login'), {'username': self.trainee.username, 'password': 'Initial-password-723!'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.get(reverse('home')).status_code, 200)
        self.assertEqual(self.client.post(reverse('logout')).status_code, 302)
        self.assertEqual(self.client.get(reverse('home')).status_code, 302)

    def test_first_login_is_forced_to_change_password_and_keeps_session(self):
        self.trainee.must_change_password = True
        self.trainee.save()
        self.client.login(username=self.trainee.username, password='Initial-password-723!')
        self.assertRedirects(self.client.get(reverse('task_list')), reverse('password_change'), fetch_redirect_response=False)
        self.assertRedirects(self.client.get(reverse('task_detail', args=[self.task.pk])), reverse('password_change'), fetch_redirect_response=False)
        response = self.client.post(reverse('password_change'), {
            'old_password': 'Initial-password-723!',
            'new_password1': 'Independent-password-984!', 'new_password2': 'Independent-password-984!',
        })
        self.assertEqual(response.status_code, 302)
        self.trainee.refresh_from_db()
        self.assertFalse(self.trainee.must_change_password)
        self.assertTrue(self.trainee.check_password('Independent-password-984!'))
        self.assertEqual(self.client.get(reverse('task_list')).status_code, 200)

    def test_admin_reset_returns_private_pdf_and_invalidates_existing_session(self):
        existing_session = Client()
        existing_session.login(username=self.trainee.username, password='Initial-password-723!')
        self.client.force_login(self.admin)
        response = self.client.post(reverse('user_reset', args=[self.trainee.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertIn('no-store', response['Cache-Control'])
        self.trainee.refresh_from_db()
        self.assertTrue(self.trainee.must_change_password)
        self.assertFalse(self.trainee.check_password('Initial-password-723!'))
        self.assertIn(reverse('login'), existing_session.get(reverse('task_list')).url)

    def test_inactive_user_cannot_login_and_no_public_registration(self):
        self.trainee.is_active = False
        self.trainee.save()
        self.assertFalse(self.client.login(username=self.trainee.username, password='Initial-password-723!'))
        self.assertEqual(self.client.get('/accounts/register/').status_code, 404)

    def test_csrf_rejects_state_changing_post_without_token(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        self.assertEqual(client.post(reverse('user_reset', args=[self.trainee.pk])).status_code, 403)


class ObjectPrivacyHTTPTests(DomainTestCase):
    def test_trainee_task_list_and_guessed_id_stay_inside_course(self):
        foreign_task = self.make_task(name='Foreign task secret', course=self.other_course)
        inactive = self.make_task(name='Inactive task secret', active=False)
        self.client.force_login(self.trainee)
        response = self.client.get(reverse('task_list'))
        self.assertContains(response, self.task.name)
        self.assertNotContains(response, foreign_task.name)
        self.assertNotContains(response, inactive.name)
        for task in (foreign_task, inactive):
            self.assertEqual(self.client.get(reverse('task_detail', args=[task.pk])).status_code, 404)
            self.assertEqual(self.client.get(reverse('log_edit', args=[task.pk])).status_code, 404)
        self.assertFalse(Log.objects.filter(trainee=self.trainee).exists())

    def test_another_trainee_cannot_see_log_or_evidence_by_id(self):
        self.require_evidence()
        log = self.make_log()
        evidence = self.upload(log)
        self.submit(log)
        self.client.force_login(self.other_trainee)
        for route, pk in (('log_detail', log.pk), ('evidence_file', evidence.pk), ('log_submit', log.pk)):
            self.assertEqual(self.client.get(reverse(route, args=[pk])).status_code, 404)
        response = self.client.get(reverse('log_list'))
        self.assertEqual(len(response.context['page_obj']), 0)

    def test_evidence_is_authenticated_private_and_not_public_media(self):
        self.require_evidence()
        log = self.make_log()
        evidence = self.upload(log)
        self.assertEqual(self.client.get(reverse('evidence_file', args=[evidence.pk])).status_code, 302)
        self.assertEqual(self.client.get('/private-evidence/' + evidence.image.name).status_code, 404)
        self.client.force_login(self.trainee)
        response = self.client.get(reverse('evidence_file', args=[evidence.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertIn('no-store', response['Cache-Control'])
        self.assertEqual(response['X-Content-Type-Options'], 'nosniff')
        self.assertEqual(b''.join(response.streaming_content), png_bytes())

    def test_instructor_sees_submitted_work_across_courses_and_not_drafts(self):
        draft = self.make_log()
        self.require_evidence()
        evidence = self.upload(draft)
        self.client.force_login(self.cover)
        self.assertEqual(self.client.get(reverse('log_detail', args=[draft.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('evidence_file', args=[evidence.pk])).status_code, 404)
        self.submit(draft)
        self.assertEqual(self.client.get(reverse('log_detail', args=[draft.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('task_detail', args=[self.task.pk])).status_code, 200)
        response = self.client.get(reverse('evidence_file', args=[evidence.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b''.join(response.streaming_content), png_bytes())

    def test_instructor_log_default_filter_and_all_courses_option(self):
        normal = self.submit(self.make_log())
        other_task = self.make_task(name='Other course task', course=self.other_course)
        other = self.submit(self.make_log(task=other_task, trainee=self.outsider))
        self.client.force_login(self.instructor)
        response = self.client.get(reverse('log_list'))
        self.assertEqual([item.pk for item in response.context['page_obj']], [normal.pk])
        response = self.client.get(reverse('log_list'), {'course': ''})
        self.assertEqual(set(item.pk for item in response.context['page_obj']), {normal.pk, other.pk})
        response = self.client.get(reverse('task_create'), {'signal': self.signal.pk})
        self.assertEqual(response.context['form'].initial['course'], self.course.pk)

    def test_only_admin_may_manage_courses_users_or_settings(self):
        endpoints = [
            reverse('course_create'), reverse('course_edit', args=[self.course.pk]),
            reverse('user_list'), reverse('user_create'), reverse('user_edit', args=[self.trainee.pk]),
            reverse('user_reset', args=[self.trainee.pk]), reverse('settings'),
            reverse('setting_edit', args=['field', self.numeric.pk]), reverse('audit_list'),
        ]
        for user in (self.instructor, self.trainee):
            self.client.force_login(user)
            for url in endpoints:
                with self.subTest(user=user.username, url=url):
                    self.assertEqual(self.client.get(url).status_code, 403)

    def test_moved_trainee_keeps_own_historical_log_but_cannot_edit_old_draft(self):
        log = self.make_log()
        self.trainee.current_course = self.other_course
        self.trainee.save()
        self.client.force_login(self.trainee)
        self.assertEqual(self.client.get(reverse('log_detail', args=[log.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('log_edit', args=[self.task.pk])).status_code, 404)

    def test_unreleased_exam_html_excludes_answers_marks_reviews_and_comments(self):
        self.task.exam_mode = True
        self.task.save()
        self.reference(self.numeric, Decimal('314159.265'))
        self.require_evidence()
        log = self.make_log()
        self.upload(log)
        self.submit(log)
        review_evidence(log.evidence.get(), self.instructor, False, 'Sensitive screenshot review')
        set_comment(log, self.instructor, 'Sensitive instructor feedback')
        self.client.force_login(self.trainee)
        response = self.client.get(reverse('log_detail', args=[log.pk]))
        self.assertFalse(response.context['show_feedback'])
        self.assertEqual(list(response.context['results']), [])
        for secret in ('314159.265', 'Sensitive screenshot review', 'Sensitive instructor feedback'):
            self.assertNotContains(response, secret)
        self.client.force_login(self.instructor)
        self.assertContains(self.client.get(reverse('log_detail', args=[log.pk])), 'Sensitive instructor feedback')
        release_task(self.task, self.instructor)
        self.client.force_login(self.trainee)
        response = self.client.get(reverse('log_detail', args=[log.pk]))
        self.assertTrue(response.context['show_feedback'])
        self.assertContains(response, 'Sensitive screenshot review')

    def test_group_exam_view_conceals_average_until_group_release(self):
        group = AssessmentGroup.objects.create(name='Private assessment', course=self.course, creator=self.instructor)
        self.task.assessment_group = group
        self.task.exam_mode = True
        self.task.save()
        self.submit(self.make_log())
        self.client.force_login(self.trainee)
        response = self.client.get(reverse('group_detail', args=[group.pk]))
        self.assertIsNone(response.context['own_result'])
        release_group(group, self.cover)
        response = self.client.get(reverse('group_detail', args=[group.pk]))
        self.assertEqual(response.context['own_result']['percentage'], 100)
        self.assertTrue(response.context['own_result']['passed'])


class OperationalHTTPTests(DomainTestCase):
    def task_payload(self, **changes):
        data = {
            'name': self.task.name, 'description': self.task.description,
            'course': self.course.pk, 'signal_file': self.signal.pk,
            'active': 'on', 'time_mode': 'fixed', 'selected_fields': [self.numeric.pk],
        }
        data.update(changes)
        return data

    def test_metadata_edit_preserves_inactive_selected_field_and_reference(self):
        self.numeric.active = False
        self.numeric.save()
        self.client.force_login(self.instructor)
        response = self.client.post(reverse('task_edit', args=[self.task.pk]), self.task_payload(description='Updated instructions'))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.task.selected_fields.get().field, self.numeric)
        response = self.client.get(reverse('signal_edit', args=[self.signal.pk]))
        self.assertIn(f'value_{self.numeric.pk}', response.context['form'].fields)
        self.assertEqual(response.context['form'].initial[f'value_{self.numeric.pk}'], 100)
        response = self.client.post(reverse('signal_edit', args=[self.signal.pk]), {
            'name': self.signal.name, 'description': 'Updated reference description', 'modulation': self.modulation.pk,
            f'value_{self.numeric.pk}': '100',
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.signal.values.get(field=self.numeric).value, 100)

    def test_submitted_task_cannot_change_exam_mode_or_course(self):
        self.submit(self.make_log())
        self.client.force_login(self.instructor)
        for changes in ({'exam_mode': 'on'}, {'course': self.other_course.pk}):
            response = self.client.post(reverse('task_edit', args=[self.task.pk]), self.task_payload(**changes))
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.context['form'].errors)
            self.task.refresh_from_db()
            self.assertFalse(self.task.exam_mode)
            self.assertEqual(self.task.course, self.course)

    def test_last_administrator_cannot_be_deactivated_or_demoted(self):
        self.client.force_login(self.admin)
        common = {'username': self.admin.username, 'rank': self.rank.pk, 'first_name': '', 'last_name': '', 'current_course': ''}
        for changes in ({'role': 'Trainee', 'is_active': 'on'}, {'role': 'Administrator'}):
            response = self.client.post(reverse('user_edit', args=[self.admin.pk]), {**common, **changes})
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.context['form'].errors)
            self.admin.refresh_from_db()
            self.assertTrue(self.admin.is_active)
            self.assertTrue(self.admin.is_administrator)

    def test_draft_creation_editing_submission_and_post_lock(self):
        self.client.force_login(self.trainee)
        url = reverse('log_edit', args=[self.task.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        log = Log.objects.get(trainee=self.trainee, task=self.task)
        self.assertEqual(log.state, 'draft')
        self.assertEqual(self.client.post(url, {f'value_{self.numeric.pk}': '105'}).status_code, 302)
        self.assertEqual(log.values.get().value, 105)
        confirmation = self.client.get(reverse('log_submit', args=[log.pk]))
        self.assertContains(confirmation, 'locked')
        self.client.post(reverse('log_submit', args=[log.pk]))
        log.refresh_from_db()
        self.assertEqual(log.state, 'submitted')
        self.assertEqual(log.percentage, 100)
        self.client.post(url, {f'value_{self.numeric.pk}': '999'})
        self.assertEqual(log.values.get().value, 105)

    def test_upload_replace_remove_and_clipboard_uses_same_file_endpoint(self):
        self.require_evidence()
        self.client.force_login(self.trainee)
        url = reverse('log_edit', args=[self.task.pk])
        self.client.get(url)
        payload = {f'value_{self.numeric.pk}': '100', 'evidence_1': SimpleUploadedFile('clipboard.png', png_bytes(), content_type='image/png')}
        self.assertEqual(self.client.post(url, payload).status_code, 302)
        log = Log.objects.get(task=self.task, trainee=self.trainee)
        first_path = Path(log.evidence.get().image.path)
        self.assertTrue(first_path.exists())
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(url, {f'value_{self.numeric.pk}': '100', 'evidence_1': SimpleUploadedFile('replacement.png', png_bytes())})
        self.assertFalse(first_path.exists())
        second_path = Path(log.evidence.get().image.path)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(url, {f'value_{self.numeric.pk}': '100', 'remove_evidence_1': 'on'})
        self.assertFalse(second_path.exists())
        self.assertEqual(log.evidence.count(), 0)

    def test_invalid_upload_does_not_save_measurement_changes(self):
        self.require_evidence()
        log = self.make_log()
        self.client.force_login(self.trainee)
        response = self.client.post(reverse('log_edit', args=[self.task.pk]), {
            f'value_{self.numeric.pk}': '999', 'evidence_1': SimpleUploadedFile('bad.png', b'not an image', content_type='image/png'),
        })
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['form'].errors)
        self.assertEqual(log.values.get().value, 100)
        self.assertEqual(log.evidence.count(), 0)

    def test_browser_cannot_supply_log_ownership(self):
        self.client.force_login(self.trainee)
        self.client.post(reverse('log_edit', args=[self.task.pk]), {
            f'value_{self.numeric.pk}': '100', 'trainee': self.other_trainee.pk, 'course': self.other_course.pk,
        })
        log = Log.objects.get(task=self.task)
        self.assertEqual(log.trainee, self.trainee)
        self.assertEqual(log.course, self.course)

    def test_admin_bulk_course_workflow_downloads_credentials(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse('course_create'), {
            'name': 'Web Course', 'description': 'Created through operational UI', 'start_date': '2026-10-01',
            'end_date': '2026-12-01', 'active': 'on', 'trainees-TOTAL_FORMS': '2', 'trainees-INITIAL_FORMS': '0',
            'trainees-MIN_NUM_FORMS': '0', 'trainees-MAX_NUM_FORMS': '100',
            'trainees-0-rank': self.rank.pk, 'trainees-0-first_name': 'Ada', 'trainees-0-last_name': 'One', 'trainees-0-username': 'web-one',
            'trainees-1-rank': self.rank.pk, 'trainees-1-first_name': 'Ben', 'trainees-1-last_name': 'Two', 'trainees-1-username': 'web-two',
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/pdf')
        course = Course.objects.get(name='Web Course')
        self.assertEqual(User.objects.filter(current_course=course).count(), 2)

    def test_instructor_signal_and_task_creation_uses_dynamic_fields(self):
        self.client.force_login(self.cover)
        response = self.client.post(reverse('signal_create'), {
            'name': 'Web Reference', 'description': 'Reusable reference', 'modulation': self.modulation.pk,
            f'value_{self.numeric.pk}': '120', 'creator': self.trainee.pk,
        })
        self.assertEqual(response.status_code, 302)
        signal = SignalFile.objects.get(name='Web Reference')
        self.assertEqual(signal.creator, self.cover)
        response = self.client.post(reverse('task_create'), {
            'name': 'Web Task', 'description': 'Dynamic assessment', 'course': self.course.pk, 'signal_file': signal.pk,
            'active': 'on', 'time_mode': 'fixed', 'selected_fields': [self.numeric.pk],
            'screenshot_1_label': 'Show the signal', 'screenshot_2_label': 'Show bandwidth', 'creator': self.trainee.pk,
        })
        self.assertEqual(response.status_code, 302)
        task = Task.objects.get(name='Web Task')
        self.assertEqual(task.creator, self.cover)
        self.assertEqual(task.selected_fields.get().field, self.numeric)
        self.assertEqual(task.evidence_requirements.count(), 2)

    def test_instructor_can_change_own_default_course(self):
        self.client.force_login(self.instructor)
        self.assertEqual(self.client.post(reverse('default_course'), {'course': self.other_course.pk}).status_code, 302)
        self.instructor.refresh_from_db()
        self.assertEqual(self.instructor.current_course, self.other_course)
        self.assertTrue(AuditEntry.objects.filter(action='instructor.default_course_changed').exists())

    def test_options_changes_have_dedicated_settings_audit(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(reverse('setting_edit', args=['scoring', 1]), {
            'irrelevant_penalty': '3', 'screenshot_marks': '4', 'pass_percentage': '85',
        }).status_code, 302)
        self.settings.refresh_from_db()
        self.assertEqual(self.settings.pass_percentage, 85)
        entries = AuditEntry.objects.filter(settings_change=True)
        self.assertTrue(entries.exists())
        response = self.client.get(reverse('audit_list'), {'settings': '1'})
        self.assertTrue(all(entry.settings_change for entry in response.context['page_obj']))

    def test_jpeg_evidence_has_matching_content_type(self):
        self.require_evidence()
        self.client.force_login(self.trainee)
        stream = io.BytesIO()
        Image.new('RGB', (4, 4)).save(stream, format='JPEG')
        self.client.post(reverse('log_edit', args=[self.task.pk]), {
            f'value_{self.numeric.pk}': '100', 'evidence_1': SimpleUploadedFile('proof.jpg', stream.getvalue()),
        })
        log = Log.objects.get(task=self.task)
        response = self.client.get(reverse('evidence_file', args=[log.evidence.get().pk]))
        self.assertEqual(response['Content-Type'], 'image/jpeg')
        with Image.open(io.BytesIO(b''.join(response.streaming_content))) as downloaded:
            self.assertEqual(downloaded.format, 'JPEG')
            downloaded.verify()

    def test_invalid_review_decision_and_filter_do_not_crash_server(self):
        self.require_evidence()
        log = self.submit(self.make_log())
        self.client.force_login(self.instructor)
        self.client.raise_request_exception = False
        response = self.client.post(reverse('evidence_review', args=[log.evidence.get().pk]), {'decision': 'garbage'})
        self.assertLess(response.status_code, 500)
        response = self.client.get(reverse('log_list'), {'course': 'garbage'})
        self.assertLess(response.status_code, 500)
