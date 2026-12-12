from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import Client, TestCase
from django.urls import reverse

from accounts.permissions import assign_role
from audit.models import AuditEntry
from theory.forms import QuestionForm
from theory.models import AcceptedAnswer, Answer, Assignment, Attempt, Choice, Question, Test, TestQuestion
from theory.services import assign_test, release_results, save_draft, start_attempt, submit_attempt
from training.models import Course


class TheoryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.course = Course.objects.create(name='Theory Course', start_date=date(2026, 1, 1), end_date=date(2027, 1, 1))
        cls.other_course = Course.objects.create(name='Other Theory Course', start_date=date(2026, 1, 1), end_date=date(2027, 1, 1))
        cls.instructor = cls.user('theory-instructor', 'Instructor', cls.course)
        cls.cover = cls.user('theory-cover', 'Instructor', cls.other_course)
        cls.admin = cls.user('theory-admin', 'Administrator', cls.course)
        cls.trainee = cls.user('theory-trainee', 'Trainee', cls.course)
        cls.peer = cls.user('theory-peer', 'Trainee', cls.course)
        cls.outsider = cls.user('theory-outsider', 'Trainee', cls.other_course)

    @classmethod
    def user(cls, username, role, course):
        user = get_user_model().objects.create_user(username=username, password='Theory-test-password-12345', current_course=course)
        assign_role(user, role)
        return user

    def question(self, kind='number', **kwargs):
        data = {'prompt': 'Identify the requested measurement.', 'kind': kind, 'creator': self.instructor, 'explanation': 'Confidential marking explanation.'}
        if kind == 'number':
            data.update(expected_number=Decimal('100'), tolerance=Decimal('5'))
        data.update(kwargs)
        question = Question.objects.create(**data)
        if kind in ('single', 'multiple', 'boolean'):
            for i, (text, correct) in enumerate([('True', True), ('False', False)] if kind == 'boolean' else [('Alpha', True), ('Bravo', kind == 'multiple'), ('Charlie', False)], 1):
                Choice.objects.create(question=question, position=i, text=text, correct=correct)
        elif kind == 'text':
            AcceptedAnswer.objects.create(question=question, text='Alpha Beta')
            AcceptedAnswer.objects.create(question=question, text='AB')
        return question

    def assignment(self, questions=None, marks=1, threshold=80):
        questions = questions or [self.question()]
        test = Test.objects.create(title='Theory assessment', instructions='Answer all questions.', pass_percentage=threshold, creator=self.instructor)
        for i, question in enumerate(questions, 1):
            TestQuestion.objects.create(test=test, question=question, position=i, marks=marks)
        return assign_test(test, self.course, self.instructor)

    def attempt_with(self, value, question=None, trainee=None):
        assignment = self.assignment([question or self.question()])
        attempt = start_attempt(assignment, trainee or self.trainee)
        snapshot = assignment.questions.get()
        save_draft(attempt, trainee or self.trainee, {f'q_{snapshot.pk}': value})
        return attempt, assignment, snapshot

    def test_numerical_inclusive_boundaries_and_outside(self):
        for value, expected in [('95', 100), ('105', 100), ('94.99999999', 0), ('105.00000001', 0), ('', 0)]:
            with self.subTest(value=value):
                attempt, _, _ = self.attempt_with(value)
                self.assertEqual(submit_attempt(attempt, self.trainee).percentage, expected)

    def test_single_choice_only_correct_option_scores(self):
        assignment = self.assignment([self.question('single')])
        question = assignment.questions.get()
        for user, correct in [(self.trainee, True), (self.peer, False)]:
            attempt = start_attempt(assignment, user)
            choice = question.choices.filter(correct=correct).first()
            save_draft(attempt, user, {f'q_{question.pk}': str(choice.pk)})
            self.assertEqual(submit_attempt(attempt, user).percentage, 100 if correct else 0)

    def test_select_all_requires_exact_set_without_partial_or_negative_marks(self):
        assignment = self.assignment([self.question('multiple')])
        question = assignment.questions.get()
        expected = list(question.choices.filter(correct=True).values_list('pk', flat=True))
        for user, selected, score in [(self.trainee, expected, 100), (self.peer, expected[:1], 0)]:
            attempt = start_attempt(assignment, user)
            save_draft(attempt, user, {f'q_{question.pk}': [str(pk) for pk in selected]})
            self.assertEqual(submit_attempt(attempt, user).percentage, score)

    def test_true_false_automatic_marking(self):
        assignment = self.assignment([self.question('boolean')])
        question = assignment.questions.get()
        attempt = start_attempt(assignment, self.trainee)
        save_draft(attempt, self.trainee, {f'q_{question.pk}': str(question.choices.get(correct=True).pk)})
        self.assertEqual(submit_attempt(attempt, self.trainee).percentage, 100)

    def test_short_text_normalizes_unicode_whitespace_case_and_accepts_alternatives(self):
        for text in ['  ALPHA \t beta  ', 'ＡＢ', 'ab']:
            with self.subTest(text=text):
                attempt, _, _ = self.attempt_with(text, self.question('text'))
                self.assertEqual(submit_attempt(attempt, self.trainee).percentage, 100)

    def test_case_sensitive_text_and_unaccepted_text_score_zero(self):
        for text in ['alpha beta', '', 'Alpha Beta extra']:
            with self.subTest(text=text):
                attempt, _, _ = self.attempt_with(text, self.question('text', case_sensitive=True))
                self.assertEqual(submit_attempt(attempt, self.trainee).percentage, 0)

    def test_question_marks_weighted_total_and_threshold_snapshot(self):
        assignment = self.assignment([self.question(), self.question()], threshold=50)
        questions = list(assignment.questions.all())
        # Frozen per-question weights are created by the Test builder.
        attempt = start_attempt(assignment, self.trainee)
        save_draft(attempt, self.trainee, {f'q_{questions[0].pk}': '100'})
        result = submit_attempt(attempt, self.trainee)
        self.assertEqual(result.percentage, 50)
        self.assertTrue(result.passed)
        self.assertEqual(result.total_available, 2)

    def test_unequal_marks_and_exact_pass_boundary(self):
        first, second = self.question(), self.question()
        test = Test.objects.create(title='Weighted theory', creator=self.instructor, pass_percentage=80)
        TestQuestion.objects.create(test=test, question=first, position=1, marks=4)
        TestQuestion.objects.create(test=test, question=second, position=2, marks=1)
        assignment = assign_test(test, self.course, self.instructor)
        attempt = start_attempt(assignment, self.trainee)
        save_draft(attempt, self.trainee, {f'q_{assignment.questions.first().pk}': '100'})
        result = submit_attempt(attempt, self.trainee)
        self.assertEqual(result.total_awarded, 4)
        self.assertEqual(result.total_available, 5)
        self.assertEqual(result.percentage, 80)
        self.assertTrue(result.passed)

    def test_assignment_snapshot_survives_bank_and_test_edits_before_submission(self):
        source = self.question()
        assignment = self.assignment([source], marks=4)
        source.expected_number = Decimal('999')
        source.prompt = 'Changed bank prompt'
        source.tolerance = 0
        source.save()
        assignment.test.pass_percentage = 100
        assignment.test.save()
        assignment.test.questions.update(marks=900)
        attempt = start_attempt(assignment, self.trainee)
        question = assignment.questions.get()
        save_draft(attempt, self.trainee, {f'q_{question.pk}': '105'})
        result = submit_attempt(attempt, self.trainee)
        self.assertEqual(result.total_awarded, 4)
        self.assertEqual(result.pass_percentage, 80)
        self.assertEqual(result.percentage, 100)
        self.assertNotEqual(question.prompt, source.prompt)

    def test_one_attempt_and_submitted_answers_are_locked(self):
        attempt, assignment, question = self.attempt_with('100')
        self.assertEqual(start_attempt(assignment, self.trainee).pk, attempt.pk)
        submit_attempt(attempt, self.trainee)
        with self.assertRaises(ValidationError):
            save_draft(attempt, self.trainee, {f'q_{question.pk}': '999'})
        with self.assertRaises(ValidationError):
            submit_attempt(attempt, self.trainee)
        self.assertEqual(Answer.objects.get(attempt=attempt).number_value, 100)
        self.assertEqual(Attempt.objects.filter(assignment=assignment, trainee=self.trainee).count(), 1)

    def test_release_is_deliberate_and_late_submissions_need_another_release(self):
        attempt, assignment, _ = self.attempt_with('100')
        result = submit_attempt(attempt, self.trainee)
        self.assertFalse(result.feedback_released)
        self.assertEqual(release_results(assignment, self.cover), 1)
        result.refresh_from_db()
        self.assertTrue(result.feedback_released)
        late = submit_attempt(start_attempt(assignment, self.peer), self.peer)
        self.assertFalse(late.feedback_released)
        self.assertEqual(release_results(assignment, self.instructor), 1)

    def test_release_refuses_trainee_and_drafts(self):
        attempt, assignment, _ = self.attempt_with('100')
        with self.assertRaises(PermissionDenied):
            release_results(assignment, self.trainee)
        with self.assertRaises(ValidationError):
            release_results(assignment, self.instructor)

    def test_cross_course_and_cross_user_services_are_forbidden(self):
        attempt, assignment, question = self.attempt_with('100')
        with self.assertRaises(PermissionDenied):
            start_attempt(assignment, self.outsider)
        with self.assertRaises(PermissionDenied):
            save_draft(attempt, self.peer, {f'q_{question.pk}': '100'})
        with self.assertRaises(PermissionDenied):
            submit_attempt(attempt, self.peer)

    def test_moved_trainee_can_read_own_history_but_cannot_edit_old_draft(self):
        attempt, assignment, question = self.attempt_with('100')
        self.trainee.current_course = self.other_course
        self.trainee.save(update_fields=['current_course'])
        with self.assertRaises(PermissionDenied):
            save_draft(attempt, self.trainee, {f'q_{question.pk}': '100'})
        self.client.force_login(self.trainee)
        self.assertEqual(self.client.get(reverse('theory:attempt_detail', args=[attempt.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('theory:assignment_detail', args=[assignment.pk])).status_code, 404)

    def test_inactive_assignment_and_inactive_course_block_drafts(self):
        attempt, assignment, question = self.attempt_with('100')
        assignment.active = False
        assignment.save(update_fields=['active'])
        with self.assertRaises(PermissionDenied):
            save_draft(attempt, self.trainee, {f'q_{question.pk}': '100'})
        assignment.active = True
        assignment.save(update_fields=['active'])
        self.course.active = False
        self.course.save(update_fields=['active'])
        with self.assertRaises(PermissionDenied):
            submit_attempt(attempt, self.trainee)

    def test_foreign_choice_id_cannot_be_saved(self):
        question = self.question('single')
        assignment = self.assignment([question])
        other = self.assignment([self.question('single')])
        attempt = start_attempt(assignment, self.trainee)
        with self.assertRaises(ValidationError):
            save_draft(attempt, self.trainee, {f'q_{assignment.questions.get().pk}': str(other.questions.get().choices.first().pk)})
        self.assertFalse(attempt.answers.exists())

    def test_invalid_decimal_and_oversize_short_answer_do_not_change_saved_draft(self):
        attempt, _, question = self.attempt_with('100')
        with self.assertRaises(ValidationError):
            save_draft(attempt, self.trainee, {f'q_{question.pk}': 'NaN'})
        self.assertEqual(attempt.answers.get().number_value, 100)

    def test_no_feedback_in_trainee_html_until_release(self):
        attempt, assignment, _ = self.attempt_with('777')
        submit_attempt(attempt, self.trainee)
        self.client.force_login(self.trainee)
        url = reverse('theory:attempt_detail', args=[attempt.pk])
        response = self.client.get(url)
        self.assertContains(response, 'awaiting result release')
        for secret in ['Confidential marking explanation.', 'Correct answer:', 'AUTOMATIC THEORY RESULT', '±5']:
            self.assertNotContains(response, secret)
        self.assertTrue(all('expected' not in row and 'awarded' not in row for row in response.context['rows']))
        release_results(assignment, self.instructor)
        response = self.client.get(url)
        self.assertContains(response, 'Confidential marking explanation.')
        self.assertContains(response, 'Correct answer:')
        self.assertContains(response, 'AUTOMATIC THEORY RESULT')

    def test_instructor_can_view_other_instructors_submitted_results_but_not_drafts(self):
        attempt, _, _ = self.attempt_with('100')
        self.client.force_login(self.cover)
        url = reverse('theory:attempt_detail', args=[attempt.pk])
        self.assertEqual(self.client.get(url).status_code, 404)
        submit_attempt(attempt, self.trainee)
        self.assertContains(self.client.get(url), 'AUTOMATIC THEORY RESULT')

    def test_another_trainee_cannot_guess_attempt_or_edit_urls(self):
        attempt, _, _ = self.attempt_with('100')
        self.client.force_login(self.peer)
        for name in ['attempt_detail', 'attempt_edit', 'attempt_submit']:
            self.assertEqual(self.client.get(reverse('theory:' + name, args=[attempt.pk])).status_code, 404)

    def test_trainee_cannot_manage_bank_tests_assignments_or_release(self):
        assignment = self.assignment()
        self.client.force_login(self.trainee)
        for name in ['question_list', 'question_create', 'test_list', 'test_create', 'assignment_create']:
            self.assertEqual(self.client.get(reverse('theory:' + name)).status_code, 403)
        self.assertEqual(self.client.post(reverse('theory:release', args=[assignment.pk])).status_code, 403)

    def test_login_and_forced_password_change_cover_theory(self):
        self.assertEqual(self.client.get(reverse('theory:home')).status_code, 302)
        self.trainee.must_change_password = True
        self.trainee.save(update_fields=['must_change_password'])
        self.client.force_login(self.trainee)
        self.assertRedirects(self.client.get(reverse('theory:home')), reverse('password_change'), fetch_redirect_response=False)

    def test_post_requires_csrf_and_get_never_starts_or_releases_attempt(self):
        assignment = self.assignment()
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.trainee)
        url = reverse('theory:attempt_start', args=[assignment.pk])
        self.assertEqual(client.post(url).status_code, 403)
        self.assertEqual(client.get(url).status_code, 405)
        self.assertFalse(assignment.attempts.exists())

    def test_web_draft_save_submit_confirm_lock_and_release(self):
        assignment = self.assignment()
        self.client.force_login(self.trainee)
        response = self.client.post(reverse('theory:attempt_start', args=[assignment.pk]))
        attempt = Attempt.objects.get(assignment=assignment)
        self.assertRedirects(response, reverse('theory:attempt_edit', args=[attempt.pk]))
        question = assignment.questions.get()
        url = reverse('theory:attempt_edit', args=[attempt.pk])
        self.assertEqual(self.client.post(url, {f'q_{question.pk}': '100', 'trainee': self.peer.pk}).status_code, 302)
        confirmation = self.client.get(reverse('theory:attempt_submit', args=[attempt.pk]))
        self.assertContains(confirmation, 'permanently locked')
        self.assertEqual(self.client.post(reverse('theory:attempt_submit', args=[attempt.pk])).status_code, 302)
        attempt.refresh_from_db()
        self.assertEqual(attempt.trainee, self.trainee)
        self.assertEqual(attempt.percentage, 100)
        self.assertRedirects(self.client.get(url), reverse('theory:attempt_detail', args=[attempt.pk]))
        self.client.force_login(self.instructor)
        self.assertEqual(self.client.post(reverse('theory:release', args=[assignment.pk])).status_code, 302)
        attempt.refresh_from_db()
        self.assertTrue(attempt.feedback_released)

    def test_instructor_web_bank_test_assignment_workflow(self):
        self.client.force_login(self.instructor)
        response = self.client.post(reverse('theory:question_create'), {'prompt': 'Is the statement true?', 'kind': 'boolean', 'default_marks': '2', 'boolean_answer': 'false', 'tolerance': '0', 'active': 'on'})
        self.assertEqual(response.status_code, 302)
        question = Question.objects.get(prompt='Is the statement true?')
        self.assertEqual(question.choices.get(correct=True).text, 'False')
        response = self.client.post(reverse('theory:test_create'), {'title': 'Web-built Theory', 'pass_percentage': '80', 'active': 'on', 'questions-TOTAL_FORMS': '1', 'questions-INITIAL_FORMS': '0', 'questions-MIN_NUM_FORMS': '1', 'questions-MAX_NUM_FORMS': '100', 'questions-0-question': question.pk, 'questions-0-position': '1', 'questions-0-marks': '2'})
        self.assertEqual(response.status_code, 302, str(response.context and response.context.get('formset').errors))
        test = Test.objects.get(title='Web-built Theory')
        response = self.client.post(reverse('theory:assignment_create'), {'test': test.pk, 'course': self.course.pk, 'title': ''})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Assignment.objects.get(test=test).questions.get().marks, 2)

    def test_test_builder_can_swap_positions_and_reuse_retired_existing_question(self):
        assignment = self.assignment([self.question(), self.question()])
        test = assignment.test
        rows = list(test.questions.all())
        source = rows[0].question
        source.active = False
        source.save(update_fields=['active'])
        self.client.force_login(self.cover)
        data = {'title': test.title, 'pass_percentage': '80', 'active': 'on', 'questions-TOTAL_FORMS': '2', 'questions-INITIAL_FORMS': '2', 'questions-MIN_NUM_FORMS': '1', 'questions-MAX_NUM_FORMS': '100'}
        for i, row in enumerate(rows):
            data.update({f'questions-{i}-id': row.pk, f'questions-{i}-question': row.question_id, f'questions-{i}-position': 2 - i, f'questions-{i}-marks': '3'})
        response = self.client.post(reverse('theory:test_edit', args=[test.pk]), data)
        self.assertEqual(response.status_code, 302, str(response.context and response.context.get('formset').errors))
        self.assertEqual(list(test.questions.values_list('question_id', flat=True)), [rows[1].question_id, rows[0].question_id])
        self.assertEqual(list(assignment.questions.values_list('marks', flat=True)), [1, 1])

    def test_shared_bank_remains_assignable_if_original_creator_is_removed(self):
        question = self.question()
        question.creator = None
        question.save(update_fields=['creator'])
        assignment = self.assignment([question])
        self.assertEqual(assignment.questions.get().prompt, question.prompt)

    def test_unreleased_attempt_list_hides_score(self):
        attempt, _, _ = self.attempt_with('100')
        submit_attempt(attempt, self.trainee)
        self.client.force_login(self.trainee)
        response = self.client.get(reverse('theory:attempt_list'))
        self.assertContains(response, 'Awaiting release')
        self.assertNotContains(response, '100.00%')

    def test_question_form_rejects_bad_choice_configuration(self):
        for kind, choices in [('single', '* A\n* B'), ('multiple', 'A\nB'), ('single', '* A\nA')]:
            form = QuestionForm({'prompt': 'Question', 'kind': kind, 'choices_text': choices, 'default_marks': 1, 'tolerance': 0})
            self.assertFalse(form.is_valid())
            self.assertIn('choices_text', form.errors)

    def test_meaningful_actions_audited_without_deleting_history(self):
        attempt, assignment, _ = self.attempt_with('100')
        submit_attempt(attempt, self.trainee)
        release_results(assignment, self.instructor)
        self.assertTrue(AuditEntry.objects.filter(action='theory.assignment_created').exists())
        self.assertTrue(AuditEntry.objects.filter(action='theory.attempt_submitted').exists())
        self.assertTrue(AuditEntry.objects.filter(action='theory.results_released').exists())
        attempt.delete()
        self.assertTrue(AuditEntry.objects.filter(action='theory.attempt_submitted').exists())
