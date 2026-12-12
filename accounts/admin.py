from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .models import Rank, User

@admin.register(User)
class DeepdaleUserAdmin(UserAdmin):
    fieldsets = UserAdmin.fieldsets + (('DEEPDALE', {'fields': ('rank', 'current_course', 'must_change_password')}),)
    add_fieldsets = UserAdmin.add_fieldsets + (('DEEPDALE', {'fields': ('rank', 'current_course', 'must_change_password')}),)

admin.site.register(Rank)
