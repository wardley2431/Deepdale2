from django.contrib.auth.models import Group, Permission
from django.core.exceptions import ValidationError

ROLES = ('Trainee', 'Instructor', 'Administrator')

def create_role_groups(sender=None, **kwargs):
    groups = {name: Group.objects.get_or_create(name=name)[0] for name in ROLES}
    groups['Trainee'].permissions.set(Permission.objects.filter(codename='use_training', content_type__app_label='training'))
    groups['Instructor'].permissions.set(Permission.objects.filter(codename__in=['manage_training', 'use_training'], content_type__app_label='training'))
    groups['Administrator'].permissions.set(Permission.objects.filter(
        content_type__app_label__in=['accounts', 'training', 'catalogue', 'audit']))

def assign_role(user, role):
    if role not in ROLES:
        raise ValidationError('Choose a valid application role.')
    create_role_groups()
    user.groups.remove(*Group.objects.filter(name__in=ROLES))
    user.groups.add(Group.objects.get(name=role))
    for attr in ('_perm_cache', '_user_perm_cache', '_group_perm_cache'):
        user.__dict__.pop(attr, None)
