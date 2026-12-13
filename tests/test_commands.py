import io
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings

from accounts.models import User
from catalogue.models import MeasurementField, ModulationField
from training.models import Evidence, Log, Task

from .base import DomainTestCase


class DevelopmentCommandTests(DomainTestCase):
    def test_initial_catalogue_shares_rate_and_preserves_existing_field_options(self):
        call_command('seed_catalogue', stdout=io.StringIO())
        field = MeasurementField.objects.get(key='modulation-rate')
        self.assertEqual(field.name, 'Modulation Rate')
        self.assertEqual(field.unit, 'Bauds')
        self.assertSetEqual(
            set(ModulationField.objects.filter(field=field).values_list('modulation__name', flat=True)),
            {'OOK', 'FSK', 'MFSK', 'MFC', 'MSK', 'BPSK', 'QPSK', 'MTPSK', 'MTFSK', 'PSK', 'Multitone'},
        )
        field.tolerance = 7
        field.default_marks = 12
        field.save()
        call_command('seed_catalogue', stdout=io.StringIO())
        field.refresh_from_db()
        self.assertEqual(field.tolerance, 7)
        self.assertEqual(field.default_marks, 12)

    def test_demo_command_has_production_and_explicit_optin_guards(self):
        with self.assertRaises(CommandError):
            call_command('seed_demo', stdout=io.StringIO())
        with override_settings(DEBUG=False), self.assertRaises(CommandError):
            call_command('seed_demo', development=True, stdout=io.StringIO())

    @override_settings(DEBUG=True)
    def test_sample_data_is_idempotent_and_keeps_existing_passwords(self):
        output = io.StringIO()
        call_command('seed_demo', development=True, stdout=output)
        users = list(User.objects.filter(username__startswith='demo.').values_list('username', 'password'))
        self.assertEqual(len(users), 5)
        counts = (Task.objects.count(), Log.objects.count(), Evidence.objects.count())
        self.assertGreater(counts[1], 0)
        call_command('seed_demo', development=True, stdout=io.StringIO())
        self.assertEqual(list(User.objects.filter(username__startswith='demo.').values_list('username', 'password')), users)
        self.assertEqual((Task.objects.count(), Log.objects.count(), Evidence.objects.count()), counts)

    def test_application_administrator_bootstrap_is_not_technical_superuser(self):
        with patch('accounts.management.commands.create_administrator.getpass.getpass', side_effect=['Bootstrap-password-584!', 'Bootstrap-password-584!']):
            call_command('create_administrator', username='bootstrap-admin', stdout=io.StringIO())
        user = User.objects.get(username='bootstrap-admin')
        self.assertTrue(user.is_administrator)
        self.assertFalse(user.is_superuser)
        self.assertFalse(user.is_staff)
        self.assertTrue(user.check_password('Bootstrap-password-584!'))
