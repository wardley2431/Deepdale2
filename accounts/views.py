from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView, LogoutView
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render

from accounts.forms import ChangePasswordForm, LoginForm, UserForm
from accounts.models import User
from accounts.permissions import assign_role
from audit.services import record
from services.credentials import create_user, reset_password
from training.views import admin_required, form_page, lock_actor, page, pdf_response, snapshot, validation_text


class UserLoginView(LoginView):
    template_name = 'registration/login.html'
    authentication_form = LoginForm
    redirect_authenticated_user = True


@login_required
def password_change(request):
    form = ChangePasswordForm(request.user, request.POST or None)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            lock_actor(request)
            user = request.user
            if not user.check_password(form.cleaned_data['old_password']):
                form.add_error('old_password', 'Your password changed while this form was open. Enter the current password and try again.')
                return form_page(request, form, 'Change Password', description='Set your own password before continuing.' if user.must_change_password else 'Choose a strong password that you do not use elsewhere.')
            user.set_password(form.cleaned_data['new_password1'])
            user.must_change_password = False
            user.save(update_fields=['password', 'must_change_password'])
            record(user, 'user.password_changed', user, after={'must_change_password': False})
        update_session_auth_hash(request, user)
        messages.success(request, 'Password changed.')
        return redirect('home')
    return form_page(request, form, 'Change Password', description='Set your own password before continuing.' if request.user.must_change_password else 'Choose a strong password that you do not use elsewhere.')


@admin_required
def user_list(request):
    users = User.objects.select_related('rank', 'current_course').prefetch_related('groups').order_by('username')
    if request.GET.get('q'):
        users = users.filter(Q(username__icontains=request.GET['q']) | Q(first_name__icontains=request.GET['q']) | Q(last_name__icontains=request.GET['q']))
    return render(request, 'accounts/user_list.html', {'page_obj': page(request, users)})


@admin_required
def user_create(request):
    form = UserForm(request.POST or None, actor=request.user)
    if request.method == 'POST' and form.is_valid():
        try:
            user, content = create_user(form.cleaned_data, request.user)
        except ValidationError as exc:
            form.add_error(None, validation_text(exc))
        else:
            messages.success(request, f'Account {user.username} created. Print the downloaded temporary credentials.')
            return pdf_response(content, f'deepdale2-{user.username}-credentials.pdf')
    return form_page(request, form, 'Create User', description='A unique temporary password and printable credential page will be generated. No email address is required.')


@admin_required
def user_edit(request, pk):
    user = get_object_or_404(User, pk=pk)
    before = {**snapshot(user), 'role': user.role}
    for secret in ('password',):
        before.pop(secret, None)
    form = UserForm(request.POST or None, instance=user, actor=request.user)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            # Serialize changes to Administrator status so concurrent edits cannot remove the last one.
            locked = list(User.objects.select_for_update().filter(Q(is_active=True) | Q(pk=user.pk)).order_by('pk'))
            actor = next((entry for entry in locked if entry.pk == request.user.pk), None)
            if actor is None or not actor.is_administrator:
                raise PermissionDenied
            request.user = actor
            current = next(entry for entry in locked if entry.pk == user.pk)
            if current.is_administrator and (form.cleaned_data['role'] != 'Administrator' or not form.cleaned_data['is_active']):
                if not any(entry.pk != user.pk and entry.is_active and entry.is_administrator for entry in locked):
                    form.add_error(None, 'Keep at least one active Administrator account.')
                    return form_page(request, form, 'Edit User')
            user = form.save()
            assign_role(user, form.cleaned_data['role'])
            after = {key: value for key, value in snapshot(user).items() if key != 'password'}
            after['role'] = form.cleaned_data['role']
            action = 'user.course_moved' if before.get('current_course') != after.get('current_course') else 'user.updated'
            record(request.user, action, user, before=before, after=after)
        messages.success(request, 'User saved. Existing Logs keep their original Course.')
        return redirect('user_list')
    return form_page(request, form, 'Edit User', description='Change the current Course to move/back-course a trainee. Existing Logs keep their historical Course.', user_object=user)


@admin_required
def user_reset(request, pk):
    user = get_object_or_404(User, pk=pk)
    if request.method == 'POST':
        content = reset_password(user, request.user)
        messages.success(request, 'Temporary password generated. The user must change it at their next login.')
        return pdf_response(content, f'deepdale2-{user.username}-reset.pdf')
    return render(request, 'training/confirm.html', {'title': 'Reset Password', 'object': user, 'description': 'Generate a new temporary password and download its printable credential page. The current password stops working immediately.', 'button': 'Reset and download PDF', 'cancel_url': '/accounts/users/'})
