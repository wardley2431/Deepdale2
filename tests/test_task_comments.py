from django.core.exceptions import ValidationError
from django.urls import reverse

from catalogue.models import MeasurementField, ModulationField, ModulationType
from training.models import SignalFile, Task, TaskField

from .base import DomainTestCase


class TaskCommentTests(DomainTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.instructor)
        self.create = reverse('task_create')
        self.edit = reverse('task_edit', args=[self.task.pk])
        self.common = MeasurementField.objects.create(key='shared', name='Common test', common=True)
        self.optional = MeasurementField.objects.create(key='optional', name='Optional test', unit='ms')
        ModulationField.objects.create(modulation=self.modulation, field=self.optional)
        self.extra = MeasurementField.objects.create(key='extra', name='Extra test')
        self.inactive = MeasurementField.objects.create(key='retired', name='Retired test', active=False, common=True)

    def payload(self, *comments, **kwargs):
        return {
            'name': 'Comment selection', 'course': self.course.pk, 'signal_file': self.signal.pk,
            'time_mode': 'fixed', 'active': 'on', 'selected_fields': [field.pk for field in comments],
            **kwargs,
        }

    def test_new_task_selects_common_and_mapped_even_with_blank_references(self):
        response = self.client.get(self.create, {'signal': self.signal.pk})
        self.assertContains(response, 'Relevant comments')
        self.assertContains(response, 'Add all comments')
        self.assertContains(response, 'Optional test (ms)')
        self.assertContains(response, 'Other active comments')
        self.assertNotContains(response, 'Retired test')
        form = response.context['form']
        self.assertEqual(set(form.initial['selected_fields']), {self.numeric.pk, self.common.pk, self.optional.pk})
        self.assertEqual(set(form.fields['selected_fields'].queryset), {self.numeric, self.common, self.optional, self.extra})
        self.assertContains(response, 'class="comment-blank"', count=3)

    def test_signal_switch_and_new_catalogue_entries_update_defaults(self):
        other = ModulationType.objects.create(name='Other type')
        ModulationField.objects.create(modulation=other, field=self.extra)
        signal = SignalFile.objects.create(name='Other reference', creator=self.instructor, modulation=other)
        response = self.client.get(self.edit, {'signal': signal.pk}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        form = response.context['form']
        self.assertEqual(set(form.initial['selected_fields']), {self.common.pk, self.extra.pk})
        self.assertEqual(form.initial['signal_file'], signal.pk)
        self.assertContains(response, 'Other type comments')
        self.assertEqual(self.task.selected_fields.get().field, self.numeric)

    def test_validation_error_preserves_subset_and_open_extra_comments(self):
        response = self.client.post(self.create, self.payload(self.extra, name=''))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['form']['selected_fields'].value(), [str(self.extra.pk)])
        self.assertContains(response, '<details data-other-comments open>')
        self.assertFalse(self.client.post(self.create, self.payload()).context['form'].is_valid())

    def test_inactive_and_stale_selections_rejected(self):
        for data in (self.payload(self.inactive), self.payload(self.numeric, loaded_signal='-1')):
            response = self.client.post(self.create, data)
            self.assertIn('selected_fields', response.context['form'].errors)
        self.assertEqual(Task.objects.count(), 1)
        with self.assertRaises(ValidationError):
            TaskField(task=self.task, field=self.inactive).full_clean()
        extra = TaskField(task=self.task, field=self.extra)
        extra.full_clean()
        self.assertTrue(extra.expect_blank)

    def test_selected_extras_are_blank_even_with_stale_reference_and_later_remapping(self):
        self.reference(self.extra, 150)
        response = self.client.post(self.create, self.payload(self.numeric, self.common, self.optional, self.extra))
        self.assertEqual(response.status_code, 302)
        task = Task.objects.get(name='Comment selection')
        self.assertEqual(task.selected_fields.count(), 4)
        self.assertEqual(task.selected_fields.get(expect_blank=True).field, self.extra)

        # Changing the mapping later must not change those marking decisions.
        ModulationField.objects.create(modulation=self.modulation, field=self.extra)
        ModulationField.objects.filter(modulation=self.modulation, field=self.numeric).delete()
        edit = reverse('task_edit', args=[task.pk])
        response = self.client.post(edit, self.payload(self.numeric, self.extra))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(task.selected_fields.get(expect_blank=True).field, self.extra)
        self.client.force_login(self.trainee)
        response = self.client.get(reverse('log_edit', args=[task.pk]))
        self.assertContains(response, 'Extra test')
        self.assertNotContains(response, 'Optional test')
        self.assertNotContains(response, 'Other active comments')
        self.assertNotContains(response, 'comment-blank')
        log = task.logs.get()
        self.answer(log, self.numeric, 100)
        self.answer(log, self.extra, 150)
        self.submit(log)
        self.assertEqual(log.results.get(field=self.extra).status, 'irrelevant')
        self.assertEqual(log.results.get(field=self.extra).expected_text, '')
        self.assertEqual(log.total_awarded, 10 - self.settings.irrelevant_penalty)

    def test_edits_retain_saved_selection_and_protect_submitted_assessment(self):
        self.numeric.active = False
        self.numeric.save()
        response = self.client.get(self.edit)
        self.assertEqual(response.context['form'].initial['selected_fields'], [self.numeric.pk])
        self.assertContains(response, 'Previously selected inactive comments')
        self.submit(self.make_log())
        link = self.task.selected_fields.get()
        response = self.client.post(self.edit, self.payload(self.numeric, self.extra))
        self.assertContains(response, 'Assessment configuration is locked')
        response = self.client.post(self.edit, self.payload(self.numeric, description='New instructions'))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.task.selected_fields.get(), link)

    def test_removed_comment_is_hidden_and_ignored_without_deleting_draft_answers(self):
        log = self.make_log()
        self.assertEqual(self.client.post(self.edit, self.payload(self.common)).status_code, 302)
        self.client.force_login(self.trainee)
        response = self.client.get(reverse('log_detail', args=[log.pk]))
        self.assertFalse(response.context['values'].exists())
        self.assertTrue(log.values.filter(field=self.numeric).exists())
        self.submit(log)
        self.assertEqual(log.results.get().field, self.common)
