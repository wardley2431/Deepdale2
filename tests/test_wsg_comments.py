"""Generator settings, reviewed MOD1 comments and upgrades of existing installations."""
import io
import json
from decimal import Decimal

from django.core.management import call_command
from django.urls import reverse

from catalogue.models import CatalogueImport, ModulationField, ModulationType
from wsg.models import GeneratedCapture, GeneratorMapping
from wsg.references import seed_defaults
from .base import DomainTestCase


class CaptureCommentTests(DomainTestCase):
    def setUp(self):
        super().setUp()
        call_command('seed_catalogue', stdout=io.StringIO())
        call_command('seed_wsg', stdout=io.StringIO())
        self.client.force_login(self.instructor)

    def generate(self, **overrides):
        params = {
            'mode': 'fsk', 'fs': 8000, 'baud': 100, 'bits': 48, 'symbols': 12,
            'fc': 1700, 'exc': 200, 'spacing': 100, 'pre': 0, 'post': 0, 'fadeMs': 0,
            'mtStart': 700, 'mtNcar': 3, 'mtExc': 120, 'mtSpacing': 500,
        }
        response = self.client.post(reverse('wsg:generate'), json.dumps({**params, **overrides}), content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def reviewed(self, expected, **params):
        result = self.generate(**params)
        url = result['createTaskUrl']
        form = self.client.get(url).context['form']
        self.assertEqual(form.instance.modulation.name, expected)
        payload = {'name': result['artifactId'], 'description': 'Test', 'modulation': '999999'}
        for field in form.measurement_definitions:
            name = f'value_{field.pk}'
            value = form.initial.get(name)
            if field.data_type == 'integer' and value is not None:
                self.assertIsInstance(value, int)
            payload[name] = '' if value is None else str(value)
        response = self.client.post(url, payload)
        self.assertEqual(response.status_code, 302, response.content)
        signal = GeneratedCapture.objects.get(pk=result['artifactId']).signal_file
        self.assertEqual(signal.modulation.name, expected)
        values = {row.field.key: row.value for row in signal.values.select_related('field')}
        self.assertEqual(values['modulation-type'], expected)
        return values

    def test_fsk_uses_actual_symbol_time_in_ms_after_sample_rounding(self):
        values = self.reviewed('FSK', baud=300)
        self.assertEqual(values['etd'], Decimal('3.375'))
        self.assertEqual(values['modulation-rate'], Decimal('296.29629630'))
        self.assertEqual(values['smi'], Decimal('0.675'))

    def test_eight_levels_and_non_binary_levels(self):
        for levels, expected in [(8, 'MFSK'), (5, 'MFC')]:
            with self.subTest(expected):
                values = self.reviewed(expected, mode='mfsk', M=levels)
                self.assertEqual(values['tone-count'], levels)
                self.assertEqual(values['simultaneous-levels'], 1)
                self.assertEqual(values['centre-frequency'], 1700)
                self.assertEqual(values['tone-spacing'], 100)
                self.assertEqual(values['excursion'], 100 * (levels - 1))
                self.assertEqual(values['etd'], 10)
                if levels == 8:
                    self.assertEqual(values['bits-per-baud'], 3)
                    self.assertEqual(values['data-rate'], 300)
                else:
                    self.assertNotIn('bits-per-baud', values)
                    self.assertNotIn('data-rate', values)

    def test_psk_order_and_legacy_fallback(self):
        for levels, expected in [(2, 'BPSK'), (4, 'QPSK'), (8, 'PSK')]:
            with self.subTest(expected):
                values = self.reviewed(expected, mode='psk', M=levels)
                self.assertEqual(values['null-to-null-bandwidth'], 200)
                if levels == 8:
                    self.assertEqual(values['phase-states'], 8)
                else:
                    self.assertEqual(values['power-break'], levels)
                    self.assertEqual(values['data-rate'], 100 * (levels.bit_length() - 1))

    def test_pure_and_mixed_multitone_comments(self):
        for carrier, expected in [('fsk', 'MTFSK'), ('psk', 'MTPSK'), ('mixed', 'Multitone')]:
            with self.subTest(carrier):
                values = self.reviewed(expected, mode='multitone', mtMod=carrier, mtPskM=4)
                self.assertEqual(values['carrier-spacing'], 500)
                self.assertEqual(values['carrier-count'], 3)
                if carrier == 'mixed':
                    self.assertNotIn('overall-bandwidth', values)
                    continue
                self.assertEqual(values['centre-frequency'], 1200)
                self.assertEqual(values['overall-bandwidth'], 1000)
                self.assertEqual(values['simultaneous-levels'], 3)
                if carrier == 'fsk':
                    self.assertEqual(values['excursion'], 120)
                    self.assertEqual(values['smi'], Decimal('1.2'))
                    self.assertEqual(values['etd'], 10)
                    self.assertNotIn('power-break', values)
                    self.assertNotIn('tone-modulation', values)
                else:
                    self.assertEqual(values['tone-modulation'], 'MTQPSK')
                    self.assertEqual(values['power-break'], 4)
                    self.assertNotIn('excursion', values)
                    self.assertNotIn('etd', values)

    def test_custom_destination_and_unit_conversion_survive_repeat_import(self):
        mapping = GeneratorMapping.objects.get(mode='mfsk')
        mapping.modulation = ModulationType.objects.get(name='MFC')
        mapping.save()
        mapping.bindings.filter(source='tone_spacing').update(multiplier=Decimal('0.001'))
        mapping.bindings.filter(source='etd').delete()
        seed_defaults()
        values = self.reviewed('MFC', mode='mfsk', M=8)
        self.assertEqual(values['tone-spacing'], Decimal('0.1'))
        self.assertIsNone(values['etd'])

    def test_upgrade_preserves_old_deletions_and_new_ones_afterwards(self):
        mapping = GeneratorMapping.objects.get(mode='fsk')
        mapping.bindings.exclude(source__in=('frequency', 'rate')).delete()
        CatalogueImport.objects.filter(name='wsg-mod1-v1').delete()
        CatalogueImport.objects.filter(name='mod1-comments-v1').delete()
        self.assertFalse(seed_defaults())
        self.assertFalse(CatalogueImport.objects.filter(name='wsg-mod1-v1').exists())
        call_command('seed_catalogue', stdout=io.StringIO())
        seed_defaults()
        self.assertFalse(mapping.bindings.filter(source='excursion').exists())
        self.assertTrue(mapping.bindings.filter(source='etd').exists())
        mapping.bindings.filter(source='etd').delete()
        seed_defaults()
        self.assertFalse(mapping.bindings.filter(source='etd').exists())

    def test_saving_multiplier_does_not_expand_fallback_applicability(self):
        mapping = GeneratorMapping.objects.get(mode='multitone')
        rows = list(mapping.bindings.all())
        links = ModulationField.objects.filter(modulation=mapping.modulation)
        before = set(links.values_list('field_id', flat=True))
        data = {'modulation': mapping.modulation_id, 'bindings-TOTAL_FORMS': len(rows), 'bindings-INITIAL_FORMS': len(rows)}
        for index, row in enumerate(rows):
            for key, value in {'id': row.pk, 'field': row.field_id, 'source': row.source, 'multiplier': 2}.items():
                data[f'bindings-{index}-{key}'] = value
        self.client.force_login(self.admin)
        response = self.client.post(reverse('wsg:mapping_edit', args=['multitone']), data)
        self.assertEqual(response.status_code, 302, response.content)
        self.assertEqual(before, set(links.values_list('field_id', flat=True)))

    def test_csv_chart_and_duration_use_ms_without_changing_capture_units(self):
        result = self.generate(pre=0.15, post=0.15)
        self.assertEqual(result['metadata']['durationMs'], 780)
        self.assertEqual(result['metadata']['samples'], 6240)
        self.assertEqual(result['timeSeries'][-1]['t'], 779.875)
        csv = self.client.get(result['downloads']['csv']).content.decode().splitlines()
        self.assertEqual(csv[0], 'sample_index,time_ms,amplitude')
        self.assertEqual(Decimal(csv[2].split(',')[1]), Decimal('0.125'))
        response = self.client.get(reverse('wsg:home'))
        for text in ('Shift (Hz)', 'Pre-silence (ms)', 'Post-silence (ms)'):
            self.assertContains(response, text)
