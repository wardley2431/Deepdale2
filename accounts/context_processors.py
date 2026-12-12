def role_context(request):
    user = request.user
    return {'is_administrator': user.is_authenticated and user.is_administrator,
            'is_instructor': user.is_authenticated and user.is_instructor,
            'is_trainee': user.is_authenticated and user.is_trainee}
