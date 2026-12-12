import getpass
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from accounts.models import User
from accounts.permissions import assign_role
from audit.services import record

class Command(BaseCommand):
    help = 'Create an application Administrator interactively, without Django staff/superuser privileges.'
    def add_arguments(self, parser):
        parser.add_argument('--username', required=True)
        parser.add_argument('--first-name', default='')
        parser.add_argument('--last-name', default='')
    @transaction.atomic
    def handle(self, *args, **options):
        if User.objects.filter(username=options['username']).exists():
            raise CommandError('That username already exists. Existing accounts are never overwritten.')
        password = getpass.getpass('Administrator password: ')
        confirmation = getpass.getpass('Confirm password: ')
        if password != confirmation:
            raise CommandError('Passwords do not match.')
        user = User(username=options['username'], first_name=options['first_name'], last_name=options['last_name'])
        try:
            validate_password(password, user)
            user.set_password(password)
            user.full_clean()
        except ValidationError as exc:
            raise CommandError('; '.join(exc.messages))
        user.save()
        assign_role(user, 'Administrator')
        record(None, 'user.bootstrap_administrator_created', user, after={'username': user.username, 'role': 'Administrator'})
        self.stdout.write(self.style.SUCCESS(f'Application Administrator {user.username} created.'))
