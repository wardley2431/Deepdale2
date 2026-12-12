import re
from datetime import date
from unittest.mock import patch

from django.core.exceptions import PermissionDenied, ValidationError

from accounts.models import User
from audit.models import AuditEntry
from services.credentials import create_course_with_trainees, create_user, credential_pdf, reset_password
from training.models import Course

from .base import DomainTestCase


class CredentialServiceTests(DomainTestCase):
    def test_bulk_course_creation_returns_one_pdf_page_per_trainee_and_unique_passwords(self):
        rows = [
            {'username': f'new-{index}', 'first_name': 'New', 'last_name': f'Trainee {index}', 'rank': self.rank}
            for index in range(3)
        ]
        with patch('services.credentials.credential_pdf', wraps=credential_pdf) as pdf_builder:
            course, pdf = create_course_with_trainees({'name': 'New Course', 'start_date': date(2026, 10, 1), 'end_date': date(2026, 12, 1)}, rows, self.admin)
        self.assertTrue(pdf.startswith(b'%PDF'))
        self.assertEqual(len(re.findall(rb'/Type\s*/Page\b', pdf)), 3)
        entries = pdf_builder.call_args.args[0]
        passwords = [password for _, password in entries]
        self.assertEqual(len(set(passwords)), 3)
        for user, password in entries:
            user.refresh_from_db()
            self.assertEqual(user.current_course, course)
            self.assertTrue(user.must_change_password)
            self.assertTrue(user.check_password(password))
            self.assertNotEqual(user.password, password)
            self.assertTrue(user.is_trainee)
            self.assertNotIn(password, str(list(AuditEntry.objects.values())))

    def test_failed_trainee_creation_rolls_back_whole_course(self):
        rows = [
            {'username': 'fresh-trainee', 'first_name': 'Fresh', 'last_name': 'Trainee', 'rank': self.rank},
            {'username': self.trainee.username, 'first_name': 'Duplicate', 'last_name': 'Trainee', 'rank': self.rank},
        ]
        with self.assertRaises(ValidationError):
            create_course_with_trainees({'name': 'Must Roll Back', 'start_date': date(2026, 10, 1), 'end_date': date(2026, 12, 1)}, rows, self.admin)
        self.assertFalse(Course.objects.filter(name='Must Roll Back').exists())
        self.assertFalse(User.objects.filter(username='fresh-trainee').exists())

    def test_reset_generates_printable_password_forces_change_and_audits_without_secret(self):
        old_hash = self.trainee.password
        with patch('services.credentials.credential_pdf', wraps=credential_pdf) as pdf_builder:
            pdf = reset_password(self.trainee, self.admin)
        self.trainee.refresh_from_db()
        self.assertTrue(pdf.startswith(b'%PDF'))
        self.assertNotEqual(self.trainee.password, old_hash)
        self.assertTrue(self.trainee.must_change_password)
        user, password = pdf_builder.call_args.args[0][0]
        self.assertTrue(self.trainee.check_password(password))
        self.assertNotIn(password, str(list(AuditEntry.objects.values())))
        self.assertTrue(AuditEntry.objects.exists())

    def test_only_admin_creates_accounts_and_resets_others(self):
        for actor in (self.instructor, self.trainee):
            with self.subTest(actor=actor.username):
                with self.assertRaises(PermissionDenied):
                    reset_password(self.other_trainee, actor)
                with self.assertRaises(PermissionDenied):
                    create_user({'username': 'unauthorised', 'role': 'Trainee'}, actor)
