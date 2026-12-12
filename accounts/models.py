from django.contrib.auth.models import AbstractUser
from django.db import models

class Rank(models.Model):
    name = models.CharField(max_length=80, unique=True)
    order = models.PositiveIntegerField(default=0)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ['order', 'name']

    def __str__(self):
        return self.name

class User(AbstractUser):
    rank = models.ForeignKey(Rank, on_delete=models.SET_NULL, null=True, blank=True)
    current_course = models.ForeignKey('training.Course', on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='aligned_users')
    must_change_password = models.BooleanField(default=False)

    class Meta:
        permissions = [('manage_users', 'Manage application accounts and courses')]

    @property
    def is_administrator(self):
        return self.is_active and (self.is_superuser or self.has_perm('accounts.manage_users'))

    @property
    def is_instructor(self):
        return self.is_administrator or (self.is_active and self.has_perm('training.manage_training'))

    @property
    def is_trainee(self):
        return self.is_active and not self.is_instructor and self.groups.filter(name='Trainee').exists()

    @property
    def role(self):
        # The account's configured role remains visible even when deactivated.
        # Access properties above independently enforce active status.
        names = set(self.groups.values_list('name', flat=True))
        if self.is_superuser or 'Administrator' in names:
            return 'Administrator'
        if 'Instructor' in names:
            return 'Instructor'
        if 'Trainee' in names:
            return 'Trainee'
        return 'Unassigned'

    def __str__(self):
        name = self.get_full_name() or self.username
        return f'{self.rank} {name}' if self.rank else name
