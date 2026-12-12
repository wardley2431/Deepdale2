import io
import tempfile
from datetime import date
from decimal import Decimal

from django.core.files.base import ContentFile
from django.test import TestCase, override_settings
from PIL import Image

from accounts.models import Rank, User
from accounts.permissions import assign_role
from catalogue.models import MeasurementField, ModulationField, ModulationType, ScoringSettings
from training.models import (
    Course, Evidence, EvidenceRequirement, Log, LogValue, SignalFile, SignalValue, Task, TaskField,
)


def png_bytes():
    stream = io.BytesIO()
    Image.new('RGB', (24, 16), '#305880').save(stream, format='PNG')
    return stream.getvalue()


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class DomainTestCase(TestCase):
    def setUp(self):
        self.media = tempfile.TemporaryDirectory(prefix='deepdale2-test-media-')
        self.addCleanup(self.media.cleanup)
        self.media_settings = override_settings(MEDIA_ROOT=self.media.name)
        self.media_settings.enable()
        self.addCleanup(self.media_settings.disable)
        self.rank = Rank.objects.create(name='Test Rank')
        self.course = Course.objects.create(name='Course Alpha', start_date=date(2026, 10, 1), end_date=date(2026, 12, 1))
        self.other_course = Course.objects.create(name='Course Bravo', start_date=date(2026, 10, 1), end_date=date(2026, 12, 1))
        self.admin = self.user('admin', 'Administrator')
        self.instructor = self.user('instructor', 'Instructor', self.course)
        self.cover = self.user('cover', 'Instructor', self.other_course)
        self.trainee = self.user('trainee', 'Trainee', self.course)
        self.other_trainee = self.user('other-trainee', 'Trainee', self.course)
        self.outsider = self.user('outsider', 'Trainee', self.other_course)
        self.modulation = ModulationType.objects.create(name='Test Modulation')
        self.numeric = MeasurementField.objects.create(
            key='rate', name='Rate', default_marks=Decimal('10'), tolerance=Decimal('5'),
        )
        ModulationField.objects.create(modulation=self.modulation, field=self.numeric)
        self.signal = SignalFile.objects.create(
            name='Reference A', creator=self.instructor, modulation=self.modulation,
        )
        self.reference(self.numeric, Decimal('100'))
        self.task = self.make_task()
        self.settings = ScoringSettings.load()

    def user(self, username, role, course=None):
        user = User.objects.create_user(
            username=username, password='Initial-password-723!', rank=self.rank,
            current_course=course, must_change_password=False,
        )
        assign_role(user, role)
        return user

    def make_task(self, name='Task Alpha', **kwargs):
        data = {
            'name': name, 'course': self.course, 'creator': self.instructor,
            'signal_file': self.signal,
        }
        data.update(kwargs)
        task = Task.objects.create(**data)
        TaskField.objects.create(task=task, field=self.numeric)
        return task

    def reference(self, field, value, signal=None):
        result, _ = SignalValue.objects.get_or_create(signal_file=signal or self.signal, field=field)
        result.set_value(value)
        result.save()
        return result

    def answer(self, log, field, value):
        result, _ = LogValue.objects.get_or_create(log=log, field=field)
        result.set_value(value)
        result.save()
        return result

    def make_log(self, task=None, trainee=None, value=Decimal('100')):
        log = Log.objects.create(
            task=task or self.task, trainee=trainee or self.trainee,
            course=(task or self.task).course,
        )
        self.answer(log, self.numeric, value)
        return log

    def require_evidence(self, task=None, count=1):
        task = task or self.task
        for position in range(1, count + 1):
            EvidenceRequirement.objects.create(
                task=task, position=position, label=f'Show measurement {position}',
            )

    def upload(self, log, position=1):
        evidence, _ = Evidence.objects.get_or_create(
            log=log, position=position, defaults={'label': f'Show measurement {position}'},
        )
        evidence.image.save(f'proof-{position}.png', ContentFile(png_bytes()), save=True)
        return evidence

    def submit(self, log):
        from services.workflows import submit_log
        submit_log(log, log.trainee)
        log.refresh_from_db()
        return log
