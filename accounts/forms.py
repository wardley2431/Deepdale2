from django import forms
from django.core.exceptions import ValidationError
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm
from django.db.models import Q

from accounts.models import Rank, User
from training.forms import StyledFormMixin
from training.models import Course


class LoginForm(StyledFormMixin, AuthenticationForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.style_fields()


class ChangePasswordForm(StyledFormMixin, PasswordChangeForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.style_fields()


class UserForm(StyledFormMixin, forms.ModelForm):
    role = forms.ChoiceField(choices=[('Trainee', 'Trainee'), ('Instructor', 'Instructor'), ('Administrator', 'Administrator')])

    class Meta:
        model = User
        fields = ['username', 'first_name', 'last_name', 'rank', 'current_course', 'is_active']

    def __init__(self, *args, **kwargs):
        self.actor = kwargs.pop('actor', None)
        super().__init__(*args, **kwargs)
        self.fields['rank'].queryset = Rank.objects.filter(Q(active=True) | Q(pk=self.instance.rank_id))
        self.fields['current_course'].queryset = Course.objects.all()
        if self.instance.pk:
            self.initial['role'] = self.instance.role
        self.style_fields()

    def clean(self):
        data = super().clean()
        if self.actor and self.instance.pk == self.actor.pk and (not data.get('is_active') or data.get('role') != self.instance.role):
            raise ValidationError('You cannot deactivate your own account or change your own role.')
        if self.instance.pk and self.instance.is_superuser and data.get('role') != 'Administrator':
            raise ValidationError('An emergency superuser always acts as an Administrator. Manage technical superuser status through the technical administration interface.')
        if self.instance.pk and self.instance.is_administrator and (data.get('role') != 'Administrator' or not data.get('is_active')):
            others = User.objects.filter(is_active=True).exclude(pk=self.instance.pk)
            if not any(user.is_administrator for user in others):
                raise ValidationError('Keep at least one active Administrator account.')
        return data
