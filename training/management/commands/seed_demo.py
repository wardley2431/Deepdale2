import secrets
from datetime import timedelta
from decimal import Decimal
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from accounts.models import User, Rank
from accounts.permissions import assign_role
from catalogue.models import MeasurementField, ModulationType
from training.models import Course, SignalFile, SignalValue, Task, TaskField, EvidenceRequirement, AssessmentGroup, Log, LogValue, Evidence

class Command(BaseCommand):
    help = 'Create isolated development examples. Requires DEBUG and --development. Never resets existing users.'
    def add_arguments(self, parser):
        parser.add_argument('--development', action='store_true')
    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG or not options['development']:
            raise CommandError('Demo data is development-only. Enable DEBUG and pass --development explicitly.')
        call_command('seed_catalogue', verbosity=0)
        now = timezone.now().replace(second=0, microsecond=0)
        course, _ = Course.objects.get_or_create(name='SCC Test Course', defaults={
            'description': 'Development training simulation. Not operational assessment data.',
            'start_date': now.date(), 'end_date': (now + timedelta(days=90)).date()})
        rank, _ = Rank.objects.get_or_create(name='Sample rank', defaults={'order': 0})
        users = {}
        for username, role, first, last in [('demo.admin', 'Administrator', 'Alex', 'Morgan'),
                ('demo.instructor', 'Instructor', 'Sam', 'Taylor'),
                ('demo.student1', 'Trainee', 'Jamie', 'Reed'), ('demo.student2', 'Trainee', 'Robin', 'Ellis'),
                ('demo.student3', 'Trainee', 'Casey', 'Blake')]:
            user, created = User.objects.get_or_create(username=username, defaults={
                'first_name': first, 'last_name': last, 'rank': rank, 'current_course': course,
                'must_change_password': role == 'Trainee'})
            if created:
                password = secrets.token_urlsafe(16)
                user.set_password(password)
                user.save()
                assign_role(user, role)
                self.stdout.write(f'{role}: {username} / {password} (new development credential)')
            users[username] = user
        instructor = users['demo.instructor']
        fields = {f.key: f for f in MeasurementField.objects.all()}
        signals = {}
        for name, modulation, answers in [
            ('Reference FSK 01', 'FSK', {'start-time': now, 'stop-time': now + timedelta(minutes=5),
                'frequency': '100', 'modulation-type': 'FSK', 'modulation-rate': '50', 'excursion': '100', 'smi': None, 'etd': '20'}),
            ('Reference PSK 01', 'PSK', {'start-time': now, 'stop-time': now + timedelta(minutes=5),
                'frequency': '200', 'modulation-type': 'PSK', 'modulation-rate': '75', 'null-to-null-bandwidth': '100',
                'db-drop': '6', 'power-break': None})]:
            signal, created = SignalFile.objects.get_or_create(name=name, defaults={
                'description': 'Seed reference measurements; no training material is uploaded.',
                'modulation': ModulationType.objects.get(name=modulation), 'creator': instructor})
            if created:
                for key, value in answers.items():
                    entry = SignalValue(signal_file=signal, field=fields[key])
                    entry.set_value(value)
                    entry.save()
            signals[modulation] = signal
        group, _ = AssessmentGroup.objects.get_or_create(name='Module 1 Formative', course=course, defaults={'creator': instructor})
        tasks = []
        examples = [
            ('FSK foundations', 'FSK', ['modulation-rate', 'excursion'], False, 0, False),
            ('FSK advanced measurements', 'FSK', ['modulation-rate', 'excursion', 'smi', 'etd'], False, 0, False),
            ('PSK measurements', 'PSK', ['modulation-rate', 'null-to-null-bandwidth', 'db-drop', 'power-break'], False, 0, False),
            ('FSK screenshot evidence', 'FSK', ['modulation-rate', 'etd'], False, 2, False),
            ('Assessment FSK', 'FSK', ['modulation-rate', 'excursion', 'smi'], True, 1, True),
            ('Assessment PSK', 'PSK', ['modulation-rate', 'null-to-null-bandwidth'], True, 0, True),
            ('Individual exam', 'PSK', ['modulation-rate', 'db-drop'], True, 0, False),
        ]
        for name, modulation, keys, exam, screenshots, grouped in examples:
            task, created = Task.objects.get_or_create(name=name, course=course, defaults={
                'description': 'Analyse the supplied training material and record your measurements. Times are Zulu.',
                'creator': instructor, 'signal_file': signals[modulation], 'exam_mode': exam,
                'assessment_group': group if grouped else None})
            if created:
                for key in keys:
                    TaskField.objects.create(task=task, field=fields[key])
                for position in range(1, screenshots + 1):
                    EvidenceRequirement.objects.create(task=task, position=position, label=
                        'Show element time duration' if position == 1 else 'Show bandwidth')
            tasks.append(task)
        from services.workflows import submit_log, review_evidence
        from PIL import Image
        from io import BytesIO
        for index, task in enumerate(tasks):
            student = users[f'demo.student{index % 3 + 1}']
            if Log.objects.filter(task=task, trainee=student).exists():
                continue
            log = Log.objects.create(task=task, trainee=student, course=course)
            references = {v.field_id: v.value for v in task.signal_file.values.select_related('field')}
            for selected in task.selected_fields.select_related('field'):
                value = references.get(selected.field_id)
                if index == 1 and selected.field.key == 'smi':
                    value = Decimal('1')
                elif index == 2 and selected.field.key == 'db-drop':
                    value = Decimal('999')
                elif index == 0 and selected.field.data_type == 'decimal' and value is not None:
                    value += selected.field.tolerance
                entry = LogValue(log=log, field=selected.field)
                entry.set_value(value)
                entry.save()
            for req in task.evidence_requirements.all():
                stream = BytesIO()
                Image.new('RGB', (480, 240), '#e8eef4').save(stream, format='PNG')
                evidence = Evidence(log=log, position=req.position, label=req.label)
                evidence.image.save('sample.png', ContentFile(stream.getvalue()), save=True)
            submit_log(log, student)
            if index == 3:
                for evidence in log.evidence.all():
                    review_evidence(evidence, instructor, evidence.position == 1,
                                    'Development example: confirmed.' if evidence.position == 1 else 'Development example: rejected.')
        self.stdout.write(self.style.SUCCESS('Demo catalogue, accounts, progressive tasks, groups and mixed submissions ready.'))
