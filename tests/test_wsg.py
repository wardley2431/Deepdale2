import io
import json
import wave
from decimal import Decimal

from django.core.management import call_command
from django.test import Client, SimpleTestCase
from django.urls import reverse

from catalogue.models import MeasurementField
from training.models import SignalFile, Task
from wsg import engine
from wsg.models import GeneratedCapture, GeneratorMapping
from .base import DomainTestCase


SMALL = {'mode': 'fsk', 'fs': 8000, 'baud': 100, 'bits': 80, 'fc': 1700, 'exc': 200, 'pre': 0, 'post': 0, 'fadeMs': 0}


class GeneratorRulesTests(SimpleTestCase):
    def test_four_modes_produce_valid_pcm_wave(self):
        for mode in ('fsk', 'psk', 'mfsk', 'multitone'):
            with self.subTest(mode=mode):
                config = engine.parse_config({**SMALL, 'mode': mode, 'symbols': 20, 'mtNcar': 2, 'mtStart': 700, 'mtSpacing': 700})
                samples = engine.build_signal(config)
                pcm = engine.float_to_int16(samples)
                with wave.open(io.BytesIO(engine.pcm_wav_bytes(pcm, config.fs))) as result:
                    self.assertEqual((result.getnchannels(), result.getsampwidth(), result.getframerate()), (1, 2, 8000))
                    self.assertEqual(result.readframes(result.getnframes()), pcm)
                self.assertEqual(len(pcm), 2 * len(samples))

    def test_payloads_and_impairments_are_reproducible(self):
        for payload in ({'payloadMode': 'ascii', 'asciiText': 'TEST'}, {'payloadMode': 'bitstring', 'bitstring': '0101'}):
            config = engine.parse_config({**SMALL, **payload, 'impair': True, 'interferers': 1})
            self.assertEqual(engine.build_signal(config), engine.build_signal(config))

    def test_oversized_capture_is_rejected_before_waveform_allocation(self):
        with self.assertRaisesRegex(ValueError, 'sample limit'):
            engine.build_signal(engine.parse_config({**SMALL, 'bits': 500000, 'baud': 1}))

    def test_non_binary_tone_symbols_supported_and_bad_tones_rejected(self):
        config = engine.parse_config({**SMALL, 'mode': 'mfsk', 'M': 5, 'spacing': 100, 'payloadMode': 'symbols', 'toneSymbols': '0 1 2 3 4'})
        self.assertEqual(len(engine.build_signal(config)), 400)
        config.tone_symbols = '5'
        with self.assertRaises(ValueError):
            engine.build_signal(config)


