import io
from decimal import Decimal

from django.core.management import call_command
from django.urls import reverse

from audit.models import AuditEntry
from catalogue.models import FieldChoice, MeasurementField, ModulationField, ModulationType
from training.forms import SignalForm, TaskForm
from training.models import SignalFile

from .base import DomainTestCase


def seed():
    for name in ('seed_catalogue', 'seed_wsg'):
        call_command(name, stdout=io.StringIO())


class ModulationCommentsTests(DomainTestCase):
    def setUp(self):
        super().setUp()
        seed()
        self.modes = ModulationType.objects.in_bulk(field_name='name')
        self.catalogue = MeasurementField.objects.in_bulk(field_name='key')
        self.client.force_login(self.instructor)

    def name(self, key):
        return f'value_{self.catalogue[key].pk}'

    def test_new_tasks_select_the_whole_relevant_set_for_each_type(self):
        stack = {'carrier-condition', 'subcarrier-modulation', 'centre-frequency', 'tone-count', 'simultaneous-levels'}
        basic = {'etd', 'modulation-rate'}
        fsk = basic | {'excursion', 'smi'}
        data = {'bits-per-baud', 'data-rate'}
        levels = stack | basic | {'excursion', 'tone-spacing'}
        lobes = {'modulation-rate', 'null-to-null-bandwidth', 'db-drop'}
        psk = lobes | data | {'minor-lobes', 'power-break'}
        mt = stack | {'carrier-count', 'all-levels-active', 'carrier-spacing', 'overall-bandwidth',
                      'pilot-present', 'pilot-frequency', 'additional-shift', 'shift-from-tone',
                      'shift-to-tone', 'tonal-banks'}
        for name, expected in {
            'OOK': basic, 'FSK': fsk, 'MFSK': levels | data, 'MFC': levels,
            'MSK': lobes | {'smi', 'excursion'}, 'BPSK': psk, 'QPSK': psk,
            'MTPSK': mt | {'modulation-rate', 'power-break', 'tone-modulation'}, 'MTFSK': mt | fsk,
        }.items():
            with self.subTest(name=name):
                signal = SignalFile.objects.create(name=name, modulation=self.modes[name], creator=self.instructor)
                selected = TaskForm(signal_id=signal.pk).initial['selected_fields']
                self.assertSetEqual({f.key for f in self.catalogue.values() if f.pk in selected},
                                    expected | {'start-time', 'stop-time', 'frequency', 'modulation-type', 'carrier-modulation'})
        self.assertEqual(self.catalogue['tone-spacing'].name, 'Shift')
        self.assertEqual(self.catalogue['etd'].unit, 'ms')
        self.assertEqual(self.catalogue['start-time'].data_type, 'datetime')
        self.assertFalse(any('justification' in key for key in self.catalogue))

    def test_instructor_suggestions_are_editable_and_do_not_replace_intentional_blanks(self):
        for mode, key, expected in [
            ('MSK', 'smi', '0.5'), ('MSK', 'db-drop', '23.7'), ('BPSK', 'power-break', 2),
            ('QPSK', 'power-break', 4), ('QPSK', 'minor-lobes', 2), ('QPSK', 'db-drop', '13.7'),
            ('MFSK', 'carrier-modulation', 'AM'), ('MFC', 'subcarrier-modulation', 'SSB MFC'),
            ('MTFSK', 'carrier-condition', 'Suppressed'), ('FSK', 'carrier-modulation', 'FSK'),
        ]:
            with self.subTest(mode=mode, key=key):
                self.assertEqual(SignalForm(modulation_id=self.modes[mode].pk).initial[self.name(key)], expected)
        signal = SignalFile.objects.create(name='Manual', modulation=self.modes['MSK'], creator=self.instructor)
        self.reference(self.catalogue['smi'], None, signal)
        self.assertIsNone(SignalForm(instance=signal).initial[self.name('smi')])

    def test_manual_calculation_previews_ms_and_uses_three_bits_for_eight_levels(self):
        url = reverse('signal_create')
        payload = {'name': 'Eight levels', 'modulation': self.modes['MFSK'].pk, 'calculate': '1',
                   self.name('tone-count'): '8', self.name('etd'): '20', self.name('tone-spacing'): '25'}
        response = self.client.post(url, payload)
        self.assertFalse(SignalFile.objects.filter(name='Eight levels').exists())
        form = response.context['form']
        self.assertTrue(form.is_valid(), form.errors)
        for key, expected in [('bits-per-baud', 3), ('modulation-rate', 50), ('data-rate', 150), ('excursion', 175)]:
            self.assertEqual(form.cleaned_data[self.name(key)], expected)
        data = form.data.copy()
        data.pop('calculate')
        self.assertEqual(self.client.post(url, data).status_code, 302)
        saved = SignalFile.objects.get(name='Eight levels')
        self.assertEqual(saved.values.get(field__key='etd').value, Decimal('20'))

    def test_manual_calculation_preserves_supplied_values_and_ignores_nonstandard_units(self):
        payload = {'name': 'Test', 'modulation': self.modes['FSK'].pk, 'calculate': '1',
                   self.name('modulation-rate'): '50', self.name('excursion'): '850', self.name('smi'): '16.9'}
        url = reverse('signal_create')
        form = self.client.post(url, payload).context['form']
        self.assertEqual(form[self.name('etd')].value(), '20')
        self.assertEqual(form[self.name('smi')].value(), '16.9')
        payload.pop(self.name('smi'))
        MeasurementField.objects.filter(key='etd').update(unit='custom')
        form = self.client.post(url, payload).context['form']
        self.assertFalse(form[self.name('etd')].value())
        self.assertEqual(form[self.name('smi')].value(), '17')

    def test_admin_can_assign_a_future_comment_and_reuse_it_after_restart(self):
        url = reverse('comment_matrix')
        for user in (self.trainee, self.instructor):
            self.client.force_login(user)
            self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.admin)
        data = {'key': 'frame-duration', 'name': 'Frame duration', 'unit': 'ms', 'data_type': 'decimal',
                'order': 90, 'default_marks': '3', 'tolerance': '0.025', 'active': 'on',
                'applicable_modulations': [self.modes['FSK'].pk, self.modes['MTFSK'].pk]}
        self.assertEqual(self.client.post(reverse('setting_create', args=['field']), data).status_code, 302)
        field = MeasurementField.objects.get(key='frame-duration')
        self.assertEqual(field.modulations.count(), 2)
        self.assertContains(self.client.get(url), 'Frame duration')
        self.assertIn(self.modes['FSK'].pk, AuditEntry.objects.get(action='settings.field.created').after['applicable_modulations'])
        data['applicable_modulations'] = [self.modes['MTFSK'].pk]
        self.assertEqual(self.client.post(reverse('setting_edit', args=['field', field.pk]), data).status_code, 302)
        seed()
        self.assertEqual(field.modulations.get(), self.modes['MTFSK'])
        signal = SignalFile.objects.create(name='Later', creator=self.instructor, modulation=self.modes['MTFSK'])
        self.assertIn(field.pk, TaskForm(signal_id=signal.pk).initial['selected_fields'])

    def test_restart_keeps_removed_rows_admin_edits_and_past_results(self):
        field = self.catalogue['tone-spacing']
        link = ModulationField.objects.get(field=field, modulation=self.modes['MFSK'])
        link.delete()
        FieldChoice.objects.filter(field__key='carrier-condition', value='Reduced').delete()
        field.name = 'Custom shift'
        field.tolerance = Decimal('1.25')
        field.save()
        log = self.submit(self.make_log())
        old = list(log.results.values())
        seed()
        field.refresh_from_db()
        self.assertEqual(field.name, 'Custom shift')
        self.assertEqual(field.tolerance, Decimal('1.25'))
        self.assertFalse(ModulationField.objects.filter(field=field, modulation=self.modes['MFSK']).exists())
        self.assertFalse(FieldChoice.objects.filter(field__key='carrier-condition', value='Reduced').exists())
        self.assertEqual(list(log.results.values()), old)


class ExistingCatalogueTests(DomainTestCase):
    def test_upgrade_reuses_previous_keys_without_rescaling_milliseconds(self):
        old = MeasurementField.objects.create(key='tone-spacing', name='Tone Spacing', unit='Hz', tolerance='2')
        duration = MeasurementField.objects.create(key='etd', name='ETD', unit='ms')
        self.reference(duration, 20)
        selections = self.task.selected_fields
        selections.create(field=duration)
        log = self.make_log()
        self.answer(log, duration, 20)
        self.submit(log)
        before = list(log.results.values())
        seed()
        old.refresh_from_db()
        self.assertEqual(old.name, 'Shift')
        self.assertEqual(old.tolerance, 2)
        self.assertEqual(self.signal.values.get(field=duration).value, 20)
        self.assertEqual(log.values.get(field=duration).value, 20)
        self.assertEqual(list(log.results.values()), before)
        self.assertEqual(set(selections.values_list('field_id', flat=True)), {duration.pk, self.numeric.pk})