class GeneratorHTTPTests(DomainTestCase):
    def setUp(self):
        super().setUp()
        call_command('seed_catalogue', verbosity=0)
        call_command('seed_wsg', verbosity=0)

    def generate(self):
        self.client.force_login(self.instructor)
        response = self.client.post(reverse('wsg:generate'), json.dumps(SMALL), content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)
        return GeneratedCapture.objects.get(pk=response.json()['artifactId']), response.json()

    def review(self, capture):
        url = reverse('wsg:review_capture', args=[capture.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        form = response.context['form']
        payload = {'name': 'Neutral reference', 'description': 'Reviewed capture'}
        for field in form.measurement_definitions:
            value = form.initial.get(f'value_{field.pk}')
            payload[f'value_{field.pk}'] = str(value) if value is not None else ''
        response = self.client.post(url, payload)
        self.assertEqual(response.status_code, 302, response.content)
        capture.refresh_from_db()
        return capture.signal_file, response

    def test_only_instructors_and_administrators_can_use_generator(self):
        self.client.force_login(self.trainee)
        for route in ('wsg:home', 'wsg:generate', 'wsg:mappings'):
            response = self.client.post(reverse(route), '{}', content_type='application/json') if route == 'wsg:generate' else self.client.get(reverse(route))
            self.assertEqual(response.status_code, 403)
        self.client.force_login(self.instructor)
        self.assertEqual(self.client.get(reverse('wsg:home')).status_code, 200)
        self.assertEqual(self.client.get(reverse('wsg:mappings')).status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse('wsg:mappings')).status_code, 200)

    def test_generator_csrf_is_required(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.instructor)
        self.assertEqual(client.post(reverse('wsg:generate'), json.dumps(SMALL), content_type='application/json').status_code, 403)

    def test_generation_returns_plots_and_persistent_downloads_to_new_client(self):
        capture, result = self.generate()
        self.assertTrue(result['timeSeries'])
        self.assertTrue(result['spectrum'])
        self.assertEqual(capture.creator, self.instructor)
        another = Client()
        another.force_login(self.cover)
        for kind, url in result['downloads'].items():
            self.assertEqual(another.get(url).status_code, 200)

    def test_review_prefills_references_and_preserves_capture_for_task(self):
        capture, result = self.generate()
        signal, response = self.review(capture)
        self.assertEqual(response.url, reverse('task_create') + f'?signal={signal.pk}')
        form = self.client.get(response.url).context['form']
        self.assertEqual(form.initial['signal_file'], signal.pk)
        self.assertSetEqual(set(form.initial['selected_fields']), {
            item.field_id for item in signal.values.select_related('field') if item.value is not None
        })
        values = {value.field.key: value.value for value in signal.values.select_related('field')}
        self.assertEqual(values['frequency'], Decimal('1700'))
        self.assertEqual(values['modulation-rate'], Decimal('100'))
        self.assertEqual(values['excursion'], Decimal('200'))
        self.assertEqual(signal.creator, self.instructor)
        self.assertEqual(self.client.post(result['createTaskUrl'], {}).status_code, 302)
        self.assertEqual(SignalFile.objects.filter(pk=signal.pk).count(), 1)

    def test_learner_download_is_task_scoped_and_contains_no_generator_hints(self):
        capture, result = self.generate()
        signal, _ = self.review(capture)
        task = self.make_task(name='Training capture', signal_file=signal)
        self.client.force_login(self.trainee)
        response = self.client.get(reverse('task_detail', args=[task.pk]))
        self.assertContains(response, 'Download WAV')
        self.assertNotContains(response, signal.name)
        self.assertEqual(self.client.get(result['downloads']['wav']).status_code, 403)
        self.assertEqual(self.client.get(result['createTaskUrl']).status_code, 403)
        for kind in ('wav', 'raw16'):
            response = self.client.get(reverse('wsg:task_download', args=[task.pk, kind]))
            self.assertEqual(response.status_code, 200)
            self.assertNotIn('fsk', response['Content-Disposition'].lower())
            self.assertNotIn('1700', response['Content-Disposition'])
            self.assertIn('no-store', response['Cache-Control'])
        self.assertEqual(self.client.get(reverse('wsg:task_download', args=[task.pk, 'csv'])).status_code, 404)
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(reverse('wsg:task_download', args=[task.pk, 'wav'])).status_code, 404)
        self.client.force_login(self.trainee)
        task.active = False
        task.save()
        self.assertEqual(self.client.get(reverse('wsg:task_download', args=[task.pk, 'wav'])).status_code, 404)

    def test_bad_generation_input_returns_controlled_error(self):
        self.client.force_login(self.instructor)
        for raw in ('[]', '{', '{"baud":NaN}', json.dumps({**SMALL, 'bits': 500000, 'baud': 1}), json.dumps({**SMALL, 'payloadMode': 'symbols'})):
            response = self.client.post(reverse('wsg:generate'), raw, content_type='application/json')
            self.assertEqual(response.status_code, 400, response.content)

    def test_seed_preserves_user_changes_and_deleted_bindings(self):
        mapping = GeneratorMapping.objects.get(mode='fsk')
        binding = mapping.bindings.get(source='frequency')
        binding.multiplier = Decimal('0.000001')
        binding.save()
        mapping.bindings.get(source='excursion').delete()
        field = MeasurementField.objects.get(key='frequency')
        field.unit = 'MHz'
        field.save()
        call_command('seed_wsg', verbosity=0)
        binding.refresh_from_db()
        field.refresh_from_db()
        self.assertEqual(binding.multiplier, Decimal('0.000001'))
        self.assertFalse(mapping.bindings.filter(source='excursion').exists())
        self.assertEqual(field.unit, 'MHz')

    def test_admin_can_edit_mapping_with_audited_unit_conversion(self):
        from audit.models import AuditEntry
        mapping = GeneratorMapping.objects.get(mode='fsk')
        bindings = list(mapping.bindings.all())
        data = {'modulation': mapping.modulation_id, 'bindings-TOTAL_FORMS': str(len(bindings)), 'bindings-INITIAL_FORMS': str(len(bindings)), 'bindings-MIN_NUM_FORMS': '0', 'bindings-MAX_NUM_FORMS': '32'}
        for index, binding in enumerate(bindings):
            data.update({f'bindings-{index}-id': binding.pk, f'bindings-{index}-field': binding.field_id, f'bindings-{index}-source': binding.source, f'bindings-{index}-multiplier': '0.000001' if binding.source == 'frequency' else '1'})
        self.client.force_login(self.admin)
        response = self.client.post(reverse('wsg:mapping_edit', args=['fsk']), data)
        self.assertEqual(response.status_code, 302, response.content)
        self.assertEqual(mapping.bindings.get(source='frequency').multiplier, Decimal('0.000001'))
        self.assertTrue(AuditEntry.objects.filter(action='settings.wsg_mapping.updated', settings_change=True).exists())

    def test_signal_deletion_removes_persisted_capture(self):
        capture, _ = self.generate()
        signal, _ = self.review(capture)
        signal.delete()
        self.assertFalse(GeneratedCapture.objects.filter(pk=capture.pk).exists())
